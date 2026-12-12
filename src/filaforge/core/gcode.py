"""Reads the G-code OrcaSlicer wrote: what each feature really extrudes, layer by layer.

The plan the settings describe is not what the printer does: OrcaSlicer caps speeds at the filament's max flow,
slows short layers down, and a wide line pushes more plastic than a narrow one at the same speed. This module
measures the result instead, from the file itself:

- every extruding move: its tool, feature (;TYPE:), length, time at its feed rate, volume and flow (mm³/s);
- every layer: its height, its time at the feed rates (without acceleration: a lower bound), its retractions,
  and the part fan (M106/M107) each feature printed with;
- the header and the config block OrcaSlicer appends: filament used, estimated time, the settings it sliced with.

Only the standard library and one pass over the file: given the filament diameter, a 100 MB file needs no more
memory than a small one (without it the moves wait for the config block at the end).
"""

import math
import re

# OrcaSlicer's feature names (;TYPE:) grouped into what the checks talk about
ROLES = {
    "outer wall": "outer_wall", "external perimeter": "outer_wall", "overhang wall": "overhang",
    "inner wall": "inner_wall", "perimeter": "inner_wall",
    "sparse infill": "sparse_infill", "internal infill": "sparse_infill",
    "internal solid infill": "solid_infill", "solid infill": "solid_infill",
    "top surface": "top_surface", "top solid infill": "top_surface",
    "bottom surface": "bottom_surface", "bridge": "bridge", "bridge infill": "bridge",
    "internal bridge": "internal_bridge", "gap infill": "gap_infill", "gap fill": "gap_infill",
    "support": "support", "support material": "support", "support interface": "support_interface",
    "support material interface": "support_interface", "support transition": "support",
    "skirt": "skirt", "brim": "brim", "skirt/brim": "brim", "ironing": "ironing",
    "prime tower": "prime_tower", "wipe tower": "prime_tower", "custom": "custom",
}
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)"
_WORD = re.compile(r"([A-Za-z])(" + _NUM + r")")
_TIME = re.compile(r"(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)?")
FLOW_ROLES = ("outer_wall", "inner_wall", "overhang", "sparse_infill", "solid_infill", "top_surface",
              "bottom_surface", "bridge", "internal_bridge", "gap_infill", "support", "support_interface", "brim")
_FLOW_ROLE_SET = frozenset(FLOW_ROLES)


def duration(text):
    """Seconds from OrcaSlicer's "1d 2h 3m 4s" (any part may be missing), or None."""
    match = _TIME.fullmatch(str(text or "").strip())
    if not match or not any(match.groups()):
        return None
    d, h, m, s = (int(x or 0) for x in match.groups())
    return float(((d * 24 + h) * 60 + m) * 60 + s)


class RoleStats:
    """Totals of one feature: time and volume, and the flows its moves ran at (weighted by time)."""

    __slots__ = ("time", "volume", "length", "max_flow", "hist")

    def __init__(self):
        self.time = 0.0
        self.volume = 0.0
        self.length = 0.0
        self.max_flow = 0.0
        self.hist = {}              # flow rounded to 0.01 mm³/s -> seconds

    def add(self, length, seconds, volume):
        self.time += seconds
        self.volume += volume
        self.length += length
        if seconds > 0:
            flow = volume / seconds
            self.max_flow = max(self.max_flow, flow)
            key = round(flow, 2)
            self.hist[key] = self.hist.get(key, 0.0) + seconds
            return key
        return None

    def time_above(self, flow):
        """Seconds this feature ran above flow (mm³/s)."""
        return sum(t for f, t in self.hist.items() if f > flow)

    def percentile(self, share):
        """The flow this feature stays under for share (0..1) of its time."""
        if not self.time:
            return 0.0
        left = self.time * share
        for f in sorted(self.hist):
            left -= self.hist[f]
            if left <= 1e-9:
                return f
        return max(self.hist)

    def as_dict(self):
        return {"time": round(self.time, 1), "volume": round(self.volume, 1), "length": round(self.length, 1),
                "max_flow": round(self.max_flow, 2), "p95_flow": self.percentile(0.95),
                "p99_flow": self.percentile(0.99),
                "mean_flow": round(self.volume / self.time, 2) if self.time else 0.0}


