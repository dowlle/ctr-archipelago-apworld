"""Capability packs on content plans (#133 PR 4c).

Progressive Boost (with its Blue Fire capstone), Progressive Stats and Logic
Difficulty in a content-plan seed. The plan's optional `capability` record
carries the settings, and every check whose race needs a boost rank carries
that rank as its own `boost` field, so the room holds the logic as data:
`content_plan.create_regions` reads it, `content_plan.validate` (and the
Universal Tracker restore) recomputes it from the plan, and native reads it
for the race-loss stakes. The record is absent when both packs are off, and
then no check has a `boost` field, so such a plan keeps its earlier wire.

Which rank a check needs follows the legacy rules for the same race
(`Rules.py`, `usf_finish.py`, `capability_contract.py`), keyed by what the
check pays for. Since row 3, a later race needs the pad's first race won via
`can_reach` on its check. It therefore inherits that first race's rule,
including its Logic Difficulty term. Each check also keeps its own finish
term, because it crosses the line.

  * finish term F: two ranks (USF) on the confirmed finish tracks (Hot Air
    Skyway, Cortex Castle, Cortex Vortex; Oxide Station unless Shortcut
    Knowledge is hard), and on a custom track whose LEV has a super turbo pad
    (ruling 2026-10-17). the project's per-package rulings in
    `data/usf_finish_rulings.json` (2026-10-18) decide first, by content id
    and, for a row scoped to one revision (A2-22), revision and LEV pin:
    Cortex Vortex needs USF; the reviewed Arabian Heights Day and Night
    revisions, TV World and Baby T Park take the generic terms only. North
    Pole 1.1.0 needs USF from catalog 9. A ruling may also set the first
    boost (rank 1). A custom package that is not ruled and does not state
    `super_turbo_pads` is treated as having one, the safe direction;
  * Trophy Race: F, and on easy and medium the first rank on every
    difficulty-gated track (all retail tracks outside the finish set, and every
    custom track, `CUSTOM_TRACK_SLOTS_RULED`);
  * podium rungs: Finish on Podium F (plus the easy first rank on a gated
    track), Finish Any Position F, Held 1st the first rank on easy and medium
    and USF on Hot Air Skyway, Cortex Castle and Oxide Station (unless
    Shortcut Knowledge is hard), Held 3rd and Held 5th nothing;
  * CTR Token Challenge: F and the first rank (ruling 2026-09-20); on Oxide
    Station USF whenever its T or R letter must be picked up; custom tracks
    also take the ruled floor of every letter that must be picked up;
  * letters: F, Papu's Pyramid C and T the first rank, Oxide Station T and R
    USF (the legacy letter rulings; with Itemsanity on, #133 PR 4d, the
    legacy weapon alternatives join the first-boost floors, `weapon_arm`);
    custom tracks also take their project-owned per-letter floor from
    `data/letter_boost_rulings.json` (A4-30, 2026-11-10);
  * Time Trials: Sapphire F, Gold and Platinum also `relic_tier_boost_min`
    (the difficulty-aware Platinum floor, three ranks on easy with Blue Fire);
  * Relic Race Perfect: USF on every track (ruling 2026-09-29, #453 answer 1);
  * Reach 10 Wumpa and crystal checks: nothing.

The rank binds the pad's racer lock when it has one (the legacy
`track_required_character`), else any driveable racer, exactly as
`progressive_capability.gate_satisfied` and the `win_logic` cap leaf read it.
Progressive Stats adds no rank here: the only content-plan locations that read
a stat chain are the hard-tier Item Box checks (#133 PR 4e), which carry it as
their own `stats` term (content_item_boxes.py).
"""
import json
import pkgutil
from types import SimpleNamespace

from Options import OptionError

from . import boost_tree, capability_contract, country_speedway, progressive_capability, toasty_terrace, track_rulings
from .usf_finish import (CTR_CHALLENGE_BOOST_COUNT, FIRST_BOOST_COUNT, USF_BOOST_COUNT,
                         relic_perfect_boost_min, relic_tier_boost_min)

