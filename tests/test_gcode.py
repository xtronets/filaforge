import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from filaforge.core import adaptive, gcode, preflight, process  # noqa: E402

AREA = math.pi * (1.75 / 2) ** 2


def fake_gcode(layers=5, speed=200.0, width=0.45, height=0.2, retract_per_layer=2, config=None, used_g=12.3,
               infill_speed=None, first_layer_fill=0.0):
    """OrcaSlicer-like G-code: each layer an outer wall square and an infill line, in relative E (M83)."""
    out = ["; HEADER_BLOCK_START", "; total layer number: %d" % layers, "; HEADER_BLOCK_END",
           "G90", "M83", "G1 Z0.4 F600", ";start gcode moves are not a layer", "G1 X0 Y0 E5 F300"]
    z = 0.0
    for n in range(layers):
        z += height
        out += [";LAYER_CHANGE", ";Z:%.2f" % z, ";HEIGHT:%.2f" % height, "G1 Z%.2f F600" % z]
        side = 20.0
        if n == 0 and first_layer_fill:          # a solid first layer: first_layer_fill mm of lines
            out += [";TYPE:Bottom surface", "G1 X0 Y100 F6000",
                    "G1 X%.1f Y100 E%.5f F6000" % (first_layer_fill, first_layer_fill * width * height / AREA)]
        out += [";TYPE:Outer wall", ";WIDTH:%.2f" % width, "G1 X10 Y10 F9000"]
        e = side * width * height / AREA
        for x, y in ((10 + side, 10), (10 + side, 10 + side), (10, 10 + side), (10, 10)):
            out.append("G1 X%.3f Y%.3f E%.5f F%d" % (x, y, e, speed * 60))
        for _ in range(retract_per_layer):
            out += ["G1 E-0.8 F2400", "G1 X50 Y50 F12000", "G1 E0.8 F2400"]
        out += [";TYPE:Sparse infill", ";WIDTH:0.45"]
        v = infill_speed or speed
        out.append("G1 X%.3f Y50 E%.5f F%d" % (50 + 30, 30 * 0.45 * height / AREA, v * 60))
    out += ["; filament used [mm] = 4100.5", "; filament used [g] = %.2f" % used_g,
            "; estimated printing time (normal mode) = 1h 2m 3s", "; CONFIG_BLOCK_START"]
    cfg = {"filament_diameter": "1.75", "filament_max_volumetric_speed": "24", "brim_type": "no_brim",
           "reduce_crossing_wall": "0"}
    cfg.update(config or {})
    out += ["; %s = %s" % kv for kv in cfg.items()]
    out.append("; CONFIG_BLOCK_END")
    return out


