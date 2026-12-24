"""Checks a sliced print against what you measured for the filament, before it is printed.

Every finding carries the numbers it rests on: what the G-code does (gcode.Result) and the limit it is held to
(your measurement, the preset, the spool). A finding with a fix names the change in the same shape the defects
plan uses, so the page applies it the same way (one change, into an FF preset, kept in the history).

Levels: "stop" (the print will fail or run out), "warn" (likely to show), "info" (worth knowing).
"""

from . import adaptive
from .gcode import FLOW_ROLES
from .model import DECLARED
from .review import APPLY_KEYS

WARPING = ("ABS", "ASA", "PC", "PA")
# what a sliced setting falls back to when the filament leaves it empty ("nil")
FALLBACK = {"filament_retraction_length": "retraction_length", "filament_retraction_speed": "retraction_speed"}
# a sliced value this close to the measurement is the same
CLOSE = {"filament_flow_ratio": 0.005, "pressure_advance": 0.002, "filament_max_volumetric_speed": 0.25,
         "nozzle_temperature": 0.5, "hot_plate_temp": 0.5, "hot_plate_temp_initial_layer": 0.5,
         "filament_retraction_length": 0.02, "filament_retraction_speed": 0.5, "fan_min_speed": 0.5,
         "fan_max_speed": 0.5, "chamber_temperature": 0.5}
# share of print time above a limit that is worth a finding, and that makes it a warning
SHARE_INFO, SHARE_WARN = 0.01, 0.05
NEAR_LIMIT = 0.9              # flow within 10% of the preset's max: the hotend runs at its edge
RETRACTIONS_PER_LAYER = {"PETG": 40, "TPU": 25, "PA": 40}
BRIM_AREA_MM2 = 2500.0        # a first layer larger than 5 × 5 cm of a warping material
SHARED_TEMP_DELTA = 10
# cooling (optional check): a layer printed in less than this share of the filament's shortest layer time had no
# time to cool, so OrcaSlicer could not slow it down enough; three such layers make a finding
SHORT_LAYER = 0.75
SHORT_LAYERS_MIN = 3
# overhangs and bridges: the least mean part fan that holds them, and what Fix sets (materials that warp stay out)
BRIDGE_FAN = {"PLA": (80, 100), "PETG": (40, 70), "TPU": (40, 70)}
BRIDGE_SECONDS = 20.0         # less time on overhangs and bridges than this is not worth a finding
BRIDGE_ROLES = ("overhang", "bridge")
WARPING_FAN = 50              # more mean fan than this on ABS, ASA, PC, PA cracks the layers apart (cooling.WARPING_CAP)
BED_TEMP_KEYS = {
    "high temp plate": "hot_plate_temp", "smooth high temp plate": "hot_plate_temp",
    "smooth pei plate": "hot_plate_temp", "hot_plate": "hot_plate_temp",
    "textured pei plate": "textured_plate_temp", "cool plate": "cool_plate_temp",
    "smooth cool plate": "cool_plate_temp", "engineering plate": "eng_plate_temp",
    "textured cool plate": "textured_cool_plate_temp", "supertack plate": "supertack_plate_temp",
    "cool plate (supertack)": "supertack_plate_temp",
}


def _f(value, digits=1):
    text = ("%." + str(digits) + "f") % value
    return text.rstrip("0").rstrip(".") if "." in text else text


def _finding(code, level, vars=None, changes=None, test=None, layers=None):
    out = {"code": code, "level": level, "vars": vars or {}}
    if changes:
        out["changes"] = changes
    if test:
        out["test"] = test
    if layers:
        out["layer_ranges"] = layer_ranges(layers)
    return out


def layer_ranges(layers):
    """Consecutive one-based layer numbers and their Z endpoints."""
    ranges = []
    for layer in layers:
        number = layer.index + 1
        if ranges and ranges[-1]["last"] + 1 == number:
            ranges[-1].update(last=number, z_last=layer.z)
        else:
            ranges.append(dict(first=number, last=number, z_first=layer.z, z_last=layer.z))
    return ranges


def _flow_time_above(roles, limit):
    """{role: seconds above limit}, the roles that count, and the total."""
    per = {}
    for role, stats in roles.items():
        seconds = stats.time_above(limit)
        if seconds > 0:
            per[role] = seconds
    return per, sum(per.values())


