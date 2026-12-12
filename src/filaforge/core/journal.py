"""The print journal (optional): how each print you logged came out, next to what its G-code did.

One entry per logged print: the printer, the filament, its material class, the numbers preflight.metrics took from
the sliced G-code, and the outcome you gave ("ok" or a defect key). From enough entries of one printer and
material the journal learns your own limits: the value of a metric from which a defect it can cause showed up on
your prints. The pre-flight check then warns when a new print reaches it.

A limit needs evidence: at least MIN_ENTRIES prints, at least MIN_BAD of them with the defect, and among the prints
at or above the limit most showed it while few below did. Without that the journal stays quiet.
"""

import os
import time
import uuid

from . import files

FILE = "journal.json"
KEEP = 500                      # newest entries kept
OUTCOMES_OK = ("ok",)
# what each metric can cause; a higher value is riskier
METRICS = {
    "peak_flow": ("under_extrusion", "wall_gaps", "top_holes", "layer_split"),
    "retractions": ("stringing", "seam"),
    "short_layers": ("curling", "overhangs"),
}
MIN_ENTRIES = 5
MIN_BAD = 2
ABOVE_RATE = 0.6                # share of prints at or above the limit with the defect
BELOW_RATE = 0.34               # most share of prints below the limit with it


class Journal:
    def __init__(self, folder):
        self.path = os.path.join(folder, FILE)

    def entries(self):
        try:
            import json
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        return [e for e in data if isinstance(e, dict) and e.get("id")] if isinstance(data, list) else []

    def _write(self, entries):
        files.write_json(self.path, entries[-KEEP:], indent=1)

    def log(self, entry, outcome):
        """Store entry with outcome; an entry for the same slice (key) is replaced. Returns the stored entry."""
        if not valid_outcome(outcome):
            raise ValueError("journal_bad_outcome")
        rows = [e for e in self.entries() if not (entry.get("key") and e.get("key") == entry["key"])]
        stored = dict(entry, id=entry.get("id") or uuid.uuid4().hex[:12], at=entry.get("at") or time.time(),
                      outcome=outcome)
        rows.append(stored)
        self._write(rows)
        return stored

    def remove(self, entry_id):
        rows = self.entries()
        kept = [e for e in rows if e.get("id") != entry_id]
        if len(kept) != len(rows):
            self._write(kept)
        return len(kept) != len(rows)

    def find(self, key):
        return next((e for e in reversed(self.entries()) if key and e.get("key") == key), None)

    def recent(self, n=8):
        return list(reversed(self.entries()[-n:]))


def valid_outcome(outcome):
    from .defects import QUESTIONS
    return outcome in OUTCOMES_OK or outcome in QUESTIONS


def learn(entries, model, cls):
    """[{metric, defect, limit, bad, total, above, below_bad, below}] for entries of printer model and material class.
    defect is the most frequent defect of the metric among the prints at or above the limit."""
    rows = [e for e in entries if e.get("model") == model and e.get("cls") == cls and isinstance(e.get("metrics"), dict)]
    out = []
    if len(rows) < MIN_ENTRIES:
        return out
    for metric, defects in METRICS.items():
        data = [(e["metrics"][metric], e.get("outcome") in defects, e.get("outcome"))
                for e in rows if isinstance(e["metrics"].get(metric), (int, float))]
        if len(data) < MIN_ENTRIES or sum(1 for _, bad, _ in data if bad) < MIN_BAD:
            continue
        best = None
        for limit in sorted({value for value, bad, _ in data if bad}):
            above = [d for d in data if d[0] >= limit]
            below = [d for d in data if d[0] < limit]
            bad_above = sum(1 for d in above if d[1])
            bad_below = sum(1 for d in below if d[1])
            if bad_above < MIN_BAD or bad_above / len(above) < ABOVE_RATE:
                continue
            if below and bad_below / len(below) > BELOW_RATE:
                continue
            if not below:
                continue                # every print is "above": nothing tells a safe value apart
            score = bad_above - (len(above) - bad_above) - bad_below
            if best is None or score > best[0] or (score == best[0] and limit > best[1]):
                best = (score, limit, above, below, bad_above, bad_below)
        if best:
            _, limit, above, below, bad_above, bad_below = best
            counts = {}
            for _, bad, outcome in above:
                if bad:
                    counts[outcome] = counts.get(outcome, 0) + 1
            defect = max(sorted(counts), key=counts.get)
            out.append({"metric": metric, "defect": defect, "limit": limit, "bad": bad_above, "total": len(above),
                        "below_bad": bad_below, "below": len(below)})
    return out
