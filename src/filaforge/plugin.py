"""FilaForge inside OrcaSlicer: the tab, reading presets (UI thread), and the work threads.

OrcaSlicer's preset API is only touched on its UI thread (on_message runs there): the presets a look-up needs are
read first, as plain data, then the network work runs on a daemon thread and posts its result to the page.
"""

import json
import logging
import os
import re
import tempfile
import threading
import traceback
import webbrowser

import orca

from .core import adaptive, cooling, defects, files, gcode, journal, preflight, habits, history, measured, merge, process, research, review, spoolman, writer
from .core.net import Fetcher
from .core.sources import ofd, orca_presets, spoolmandb
from .core.text import brand_key, fold, split_material, tokens

NAME = "FilaForge"
VERSION = "1.2.0-beta.1"
UI_LANGUAGES = ("pl", "en", "de", "cs", "sk", "uk", "fr")
HERE = os.path.dirname(os.path.abspath(__file__))
FIXED_ORIGINS = ["https://api.openfilamentdatabase.org", "https://api.github.com", "https://raw.githubusercontent.com"]
MAX_ORIGINS = 40
log = logging.getLogger("filaforge")


# --- folders and settings ------------------------------------------------------------------------------------
def data_dir():
    """OrcaSlicer's data folder: the parent of orca_plugins, where this plugin is installed."""
    parts = HERE.replace("\\", "/").split("/")
    if "orca_plugins" in parts:
        return "/".join(parts[:parts.index("orca_plugins")])
    return os.path.join(os.path.expanduser("~"), ".filaforge-dev")


def own_dir():
    return os.path.join(data_dir(), "filaforge")