def slice_summary(result):
    """Comparable values independent of Spoolman, local measurements and the active tab."""
    _, grams = result.filament_used()
    peak = max((stats.percentile(0.99) for roles in result.tool_roles.values()
                for role, stats in roles.items() if role in FLOW_ROLES and stats.time), default=None)
    return {"process": result.setting("print_settings_id"), "time": result.total_time(),
            "filament_g": grams, "peak_flow": peak}


def declared_bed_range(pick):
    """Keep the original declared bounds and source for matching PEI bed checks."""
    if not isinstance(pick, dict) or pick.get("kind") != DECLARED:
        return None
    bounds = pick.get("value")
    if (not isinstance(bounds, (list, tuple)) or len(bounds) != 2 or
            not all(type(value) in (float, int) and 0 <= value <= 150 for value in bounds) or bounds[0] > bounds[1]):
        return None
    label = pick.get("label") or pick.get("source")
    if not isinstance(label, str) or not label.strip():
        return None
    return {"value": list(bounds), "kind": DECLARED, "label": label.strip()[:160]}


def shared_temperatures(result, contexts):
    """Compare sliced preset targets for settings shared by filaments on a plate."""
    if len(contexts) < 2 or (result.setting("print_sequence") or "").lower() == "by object":
        return []
    bed_key = BED_TEMP_KEYS.get((result.setting("curr_bed_type") or "").lower())
    checks = []

    def compare(name, key, participants, target=None):
        rows = []
        for ctx in participants:
            slot = ctx["extruder"]
            temp = result.number(key, slot)
            if temp is not None and not 0 < temp <= 150:
                temp = None
            declared = declared_bed_range(ctx.get("bed_range")) if target is not None else None
            bounds = declared["value"] if declared else None
            outside = bounds is not None and not bounds[0] <= target <= bounds[1]
            if temp is not None or bounds is not None:
                rows.append(dict(extruder=slot, label=ctx["label"], temp=temp, bounds=bounds,
                                 source=declared["label"] if declared else None, outside=outside))
        temps = [row["temp"] for row in rows if row["temp"] is not None]
        differs = len(temps) > 1 and max(temps) - min(temps) >= SHARED_TEMP_DELTA
        if differs or any(row["outside"] for row in rows):
            checks.append(dict(setting=name, target=target, rows=rows))

    if bed_key:
        first = result.layers[0].tool_volume if result.layers else {}
        first_contexts = [ctx for ctx in contexts if first.get(ctx["extruder"], 0) > 0]
        try:
            target = float(result.header.get("first_layer_bed_temperature", ""))
        except ValueError:
            target = None
        if bed_key not in ("hot_plate_temp", "textured_plate_temp") or target is None or not 0 <= target <= 150:
            target = None
        compare("bed_first", bed_key + "_initial_layer", first_contexts or contexts,
                target=target if first_contexts else None)
        if len(result.layers) > 1:
            compare("bed_other", bed_key, contexts)
    if result.setting("support_chamber_temp_control") in ("1", "true"):
        enabled = [ctx for ctx in contexts if result.setting("activate_chamber_temp_control",
                                                             ctx["extruder"]) in ("1", "true")]
        compare("chamber", "chamber_temperature", enabled)
    return checks


def _printing_layers(result, extruder):
    return [lay for lay in result.layers if lay.tool_volume.get(extruder, 0) > 0]


def _fan_over(layers, extruder, roles=None):
    seconds = weighted = 0.0
    for lay in layers:
        sec, mean = lay.fan(extruder, roles)
        seconds += sec
        weighted += sec * mean
    return seconds, (weighted / seconds if seconds else 0.0)


def _on(value):
    return str(value).strip().lower() in ("1", "true")