FEATURE = "capability_packs_v1"
KEYS = ("boost_mode", "boost_blue_fire", "stats_mode", "logic_difficulty", "shortcut_knowledge")
SK_HARD = 2
HARD = 2
EASY = 0
#: Retail letter rulings without their weapon arms (Rules.add_lettersanity_rules).
LETTER_BOOST = {("Papu's Pyramid", "letter_c"): FIRST_BOOST_COUNT,
                ("Papu's Pyramid", "letter_t"): FIRST_BOOST_COUNT,
                ("Oxide Station", "letter_t"): USF_BOOST_COUNT,
                ("Oxide Station", "letter_r"): USF_BOOST_COUNT}
OXIDE = "Oxide Station"


def _load_rulings():
    """{(content id, revision, LEV sha256): finish rank} from the project's
    per-package rulings on the custom track finish rank (ruling 2026-10-18:
    "they require USF UNLESS I say otherwise"; per-revision rows and the
    first-boost rank since A2-22). A row without revision is keyed
    (content id, None, None) and covers every revision. New rows include the
    catalog version as a fourth key. Project-owned data, never a descriptor
    field; every entry cites its ruling. A package no row matches keeps the
    measured default (`super_turbo_pads`)."""
    raw = json.loads(pkgutil.get_data(__package__, "data/usf_finish_rulings.json"))
    if raw.get("version") != 2:
        raise ValueError("usf_finish_rulings.json: version must be 2")
    out = {}
    for row in raw["rulings"]:
        scoped = "revision" in row or "lev_sha256" in row
        keys = {"content_id", "finish_rank", "ruling"} | ({"revision", "lev_sha256"} if scoped else set())
        key = (row.get("content_id"), row.get("revision"), row.get("lev_sha256"))
        if "since" in row:
            scope, fields = track_rulings.scope_keys(row)
            if not scope:
                raise ValueError("usf_finish_rulings.json: a catalog version needs a revision and LEV sha256")
            keys |= fields
            key = (*key, row["since"])
        if (set(row) != keys or type(row["finish_rank"]) is not int
                or row["finish_rank"] not in (0, FIRST_BOOST_COUNT, USF_BOOST_COUNT)
                or type(row["content_id"]) is not str or not row["content_id"]
                or type(row["ruling"]) is not str or "2026-" not in row["ruling"]
                or (scoped and not (type(row["revision"]) is str and row["revision"]
                                    and type(row["lev_sha256"]) is str and len(row["lev_sha256"]) == 64
                                    and all(c in "0123456789abcdef" for c in row["lev_sha256"])))
                or key in out):
            raise ValueError("usf_finish_rulings.json: each entry needs content_id, a finish_rank of 0, 1 or 2 "
                             "and a dated ruling, and a revision with its lowercase LEV sha256 or neither, "
                             "once per package")
        out[key] = row["finish_rank"]
    return out


#: the project's per-package rulings: {(content id, revision, LEV sha256):
#: finish rank}, with an optional catalog version. Revision and LEV sha256
#: are None on a baseline row that applies to every revision.
USF_FINISH_RULINGS = _load_rulings()

# These exact revisions normalize a measured descriptor field at generation.
# A revised package keeps its own measurement and inherits the finish logic.
CARRY_FREE_FINISH_PINS = {country_speedway.LEV_SHA256, toasty_terrace.LEV_SHA256}


def _load_letter_rulings():
    """Project-owned minimum ranks, keyed by package content id and AP letter."""
    raw = json.loads(pkgutil.get_data(__package__, "data/letter_boost_rulings.json"))
    if raw["version"] != 1:
        raise ValueError("letter_boost_rulings.json: version must be 1")
    out = {}
    for row in raw["rulings"]:
        scope, scope_fields = track_rulings.scope_keys(row)
        key = (row.get("content_id"), row.get("letter"), *scope)
        if (set(row) != {"content_id", "letter", "rank", "ruling"} | scope_fields
                or type(key[0]) is not str or not key[0]
                or key[1] not in ("letter_c", "letter_t", "letter_r")
                or type(row.get("rank")) is not int or row["rank"] not in ((0, 1, 2) if scope else (1, 2))
                or type(row.get("ruling")) is not str or "2026-" not in row["ruling"]
                or key in out):
            raise ValueError("letter_boost_rulings.json: expected a unique content id and AP letter, "
                             "rank 1 or 2 and a dated ruling")
        out[key] = row["rank"]
    return out


