"""Validation and canonical hashing for experimental track fill files."""

import copy
import hashlib
import json
import pkgutil
import re
from functools import lru_cache


FEATURE = "track_fill_v1"
#: The 0.3.0 room schema of a track-fill room. 0.4.0 rooms use
#: content_plan.SCHEMA and declare FEATURE instead.
SCHEMA = 19
TIERS = ("sapphire", "gold", "platinum")
MAX_TICKS = 960 * 60 * 60
MAX_CRATES = 127  # The retail perfect bonus reads the driver's count as signed.
# Weapon crates (WF1) share the sanity budget of a LEV family: at most 80.
MAX_WEAPON_CRATES = 80
FAMILIES = ("time_crates", "letters", "fruit_crates", "loose_fruit", "weapon_crates", "grid")
EMPTY_FAMILIES = {"letters": {}, "fruit_crates": [], "loose_fruit": []}
MAX_FRUIT_CRATES = 16
#: Rank of a copied weapon crate, OV1 rule 5: the donor object's ruling, start
#: ground at Boost 0, otherwise USF. `rank` uses the box spot `needs` scale.
RANK_SOURCES = ("donor_ruling", "start_ground", "default_usf")
RANK_NAMES = ("none", "boost", "usf")
#: A hand-placed layout (JB1) has no donor. It names its review instead and
#: can carry weapon crates ranked on the target and ordinary Wumpa crates.
AUTHORED_KIND = "authored"
AUTHORED_RANK_SOURCES = ("start_ground", "default_usf")
HEX_SHA = re.compile(r"[0-9a-f]{64}")
TRACK_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def payload_sha256(fill):
    payload = {key: value for key, value in fill.items() if key != "fill_sha256"}
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _fields(value, keys):
    return type(value) is dict and value.keys() == set(keys)


def _int(value, low, high):
    return type(value) is int and low <= value <= high


def _sha(value):
    return type(value) is str and HEX_SHA.fullmatch(value) is not None


def _position(value):
    return type(value) is list and len(value) == 3 and all(_int(axis, -32768, 32767) for axis in value)