class GcodeTests(unittest.TestCase):
    def test_firmware_retractions_are_counted_per_extruder(self):
        lines = fake_gcode(retract_per_layer=45, config={"gcode_flavor": "klipper"})
        lines = ["G10" if line.startswith("G1 E-") else "G11" if line.startswith("G1 E0.8") else line
                 for line in lines]
        lines[lines.index(";LAYER_CHANGE") + 1:lines.index(";LAYER_CHANGE") + 1] = ["T1", "G10 P0 X5"]
        result = gcode.parse(lines)
        self.assertEqual(result.retractions, 225)
        self.assertEqual(result.layers[0].tool_retractions, {1: 45})
        findings = preflight.check(result, {"cls": "PETG", "extruder": 1})["findings"]
        self.assertIn("retractions", [finding["code"] for finding in findings])

    def test_flow_per_feature(self):
        r = gcode.parse(fake_gcode(speed=200.0, infill_speed=300.0))
        self.assertEqual(len(r.layers), 5)
        wall = r.role("outer_wall")
        self.assertAlmostEqual(wall.max_flow, 0.45 * 0.2 * 200, places=1)       # 18 mm³/s
        self.assertAlmostEqual(r.role("sparse_infill").max_flow, 0.45 * 0.2 * 300, places=1)
        self.assertEqual(r.retractions, 10)
        self.assertEqual(r.layers[0].retractions, 2)
        self.assertEqual(r.total_time(), 3723.0)
        self.assertEqual(r.filament_used(), (4100.5, 12.3))
        self.assertEqual(r.setting("filament_max_volumetric_speed"), "24")
        self.assertAlmostEqual(r.layers[2].z, 0.6, places=2)

    def test_known_diameter_and_absolute_e(self):
        lines = ["G90", "M82", "G92 E0", ";LAYER_CHANGE", ";Z:0.2", ";TYPE:Inner wall",
                 "G1 X0 Y0 F6000", "G1 X10 Y0 E%.5f F6000" % (10 * 0.45 * 0.2 / AREA),
                 "G1 X20 Y0 E%.5f" % (20 * 0.45 * 0.2 / AREA)]
        r = gcode.parse(lines, filament_diameter=1.75)
        self.assertAlmostEqual(r.role("inner_wall").max_flow, 0.45 * 0.2 * 100, places=2)
        self.assertAlmostEqual(r.role("inner_wall").length, 20.0, places=3)

    def test_several_filaments(self):
        lines = fake_gcode(config={
            "filament_settings_id": '"_local/spooler/Sunlu PLA+ Biały @Snapmaker U1";"Sunlu PLA+ FF";"Generic PLA"',
            "filament_max_volumetric_speed": "20,18,15"})
        lines = [l.replace("; filament used [g] = 12.30", "; filament used [g] = 0.00, 17.84, 0") for l in lines]
        lines.insert(5, "T1")
        r = gcode.parse(lines)
        self.assertEqual(r.values("filament_settings_id")[0], "_local/spooler/Sunlu PLA+ Biały @Snapmaker U1")
        self.assertEqual(r.setting("filament_settings_id", 1), "Sunlu PLA+ FF")
        self.assertEqual(r.used_extruders(), [1])
        self.assertEqual(r.filament_used(1)[1], 17.84)
        self.assertEqual(r.filament_used()[1], 17.84)
        self.assertEqual(r.number("filament_max_volumetric_speed", 1), 18.0)
        self.assertEqual(r.tools, {1})

    def test_arc(self):
        self.assertAlmostEqual(gcode._arc_length(10, 0, -10, 0, -10, 0, False), math.pi * 10, places=6)
        self.assertAlmostEqual(gcode._arc_length(10, 0, 0, 10, -10, 0, False), math.pi * 5, places=6)
        self.assertAlmostEqual(gcode._arc_length(10, 0, 0, 10, -10, 0, True), math.pi * 15, places=6)

    def test_duration(self):
        self.assertEqual(gcode.duration("1d 2h 3m 4s"), 93784.0)
        self.assertEqual(gcode.duration("45m 2s"), 2702.0)
        self.assertIsNone(gcode.duration("soon"))