LETTER_BOOST_RULINGS = _load_letter_rulings()


def letter_boost(track, award, package=None):
    """Letter floor, independent of the finish rank and logic difficulty."""
    if track["origin"] == "custom":
        return track_rulings.ruled_value(package, LETTER_BOOST_RULINGS, award) or 0
    return LETTER_BOOST.get((_name(track), award), 0)


def exact_versioned_finish(package):
    """A finish-only review leaves the package's other ruling sources intact."""
    exact = (package.get("content_id"), *track_rulings.revision_ref(package))
    version = track_rulings.scoped_version()
    return max(((key[3], rank) for key, rank in USF_FINISH_RULINGS.items()
                if len(key) == 4 and key[:3] == exact and key[3] <= version),
               default=(0, None))[1]


def ruled_finish(package):
    """Resolve the exact finish rank, inherited rank or unscoped default."""
    exact = exact_versioned_finish(package)
    if exact is not None:
        return exact
    content = package.get("content_id")
    rows = finish_ruling_rows(content)
    scoped = rows.get(track_rulings.scoped_source(package, rows),
                      USF_FINISH_RULINGS.get((content, None, None)))
    if scoped is not None:
        return scoped
    source = track_rulings.source(package, CARRY_FREE_FINISH_PINS)
    if source in CARRY_FREE_FINISH_PINS and track_rulings.inherits(package):
        return 0
    return None


def finish_ruling_rows(content):
    """Finish ranks available in the room's catalog version, by revision and LEV."""
    version = track_rulings.scoped_version()
    applicable = [(row, rank) for row, rank in USF_FINISH_RULINGS.items()
                  if row[0] == content and row[2] and (len(row) == 3 or row[3] <= version)]
    return {row[1:3]: rank for row, rank in sorted(applicable, key=lambda entry: entry[0][3:])}


def error(message):
    raise OptionError("CTR content plan: " + message)


def settings(options):
    """The plan's `capability` record from the seed's options; {} when
    Progressive Boost and Progressive Stats are both off. Blue Fire is false
    without Progressive Boost, as it has no effect there. Slide boosts and the
    Blue Fire settings add members of their own (boost_tree.py)."""
    boost = int(options.progressive_boost.value)
    stats = int(options.progressive_stats.value)
    tree = boost_tree.of_options(options)
    if not boost and not stats and not tree.wire():
        return {}
    return dict(boost_mode=boost, boost_blue_fire=bool(tree.fire),
                stats_mode=stats, logic_difficulty=int(options.logic_difficulty.value),
                shortcut_knowledge=int(options.shortcut_knowledge.value), **tree.wire())


