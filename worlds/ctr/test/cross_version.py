"""BOXPORT1 (2026-12-01): same-course LEV pins added to the authored AP box spot files.

fixtures/box_spot_cross_version.json records, per file, the pins on main before
the change (`base_pins`), the pins it adds, the spot numbers held off each added
pin, and the source record copied for the widened pins. The older tests keep
their exact baseline expectations and widen them only by this record.
"""
import copy
import hashlib
import json
import pkgutil
from unittest import mock

from .. import box_spots

XV = json.loads(pkgutil.get_data(box_spots.__package__, "test/fixtures/box_spot_cross_version.json").decode("utf-8"))
TRACKS = XV["tracks"]


def pins(key, base):
    """The file pins of `key`: its pins on main (`base`), then the added ones."""
    row = TRACKS.get(key)
    if row is None:
        return list(base)
    assert row["base_pins"] == list(base), (key, base)
    return list(base) + row["added"]


def record(key, source_id):
    """The source record a spot of `key` names now for an old record id."""
    return TRACKS.get(key, {}).get("records", {}).get(source_id, source_id)


def spot_pins(key, number, base_subset):
    """The per-spot lev_sha256 of spot `number` whose subset on main was
    `base_subset` (None: no subset). None means the spot is on every pin."""
    row = TRACKS.get(key)
    if row is None:
        return base_subset
    out = list(base_subset if base_subset is not None else row["base_pins"])
    out += [p for p in row["added"] if number not in row["held"].get(p, ())]
    return None if base_subset is None and len(out) == len(row["base_pins"]) + len(row["added"]) else out


def before():
    """The custom files as on main before BOXPORT1: base pins only, no added
    per-spot pins, no sids-house file. Older rooms were generated on these."""
    files = {}
    for key, entry in box_spots.CUSTOM_FILES.items():
        if key == "sids-house":
            continue
        row = TRACKS.get(key)
        if row is None:
            files[key] = entry
            continue
        doc = copy.deepcopy(entry["doc"])
        base = row["base_pins"]
        doc["track"]["lev_sha256"] = list(base)
        for spot in doc["spots"]:
            if "lev_sha256" in spot:
                kept = [p for p in spot["lev_sha256"] if p in base]
                if kept == base:
                    del spot["lev_sha256"]
                else:
                    spot["lev_sha256"] = kept
        digest = hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()
        files[key] = dict(entry, doc=doc, sha256=digest)
    return mock.patch.dict(box_spots.CUSTOM_FILES, files, clear=True)
