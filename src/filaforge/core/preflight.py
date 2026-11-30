"""Checks a sliced print against what you measured for the filament, before it is printed.

Every finding carries the numbers it rests on: what the G-code does (gcode.Result) and the limit it is held to
(your measurement, the preset, the spool). A finding with a fix names the change in the same shape the defects
plan uses, so the page applies it the same way (one change, into an FF preset, kept in the history).

Levels: "stop" (the print will fail or run out), "warn" (likely to show), "info" (worth knowing).
"""

from .review import APPLY_KEYS

WARPING = ("ABS", "ASA", "PC", "PA")
# what a sliced setting falls back to when the filament leaves it empty ("nil")
FALLBACK = {"filament_retraction_length": "retraction_length", "filament_retraction_speed": "retraction_speed"}
# a sliced value this close to the measurement is the same
CLOSE = {"filament_flow_ratio": 0.005, "pressure_advance": 0.002, "filament_max_volumetric_speed": 0.25,
         "nozzle_temperature": 0.5, "hot_plate_temp": 0.5, "hot_plate_temp_initial_layer": 0.5,
         "filament_retraction_length": 0.02, "filament_retraction_speed": 0.5, "fan_min_speed": 0.5,
         "fan_max_speed": 0.5, "chamber_temperature": 0.5}
# features whose flow the hotend has to keep up with (skirt, ironing and the prime tower don't count)
FLOW_ROLES = ("outer_wall", "inner_wall", "overhang", "sparse_infill", "solid_infill", "top_surface",
              "bottom_surface", "bridge", "internal_bridge", "gap_infill", "support", "support_interface", "brim")
# share of print time above a limit that is worth a finding, and that makes it a warning
SHARE_INFO, SHARE_WARN = 0.01, 0.05
NEAR_LIMIT = 0.9              # flow within 10% of the preset's max: the hotend runs at its edge
RETRACTIONS_PER_LAYER = {"PETG": 40, "TPU": 25, "PA": 40}
BRIM_AREA_MM2 = 2500.0        # a first layer larger than 5 × 5 cm of a warping material


def _f(value, digits=1):
    text = ("%." + str(digits) + "f") % value
    return text.rstrip("0").rstrip(".") if "." in text else text


def _finding(code, level, vars=None, changes=None, test=None):
    out = {"code": code, "level": level, "vars": vars or {}}
    if changes:
        out["changes"] = changes
    if test:
        out["test"] = test
    return out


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


def check(result, ctx):
    """Findings for a gcode.Result. ctx: {cls, measured ({canonical key: number}: the user's measurements for this
    filament, printer and nozzle), extruder (the one the checked filament prints from, 0 by default),
    spool_left_g or None, spool_label}. Flow statistics use only that extruder's moves. Peaks are the 99th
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
                                 "role": worst, "preset": _f(preset_mvs) if preset_mvs else ""}, changes))
    # 2. no measurement and the print runs at the preset's limit: a max flow test is worth it
    elif preset_mvs and printing:
        _, above = _flow_time_above(roles, preset_mvs * NEAR_LIMIT)
        share = above / printing
        if share >= SHARE_WARN:
            # not a problem by itself (OrcaSlicer holds the flow there); worth it only while the limit is unchecked:
            # "accept" records the preset's limit as yours, a test measures it
            f = _finding("flow_at_limit", "info", {"share": _f(share * 100), "preset": _f(preset_mvs),
                                                   "peak": _f(peak)}, test="mvs")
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
                                changes))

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

    order = {"stop": 0, "warn": 1, "info": 2}
    out.sort(key=lambda f: order[f["level"]])
    return {"findings": out, "time": total, "filament_g": total_grams, "filament_mm": mm, "peak_flow": round(peak, 2),
            "preset_mvs": preset_mvs, "measured_mvs": measured, "measured": mine, "layers": len(result.layers),
            "roles": {r: roles[r].as_dict() for r in FLOW_ROLES if r in roles}}
