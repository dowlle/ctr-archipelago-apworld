"""Open admission of custom-track Package descriptors (#133 PR 2).

A content plan accepts any complete descriptor, not only revisions this build
was compiled with. A descriptor is untrusted player input, so every field is
closed and bounded here, and a malformed one is refused with a message that
names the field. The apworld cannot see the track's files: native checks the
bytes against the pins when it loads them, and refuses a package whose bytes
lack a capability the descriptor claims.

Descriptor (YAML `custom_tracks[]`, wire `content_plan.packages[]`):

    id            "package/<content_id>/<revision>", at most 64 bytes
    content_id    the registry track key: lowercase letters and digits in
                  hyphen-separated groups, such as "baby-t-park". A key with a
                  named id block uses that block; any other key uses a generic
                  Custom Track slot and its sanitized title (path B+).
    uuid          lowercase package UUID
    revision      the package version, such as "1.0.2" (quote it in YAML)
    display_name  title, 1 to 128 UTF-8 bytes, no control characters
    author        1 to 128 UTF-8 bytes, no control characters
    laps          authored race laps, 1 to 7
    capabilities  measured flags, each true or false: time_trial, arcade, relic,
                  ctr_tokens, wumpa; optional super_turbo_pads (#133 PR 4c),
                  whether the LEV has any super turbo pad trigger quad. Native
                  measures it and refuses a stated value the bytes disagree
                  with; an absent value counts as true in logic. Optional
                  weapon_crates (#133 PR 4e), a whole number 0 to 65536: how
                  many weapon crates (the "?" item crate) the LEV holds. Native
                  counts them and refuses a stated count the bytes disagree
                  with. It decides the track's Item Box checks on a named
                  block (min(count, 15)) and, at 0, that the track is no
                  Itemsanity route; absent means no Item Box checks and the
                  earlier Itemsanity routes. Optional checkpoints (#133
                  PR 6b), 1 to 255, the LEV's restart point count, and
                  ai_nav, whether it has AI navigation paths; native
                  measures both and refuses a mismatch. With both a track
                  may race a boss under Boss Track Shuffle.
    relic_targets optional; required exactly when relic is true. Sapphire, gold
                  and platinum times in ticks (960 per second), strictly faster
                  from sapphire to platinum, at most one hour
    files         exactly the LEV pin then the VRM pin: role, lowercase sha256,
                  bytes (LEV at most 16 MiB, VRM at most 4 MiB), format
                  ctr-lev / ctr-vrm, format_version 1
    relic_files   optional (merged mode builds): a second LEV then VRM pin pair,
                  same shape and limits as files, for a track whose Saphi
                  builds split the modes (crates and Arcade in one build, the
                  Relic Race lap graph in a sibling build). Native serves it
                  only for a Relic Race; every other mode, every capability
                  but relic and time_trial, and all identity (id, content_id,
                  revision, uuid, names, spots, rulings) stay on files.
                  Refused when equal to the files pair, when capabilities.relic
                  is false, or without relic_targets; relic_targets must be the
                  relic build's times. A relic pair may not repeat in another
                  package or equal another package's files pair
    relic_revision optional, only with relic_files: the relic build's version
                  string, same rules as revision; it may equal revision.
                  Informational, never part of an id
    evidence      0 to 16 informational rows; every hash must be one of the
                  pins of either pair
    locator       optional; where an imported track comes from, so the client
                  can name the patch to import ([[xdelta track importer
                  design]]): kind "xdelta", patch_sha256 (64 lowercase hex),
                  bigfile_index 0 to 4095, and optionally patch_name (1 to 64
                  printable ASCII bytes, the file name to show) and source_url
                  (an https:// link, at most 128 bytes, the wire
                  string budget). Informational: it
                  never changes logic, ids or admission

Native (`ap/ap_content_plan_impl.hpp`) applies the same rules; the parity tool
`tools/test-content-plan-parity.py` compares the two on forged descriptors.
"""
import copy
import functools
import json
import pkgutil
import re
from typing import Dict