class PreflightTests(unittest.TestCase):
    def codes(self, report):
        return {f["code"]: f for f in report["findings"]}

    def test_recalculation_preserves_u1_process_variants(self):
        config = {"layer_height": "0.2", "inner_wall_line_width": "0.45",
                  "inner_wall_speed": "100,600,250,600,100,600,250,600",
                  "outer_wall_line_width": "0.42", "outer_wall_speed": "200,500"}
        changes = process.fit_overrides(config, 0.4, 20, "PLA", "", {}, None)
        preset = process.preset("U1", "Test FF", ["Snapmaker U1"], changes)
        self.assertEqual(preset["inner_wall_speed"], "100,245,245,245,100,245,245,245")
        self.assertEqual(preset["outer_wall_speed"], "200,265")

    def test_flow_over_measured(self):
        r = gcode.parse(fake_gcode(speed=200.0, infill_speed=300.0))      # 18 and 27 mm³/s
        found = self.codes(preflight.check(r, {"cls": "PLA", "measured_mvs": 20.0}))
        f = found["flow_over_measured"]
        self.assertEqual(f["vars"]["role"], "sparse_infill")
        self.assertEqual(f["level"], "warn")
        # the fix is the profile's own limit, with any other measured value it lags behind
        behind = found["profile_behind"]["changes"]
        self.assertEqual([(c["key"], c["before"], c["after"]) for c in behind],
                         [("filament_max_volumetric_speed", "24", "20")])
        self.assertNotIn("flow_over_measured", self.codes(preflight.check(r, {"cls": "PLA", "measured_mvs": 30})))

    def test_flow_at_limit_without_measurement(self):
        r = gcode.parse(fake_gcode(speed=250.0))                            # 22.5 of 24
        found = self.codes(preflight.check(r, {"cls": "PLA"}))
        self.assertEqual(found["flow_at_limit"]["test"], "mvs")

    def test_flow_uses_selected_extruder_and_its_filament_diameter(self):
        second_area = math.pi * (2.85 / 2) ** 2
        lines = ["M83", ";LAYER_CHANGE", ";TYPE:Outer wall",
                 "G1 X100 E%.6f F6000" % (5 / AREA),
                 "T1", "G1 X110 E%.6f F6000" % (2.5 / second_area),
                 "; filament used [g] = 20, 2", ";CONFIG_BLOCK_START",
                 "; filament_diameter = 1.75,2.85", "; filament_max_volumetric_speed = 10,40",
                 ";CONFIG_BLOCK_END"]
        result = gcode.parse(lines)

        first = preflight.check(result, {"extruder": 0, "measured_mvs": 10})
        self.assertEqual(first["findings"], [])
        self.assertEqual(first["roles"]["outer_wall"]["p99_flow"], 5)
        second = preflight.check(result, {"extruder": 1, "measured_mvs": 20})
        finding = self.codes(second)["flow_over_measured"]
        self.assertEqual(finding["vars"]["share"], "100")
        self.assertEqual(second["roles"]["outer_wall"]["p99_flow"], 25)
        self.assertEqual(result.filament_used()[1], 22)

    def test_profile_behind_and_accept(self):
        r = gcode.parse(fake_gcode(speed=250.0, config={"filament_flow_ratio": "0.98", "pressure_advance": "0.04",
                                                         "filament_retraction_length": "nil",
                                                         "retraction_length": "0.8"}))
        ctx = {"cls": "PLA", "measured": {"flow_ratio": 0.95, "pressure_advance": 0.04, "retraction_length": 0.6}}
        found = self.codes(preflight.check(r, ctx))
        keys = {c["key"]: c for c in found["profile_behind"]["changes"]}
        self.assertEqual(sorted(keys), ["filament_flow_ratio", "filament_retraction_length"])
        self.assertEqual(keys["filament_retraction_length"]["before"], "0.8")      # the printer's, as sliced
        # at the preset's limit with no measurement: a way to vouch for it, and a test
        at = found["flow_at_limit"]
        self.assertEqual(at["accept"], {"max_volumetric_speed": 24.0})
        # measured at the same value as the preset: nothing to say about flow any more
        same = self.codes(preflight.check(r, {"cls": "PLA", "measured": {"max_volumetric_speed": 24}}))
        self.assertEqual(same, {})

    def test_spool(self):
        r = gcode.parse(fake_gcode(used_g=120))
        self.assertEqual(self.codes(preflight.check(r, {"cls": "PLA", "spool_left_g": 100}))["spool_short"]["level"],
                         "stop")
        self.assertIn("spool_tight", self.codes(preflight.check(r, {"cls": "PLA", "spool_left_g": 125})))
        self.assertEqual(self.codes(preflight.check(r, {"cls": "PLA", "spool_left_g": 500})), {})

    def test_retractions_and_brim(self):
        r = gcode.parse(fake_gcode(layers=10, retract_per_layer=45))
        found = self.codes(preflight.check(r, {"cls": "PETG"}))
        self.assertEqual(found["retractions"]["changes"][0]["key"], "reduce_crossing_wall")
        self.assertEqual([(r["first"], r["last"]) for r in found["retractions"]["layer_ranges"]], [(1, 10)])
        self.assertNotIn("retractions", self.codes(preflight.check(r, {"cls": "PLA"})))
        big = gcode.parse(fake_gcode(first_layer_fill=6000.0, speed=100))
        self.assertEqual(self.codes(preflight.check(big, {"cls": "ABS"}))["warp_brim"]["changes"][0]["after"],
                         "outer_only")
        self.assertNotIn("warp_brim", self.codes(preflight.check(big, {"cls": "PLA"})))
        braced = gcode.parse(fake_gcode(first_layer_fill=6000.0, speed=100, config={"brim_type": "outer_only"}))
        self.assertNotIn("warp_brim", self.codes(preflight.check(braced, {"cls": "ABS"})))

    def test_flow_layers_keep_gaps_and_exclude_other_tools_and_prime_tower(self):
        lines = ["M83"]
        for n, tool, role in [(1, 1, "Outer wall"), (2, 1, "Outer wall"), (3, 1, "Prime tower"),
                              (4, 0, "Outer wall"), (5, 1, "Outer wall")]:
            lines += [";LAYER_CHANGE", ";Z:%.2f" % (n * 0.2), "T%d" % tool, ";TYPE:" + role,
                      "G92 X0", "G1 X10 E1 F6000"]
        result = gcode.parse(lines)
        finding = self.codes(preflight.check(result, {"extruder": 1, "measured_mvs": 10}))["flow_over_measured"]
        self.assertEqual(finding["layer_ranges"], [
            {"first": 1, "last": 2, "z_first": 0.2, "z_last": 0.4},
            {"first": 5, "last": 5, "z_first": 1.0, "z_last": 1.0},
        ])

    def test_shared_temperatures_use_sliced_plate_and_declared_range(self):
        result = gcode.parse([
            "M83", ";LAYER_CHANGE", ";TYPE:Outer wall", "T0", "G1 X10 E1 F6000",
            "T1", "G1 X20 E1 F6000", ";LAYER_CHANGE", "G1 X30 E1 F6000",
            "; first_layer_bed_temperature = 85", "; CONFIG_BLOCK_START",
            "; curr_bed_type = Textured PEI Plate", "; textured_plate_temp_initial_layer = 60,85",
            "; textured_plate_temp = 60,62", "; hot_plate_temp_initial_layer = 35,110",
            "; support_chamber_temp_control = 1", "; activate_chamber_temp_control = 1,1",
            "; chamber_temperature = 35,50", "; CONFIG_BLOCK_END",
        ])
        contexts = [{"extruder": 0, "label": "PLA FF",
                     "bed_range": {"kind": "declared", "value": [50, 65], "label": "Manufacturer sheet"}},
                    {"extruder": 1, "label": "PETG FF", "bed_range": None}]
        bed, chamber = preflight.shared_temperatures(result, contexts)
        self.assertEqual((bed["setting"], bed["target"]), ("bed_first", 85))
        self.assertEqual([row["temp"] for row in bed["rows"]], [60, 85])
        self.assertTrue(bed["rows"][0]["outside"])
        self.assertEqual(bed["rows"][0]["source"], "Manufacturer sheet")
        self.assertEqual(chamber["setting"], "chamber")
        result.config["curr_bed_type"] = "Cool Plate"
        self.assertEqual([check["setting"] for check in preflight.shared_temperatures(result, contexts)], ["chamber"])
        result.config["print_sequence"] = "by object"
        self.assertEqual(preflight.shared_temperatures(result, contexts), [])