def cooling(result, extruder, cls):
    """Findings of the optional cooling check: layers too short to cool, overhangs and bridges with too little fan,
    a warping material with too much."""
    out = []
    layers = _printing_layers(result, extruder)[1:]          # the first layer cools by other rules
    if not layers:
        return out
    min_time = result.number("slow_down_layer_time", extruder)
    if min_time and min_time > 0:
        short = [lay for lay in layers if lay.time_feed < min_time * SHORT_LAYER]
        if len(short) >= SHORT_LAYERS_MIN:
            shortest = min(short, key=lambda lay: lay.time_feed)
            changes = []
            if not _on(result.setting("slow_down_for_layer_cooling", extruder) or "1"):
                changes.append({"target": "filament", "key": "slow_down_for_layer_cooling", "before": "0",
                                "after": "1"})
            else:
                floor = result.number("slow_down_min_speed", extruder)
                if floor and floor > 5:
                    changes.append({"target": "filament", "key": "slow_down_min_speed", "before": _f(floor),
                                    "after": _f(max(3, round(floor / 2)))})
            out.append(_finding("short_layers", "warn" if len(short) >= 2 * SHORT_LAYERS_MIN else "info",
                                {"n": str(len(short)), "min_time": _f(min_time), "shortest": _f(shortest.time_feed),
                                 "z": _f(shortest.z or 0, 2)}, changes, layers=short))
    skip = int(result.number("close_fan_the_first_x_layers", extruder) or 1)
    cooled = [lay for lay in layers if lay.index >= skip]
    # a threshold that keeps the overhang fan off explains too little fan on overhangs: one finding, both fixes
    threshold = overhang_threshold(result, extruder, cooled) if cooled else []
    out.extend(threshold)
    need = BRIDGE_FAN.get(cls)
    if need and cooled:
        seconds, mean = _fan_over(cooled, extruder, BRIDGE_ROLES)
        if seconds >= BRIDGE_SECONDS and mean < need[0]:
            changes = []
            if not _on(result.setting("enable_overhang_bridge_fan", extruder) or "1"):
                changes.append({"target": "filament", "key": "enable_overhang_bridge_fan", "before": "0",
                                "after": "1"})
            preset = result.number("overhang_fan_speed", extruder)
            if preset is None or preset < need[1]:
                changes.append({"target": "filament", "key": "overhang_fan_speed",
                                "before": _f(preset) if preset is not None else "", "after": str(need[1])})
            weak = [lay for lay in cooled if lay.fan(extruder, BRIDGE_ROLES)[0] > 0
                    and lay.fan(extruder, BRIDGE_ROLES)[1] < need[0]]
            if threshold:
                threshold[0]["changes"].extend(changes)
            else:
                out.append(_finding("bridge_fan_low", "warn", {"fan": _f(mean, 0), "need": str(need[0]),
                                                               "seconds": _f(seconds, 0), "cls": cls}, changes,
                                    layers=weak))
    if cls in WARPING and cooled:
        seconds, mean = _fan_over(cooled, extruder)
        if seconds and mean > WARPING_FAN:
            changes = []
            for key in ("fan_max_speed", "fan_min_speed"):
                value = result.number(key, extruder)
                if value is not None and value > WARPING_FAN:
                    changes.append({"target": "filament", "key": key, "before": _f(value), "after": str(WARPING_FAN)})
            out.append(_finding("fan_warping", "warn", {"fan": _f(mean, 0), "cap": str(WARPING_FAN), "cls": cls},
                                changes))
    return out


def fan_threshold(result, extruder):
    """A part fan the preset asks for that its thresholds keep off: fan_cooling_layer_time (the layer time below which
    the fan runs at all) not above slow_down_layer_time (where it reaches its highest)."""
    fan_time = result.number("fan_cooling_layer_time", extruder)
    slow = result.number("slow_down_layer_time", extruder)
    top = max(result.number("fan_max_speed", extruder) or 0, result.number("fan_min_speed", extruder) or 0)
    if fan_time is None or not slow or top <= 0 or fan_time > slow:
        return []
    skip = int(result.number("close_fan_the_first_x_layers", extruder) or 1)
    layers = [lay for lay in _printing_layers(result, extruder) if lay.index >= skip]
    seconds = off = 0.0
    for lay in layers:
        for (tool, role), (sec, weighted) in lay.tool_fan.items():
            if tool == extruder and role not in BRIDGE_ROLES:
                seconds += sec
                if weighted <= 0:
                    off += sec
    share = off / seconds if seconds else 0.0
    if seconds and share < 0.5:
        return []                       # the G-code shows the fan running after all (another fan setting wins)
    after = 60 if slow < 60 else int(slow) + 30
    return [_finding("fan_threshold", "warn", {"fan_time": _f(fan_time), "slow": _f(slow), "off": _f(share * 100, 0)},
                     [{"target": "filament", "key": "fan_cooling_layer_time", "before": _f(fan_time),
                       "after": str(after)}])]