def validate(fill, lev_sha, laps, vrm_sha=None):
    """Validate the frozen record against the package pins and lap count."""
    fields = ("schema", "lev_sha256", "generator", "donors", "families",
              "counts", "relic_targets", "fill_sha256")
    authored = type(fill) is dict and fill.get("donors") == []
    if authored:
        fields += ("source",)
    if type(fill) is dict and "vrm_sha256" in fill:
        fields += ("vrm_sha256",)
    if not _fields(fill, fields):
        raise ValueError("fill has unsupported or incomplete record fields")
    if not _int(fill["schema"], 1, 1):
        raise ValueError("unsupported track fill schema")
    if not _sha(lev_sha) or fill["lev_sha256"] != lev_sha:
        raise ValueError("track fill LEV hash differs from the package pin")
    if "vrm_sha256" in fill and (not _sha(fill["vrm_sha256"])
                                or vrm_sha is not None and fill["vrm_sha256"] != vrm_sha):
        raise ValueError("track fill VRM hash differs from the package pin")
    generator = fill["generator"]
    if (not _fields(generator, ("name", "version")) or generator["name"] != "ctr-track-fill"
            or not _int(generator["version"], 1, 1)):
        raise ValueError("unsupported track fill generator")
    donors = fill["donors"]
    if authored:
        source = fill["source"]
        if (not _fields(source, ("kind", "provenance")) or source["kind"] != AUTHORED_KIND
                or type(source["provenance"]) is not str or len(source["provenance"]) > 64
                or not TRACK_KEY.fullmatch(source["provenance"])):
            raise ValueError("invalid authored track fill source")
    elif type(donors) is not list or not 1 <= len(donors) <= 2:
        raise ValueError("track fill requires one or two donors or an authored source")
    seen = {lev_sha}
    has_ruled_donor = False
    for donor in donors:
        if (not _fields(donor, ("lev_sha256", "road_sha256", "kind", "overlap"))
                or not _sha(donor["lev_sha256"]) or donor["lev_sha256"] in seen
                or not _sha(donor["road_sha256"])):
            raise ValueError("invalid track fill donor identity")
        seen.add(donor["lev_sha256"])
        overlap = donor["overlap"]
        kind = donor["kind"]
        # Overlap is in hundred-thousandths to keep the wire integer-only.
        if kind == "ruled" and _int(overlap, 1, 94999):
            has_ruled_donor = True
        elif not ((kind == "identical" and _int(overlap, 100000, 100000))
                  or (kind == "similar>=0.95" and _int(overlap, 95000, 100000))):
            raise ValueError("invalid track fill donor kind or overlap")
    families = fill["families"]
    if not _fields(families, FAMILIES) or families["loose_fruit"] != []:
        raise ValueError("unsupported track fill families")
    crates = families["time_crates"]
    weapons = families["weapon_crates"]
    fruit = families["fruit_crates"]
    letters = families["letters"]
    if type(letters) is not dict or letters and (
            "vrm_sha256" not in fill or not _fields(letters, ("C", "T", "R"))
            or any(not _fields(row, ("pos", "rot_y")) or not _position(row["pos"])
                   or not _int(row["rot_y"], -32768, 32767) for row in letters.values())
            or len({tuple(row["pos"]) for row in letters.values()}) != 3):
        raise ValueError("invalid track fill C/T/R set")
    if (type(crates) is not list or len(crates) > MAX_CRATES or type(weapons) is not list
            or len(weapons) > MAX_WEAPON_CRATES or type(fruit) is not list or len(fruit) > MAX_FRUIT_CRATES
            or not (crates or weapons or fruit or letters)):
        raise ValueError("invalid track fill set size")
    if has_ruled_donor and (len(donors) != 1 or crates or fruit or letters or families["grid"] is not None):
        raise ValueError("a ruled weak donor requires a weapon-only fill")
    seen_positions = set()
    for crate in weapons:
        if (not _fields(crate, ("pos", "rot", "rank", "rank_source")) or not _position(crate["pos"])
                or not _position(crate["rot"]) or not _int(crate["rank"], 0, 2)
                or crate["rank_source"] not in RANK_SOURCES
                or crate["rank_source"] == "start_ground" and crate["rank"] != 0
                or crate["rank_source"] == "default_usf" and crate["rank"] != 2
                or tuple(crate["pos"]) in seen_positions):
            raise ValueError("invalid track fill weapon crate")
        # Native finds a spawned crate by its exact position (seat and sanity).
        seen_positions.add(tuple(crate["pos"]))
    if authored and (crates or letters or families["grid"] is not None
                     or any(crate["rank_source"] not in AUTHORED_RANK_SOURCES for crate in weapons)):
        raise ValueError("an authored track fill requires weapon crates ranked on the target alone or Wumpa crate placements")
    seen_positions = set()
    for crate in fruit:
        if (not _fields(crate, ("pos", "rot")) or not _position(crate["pos"])
                or not _position(crate["rot"]) or tuple(crate["pos"]) in seen_positions):
            raise ValueError("invalid track fill Wumpa crate")
        seen_positions.add(tuple(crate["pos"]))
    for crate in crates:
        if (not (_fields(crate, ("pos", "type")) or _fields(crate, ("pos", "type", "rot")))
                or ("rot" in crate and not _position(crate["rot"])) or not _position(crate["pos"])
                or not _int(crate["type"], 1, 3)):
            raise ValueError("invalid track fill time crate")
    grid = families["grid"]
    if grid is not None and (
            type(grid) is not list or len(grid) != 8 or any(
                not _fields(spawn, ("pos", "rot_y")) or not _position(spawn["pos"])
                or not _int(spawn["rot_y"], -32768, 32767) for spawn in grid)):
        raise ValueError("invalid track fill starting grid")
    counts = fill["counts"]
    if (not _fields(counts, FAMILIES) or any(
            not _int(counts[name], len(families[name] or ()), len(families[name] or ()))
            for name in FAMILIES)):
        raise ValueError("track fill counts differ from its families")
    targets = fill["relic_targets"]
    if not crates:
        # A weapon-only fill opens no Relic Race and carries no targets.
        if targets is not None:
            raise ValueError("track fill relic targets need time crates")
    elif not _fields(targets, (*TIERS, "source", "laps")) or targets["source"] not in ("saphi", "author"):
        raise ValueError("track fill requires relic targets from Saphi or the author")
    elif not _int(targets["laps"], 1, 7) or targets["laps"] != laps:
        raise ValueError("track fill relic target laps differ from the package")
    elif (any(not _int(targets[tier], 1, MAX_TICKS) for tier in TIERS)
            or not targets["sapphire"] > targets["gold"] > targets["platinum"]):
        raise ValueError("track fill relic targets must descend from sapphire to platinum")
    if not _sha(fill["fill_sha256"]) or fill["fill_sha256"] != payload_sha256(fill):
        raise ValueError("track fill SHA-256 mismatch")
    return fill