class AdaptivePaCheckTests(unittest.TestCase):
    MODEL = "0.04,3,1000\n0.035,8,1000\n0.03,8,5000"

    def codes(self, config, mine):
        r = gcode.parse(fan_gcode(config=dict({"enable_pressure_advance": "1", "pressure_advance": "0.04"}, **config)))
        return {f["code"]: f for f in preflight.check(r, {"cls": "PLA", "measured": mine})["findings"]}

    def test_foreign_model_over_a_measured_pa(self):
        on = {"adaptive_pressure_advance": "1", "adaptive_pressure_advance_model": '"%s"' % self.MODEL.replace("\n", "\\n")}
        found = self.codes(on, {"pressure_advance": 0.04})
        self.assertEqual(found["pa_overridden"]["changes"], [{"target": "filament", "key": "adaptive_pressure_advance",
                                                              "before": "1", "after": "0"}])
        self.assertNotIn("pa_overridden", self.codes({}, {"pressure_advance": 0.04}))
        self.assertNotIn("pa_overridden", self.codes(on, {}))
        model = adaptive.parse(self.MODEL)
        self.assertEqual(self.codes(on, {"pressure_advance": 0.04, "pa_model": model}), {})
        found = self.codes({"adaptive_pressure_advance": "0"}, {"pa_model": model})
        self.assertEqual([(c["key"], c["after"]) for c in found["profile_behind"]["changes"]],
                         [("adaptive_pressure_advance", "1"), ("adaptive_pressure_advance_model", self.MODEL)])

    def test_grid_from_the_print(self):
        r = gcode.parse(fan_gcode(config={"layer_height": "0.2", "line_width": "0.42", "nozzle_diameter": "0.4",
                                          "default_acceleration": "10000", "outer_wall_acceleration": "3000",
                                          "inner_wall_acceleration": "50%", "top_surface_acceleration": "500"}))
        grid = preflight.check(r, {"cls": "PLA"})["pa_grid"]
        self.assertEqual(grid["accels"], [1000, 5000, 10000])
        self.assertTrue(1 <= len(grid["speeds"]) <= 3 and max(grid["speeds"]) <= 250)
        self.assertEqual(len(grid["flows"]), len(grid["speeds"]))
        self.assertIsNone(preflight.check(gcode.parse(["G1 X1"]), {"cls": "PLA"})["pa_grid"])