def fan_roles(result, extruder):
    """{role: {seconds, fan (mean %), off (share of the time at 0 %)}} of the checked extruder's extruding moves, from
    the layer the part fan may run on (close_fan_the_first_x_layers), for the fan table of the check."""
    skip = int(result.number("close_fan_the_first_x_layers", extruder) or 0)
    cells = {}
    for lay in _printing_layers(result, extruder):
        if lay.index < skip:
            continue
        for (tool, role), (sec, weighted) in lay.tool_fan.items():
            if tool != extruder or not sec:
                continue
            cell = cells.setdefault(role, [0.0, 0.0, 0.0])
            cell[0] += sec
            cell[1] += weighted
            if weighted <= 0:
                cell[2] += sec
    return {role: {"seconds": round(sec, 1), "fan": round(weighted / sec, 1), "off": round(off / sec, 3)}
            for role, (sec, weighted, off) in cells.items() if sec and role in FLOW_ROLES}


def fan_settings(result, extruder):
    """The cooling settings the G-code was sliced with, for the line under the fan table."""
    out = {}
    for key in ("fan_min_speed", "fan_max_speed", "fan_cooling_layer_time", "slow_down_layer_time",
                "overhang_fan_speed", "overhang_fan_threshold", "close_fan_the_first_x_layers"):
        value = result.setting(key, extruder)
        if value not in (None, ""):
            out[key] = str(value).strip().strip('"')
    return out


def overhang_threshold(result, extruder, layers):
    """Overhangs printed with less than the bridge fan, because the threshold lets only the steepest ones have it."""
    threshold = result.number("overhang_fan_threshold", extruder)
    want = result.number("overhang_fan_speed", extruder)
    if threshold is None or threshold <= 50 or not want or not _on(result.setting("enable_overhang_bridge_fan", extruder) or "1"):
        return []
    seconds, mean = _fan_over(layers, extruder, ("overhang",))
    if seconds < BRIDGE_SECONDS or mean >= want - 5:
        return []
    weak = [lay for lay in layers if lay.fan(extruder, ("overhang",))[0] > 0 and lay.fan(extruder, ("overhang",))[1] < want - 5]
    return [_finding("overhang_threshold", "warn", {"threshold": _f(threshold, 0), "fan": _f(mean, 0),
                                                    "want": _f(want, 0), "seconds": _f(seconds, 0)},
                     [{"target": "filament", "key": "overhang_fan_threshold", "before": "%d%%" % threshold,
                       "after": "25%"}], layers=weak)]


def metrics(result, extruder):
    """The numbers the print journal keeps for each logged print and learns your limits from (higher = riskier):
    the p99 flow, the mean retractions per printing layer, the share of layers too short to cool."""
    roles = [stats for role, stats in result.tool_roles.get(extruder, {}).items() if role in FLOW_ROLES and stats.time]
    layers = _printing_layers(result, extruder)
    out = {"peak_flow": round(max((s.percentile(0.99) for s in roles), default=0.0), 2)}
    if layers:
        out["retractions"] = round(sum(lay.tool_retractions.get(extruder, 0) for lay in layers) / len(layers), 2)
        min_time = result.number("slow_down_layer_time", extruder)
        if min_time and min_time > 0 and len(layers) > 1:
            short = sum(1 for lay in layers[1:] if lay.time_feed < min_time * SHORT_LAYER)
            out["short_layers"] = round(short / (len(layers) - 1), 3)
    return out


