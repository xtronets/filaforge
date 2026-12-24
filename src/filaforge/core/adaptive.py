"""Adaptive pressure advance: OrcaSlicer's model of PA by flow and acceleration, as the user measured it.

OrcaSlicer keeps it as text, one measurement per line: "PA, flow (mm³/s), acceleration (mm/s²)". With
adaptive_pressure_advance on, the model overrides the plain pressure_advance, which is only the fallback. So a
plain value written next to someone else's model has no effect: whoever writes one must decide about the other.
"""

import math

from . import process

SWITCH, MODEL = "adaptive_pressure_advance", "adaptive_pressure_advance_model"
MIN_POINTS, MAX_POINTS = 3, 100
LIMITS = ((0.0, 2.0), (0.1, 100.0), (50.0, 100000.0))       # PA, flow, acceleration
# the grid to measure: OrcaSlicer's PA pattern test is reliable up to about 250 mm/s and from 1000 mm/s²
SPEED_MAX, ACCEL_MIN, GRID = 250, 1000, 3


def parse(value):
    """[[PA, flow, acceleration]] from OrcaSlicer's text (or such a list); [] when empty. ValueError(code) when a
    line can't be used."""
    if isinstance(value, (list, tuple)):
        if len(value) == 1 and isinstance(value[0], str):       # a preset file's ["..."]
            return parse(value[0])
        lines = [list(row) if isinstance(row, (list, tuple)) else str(row).split(",") for row in value]
    else:
        text = str(value or "").strip()
        if len(text) > 1 and text[0] == text[-1] == '"':         # as OrcaSlicer serialises it
            text = text[1:-1]
        text = text.replace("\\n", "\n").replace("\r", "")
        lines = [line.replace(";", ",").split(",") for line in text.split("\n") if line.strip()]
    out, seen = [], set()
    for line in lines:
        try:
            row = [float(str(v).strip()) for v in line]
        except ValueError:
            raise ValueError("pa_model_line") from None
        if len(row) != 3 or not all(math.isfinite(v) and lo <= v <= hi for v, (lo, hi) in zip(row, LIMITS)):
            raise ValueError("pa_model_line")
        if tuple(row[1:]) in seen:
            raise ValueError("pa_model_twice")
        seen.add(tuple(row[1:]))
        out.append(row)
    if out and not MIN_POINTS <= len(out) <= MAX_POINTS:
        raise ValueError("pa_model_count")
    return sorted(out, key=lambda r: (r[2], r[1]))


def safe(value):
    """parse, but [] for a model that can't be used (OrcaSlicer's own default is "0,0,0")."""
    try:
        return parse(value)
    except ValueError:
        return []


def text(points):
    """The model as OrcaSlicer reads it."""
    return "\n".join(",".join("%g" % round(v, 5) for v in row) for row in points)


def middle(points):
    """The plain PA to go with the model, for what it does not cover: the median of the measured values."""
    values = sorted(row[0] for row in points)
    return values[len(values) // 2]


def is_on(value):
    return str(value if value is not None else "").split(",")[0].strip().strip('"').lower() in ("1", "true")


def _spread(values, count):
    """At most count of the sorted values: the ends and what lies between."""
    values = sorted(set(values))
    if len(values) <= count:
        return values
    return [values[round(i * (len(values) - 1) / (count - 1))] for i in range(count)]


def grid(result, extruder, roles):
    """What to measure for prints like this one: {"speeds", "flows" (one per speed), "accels"} for OrcaSlicer's PA
    pattern test, from the flows and accelerations the sliced G-code (gcode.Result) uses; None when it can't tell."""
    used = {}
    for role in roles:
        stats = result.tool_roles.get(extruder, {}).get(role)
        for flow, seconds in (stats.hist if stats else {}).items():
            used[flow] = used.get(flow, 0.0) + seconds
    total = sum(used.values())
    height = result.number("layer_height")
    nozzle = result.number("nozzle_diameter", extruder) or result.number("nozzle_diameter") or 0.4
    width = process.width_mm(result.config.get("line_width"), nozzle, nozzle * 1.125)
    if not total or not height:
        return None
    area = process.area(width, height)

    def flow_at(share):
        left = total * share
        for flow in sorted(used):
            left -= used[flow]
            if left <= 1e-9:
                return flow
        return max(used)
    speeds = sorted({int(max(20, min(SPEED_MAX, round(flow_at(s) / area / 5) * 5))) for s in (0.1, 0.5, 0.95)})
    accels = [process.resolved(result.config, key) for key in process.ACCELERATIONS
              if key not in ("travel_acceleration", "initial_layer_acceleration", "bridge_acceleration")]
    accels = _spread([int(max(ACCEL_MIN, a)) for a in accels if a], GRID)
    if not accels:
        return None
    return {"speeds": speeds, "flows": [round(s * area, 2) for s in speeds], "accels": accels}