if __name__ == "__main__":
    unittest.main()


def fan_gcode(fan_s=255, role="Outer wall", speed=200.0, layers=6, config=None):
    """fake_gcode with the part fan at fan_s (0..255) from the second layer and the wall printed as role."""
    lines = fake_gcode(layers=layers, speed=speed, config=config)
    out, seen = [], 0
    for line in lines:
        if line == ";TYPE:Outer wall":
            line = ";TYPE:" + role
        out.append(line)
        if line == ";LAYER_CHANGE":
            seen += 1
            if seen == 2:
                out.append("M106 S%d" % fan_s)
    return out


class CoolingTests(unittest.TestCase):
    def test_fan_per_feature(self):
        r = gcode.parse(fan_gcode(fan_s=128))
        seconds, mean = r.layers[0].fan(0)
        self.assertGreater(seconds, 0)
        self.assertEqual(mean, 0.0)                     # no M106 yet
        seconds, mean = r.layers[2].fan(0, ("outer_wall",))
        self.assertAlmostEqual(mean, 128 / 255 * 100, places=3)
        r = gcode.parse(fan_gcode() + ["M107"])
        self.assertAlmostEqual(r.layers[3].fan(0)[1], 100.0)
        # an aux fan (P2) is not the part fan
        r = gcode.parse([line.replace("M106 S255", "M106 P2 S255") for line in fan_gcode()])
        self.assertEqual(r.layers[3].fan(0)[1], 0.0)

    def test_short_layers_only_when_switched_on(self):
        r = gcode.parse(fan_gcode(config={"slow_down_layer_time": "8", "slow_down_min_speed": "20",
                                          "slow_down_for_layer_cooling": "1"}))
        self.assertNotIn("short_layers", [f["code"] for f in preflight.check(r, {"cls": "PLA"})["findings"]])
        found = {f["code"]: f for f in preflight.check(r, {"cls": "PLA", "cooling": True})["findings"]}
        short = found["short_layers"]
        self.assertEqual(short["vars"]["n"], "5")              # the first layer is not counted
        self.assertEqual(short["changes"], [{"target": "filament", "key": "slow_down_min_speed",
                                             "before": "20", "after": "10"}])
        self.assertEqual(short["layer_ranges"][0]["first"], 2)
        off = gcode.parse(fan_gcode(config={"slow_down_layer_time": "8", "slow_down_for_layer_cooling": "0"}))
        short = {f["code"]: f for f in preflight.check(off, {"cls": "PLA", "cooling": True})["findings"]}["short_layers"]
        self.assertEqual(short["changes"][0]["key"], "slow_down_for_layer_cooling")
        # layers long enough: nothing
        slow = gcode.parse(fan_gcode(speed=5.0, config={"slow_down_layer_time": "8"}))
        self.assertNotIn("short_layers", [f["code"] for f in preflight.check(slow, {"cls": "PLA", "cooling": True})["findings"]])

    def test_bridge_fan(self):
        cfg = {"overhang_fan_speed": "30", "enable_overhang_bridge_fan": "1", "close_fan_the_first_x_layers": "1"}
        r = gcode.parse(fan_gcode(fan_s=77, role="Bridge", speed=5.0, config=cfg))
        found = {f["code"]: f for f in preflight.check(r, {"cls": "PLA", "cooling": True})["findings"]}
        self.assertEqual(found["bridge_fan_low"]["vars"]["fan"], "30")
        self.assertEqual(found["bridge_fan_low"]["changes"], [{"target": "filament", "key": "overhang_fan_speed",
                                                               "before": "30", "after": "100"}])
        # PETG needs less; ABS is not checked for too little
        self.assertIn("bridge_fan_low", [f["code"] for f in preflight.check(r, {"cls": "PETG", "cooling": True})["findings"]])
        self.assertNotIn("bridge_fan_low", [f["code"] for f in preflight.check(r, {"cls": "ABS", "cooling": True})["findings"]])
        full = gcode.parse(fan_gcode(fan_s=255, role="Bridge", speed=5.0, config=cfg))
        self.assertNotIn("bridge_fan_low", [f["code"] for f in preflight.check(full, {"cls": "PLA", "cooling": True})["findings"]])

    def test_fan_on_warping_material(self):
        r = gcode.parse(fan_gcode(fan_s=255, config={"fan_max_speed": "80", "fan_min_speed": "40"}))
        found = {f["code"]: f for f in preflight.check(r, {"cls": "ABS", "cooling": True})["findings"]}
        self.assertEqual(found["fan_warping"]["changes"], [{"target": "filament", "key": "fan_max_speed",
                                                            "before": "80", "after": "50"}])
        self.assertNotIn("fan_warping", [f["code"] for f in preflight.check(r, {"cls": "PLA", "cooling": True})["findings"]])

    def test_metrics_and_journal_risk(self):
        r = gcode.parse(fake_gcode(retract_per_layer=3, config={"slow_down_layer_time": "8"}))
        m = preflight.metrics(r, 0)
        self.assertEqual(m["retractions"], 3.0)
        self.assertEqual(m["short_layers"], 1.0)
        self.assertGreater(m["peak_flow"], 0)
        limits = [{"metric": "retractions", "defect": "stringing", "limit": 2.5, "bad": 3, "total": 4}]
        found = {f["code"]: f for f in preflight.check(r, {"cls": "PETG", "journal_limits": limits})["findings"]}
        self.assertEqual(found["journal_risk"]["vars"]["defect"], "stringing")
        self.assertEqual(found["journal_risk"]["vars"]["value"], "3")
        limits[0]["limit"] = 4
        self.assertNotIn("journal_risk", [f["code"] for f in preflight.check(r, {"cls": "PETG", "journal_limits": limits})["findings"]])


