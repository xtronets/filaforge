"""FilaForge's core: sources, merge, tested values, processes, bundle and Spoolman. No OrcaSlicer needed.
Run: python3 -m unittest discover -s tests"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from filaforge.core import adaptive, defects, habits, history, measured, merge, net, process, research, review, spoolman, writer
from filaforge.core.model import BASELINE, DECLARED, ESTIMATED, PRESET, TESTED, Identity, Observation
from filaforge.core.net import CannedFetcher, FetchError
from filaforge.core.sources import ofd, orca_presets, spoolmandb, tds
from filaforge.core.text import brand_key, match_score, split_material


class TextTests(unittest.TestCase):
    def test_materials(self):
        self.assertEqual(split_material("PLA+"), ("PLA", "PLA+"))
        self.assertEqual(split_material("PLA+", "Silk"), ("PLA", "PLA+ Silk"))
        self.assertEqual(split_material("PETG"), ("PETG", ""))
        self.assertEqual(split_material("PA6-CF")[0], "PA-CF")
        self.assertEqual(split_material("TPU 95A")[0], "TPU")

    def test_match(self):
        self.assertGreater(match_score("PLA+", "PLA+", "PLA"), 0.9)
        self.assertLess(match_score("PLA+", "Silk PLA+", "PLA"), match_score("PLA+", "PLA+", "PLA"))
        self.assertLess(match_score("PLA+", "PLA+ 2.0", "PLA"), match_score("PLA+", "PLA+", "PLA"))
        self.assertLess(match_score("", "High Speed PLA", "PLA"), match_score("", "PLA", "PLA"))
        self.assertEqual(brand_key("SUNLU"), brand_key("Sunlu 3D"))


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.fetcher = helpers.fetcher()

    def values(self, obs):
        return {o.key: o.value for o in obs}

    def test_ofd(self):
        obs, report, extra = ofd.lookup(self.fetcher, Identity("Sunlu", "PLA", "PLA+"))
        v = self.values(obs)
        self.assertEqual(v["nozzle_temp_range"], (205.0, 245.0))
        self.assertEqual(v["density"], 1.21)
        self.assertTrue(v["data_sheet"].startswith("https://media.sunlu.com/"))
        self.assertEqual(extra["orca_profile"], "SUNLU PLA+")
        self.assertTrue(all(o.kind == DECLARED for o in obs))
        obs, _, _ = ofd.lookup(self.fetcher, Identity("SUNLU", "PLA", "High Speed PLA"))
        self.assertEqual(self.values(obs)["nozzle_temp_range"], (210.0, 230.0))
        obs, report, _ = ofd.lookup(self.fetcher, Identity("Nobody", "PLA"))
        self.assertEqual(obs, [])
        self.assertTrue(report.ok)

    def test_ofd_offline(self):
        obs, report, _ = ofd.lookup(CannedFetcher({}), Identity("Sunlu", "PLA"))
        self.assertEqual(obs, [])
        self.assertFalse(report.ok)

    def test_ofd_products(self):
        names = {p["name"] for p in ofd.products(self.fetcher, "SUNLU")}
        self.assertIn("PLA+", names)
        self.assertIn("High Speed PLA", names)
        self.assertEqual(ofd.products(self.fetcher, "Nobody"), [])

    def test_spoolmandb(self):
        obs, report = spoolmandb.lookup(self.fetcher, Identity("Sunlu", "PLA", "Silk PLA+"))
        v = self.values(obs)
        self.assertEqual(v["nozzle_temp_range"], (210.0, 230.0))
        self.assertEqual(v["nozzle_temp"], 230.0)
        self.assertIn("Silk", report.message)

    def test_tds_sheets(self):
        found = tds.parse(helpers.tds_text("sunlu_plaplus.txt"))
        self.assertEqual(found["nozzle_temp_bands"], [(205.0, 215.0, 100.0), (215.0, 245.0, 200.0)])
        self.assertEqual(found["nozzle_temp_range"], (205.0, 245.0))
        self.assertEqual(found["bed_temp_range"], (50.0, 60.0))
        self.assertEqual(found["density"], 1.21)
        self.assertEqual(found["vitrification"], 54.0)      # Vicat, not the HDT line before it
        self.assertEqual(found["retraction_length"], 1.0)
        self.assertEqual(found["dry_temp"], 50.0)
        found = tds.parse(helpers.tds_text("sunlu_hspla.txt"))
        self.assertEqual(found["nozzle_temp_bands"], [(210.0, 230.0, 250.0)])
        self.assertEqual(found["density"], 1.28)

    def test_tds_other_layouts(self):
        found = tds.parse("Printing Temperature: 190 – 220 °C\nBed temperature 50-60°C\nPrint speed 40-100 mm/s\n"
                          "Density: 1.24 g/cm³\nDrying: 55°C for 4-6 hours\nCooling fan 100%\n")
        self.assertEqual(found["nozzle_temp_range"], (190.0, 220.0))
        self.assertEqual(found["print_speed_max"], 100.0)
        self.assertEqual(found["dry_time"], 6.0)
        found = tds.parse("Nozzle temperature 230±10 °C\nHeated bed: 80 °C\nVicat softening point (ISO 306) 82 °C\n"
                          "Max volumetric speed 18 mm³/s")
        self.assertEqual(found["nozzle_temp_range"], (220.0, 240.0))
        self.assertEqual(found["bed_temp"], 80.0)
        self.assertEqual(found["vitrification"], 82.0)
        self.assertEqual(found["max_volumetric_speed"], 18.0)
        self.assertEqual(tds.parse("nothing here"), {})

    def test_tds_pdf(self):
        """A real PDF goes through the vendored pypdf (the maker sheets are kept out of the repository)."""
        pdf = make_pdf(["Printing temperature 200-220 C", "Bed temperature 60 C"])
        obs, report = tds.from_bytes(pdf, "sheet", "x.pdf")
        v = {o.key: o.value for o in obs}
        self.assertEqual(v.get("nozzle_temp_range"), (200.0, 220.0), report.message)
        self.assertEqual(v.get("bed_temp"), 60.0)
        local = "/mnt/user-data/uploads/Downloads/filaforge_test_sunlu_plaplus.pdf"
        if os.path.exists(local):
            with open(local, "rb") as f:
                obs, _ = tds.from_bytes(f.read(), "sheet", local)
            self.assertEqual({o.key: o.value for o in obs}["density"], 1.21)

    def test_orca_presets(self):
        presets = helpers.orca_presets()
        vendor, score, generic = orca_presets.pick(presets, Identity("Sunlu", "PLA", "PLA+"), "SUNLU PLA+")
        self.assertEqual(vendor["name"], "SUNLU PLA+ @System")
        self.assertEqual(generic["name"], "Generic PLA @K1C-all")       # the printer's own generic
        vendor, _, generic = orca_presets.pick(presets, Identity("Sunlu", "PLA", "High Speed PLA"))
        self.assertIsNone(vendor)
        self.assertEqual(generic["name"], "Generic PLA High Speed @System")
        vendor, _, _ = orca_presets.pick(presets, Identity("Sunlu", "PLA", "Silk PLA+"))
        self.assertEqual(vendor["name"], "SUNLU Silk PLA+ @System")
        incompatible = [dict(p, compatible=False) for p in presets]
        self.assertEqual(orca_presets.pick(incompatible, Identity("Sunlu", "PLA"))[::2], (None, None))


def make_pdf(lines):
    """A one-page PDF with these lines of text, with a correct cross-reference table."""
    text = " ".join("(%s) Tj 0 -20 Td" % line for line in lines)
    stream = ("BT /F1 12 Tf 20 150 Td %s ET" % text).encode("latin-1")
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream",
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, xref)
    return out


class MergeTests(unittest.TestCase):
    def obs(self, key, value, kind, source, weight=0.5):
        return Observation(key, value, kind, source, source, "", weight)

    def test_tested_wins(self):
        picks = merge.merge([self.obs("nozzle_temp", 215, DECLARED, "tds", 0.95),
                             self.obs("nozzle_temp", 225, TESTED, "user", 1.0)])
        self.assertEqual(picks["nozzle_temp"].value, 225)
        self.assertEqual(picks["nozzle_temp"].confidence(), "high")

    def test_preset_outside_range_is_replaced(self):
        picks = merge.merge([self.obs("nozzle_temp_range", (230.0, 250.0), DECLARED, "ofd", 0.85),
                             self.obs("nozzle_temp", 220, PRESET, "orca", 0.8)])
        self.assertEqual(picks["nozzle_temp"].kind, ESTIMATED)
        self.assertEqual(picks["nozzle_temp"].value, 240.0)

    def test_band_by_speed(self):
        bands = [(205.0, 215.0, 100.0), (215.0, 245.0, 200.0)]
        obs = [self.obs("nozzle_temp_bands", bands, DECLARED, "tds", 0.95),
               self.obs("nozzle_temp_range", (205.0, 245.0), DECLARED, "tds", 0.95),
               self.obs("nozzle_temp", 210, DECLARED, "spoolmandb", 0.6)]
        self.assertEqual(merge.merge(obs, typical_speed=80)["nozzle_temp"].value, 210)
        fast = merge.merge(obs, typical_speed=300)["nozzle_temp"]
        self.assertEqual(fast.value, 225.0)
        self.assertIn("215-245", fast.note)

    def test_flow_estimate_and_generic(self):
        picks = merge.merge([self.obs("print_speed_max", 250.0, DECLARED, "tds", 0.95),
                             self.obs("max_volumetric_speed", 12.0, BASELINE, "generic", 0.3)])
        self.assertEqual(picks["max_volumetric_speed"].kind, ESTIMATED)
        self.assertAlmostEqual(picks["max_volumetric_speed"].value, 20.4, places=1)

    def test_settings(self):
        picks = merge.merge([self.obs("nozzle_temp_range", (205.0, 245.0), DECLARED, "ofd", 0.85),
                             self.obs("nozzle_temp", 220.0, PRESET, "orca", 0.8),
                             self.obs("flow_ratio", 0.95, BASELINE, "generic", 0.3),
                             self.obs("pressure_advance", 0.04, TESTED, "user", 1.0),
                             self.obs("retraction_length", 1.0, DECLARED, "tds", 0.95)])
        rows = {r["orca_key"]: r for r in merge.orca_settings(picks, {"nozzle_temperature": "220,220"})}
        self.assertEqual(rows["nozzle_temperature"]["value"], "220")
        self.assertFalse(rows["nozzle_temperature"]["apply"])                 # already the base's
        self.assertEqual(rows["nozzle_temperature_initial_layer"]["value"], "225")
        self.assertNotIn("filament_flow_ratio", rows)                         # generic: the base has it
        self.assertEqual(rows["enable_pressure_advance"]["value"], "1")
        self.assertNotIn("filament_retraction_length", rows)                  # declared only: not tuned


class ResearchTests(unittest.TestCase):
    def test_full(self):
        sheet = "https://media.sunlu.com/prod/20260618/65301701781747847057.pdf?filename=TDS"
        text = helpers.tds_text("sunlu_plaplus.txt").encode("utf-8")
        fetcher = helpers.fetcher({sheet: b"<html><body><pre>" + text + b"</pre></body></html>"})
        ident = research.identity_from({"vendor": "Sunlu", "material": "PLA+", "color_hex": "ffffff"})
        result = research.run(ident, helpers.orca_presets(), fetcher, {"inner_wall_speed": "300"},
                              merge.measured_observations({"flow_ratio": 0.98}))
        rows = {r["orca_key"]: r for r in result["settings"]}
        self.assertEqual(result["base"], {"name": "SUNLU PLA+ @System", "kind": "vendor"})
        self.assertEqual(rows["filament_flow_ratio"]["value"], "0.98")
        self.assertEqual(rows["filament_flow_ratio"]["kind"], TESTED)
        self.assertEqual(rows["filament_density"]["value"], "1.21")
        self.assertEqual(rows["temperature_vitrification"]["value"], "54")
        self.assertEqual(result["identity"]["colour"], "#ffffff")
        self.assertEqual([r["source"] for r in result["reports"]], ["ofd", "spoolmandb", "orca", "tds", "tested"])
        json.dumps(result)   # the page gets it as JSON

    def test_offline(self):
        result = research.run(Identity("Sunlu", "PLA", "PLA+"), helpers.orca_presets(), CannedFetcher({}),
                              use_online=False)
        self.assertEqual(result["base"]["name"], "SUNLU PLA+ @System")
        self.assertEqual([r["source"] for r in result["reports"]], ["orca"])

    def test_own_preset(self):
        sunlu = next(p for p in helpers.orca_presets() if p["name"] == "SUNLU PLA+ @System")
        config = dict(sunlu["config"], filament_flow_ratio="0.95", nozzle_temperature="215",
                      default_filament_colour='"#1E4FD8"')
        own = {"name": "_local/spooler/Sunlu PLA+ Niebieski @Creality K1C", "vendor": "Sunlu", "type": "PLA",
               "is_system": False, "compatible": True, "config": config}
        ident = research.identity_from(orca_presets.identity_of(own))
        self.assertEqual((ident.brand, ident.material, ident.product, ident.colour), ("Sunlu", "PLA", "PLA+", "#1E4FD8"))
        result = research.run(ident, helpers.orca_presets(), CannedFetcher({}), use_online=False, own=own)
        self.assertEqual(result["base"], {"name": own["name"], "kind": "own"})
        self.assertEqual([r["source"] for r in result["reports"]], ["orca", "own"])
        rows = {r["orca_key"]: r for r in result["settings"]}
        # the user's own value beats the maker's preset, and equals the base, so nothing to change
        self.assertEqual(rows["filament_flow_ratio"]["value"], "0.95")
        self.assertEqual(result["picks"]["flow_ratio"]["source"], "own")

    def test_identity_of_presets(self):
        cases = [
            ("Elegoo Rapid PETG Black", "Elegoo", "PETG", ("Elegoo", "PETG", "Rapid PETG")),
            ("eSUN PLA+ Biały", "", "PLA", ("eSUN", "PLA", "PLA+")),
            ("PLA Silk złoty", "Generic", "PLA", ("Generic", "PLA", "PLA Silk")),
            ("Generic PETG @Creality K1C", "Generic", "PETG", ("Generic", "PETG", "")),
            ("Bambu PLA Basic @BBL X1C", "Bambu Lab", "PLA", ("Bambu Lab", "PLA", "PLA Basic")),
        ]
        for name, vendor, kind, want in cases:
            got = orca_presets.identity_of({"name": name, "vendor": vendor, "type": kind, "config": {}})
            self.assertEqual((got["brand"], got["material"], got["product"]), want, name)


class MeasuredTests(unittest.TestCase):
    def test_store(self):
        with tempfile.TemporaryDirectory() as folder:
            store = measured.Store(folder)
            ident = Identity("SUNLU", "PLA", "PLA+")
            store.set(ident, "*", {"flow_ratio": "0,98", "pressure_advance": ""})
            store.set(ident, "Creality K1C", {"pressure_advance": 0.04})
            self.assertEqual(store.get(Identity("Sunlu", "PLA", "PLA+"), "Creality K1C", 0.4, "Creality K1C 0.4 nozzle"),
                             {"flow_ratio": 0.98, "pressure_advance": 0.04})
            self.assertEqual(store.get(ident, "Snapmaker U1 (0.4 nozzle)"), {"flow_ratio": 0.98})
            with self.assertRaises(ValueError):
                store.set(ident, "*", {"flow_ratio": 3})
            store.set(ident, "*", {})
            self.assertEqual(store.get(ident, "Snapmaker U1"), {})

    def test_per_nozzle(self):
        with tempfile.TemporaryDirectory() as folder:
            store = measured.Store(folder)
            ident = Identity("SUNLU", "PLA", "PLA+")
            # saved before 0.3.1: max flow at the top of the section, measured on a 0.4 mm nozzle
            store.set(ident, "Creality K1C", {"max_volumetric_speed": 20, "flow_ratio": 0.97})
            self.assertEqual(store.get(ident, "Creality K1C", 0.4), {"max_volumetric_speed": 20, "flow_ratio": 0.97})
            self.assertEqual(store.get(ident, "Creality K1C", 0.6), {"flow_ratio": 0.97})
            # a 0.6 mm nozzle gets its own; the 0.4 mm value stays
            store.set(ident, "Creality K1C", {"max_volumetric_speed": 28, "pressure_advance": 0.02,
                                              "flow_ratio": 0.97}, nozzle=0.6)
            self.assertEqual(store.get(ident, "Creality K1C", 0.6),
                             {"max_volumetric_speed": 28, "pressure_advance": 0.02, "flow_ratio": 0.97})
            self.assertEqual(store.get(ident, "Creality K1C", "0.40"), {"max_volumetric_speed": 20, "flow_ratio": 0.97})
            # a 0.4 mm save moves the old value under its nozzle
            store.set(ident, "Creality K1C", {"max_volumetric_speed": 21, "flow_ratio": 0.97}, nozzle=0.4)
            section = store.sections(ident)["Creality K1C"]
            self.assertEqual((section["_nozzle"]["0.4"], "max_volumetric_speed" in section),
                             ({"max_volumetric_speed": 21}, False))
            self.assertEqual(store.get(ident, "Creality K1C", 0.6)["max_volumetric_speed"], 28)
            self.assertEqual(measured.nozzle_tag("0,6"), "0.6")


class SpoolmanTests(unittest.TestCase):
    FILAMENT = {"id": 46, "name": "Biały", "material": "PLA+", "vendor": {"name": "Sunlu"},
                "extra": {"orca_settings": json.dumps(json.dumps({"*": {"nozzle_temperature_range_low": 190},
                                                                  "K1C": {"filament_flow_ratio": 0.98,
                                                                          "pressure_advance": 0.04}})),
                          "orca_max_volumetric_speed": "18"}}

    def test_read(self):
        data = spoolman.settings_of(self.FILAMENT)
        self.assertEqual(data["K1C"]["pressure_advance"], 0.04)
        tested = {o.key: o.value for o in spoolman.tested(self.FILAMENT, "Creality K1C 0.4 nozzle", "K1C")}
        self.assertEqual(tested, {"flow_ratio": 0.98, "pressure_advance": 0.04, "max_volumetric_speed": 18.0})
        self.assertEqual({o.key for o in spoolman.tested(self.FILAMENT, "Snapmaker U1")}, {"max_volumetric_speed"})
        self.assertIsNone(spoolman.settings_of({"extra": {"orca_settings": '"[1]"'}}))

    def test_add_missing(self):
        data = spoolman.settings_of(self.FILAMENT)
        merged, added, kept = spoolman.add_missing(data, "Creality K1C", {"filament_flow_ratio": "1",
                                                                         "nozzle_temperature": "220",
                                                                         "nozzle_temperature_range_low": "205"})
        self.assertEqual(added, ["filament_flow_ratio", "nozzle_temperature"])
        self.assertEqual(kept, ["nozzle_temperature_range_low"])
        self.assertEqual(merged["K1C"], {"filament_flow_ratio": 0.98, "pressure_advance": 0.04})  # untouched
        self.assertEqual(merged["Creality K1C"]["filament_flow_ratio"], "1")    # its own section, the K1C one
        self.assertNotIn("Creality K1C", data)                                  # the input is not changed

    def test_write(self):
        calls = []
        fresh = json.loads(json.dumps(self.FILAMENT))

        class Response:
            def __init__(self, body):
                self.body = body

            def read(self):
                return json.dumps(self.body).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(request, timeout):
            calls.append((request.get_method(), request.full_url, request.data))
            if request.full_url.endswith("field/filament"):
                return Response([{"key": "orca_settings"}])
            return Response(fresh if request.get_method() == "GET" else {})

        client = spoolman.Client("192.168.1.2:7912", opener)
        result = client.write_settings(46, "*", {"filament_max_volumetric_speed": "18", "filament_density": "1.21",
                                                 "nozzle_temperature_range_low": "5"})
        self.assertEqual((result["added"], result["differs"]), (["filament_max_volumetric_speed"],
                                                                ["nozzle_temperature_range_low"]))
        method, url, body = calls[-1]
        self.assertEqual((method, url), ("PATCH", "http://192.168.1.2:7912/api/v1/filament/46"))
        extra = json.loads(body)["extra"]
        self.assertEqual(extra["orca_max_volumetric_speed"], "18")              # every other field goes back
        written = json.loads(json.loads(extra["orca_settings"]))
        self.assertEqual(written["*"], {"nozzle_temperature_range_low": 190, "filament_max_volumetric_speed": "18"})
        # asked to overwrite: the differing value is replaced, a same one isn't written again
        fresh["extra"]["orca_settings"] = extra["orca_settings"]
        result = client.write_settings(46, "*", {"nozzle_temperature_range_low": "200",
                                                 "filament_max_volumetric_speed": "18.0"},
                                       overwrite=["nozzle_temperature_range_low", "filament_max_volumetric_speed"])
        self.assertEqual((result["replaced"], result["same"]), (["nozzle_temperature_range_low"],
                                                               ["filament_max_volumetric_speed"]))
        written = json.loads(json.loads(json.loads(calls[-1][2])["extra"]["orca_settings"]))
        self.assertEqual(written["*"]["nozzle_temperature_range_low"], "200")
        # nothing new and nothing to replace: no PATCH
        before = len(calls)
        fresh["extra"]["orca_settings"] = json.loads(calls[-1][2])["extra"]["orca_settings"]
        result = client.write_settings(46, "*", {"nozzle_temperature_range_low": "200"})
        self.assertEqual(result["same"], ["nozzle_temperature_range_low"])
        self.assertFalse([c for c in calls[before:] if c[0] == "PATCH"])

        values = {"nozzle_temperature_range_low": "210"}
        expected = spoolman.settings_snapshot(spoolman.settings_of(fresh), "*", values)
        fresh["extra"]["orca_settings"] = json.dumps({"*": {"nozzle_temperature_range_low": "205"}})
        before = len(calls)
        with self.assertRaisesRegex(spoolman.SpoolmanError, "^sp_plan_stale$"):
            client.write_settings(46, "*", values, overwrite=list(values), expected=expected)
        self.assertFalse([c for c in calls[before:] if c[0] == "PATCH"])

    def test_merge_model_section_wins(self):
        data = spoolman.settings_of(self.FILAMENT)
        r = spoolman.merge_settings(data, "K1C", {"filament_flow_ratio": "0.98", "pressure_advance": "0.05",
                                                  "nozzle_temperature_range_low": "200"},
                                    overwrite=["pressure_advance", "nozzle_temperature_range_low"])
        self.assertEqual((r["same"], r["replaced"]), (["filament_flow_ratio"],
                                                      ["pressure_advance", "nozzle_temperature_range_low"]))
        self.assertEqual(r["data"]["K1C"]["nozzle_temperature_range_low"], "200")   # in the model's section
        self.assertEqual(r["data"]["*"]["nozzle_temperature_range_low"], 190)       # "*" left for other printers


class ProcessTests(unittest.TestCase):
    def test_acceleration_floor_cannot_override_machine_limits(self):
        config = {"outer_wall_acceleration": "3000", "travel_acceleration": "2000"}
        changes = process.fit(config, 0.4, 20, "PLA", machine={"accel": 300, "travel_accel": 400})
        actual = {change["key"]: change["new"] for change in changes}
        self.assertEqual(actual, {"outer_wall_acceleration": 300, "travel_acceleration": 400})

    # OrcaSlicer's "0.20mm Standard @Creality K1C", as it resolves
    CONFIG = {"layer_height": "0.2", "initial_layer_print_height": "0.2", "line_width": "0.42",
              "outer_wall_line_width": "0.42", "inner_wall_line_width": "0.45", "sparse_infill_line_width": "0.45",
              "outer_wall_speed": "200", "inner_wall_speed": "300", "sparse_infill_speed": "270",
              "top_surface_speed": "200", "initial_layer_speed": "50", "initial_layer_line_width": "0.5",
              "gap_infill_speed": "250", "bridge_speed": "25", "internal_bridge_speed": "150%",
              "scarf_joint_speed": "100%", "small_perimeter_speed": "50%", "thick_bridges": "0", "bridge_flow": "0.9",
              "default_acceleration": "10000", "outer_wall_acceleration": "3000", "inner_wall_acceleration": "3000",
              "top_surface_acceleration": "2000", "sparse_infill_acceleration": "100%", "bridge_acceleration": "50%",
              "travel_acceleration": "10000", "initial_layer_acceleration": "1000"}

    def changes(self, *a, **k):
        return {c["key"]: c for c in process.fit(self.CONFIG, 0.4, *a, **k)}

    def test_flow_limit(self):
        changes = self.changes(12, "PLA")
        # 12 mm³/s through 0.45 x 0.2 mm (0.0814 mm²) is 147 mm/s
        self.assertEqual(changes["inner_wall_speed"]["new"], 147)
        self.assertEqual(changes["inner_wall_speed"]["reasons"][0]["code"], "flow")
        self.assertEqual(changes["gap_infill_speed"]["new"], 159)   # solid infill width, here the 0.42 default
        self.assertNotIn("initial_layer_speed", changes)
        self.assertNotIn("small_perimeter_speed", changes)        # 50% of the outer wall follows it by itself
        self.assertEqual(changes["scarf_joint_speed"]["base"], 200)  # 100% of the outer wall, written in mm/s

    def test_relative_values(self):
        self.assertEqual(process.resolved(self.CONFIG, "internal_bridge_speed"), 37.5)
        self.assertEqual(process.resolved(self.CONFIG, "bridge_acceleration"), 1500)
        self.assertEqual(process.resolved(self.CONFIG, "sparse_infill_acceleration"), 10000)

    def test_accelerations(self):
        changes = self.changes(30, "PLA")
        # 25 mm/s reached in 25 ms: 1000 mm/s², under the 1500 (50% of 3000) the process had
        self.assertEqual(changes["bridge_acceleration"]["new"], 1000)
        self.assertEqual(changes["bridge_acceleration"]["group"], "accel")
        capped = self.changes(30, "PLA", machine={"accel": 5000, "travel_accel": 8000, "speed": 250})
        self.assertEqual(capped["default_acceleration"]["new"], 5000)
        self.assertEqual(capped["travel_acceleration"]["new"], 8000)
        self.assertEqual(capped["inner_wall_speed"]["new"], 250)
        tpu = self.changes(3.6, "TPU")
        self.assertEqual(tpu["outer_wall_acceleration"]["new"], 1500)
        self.assertLessEqual(tpu["inner_wall_speed"]["new"], 60)

    def test_materials_and_variants(self):
        petg = self.changes(30, "PETG")
        self.assertEqual(petg["outer_wall_speed"]["new"], 140)
        small = self.changes(30, "PLA", variant="small")
        self.assertEqual(small["outer_wall_speed"]["new"], 140)
        self.assertEqual(small["outer_wall_acceleration"]["new"], 1800)
        self.assertEqual(process.material_class("PLA+", "Silk"), "SILK")
        self.assertEqual(process.width_mm("110%", 0.4), 0.44)
        self.assertEqual(process.variant_for([(20, 30), (35, 10)]), "small")
        self.assertEqual(process.variant_for([(20, 30), (120, 10)]), "standard")
        self.assertEqual(process.variant_for([]), "standard")
        self.assertIn("bridge speed", process.describe({"code": "bridge_ramp", "speed": 25, "seconds": 0.025}))

    def test_preset(self):
        changes = process.fit(self.CONFIG, 0.4, 12, "PLA")
        name = process.process_name("0.20mm Standard @Creality K1C", "Sunlu PLA+")
        self.assertEqual(name, "0.20mm Standard Sunlu PLA+")
        p = process.preset("0.20mm Standard @Creality K1C", name, ["Creality K1C 0.4 nozzle"], changes)
        self.assertEqual(p["inherits"], "0.20mm Standard @Creality K1C")
        self.assertEqual(p["inner_wall_speed"], "147")
        self.assertEqual(p["bridge_acceleration"], "1000")
        self.assertEqual(writer.problem(p), "")


class HabitTests(unittest.TestCase):
    CONFIG = ProcessTests.CONFIG

    def changes(self, *a, **k):
        return {c["key"]: c for c in process.fit(self.CONFIG, 0.4, *a, **k)}

    def test_petg_bridges(self):
        petg, pla = self.changes(30, "PETG"), self.changes(30, "PLA")
        self.assertEqual(petg["bridge_speed"]["new"], 20)                 # 25 x 0.8
        self.assertEqual(petg["internal_bridge_speed"]["new"], 30)        # 150% of 25 = 37.5, x 0.8
        self.assertEqual(petg["bridge_acceleration"]["new"], 800)         # 20 mm/s reached in 25 ms
        self.assertNotIn("bridge_speed", pla)

    def test_user_table(self):
        table = habits.table({"PETG": {"outer": "0,5", "bridge": None}, "PLA": {"bridge_fan": None},
                              "XYZ": {"outer": 0.1}, "ABS": {"outer": 7, "nope": 1, "chamber": "hot"}})
        self.assertEqual(table["PETG"]["outer"], 0.5)
        self.assertNotIn("bridge", table["PETG"])                         # cleared: bridges at full speed
        self.assertNotIn("bridge_fan", table["PLA"])
        self.assertEqual(table["ABS"]["outer"], 1.0)                      # factors only lower
        self.assertEqual(table["ABS"]["chamber"], 45)                     # not a number: default kept
        changes = {c["key"]: c for c in process.fit(self.CONFIG, 0.4, 30, "PETG", table=table)}
        self.assertEqual(changes["outer_wall_speed"]["new"], 100)
        self.assertNotIn("bridge_speed", changes)
        self.assertEqual(habits.clean_overrides({"PETG": {"outer": 0.7, "top": 0.6}}), {"PETG": {"top": 0.6}})
        self.assertEqual(habits.material_class("PETG-CF"), "PETG")
        self.assertEqual(habits.material_class("PA6-CF"), "PA")

    def test_enclosure_warnings(self):
        row = habits.table()["ASA"]
        self.assertEqual(habits.warnings("ASA", row, {"name": "K1C"})[0]["code"], "enclosure")
        self.assertEqual(habits.warnings("ASA", row, {"name": "K1C"}, ["K1C"])[0]["code"], "chamber_passive")
        self.assertEqual(habits.warnings("ASA", row, {"name": "X1C", "chamber_control": True}), [])
        self.assertEqual(habits.warnings("PLA", habits.table()["PLA"], {"name": "K1C"}), [])

    def test_filament_estimates(self):
        ident = Identity("Sunlu", "ABS")
        row = habits.table()["ABS"]
        generic = [Observation("bridge_fan", 100.0, BASELINE, "generic", "Generic ABS"),
                   Observation("fan_off_layers", 1.0, BASELINE, "generic", "Generic ABS")]
        base = {"overhang_fan_speed": "100", "close_fan_the_first_x_layers": "1", "chamber_temperature": "0"}
        open_obs = research.habit_observations(ident, row, "ABS", chamber_control=False)
        self.assertNotIn("chamber_temp", {o.key for o in open_obs})                    # no chamber to heat
        self.assertTrue({"bridge_fan", "fan_off_layers", "fan_max", "aux_fan"} <= {o.key for o in open_obs})
        rows = {r["orca_key"]: r for r in merge.orca_settings(merge.merge(generic + open_obs), base)}
        self.assertEqual((rows["overhang_fan_speed"]["value"], rows["overhang_fan_speed"]["kind"]), ("50", ESTIMATED))
        self.assertTrue(rows["close_fan_the_first_x_layers"]["apply"])
        self.assertNotIn("activate_chamber_temp_control", rows)
        heated = research.habit_observations(ident, row, "ABS", chamber_control=True)
        rows = {r["orca_key"]: r for r in merge.orca_settings(merge.merge(generic + heated), base, chamber_control=True)}
        self.assertEqual(rows["chamber_temperature"]["value"], "45")
        self.assertEqual(rows["activate_chamber_temp_control"]["value"], "1")
        # a preset made for the filament says otherwise: it wins over the rule of thumb
        vendor = [Observation("bridge_fan", 80.0, PRESET, "orca", "Sunlu ABS")]
        rows = {r["orca_key"]: r for r in merge.orca_settings(merge.merge(generic + vendor + heated), base)}
        self.assertEqual(rows["overhang_fan_speed"]["value"], "80")
        self.assertIsNone(writer.problem(writer.filament_preset("X", {"overhang_fan_speed": "100"},
                                                                 {"overhang_fan_speed": "50"}, "K1C", ident, "k")) or None)


class ReviewTests(unittest.TestCase):
    def test_numbers_and_changes(self):
        self.assertEqual(review.number("0.04,0.04"), 0.04)
        self.assertEqual(review.number(["95%"]), 95.0)
        self.assertIsNone(review.number("nil"))
        before = review.tuned({"pressure_advance": "0.04", "nozzle_temperature": "220"})
        now = review.tuned({"pressure_advance": "0.040", "nozzle_temperature": "225"})
        self.assertEqual(review.changed(before, now), [{"orca_key": "nozzle_temperature", "key": "nozzle_temp",
                                                        "was": 220.0, "now": 225.0}])

    def test_basic_and_duplicates(self):
        cfg = {"filament_max_volumetric_speed": "12", "enable_pressure_advance": "1", "pressure_advance": "0",
               "nozzle_temperature": "215", "nozzle_temperature_range_low": "190",
               "nozzle_temperature_range_high": "230", "fan_min_speed": "50", "fan_max_speed": "100"}
        own = [{"name": "A", "config": cfg}, {"name": "B", "config": dict(cfg, name="B")},
               {"name": "C", "config": dict(cfg, pressure_advance="0.03")}]
        issues = review.run([], own)
        self.assertEqual(sorted((i["preset"], i["code"]) for i in issues),
                         [("A", "duplicate"), ("A", "pa_zero"), ("B", "duplicate"), ("B", "pa_zero")])
        self.assertEqual(next(i for i in issues if i["preset"] == "A" and i["code"] == "duplicate")["details"],
                         {"others": ["B"]})

    def test_measured_waits_for_orca_changes(self):
        cfg = {"pressure_advance": "0.035", "filament_flow_ratio": "1", "filament_max_volumetric_speed": "12"}
        item = {"name": "X FF", "kind": "filament", "config": cfg, "derived": [],
                "meta": {"written": {"pressure_advance": 0.04, "filament_flow_ratio": 1.0}},
                "measured": {"pressure_advance": 0.05, "filament_flow_ratio": 0.95}}
        codes = {i["code"]: i for i in review.run([item], [])}
        self.assertEqual([c["orca_key"] for c in codes["orca_changed"]["details"]["changes"]], ["pressure_advance"])
        # the measurement differs too, but the user's change in OrcaSlicer is asked about first
        self.assertEqual([c["orca_key"] for c in codes["measured_newer"]["details"]["changes"]], ["filament_flow_ratio"])

    def test_apply_values(self):
        out = review.apply_values({"pressure_advance": ["0.02", "0.02"], "enable_pressure_advance": ["0", "0"]},
                                  {"pressure_advance": 0.045})
        self.assertEqual(out, {"pressure_advance": ["0.045", "0.045"], "enable_pressure_advance": ["1", "1"]})


class HistoryTests(unittest.TestCase):
    def test_keep_get_trim(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        h = history.History(folder, keep=3)
        ids = [h.add("filament", "X FF", {"name": "X FF", "v": [str(i)]}, {"printer": "K1C"}, "replaced", at=100 + i)
               for i in range(5)]
        self.assertEqual([e["id"] for e in h.entries()], ids[:1:-1])
        self.assertEqual(h.get(ids[-1])["preset"]["v"], ["4"])
        self.assertIsNone(h.get(ids[0]))                     # trimmed
        self.assertIsNone(h.get("../x.json"))
        self.assertEqual(h.add("filament", "X FF", b"not json"), "")
        self.assertEqual(history.differences({"a": ["1"], "name": "x"}, {"a": ["2"], "b": "3", "name": "y"}),
                         [{"key": "a", "old": "1", "new": "2"}, {"key": "b", "old": "", "new": "3"}])


class DefectTests(unittest.TestCase):
    PLA = {"nozzle_temperature": "220", "nozzle_temperature_initial_layer": "225",
           "nozzle_temperature_range_low": "190", "nozzle_temperature_range_high": "230",
           "filament_retraction_length": "nil", "filament_flow_ratio": "0.98", "fan_max_speed": "100",
           "overhang_fan_speed": "100", "close_fan_the_first_x_layers": "1", "hot_plate_temp": "60",
           "hot_plate_temp_initial_layer": "60", "filament_max_volumetric_speed": "18"}
    PROC = {"initial_layer_speed": "50", "outer_wall_line_width": "0.42", "brim_type": "auto_brim", "brim_width": "5"}

    def ctx(self, **kw):
        base = {"cls": "PLA", "filament": self.PLA, "process": self.PROC,
                "printer": {"retraction_length": "0.8", "nozzle_diameter": "0.4"}}
        base.update(kw)
        return base

    def causes(self, defect, answers=None, inputs=None, **kw):
        return {c["cause"]: c for c in defects.plan(defect, self.ctx(**kw), answers, inputs)}

    def test_new_defects(self):
        proc = dict(self.PROC, seam_slope_type="none", seam_position="random", seam_gap="10%",
                    outer_wall_acceleration="5000", outer_wall_speed="200", top_shell_layers="3",
                    sparse_infill_density="10%", infill_wall_overlap="15%", support_top_z_distance="0.2",
                    support_type="normal(auto)", default_acceleration="10000", travel_speed="500")
        seam = self.causes("seam", {"look": "zits"}, process=proc)
        self.assertEqual(seam["seam_aligned"]["changes"][0]["after"], "aligned")
        self.assertEqual(seam["pa_test"]["test"], "pa")
        gap = self.causes("seam", {"look": "gap"}, process=proc)["seam_gap"]
        self.assertEqual(gap["changes"][0]["after"], "5%")
        ghost = self.causes("ghosting", {"axis": "one", "fast": "yes"}, process=proc)
        self.assertEqual(ghost["outer_accel"]["changes"][0]["after"], "3000")
        self.assertIn("belts", ghost)
        top = self.causes("top_holes", {"look": "holes"}, process=proc)
        self.assertEqual(top["top_layers"]["changes"][0]["after"], "5")
        self.assertEqual(top["infill_density"]["changes"][0]["after"], "15%")
        self.assertEqual(self.causes("wall_gaps", {"where": "infill"}, process=proc)["infill_overlap"]
                         ["changes"][0]["after"], "25%")
        stuck = self.causes("supports", {"problem": "stuck"}, process=proc)["support_gap"]
        self.assertEqual(stuck["changes"][0]["after"], "0.25")
        self.assertEqual(self.causes("supports", {"problem": "fail"}, process=proc)["tree"]["changes"][0]["after"],
                         "tree(auto)")
        shift = self.causes("layer_shift", {"when": "same_height"}, process=proc,
                            printer={"z_hop": "0.2"})
        self.assertEqual(shift["z_hop"]["changes"][0]["after"], "0.4")
        self.assertEqual(shift["see_curling"]["kind"], "redirect")
        curl = self.causes("curling", {"where": "small"}, filament=dict(self.PLA, slow_down_layer_time="8"))
        self.assertEqual(curl["layer_time"]["changes"][0]["after"], "12")
        # warping materials: corners curling are warping, not too little fan
        abs_curl = self.causes("curling", {"where": "corners"}, cls="ABS", enclosed=True)
        self.assertIn("see_warping", abs_curl)
        self.assertNotIn("fan_up", abs_curl)

    def test_never_empty(self):
        # a preset without the keys a defect looks at still gets a plan (OrcaSlicer's CI presets lack many)
        import itertools
        for cls in ("PLA", "PETG", "ABS", "TPU"):
            for defect, questions in defects.QUESTIONS.items():
                for combo in itertools.product(*[[(q, o) for o in opts] for q, opts in questions]):
                    plan = defects.plan(defect, {"cls": cls, "filament": {}, "process": {}, "printer": {}},
                                        dict(combo))
                    self.assertTrue(plan, (cls, defect, combo))

    def test_learned_elsewhere(self):
        plain = self.causes("stringing", {"dried": "yes", "kind": "hairs"})
        helped = self.causes("stringing", {"dried": "yes", "kind": "hairs"},
                             elsewhere={"temp_down": [{"label": "Other PLA", "outcome": "fixed"}]})
        self.assertGreater(helped["temp_down"]["score"], plain["temp_down"]["score"])
        self.assertEqual(helped["temp_down"]["elsewhere"][0]["label"], "Other PLA")

    def test_attempts_history(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            shelf = defects.Attempts(folder)
            a = shelf.add({"defect": "stringing", "cause": "temp_down", "key": "a|K1C", "model": "K1C",
                           "label": "A", "identity": {"material": "PLA"}})
            shelf.add({"defect": "stringing", "cause": "dry", "key": "b|K1C", "model": "K1C", "label": "B",
                       "identity": {"material": "PETG"}})
            shelf.update(a["id"], outcome="fixed")
            self.assertEqual([x["label"] for x in shelf.history()], ["B", "A"])
            self.assertEqual([x["label"] for x in shelf.history("a|K1C")], ["A"])
            self.assertEqual(shelf.elsewhere("stringing", "PLA", "K1C", "c|K1C"),
                             {"temp_down": [{"label": "A", "outcome": "fixed"}]})
            self.assertEqual(shelf.elsewhere("stringing", "PETG", "K1C", "c|K1C"), {})   # B has no outcome
            self.assertEqual(shelf.elsewhere("stringing", "PLA", "U1", "c|U1"), {})

    def test_scale_and_offset(self):
        # 0.5% shrinkage and 0.05 mm per side too big: told apart from two sizes
        rows = [{"kind": "outer", "expected": e, "measured": e * 0.995 + 0.1} for e in (20, 60, 100)]
        fit = defects.fit_dimensions(rows)
        self.assertAlmostEqual(fit["scale"], -0.005, places=6)
        self.assertAlmostEqual(fit["offset"], 0.05, places=6)
        fix = self.causes("dimensions", inputs={"rows": rows})["compensate"]
        self.assertEqual([(c["key"], c["after"]) for c in fix["changes"]],
                         [("filament_shrink", "99.5%"), ("xy_contour_compensation", "-0.05")])
        with self.assertRaises(ValueError):
            defects.fit_dimensions([{"kind": "hole", "expected": 3, "measured": 9}])

    def test_limits_and_material(self):
        hot = dict(self.PLA, nozzle_temperature="190")
        self.assertNotIn("temp_down", self.causes("stringing", filament=hot))       # already at the range's bottom
        petg = self.causes("stringing", {"dried": "unknown"}, cls="PETG")
        self.assertEqual(max(petg.values(), key=lambda c: c["score"])["cause"], "dry")
        abs_ = self.causes("layer_split", cls="ABS", filament=dict(self.PLA, fan_max_speed="80"))
        self.assertEqual(abs_["enclosure"]["score"], 95)
        self.assertEqual(abs_["fan_down"]["changes"][0]["after"], "40")
        closed = self.causes("layer_split", cls="ABS", enclosed=True)
        self.assertNotIn("enclosure", closed)
        bed = self.causes("warping")["bed_up"]
        self.assertEqual(bed["changes"][0]["after"], "65")                          # PLA bed stops at 65 °C
        self.assertEqual(self.causes("under_extrusion", {"when": "later"}, enclosed=True)["heat_creep"]["score"], 85)

    def test_tried_goes_down_better_stays(self):
        plan = defects.plan("stringing", self.ctx(tried={"temp_down": ["same"], "retraction": ["better"]}),
                            {"dried": "yes", "kind": "hairs"})
        self.assertEqual(plan[0]["cause"], "retraction")
        self.assertEqual(plan[-1]["cause"], "temp_down")

    def test_wall_flow(self):
        fix = self.causes("over_extrusion", inputs={"wall": "0.46"})["flow_wall"]
        self.assertEqual(fix["changes"][0]["after"], "0.895")                    # 0.98 x 0.42 / 0.46
        odd = self.causes("under_extrusion", {"when": "always"}, inputs={"wall": "0.46"})["flow_wall"]
        self.assertEqual(odd["kind"], "need")                                    # a thicker wall isn't under-extrusion



class WriterTests(unittest.TestCase):
    def test_filament_preset(self):
        ident = Identity("Sunlu", "PLA", "PLA+", "#ffffff")
        base = {"nozzle_temperature": "220,220", "filament_type": "\"PLA\"", "inherits": "x", "filament_id": "OF1",
                "compatible_printers": "\"a\""}
        p = writer.filament_preset("Sunlu PLA+ @Creality K1C 0.4 nozzle", base, {"nozzle_temperature": "225",
                                                                               "filament_notes": "a, b"},
                                   "Creality K1C 0.4 nozzle", ident, measured.identity_key(ident))
        self.assertEqual(p["nozzle_temperature"], ["225", "225"])        # one per nozzle variant of the base
        self.assertEqual(p["filament_notes"], ["a, b"])
        self.assertEqual(p["inherits"], "")
        self.assertTrue(p["filament_id"].startswith("FFG"))
        self.assertEqual(p["compatible_printers"], ["Creality K1C 0.4 nozzle"])
        self.assertEqual(p["default_filament_colour"], ["#FFFFFF"])
        self.assertEqual(writer.problem(p), "")
        bad = dict(p, nozzle_temperature=["hot"])
        self.assertIn("not a number", writer.problem(bad))

    def test_bundle_save_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            bundle = writer.Bundle(folder)
            reloads = []
            p = {"type": "process", "name": "A/B: test", "from": "User", "inherits": "base", "x": "1"}
            path = bundle.save(p, reloads.append)
            self.assertTrue(path.endswith("A-B- test.json"))
            self.assertEqual(reloads, ["filaforge"])
            self.assertEqual([i["name"] for i in bundle.listing()], ["A/B: test"])

            def refuse(_):
                raise RuntimeError("refused")
            with self.assertRaises(RuntimeError):
                bundle.save(dict(p, x="2"), refuse)
            with open(path) as f:
                self.assertEqual(json.load(f)["x"], "1")                  # the previous file is back
            self.assertTrue(bundle.remove("A/B: test", reloads.append))
            self.assertFalse(os.path.exists(path))

    def test_marker(self):
        self.assertEqual(writer.with_marker("Sunlu PLA+ @Creality K1C 0.4 nozzle"), "Sunlu PLA+ FF @Creality K1C 0.4 nozzle")
        self.assertEqual(writer.with_marker("Sunlu PLA+ FF @K1C"), "Sunlu PLA+ FF @K1C")
        self.assertEqual(writer.with_marker("Sunlu PLA+"), "Sunlu PLA+ FF")
        self.assertEqual(writer.with_marker("FFG PLA"), "FFG PLA FF")

    def test_account_folders(self):
        with tempfile.TemporaryDirectory() as data:
            os.makedirs(os.path.join(data, "user", "123"))
            os.makedirs(os.path.join(data, "user", "default"))
            found = writer.account_folders(data, [os.path.join(data, "user", "999", "filament", "x.json")])
            self.assertEqual(found, ["999", "123", "default"])


class NetTests(unittest.TestCase):
    def test_cache_and_stale(self):
        with tempfile.TemporaryDirectory() as folder:
            hits = []

            class Response:
                def read(self, n):
                    return b'{"a": 1}'

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            def opener(request, timeout):
                hits.append(request.full_url)
                if len(hits) > 1:
                    raise OSError("offline")
                return Response()
            from filaforge.core.net import Fetcher
            f = Fetcher(folder, ttl=0, opener=opener)
            self.assertEqual(f.json("https://x.test/a.json"), {"a": 1})
            self.assertEqual(f.json("https://x.test/a.json"), {"a": 1})     # stale copy when offline
            with self.assertRaises(FetchError):
                f.get("http://x.test/plain")


class Fixes111Tests(unittest.TestCase):
    def test_unknown_material_gets_no_estimates(self):
        for material in ("HIPS", "PP", "PVA", "PEEK", "PEI", "PVB"):
            self.assertEqual(habits.material_class(material), material)
            result = research.run(Identity("X", material, ""), [], CannedFetcher({}), use_online=False)
            self.assertEqual([s for s in result["settings"] if "fan" in s["orca_key"]], [])
        for material in ("PLA", "PLA+", "HTPLA", ""):
            self.assertEqual(habits.material_class(material), "PLA")

    def test_spellings_of_one_product(self):
        for a, b in (("PLA+", "PLA Plus"), ("PLA+ 2.0", "PLA Plus 2.0"), ("High Speed PLA", "HS PLA")):
            self.assertEqual(match_score(a, b, "PLA"), 1.0)
            self.assertEqual(match_score(b, a, "PLA"), 1.0)
        self.assertLess(match_score("PLA+", "PLA", "PLA"), 0.45)
        self.assertLess(match_score("High Speed PLA", "Speed PLA", "PLA"), 0.45)

    def test_measurements_are_found_under_the_other_spelling(self):
        with tempfile.TemporaryDirectory() as folder:
            store = measured.Store(folder)
            plus, sign = Identity("Sunlu", "PLA", "PLA Plus"), Identity("Sunlu", "PLA", "PLA+")
            store.set(plus, "*", {"flow_ratio": 0.97})
            self.assertEqual(store.get(sign), {"flow_ratio": 0.97})
            store.set(sign, "*", {"flow_ratio": 0.98})          # one entry, not a second one
            self.assertEqual(store.get(plus), {"flow_ratio": 0.98})
            self.assertEqual(store.get(Identity("Sunlu", "PLA", "")), {})
            store.set(sign, "*", {})
            self.assertEqual(store.sections(plus), {})

    def test_bad_answer_is_not_cached(self):
        answers = [b"<html>log in</html>", b'{"ok": 1}', b"<html>log in</html>"]

        def opener(*a, **k):
            return io.BytesIO(answers.pop(0))
        with tempfile.TemporaryDirectory() as folder:
            def reader(**k):
                return net.Fetcher(folder, ttl=net.KEEP, opener=opener, **k)
            with self.assertRaises(net.FetchError):
                reader().json("https://x/y")
            self.assertEqual(reader().json("https://x/y"), {"ok": 1})
            self.assertEqual(reader(refresh=True).json("https://x/y"), {"ok": 1})     # the good copy stays
            self.assertEqual(reader().json("https://x/y"), {"ok": 1})
            self.assertEqual(answers, [])

    def test_html_entities_in_a_data_sheet(self):
        for page in ("190&ndash;220&deg;C", "190&#8211;220&#176;C", "190&nbsp;&#8451;&nbsp;-&nbsp;220&nbsp;&#8451;"):
            obs, _ = tds.from_bytes(("<p>Printing temperature: %s</p>" % page).encode(), "x", "")
            self.assertEqual([(o.key, o.value) for o in obs], [("nozzle_temp_range", (190.0, 220.0))])

    def test_per_variant(self):
        change = review.per_variant
        self.assertEqual(change("outer_wall_speed", "140,175", "140", "105"), ["105", "131"])
        self.assertEqual(change("nozzle_temperature", ["220", "250"], "220", "215"), ["215", "245"])
        self.assertEqual(change("fan_max_speed", ["40", "90"], "40", "60"), ["60", "100"])
        self.assertEqual(change("infill_wall_overlap", "15%,20%", "15%", "25%"), ["25%", "30%"])
        self.assertEqual(change("reduce_crossing_wall", "0,1", "0", "1"), ["1", "1"])
        self.assertEqual(change("filament_retraction_length", ["nil", "0.8"], "nil", "1"), ["1", "1"])
        self.assertEqual(change("nozzle_temperature", "220,220", "220", "215"), ["215", "215"])
        self.assertEqual(change("brim_type", None, "no_brim", "outer_only"), ["outer_only"])


class AdaptivePaTests(unittest.TestCase):
    MODEL = "0.04,3,1000\n0.035,8,1000\n0.03,8,5000"

    def settings(self, tested, base):
        obs = merge.measured_observations(tested)
        return {s["orca_key"]: s for s in merge.orca_settings(merge.merge(obs), base)}

    def test_parse(self):
        points = [[0.04, 3.0, 1000.0], [0.035, 8.0, 1000.0], [0.03, 8.0, 5000.0]]
        self.assertEqual(adaptive.parse(self.MODEL), points)
        self.assertEqual(adaptive.parse('"%s"' % self.MODEL.replace("\n", "\\n")), points)     # as in a G-code
        self.assertEqual(adaptive.parse([self.MODEL]), points)
        self.assertEqual(adaptive.text(points), self.MODEL)
        self.assertEqual(adaptive.parse(""), [])
        for bad, code in (("0.04,3", "pa_model_line"), ("0.04,3,1000", "pa_model_count"), ("x,3,1000", "pa_model_line"),
                          ("9,3,1000\n0.1,4,1000\n0.1,5,1000", "pa_model_line"),
                          ("0.1,3,1000\n0.2,3,1000\n0.1,5,1000", "pa_model_twice")):
            with self.assertRaisesRegex(ValueError, code):
                adaptive.parse(bad)
        self.assertEqual(adaptive.safe("0,0,0\n0,0,0"), [])

    def test_measured_pa_switches_a_foreign_model_off(self):
        base = {"pressure_advance": "0.03", "adaptive_pressure_advance": "1", "adaptive_pressure_advance_model": self.MODEL}
        rows = self.settings({"pressure_advance": 0.055}, base)
        self.assertEqual((rows["adaptive_pressure_advance"]["value"], rows["adaptive_pressure_advance"]["apply"]), ("0", True))
        self.assertNotIn("adaptive_pressure_advance", self.settings({"pressure_advance": 0.055}, {"adaptive_pressure_advance": "0"}))
        self.assertNotIn("adaptive_pressure_advance", self.settings({"flow_ratio": 0.98}, base))

    def test_measured_model_goes_into_the_preset(self):
        rows = self.settings({"pa_model": adaptive.parse(self.MODEL)}, {"adaptive_pressure_advance": "0"})
        self.assertEqual({k: rows[k]["value"] for k in rows}, {
            "pressure_advance": "0.035", "enable_pressure_advance": "1", "adaptive_pressure_advance": "1",
            "adaptive_pressure_advance_model": self.MODEL})
        preset = writer.filament_preset("x", {"adaptive_pressure_advance_model": '"0,0,0\\n0,0,0"'},
                                        {k: r["value"] for k, r in rows.items()}, "P", Identity("Sunlu", "PLA", ""), "k")
        self.assertEqual(preset["adaptive_pressure_advance_model"], [self.MODEL])
        self.assertEqual(writer.problem(preset), "")
        again = self.settings({"pa_model": adaptive.parse(self.MODEL)},
                              {"adaptive_pressure_advance": "1", "adaptive_pressure_advance_model": self.MODEL})
        self.assertFalse(again["adaptive_pressure_advance_model"]["apply"])

    def test_store_keeps_the_model_per_nozzle(self):
        with tempfile.TemporaryDirectory() as folder:
            store, ident = measured.Store(folder), Identity("Sunlu", "PLA", "")
            store.set(ident, "K1C", {"pa_model": self.MODEL, "flow_ratio": "0.98"}, 0.4)
            self.assertEqual(store.get(ident, "K1C", 0.4)["pa_model"], adaptive.parse(self.MODEL))
            self.assertNotIn("pa_model", store.get(ident, "K1C", 0.6))
            store.set(ident, "K1C", store.get(ident, "K1C", 0.4), 0.4)       # what a saved outcome does
            self.assertIn("pa_model", store.get(ident, "K1C", 0.4))
            with self.assertRaisesRegex(ValueError, "pa_model_count"):
                store.set(ident, "K1C", {"pa_model": "0.04,3,1000"}, 0.4)

    def test_spoolman_model_is_read_when_on(self):
        def keys(on):
            section = {"pressure_advance": "0.04", "adaptive_pressure_advance": on, "adaptive_pressure_advance_model": self.MODEL}
            return {o.key for o in spoolman.tested({"extra": {"orca_settings": json.dumps(json.dumps({"*": section}))}}, "P")}
        self.assertEqual(keys("1"), {"pressure_advance", "pa_model"})
        self.assertEqual(keys("0"), {"pressure_advance"})

    def test_bridge_with_gaps_gets_more_material(self):
        ctx = {"cls": "PLA", "filament": {"overhang_fan_speed": "100"},
               "process": {"bridge_flow": "1", "bridge_density": "100%", "enable_overhang_speed": "1"}}

        def changes(look):
            return {c["cause"]: c["changes"] for c in defects.plan("overhangs", ctx, {"which": "bridges", "bridge_look": look})}
        gaps, sag = changes("gaps"), changes("sag")
        self.assertEqual((gaps["bridge_flow_up"][0]["after"], gaps["bridge_density"][0]["after"]), ("1.1", "110%"))
        self.assertNotIn("bridge_flow", gaps)
        self.assertEqual(sag["bridge_flow"][0]["after"], "0.95")
        self.assertNotIn("bridge_flow_up", sag)
        ctx["process"].update(bridge_flow="1.5", bridge_density="120%")
        self.assertNotIn("bridge_flow_up", changes("gaps"))
        self.assertNotIn("bridge_density", changes("gaps"))


class SharedPackagesTests(unittest.TestCase):
    """OrcaSlicer keeps every plugin's packages in one folder and refuses to let a plugin open another's files."""

    def test_pdf_reader_leaves_other_plugins_packages_alone(self):
        names = ("fontTools", "PIL", "cryptography", "Crypto", "arabic_reshaper", "bidi")
        script = """
