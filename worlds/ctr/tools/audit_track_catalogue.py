"""Check two local release catalogues against reviewed aliases and native pins.

python worlds/ctr/tools/audit_track_catalogue.py --native PATH_TO_NATIVE \
    --frontend PATH_TO_AP_WEB_FRONTEND

Read-only. Copy the reviewed world JSON to frontend/src/lib/ctrTracks.json
when synchronizing. Review additions to track_catalogue.lock.json separately:
append each new key's default once and an edition digest per approved alias.
Never infer the default from ordering, version numbers or installed tracks.
The lock is a review aid, not independent evidence of download permission.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

WORLD = Path(__file__).resolve().parents[1]
CATALOGUE = WORLD / "data/track_catalogue.json"
LOCK = WORLD / "tools/track_catalogue.lock.json"
# MR2c: this exact four-file edition is installed under 1.0.0. The fallback
# registry label 1.0.0-relic fails CustomPackage_FindPinnedFiles. Freeze the
# full descriptor separately so updating a lock never extends this exception.
SUNKEN_INSTALLED = "be510f6514f44a4ee050df3e770bd7785714d2c616b0ef2177439ed7928f09ca"
if __package__:
    from .. import custom_packages
else:
    # Use the same admission code as generation without booting Archipelago.
    sys.path.insert(0, str(WORLD))
    import custom_packages


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if (not isinstance(data, dict) or set(data) != {"defaults", "editions"}
            or not all(isinstance(v, dict) and v for v in data.values())):
        raise ValueError(f"{path}: expected nonempty defaults and editions objects")
    return data


def digest(obj):
    canonical = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(canonical.encode()).hexdigest()


def _rows(path, macro, length):
    # Only the generated data invocations. Comments often contain example calls.
    source = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
    rows = re.findall(rf"^\s*{macro}\((.*?)\)\s*$", source, re.M | re.S)
    if not rows or len(rows) != source.count(macro + "("):
        raise ValueError(f"{path}: malformed or missing {macro} rows")
    for raw in rows:
        row = json.loads("[" + raw + "]")
        if len(row) != length:
            raise ValueError(f"{path}: invalid {macro} column count")
        yield row


def native_tables(root):
    platform = root / "include/platform"
    sources, merged, partners = {}, {}, set()
    for lev, vrm, title, *_ in _rows(platform / "native_saphi_sources.inc", "TS_SAPHI", 6):
        if (lev, vrm) in sources:
            raise ValueError(f"duplicate native source pair for {title}")
        sources[lev, vrm] = title
    for row in _rows(platform / "native_track_mode_pairs.inc", "MP", 14):
        main, relic = (row[2], row[4]), (row[7], row[9])
        if main in merged:
            raise ValueError(f"duplicate native mode pair for {row[0]}")
        merged[main] = row
        partners.add(relic)
    return sources, merged, partners


def _pins(d, field):
    return tuple(p["sha256"] for p in d.get(field, []))


def _mode_row(d):
    def files(field):
        return [v for pin in d[field] for v in (pin["sha256"], pin["bytes"])]
    return [d["content_id"], d["revision"], *files("files"), d.get("relic_revision"),
            *files("relic_files"), *(d["relic_targets"][tier] for tier in custom_packages.RELIC_TIERS)]


def audit(world, frontend, frozen, tables):
    sources, merged, partners = tables
    if digest(world) != digest(frontend):
        raise ValueError("AP-Pie and apworld catalogues differ. Sync the reviewed JSON before release.")
    defaults, editions = world["defaults"], world["editions"]
    if defaults != frozen["defaults"]:
        raise ValueError("Frozen defaults changed. Keep existing aliases when adding revisions.")
    uuids, pins, owners = {}, {}, {}
    splits, installed_labels = 0, []
    for alias, raw in editions.items():
        d = custom_packages.admit(raw, alias)
        key = d["content_id"]
        if alias != f"{key}@{d['revision']}":
            raise ValueError(f"{alias}: edition alias disagrees with descriptor identity")
        if uuids.setdefault(d["uuid"], key) != key:
            raise ValueError(f"{alias}: duplicate UUID across track keys")
        main, relic = _pins(d, "files"), _pins(d, "relic_files")
        if main + relic in pins:
            raise ValueError(f"{alias}: duplicate collection pins with {pins[main + relic]}")
        pins[main + relic] = alias
        for pair in (main, relic) if relic else (main,):
            if pair not in sources:
                raise ValueError(f"{alias}: unknown native LEV/VRM pair {pair[0]}")
            if sources[pair] != d["display_name"] or owners.setdefault(pair, key) != key:
                raise ValueError(f"{alias}: native source identity mismatch")
        if main in partners:
            raise ValueError(f"{alias}: a Relic partner cannot stand alone as a race edition")
        if main in merged or relic:
            expected = _mode_row(d) if relic else None
            if alias == "sunken-sprint@1.0.0":
                if d.get("relic_revision") != "1.0.0" or digest(raw) != SUNKEN_INSTALLED:
                    raise ValueError(f"{alias}: unexpected Sunken Sprint installed descriptor")
                if merged.get(main) and merged[main][6] == "1.0.0-relic":
                    expected[6] = "1.0.0-relic"
                    installed_labels.append(alias)
            if not relic or merged.get(main) != expected:
                raise ValueError(f"{alias}: split pair, revision, size or targets differ from native")
            splits += 1
    if set(defaults) != set(owners.values()):
        raise ValueError("Each track key needs exactly one default")
    for key, alias in defaults.items():
        if not isinstance(alias, str) or alias not in editions or editions[alias]["content_id"] != key:
            raise ValueError(f"{key}: unknown or mismatched default edition")
    for alias, descriptor in editions.items():
        actual = digest(descriptor)
        if frozen["editions"].get(alias) != actual:
            raise ValueError(f"{alias}: unreviewed or modified descriptor, SHA-256 {actual}")
    if set(frozen["editions"]) != set(editions):
        raise ValueError("A frozen edition has been removed")
    return dict(defaults=len(defaults), editions=len(editions), split_editions=splits,
                file_pairs=len(editions) + splits, distinct_pairs=len(owners), catalogue_sha256=digest(world),
                installed_revision_exceptions=installed_labels)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True, help="Local native source root")
    parser.add_argument("--frontend", type=Path, required=True, help="Local ap-web/frontend directory")
    args = parser.parse_args()
    try:
        report = audit(read(CATALOGUE), read(args.frontend / "src/lib/ctrTracks.json"),
                       read(LOCK), native_tables(args.native))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"CTR catalogue rejected: {exc}\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