class FanThresholdTests(unittest.TestCase):
    def test_fan_kept_off_by_its_thresholds(self):
        cfg = {"fan_cooling_layer_time": "4", "slow_down_layer_time": "12", "fan_min_speed": "20", "fan_max_speed": "50"}
        r = gcode.parse(fan_gcode(fan_s=0, config=cfg))
        found = {f["code"]: f for f in preflight.check(r, {"cls": "PA"})["findings"]}
        self.assertEqual(found["fan_threshold"]["vars"]["off"], "100")
        self.assertEqual(found["fan_threshold"]["changes"], [{"target": "filament", "key": "fan_cooling_layer_time",
                                                              "before": "4", "after": "60"}])
        # sane thresholds, or a preset that wants no fan, or a fan the G-code shows running: nothing
        for over in ({"fan_cooling_layer_time": "60"}, {"fan_min_speed": "0", "fan_max_speed": "0"}):
            r = gcode.parse(fan_gcode(fan_s=0, config=dict(cfg, **over)))
            self.assertNotIn("fan_threshold", [f["code"] for f in preflight.check(r, {"cls": "PA"})["findings"]])
        r = gcode.parse(fan_gcode(fan_s=128, config=cfg))
        self.assertNotIn("fan_threshold", [f["code"] for f in preflight.check(r, {"cls": "PA"})["findings"]])