def check_settings(record):
    """Shape and values of a plan's `capability` record."""
    if not isinstance(record, dict) or set(record) - {FLOORS_KEY, FREE_KEY, "relic_ranks", *boost_tree.KEYS} != set(KEYS):
        error("capability must be a mapping of exactly " + ", ".join(KEYS) + ".")
    for key, values in zip(boost_tree.KEYS, ((1, 2, 4, 5), (1, 2, 3), (1, 2), (1, 2))):
        if key in record and (type(record[key]) is not int or record[key] not in values):
            error(f"capability.{key} must be one of {', '.join(map(str, values))}, or left out.")
    ranked = bool(record["boost_mode"]) or record.get("slides") in (1, 2)
    if "relic_ranks" in record and (type(record["relic_ranks"]) is not int or record["relic_ranks"] not in (1, 2)):
        error("Unknown Relic rank version.")
    if FLOORS_KEY in record:
        ids = record[FLOORS_KEY]
        if (not isinstance(ids, list) or not ids or any(type(t) is not str for t in ids)
                or len(set(ids)) != len(ids) or ids != sorted(ids)):
            error("capability.finish_floors must be a nonempty sorted list of unique track ids.")
        if not ranked:
            error("capability.finish_floors needs Progressive Boost.")
    if FREE_KEY in record:
        ids = record[FREE_KEY]
        if (not isinstance(ids, list) or not ids or any(type(t) is not str for t in ids)
                or len(set(ids)) != len(ids) or ids != sorted(ids)):
            error("capability.finish_free must be a nonempty sorted list of unique track ids.")
        if not ranked:
            error("capability.finish_free needs Progressive Boost.")
        if set(ids) & set(record.get(FLOORS_KEY, ())):
            error("capability.finish_free and finish_floors name the same track.")
    for key in ("boost_mode", "stats_mode", "logic_difficulty", "shortcut_knowledge"):
        if type(record[key]) is not int or record[key] not in (0, 1, 2):
            error(f"capability.{key} must be 0, 1 or 2.")
    if type(record["boost_blue_fire"]) is not bool:
        error("capability.boost_blue_fire must be true or false.")
    if not any(record.get(key) for key in ("boost_mode", "stats_mode", "max_slides", "slides")):
        error("capability is present only when Progressive Boost, Progressive Stats or a slide boost setting is on.")
    if record.get("slides") == boost_tree.WITH_BOOST and not record["boost_mode"]:
        error("capability.slides with Boost needs Progressive Boost.")
    if ("blue_fire" in record or "fire_tree" in record) and not record["boost_blue_fire"]:
        error("capability.blue_fire and fire_tree need Blue Fire.")
    if record["boost_blue_fire"] and not record["boost_mode"]:
        error("capability.boost_blue_fire needs Progressive Boost.")
    return record


def ceiling(record):
    """Highest rank the seed's items reach: 2, and one more per Blue Fire stage."""
    return boost_tree.of_record(record).top_rank


def item_counts(record, racers=progressive_capability.ROSTER, start_ranks=None, combined=False):
    """{item name: copies} the item ledger pools for a `capability` record:
    `progressive_capability.created_item_counts` for the same modes, racers and
    starting ranks."""
    shim = SimpleNamespace(ctr_racers=racers, ctr_start_ranks=start_ranks or {}, options=SimpleNamespace(
        progressive_characters=SimpleNamespace(value=int(combined)),
        progressive_stats=SimpleNamespace(value=record.get("stats_mode", 0)),
        **{name: SimpleNamespace(value=value) for name, value in boost_tree.option_values(record).items()}))
    return progressive_capability.created_item_counts(shim)


def _name(track):
    """The name the legacy capability tables use for a track, or None for a
    custom package (which has no row there)."""
    return None if track["origin"] == "custom" else track["display_name"]


#: Optional `capability` member (Royal Raceway 1.0.0): ids of exact reviewed custom
#: tracks whose every finished-race check needs the full finish rank. Absent in
#: rooms from before the ruling, which keep their recorded ranks.
FLOORS_KEY = "finish_floors"


def finish_floor_tracks(pairs):
    """Sorted ids of the (track, package) pairs a reviewed finish floor covers."""
    from . import royal_raceway
    return sorted({t["id"] for t, package in pairs if t["origin"] == "custom"
                   and track_rulings.source(package, (royal_raceway.LEV_SHA256,)) == royal_raceway.LEV_SHA256})


#: Optional `capability` member (Green Hill Raceway 2.0.0): ids of exact reviewed
#: custom tracks whose finish line needs no rank of its own. Absent in rooms from
#: before the ruling, which keep their recorded ranks.
FREE_KEY = "finish_free"