CAPABILITIES = ("time_trial", "arcade", "relic", "ctr_tokens", "wumpa")
#: Optional measured flags (#133 PR 4c). `super_turbo_pads`: the LEV has at
#: least one trigger quad whose terrain byte carries the super turbo pad step
#: flag (native COLL_STEP_TRIGGER_SUPER_TURBO_PAD). Such a track takes the Hot
#: Air Skyway finish rule (ruling 2026-10-17); an absent flag is treated as
#: true, the safe direction (content_capability.finish_boost).
#: `weapon_crates` (#133 PR 4e): the number of weapon crate instances
#: (PU_RANDOM_CRATE) in the LEV, a measured count rather than a flag. Item Box
#: checks on a named-block track take their seats from these crates
#: (content_item_boxes.py); native counts them on load and refuses a mismatch.
#: `checkpoints` and `ai_nav` (#133 PR 6b): the LEV's restart point count
#: (1 to 255) and whether it has AI navigation paths. Together they let the
#: track race a boss under Boss Track Shuffle (content_bosses); native
#: measures both on load and refuses a mismatch.
OPTIONAL_CAPABILITIES = ("super_turbo_pads", "weapon_crates", "fruit_crates", "loose_fruit", "checkpoints", "ai_nav")
CHECKPOINTS_MAX = 255
#: The instance-table ceiling native measures against
#: (native_custom_content_verify.c refuses a LEV with more instances).
WEAPON_CRATES_MAX = 65536
RELIC_TIERS = ("sapphire", "gold", "platinum")
REQUIRED = ("id", "content_id", "uuid", "revision", "display_name", "author", "laps",
            "capabilities", "files", "evidence")
OPTIONAL = ("relic_targets", "locator", "relic_files", "relic_revision")
LOCATOR_REQUIRED = ("kind", "patch_sha256", "bigfile_index")
LOCATOR_OPTIONAL = ("patch_name", "source_url")
BIGFILE_INDEX_MAX = 4095
#: The most descriptors one seed may list, one per generic slot.
MAX_PACKAGES = 132
MAX_LAPS = 7  # GameTracker.lapTime has seven entries
LEV_MAX_BYTES = 16 * 1024 * 1024  # native_custom_content_verify.c LEV_MAX
VRM_MAX_BYTES = 4 * 1024 * 1024  # native_custom_content_verify.c VRM_MAX
TICKS_PER_SECOND = 960
RELIC_TICKS_MAX = TICKS_PER_SECOND * 60 * 60
MAX_EVIDENCE = 16
INT32_MAX = 2**31 - 1

TRACK_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
REVISION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HEX64 = re.compile(r"[0-9a-f]{64}")
KEY = re.compile(r"[A-Za-z0-9_.:/+\-]+")
PATCH_NAME = re.compile(r"[\x20-\x7e]+")
SOURCE_URL = re.compile(r"https://[\x21-\x7e]+")
FILES = (("lev", "ctr-lev", LEV_MAX_BYTES), ("vrm", "ctr-vrm", VRM_MAX_BYTES))


class PackageError(ValueError):
    pass


def _fail(where, message):
    raise PackageError(f"{where}: {message}")


def _closed(value, required, optional, where):
    if type(value) is not dict:
        _fail(where, "must be a mapping")
    missing = [k for k in required if k not in value]
    extra = sorted(str(k) for k in value if k not in required and k not in optional)
    if missing:
        _fail(where, "missing " + ", ".join(missing))
    if extra:
        _fail(where, "unknown field " + ", ".join(extra))


def _integer(value, low, high, where):
    if type(value) is not int:
        _fail(where, f"must be a whole number from {low} to {high}")
    if not low <= value <= high:
        _fail(where, f"{value} is outside {low} to {high}")
    return value


def _utf8_size(value, where):
    try:
        return len(value.encode("utf-8"))
    except UnicodeError:
        _fail(where, "is not valid Unicode text")


def _string(value, pattern, max_bytes, where, hint=""):
    if type(value) is not str:
        _fail(where, "must be a text value" + (f" ({hint})" if hint else ""))
    if not value or _utf8_size(value, where) > max_bytes:
        _fail(where, f"must be 1 to {max_bytes} bytes")
    if pattern is not None and pattern.fullmatch(value) is None:
        _fail(where, "has characters this field does not allow" + (f" ({hint})" if hint else ""))
    return value


def _label(value, where):
    if type(value) is not str:
        _fail(where, "must be a text value")
    if not value or _utf8_size(value, where) > 128:
        _fail(where, "must be 1 to 128 UTF-8 bytes")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        _fail(where, "contains a control character")
    return value