def _setup_log():
    if log.handlers:
        return
    try:
        os.makedirs(own_dir(), exist_ok=True)
        handler = logging.FileHandler(os.path.join(own_dir(), "filaforge.log"), encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    except OSError:
        pass


DEFAULTS = {"spoolman_url": "", "language": "auto", "online": True, "origins": [], "habits": {}, "enclosed_printers": [],
            "check_cooling": False, "print_journal": False}
OPTIONS = ("check_cooling", "print_journal")     # optional features, off until switched on in the settings


def _stored_settings():
    """settings.json over the defaults: only what the user set, without Spooler's Spoolman address."""
    try:
        with open(os.path.join(own_dir(), "settings.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    out = dict(DEFAULTS)
    out.update({k: v for k, v in data.items() if k in DEFAULTS})
    out["habits"] = habits.clean_overrides(out.get("habits"))
    if not isinstance(out.get("enclosed_printers"), list):
        out["enclosed_printers"] = []
    return out


def read_settings():
    out = _stored_settings()
    if not out["spoolman_url"]:
        out["spoolman_url"] = spooler_spoolman_url()
    return out


def write_settings(changes):
    current = _stored_settings()
    current.update({k: v for k, v in changes.items() if k in DEFAULTS})
    if current["spoolman_url"] and current["spoolman_url"] == spooler_spoolman_url():
        current["spoolman_url"] = ""        # Spooler's own: follow it when it changes there, don't keep a copy
    files.write_json(os.path.join(own_dir(), "settings.json"), current, indent=1)
    return read_settings()


SPOOL_ASSIGNMENTS = "spool_assignments.json"


def read_spool_assignments():
    """Last explicitly selected spool per Spoolman, printer preset, toolhead and filament slot."""
    try:
        with open(os.path.join(own_dir(), SPOOL_ASSIGNMENTS), encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(rows, list):
        return {}
    out = {}
    for row in rows:
        if (isinstance(row, list) and len(row) == 6 and all(isinstance(v, str) and v for v in row[:2])
                and all(type(v) is int and v >= 0 for v in row[2:4])
                and all(type(v) is int and v > 0 for v in row[4:])):
            *key, spool_id = row
            out[tuple(key)] = spool_id
    return out


def spooler_spoolman_url():
    """Spooler's Spoolman address, when Spooler is installed: one address to set, not two."""
    try:
        with open(os.path.join(data_dir(), "orca_plugins", "config.json"), encoding="utf-8") as f:
            config = json.load(f)
        for item in config.get("config") or []:
            url = (item.get("cap_config") or {}).get("spoolman_url")
            if item.get("capability") == "Spooler" and isinstance(url, str) and url.strip():
                return url.strip()
    except Exception:   # not there, unreadable, or outside what OrcaSlicer lets the plugin read
        pass
    return ""


def origin(url):
    found = re.match(r"^(https?)://([^/:?#]+)", str(url or "").strip())
    return "%s://%s" % (found.group(1), found.group(2).lower()) if found else ""


def remember_origin(url):
    """Keep a data sheet's or Spoolman's scheme://host, so the next start asks OrcaSlicer for it once."""
    o = origin(url)
    if not o or o in FIXED_ORIGINS:
        return
    settings = read_settings()
    if o not in settings["origins"]:
        write_settings({"origins": (settings["origins"] + [o])[-MAX_ORIGINS:]})


def request_permissions():
    request = getattr(orca, "request_permissions", None)
    if request is None:
        return
    try:
        settings = read_settings()   # never presets here: OrcaSlicer is still loading them
        network = list(FIXED_ORIGINS)
        for url in [settings.get("spoolman_url")] + list(settings.get("origins") or []):
            o = origin(url if "://" in str(url) else "http://%s" % url) if url else ""
            if o and o not in network:
                network.append(o)
        # OrcaSlicer puts preview G-code in a project-specific subfolder of orcaslicer_model.
        # A plain path grants access to that path only. The final "*" covers its descendants.
        preview_files = os.path.join(tempfile.gettempdir(), "orcaslicer_model", "*")
        files = dict(fs_readwrite=[own_dir(), os.path.join(data_dir(), "user")],
                     fs_read=[os.path.join(data_dir(), "orca_plugins", "config.json"), preview_files])
        try:
            request(threading=True, network_http=network, **files)
        except TypeError:       # an OrcaSlicer without some of these
            try:
                request(threading=True, fs_readwrite=files["fs_readwrite"], network_http=network)
            except TypeError:
                request(threading=True, fs_readwrite=files["fs_readwrite"])
    except Exception:
        log.exception("permission request failed")


# --- reading OrcaSlicer (UI thread only) -------------------------------------------------------------------------
def _clean(text):
    text = "" if text is None else str(text)
    return text.split(";")[0].split(",")[0].strip().strip('"')


def _selected(collection):
    for name in ("get_selected_preset", "selected_preset"):
        fn = getattr(collection, name, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                continue
    return None


def _config(preset):
    out = {}
    for key in preset.config_keys():
        value = preset.config_value(key)
        if value is not None:
            out[str(key)] = str(value)
    return out


def printer_info(bundle):
    cfg = bundle.full_config_value
    printer = _selected(bundle.printers)
    process_preset = _selected(bundle.prints)
    try:
        nozzle = float(_clean(cfg("nozzle_diameter")) or 0.4)
    except ValueError:
        nozzle = 0.4
    return {"name": getattr(printer, "name", "") or "", "model": _clean(cfg("printer_model")),
            "nozzle": nozzle, "process": getattr(process_preset, "name", "") or "",
            "chamber_control": _clean(cfg("support_chamber_temp_control")).lower() in ("1", "true"),
            "aux_fan": _clean(cfg("auxiliary_fan")).lower() in ("1", "true")}


def filament_presets(bundle, identity):
    """The filament presets a look-up can use, as plain data: this brand's and the generic ones of the material,
    compatible with the selected printer."""
    col = bundle.filaments
    base, _ = split_material(identity.material)
    want = brand_key(identity.brand)
    brand_words = set(tokens(want)) | set(tokens(identity.brand))
    out = []
    for i in range(col.size()):
        p = col.preset(i)
        name = str(p.name)
        if not getattr(p, "is_compatible", True) or name.startswith("_local/" + writer.BUNDLE + "/"):
            continue
        folded = fold(name)
        if "generic" not in folded and not (brand_words & set(tokens(folded))):
            continue
        if folded.startswith("fdm_") or "@base" in folded or name.endswith(" @base"):
            continue
        vendor, kind = _clean(p.config_value("filament_vendor")), _clean(p.config_value("filament_type"))
        if split_material(kind)[0] != base:
            continue
        printers = _clean(p.config_value("compatible_printers"))
        out.append({"name": name, "vendor": vendor, "type": kind, "is_system": bool(p.is_system),
                    "compatible": True, "specific": bool(printers), "config": _config(p)})
    return out


def user_filaments(bundle):
    """The filament presets the user already has for the selected printer (their own and other plugins' local
    ones, not FilaForge's), with what each one says about the filament."""
    col = bundle.filaments
    selected = getattr(_selected(col), "name", "")
    out = []
    for i in range(col.size()):
        p = col.preset(i)
        name = str(p.name)
        own_bundle = name.startswith("_local/") and not name.startswith("_local/" + writer.BUNDLE + "/")
        if (getattr(p, "is_system", True) and not own_bundle) or name.startswith("_local/" + writer.BUNDLE + "/"):
            continue
        if getattr(p, "is_default", False) or not getattr(p, "is_compatible", True):
            continue
        item = {"name": name, "vendor": _clean(p.config_value("filament_vendor")),
                "type": _clean(p.config_value("filament_type")),
                "config": {k: str(p.config_value(k) or "") for k in ("default_filament_colour", "filament_colour")}}
        ident = orca_presets.identity_of(item)
        out.append({"name": name, "label": orca_presets.bare_name(name), "vendor": item["vendor"],
                    "type": item["type"], "colour": ident["colour"], "identity": ident,
                    "selected": name == selected})
    out.sort(key=lambda x: fold(x["label"]))
    return out


def process_list(bundle):
    col = bundle.prints
    names = []
    for i in range(col.size()):
        p = col.preset(i)
        if getattr(p, "is_compatible", True) and getattr(p, "is_visible", True) and \
                not str(p.name).startswith("_local/" + writer.BUNDLE + "/"):
            names.append(str(p.name))
    return names


def preset_config(collection, name):
    selected = _selected(collection)
    preset = selected if getattr(selected, "name", None) == name else collection.find_preset(name)
    if preset is None:
        raise ValueError("preset_missing:%s" % name)
    return _config(preset)


def is_system(collection, name):
    preset = collection.find_preset(name)
    return bool(preset is not None and getattr(preset, "is_system", False))


def repair_processes(bundle):
    """Processes saved before 0.4.3 over a user's own process inherit it, and OrcaSlicer drops them on start (it
    loads plugin bundles before user presets). Rewrite them standalone while the parent is loaded. Returns names."""
    fixed = []
    for account in writer.account_folders(data_dir(), preset_files(bundle)):
        folder = os.path.join(data_dir(), "user", account, "_local", writer.BUNDLE)
        if not os.path.isdir(folder):
            continue
        for item in writer.Bundle(folder).listing():
            if item.get("kind") != "process" or not item.get("exists"):
                continue
            try:
                with open(item["file"], encoding="utf-8") as f:
                    data = json.load(f)
                parent = str(data.get("inherits") or "")
                if not parent or is_system(bundle.prints, parent) or bundle.prints.find_preset(parent) is None:
                    continue
                base = preset_config(bundle.prints, parent)
                changes = [{"key": k, "new": v} for k, v in data.items() if k in process.SPEEDS or k in process.ACCELERATIONS]
                new = process.preset(parent, data["name"], data.get("compatible_printers") or [], [], base)
                new.update({c["key"]: c["new"] for c in changes})
                ff_bundle(folder).save(new, orca.host.preset.bundles.reload_local,
                                       {k: v for k, v in item.items() if k not in ("name", "exists", "file", "kind")},
                                       "repaired")
                fixed.append(data["name"])
            except Exception:
                log.exception("repairing %s", item.get("name"))
    if fixed:
        log.info("repaired processes over user presets: %s", fixed)
    return fixed


def machine_limits(bundle):
    """The printer's max extruding and travel acceleration and max XY speed ({} parts it doesn't say)."""
    cfg = bundle.full_config_value
    out = {}
    for key, name in (("accel", "machine_max_acceleration_extruding"), ("travel_accel", "machine_max_acceleration_travel")):
        try:
            value = float(_clean(cfg(name)))
            if value > 0:
                out[key] = value
        except (TypeError, ValueError):
            pass
    speeds = []
    for name in ("machine_max_speed_x", "machine_max_speed_y"):
        try:
            speeds.append(float(_clean(cfg(name))))
        except (TypeError, ValueError):
            pass
    if speeds and min(speeds) > 0:
        out["speed"] = min(speeds)
    return out


def plate_sizes():
    """[(x, y)] mm of every object on the plate, from OrcaSlicer's model; [] when it can't be read."""
    sizes = []
    try:
        for obj in orca.host.model().objects():
            box = obj.bounding_box()
            if getattr(box, "defined", True):
                size = list(box.size)
                sizes.append((float(size[0]), float(size[1])))
    except Exception as error:
        log.info("plate sizes: %s", error)
    return sizes


def preset_files(bundle):
    files = []
    for col in (bundle.filaments, bundle.prints, bundle.printers):
        for i in range(col.size()):
            p = col.preset(i)
            if p.is_user() and p.file:
                files.append(str(p.file))
                if len(files) > 20:
                    return files
    return files


def unique_name(name, printer, bundle):
    """(name, renamed): OrcaSlicer needs every preset name once, and a preset is made for one printer; when the
    name is already FilaForge's preset for another printer, this printer's model goes after it."""
    taken = {s["name"]: s.get("printer") for s in saved_presets(bundle)}
    if name in taken and taken[name] and taken[name] != printer["name"]:
        return writer.safe_name("%s (%s)" % (name, printer["model"] or printer["name"])), True
    return name, False


def ff_bundle(folder):
    return writer.Bundle(folder, history.History(os.path.join(own_dir(), "history")))


def bundle_folders(bundle):
    """[(account, folder)] of FilaForge's bundle, the signed-in account's first."""
    return [(a, os.path.join(data_dir(), "user", a, "_local", writer.BUNDLE))
            for a in writer.account_folders(data_dir(), preset_files(bundle))]


def _refused(error):
    return "invalid preset" in str(error)


def bare_filament(preset, identity=None, printer=None):
    """The same filament preset with nothing but OrcaSlicer's own fields: what install() falls back to, key by
    key, when OrcaSlicer refuses the full one (any value can be the one it refuses: from the base preset, or ours)."""
    return writer.essentials(preset)


def keep_refused(preset):
    """A copy of a preset OrcaSlicer refused, in FilaForge's folder (refused/), to look at or send in a report."""
    try:
        folder = os.path.join(own_dir(), "refused")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, writer.safe_name(preset.get("name")) + ".json")
        files.write_json(path, preset, ensure_ascii=False, indent=4)
        log.warning("OrcaSlicer refused %s; a copy is in %s", preset.get("name"), path)
    except Exception:
        log.exception("keeping the refused preset")


def standalone_process(data):
    """A process whose parent OrcaSlicer no longer has, made standalone (it holds every setting), or None."""
    if data.get("type") != "process" or not data.get("inherits"):
        return None
    return dict(data, inherits="")


def install(preset, bundle, printer="", meta=None, reason="replaced", plain=None, report=None):
    """Write the preset into FilaForge's bundle in the signed-in account's folder and reload it. A preset of that
    name already in another account's folder is replaced there.
    When OrcaSlicer refuses the bundle: presets already in it that it refuses are set aside first (kept in the
    history); then, with plain (the same preset without FilaForge's values), the values it refuses are left out.
    report (list) gets {"set_aside": [(name, how)]} and {"left_out": [keys]} of what was done."""
    reload_fn = orca.host.preset.bundles.reload_local
    meta = dict(meta or {}, printer=printer)
    report = report if report is not None else []
    folders = bundle_folders(bundle)
    have = [f for _, f in folders if os.path.isdir(f) and ff_bundle(f).info(preset["name"])]
    last = None
    for folder in have[:1] or [f for _, f in folders]:
        target = ff_bundle(folder)
        try:
            return target.save(preset, reload_fn, meta, reason)
        except RuntimeError as error:
            last = error
            if not _refused(error):
                if "does not exist" not in str(error) and "not found" not in str(error):
                    raise
                continue
        try:
            reload_fn(writer.BUNDLE)
        except Exception:
            aside = target.set_aside(reload_fn, standalone_process)
            if aside is None:
                raise last
            log.warning("bundle refused by OrcaSlicer, set aside: %s", aside)
            report.append({"set_aside": aside})
            try:
                return target.save(preset, reload_fn, meta, reason)
            except RuntimeError as error:
                last = error
                if not _refused(error):
                    raise
        if plain is None:
            keep_refused(preset)
            raise last
        keys = [k for k in preset if k not in writer.ESSENTIAL and preset[k] != plain.get(k)]

        def without(left_out):
            out = dict(preset)
            for k in left_out:
                if k in plain:
                    out[k] = plain[k]
                else:
                    out.pop(k, None)
            return out
        left_out = writer.culprits(keys, lambda left: target.attempt(without(left), reload_fn))
        if not left_out:
            try:
                reload_fn(writer.BUNDLE)
            except Exception:
                pass
            keep_refused(preset)
            raise last
        log.warning("OrcaSlicer refused %s in %s; saved without them", left_out, preset["name"])
        report.append({"left_out": left_out})
        return target.save(without(left_out), reload_fn, dict(meta, left_out=left_out), reason)
    raise last or RuntimeError("no OrcaSlicer user folder took the bundle")


def install_notes(report):
    """{left_out: [keys], set_aside: [{name, how}]} for the page from install's report."""
    out = {"left_out": [], "set_aside": []}
    for item in report:
        out["left_out"] += item.get("left_out") or []
        out["set_aside"] += [{"name": n, "how": h} for n, h in item.get("set_aside") or []]
    return out


def saved_presets(bundle):
    out = []
    for account in writer.account_folders(data_dir(), preset_files(bundle)):
        folder = os.path.join(data_dir(), "user", account, "_local", writer.BUNDLE)
        if os.path.isdir(folder):
            out += [dict(item, account=account) for item in ff_bundle(folder).listing()]
    return out


def find_saved(bundle, name):
    """(bundle object, state entry) of one of FilaForge's presets, or (None, None)."""
    for _, folder in bundle_folders(bundle):
        if os.path.isdir(folder):
            b = ff_bundle(folder)
            info = b.info(name)
            if info is not None:
                return b, info
    return None, None


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def loaded_preset(collection, name):
    """OrcaSlicer's loaded preset for one of FilaForge's ("_local/filaforge/<name>"), or None."""
    preset = collection.find_preset("_local/%s/%s" % (writer.BUNDLE, name))
    if preset is not None:
        return preset
    for i in range(collection.size()):
        p = collection.preset(i)
        if str(p.name).endswith("/" + name) and str(p.name).startswith("_local/" + writer.BUNDLE + "/"):
            return p
    return None


def printer_facts(bundle, name):
    """(printer model, nozzle) of a printer preset by name; ("", None) when it isn't there."""
    p = bundle.printers.find_preset(name) if name else None
    if p is None:
        return "", None
    try:
        nozzle = float(_clean(p.config_value("nozzle_diameter")) or 0) or None
    except ValueError:
        nozzle = None
    return _clean(p.config_value("printer_model")) or name, nozzle


def saved_identity(info, config):
    ident = info.get("identity")
    if isinstance(ident, dict) and ident.get("brand"):
        return research.identity_from(ident)
    item = {"name": config.get("name") or "", "vendor": _clean(config.get("filament_vendor")),
            "type": _clean(config.get("filament_type"))}
    return research.identity_from(orca_presets.identity_of(dict(item, config=config)))


def review_inputs(bundle):
    """(FilaForge's presets, the user's other filament presets) as review.run takes them."""
    col = bundle.filaments
    users = []
    for i in range(col.size()):
        p = col.preset(i)
        name = str(p.name)
        if getattr(p, "is_system", True) or getattr(p, "is_default", False) or \
                name.startswith("_local/" + writer.BUNDLE + "/"):
            continue
        cfg = _config(p)
        parent = _clean(cfg.get("inherits"))
        users.append({"name": name, "label": orca_presets.bare_name(name) or name, "config": cfg, "parent": parent,
                      "parent_missing": bool(parent) and col.find_preset(parent) is None})
    shelf = store()
    items = []
    for entry in saved_presets(bundle):
        kind = entry.get("kind", "filament")
        p = loaded_preset(col if kind == "filament" else bundle.prints, entry["name"])
        cfg = _config(p) if p is not None else {}
        item = {"name": entry["name"], "label": entry["name"], "kind": kind, "exists": entry.get("exists", True),
                "loaded": p is not None, "config": cfg, "meta": entry, "derived": [], "measured": {},
                "base_hash_now": ""}
        if kind == "filament" and p is not None:
            base = entry.get("base")
            if base:
                bp = col.find_preset(base)
                item["base_hash_now"] = review.config_hash(_config(bp)) if bp is not None else None
            model, nozzle = printer_facts(bundle, entry.get("printer", ""))
            ident = saved_identity(entry, cfg)
            item["measured"] = review.measured_updates(shelf.get(ident, model, nozzle, entry.get("printer", "")))
            fid = _clean(cfg.get("filament_id"))
            item["derived"] = [{"name": u["name"], "config": u["config"]} for u in users
                               if (fid and _clean(u["config"].get("filament_id")) == fid) or
                               (u["parent"] and u["parent"].endswith(entry["name"]))]
        items.append(item)
    return items, users


def review_issues(bundle):
    """review.run with what the page needs to act: the filament's identity, whether Spoolman can take a value."""
    items, users = review_inputs(bundle)
    by_name = {i["name"]: i for i in items}
    spoolman_on = bool(read_settings()["spoolman_url"])
    issues = review.run(items, users)
    for issue in issues:
        item = by_name.get(issue["preset"]) if issue["ff"] else None
        if item is not None and item.get("config"):
            ident = saved_identity(item["meta"], item["config"])
            issue["identity"] = {"brand": ident.brand, "material": ident.material, "product": ident.product,
                                 "colour": ident.colour}
            issue["spoolman"] = spoolman_on and bool(item["meta"].get("spoolman_id"))
    return issues


FF_PREFIX = "_local/%s/" % writer.BUNDLE


def plate_filaments(bundle):
    """[(slot from 1, preset)] of the filaments on the plate's slots (a tool changer has several); the selected
    filament when OrcaSlicer doesn't list the slots."""
    found = []
    for name in ("current_filament_presets", "current_filament_preset_names"):
        attr = getattr(bundle, name, None)
        try:
            items = list(attr() if callable(attr) else attr or [])
        except Exception:
            items = []
        if items:
            for item in items:
                found.append(bundle.filaments.find_preset(str(item)) if isinstance(item, str) else item)
            break
    slots = [(i + 1, p) for i, p in enumerate(found) if p is not None and not getattr(p, "is_default", False)]
    if not slots:
        p = _selected(bundle.filaments)
        if p is not None and not getattr(p, "is_default", False):
            slots = [(1, p)]
    return slots


def preset_identity(bundle, name, config):
    """The filament a preset is: FilaForge's own from what it kept, the others from their name and settings."""
    if name.startswith(FF_PREFIX):
        _, info = find_saved(bundle, name[len(FF_PREFIX):])
        if info:
            return saved_identity(info, config)
    item = {"name": name, "vendor": _clean(config.get("filament_vendor")), "type": _clean(config.get("filament_type"))}
    return research.identity_from(orca_presets.identity_of(dict(item, config=config)))


def attempts():
    return defects.Attempts(own_dir())


def defect_context(bundle, slot=None):
    """(ctx for defects.plan, info for the page and the writes) of the filament in a slot and the selected process."""
    slots = plate_filaments(bundle)
    if not slots:
        raise ValueError("defect_no_filament")
    chosen = next((p for n, p in slots if n == slot), slots[0][1])
    fil_name = str(chosen.name)
    fil = _config(chosen)
    proc_preset = _selected(bundle.prints)
    proc = _config(proc_preset) if proc_preset is not None else {}
    printer_preset = _selected(bundle.printers)
    prn = _config(printer_preset) if printer_preset is not None else {}
    printer = printer_info(bundle)
    ident = preset_identity(bundle, fil_name, fil)
    cls = habits.material_class(ident.material, ident.product)
    settings = read_settings()
    enclosed = True if printer["chamber_control"] or printer["name"] in settings["enclosed_printers"] else None
    key = "%s|%s" % (measured.identity_key(ident), printer["name"])
    ctx = {"cls": cls, "filament": fil, "process": proc, "printer": prn, "enclosed": enclosed,
           "chamber_control": printer["chamber_control"],
           "measured": store().get(ident, printer["model"], printer["nozzle"], printer["name"])}
    info = {"slots": [{"slot": n, "name": str(p.name), "label": orca_presets.bare_name(str(p.name))} for n, p in slots],
            "slot": next((n for n, p in slots if p is chosen), 1), "filament": fil_name,
            "filament_label": orca_presets.bare_name(fil_name), "filament_ff": fil_name.startswith(FF_PREFIX),
            "process": getattr(proc_preset, "name", "") or "", "process_ff": str(getattr(proc_preset, "name", "")).startswith(FF_PREFIX),
            "printer": printer["name"], "cls": cls, "key": key,
            "identity": {"brand": ident.brand, "material": ident.material, "product": ident.product, "colour": ident.colour},
            "model": printer["model"], "nozzle": printer["nozzle"], "enclosed": enclosed}
    return ctx, info, chosen, proc_preset


def free_name(bundle, name):
    """name, or "name 2", "name 3"... when FilaForge already has a preset called so."""
    taken = {s["name"] for s in saved_presets(bundle)}
    if name not in taken:
        return name
    head, at, tail = name.partition(" @")
    for n in range(2, 100):
        candidate = "%s %d%s%s" % (head, n, at, tail)
        if candidate not in taken:
            return candidate
    raise ValueError("defect_name")


def write_fix(bundle, info, chosen, proc_preset, changes, reason="defect"):
    """Write {target, key, after} changes: into FilaForge's own preset (its history keeps the old one), or into a
    new FilaForge copy of the user's preset, which stays as it was. Returns {"filament", "process", "created",
    "previous": {target: {key: the value before as the preset held it, None when it didn't}}}."""
    reload_fn = orca.host.preset.bundles.reload_local
    out = {"filament": None, "process": None, "created": [], "previous": {}}
    for target in ("filament", "process"):
        mine = {c["key"]: c["after"] for c in changes if c["target"] == target}
        if not mine:
            continue
        before = {c["key"]: c.get("before") for c in changes if c["target"] == target}
        preset = chosen if target == "filament" else proc_preset
        if preset is None:
            raise ValueError("defect_no_process")
        name = str(preset.name)
        config = _config(preset)

        def fixed(data):
            """data's (or, for a key it only inherits, the loaded preset's) values after the changes, every
            extruder variant's kept apart."""
            return {k: review.per_variant(k, data[k] if k in data else config.get(k), before[k], v)
                    for k, v in mine.items()}
        if name.startswith(FF_PREFIX):
            bare = name[len(FF_PREFIX):]
            ff, meta = find_saved(bundle, bare)
            data = read_json(meta["file"])
            out["previous"][target] = {k: data.get(k) for k in mine}
            if target == "filament":
                new = dict(review.apply_values(data, mine), **fixed(data))
                ff.save(new, reload_fn, dict(Tab._meta(meta), written=review.tuned(new)), reason)
            else:
                new = dict(data)
                for key, values in fixed(data).items():
                    new[key] = values if isinstance(data.get(key), list) else ",".join(values)
                ff.save(new, reload_fn, Tab._meta(meta), reason)
            out[target] = bare
            continue
        ident = research.identity_from(info["identity"])
        out["previous"][target] = {k: config.get(k) for k in mine}
        if target == "filament":
            new_name = free_name(bundle, writer.safe_name(writer.with_marker(orca_presets.bare_name(name))))
            new = writer.filament_preset(new_name, config, mine, info["printer"], ident, measured.identity_key(ident),
                                         "FilaForge %s from %s" % (VERSION, name))
            new.update({k: [writer.config_value(k, v) for v in values] for k, values in fixed(config).items()})
            report = []
            install(new, bundle, info["printer"], preset_meta(new, name, config, mine, ident),
                    plain=bare_filament(new, ident, info["printer"]), report=report)
            out.setdefault("notes", {}).update(install_notes(report))
        else:
            label = orca_presets.bare_name(info["filament"])
            own = not is_system(bundle.prints, name)
            stem = writer.safe_name(writer.with_marker(process.process_name(name, label)))
            mine_process = own_process(bundle, stem, name, config if own else None)
            if mine_process is not None:
                # FilaForge already made this base's process for this filament: the fix goes into it, no "… 2" copy
                ff, meta, data = mine_process
                out["previous"][target] = {k: data.get(k) for k in mine}
                new = dict(data)
                for key, values in fixed(data).items():
                    new[key] = values if isinstance(data.get(key), list) else ",".join(values)
                ff.save(new, reload_fn, Tab._meta(meta), reason)
                out[target] = stem
                continue
            new_name = free_name(bundle, stem)
            new = process.preset(name, new_name, [info["printer"]] if info["printer"] else [],
                                 [{"key": k, "new": ",".join(v)} for k, v in fixed(config).items()], config if own else None)
            install(new, bundle, info["printer"])
        out[target] = new_name
        out["created"].append({"kind": target, "name": new_name})
    return out


def own_process(bundle, name, base_name, base_config=None):
    """(bundle, state entry, preset) of FilaForge's process called name made from base_name, or None: one made from
    another base (its parent differs) is left alone."""
    ff, meta = find_saved(bundle, name)
    if ff is None or meta.get("kind") != "process" or not os.path.exists(meta.get("file", "")):
        return None
    data = read_json(meta["file"])
    parent = (str(base_config.get("inherits") or "").strip().strip('"') if base_config is not None else base_name)
    if data.get("type") != "process" or str(data.get("inherits") or "") != parent:
        return None
    return ff, meta, data


def preflight_merge(findings):
    """(codes, skipped codes, changes) of the findings' fixes put together, in the findings' order."""
    codes, skipped, merged, seen = [], [], [], {}
    for finding in findings:
        changes = finding.get("changes") or []
        if not changes:
            continue
        if any(seen.get((c["target"], c["key"]), c["after"]) != c["after"] for c in changes):
            skipped.append(finding["code"])
            continue
        for change in changes:
            if (change["target"], change["key"]) not in seen:
                seen[(change["target"], change["key"])] = change["after"]
                merged.append(change)
        codes.append(finding["code"])
    return codes, skipped, merged


def undo_fix(bundle, record):
    """Put back what an attempt changed, in the presets it wrote."""
    reload_fn = orca.host.preset.bundles.reload_local
    for target in ("filament", "process"):
        name = record.get(target)
        back = {c["key"]: c["before"] for c in record.get("changes") or [] if c["target"] == target}
        if not name or not back:
            continue
        ff, meta = find_saved(bundle, name)
        if ff is None:
            continue
        data = read_json(meta["file"])
        new = dict(data)
        previous = (record.get("previous") or {}).get(target) or {}
        for key, value in back.items():
            if key in previous:                 # from 1.1.1: exactly what the preset held, every variant's value
                if previous[key] is None:
                    new.pop(key, None)
                elif isinstance(data.get(key), list) and isinstance(previous[key], str) and key not in writer.TEXT_KEYS:
                    new[key] = [v.strip() for v in previous[key].split(",")]
                else:
                    new[key] = previous[key]
                continue
            new[key] = [value] * (len(data[key]) if isinstance(data.get(key), list) and data[key] else 1) \
                if target == "filament" or isinstance(data.get(key), list) else value
        extra = {"written": review.tuned(new)} if target == "filament" else {}
        ff.save(new, reload_fn, dict(Tab._meta(meta), **extra), "undone")


def preset_meta(preset, base_name, base_config, values, identity, spoolman_id=None):
    """What FilaForge keeps about a filament preset it wrote, for the review and the sync."""
    meta = {"base": base_name, "base_hash": review.config_hash(base_config) if base_name else "",
            "set_keys": sorted(values), "written": review.tuned(preset), "ack": {},
            "identity": {"brand": identity.brand, "material": identity.material, "product": identity.product,
                         "colour": identity.colour}}
    if spoolman_id:
        meta["spoolman_id"] = int(spoolman_id)
    return meta


def habits_info():
    """What the page needs to show and edit the material table."""
    return {"classes": list(habits.CLASSES), "defaults": habits.DEFAULTS,
            "fields": {k: {"kind": v[0], "min": v[1], "max": v[2]} for k, v in habits.FIELDS.items()}}


# --- the work ----------------------------------------------------------------------------------------------------
def spawn(fn, *args):
    def run():
        try:
            fn(*args)
        except Exception:
            log.exception("background task failed")
    thread = threading.Thread(target=run, daemon=True, name="filaforge")
    thread.start()
    return thread


# --- pre-flight: the G-code OrcaSlicer just wrote ----------------------------------------------------------------
class Preflight:
    """The last sliced G-code, read in the background. OrcaSlicer calls on_exported on its slicing thread after
    every export (the preview's too): reading waits for nothing, and a newer export replaces an older reading."""

    lock = threading.Lock()
    result = None           # gcode.Result of the newest export
    path = ""
    model = ""              # the project's model name OrcaSlicer passes with the event
    at = 0.0
    generation = 0
    result_generation = 0
    read_status = None
    comparison = None
    slices = {}             # preview path, printer and project -> latest summary
    listeners = []          # post functions of open pages

    @classmethod
    def on_exported(cls, path, model=""):
        if not path or not str(path).lower().endswith((".gcode", ".gco", ".g")):
            return
        with cls.lock:
            cls.generation += 1
            mine = cls.generation
        return spawn(cls._read, str(path), mine, str(model or ""))

    @classmethod
    def _read(cls, path, mine, model=""):
        import time
        try:
            result = gcode.read(path)
            status = None
        except OSError as error:
            log.info("pre-flight: %s not read: %s", path, error)
            result = None
            status = "permission" if isinstance(error, PermissionError) else "unreadable"
        with cls.lock:
            if mine != cls.generation:
                return          # a newer export came meanwhile
            cls.result, cls.path, cls.model, cls.at = result, path, model, time.time()
            cls.read_status = status
            cls.result_generation = mine
            cls.comparison = None
            if result is not None:
                # Orca reuses its preview file for a plate on subsequent slices.
                key = (os.path.normcase(os.path.abspath(path)), model, result.setting("printer_settings_id"),
                       result.setting("printer_model"))
                latest = preflight.slice_summary(result)
                previous = cls.slices.pop(key, None)
                cls.slices[key] = latest
                if len(cls.slices) > 32:
                    del cls.slices[next(iter(cls.slices))]
                if previous is not None:
                    cls.comparison = {"previous": previous, "current": latest}
            listeners = list(cls.listeners)
        if result is not None:
            log.info("pre-flight: read %s (%d layers)", os.path.basename(path), len(result.layers))
        for post in listeners:
            try:
                post({"cmd": "preflight_ready", "file": os.path.basename(path)})
            except Exception:
                log.exception("pre-flight notice")


def find_filament(bundle, name):
    """A filament preset by the name a G-code gives it: as it is, or without OrcaSlicer's "_local/<bundle>/" part,
    or the one whose own name ends with it."""
    name = str(name or "")
    if not name:
        return None
    for candidate in (name, re.sub(r"^_local/[^/]+/", "", name)):
        preset = bundle.filaments.find_preset(candidate)
        if preset is not None:
            return preset
    bare = re.sub(r"^_local/[^/]+/", "", name)
    for i in range(bundle.filaments.size()):
        preset = bundle.filaments.preset(i)
        if str(preset.name) == bare or str(preset.name).endswith("/" + bare):
            return preset
    return None


def plate_title():
    """The names of the objects on the plate ("Benchy", "Benchy + 2"), or "" (UI thread)."""
    try:
        names = [str(getattr(o, "name", "") or "") for o in orca.host.model().objects()]
    except Exception:
        return ""
    names = [n for n in names if n]
    if not names:
        return ""
    return names[0] if len(names) == 1 else "%s + %d" % (names[0], len(names) - 1)


def preflight_context(bundle, result, extruder=None):
    """Context for one sliced filament, captured on OrcaSlicer's UI thread."""
    used = result.used_extruders()
    grams = {i: (result.filament_used(i)[1] or 0.0) for i in used}
    if extruder not in used:
        extruder = max(used, key=lambda i: grams[i])
    names = [result.setting("filament_settings_id", i) or "" for i in used]
    fil_name = result.setting("filament_settings_id", extruder) or ""
    preset = find_filament(bundle, fil_name)
    if preset is not None:
        fil_name = str(preset.name)
    config = _config(preset) if preset is not None else {}
    ident = preset_identity(bundle, fil_name, config) if preset is not None else None
    printer = printer_info(bundle)
    head = result.toolhead(extruder)
    nozzle = result.number("nozzle_diameter", head - 1 if head is not None else extruder)
    if nozzle is None and not result.values("nozzle_diameter") and len(used) == 1:
        nozzle = printer["nozzle"]
    model = result.setting("printer_model") or printer["model"]
    cls = habits.material_class(ident.material, ident.product) if ident else \
        habits.material_class(result.setting("filament_type", extruder) or "", "")
    sliced_printer = result.setting("printer_settings_id") or ""
    mine = store().get(ident, model, nozzle, sliced_printer) if ident and nozzle else {}
    same_printer = (sliced_printer == printer["name"] if sliced_printer
                    else result.setting("printer_model") == printer["model"])
    meta = {}
    if fil_name.startswith(FF_PREFIX):
        _, meta = find_saved(bundle, fil_name[len(FF_PREFIX):])
        meta = meta or {}
    return {"cls": cls, "measured": mine, "filament": fil_name, "extruder": extruder, "nozzle": nozzle,
            "head": head, "nozzle_type": result.nozzle_type(extruder, head),
            "model": model, "identity": ident,
            "filaments": [{"extruder": i, "name": n, "label": orca_presets.bare_name(n),
                           "grams": result.filament_used(i)[1]} for i, n in zip(used, names)],
            "process": result.setting("print_settings_id") or "", "spoolman_id": meta.get("spoolman_id"),
            "bed_range": meta.get("bed_range"),
            "printer_preset": printer["name"] if same_printer else "",
            "label": orca_presets.bare_name(fil_name) if fil_name else ""}


def fetcher(refresh=False):
    """The network reader with FilaForge's cache: a filament looked at once is read from the copy afterwards (half a
    year), refresh downloads again."""
    from .core.net import KEEP
    return Fetcher(os.path.join(own_dir(), "cache"), ttl=KEEP, refresh=refresh)


def store():
    return measured.Store(own_dir())


def _identity(data):
    return research.identity_from(data or {})


def print_journal():
    return journal.Journal(own_dir())


def journal_key(path, at, extruder):
    """One slice of one filament: the journal keeps one outcome for it."""
    return "%s|%.3f|%d" % (os.path.basename(path or ""), at or 0.0, extruder)


def journal_info(entries, ctx, key):
    """The journal part of a pre-flight report: what is logged for this slice, the limits learned for the printer
    and material, the newest entries."""
    learned = journal.learn(entries, ctx["model"], ctx["cls"])
    logged = next((e for e in reversed(entries) if e.get("key") == key), None)
    same = [e for e in entries if e.get("model") == ctx["model"] and e.get("cls") == ctx["cls"]]
    return {"key": key, "logged": logged and logged.get("outcome"), "logged_id": logged and logged.get("id"),
            "limits": learned, "count": len(same), "needed": journal.MIN_ENTRIES,
            "recent": [{k: e.get(k) for k in ("id", "at", "file", "label", "outcome", "metrics")}
                       for e in list(reversed(entries))[:8]]}


class Tab:
    """The page's messages. post: posts a dict to the page (any thread)."""

    def __init__(self, post):
        self.post = post
        self.busy = set()
        self.preflight_request = 0
        self.loaded_spools = {}
        self.spoolman_request = 0
        self.spoolman_preview = None
        self.process_preview = None
        self.process_plan_id = 0
        self.process_plan = None
        self.process_undo = None
        self.process_selecting = False

    def reply(self, cmd, **data):
        try:
            self.post(dict(data, cmd=cmd))
        except Exception:
            log.exception("post_message failed")

    def fail(self, cmd, error):
        text = str(error) or error.__class__.__name__
        log.warning("%s: %s", cmd, text)
        self.reply("error", where=cmd, message=text)

    def handle(self, data):
        if not isinstance(data, dict):
            return
        cmd = data.get("cmd")
        handler = getattr(self, "on_" + str(cmd), None)
        if handler is None:
            return
        try:
            handler(data)
        except Exception as error:
            log.error("%s failed:\n%s", cmd, traceback.format_exc())
            self.fail(cmd, error)

    # -- start
    def on_init(self, data):
        bundle = orca.host.preset_bundle()
        if not getattr(Tab, "_repaired", False):
            Tab._repaired = True
            repair_processes(bundle)
        settings = read_settings()
        self.reply("init", version=VERSION, settings=settings, printer=printer_info(bundle),
                   processes=process_list(bundle), saved=saved_presets(bundle), habits=habits_info(),
                   pending=attempts().pending())
        try:
            self.on_review({"quiet": True})
        except Exception:
            log.exception("review on start")

    # -- pre-flight
    def on_preflight(self, data):
        retry = None
        with Preflight.lock:
            if self.post not in Preflight.listeners:
                Preflight.listeners.append(self.post)
            generation = Preflight.generation
            if generation != Preflight.result_generation:
                self.reply("preflight", report=None, status="reading")
                return  # the next completed export will notify the page
            result, path, model, at = Preflight.result, Preflight.path, Preflight.model, Preflight.at
            comparison = Preflight.comparison
            self.preflight_request += 1
            request = self.preflight_request
            if result is None:
                status = Preflight.read_status
                if data.get("retry") and path and status in ("permission", "unreadable"):
                    Preflight.generation += 1
                    retry = (path, Preflight.generation, model)
                    status = "reading"
                self.reply("preflight", report=None, status=status)
        if retry is not None:
            spawn(Preflight._read, *retry)
        if result is None:
            return
        bundle = orca.host.preset_bundle()
        primary = preflight_context(bundle, result)
        contexts = [primary if slot["extruder"] == primary["extruder"] else
                    preflight_context(bundle, result, slot["extruder"]) for slot in primary["filaments"]]
        title = model or plate_title() or os.path.basename(path)
        settings = read_settings()
        url = settings["spoolman_url"]
        remembered = read_spool_assignments() if url and any(ctx["spoolman_id"] for ctx in contexts) else {}
        use_journal = bool(settings.get("print_journal"))
        loaded = self.loaded_spools.copy()
        load_spools = data.get("spools") is True

        def work():
            reports = []
            available = {}
            logged = print_journal().entries() if use_journal else []
            for ctx in contexts:
                fid = ctx["spoolman_id"]
                linked = bool(url and fid and ctx["printer_preset"])
                key = (url, ctx["printer_preset"], ctx["head"] or 0, ctx["extruder"], fid)
                suggested_id = remembered.get(key) if linked else None
                selected_id = loaded.get(key) if linked and loaded.get(key) == suggested_id else None
                if linked and (load_spools or selected_id is not None) and fid not in available:
                    try:
                        available[fid] = spoolman.Client(url).spools(fid)
                    except (spoolman.SpoolmanError, ValueError) as error:
                        available[fid] = None
                        log.info("pre-flight Spoolman: %s", error)
                options = available.get(fid) if linked else None
                spool = next((item for item in (options or []) if item["id"] == selected_id), None)
                weight = spoolman.spool_weight(spool)
                if weight is not None:
                    ctx["spool_left_g"] = weight
                    ctx["spool_label"] = "#%s" % selected_id
                ctx["cooling"] = bool(settings.get("check_cooling"))
                if use_journal:
                    ctx["journal_limits"] = journal.learn(logged, ctx["model"], ctx["cls"])
                report = preflight.check(result, ctx)
                if use_journal:
                    report["journal"] = journal_info(logged, ctx, journal_key(path, at, ctx["extruder"]))
                report["can_fit"] = bool(ctx["identity"]) and any(
                    f["code"] in ("flow_over_measured", "flow_at_limit") for f in report["findings"])
                report.update(filament=ctx["filament"], filament_label=ctx["label"], cls=ctx["cls"],
                              model=ctx["model"], nozzle=ctx["nozzle"], extruder=ctx["extruder"],
                              head=ctx["head"], nozzle_type=ctx["nozzle_type"],
                              filament_used_g=result.filament_used(ctx["extruder"])[1],
                              spool_unknown=bool(fid and weight is None), spool_linked=linked,
                              spool_options=options, spool_id=selected_id, spool_left_g=weight,
                              spool_suggestion=suggested_id if selected_id is None else None)
                reports.append(report)
            selected = next(r for r in reports if r["extruder"] == primary["extruder"])
            report = dict(selected, file=title, at=at, generation=generation, comparison=comparison,
                          filaments=primary["filaments"], process=primary["process"], checks=reports,
                          shared_temperatures=preflight.shared_temperatures(result, contexts),
                          options={key: bool(settings.get(key)) for key in OPTIONS})
            with Preflight.lock:
                if generation == Preflight.generation and request == self.preflight_request:
                    self.reply("preflight", report=report)
        spawn(work)

    def on_preflight_spool(self, data):
        _, _, _, _, ctx, _ = self._preflight_target(data)
        url = read_settings()["spoolman_url"]
        fid, printer, slot = ctx["spoolman_id"], ctx["printer_preset"], ctx["extruder"]
        spool_id = data.get("spool")
        if not (url and fid and printer) or (spool_id is not None and (type(spool_id) is not int or spool_id < 1)):
            raise ValueError("pf_preview_stale")
        key = (url, printer, ctx["head"] or 0, slot, fid)
        saved = read_spool_assignments()
        for old, previous_spool in list(saved.items()):
            if (old[:4] == key[:4]
                    or (spool_id is not None and old[0] == url and previous_spool == spool_id)):
                del saved[old]
        if spool_id is not None:
            saved[key] = spool_id
        files.write_json(os.path.join(own_dir(), SPOOL_ASSIGNMENTS),
                         [[*scope, saved_id] for scope, saved_id in saved.items()], indent=1)
        self.loaded_spools = {scope: confirmed for scope, confirmed in self.loaded_spools.items()
                              if saved.get(scope) == confirmed}
        if spool_id is not None:
            self.loaded_spools[key] = spool_id
        self.on_preflight({"spools": True})

    def on_calib_target(self, data):
        """The filament preset whose measurements a calibration result goes into, for the page without a search:
        its identity, its measurements and the values it prints with now."""
        bundle = orca.host.preset_bundle()
        name = str(data.get("filament") or "")
        preset = find_filament(bundle, name)
        if preset is None:
            slots = plate_filaments(bundle)
            if not slots:
                raise ValueError("defect_no_filament")
            preset = slots[0][1]
            name = str(preset.name)
        config = _config(preset)
        ident = preset_identity(bundle, name, config)
        current = {k: _clean(config.get(k)) for k in ("filament_flow_ratio", "pressure_advance",
                                                      "filament_max_volumetric_speed", "nozzle_temperature",
                                                      "filament_retraction_length")}
        self.reply("calib_target", name=name, label=orca_presets.bare_name(name), test=data.get("test"),
                   identity={"brand": ident.brand, "material": ident.material, "product": ident.product,
                             "colour": ident.colour, "label": ident.label()},
                   sections=store().sections(ident), current=current, printer=printer_info(bundle))

    def on_preflight_accept(self, data):
        """The user vouches for a limit the preset already has (it printed well at it): kept as their measurement
        for this filament, printer and nozzle, so the check stops asking for a test."""
        _, _, _, _, ctx, result = self._preflight_target(data)
        values = next((f["accept"] for f in preflight.check(result, ctx)["findings"] if "accept" in f), None)
        if not values or not ctx["nozzle"] or not ctx["model"]:
            raise ValueError("pf_preview_stale")
        ident, section, nozzle = ctx["identity"], ctx["model"], ctx["nozzle"]
        old = store().sections(ident).get(section) or {}
        keep = {k: v for k, v in measured.section_values(old, nozzle).items() if not str(k).startswith("_")}
        store().set(ident, section, dict(keep, **values), nozzle)
        self.reply("preflight_accepted", values=values)
        self.on_preflight({})

    def on_preflight_process(self, data):
        """Preview the exact overrides before writing or selecting a process preset."""
        if self.process_selecting:
            return
        self.process_preview = None
        bundle, _, _, proc, ctx, result = self._preflight_target(data)
        generation = data["generation"]
        if not result.setting("printer_settings_id") and not result.setting("printer_model"):
            raise ValueError("pf_preview_stale")
        ident = ctx["identity"]
        if ident is None:
            raise ValueError("defect_no_filament")
        if proc is None:
            raise ValueError("defect_no_process")
        proc_name = str(proc.name)
        config = _config(proc)
        limit = (ctx["measured"] or {}).get("max_volumetric_speed") or result.number(
            "filament_max_volumetric_speed", ctx["extruder"])
        printer = printer_info(bundle)
        settings = read_settings()
        table = habits.table(settings["habits"])
        machine = machine_limits(bundle)
        changes = process.fit_overrides(config, ctx["nozzle"] or printer["nozzle"], limit,
                                        ident.material, ident.product, machine, table)
        label = orca_presets.bare_name(ctx["filament"]) or ident.label()
        stem = (proc_name[len(FF_PREFIX):] if proc_name.startswith(FF_PREFIX)
                else writer.with_marker(process.process_name(proc_name, label)))
        target = writer.safe_name(stem)
        occupied = {s["name"].casefold() for s in saved_presets(bundle)}
        for i in range(bundle.prints.size()):
            name = re.sub(r"^_local/[^/]+/", "", str(bundle.prints.preset(i).name))
            occupied.add(name.casefold())
        suffix = 2
        while target.casefold() in occupied:
            end = " (%d)" % suffix
            target = writer.safe_name(stem[:120 - len(end)] + end)
            suffix += 1
        own_base = not is_system(bundle.prints, proc_name)
        preset = process.preset(proc_name, target, [printer["name"]] if printer["name"] else [], changes,
                                config if own_base else None)
        target_context = (generation, ctx["extruder"], ctx["filament"], printer, machine, review.config_hash(config))
        self.process_preview = (target_context, preset, limit, len(changes))
        self.reply("preflight_preview", generation=generation, name=target, base=proc_name, limit=limit,
                   extruder=ctx["extruder"], filament=ctx["filament"],
                   changes=[dict(c, before=config.get(c["key"])) for c in changes])

    def on_preflight_process_confirm(self, data):
        if self.process_selecting:
            return
        plan = self.process_preview
        self.process_preview = None
        bundle, _, _, proc, ctx, _ = self._preflight_target(data)
        printer_info_now = printer_info(bundle)
        context = (data["generation"], ctx["extruder"], ctx["filament"], printer_info_now,
                   machine_limits(bundle), review.config_hash(_config(proc)))
        if plan is None or plan[0] != context:
            raise ValueError("pf_preview_stale")
        _, preset, limit, count = plan
        printer = printer_info_now["name"]
        target = preset["name"]
        if not count or find_saved(bundle, target)[1] or bundle.prints.find_preset(target):
            raise ValueError("pf_preview_stale")
        editor = getattr(getattr(getattr(orca.host, "preset", None), "process", None), "begin_update", None)
        if editor is None:
            self.reply("preflight_selected", name=target, ok=False)
            return
        previous = _selected(bundle.prints)
        previous = str(previous.name) if previous is not None else ""
        install(preset, bundle, printer)
        self.reply("preflight_process", name=target, changes=count, limit=limit, saved=saved_presets(bundle))
        full = FF_PREFIX + target
        self._select_process(editor, (full, target), printer, previous=previous)

    def on_preflight_process_undo(self, data):
        if self.process_selecting or self.process_undo is None:
            return
        printer, applied, previous = self.process_undo
        bundle = orca.host.preset_bundle()
        current = _selected(bundle.prints)
        editor = getattr(getattr(getattr(orca.host, "preset", None), "process", None), "begin_update", None)
        if (editor is None or printer_info(bundle)["name"] != printer or current is None
                or str(current.name) not in applied or bundle.prints.find_preset(previous) is None):
            raise ValueError("pf_undo_stale")
        self._select_process(editor, (previous,), printer, undo=True)

    def _select_process(self, editor, names, printer, previous="", undo=False):
        self.process_selecting = True
        def select():
            ok = False
            for name in names:
                try:
                    editor(name).commit()
                    ok = True
                    break
                except Exception as error:
                    log.info("selecting %s: %s", name, error)
            if ok:
                self.process_undo = (printer, names, previous) if previous and not undo else None
            self.process_selecting = False
            self.reply("preflight_selected", name=names[-1], ok=ok, undo=undo,
                       previous=self.process_undo[2] if self.process_undo else "")
        try:
            spawn(select)
        except Exception:
            self.process_selecting = False
            raise

    def _preflight_target(self, data):
        with Preflight.lock:
            result = Preflight.result
            if (result is None or data.get("generation") != Preflight.generation
                    or Preflight.result_generation != Preflight.generation):
                raise ValueError("pf_preview_stale")
        bundle = orca.host.preset_bundle()
        slot = data.get("extruder")
        if type(slot) is not int or slot not in result.used_extruders():
            raise ValueError("pf_preview_stale")
        ctx = preflight_context(bundle, result, slot)
        active_filaments = dict(plate_filaments(bundle))
        chosen = active_filaments.get(slot + 1)
        current_process = _selected(bundle.prints)
        sliced_printer = result.setting("printer_settings_id")
        printer = printer_info(bundle)
        current_name = str(getattr(current_process, "name", ""))
        raw_nozzles = str(bundle.full_config_value("nozzle_diameter") or "").split(",")
        nozzle_index = ctx["head"] - 1 if ctx["head"] is not None else slot
        nozzle = measured.nozzle_tag(raw_nozzles[nozzle_index] if nozzle_index < len(raw_nozzles) else raw_nozzles[0])
        sliced_nozzle = measured.nozzle_tag(result.setting("nozzle_diameter", nozzle_index))
        sliced_presets = {item["extruder"]: find_filament(bundle, item["name"]) for item in ctx["filaments"]}
        if (chosen is None or str(chosen.name) != ctx["filament"] or ctx["filament"] != data.get("filament")
                or not current_name or ctx["process"] not in (current_name, re.sub(r"^_local/[^/]+/", "", current_name))
                or (sliced_printer and sliced_printer != printer["name"])
                or (ctx["model"] and ctx["model"] != printer["model"])
                or (sliced_nozzle and nozzle and sliced_nozzle != nozzle)
                or any(preset is None or str(getattr(active_filaments.get(extruder + 1), "name", "")) != str(preset.name)
                       for extruder, preset in sliced_presets.items())):
            raise ValueError("pf_preview_stale")
        _, info, chosen, proc_preset = defect_context(bundle, slot + 1)
        return bundle, info, chosen, proc_preset, ctx, result

    def on_preflight_apply(self, data):
        bundle, info, chosen, proc_preset, ctx, result = self._preflight_target(data)
        ctx["cooling"] = bool(read_settings().get("check_cooling"))
        changes = next((f.get("changes") for f in preflight.check(result, ctx)["findings"]
                        if f["code"] == data.get("code")), None)
        if not changes:
            raise ValueError("pf_preview_stale")
        self._apply_fixes(bundle, info, chosen, proc_preset, changes, [data.get("code")])

    def on_preflight_apply_all(self, data):
        """Every finding's fix at once, written in one go: a finding whose change clashes with an earlier one's
        (the same setting, another value) is left out and named."""
        bundle, info, chosen, proc_preset, ctx, result = self._preflight_target(data)
        ctx["cooling"] = bool(read_settings().get("check_cooling"))
        codes, skipped, merged = preflight_merge(preflight.check(result, ctx)["findings"])
        if not codes:
            raise ValueError("pf_preview_stale")
        self._apply_fixes(bundle, info, chosen, proc_preset, merged, codes, skipped)

    def _apply_fixes(self, bundle, info, chosen, proc_preset, changes, codes, skipped=()):
        """Write the changes and select the process they went into, so the next slice uses them. The filament can't
        be selected from a plugin: a new copy of it is named for the user to pick."""
        current = _selected(bundle.prints)
        current = str(current.name) if current is not None else ""
        written = write_fix(bundle, info, chosen, proc_preset, changes, reason="preflight")
        new_filament = any(c["kind"] == "filament" for c in written["created"])
        target = written.get("process")
        full = FF_PREFIX + target if target else ""
        editor = getattr(getattr(getattr(orca.host, "preset", None), "process", None), "begin_update", None)
        select = bool(target and current not in (full, target) and editor is not None and not self.process_selecting)
        self.reply("preflight_applied", code=codes[0], codes=list(codes), skipped=list(skipped), written=written,
                   pick_filament=written["filament"] if new_filament else "", selecting=select,
                   saved=saved_presets(bundle))
        if select:
            self._select_process(editor, (full, target), printer_info(bundle)["name"], previous=current)

    def on_journal_log(self, data):
        """Log how the checked print came out: data {generation, extruder, outcome}."""
        if not read_settings().get("print_journal"):
            raise ValueError("journal_off")
        with Preflight.lock:
            result, path, model, at = Preflight.result, Preflight.path, Preflight.model, Preflight.at
            if result is None or data.get("generation") != Preflight.generation:
                raise ValueError("pf_preview_stale")
        slot = data.get("extruder")
        if type(slot) is not int or slot not in result.used_extruders():
            raise ValueError("pf_preview_stale")
        ctx = preflight_context(orca.host.preset_bundle(), result, slot)
        entry = {"key": journal_key(path, at, slot), "file": model or plate_title() or os.path.basename(path),
                 "printer": ctx["printer_preset"] or result.setting("printer_settings_id") or "",
                 "model": ctx["model"], "filament": ctx["filament"], "label": ctx["label"], "cls": ctx["cls"],
                 "nozzle": ctx["nozzle"], "process": ctx["process"],
                 "metrics": preflight.metrics(result, slot),
                 "findings": [f["code"] for f in preflight.check(result, dict(ctx, cooling=True))["findings"]]}
        stored = print_journal().log(entry, data.get("outcome"))
        log.info("journal: %s %s -> %s", stored["file"], stored["label"], stored["outcome"])
        self.reply("journal_logged", id=stored["id"], outcome=stored["outcome"])
        self.on_preflight({})

    def on_journal_remove(self, data):
        if print_journal().remove(str(data.get("id") or "")):
            self.reply("journal_removed", id=data.get("id"))
        self.on_preflight({})

    def on_orca_filaments(self, data):
        self.reply("orca_filaments", items=user_filaments(orca.host.preset_bundle()))

    def on_settings(self, data):
        changes = {}
        if "spoolman_url" in data:
            url = str(data.get("spoolman_url") or "").strip()
            if url:
                spoolman.base_url(url)
            changes["spoolman_url"] = url
        if data.get("language") in ("auto", *UI_LANGUAGES):
            changes["language"] = data["language"]
        if isinstance(data.get("online"), bool):
            changes["online"] = data["online"]
        for key in OPTIONS:
            if isinstance(data.get(key), bool):
                changes[key] = data[key]
        if isinstance(data.get("habits"), dict):
            changes["habits"] = habits.clean_overrides(data["habits"])
        if isinstance(data.get("enclosed"), dict):
            name = str(data["enclosed"].get("printer") or "").strip()
            have = [p for p in read_settings()["enclosed_printers"] if p != name]
            changes["enclosed_printers"] = have + [name] if name and data["enclosed"].get("on") else have
        self.reply("settings", settings=write_settings(changes))

    def on_open_url(self, data):
        url = str(data.get("url") or "")
        if url.startswith(("https://", "http://")):
            webbrowser.open(url)

    # -- Spoolman
    def on_spoolman_list(self, data):
        url = read_settings()["spoolman_url"]

        def work():
            try:
                self.reply("spoolman_list", filaments=spoolman.Client(url).filaments())
                remember_origin(spoolman.base_url(url))
            except Exception as error:
                self.fail("spoolman_list", error)
        spawn(work)

    # -- look-up
    def on_research(self, data):
        identity = _identity(data)
        bundle = orca.host.preset_bundle()
        printer = printer_info(bundle)
        presets = filament_presets(bundle, identity)
        own = None
        own_name = data.get("orca_preset")
        if isinstance(own_name, str) and own_name:
            config = preset_config(bundle.filaments, own_name)
            own = {"name": own_name, "vendor": _clean(config.get("filament_vendor")),
                   "type": _clean(config.get("filament_type")), "is_system": False, "compatible": True,
                   "config": config}
            presets = [p for p in presets if p["name"] != own_name]
        process_config = {}
        try:
            process_config = preset_config(bundle.prints, printer["process"]) if printer["process"] else {}
        except ValueError:
            pass
        settings = read_settings()
        tested_store = store().get(identity, printer["model"], printer["nozzle"], printer["name"])
        spool_id = data.get("spoolman_id")
        urls = [u for u in (data.get("sheet_urls") or []) if isinstance(u, str) and u.startswith(("https://",
                                                                                                    "http://"))]
        files = [f for f in (data.get("sheet_files") or []) if isinstance(f, dict)][:3]
        online = bool(settings.get("online", True)) and data.get("online") is not False

        reader = fetcher(bool(data.get("refresh")))

        def work():
            try:
                tested = merge.measured_observations(tested_store, "Your measurement (FilaForge)")
                if spool_id and settings["spoolman_url"]:
                    try:
                        filament = spoolman.Client(settings["spoolman_url"]).filament(spool_id)
                        have = {o.key for o in tested}
                        tested += [o for o in spoolman.tested(filament, printer["name"], printer["model"]) if o.key not in have]
                    except spoolman.SpoolmanError as error:
                        self.reply("progress", step="spoolman", message=str(error))
                result = research.run(identity, presets, reader, process_config, tested, urls, files,
                                      progress=lambda step: self.reply("progress", step=step), use_online=online,
                                      own=own, table=habits.table(settings["habits"]), printer=printer,
                                      enclosed_printers=settings["enclosed_printers"])
                for report in result["reports"]:
                    if report["source"] == "tds" and report["ok"]:
                        remember_origin(report["url"])
                result.update(printer=printer, measured=store().sections(identity),
                              request=data.get("request"), spoolman_id=spool_id,
                              preset_name=writer.with_marker(orca_presets.bare_name(own["name"]) if own
                                                             else identity.label()), licences=[ofd.LICENCE, spoolmandb.LICENCE],
                              network={"downloads": reader.downloads, "cached": reader.hits, "since": reader.oldest,
                                       "online": online})
                self.reply("result", **result)
            except Exception as error:
                log.error("research failed:\n%s", traceback.format_exc())
                self.fail("research", error)
        spawn(work)

    # -- tested values
    def on_save_measured(self, data):
        identity = _identity(data.get("identity"))
        section = str(data.get("section") or "*").strip() or "*"
        nozzle = measured.nozzle_tag(data.get("nozzle")) or printer_info(orca.host.preset_bundle())["nozzle"]
        sections = store().set(identity, section, data.get("values") or {}, nozzle)
        self.reply("measured", sections=sections, nozzle=measured.nozzle_tag(nozzle))

    # -- OrcaSlicer filament preset
    def on_make_preset(self, data):
        identity = _identity(data.get("identity"))
        bundle = orca.host.preset_bundle()
        printer = printer_info(bundle)
        name = writer.safe_name(writer.with_marker(str(data.get("name") or identity.label())))
        name, renamed = unique_name(name, printer, bundle)
        base_name = str(data.get("base") or "")
        base_config = preset_config(bundle.filaments, base_name) if base_name else {}
        values = {}
        for row in data.get("settings") or []:
            key, value = str(row.get("orca_key") or ""), str(row.get("value") or "").strip()
            if key == adaptive.MODEL and value:
                value = adaptive.text(adaptive.parse(value))
            if key and value and (key == adaptive.MODEL or key in writer.NUMERIC_KEYS or key == "filament_notes"):
                values[key] = value
        if "filament_type" not in base_config:
            values["filament_type"] = identity.material
        else:
            values.setdefault("filament_type", identity.material)
        mode = str(data.get("cooling") or "standard")
        cooled = cooling.apply(values, mode, habits.material_class(identity.material, identity.product), base_config)
        values.update(cooled)
        if {"fan_min_speed", "fan_max_speed"} & values.keys():
            low = review.number(values.get("fan_min_speed", base_config.get("fan_min_speed")))
            high = review.number(values.get("fan_max_speed", base_config.get("fan_max_speed")))
            if low is not None and high is not None and low > high:
                raise ValueError("fan_conflict")
        preset = writer.filament_preset(name, base_config, values, printer["name"], identity,
                                        measured.identity_key(identity),
                                        "FilaForge %s from %s" % (VERSION, base_name or "defaults"))
        spool = data.get("spoolman_id")
        meta = preset_meta(preset, base_name, base_config, values, identity,
                           spool if isinstance(spool, int) and not isinstance(spool, bool) else None)
        bed_range = preflight.declared_bed_range(data.get("bed_range"))
        if bed_range is not None:
            meta["bed_range"] = bed_range
        if cooled:
            meta["cooling"] = mode
        plain = bare_filament(preset, identity, printer["name"])
        report = []
        path = install(preset, bundle, printer["name"], meta, plain=plain, report=report)
        self.reply("saved", kind="filament", name=name, path=path, renamed=renamed, saved=saved_presets(bundle),
                   cooling=cooled, **install_notes(report))

    def on_remove_preset(self, data):
        bundle = orca.host.preset_bundle()
        name = str(data.get("name") or "")
        target, _ = find_saved(bundle, name)
        if target is not None:
            target.remove(name, orca.host.preset.bundles.reload_local)
        self.reply("saved", kind="removed", name=name, saved=saved_presets(bundle))

    # -- Spoolman write
    def on_spoolman_plan(self, data):
        self._spoolman(data, write=False)

    def on_spoolman_write(self, data):
        self._spoolman(data, write=True)

    def _spoolman(self, data, write):
        url = read_settings()["spoolman_url"]
        fid = int(data.get("spoolman_id"))
        section = str(data.get("section") or "*")
        values = {str(r["orca_key"]): str(r["value"]) for r in data.get("settings") or []
                  if r.get("orca_key") and str(r.get("value", "")).strip()}
        if write:
            preview = self.spoolman_preview
            if preview is None or preview[:4] != (data.get("plan"), url, fid, section):
                raise ValueError("sp_plan_stale")
            values, allowed, expected = preview[4:]
            overwrite = [k for k in data.get("overwrite") or [] if k in allowed]
            self.spoolman_preview = None
        else:
            self.spoolman_request += 1
            request = self.spoolman_request
            self.spoolman_preview = None

        def work():
            try:
                client = spoolman.Client(url)
                if write:
                    result = client.write_settings(fid, section, values, overwrite, expected=expected)
                    self.reply("spoolman_written", section=section, id=fid, **result)
                else:
                    current = spoolman.settings_of(client.filament(fid))
                    if current is None:
                        raise spoolman.SpoolmanError("orca_settings_invalid")
                    result = spoolman.merge_settings(current, section, values)
                    result.pop("data")
                    if request == self.spoolman_request:
                        snapshot = spoolman.settings_snapshot(current, section, values)
                        self.spoolman_preview = (request, url, fid, section, values, result["differs"], snapshot)
                        self.reply("spoolman_plan", plan=request, section=section, id=fid, values=values, **result)
            except Exception as error:
                self.fail("spoolman_write" if write else "spoolman_plan", error)
        spawn(work)

    # -- process
    def on_process_plan(self, data):
        self.process_plan = None
        bundle = orca.host.preset_bundle()
        printer = printer_info(bundle)
        base_name = str(data.get("process") or printer["process"])
        config = preset_config(bundle.prints, base_name)
        if not getattr(bundle.prints.find_preset(base_name), "is_compatible", True):
            raise ValueError("process_plan_stale")
        mvs = float(data.get("max_volumetric_speed") or 0) or None
        identity = _identity(data.get("identity"))
        variant = str(data.get("variant") or "standard")
        sizes = plate_sizes() if variant == "plate" else []
        used = process.variant_for(sizes) if variant == "plate" else (variant if variant in process.VARIANTS
                                                                      else "standard")
        settings = read_settings()
        table = habits.table(settings["habits"])
        cls = habits.material_class(identity.material, identity.product)
        machine = machine_limits(bundle)
        changes = process.fit_overrides(config, printer["nozzle"], mvs, identity.material, identity.product,
                                        machine, table, used)
        label = identity.label() + ("" if used == "standard" else " small parts")
        name = writer.with_marker(process.process_name(base_name, label))
        self.process_plan_id += 1
        self.process_plan = (self.process_plan_id, printer, machine, base_name, review.config_hash(config), changes)
        self.reply("process_plan", plan=self.process_plan_id, base=base_name, name=writer.safe_name(name),
                   changes=changes, variant=used,
                   asked=variant, sizes=[[round(x), round(y)] for x, y in sizes],
                   layer_height=_clean(config.get("layer_height")), material_class=cls,
                   warnings=habits.warnings(cls, table.get(cls, {}), printer, settings["enclosed_printers"]))

    def on_process_save(self, data):
        plan = self.process_plan
        if plan is None or data.get("plan") != plan[0]:
            raise ValueError("process_plan_stale")
        _, planned_printer, machine, base_name, config_hash, changes = plan
        bundle = orca.host.preset_bundle()
        printer = printer_info(bundle)
        base = bundle.prints.find_preset(base_name)
        if (printer != planned_printer or machine_limits(bundle) != machine or base is None
                or not getattr(base, "is_compatible", True) or review.config_hash(_config(base)) != config_hash):
            self.process_plan = None
            raise ValueError("process_plan_stale")
        base_config = _config(base)
        own_base = not is_system(bundle.prints, base_name)
        name = writer.safe_name(writer.with_marker(str(data.get("name") or base_name)))
        name, renamed = unique_name(name, printer, bundle)
        preset = process.preset(base_name, name, [printer["name"]] if printer["name"] else [], changes,
                                base_config if own_base else None)
        path = install(preset, bundle, printer["name"])
        self.process_plan = None
        self.reply("saved", kind="process", name=name, path=path, renamed=renamed, saved=saved_presets(bundle))

    # -- the maker's products, to pick from
    def on_products(self, data):
        brand = str(data.get("brand") or "").strip()
        if len(brand) < 2 or not read_settings().get("online", True):
            self.reply("products", brand=brand, products=[])
            return

        def work():
            try:
                self.reply("products", brand=brand, products=ofd.products(fetcher(), brand))
            except Exception as error:
                log.info("products of %s: %s", brand, error)
                self.reply("products", brand=brand, products=[])
        spawn(work)

    def on_saved(self, data):
        self.reply("saved", kind="list", saved=saved_presets(orca.host.preset_bundle()))

    # -- the preset review, and what changed in OrcaSlicer
    def on_review(self, data):
        self.reply("review", issues=review_issues(orca.host.preset_bundle()), quiet=bool(data.get("quiet")))

    def _issue(self, bundle, data):
        items, users = review_inputs(bundle)
        for issue in review.run(items, users):
            if issue["code"] == data.get("code") and issue["preset"] == data.get("preset") and \
                    issue["details"].get("source", issue["preset"]) == data.get("source", issue["preset"]):
                item = next((i for i in items if i["name"] == issue["preset"]), None)
                return issue, item
        raise ValueError("review_gone")

    def on_review_fix(self, data):
        bundle = orca.host.preset_bundle()
        fix = str(data.get("fix") or "")
        issue, item = self._issue(bundle, data)
        if fix not in issue["fixes"]:
            raise ValueError("review_gone")
        name = issue["preset"]
        target, info = find_saved(bundle, name) if issue["ff"] else (None, None)
        reload_fn = orca.host.preset.bundles.reload_local
        note = ""
        if fix == "forget":
            target.forget(name)
        elif fix == "remove":
            target.remove(name, reload_fn)
        elif fix == "repair":
            repair_processes(bundle)
        elif fix in ("to_measured", "keep"):
            changes = issue["details"]["changes"]
            source = issue["details"]["source"]
            if fix == "to_measured":
                note = self._to_measured(bundle, info, item, changes, bool(data.get("spoolman")))
            now = {c["orca_key"]: c["now"] for c in changes}
            if source == name:
                target.update_meta(name, {"written": dict(info.get("written") or {}, **now)})
            else:
                ack = dict(info.get("ack") or {})
                ack[source] = dict(ack.get(source) or info.get("written") or {}, **now)
                target.update_meta(name, {"ack": ack})
        elif fix == "apply_measured":
            preset = read_json(info["file"])
            updates = {c["orca_key"]: c["now"] for c in issue["details"]["changes"]}
            updates.update({k: v for k, v in review.measured_updates({c["key"]: c["now"] for c in
                                                                      issue["details"]["changes"]}).items()
                            if k not in review.SYNC_KEYS})
            new = review.apply_values(preset, updates)
            target.save(new, reload_fn, dict(self._meta(info), written=review.tuned(new)), "measured")
        elif fix == "rebase":
            preset = read_json(info["file"])
            base_config = preset_config(bundle.filaments, info["base"])
            values = {}
            for key in info.get("set_keys") or []:
                value = preset.get(key)
                values[key] = value[0] if isinstance(value, list) and value else str(value or "")
            ident = saved_identity(info, item["config"])
            new = writer.filament_preset(name, base_config, values, info.get("printer", ""), ident,
                                         measured.identity_key(ident), preset.get("description", ""))
            new["filament_id"] = preset.get("filament_id", new["filament_id"])
            target.save(new, reload_fn, dict(self._meta(info), base_hash=review.config_hash(base_config),
                                             written=review.tuned(new)), "rebased")
        else:
            raise ValueError("review_gone")
        self.reply("review", issues=review_issues(bundle), fixed=fix, preset=name, note=note,
                   saved=saved_presets(bundle))

    @staticmethod
    def _meta(info):
        return {k: v for k, v in (info or {}).items() if k not in ("file", "kind")}

    def _to_measured(self, bundle, info, item, changes, to_spoolman):
        """Keep the changed values as the user's measurement (and in Spoolman); returns a note for the page."""
        model, nozzle = printer_facts(bundle, info.get("printer", ""))
        ident = saved_identity(info, item["config"])
        section = model or "*"
        shelf = store()
        values = measured.section_values(shelf.sections(ident).get(section), nozzle)
        values.update({c["key"]: c["now"] for c in changes})
        shelf.set(ident, section, values, nozzle)
        if not (to_spoolman and info.get("spoolman_id")):
            return "measured"
        url = read_settings()["spoolman_url"]
        if not url:
            return "measured"
        orca_values = {c["orca_key"]: "%g" % c["now"] for c in changes}
        try:
            spoolman.Client(url).write_settings(int(info["spoolman_id"]), section, orca_values, list(orca_values))
        except spoolman.SpoolmanError as error:
            log.warning("spoolman sync: %s", error)
            return "measured_no_spoolman"
        return "measured_spoolman"

    # -- print defects
    def _defect_reply(self, data, cmd="defect_plan", **extra):
        bundle = orca.host.preset_bundle()
        defect = str(data.get("defect") or "")
        ctx, info, _, _ = defect_context(bundle, data.get("slot"))
        shelf = attempts()
        ctx["tried"] = shelf.tried(defect, info["key"]) if defect else {}
        ctx["elsewhere"] = shelf.elsewhere(defect, info["cls"], info["model"], info["key"]) if defect else {}
        causes = defects.plan(defect, ctx, data.get("answers"), data.get("inputs")) if defect else []
        self.reply(cmd, defect=defect, causes=causes, info=info, pending=shelf.pending(), **extra)

    def on_defect_history(self, data):
        bundle = orca.host.preset_bundle()
        key = None
        if not data.get("all"):
            try:
                _, info, _, _ = defect_context(bundle, data.get("slot"))
                key = info["key"]
            except ValueError:
                key = None
        self.reply("defect_history", all=bool(data.get("all")) or key is None, items=attempts().history(key))

    def on_defect_context(self, data):
        self._defect_reply(dict(data, defect=""), "defect_context",
                           questions={k: [[q, list(o)] for q, o in v] for k, v in defects.QUESTIONS.items()},
                           inputs={k: list(v) for k, v in defects.INPUTS.items()}, list=list(defects.DEFECTS))

    def on_defect_plan(self, data):
        self._defect_reply(data)

    def on_defect_apply(self, data):
        bundle = orca.host.preset_bundle()
        defect, cause = str(data.get("defect") or ""), str(data.get("cause") or "")
        ctx, info, chosen, proc_preset = defect_context(bundle, data.get("slot"))
        shelf = attempts()
        ctx["tried"] = shelf.tried(defect, info["key"])
        ctx["elsewhere"] = shelf.elsewhere(defect, info["cls"], info["model"], info["key"])
        found = next((c for c in defects.plan(defect, ctx, data.get("answers"), data.get("inputs"))
                      if c["cause"] == cause), None)
        if found is None or found["kind"] not in ("change", "advice", "calibration"):
            raise ValueError("defect_gone")
        written = {"filament": None, "process": None, "created": []}
        if found["kind"] == "change":
            written = write_fix(bundle, info, chosen, proc_preset, found["changes"])
        record = shelf.add({"defect": defect, "cause": cause, "kind": found["kind"], "key": info["key"],
                            "label": info["filament_label"], "identity": info["identity"], "model": info["model"],
                            "nozzle": info["nozzle"], "filament": written["filament"], "process": written["process"],
                            "created": written["created"], "previous": written.get("previous") or {},
                            "changes": found["changes"], "why": found["why"],
                            "vars": found["vars"], "answers": data.get("answers") or {},
                            "inputs": data.get("inputs") or {}})
        self._defect_reply(data, applied=record, saved=saved_presets(bundle))

    def on_defect_outcome(self, data):
        bundle = orca.host.preset_bundle()
        outcome = str(data.get("outcome") or "")
        if outcome not in ("fixed", "better", "same", "worse"):
            raise ValueError("defect_gone")
        shelf = attempts()
        record = shelf.get(data.get("id"))
        if record is None or record.get("outcome"):
            raise ValueError("defect_gone")
        note = ""
        if outcome in ("same", "worse"):
            undo_fix(bundle, record)
            note = "undone" if record.get("changes") else ""
        else:
            keep = {review.SYNC_KEYS[c["key"]]: number for c in record.get("changes") or []
                    if c["target"] == "filament" and c["key"] in review.SYNC_KEYS
                    for number in [review.number(c["after"])] if number is not None}
            if keep:
                ident = research.identity_from(record["identity"])
                section = record.get("model") or "*"
                shelf_m = store()
                values = measured.section_values(shelf_m.sections(ident).get(section), record.get("nozzle"))
                values.update(keep)
                try:
                    shelf_m.set(ident, section, values, record.get("nozzle"))
                    note = "kept_measured"
                except ValueError as error:
                    log.info("defect outcome not kept as a measurement: %s", error)
        shelf.update(record["id"], outcome=outcome)
        self._defect_reply(dict(data, defect=record["defect"]), outcome=outcome, note=note,
                           saved=saved_presets(bundle))

    # -- earlier versions
    def on_history(self, data):
        bundle = orca.host.preset_bundle()
        names = {s["name"] for s in saved_presets(bundle)}
        entries = history.History(os.path.join(own_dir(), "history")).entries()
        self.reply("history", entries=[dict(e, current=e["name"] in names) for e in entries])

    def on_history_diff(self, data):
        entry = history.History(os.path.join(own_dir(), "history")).get(data.get("id"))
        if entry is None:
            raise ValueError("history_gone")
        _, info = find_saved(orca.host.preset_bundle(), entry["name"])
        current = {}
        if info and os.path.exists(info.get("file", "")):
            current = read_json(info["file"])
        self.reply("history_diff", id=data.get("id"), current=bool(current),
                   changes=history.differences(entry["preset"], current))

    def on_history_restore(self, data):
        bundle = orca.host.preset_bundle()
        entry = history.History(os.path.join(own_dir(), "history")).get(data.get("id"))
        if entry is None:
            raise ValueError("history_gone")
        meta = dict(entry.get("meta") or {})
        printer = meta.pop("printer", "")
        path = install(entry["preset"], bundle, printer, meta, "restored")
        self.reply("saved", kind="restored", name=entry["name"], path=path, saved=saved_presets(bundle))