import os, sys
shared, src, tests = sys.argv[1:4]
sys.path[:0] = [src, tests]
sys.path.append(shared)
def audit(event, args):
    if event == "open" and str(args[0]).startswith(shared + os.sep):
        raise PermissionError("denied path: %s" % args[0])
sys.addaudithook(audit)
from test_core import make_pdf
from filaforge.core.sources import tds
import filaforge._vendor.pypdf
print(tds.pdf_text(make_pdf(["Nozzle temperature 200-220"])).strip())
"""
        with tempfile.TemporaryDirectory() as shared:
            shared = os.path.realpath(shared)
            for name in names:
                os.makedirs(os.path.join(shared, name))
                with open(os.path.join(shared, name, "__init__.py"), "w", encoding="utf-8") as f:
                    f.write("__version__ = '99'\n")
            here = os.path.dirname(os.path.abspath(__file__))
            # -S: only the shared folder can offer these packages, whatever this machine has installed
            done = subprocess.run([sys.executable, "-S", "-c", script, shared, os.path.join(here, "..", "src"), here],
                                  capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "Nozzle temperature 200-220"), done.stderr[-600:])

    def test_a_broken_pdf_reader_does_not_stop_the_search(self):
        with mock.patch.dict(sys.modules, {"filaforge._vendor.pypdf": None}):
            self.assertEqual(tds.pdf_text(b"%PDF-1.4"), "")


if __name__ == "__main__":
    unittest.main()


class WriterRepairTests(unittest.TestCase):
    def test_culprits(self):
        from filaforge.core import writer
        bad = {"c", "f"}
        calls = []

        def loads(left):
            calls.append(list(left))
            return bad <= set(left)
        self.assertEqual(sorted(writer.culprits(list("abcdefgh"), loads)), ["c", "f"])
        self.assertLess(len(calls), 16)
        self.assertEqual(writer.culprits(list("ab"), lambda left: True), [])
        self.assertIsNone(writer.culprits(list("ab"), lambda left: False))

    def test_config_value(self):
        from filaforge.core import writer
        self.assertEqual(writer.config_value("nozzle_temperature", "212.5"), "213")
        self.assertEqual(writer.config_value("hot_plate_temp", "60"), "60")
        self.assertEqual(writer.config_value("enable_pressure_advance", "1.0"), "1")
        self.assertEqual(writer.config_value("filament_flow_ratio", "0.985"), "0.985")
        self.assertEqual(writer.config_value("nozzle_temperature", "nil"), "nil")


class CoolingTests(unittest.TestCase):
    def test_modes(self):
        from filaforge.core import cooling
        pla = {"fan_min_speed": "100", "fan_max_speed": "100", "overhang_fan_speed": "100",
               "additional_cooling_fan_speed": "70", "slow_down_layer_time": "8"}
        self.assertEqual(cooling.apply(pla, "standard", "PLA"), {})
        strong = cooling.apply(pla, "strength", "PLA")
        self.assertEqual(strong["fan_max_speed"], "60")
        self.assertEqual(strong["additional_cooling_fan_speed"], "35")
        self.assertNotIn("overhang_fan_speed", strong)            # bridges still need their fan
        detail = cooling.apply(pla, "detail", "PLA")
        self.assertEqual(detail["slow_down_layer_time"], "12")
        self.assertEqual(detail["additional_cooling_fan_speed"], "90")
        self.assertNotIn("fan_max_speed", detail)                 # already 100
        abs_ = cooling.apply({"fan_max_speed": "30", "overhang_fan_speed": "50"}, "detail", "ABS")
        self.assertEqual(abs_["fan_max_speed"], "50")              # warping materials stay low
        self.assertNotIn("overhang_fan_speed", abs_)
        # a key the settings lack is read from the parent preset
        self.assertEqual(cooling.apply({}, "strength", "PETG", {"fan_max_speed": "60,60"})["fan_max_speed"], "36")

    def test_fan_habits(self):
        from filaforge.core import habits, research
        from filaforge.core.model import Identity
        row = habits.table()["PETG"]
        obs = {o.key: o.value for o in research.habit_observations(Identity("X", "PETG", ""), row, "PETG")}
        self.assertEqual((obs["fan_min"], obs["fan_max"], obs["aux_fan"], obs["layer_time"]), (30, 60, 20, 10))
        none = research.habit_observations(Identity("X", "PETG", ""), row, "PETG", aux_fan=False)
        self.assertNotIn("aux_fan", {o.key for o in none})

    def test_fan_threshold_time_reaches_the_preset(self):
        # without it the parent's value stays; a parent with 4 s left the part fan off on every longer layer
        from filaforge.core import habits, merge, research
        from filaforge.core.model import Identity
        obs = research.habit_observations(Identity("Sunlu", "PA", ""), habits.table()["PA"], "PA")
        rows = {r["orca_key"]: r for r in merge.orca_settings(merge.merge(obs), {"fan_cooling_layer_time": "4"})}
        self.assertEqual(rows["fan_cooling_layer_time"]["value"], "60")
        self.assertTrue(rows["fan_cooling_layer_time"]["apply"])
        self.assertEqual(rows["overhang_fan_threshold"]["value"], "25%")
        pa = habits.table()["PA"]
        self.assertEqual((pa["fan_min"], pa["fan_max"], pa["bridge_fan"]), (15, 50, 60))
        self.assertEqual(merge.threshold_step(30), 25)
        self.assertEqual(merge.threshold_step(95), 95)
        same = {r["orca_key"]: r for r in merge.orca_settings(merge.merge(obs), {"overhang_fan_threshold": "25%"})}
        self.assertFalse(same["overhang_fan_threshold"]["apply"])
        for cls, row in habits.table().items():
            if "fan_time" in row:
                self.assertGreater(row["fan_time"], row["layer_time"], cls)


class FetcherCacheTests(unittest.TestCase):
    def test_copy_kept_and_refresh(self):
        import io
        import tempfile
        from filaforge.core import net
        calls = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(request, timeout=None):
            calls.append(request.full_url)
            return Response(b'{"n": %d}' % len(calls))
        with tempfile.TemporaryDirectory() as folder:
            first = net.Fetcher(folder, ttl=net.KEEP, opener=opener)
            self.assertEqual(first.json("https://x.test/a"), {"n": 1})
            self.assertEqual((first.downloads, first.hits), (1, 0))
            # a month later, a new look: from the copy, no network
            again = net.Fetcher(folder, ttl=net.KEEP, opener=opener)
            self.assertEqual(again.json("https://x.test/a"), {"n": 1})
            self.assertEqual((again.downloads, again.hits, len(calls)), (0, 1, 1))
            self.assertIsNotNone(again.oldest)
            # refresh downloads again
            fresh = net.Fetcher(folder, ttl=net.KEEP, opener=opener, refresh=True)
            self.assertEqual(fresh.json("https://x.test/a"), {"n": 2})
            self.assertEqual(fresh.downloads, 1)



class ColourKeyTests(unittest.TestCase):
    def test_no_filament_colour(self):
        from filaforge.core import writer
        from filaforge.core.model import Identity
        preset = writer.filament_preset("X FF", {"filament_colour": "#000000", "filament_type": "PLA"}, {},
                                        "Snapmaker U1", Identity("Sunlu", "PLA", "PLA+", "#ffffff"), "k")
        self.assertNotIn("filament_colour", preset)
        self.assertEqual(preset["default_filament_colour"], ["#FFFFFF"])
        self.assertEqual(set(writer.essentials(preset)) - set(writer.ESSENTIAL), set())


class JournalTests(unittest.TestCase):
    def entry(self, flow, outcome, model="K1C", cls="PLA"):
        return {"key": "%s-%s" % (flow, outcome), "model": model, "cls": cls, "metrics": {"peak_flow": flow},
                "outcome": outcome}

    def test_learns_a_limit_only_with_evidence(self):
        from filaforge.core import journal
        rows = [self.entry(f, "ok") for f in (10, 11, 12, 13)] + [self.entry(18, "under_extrusion")]
        self.assertEqual(journal.learn(rows, "K1C", "PLA"), [])            # one bad print is no evidence
        rows.append(self.entry(19, "wall_gaps"))
        rows.append(self.entry(17, "ok"))
        learned = journal.learn(rows, "K1C", "PLA")
        self.assertEqual(len(learned), 1)
        limit = learned[0]
        self.assertEqual((limit["metric"], limit["limit"], limit["bad"], limit["total"]), ("peak_flow", 18, 2, 2))
        self.assertIn(limit["defect"], ("under_extrusion", "wall_gaps"))
        # another printer or material learns nothing from these
        self.assertEqual(journal.learn(rows, "U1", "PLA"), [])
        self.assertEqual(journal.learn(rows, "K1C", "PETG"), [])
        # bad prints at low flow too: flow doesn't tell them apart
        mixed = rows + [self.entry(9, "under_extrusion"), self.entry(10.5, "under_extrusion"), self.entry(11.5, "wall_gaps")]
        self.assertEqual(journal.learn(mixed, "K1C", "PLA"), [])

    def test_store(self):
        from filaforge.core import journal
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        j = journal.Journal(folder)
        first = j.log({"key": "a", "file": "Benchy"}, "ok")
        j.log({"key": "a", "file": "Benchy"}, "stringing")             # the same slice: replaced
        self.assertEqual([e["outcome"] for e in j.entries()], ["stringing"])
        with self.assertRaises(ValueError):
            j.log({"key": "b"}, "nonsense")
        self.assertTrue(j.remove(j.entries()[0]["id"]))
        self.assertFalse(j.remove(first["id"]))
        self.assertEqual(j.entries(), [])


class SpoolmanReadBackTests(unittest.TestCase):
    def test_fans_written_by_filaforge_are_not_tested_values(self):
        import json as _json
        from filaforge.core import spoolman
        filament = {"name": "Easy PA", "extra": {spoolman.FIELD: _json.dumps(_json.dumps(
            {"Snapmaker U1": {"fan_max_speed": "40", "fan_min_speed": "0", "nozzle_temperature": "265"}}))}}
        keys = {o.key for o in spoolman.tested(filament, "Snapmaker U1 (0.4 nozzle)", "Snapmaker U1")}
        self.assertEqual(keys, {"nozzle_temp"})