class Layer:
    __slots__ = ("index", "z", "height", "time_feed", "retractions", "volume", "roles", "tool_retractions",
                 "tool_volume", "tool_peak_flow", "tool_fan")

    def __init__(self, index, z=None, height=None):
        self.index = index
        self.z = z
        self.height = height
        self.time_feed = 0.0
        self.retractions = 0
        self.volume = 0.0
        self.roles = {}             # role -> seconds
        self.tool_retractions = {}
        self.tool_volume = {}
        self.tool_peak_flow = {}    # same flow bins and feature scope as the report
        self.tool_fan = {}          # (tool, role) -> [seconds, seconds × part fan %]

    def fan(self, tool, roles=None):
        """(seconds, mean part fan %) of tool's extruding moves on this layer, of roles or of all of them."""
        seconds = weighted = 0.0
        for (t, role), (sec, fan) in self.tool_fan.items():
            if t == tool and (roles is None or role in roles):
                seconds += sec
                weighted += fan
        return seconds, (weighted / seconds if seconds else 0.0)

    def as_dict(self):
        return {"index": self.index, "z": self.z, "height": self.height, "time_feed": round(self.time_feed, 2),
                "retractions": self.retractions,
                "volume": round(self.volume, 2)}


class Result:
    def __init__(self):
        self.header = {}            # "; key = value" lines outside the config block, and the header block
        self.config = {}            # the config block OrcaSlicer appends
        self.layers = []
        self.roles = {}
        self.tool_roles = {}
        self.travel_length = 0.0
        self.travel_time = 0.0
        self.retractions = 0
        self.moves = 0
        self.tools = set()          # T commands seen

    def role(self, name):
        return self.roles.get(name) or RoleStats()

    def values(self, key):
        """A setting from the config block as a list, one per extruder: preset names are written quoted and
        separated by ";" ("a";"b"), numbers by "," (0.4,0.4)."""
        value = self.config.get(key)
        if value is None:
            return []
        text = value.strip()
        parts = re.findall(r'"((?:[^"\\]|\\.)*)"', text) if text.startswith('"') else \
            [p for p in re.split(r"[;,]", text)]
        return [p.strip() for p in parts]

    def setting(self, key, index=0):
        """A setting from the config block; for a per-extruder list the value of extruder index."""
        values = self.values(key)
        if not values:
            return None
        return values[0] if len(values) == 1 else values[index] if 0 <= index < len(values) else None

    def used_extruders(self):
        """The extruders the print uses: from the grams used per extruder, else the T commands, else [0]."""
        grams = [x.strip() for x in str(self.header.get("filament used [g]", "")).split(",")]
        used = []
        for i, g in enumerate(grams):
            try:
                if float(g) > 0:
                    used.append(i)
            except ValueError:
                pass
        return sorted(set(used) | {tool for tool, roles in self.tool_roles.items() if roles}) or sorted(self.tools) or [0]

    def toolhead(self, slot):
        """One-based toolhead for a filament slot, when recorded in the sliced configuration."""
        mapping = self.values("filament_map")
        if 0 <= slot < len(mapping) and mapping[slot].isdigit() and int(mapping[slot]) > 0:
            return int(mapping[slot])
        if len(self.values("nozzle_diameter")) == 1 or self.setting("single_extruder_multi_material") in ("1", "true"):
            return 1
        return None

    def nozzle_type(self, slot, head):
        if head is None:
            return None
        types = self.values("nozzle_volume_type")
        kind = types[head - 1] if head <= len(types) else None
        volumes = self.values("filament_volume_map")
        if kind == "Hybrid" and len(volumes) == len(self.values("filament_settings_id")) and slot < len(volumes):
            return {"0": "Standard", "1": "High Flow", "3": "TPU High Flow",
                    "5": "E3D High Flow", "6": "Extra High Flow"}.get(volumes[slot], kind)
        return kind

    def number(self, key, index=0):
        try:
            return float(str(self.setting(key, index)).rstrip("%"))
        except (TypeError, ValueError):
            return None

    def total_time(self):
        for key in ("estimated printing time (normal mode)", "model printing time", "total estimated time"):
            seconds = duration(self.header.get(key))
            if seconds is not None:
                return seconds
        return sum(layer.time_feed for layer in self.layers) + 0.0

    def filament_used(self, index=None):
        """(mm, g) of filament from OrcaSlicer's summary lines: of extruder index, or of all of them; None where
        missing."""
        def amount(key):
            out = []
            for x in str(self.header.get(key, "")).split(","):
                try:
                    out.append(float(x))
                except ValueError:
                    out.append(None)
            if index is None:
                values = [v for v in out if v is not None]
                return round(sum(values), 2) if values else None
            return out[index] if index < len(out) else None
        return amount("filament used [mm]"), amount("filament used [g]")

    def summary(self):
        mm, g = self.filament_used()
        return {"layers": len(self.layers), "time": self.total_time(), "filament_mm": mm, "filament_g": g,
                "retractions": self.retractions, "travel": round(self.travel_length, 1),
                "roles": {k: v.as_dict() for k, v in sorted(self.roles.items())}}


