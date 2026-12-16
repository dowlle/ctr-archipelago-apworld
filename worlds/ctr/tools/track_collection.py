"""Offline converter for one CTR collection and the release's track catalogue.

The catalogue is trusted data extracted from a pinned world. Never import or
execute a player's world, or accept a descriptor supplied by a collection.
"""
import argparse
import copy
import json
from pathlib import Path
import re
import sys

MAX_BYTES = 256 * 1024
MAX_TRACKS = 132
PAIR = r"[a-f0-9]{64}:[a-f0-9]{64}"
FILES = re.compile(rf"{PAIR}(?::{PAIR})?")


def _object(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Duplicate collection field.")
    return row


def _text(value, limit):
    return (isinstance(value, str) and value.strip(" ") and len(value.encode()) <= limit
            and all(32 <= ord(ch) != 127 for ch in value))


def read_collection(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("Expected at most 256 KiB of UTF-8 collection data.")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
    except RecursionError as exc:
        raise ValueError("Collection is too deeply nested.") from exc
    if (not isinstance(data, dict) or set(data) != {"version", "name", "tracks"}
            or type(data["version"]) is not int or data["version"] != 1
            or not _text(data["name"], 24)):
        raise ValueError("Expected a version 1 collection with a name of at most 24 UTF-8 bytes.")
    tracks = data["tracks"]
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= MAX_TRACKS:
        raise ValueError("Select between 1 and 132 editions.")
    seen = set()
    for i, t in enumerate(tracks, 1):
        if (not isinstance(t, dict) or set(t) != {"title", "revision", "files"}
                or not _text(t["title"], 640) or not _text(t["revision"], 64)
                or not isinstance(t["files"], str) or not FILES.fullmatch(t["files"])):
            raise ValueError(f"Invalid track at position {i}.")
        if t["files"] in seen:
            raise ValueError(f"Repeated edition at position {i}.")
        seen.add(t["files"])
    return data


def _pins(d):
    return ":".join(p["sha256"] for p in d["files"] + d.get("relic_files", []))


def share(catalogue, name, keys):
    tracks = []
    for key in keys:
        edition = catalogue["defaults"].get(key, key)
        if edition not in catalogue["editions"]:
            raise ValueError(f"Unknown track or edition {key!r}.")
        d = catalogue["editions"][edition]
        tracks.append(dict(title=d["display_name"], revision=d["revision"], files=_pins(d)))
    raw = json.dumps(dict(version=1, name=name, tracks=tracks), ensure_ascii=False).encode()
    read_collection(raw)
    return raw


def review(catalogue, raw):
    """Keep unknown editions visible. Never fall back by name or revision."""
    data = read_collection(raw)
    by_files = {}
    for alias, d in catalogue["editions"].items():
        pins = _pins(d)
        if pins in by_files:
            raise ValueError("Ambiguous catalogue file pins.")
        by_files[pins] = alias
    for row in data["tracks"]:
        row["edition"] = by_files.get(row["files"])
    return data


def player_settings(catalogue, raw, guaranteed=()):
    """Build fresh CTR options after review. The collection cannot set pads."""
    tracks = []
    keys = set()
    for i, row in enumerate(review(catalogue, raw)["tracks"], 1):
        if row["edition"] is None:
            raise ValueError(f"Track {i} has no exact match in this release. Keep its original pins.")
        d = copy.deepcopy(catalogue["editions"][row["edition"]])
        key = d.pop("content_id")
        if key in keys:
            raise ValueError(f"Select one edition of {key} for this room.")
        keys.add(key)
        tracks.append(dict(track_key=key, **d))
    pads = list(guaranteed)
    if len(set(pads)) != len(pads) or not keys.issuperset(pads):
        raise ValueError("Each guaranteed custom track must occur once in the selection.")
    return dict(custom_tracks=tracks, required_entries=pads)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalogue", type=Path, default=Path(__file__).resolve().parents[1] / "data/track_catalogue.json")
    commands = p.add_subparsers(dest="action", required=True)
    new = commands.add_parser("share")
    new.add_argument("name")
    new.add_argument("keys", nargs="+")
    commands.add_parser("review")
    export = commands.add_parser("yaml")
    export.add_argument("--player", required=True)
    export.add_argument("--guarantee", action="append", default=[])
    args = p.parse_args()
    try:
        catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"), object_pairs_hook=_object)
        if args.action == "share":
            sys.stdout.buffer.write(share(catalogue, args.name, args.keys))
            return
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if args.action == "review":
            print(json.dumps(review(catalogue, raw), indent=2))
            return
        import yaml
        game = "Crash Team Racing"
        section = player_settings(catalogue, raw, args.guarantee)
        print(yaml.safe_dump({"name": args.player, "game": game, game: section}, sort_keys=False))
    except (ValueError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