def finish_free_tracks(pairs):
    """Sorted ids of the (track, package) pairs a reviewed free finish covers."""
    from . import green_hill_raceway
    return sorted({t["id"] for t, package in pairs if t["origin"] == "custom"
                   and track_rulings.source(package, (green_hill_raceway.LEV_SHA256,)) == green_hill_raceway.LEV_SHA256})


def has_free_finish(track, record):
    return bool(record) and track.get("id") in record.get(FREE_KEY, ())


def has_floor(track, record):
    return bool(record) and track.get("id") in record.get(FLOORS_KEY, ())


def finish_boost(track, record, package=None):
    """F: the ranks crossing this track's finish line needs. A reviewed floor
    (`finish_floors`) is two ranks whatever the descriptor says."""
    if has_free_finish(track, record):
        return 0
    need = _finish_boost(track, record, package)
    return max(need, USF_BOOST_COUNT) if has_floor(track, record) else need


def _finish_boost(track, record, package=None):
    name = _name(track)
    if name is None:
        package = package or {}
        ruled = ruled_finish(package)
        if ruled is not None:
            return ruled
        stated = package.get("capabilities", {}).get("super_turbo_pads", True)
        return USF_BOOST_COUNT if stated else 0
    if name in capability_contract.unconditional_usf_finish_tracks():
        return USF_BOOST_COUNT
    if name in capability_contract.usf_or_hard_finish_tracks():
        return 0 if record["shortcut_knowledge"] == SK_HARD else USF_BOOST_COUNT
    return 0


def _difficulty_track(track):
    name = _name(track)
    return name is None or name in capability_contract.difficulty_gated_tracks()


def _held_first_usf(track, record):
    name = _name(track)
    if name is None or name not in capability_contract.held_first_gated_tracks():
        return 0
    if name in capability_contract.usf_or_hard_finish_tracks() and record["shortcut_knowledge"] == SK_HARD:
        return 0
    return USF_BOOST_COUNT


#: Check kinds that need a finished race (a lap, a win or any finishing place).
RACE_KINDS = ("trophy", "podium", "ctr", "letter", "relic", "perfect")


def check_boost(track, kind, award, record, package=None, letters=None):
    """Ranks one check of `track` needs. A reviewed finish floor (Royal Raceway:
    two ranks for every check that needs a finished race, a low place included)
    applies last, only to a track the plan's capability record names."""
    need = _check_boost(track, kind, award, record, package, letters)
    if kind in RACE_KINDS and boost_tree.ranked(record) and has_floor(track, record):
        return max(need, USF_BOOST_COUNT)
    return need


def _check_boost(track, kind, award, record, package=None, letters=None):
    """Ranks one check of `track` needs. `kind` and `award` are the check's
    plan kind and route award; `letters` is the set of letter keys the track's
    CTR Challenge must pick up (None: all three)."""
    if not boost_tree.ranked(record):
        return 0
    finish = finish_boost(track, record, package)
    difficulty = record["logic_difficulty"]
    win_floor = FIRST_BOOST_COUNT if difficulty < HARD and _difficulty_track(track) else 0
    name = _name(track)
    if kind == "trophy":
        return max(finish, win_floor)
    if kind == "podium":
        if award == "held_1st":
            return max(FIRST_BOOST_COUNT if difficulty < HARD else 0, _held_first_usf(track, record),
                       win_floor if difficulty == EASY else 0)
        if award == "finish_podium":
            return max(finish, win_floor if difficulty == EASY else 0)
        if award == "finish_any":
            return finish
        return 0
    if kind == "ctr":
        need = max(finish, CTR_CHALLENGE_BOOST_COUNT)
        picked = set(letters) if letters is not None else {"letter_c", "letter_t", "letter_r"}
        if name == OXIDE and picked & {"letter_t", "letter_r"}:
            need = max(need, USF_BOOST_COUNT)
        if track["origin"] == "custom":
            need = max([need] + [letter_boost(track, letter, package) for letter in picked])
        return need
    if kind == "letter":
        return max(finish, letter_boost(track, award, package))
    if kind == "relic":
        tier = award.title()
        options = SimpleNamespace(logic_difficulty=SimpleNamespace(value=difficulty),
                                  progressive_boost_blue_fire=SimpleNamespace(value=int(record["boost_blue_fire"])))
        if record.get("relic_ranks"):
            from . import relic_ranks
            finish = max(finish, relic_ranks.boost(track["origin"] == "custom", award, difficulty))
        need = relic_tier_boost_min(name or "", tier, options)
        if need > USF_BOOST_COUNT:
            # Blue Fire where this track can have it, else USF.
            need = boost_tree.track_fire(record, track, package) or USF_BOOST_COUNT
        return max(finish, need)
    if kind == "perfect":
        return max(finish, relic_perfect_boost_min(name or ""))
    return 0