class FanTableTests(unittest.TestCase):
    def test_fan_per_role_from_the_first_fan_layer(self):
        cfg = {"close_fan_the_first_x_layers": "1", "fan_max_speed": "50"}
        report = preflight.check(gcode.parse(fan_gcode(fan_s=128, config=cfg)), {"cls": "PLA"})
        wall = report["fan_roles"]["outer_wall"]
        self.assertAlmostEqual(wall["fan"], 50.2, places=1)
        self.assertEqual(wall["off"], 0.0)
        self.assertEqual(report["fan_settings"]["fan_max_speed"], "50")
        off = preflight.check(gcode.parse(fan_gcode(fan_s=0, config=cfg)), {"cls": "PLA"})["fan_roles"]["outer_wall"]
        self.assertEqual((off["fan"], off["off"]), (0.0, 1.0))

    def test_overhang_threshold(self):
        cfg = {"overhang_fan_threshold": "95%", "overhang_fan_speed": "60", "enable_overhang_bridge_fan": "1",
               "close_fan_the_first_x_layers": "1"}
        r = gcode.parse(fan_gcode(fan_s=51, role="Overhang wall", speed=5.0, config=cfg))
        found = {f["code"]: f for f in preflight.check(r, {"cls": "PA", "cooling": True})["findings"]}
        self.assertEqual(found["overhang_threshold"]["changes"], [{"target": "filament", "key": "overhang_fan_threshold",
                                                                   "before": "95%", "after": "25%"}])
        self.assertEqual(found["overhang_threshold"]["vars"]["fan"], "20")
        # the overhangs get the bridge fan, or the threshold is already low: nothing
        full = gcode.parse(fan_gcode(fan_s=153, role="Overhang wall", speed=5.0, config=cfg))
        low = gcode.parse(fan_gcode(fan_s=51, role="Overhang wall", speed=5.0, config=dict(cfg, overhang_fan_threshold="25%")))
        # too little overhang fan on PLA as well: one finding with both fixes
        weak = gcode.parse(fan_gcode(fan_s=51, role="Overhang wall", speed=5.0, config=dict(cfg, overhang_fan_speed="30")))
        found = {f["code"]: f for f in preflight.check(weak, {"cls": "PLA", "cooling": True})["findings"]}
        self.assertNotIn("bridge_fan_low", found)
        self.assertEqual([c["key"] for c in found["overhang_threshold"]["changes"]],
                         ["overhang_fan_threshold", "overhang_fan_speed"])
        for res in (full, low):
            self.assertNotIn("overhang_threshold", [f["code"] for f in preflight.check(res, {"cls": "PA", "cooling": True})["findings"]])