def _pin_pair(files, where, what):
    """Check one LEV-then-VRM pin pair and return its canonical copy."""
    if type(files) is not list or len(files) != 2:
        _fail(where, f"must list exactly two files, {what}")
    pins = []
    for i, ((role, fmt, limit), pin) in enumerate(zip(FILES, files)):
        at = f"{where}[{i}]"
        _closed(pin, ("role", "sha256", "bytes", "format", "format_version"), (), at)
        if pin["role"] != role:
            _fail(at + ".role", f"must be {role!r} (the LEV comes first, then the VRM)")
        _string(pin["sha256"], HEX64, 64, at + ".sha256", "64 lowercase hexadecimal characters")
        _integer(pin["bytes"], 1, limit, at + ".bytes")
        if pin["format"] != fmt:
            _fail(at + ".format", f"must be {fmt!r}")
        if type(pin["format_version"]) is not int or pin["format_version"] != 1:
            _fail(at + ".format_version", "must be 1")
        pins.append(dict(role=role, sha256=pin["sha256"], bytes=pin["bytes"], format=fmt, format_version=1))
    return pins


def admit(descriptor, where="package", *, frozen_fill=False):
    """Return a canonical copy of one complete descriptor, or raise PackageError."""
    _closed(descriptor, REQUIRED, OPTIONAL + (("fill",) if frozen_fill else ()), where)
    d = descriptor
    key = _string(d["content_id"], TRACK_KEY, 64, where + ".content_id",
                  "lowercase letters and digits in hyphen-separated groups, such as baby-t-park")
    revision = _string(d["revision"], REVISION, 64, where + ".revision", "quote versions such as \"1.0\"")
    expected_id = f"package/{key}/{revision}"
    if len(expected_id.encode()) > 64 or len(f"custom/{key}/{revision}".encode()) > 64:
        _fail(where, "content_id and revision together are too long (the package id must fit 64 bytes)")
    if d["id"] != expected_id:
        _fail(where + ".id", f"must be {expected_id!r}")
    _string(d["uuid"], UUID, 36, where + ".uuid", "a lowercase UUID")
    _label(d["display_name"], where + ".display_name")
    _label(d["author"], where + ".author")
    laps = _integer(d["laps"], 1, MAX_LAPS, where + ".laps")
    caps = d["capabilities"]
    _closed(caps, CAPABILITIES, OPTIONAL_CAPABILITIES, where + ".capabilities")
    for name in CAPABILITIES + tuple(n for n in OPTIONAL_CAPABILITIES if n in caps):
        if name in ("weapon_crates", "fruit_crates", "loose_fruit"):
            _integer(caps[name], 0, WEAPON_CRATES_MAX, f"{where}.capabilities.{name}")
        elif name == "checkpoints":
            _integer(caps[name], 1, CHECKPOINTS_MAX, f"{where}.capabilities.{name}")
        elif type(caps[name]) is not bool:
            _fail(f"{where}.capabilities.{name}", "must be true or false")
    if caps["relic"] != ("relic_targets" in d):
        _fail(where, "relic_targets is required exactly when capabilities.relic is true")
    out = dict(id=expected_id, content_id=key, uuid=d["uuid"], revision=revision,
               display_name=d["display_name"], author=d["author"], laps=laps,
               capabilities={name: caps[name] for name in CAPABILITIES + OPTIONAL_CAPABILITIES
                             if name in caps})
    if "relic_targets" in d:
        targets = d["relic_targets"]
        _closed(targets, RELIC_TIERS, (), where + ".relic_targets")
        ticks = [_integer(targets[t], 1, RELIC_TICKS_MAX, f"{where}.relic_targets.{t}") for t in RELIC_TIERS]
        if not ticks[0] > ticks[1] > ticks[2]:
            _fail(where + ".relic_targets", "sapphire must be slower than gold, and gold slower than platinum")
        out["relic_targets"] = dict(zip(RELIC_TIERS, ticks))
    if "locator" in d:
        loc = d["locator"]
        at = where + ".locator"
        _closed(loc, LOCATOR_REQUIRED, LOCATOR_OPTIONAL, at)
        if loc["kind"] != "xdelta" or type(loc["kind"]) is not str:
            _fail(at + ".kind", "must be 'xdelta'")
        located = dict(kind="xdelta",
                       patch_sha256=_string(loc["patch_sha256"], HEX64, 64, at + ".patch_sha256",
                                            "64 lowercase hexadecimal characters"),
                       bigfile_index=_integer(loc["bigfile_index"], 0, BIGFILE_INDEX_MAX, at + ".bigfile_index"))
        if "patch_name" in loc:
            located["patch_name"] = _string(loc["patch_name"], PATCH_NAME, 64, at + ".patch_name", "printable ASCII")
        if "source_url" in loc:
            located["source_url"] = _string(loc["source_url"], SOURCE_URL, 128, at + ".source_url", "an https:// link")
        out["locator"] = located
    pins = _pin_pair(d["files"], where + ".files", "the LEV then the VRM")
    out["files"] = pins
    hashes = {p["sha256"] for p in pins}
    if "relic_files" in d:
        if not caps["relic"]:
            _fail(where + ".relic_files", "requires capabilities.relic to be true")
        relic_pins = _pin_pair(d["relic_files"], where + ".relic_files", "the relic build's LEV then VRM")
        if [p["sha256"] for p in relic_pins] == [p["sha256"] for p in pins]:
            _fail(where + ".relic_files", "must differ from files (it is the same LEV and VRM pair)")
        out["relic_files"] = relic_pins
        hashes |= {p["sha256"] for p in relic_pins}
        if "relic_revision" in d:
            out["relic_revision"] = _string(d["relic_revision"], REVISION, 64, where + ".relic_revision",
                                            "quote versions such as \"1.0\"")
    elif "relic_revision" in d:
        _fail(where + ".relic_revision", "is only allowed together with relic_files")
    if "fill" in d:
        from . import track_fill

        try:
            fill = track_fill.validate(d["fill"], pins[0]["sha256"], laps, pins[1]["sha256"])
        except ValueError as exc:
            _fail(where + ".fill", str(exc))
        if track_fill.time_crates(fill):
            if not caps["relic"] or not caps["time_trial"] or "relic_files" in d:
                _fail(where + ".fill", "requires Relic Race on the main LEV and VRM pair")
            if any(out["relic_targets"][tier] != fill["relic_targets"][tier] for tier in RELIC_TIERS):
                _fail(where + ".fill", "relic targets disagree with the package")
        # WF1: weapon crates fill only a LEV measured without any. The
        # package keeps the measured count; the fill adds its own ordinals.
        if track_fill.weapon_crates(fill) and (caps.get("weapon_crates") != 0 or "relic_files" in d):
            _fail(where + ".fill", "weapon crates fill only a LEV measured without weapon crates")
        if fill["families"]["letters"] and (caps["ctr_tokens"] or not caps["arcade"] or "relic_files" in d):
            _fail(where + ".fill", "letters fill only an arcade LEV without CTR letters")
        if fill["families"]["fruit_crates"] and (caps.get("fruit_crates") != 0 or "relic_files" in d):
            _fail(where + ".fill", "Wumpa crates fill only a LEV measured without Wumpa crates")
        out["fill"] = fill
    evidence = d["evidence"]
    if type(evidence) is not list or len(evidence) > MAX_EVIDENCE:
        _fail(where + ".evidence", f"must be a list of at most {MAX_EVIDENCE} rows")
    rows = []
    for i, row in enumerate(evidence):
        at = f"{where}.evidence[{i}]"
        _closed(row, ("capability", "file_hashes", "verifier", "revision", "level"), (), at)
        _string(row["capability"], KEY, 64, at + ".capability")
        refs = row["file_hashes"]
        if (type(refs) is not list or not 1 <= len(refs) <= 2 or len(set(map(str, refs))) != len(refs)
                or any(type(h) is not str or h not in hashes for h in refs)):
            _fail(at + ".file_hashes", "must list one or two distinct hashes of this package's pinned files")
        _string(row["verifier"], KEY, 64, at + ".verifier")
        _integer(row["revision"], 1, INT32_MAX, at + ".revision")
        if row["level"] not in ("structural", "runtime") or type(row["level"]) is not str:
            _fail(at + ".level", "must be structural or runtime")
        rows.append(copy.deepcopy(row))
    out["evidence"] = rows
    return out