def time_crates(fill):
    return (fill or {}).get("families", {}).get("time_crates") or []


def weapon_crates(fill):
    return (fill or {}).get("families", {}).get("weapon_crates") or []


def package_weapons(package):
    """The weapon crates a package's frozen fill adds, in ordinal order."""
    return weapon_crates((package or {}).get("fill"))


def seated_ordinals(package, spots, lev_count=0):
    """One-based weapon ordinals an AP box takes over: a fill crate at exactly
    the position and angle of a standing spot (native ap_boxes.c does the same)."""
    where = {(tuple(s["pos"]), s["rot_y"]) for s in spots}
    return [lev_count + i for i, crate in enumerate(package_weapons(package), 1)
            if (tuple(crate["pos"]), crate["rot"][1]) in where]


def select_families(fill, *, time, weapons, letters=False, fruit=False):
    """Freeze the selected families and rehash if the payload changes."""
    families = fill["families"]
    enabled = {"time_crates": time, "weapon_crates": weapons, "letters": letters, "fruit_crates": fruit}
    if not any(enabled[name] and families[name] for name in enabled):
        return None
    if all(enabled[name] or not families[name] for name in enabled):
        return fill
    out = copy.deepcopy(fill)
    for name, keep in enabled.items():
        if not keep:
            out["families"][name] = {} if name == "letters" else []
    if not time:
        out["relic_targets"] = None
    out["counts"] = {name: len(value or ()) for name, value in out["families"].items()}
    out["fill_sha256"] = payload_sha256(out)
    return out


@lru_cache(maxsize=1)
def _catalogue():
    # ZIP loaders raise OSError for missing entries. Check the generated
    # catalogue before asking the resource loader for an optional fill.
    return json.loads(pkgutil.get_data(__package__, "data/track_fill/index.json"))


def bundled(key, lev_sha, laps, vrm_sha=None):
    """Read the apworld entry for the exact LEV and verified lap count."""
    if not TRACK_KEY.fullmatch(key) or not _sha(lev_sha):
        raise ValueError("invalid bundled track fill identity")
    pin = _catalogue().get(key, {}).get(lev_sha)
    if not pin or laps != pin["laps"] or (
            vrm_sha is not None and pin.get("vrm_sha256", vrm_sha) != vrm_sha):
        return None
    data = pkgutil.get_data(__package__, f"data/track_fill/{key}/{lev_sha[:16]}.json")
    fill = validate(json.loads(data), lev_sha, laps)
    if fill["fill_sha256"] != pin["fill_sha256"] or fill.get("vrm_sha256") != pin.get("vrm_sha256"):
        raise ValueError("bundled track fill differs from its generated catalogue pin")
    return fill


@lru_cache(maxsize=1)
def _reviewed_pairs():
    return json.loads(pkgutil.get_data(__package__, "data/track_fill/reviewed_pairs.json"))


def for_new_room(key, lev_sha, laps, vrm_sha):
    """Only exact pairs cleared by the revision audit get automatic fill."""
    if not vrm_sha or _reviewed_pairs().get(key, {}).get(lev_sha) != vrm_sha:
        return None
    return bundled(key, lev_sha, laps, vrm_sha)