def _arc_length(x0, y0, x1, y1, i, j, clockwise):
    cx, cy = x0 + i, y0 + j
    r = math.hypot(i, j)
    if r <= 0:
        return math.hypot(x1 - x0, y1 - y0)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    sweep = (a0 - a1) if clockwise else (a1 - a0)
    if sweep <= 0:
        sweep += 2 * math.pi
    return r * sweep


def parse(lines, filament_diameter=None):
    """Result of a G-code file read line by line (an open file or any iterable of str)."""
    if hasattr(lines, "seek") and lines.seekable():
        pos = lines.tell()
        klipper = _is_klipper(lines)
        lines.seek(pos)
    else:
        lines = list(lines)
        klipper = _is_klipper(lines)
    return _parse(lines, filament_diameter, klipper)


def _is_klipper(lines):
    return any(line.partition("=")[2].strip().strip('"').lower() == "klipper"
               for line in lines if line.lstrip().startswith("; gcode_flavor ="))


def _parse(lines, filament_diameter, klipper):
    out = Result()
    config_lines = []
    in_config = False
    x = y = z = e = 0.0
    feed = 0.0                  # mm/min
    relative_e = False
    relative_xyz = False
    role = "custom"
    tool = 0
    layer = Layer(0)
    out.layers.append(layer)
    started = False             # the first ;LAYER_CHANGE: moves before it (start G-code) are not a layer
    pending_z = None
    retracted = set()
    fan = 0.0                   # part cooling fan, % (M106 S0..255)
    moves = []                  # extruding moves kept until the filament diameter is known (from the config block)
    area = None
    if filament_diameter:
        area = math.pi * (filament_diameter / 2) ** 2

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line[0] == ";":
            body = line[1:].strip()
            if body.startswith("CONFIG_BLOCK_START"):
                in_config = True
                continue
            if body.startswith("CONFIG_BLOCK_END"):
                in_config = False
                continue
            if in_config:
                config_lines.append(body)
                continue
            upper = body.upper()
            if upper.startswith("TYPE:"):
                role = ROLES.get(body[5:].strip().lower(), body[5:].strip().lower().replace(" ", "_"))
            elif upper == "LAYER_CHANGE":
                if started:
                    layer = Layer(len(out.layers))
                    out.layers.append(layer)
                else:
                    started = True
                    layer.index = 0
                if pending_z is not None:
                    layer.z = pending_z
            elif upper.startswith("Z:"):
                try:
                    layer.z = pending_z = float(body[2:])
                except ValueError:
                    pass
            elif upper.startswith("HEIGHT:"):
                try:
                    if layer.height is None:
                        layer.height = float(body[7:])
                except ValueError:
                    pass
            elif " = " in body:
                key, _, value = body.partition(" = ")
                out.header.setdefault(key.strip(), value.strip())
            elif ": " in body:
                key, _, value = body.partition(": ")
                out.header.setdefault(key.strip().lower(), value.strip())
            continue
        code = line.split(";", 1)[0].strip()
        if not code:
            continue
        head = code.split(None, 1)[0].upper()
        if head in ("G0", "G1", "G2", "G3"):
            words = {k.upper(): float(v) for k, v in _WORD.findall(code[len(head):])}
            if "F" in words and words["F"] > 0:
                feed = words["F"]
            nx = (x + words["X"] if relative_xyz else words["X"]) if "X" in words else x
            ny = (y + words["Y"] if relative_xyz else words["Y"]) if "Y" in words else y
            nz = (z + words["Z"] if relative_xyz else words["Z"]) if "Z" in words else z
            de = 0.0
            if "E" in words:
                relative = relative_e or (klipper and relative_xyz)
                de = words["E"] if relative else words["E"] - e
                e = e + words["E"] if relative else words["E"]
            if head in ("G2", "G3") and ("I" in words or "J" in words):
                length = _arc_length(x, y, nx, ny, words.get("I", 0.0), words.get("J", 0.0), head == "G2")
                length = math.hypot(length, nz - z)
            else:
                length = math.sqrt((nx - x) ** 2 + (ny - y) ** 2 + (nz - z) ** 2)
            speed = feed / 60.0
            seconds = length / speed if speed > 0 and length > 0 else 0.0
            if length <= 1e-9 and de != 0:
                # extruder only: a retraction or an unretraction
                if de < 0:
                    if tool not in retracted:
                        out.retractions += 1
                        if started:
                            layer.retractions += 1
                            layer.tool_retractions[tool] = layer.tool_retractions.get(tool, 0) + 1
                    retracted.add(tool)
                else:
                    retracted.discard(tool)
                seconds = abs(de) / speed if speed > 0 else 0.0
                layer.time_feed += seconds if started else 0.0
            elif de > 0 and length > 0:
                retracted.discard(tool)
                out.moves += 1
                if started:
                    layer.time_feed += seconds
                    if area is None:
                        moves.append((layer, tool, role, length, seconds, de, fan))
                    else:
                        _record(out, layer, tool, role, length, seconds, de * area, fan)
            elif length > 0:
                if de < 0 and tool not in retracted:       # a wipe: retracting while moving
                    out.retractions += 1
                    if started:
                        layer.retractions += 1
                        layer.tool_retractions[tool] = layer.tool_retractions.get(tool, 0) + 1
                    retracted.add(tool)
                out.travel_length += length
                out.travel_time += seconds
                if started:
                    layer.time_feed += seconds
            x, y, z = nx, ny, nz
        elif head == "G92":
            words = {k.upper(): float(v) for k, v in _WORD.findall(code[3:])}
            if "E" in words:
                e = words["E"]
            x, y, z = words.get("X", x), words.get("Y", y), words.get("Z", z)
        elif head in ("M106", "M107"):
            words = {k.upper(): float(v) for k, v in _WORD.findall(code[4:])}
            # the part fan: no P, or P0/P1 (Bambu-style printers number the part fan 1, the aux fan 2)
            if words.get("P", 0) in (0, 1):
                fan = 0.0 if head == "M107" else max(0.0, min(100.0, words.get("S", 255.0) / 255.0 * 100.0))
        elif head == "M82":
            relative_e = False
        elif head == "M83":
            relative_e = True
        elif code.upper() == "G10":
            # Bare G10 is firmware retract. Parameterized G10 can set offsets or temperatures.
            if tool not in retracted:
                out.retractions += 1
                if started:
                    layer.retractions += 1
                    layer.tool_retractions[tool] = layer.tool_retractions.get(tool, 0) + 1
            retracted.add(tool)
        elif code.upper() == "G11":
            retracted.discard(tool)
        elif len(head) > 1 and head[0] == "T" and head[1:].isdigit():
            tool = int(head[1:])
            out.tools.add(tool)
        elif head == "G90":                     # as Marlin: absolute E too, until an M83 after it
            relative_xyz = False
            if not klipper:
                relative_e = False
        elif head == "G91":
            relative_xyz = True
    out.config = _config(config_lines)
    if moves:
        areas = {}
        for tool in out.tools | {0}:
            diameter = out.number("filament_diameter", tool) or 1.75
            areas[tool] = math.pi * (diameter / 2) ** 2
        for lay, tool, role, length, seconds, filament, fan_pct in moves:
            _record(out, lay, tool, role, length, seconds, filament * areas[tool], fan_pct)
    if not started:
        out.layers = []
    return out


def _record(out, layer, tool, role, length, seconds, volume, fan=0.0):
    tool_roles = out.tool_roles.setdefault(tool, {})
    for roles in (tool_roles, out.roles):
        stats = roles.get(role)
        if stats is None:
            stats = roles[role] = RoleStats()
        flow = stats.add(length, seconds, volume)
    if role in _FLOW_ROLE_SET and flow is not None and flow > layer.tool_peak_flow.get(tool, 0):
        layer.tool_peak_flow[tool] = flow
    layer.volume += volume
    layer.tool_volume[tool] = layer.tool_volume.get(tool, 0.0) + volume
    layer.roles[role] = layer.roles.get(role, 0.0) + seconds
    cell = layer.tool_fan.get((tool, role))
    if cell is None:
        cell = layer.tool_fan[(tool, role)] = [0.0, 0.0]
    cell[0] += seconds
    cell[1] += seconds * fan


def _config(lines):
    out = {}
    for body in lines:
        key, sep, value = body.partition(" = ")
        if sep:
            out[key.strip()] = value.strip()
    return out


def read(path, filament_diameter=None):
    with open(path, encoding="utf-8", errors="replace") as f:
        return parse(f, filament_diameter)