@functools.lru_cache(maxsize=1)
def _catalogue():
    """Release-frozen YAML names only. Room data must always contain full packages."""
    data = json.loads(pkgutil.get_data(__package__, "data/track_catalogue.json"))
    return data["defaults"], data["editions"]


def expand_track_key(key, where):
    defaults, editions = _catalogue()
    edition = defaults.get(key, key)
    if edition not in editions:
        _fail(where, f"unknown track or edition {key[:96]!r} in this apworld. "
                     "Use a listed track key or paste the full Export YAML entry.")
    # Track fill and Solo edits must never mutate another player's defaults.
    return copy.deepcopy(editions[edition])


def yaml_track_entry(descriptor, where):
    """Translate the player YAML field to the existing package wire field."""
    if isinstance(descriptor, str):
        return expand_track_key(descriptor, where)
    if not isinstance(descriptor, dict) or "track_key" not in descriptor:
        return descriptor
    descriptor = dict(descriptor)
    key = descriptor.pop("track_key")
    if "content_id" in descriptor and descriptor["content_id"] != key:
        _fail(where, "track_key and content_id must match when both are given")
    descriptor["content_id"] = key
    return descriptor


def admit_all(raw, where="tracks.custom", *, yaml_input=False, historical=False, dropped=None):
    """Admit descriptors in package-id order. A new YAML may keep its first copy of a track."""
    from .destinations import canonical_track_key

    if type(raw) is not list or len(raw) > MAX_PACKAGES:
        _fail(where, f"must be a list of at most {MAX_PACKAGES} complete package descriptors")
    result, seen = [], {}
    for i, descriptor in enumerate(raw):
        at = f"{where}[{i}]"
        if yaml_input:
            descriptor = yaml_track_entry(descriptor, at)
        package = admit(descriptor, at, frozen_fill=historical and not yaml_input)
        key = package["content_id"] if historical else canonical_track_key(package["content_id"])
        earlier = seen.get(("track key", key))
        if dropped is not None and earlier is not None:
            _, retained = earlier
            dropped[i] = (package, retained)
            continue
        pairs = [("LEV and VRM pair", tuple(p["sha256"] for p in package["files"]))]
        if "relic_files" in package:
            pairs.append(("LEV and VRM pair", tuple(p["sha256"] for p in package["relic_files"])))
        for label, value in (("track key", key), ("package uuid", package["uuid"]), *pairs):
            if (label, value) in seen:
                _fail(f"{where}[{i}]", f"repeats the {label} of {where}[{seen[label, value][0]}]; "
                      "list each track once, with one revision")
            seen[label, value] = (i, package)
        result.append(package)
    return sorted(result, key=lambda p: p["id"])