def check(result, ctx):
    """Findings for a gcode.Result. ctx: {cls, measured ({canonical key: number}: the user's measurements for this
    filament, printer and nozzle), extruder (the one the checked filament prints from, 0 by default),
    spool_left_g or None, spool_label, cooling (bool: the optional cooling check), journal_limits (limits the
    print journal learned for this printer and material: [{metric, defect, limit, bad, total}])}. Flow statistics use only that extruder's moves. Peaks are the 99th
    percentile so a single short segment's rounding is no peak."""
    out = []
    cls = ctx.get("cls") or ""
    total = result.total_time() or 0.0
    extruder = int(ctx.get("extruder") or 0)
    roles = {r: stats for r, stats in result.tool_roles.get(extruder, {}).items()
             if r in FLOW_ROLES and stats.time > 0}
    printing = sum(stats.time for stats in roles.values())
    preset_mvs = result.number("filament_max_volumetric_speed", extruder)
    mine = dict(ctx.get("measured") or {})
    if ctx.get("measured_mvs") and "max_volumetric_speed" not in mine:
        mine["max_volumetric_speed"] = ctx["measured_mvs"]
    measured = mine.get("max_volumetric_speed")
    peak = max((stats.percentile(0.99) for stats in roles.values()), default=0.0)

    # 0. the print was sliced with other values than you measured: the profile is behind your measurements
    stale = []
    plate = (result.setting("curr_bed_type") or "").lower()
    for key, value in sorted(mine.items()):
        if key == "bed_temp" and plate and plate not in ("smooth pei plate", "high temp plate", "hot_plate"):
            continue
        for orca_key in APPLY_KEYS.get(key, ()):
            sliced = result.number(orca_key, extruder)
            if sliced is None and orca_key in FALLBACK:
                sliced = result.number(FALLBACK[orca_key], extruder)
            if sliced is None or not isinstance(value, (int, float)):
                continue
            if abs(sliced - value) > CLOSE.get(orca_key, 1e-6):
                stale.append({"target": "filament", "key": orca_key, "before": _f(sliced, 4), "after": _f(value, 4)})
    pa = result.setting("enable_pressure_advance", extruder)
    if mine.get("pressure_advance", 0) > 0 and str(pa).lower() in ("0", "false"):
        stale.append({"target": "filament", "key": "enable_pressure_advance", "before": "0", "after": "1"})
    # adaptive PA: your model belongs in the preset; without one, somebody else's must not override your value
    sliced_on = adaptive.is_on(result.setting(adaptive.SWITCH, extruder))
    model = adaptive.safe(mine.get("pa_model"))
    if model:
        if str(pa).lower() in ("0", "false") and not any(c["key"] == "enable_pressure_advance" for c in stale):
            stale.append({"target": "filament", "key": "enable_pressure_advance", "before": "0", "after": "1"})
        if not sliced_on:
            stale.append({"target": "filament", "key": adaptive.SWITCH, "before": "0", "after": "1"})
        now = adaptive.safe(result.setting(adaptive.MODEL, extruder))
        if now != model:
            stale.append({"target": "filament", "key": adaptive.MODEL, "before": adaptive.text(now) if now else "0,0,0",
                          "after": adaptive.text(model)})
    elif sliced_on and mine.get("pressure_advance", 0) > 0:
        out.append(_finding("pa_overridden", "warn", {"pa": _f(mine["pressure_advance"], 4)},
                            [{"target": "filament", "key": adaptive.SWITCH, "before": "1", "after": "0"}]))
    if stale:
        out.append(_finding("profile_behind", "warn", {"n": str(len(stale)),
                                                       "keys": ", ".join(c["key"] for c in stale)}, stale))

    # 1. the hotend asked for more than this filament melts (your max flow test)
    if measured and printing:
        per, above = _flow_time_above(roles, measured)
        share = above / printing
        if share >= SHARE_INFO:
            worst = max(per, key=per.get)
            changes = []        # the fix is the profile's own max flow, in "profile_behind" above
            out.append(_finding("flow_over_measured", "warn" if share >= SHARE_WARN else "info",
                                {"share": _f(share * 100), "measured": _f(measured), "peak": _f(peak),
                                 "role": worst, "preset": _f(preset_mvs) if preset_mvs else ""}, changes,
                                layers=[lay for lay in result.layers if lay.tool_peak_flow.get(extruder, 0) > measured]))
    # 2. no measurement and the print runs at the preset's limit: a max flow test is worth it
    elif preset_mvs and printing:
        _, above = _flow_time_above(roles, preset_mvs * NEAR_LIMIT)
        share = above / printing
        if share >= SHARE_WARN:
            # not a problem by itself (OrcaSlicer holds the flow there); worth it only while the limit is unchecked:
            # "accept" records the preset's limit as yours, a test measures it
            f = _finding("flow_at_limit", "info", {"share": _f(share * 100), "preset": _f(preset_mvs),
                                                   "peak": _f(peak)}, test="mvs",
                         layers=[lay for lay in result.layers if lay.tool_peak_flow.get(extruder, 0) > preset_mvs * NEAR_LIMIT])
            f["accept"] = {"max_volumetric_speed": preset_mvs}
            out.append(f)

    # 3. the spool has less left than the print needs
    mm, grams = result.filament_used()
    _, own_grams = result.filament_used(extruder)
    left = ctx.get("spool_left_g")
    total_grams = grams
    grams = own_grams
    if grams and left is not None:
        if grams > left:
            out.append(_finding("spool_short", "stop", {"need": _f(grams), "left": _f(left),
                                                        "spool": ctx.get("spool_label") or ""}))
        elif grams > left * 0.9:
            out.append(_finding("spool_tight", "warn", {"need": _f(grams), "left": _f(left),
                                                        "spool": ctx.get("spool_label") or ""}))

    # 4. many retractions on a material that strings or grinds
    limit = RETRACTIONS_PER_LAYER.get(cls)
    if limit and result.layers:
        busy = [lay for lay in result.layers if lay.tool_retractions.get(extruder, 0) > limit]
        if len(busy) >= max(3, len(result.layers) * 0.1):
            worst = max(busy, key=lambda lay: lay.tool_retractions[extruder])
            changes = []
            if (result.setting("reduce_crossing_wall") or "0") in ("0", "false"):
                changes = [{"target": "process", "key": "reduce_crossing_wall", "before": "0", "after": "1"}]
            out.append(_finding("retractions", "warn", {"layers": str(len(busy)), "max": str(worst.tool_retractions[extruder]),
                                                        "z": _f(worst.z or 0, 2), "cls": cls, "limit": str(limit)},
                                changes, layers=busy))

    # 5. a large first layer of a warping material with no brim
    if cls in WARPING and result.layers:
        first = result.layers[0]
        height = first.height or result.number("initial_layer_print_height") or 0.2
        area = first.tool_volume.get(extruder, 0.0) / height if height else 0.0
        brim = (result.setting("brim_type") or "").lower()
        if area >= BRIM_AREA_MM2 and brim in ("no_brim", "none", ""):
            out.append(_finding("warp_brim", "warn", {"area": _f(area / 100), "cls": cls},
                                [{"target": "process", "key": "brim_type", "before": brim or "no_brim",
                                  "after": "outer_only"}]))

    # 6. the part fan switched off by its own thresholds: OrcaSlicer runs it only on layers shorter than
    # fan_cooling_layer_time, so one at or below slow_down_layer_time leaves almost every layer without it
    out.extend(fan_threshold(result, extruder))

    # 7. optional: cooling
    if ctx.get("cooling"):
        out.extend(cooling(result, extruder, cls))

    # 8. optional: what your own logged prints say about this one
    if ctx.get("journal_limits"):
        values = metrics(result, extruder)
        for limit in ctx["journal_limits"]:
            value = values.get(limit["metric"])
            if value is not None and value >= limit["limit"]:
                out.append(_finding("journal_risk", "warn", {
                    "metric": limit["metric"], "defect": limit["defect"], "value": _f(value, 3),
                    "limit": _f(limit["limit"], 3), "bad": str(limit["bad"]), "total": str(limit["total"])}))

    order = {"stop": 0, "warn": 1, "info": 2}
    out.sort(key=lambda f: order[f["level"]])
    return {"findings": out, "time": total, "filament_g": total_grams, "filament_mm": mm, "peak_flow": round(peak, 2),
            "preset_mvs": preset_mvs, "measured_mvs": measured, "measured": mine, "layers": len(result.layers),
            "roles": {r: roles[r].as_dict() for r in FLOW_ROLES if r in roles},
            "fan_roles": fan_roles(result, extruder), "fan_settings": fan_settings(result, extruder),
            "pa_grid": adaptive.grid(result, extruder, [r for r in FLOW_ROLES if r not in BRIDGE_ROLES and r != "internal_bridge"])}