#: Weapons that open Papu's Pyramid's C and T routes instead of boost
#: (Rules.add_lettersanity_rules).
PAPU_LETTER_WEAPONS = ("Turbo", "Mask")


def weapon_arm(track, kind, award, record, package=None):
    """The legacy Itemsanity alternative to a check's first-boost floor (#133 PR
    4d), or None. Only for a check whose rank is the first boost and comes
    from a floor the legacy rules let weapons replace; a finish term or a USF
    gate never has one, and the CTR Token Challenge's first boost has none.
    Returns ("families", n): n distinct useful weapon families
    (itemsanity.USEFUL_WEAPON_FAMILIES); or ("any", names): one of the named
    weapon items.

      * Trophy Race on a difficulty-gated track below hard: three families
        (Rules.add_capability_difficulty_rules, ruling 2026-09-20);
      * Held 1st below hard without a USF gate: one family (ruling
        2026-09-28), three on easy on a gated track, where the difficulty
        term also binds it;
      * Finish on Podium on easy on a gated track: three families;
      * Papu's Pyramid Letter C and T: Turbo or Mask.

    The caller applies it only with Itemsanity on. Native's race-loss stakes
    read the rank alone, so a loss can stay exempt while a weapon arm already
    has the check in logic."""
    from .itemsanity import DIFFICULTY_WEAPON_FAMILY_MIN, HELD_FIRST_WEAPON_FAMILY_MIN
    if not boost_tree.ranked(record):
        return None
    if finish_boost(track, record, package):
        return None
    difficulty = record["logic_difficulty"]
    gated = _difficulty_track(track)
    if kind == "trophy" and difficulty < HARD and gated:
        return ("families", DIFFICULTY_WEAPON_FAMILY_MIN)
    if kind == "podium" and award == "held_1st" and difficulty < HARD and not _held_first_usf(track, record):
        return ("families", DIFFICULTY_WEAPON_FAMILY_MIN if difficulty == EASY and gated
                else HELD_FIRST_WEAPON_FAMILY_MIN)
    if kind == "podium" and award == "finish_podium" and difficulty == EASY and gated:
        return ("families", DIFFICULTY_WEAPON_FAMILY_MIN)
    if kind == "letter" and LETTER_BOOST.get((_name(track), award)) == FIRST_BOOST_COUNT:
        return ("any", PAPU_LETTER_WEAPONS)
    return None


def check_envelope(record, co):
    """The envelope's `progressive_boost` and `progressive_stats` are the
    record's modes (0 without it), and a Progressive Stats seed sends the
    progressive stat trio (source 1, owner the stats mode, no editing)."""
    boost = record.get("boost_mode", 0) if record else 0
    stats = record.get("stats_mode", 0) if record else 0
    if co.get("progressive_boost") != boost or co.get("progressive_stats") != stats or \
            type(co.get("progressive_boost")) is not int or type(co.get("progressive_stats")) is not int:
        error("capability envelope disagrees with the plan's capability record")
    if stats and not (co.get("stat_source") == 1 and co.get("stat_owner") == stats
                      and co.get("stat_editing_allowed") is False):
        error("a Progressive Stats plan must send stat_source 1, stat_owner its mode and no editing")
    if not stats and co.get("stat_source") == 1:
        error("stat_source 1 (Progressive Stats) without the plan's capability record")