# The two measured Baby T Park releases the content plan ships as known
# packages (content_plan.PACKAGES). Moved from custom_tracks.py in one
# generator row 12.
#: The measured and release-approved Baby T Park descriptor (evidence note
#: 2026-08-27, the actual downloaded v1.0.0 files). Alpha6 validates every
#: generation-affecting field against this registry entry. This keeps the
#: apworld and native acceptance sets identical.
BABY_T_PARK_EXAMPLE: Dict[str, object] = {
    "package_uuid": "60d5a8a8-b69a-4f6a-a0d8-9a43d91e3f2e",
    "package_version": "1.0.0",
    "minimum_client_version": "0.2.0-alpha6",
    "minimum_apworld_version": "0.2.0-alpha6",
    "lev_sha256":
        "96ad9f74f51a02eafcc207cd02c97052d674c950e0f24b6440a227494a705fe8",
    "vrm_sha256":
        "2dcaa0fe93359c7ae00fb93842a581210e0dcc2db73f4de43508375834092e83",
    "navigation": {
        "uuid": "898a9315-693f-4ed3-b6a0-fbe50db8bc40",
        "revision": 1,
    },
    "laps": 7,
    "replaces": "purple_gem_cup",
    "flags": {
        "crates": True,
        "ctr_letters": True,
        "relic_crates": True,
        "ai_nav": True,
        "minimap": False,
        "ghosts": False,
        # MEASURED against the v1.0.0 LEV whose digest is above (2026-08-29):
        # its instance table carries 8 instances of modelID 7 (PU_FRUIT_CRATE)
        # and 0 loose PU_WUMPA_FRUIT. RB_Crate.c pays a fruit crate 5..8 fruit,
        # so the guaranteed floor is 40 in one lap of a 7-lap race -- far above
        # the 10 this capability asks about. Manager-light derives the same
        # answer from the same bytes; see native_custom_track_manager.c.
        "wumpa_collectible": True,
        "spawns": 8,
        "checkpoints": 35,
    },
    "boxes": False,
}


BABY_T_PARK_CURRENT = {
    **BABY_T_PARK_EXAMPLE,
    "package_uuid": "2c7c7846-2ead-5b8f-a218-beca5792106e",
    "package_version": "1.0.2",
    "minimum_client_version": "0.3.0-letters1",
    "minimum_apworld_version": "0.3.0-letters1",
    "lev_sha256": "be161e0b11aa03505c501b7db012d830405e69e171f84633c2e24ffe9cc3cbf8",
    "vrm_sha256": "1a0ff56b51562292ecc30c14e7a2e6d315f641feaa00990d4242abe46434f692",
    # UUID5(importer UUID, "embedded-navigation:" + exact LEV SHA-256).
    # A new asset-bound identity, not reuse of the old revision's evidence.
    "navigation": {"uuid": "07395277-d2c2-5544-9cde-5ad9976c06fd", "revision": 1},
    "flags": dict(BABY_T_PARK_EXAMPLE["flags"]),
}


BABY_T_PARK_PROFILES = (BABY_T_PARK_EXAMPLE, BABY_T_PARK_CURRENT)
