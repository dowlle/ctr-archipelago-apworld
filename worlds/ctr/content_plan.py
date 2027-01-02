"""The content plan: the one generator (one generator row 7).

The profile builds standalone track entries with their Trophy Race,
CTR Challenge and Relic Race modes (#133 PR 3), their podium rungs, Reach 10
Wumpa and C/T/R letter checks (#133 PR 3b), Cortex Vortex as a track and the
Relic Race Perfect checks (#133 PR 3c, #453), pool-only packs (#133 PR 4a),
character unlocks with racer-locked pads and the stat settings (#133 PR 4b),
Progressive Boost, Progressive Stats and Logic Difficulty with the boost terms
on every check (#133 PR 4c, content_capability.py), Itemsanity and Hit
Character as global checks routed from every race (#133 PR 4d,
content_global_checks.py), Item Box Locations on retail and named-block custom
tracks (#133 PR 4e, content_item_boxes.py), plando_items and item_links
checked around the framework phases (#133 PR 4f, content_item_pool.py),
four-leg cups with their Win, sweep and Cup Leg Victory checks (#133 PR 5,
content_cups.py), boss garages with their encounters and the Oxide and Boss
goals (#133 PR 6, content_bosses.py), Crystal Challenge entries, pad
placement and requirements (one generator row 3, content_requirements.py),
items fixed to their own check (one generator row 4, content_fixed.py), and
(one generator row 5) adventure_structure ctr_first, the Wumpa Shop and the
Wumpa goal (content_wumpa.py) and Boss Opponent and Kit Shuffle
(content_bosses.py).
Every YAML comes through here. A YAML that sets no content gets the vanilla-shape
plan: the options' defaults are the original game's counts.
"""
import copy
import itertools
import json
import pkgutil
import random
from collections import Counter

from BaseClasses import Region, Location
from Options import OptionError

from .Options import DL_SEND_BITS

from . import relic_ranks
from . import (content_item_pool, characters, cortex_vortex, custom_racers, destinations, named_tracks, podium, progressive_capability, relic_boxes,
               content_playthrough, sphere0_guard, traps, warp_pad_rules, wumpa_family)
from .custom_check_namespace import custom_check_code, custom_check_name
from .custom_track_titles import is_sanitized, seed_titles
from .custom_packages import BABY_T_PARK_PROFILES
from . import (boost_tree, box_spots, skins, content_pickups, sanity, arena_content, logic_terms, content_bosses, content_capability, content_cups, content_fixed, content_global_checks, final_challenge, hidden_mode, hub_gates, pad_tracks, race_grids, racer_team,
               content_item_boxes, content_laps, content_race_routes, content_requirements, content_wumpa, custom_packages, spoiler_items, tizi_helper,
               tizi_madness, turbo_grant, pad_budget, track_fill, track_origins, track_rulings)
from .Locations import CTR_LOCATION_IDS
from .destinations import HUB_STATIC

#: Equal to slot_data.SLOT_DATA_SCHEMA: the 0.4.0 step
#: (test_content_plan checks it). 0.3.0 rooms carry 18 or 19.
SCHEMA = 20
MANUAL_FEATURE = "manual_pad_requirements_v1"
#: Track modes (#133 PR 3). A plan whose track entries are all Trophy-only keeps
#: the earlier wire exactly; any other entry declares this feature.
MODE_FEATURE = "track_modes_v1"
MODES = ("trophy", "ctr", "relic")
#: Second-stage gate record of a physical pad: `stage2:<physical LevelID>`.
STAGE2_PREFIX = "stage2:"
#: With vanilla requirements, Mystery Caves (1 Trophy) and Sewer Speedway (3)
#: are the pads behind the two open ones.
VANILLA_NEAR_TROPHIES = 3
RELIC_TIERS = ("Sapphire", "Gold", "Platinum")
#: (route award, named-block key, location suffix) of every check a mode owns.
#: Codes come from the frozen names: retail `<Track>: <suffix>`, named blocks by
#: key, generic slots `Custom Track N: <suffix>`.
MODE_CHECKS = {
    "trophy": (("win", "trophy", "Trophy Race"),),
    "ctr": (("win_letters", "ctr_token", "CTR Token Challenge"),),
    "relic": tuple((tier.lower(), "relic_" + tier.lower(), tier + " Time Trial") for tier in RELIC_TIERS),
}
#: A legacy room draws one race per item, up to the number of eligible
#: races. New rooms declare independent tiers when this changes the checks.
RELIC_FEATURE = "relic_tier_checks_v1"
RELIC_TIME_FEATURE = "relic_time_checks_v1"
#: The five surface items: ledger rows that add no check and no rule, all five
#: or none (content_item_pool.resolve).
SURFACE_FEATURE = "surface_items_v1"
SURFACE_CODES = frozenset(content_item_pool.ITEMS[name] for name in content_item_pool.SURFACE_NAMES)
#: Per-track check families (#133 PR 3b), each with its own feature: podium
#: rungs on a Trophy Race, Reach 10 Wumpa on a Trophy Race or CTR Challenge,
#: and the C, T and R letters of a CTR Challenge (Lettersanity). The plan's
#: optional `track_checks` record carries the seed's settings; it is absent
#: when all three are off, so such a plan keeps its earlier wire exactly.
PODIUM_FEATURE = "podium_rungs_v1"
WUMPA_FEATURE = "wumpa_checks_v1"
LETTER_FEATURE = "lettersanity_v1"
#: Rung keys in podium.SLOT_ORDER and their frozen location suffixes.
RUNG_SUFFIX = {key: suffix for key, _offset, suffix in named_tracks.LOCATION_OFFSETS
               if key in podium.SLOT_ORDER}
#: The rung sets a seed can create: any nonempty subset of podium.SLOT_ORDER, in
#: that order (`podium_rungs`, no parent switches).
RUNG_SETS = tuple(sorted(rungs for size in range(1, len(podium.SLOT_ORDER) + 1)
                         for rungs in itertools.combinations(podium.SLOT_ORDER, size)))
LETTERS = ("C", "T", "R")
LETTER_KEYS = ("letter_c", "letter_t", "letter_r")
WUMPA_SUFFIX = "Reach 10 Wumpa"
#: Race modes in which ten fruit can be reached. A Relic Race has no Wumpa
#: route, as on the legacy trial tracks (wumpa_checks.py).
WUMPA_MODES = ("trophy", "ctr")
WUMPA_GLOBAL_NAME = "Wumpa: Reach 10 Wumpa"
#: Relic Race Perfect (#453, #133 PR 3c): breaking every time crate in a Relic
#: Race. The plan's `track_checks.relic_perfect` says the option is on; every
#: track entry with a Relic Race then owns one perfect check on that route.
PERFECT_FEATURE = "relic_perfect_v1"
PERFECT_SUFFIX = "Relic Race Perfect"
#: Cortex Vortex as a content-plan track (#133 PR 3c): the bundled Lockheart
#: pair the legacy pad track and the Oxide 2 venue use (pinned in
#: cortex_vortex_track), under its own frozen `Cortex Vortex:` names and the
#: 35026000 block. It is not a `packages` row: `package_id` names the bundled
#: pair, which native locates and hashes itself, and it takes no custom slot.
CORTEX_ORIGIN = "cortex_vortex"
CORTEX_TRACK_ID = "cortex_vortex"
CORTEX_PACKAGE_ID = "bundled/cortex-vortex"
#: The track key of Cortex Vortex. A downloaded Cortex Vortex package (the Saphi
#: release) carries it too: it is the same track, so a seed takes one or the other.
CORTEX_TRACK_KEY = cortex_vortex.CORTEX_TRACK_KEY
CORTEX_LAPS = 3
#: Standalone Cortex Vortex races are two laps (ruling of 2026-11-09, A4-13):
#: the pad's Trophy Race, CTR Challenge and Relic Race, with the client's
#: relic targets scaled to match. `laps` stays the authored three, so cup
#: legs keep their lap rule (shortened by `one_lap_cups` as before) and the
#: native registry pin is unchanged. `standalone_laps` rides the track
#: record; a plan from before the ruling has no key and races three laps,
#: exactly as it did.
CORTEX_STANDALONE_LAPS = 2
#: The standalone Relic Race on the pad is three laps again (ruling of
#: 2026-11-12, A4-70): `relic_laps` rides the track record beside
#: `standalone_laps`, so the Trophy Race and CTR Challenge stay two laps. Three
#: generations of room exist: before A4-13 (neither key, three laps
#: throughout), A4-13 (`standalone_laps` alone, two laps throughout, scaled
#: relic targets) and A4-70 (both keys). Only the third is ever emitted.
CORTEX_RELIC_LAPS = 3
#: `cortex_vortex_track: in_pool` and `own_pad`.
CORTEX_IN_POOL = 1
CORTEX_OWN_PAD = 2
#: Colour index of the Purple Gem Cup, the fifth Gem Cup.
PURPLE_GEM_CUP = 4


#: adventure_structure: ctr_first on content plans (decisions 4 and 14 of
#: 2026-10-28, award rule of 2026-10-29). The plan's optional
#: `adventure_structure` key is the string `ctr_first`; it is absent in
#: `classic`, so such a plan keeps its wire. A track entry is ctr_first exactly
#: when the plan has the key and its track record's modes hold both `trophy`
#: and `ctr`: its entry lists the CTR Challenge (stage 1) and the Relic Race
#: when the track has one (stage 2), no Trophy Race, and takes no mode-order
#: draw. Its checks are the classic entry's checks in the classic (fixed)
#: order; only the routes of the Trophy Race check and the podium rungs move to
#: the `ctr` mode. First place pays the Trophy Race check (award `win`), first
#: place with the letters also pays the CTR Token check (`win_letters`), and the
#: rungs go by finishing place. Any other entry keeps the classic order
#: (decision 4).
CTR_FIRST = "ctr_first"
CTR_FIRST_FEATURE = "ctr_first_v1"


def ctr_first_modes(track_modes):
    """The entry modes of a ctr_first entry for a track with `track_modes`,
    or None when the track falls back to the classic order (decision 4)."""
    if "trophy" not in track_modes or "ctr" not in track_modes:
        return None
    return ["ctr"] + (["relic"] if "relic" in track_modes else [])


def merged_race(checks):
    """Do these checks of one pad come from a ctr_first entry, whose Trophy Race
    check routes from the CTR Challenge?"""
    return any(c["kind"] == "trophy" and c["routes"][0]["mode"] == "ctr" for c in checks)


def first_race_checks(checks, mode):
    """Codes of the checks that prove the pad's first race (`mode`) was won. On
    a ctr_first entry that is the Trophy Race check: the win without the
    letters, which the CTR Token check needs on top."""
    return tuple(c["location"] for c in checks if c["kind"] == ("trophy" if merged_race(checks) else mode))


def plan_ctr_first(plan, track):
    """Is a plan's standalone entry for `track` a ctr_first entry?"""
    return plan.get("adventure_structure") == CTR_FIRST and ctr_first_modes(track["modes"]) is not None


def cortex_track(standalone=False):
    """The Cortex Vortex track record, without its modes."""
    track = dict(id=CORTEX_TRACK_ID, origin=CORTEX_ORIGIN, package_id=CORTEX_PACKAGE_ID,
                 display_name=destinations.CORTEX_VORTEX, laps=CORTEX_LAPS)
    if standalone:
        track["standalone_laps"] = CORTEX_STANDALONE_LAPS
        track["relic_laps"] = CORTEX_RELIC_LAPS
    return track
#: Aggregate manual rule -> the counted item names it sums, in wire order.
#: Native holds the same three lists; the parity fixtures compare them.
SUM_FAMILIES = {"AnyCtrToken": warp_pad_rules.TOKENS, "AnyRelic": warp_pad_rules.RELICS,
                "AnyGem": warp_pad_rules.GEMS}
PADS = json.loads(pkgutil.get_data(__package__, "data/warp_pad_ids.json"))["pads"]
RETAIL = {row["level_id"]: name.removesuffix(" Warp Pad") for name, row in PADS.items()
          if row["kind"] in ("race", "trial")}
ITEM_BY_CODE = {code: name for name, code in content_item_pool.ITEMS.items()}
LOCATION_BY_CODE = {code: name for name, code in CTR_LOCATION_IDS.items()}


#: Pool-only packs (#133 PR 4a): items that add no location and no rule, so
#: the plan only sizes them in the item ledger. The plan's optional
#: `item_packs` record carries the seed's settings; it is
#: absent when all three are off, so such a plan keeps its earlier wire.
#: (setting, item name).
PACK_FEATURE = "item_packs_v1"
PACK_ITEMS = (("progressive_starting_wumpa", "Progressive Starting Wumpa"),
              ("turbo_grant", turbo_grant.TURBO_GRANT_ITEM),
              ("tizi_helper", tizi_helper.TIZI_HELPER_ITEM),
              # Spoiler Items (#459): the reveal items, outside
              # data/items.json like the letter items (SPOILER_PACK_CODES).
              ("warp_pad_preview", spoiler_items.WARP_PAD_PREVIEW_ITEM),
              ("ap_box_colours", spoiler_items.AP_BOX_COLOURS_ITEM),
              ("ap_pickup_colours", spoiler_items.AP_PICKUP_COLOURS_ITEM))
#: Item codes of the pack identities that live outside data/items.json.
SPOILER_PACK_CODES = dict(spoiler_items.ITEM_CODES)
#: Pack keys that are a single true grant.
PACK_GRANTS = ("turbo_grant", "tizi_helper", "warp_pad_preview", "ap_box_colours", "ap_pickup_colours")
#: Highest Progressive Starting Wumpa count (Options.ProgressiveStartingWumpa).
STARTING_WUMPA_MAX = 10
#: Envelope keys a content plan carries only when the option is not at the
#: content plan's earlier fixed behaviour (#133 PR 4a): an explicit DeathLink
#: send list, and the two warp-pad display settings. Native reads each one;
#: absent keys mean the legacy send coupling, the one-pile glow and AP item
#: type colours on, as before. `pad_approach_hints` (native #124) is present only
#: when on; absent means no hints on pad approach. The three hint filters
#: (A2-23) are likewise present only when on; absent means no filter.
ENVELOPE_OPTIONAL = ("death_link_send", "warp_pad_item_display", "ap_item_type_colors", "pad_approach_hints",
                     "itemsanity_roll_behavior",
                     "pad_hints_wait_for_spoiler", "pad_hints_progression_only", "shop_hints_progression_only")
#: Trap Display (the alpha3 data package, ruled 2026-11-06): `trap_display` is
#: present only when not `shown` (1 as_progression, 2 mixed); `mixed` also
#: carries `trap_display_salt`, from which native picks progression or filler
#: per location. Absent keys mean traps look like traps, as before.
TRAP_DISPLAY_KEYS = ("trap_display", "trap_display_salt")
TRAP_DISPLAY_SALT_MAX = 0x7FFFFFFF
#: Character packs (#133 PR 4b). With Character Unlocks on, the plan's
#: optional `racers` record names the starting racer (engine character id),
#: whether Remove Playable Oxide is on and the requested racer-lock maximum.
#: The item ledger then pools one row per unlock racer (the roster minus the
#: starting racer, and minus Oxide when he is removed), and a pad that does not
#: open at the start may carry a `racer_lock`. The record is absent when
#: Character Unlocks is off, so such a plan keeps its earlier wire.
RACER_FEATURE = "character_unlocks_v1"
#: Plan pads in the client (one generator row 6): the plan's `pad_client` record
#: holds `race_type_selector` and `tracker_pad_launch`. A plan from before the
#: record has neither: native reads `always` and starts nothing from the tracker.
PAD_CLIENT_FEATURE = "pad_client_v1"
RACE_MENU_VALUES = ("productive", "always")
#: `racers.combined` is true exactly with progressive_capability.COMBINED_FEATURE.
RACER_KEYS = ("starting_character", "remove_playable_oxide", "requested_locks")
#: The client stat settings (#133 PR 4b): optional envelope keys, present only
#: when set. The stat trio is the resolved outcome of
#: characters.effective_stat_config, sent together; native never re-derives
#: the precedence. Progressive Stats (source 1) joined with #133 PR 4c.
STAT_ENVELOPE = ("starting_stat_class", "penta_stats", "stat_source", "stat_owner", "stat_editing_allowed")


def error(message):
    raise OptionError("CTR content plan: " + message)


def closed(value, keys, path):
    if not isinstance(value, dict) or set(value) - set(keys):
        error(f"{path} must be a mapping with only {', '.join(keys)}.")
    return value


def package_descriptor(profile):
    """Complete descriptor of a Baby T Park revision this build has measured.

    Open admission (#133 PR 2) accepts any complete descriptor; these two stay
    as known-good examples for tests, fixtures and the fuzz meta file. The
    flags were measured on the pinned bytes (8 spawns, AI paths, 35
    checkpoints, C/T/R letters, 8 fruit crates); relic is false because the
    package has no relic target times. Both revisions measure six super turbo
    pad trigger quads (#133 PR 4c) and eight weapon crates (#133 PR 4e).
    They also measure 35 restart points with AI navigation; the optional
    `checkpoints` and `ai_nav` (#133 PR 6b) stay out of these examples so
    rooms that do not race a boss on them keep their bytes."""
    revision = profile["package_version"]
    sizes = (2579256, 458808) if revision == "1.0.0" else (2558168, 458808)
    files = [dict(role=role, sha256=profile[role + "_sha256"], bytes=size,
                  format="ctr-" + role, format_version=1)
             for role, size in zip(("lev", "vrm"), sizes)]
    return dict(id="package/baby-t-park/" + revision, content_id="baby-t-park",
                uuid=profile["package_uuid"], revision=revision, display_name="Baby T Park",
                author="Lockheart", laps=profile["laps"],
                capabilities=dict(time_trial=True, arcade=True, relic=False, ctr_tokens=True, wumpa=True,
                                  super_turbo_pads=True, weapon_crates=8),
                files=files,
                evidence=[dict(capability="trophy", file_hashes=[f["sha256"] for f in files],
                               verifier="ctr-managed-profile", revision=1, level="structural")])


PACKAGES = tuple(package_descriptor(p) for p in BABY_T_PARK_PROFILES)
#: Retail tracks race their authored three laps.
RETAIL_LAPS = 3


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def apply_track_fill(package):
    """Resolve the bundled families for one admitted, new-room descriptor."""
    caps = package["capabilities"]
    if "relic_files" in package or "fill" in package:
        return package
    key = destinations.canonical_track_key(package["content_id"])
    lev, vrm = package["files"]
    fill = track_fill.for_new_room(key, lev["sha256"], package["laps"], vrm["sha256"])
    if not fill:
        return package
    # Older descriptors can omit the fruit count. A record pinned to both
    # bytes with fruit placements already verifies the absence of that family.
    fruit_count = caps.get("fruit_crates")
    verified_no_crates = "vrm_sha256" in fill and bool(fill["families"]["fruit_crates"])
    fill = track_fill.select_families(
        fill, time=caps["time_trial"] and not caps["relic"],
        weapons=caps.get("weapon_crates") == 0,
        letters=caps["arcade"] and not caps["ctr_tokens"],
        fruit=fruit_count == 0 or (fruit_count is None and verified_no_crates))
    if not fill:
        return package
    caps = dict(caps)
    resolved = dict(package, capabilities=caps, fill=fill)
    if track_fill.time_crates(fill):
        caps["relic"] = True
        resolved["relic_targets"] = {tier: fill["relic_targets"][tier] for tier in track_fill.TIERS}
    fruit_crates = len(fill["families"]["fruit_crates"])
    if fruit_crates:
        caps["fruit_crates"] = 0
        if fruit_crates >= 2:
            caps["wumpa"] = True
    return resolved


def resolve_packages(raw, where="custom_tracks", *, historical=False, dropped=None):
    """Admit any complete descriptor (#133 PR 2); bytes are checked by native."""
    try:
        packages = custom_packages.admit_all(raw, where, yaml_input=where == "custom_tracks",
                                             historical=historical, dropped=dropped)
        if where == "custom_tracks" and not historical:
            packages = [apply_track_fill(package) for package in packages]
        return packages
    except custom_packages.PackageError as exc:
        if where == "custom_tracks":
            error(f"{exc}. Use Export YAML in Options > Custom Tracks, or Save YAML for a room "
                  "on the Play Solo > Custom Tracks page.")
        error(f"{exc}.")


def pad_registry():
    result = []
    for name, row in PADS.items():
        title = name.removesuffix(" Warp Pad")
        physical = row["level_id"]
        keys = HUB_STATIC[title][0][1] if HUB_STATIC[title] else 0
        hub = 25 if row["kind"] in ("trial", "cup") else 26 + keys
        result.append((physical, hub, keys))
    return sorted(result)


def _zero_count(value, path):
    if type(value) is int and value == 0:
        return
    if isinstance(value, dict) and set(value) == {"min", "max"} and all(type(v) is int and v == 0 for v in value.values()):
        return
    error(f"{path}: cups and crystals are not implemented in this experimental standalone profile; "
          "use an explicit zero count. The requested settings were not changed.")


PAD_KEY_BY_LEVEL_ID = {d.level_id: d.key for d in destinations.DESTINATIONS}


def manual_rules(options):
    """{physical LevelID -> rule} from warp_pad_rules, or {} when unused.
    Shape, names and the unlock-mode conflicts are checked here; the supply
    check needs the item ledger and runs in manual_requirements."""
    raw = options.warp_pad_rules.value
    if not raw:
        return {}
    rules = warp_pad_rules.parse(raw)
    mode = int(options.warppad_unlock_requirements.value)
    if mode == 0:
        error("warp_pad_rules needs warppad_unlock_requirements randomized or "
              "random_without_4_keys; with vanilla, remove the rules or change the mode.")
    for pad, rule in rules.items():
        if mode == 2 and rule is not None and rule[0] == "Key" and rule[1] >= 4:
            error(f"warp_pad_rules {pad!r}: Key x {rule[1]} is not allowed with "
                  "random_without_4_keys.")
    ids = {d.key: d.level_id for d in destinations.DESTINATIONS}
    return {ids[pad]: rule for pad, rule in rules.items()}


def starting_counts(options):
    """Items the slot starts with: from-pool starts plus additional starts."""
    held = {}
    for source in (options.start_inventory_from_pool.value, options.start_inventory.value):
        for name, count in source.items():
            held[name] = held.get(name, 0) + count
    return held


def rule_met(rule, held, base=None):
    """Does `held` meet a pad rule (item, count)? A distinct rule counts one
    copy of each item and, with `base` (the item pool's base counts), asks only
    for the items the seed has, as content_requirements.rule_predicate does."""
    if rule is None:
        return True
    item, count = rule
    if item in content_requirements.DISTINCT_FAMILIES:
        members = [m for m in content_requirements.DISTINCT_FAMILIES[item] if base is None or base.get(m, 0) > 0]
        return sum(bool(held.get(m, 0)) for m in members) >= min(count, len(members))
    members = SUM_FAMILIES.get(item)
    return (sum(held.get(m, 0) for m in members) if members else held.get(item, 0)) >= count


def manual_requirements(manual, rows):
    """One requirement record per named non-free pad, checked against the base
    supply (`requirement_ceiling`). A concrete item is a count record; an Any
    rule is a sum record over the items the seed has as base items."""
    by_name = {row.name: row for row in rows}
    out = []
    for physical, rule in sorted(manual.items()):
        if rule is None:
            continue
        pad, (item, count) = PAD_KEY_BY_LEVEL_ID[physical], rule
        names = SUM_FAMILIES.get(item)
        eligible = [n for n in (names or (item,)) if by_name[n].requirement_ceiling > 0]
        have = sum(by_name[n].requirement_ceiling for n in eligible)
        if not eligible:
            error(f"warp_pad_rules {pad!r}: {item} x {count}, but this seed has no "
                  f"{item if not names else 'items of that kind'}.")
        if count > have:
            error(f"warp_pad_rules {pad!r}: {item} x {count}, but the base item pool "
                  f"holds only {have}.")
        predicate = (dict(op="sum", items=[by_name[n].item for n in eligible], count=count)
                     if names else dict(op="count", item=by_name[item].item, count=count))
        out.append(dict(id=f"manual:{physical}", predicate=predicate))
    return out


def relic_supply(rows):
    """{tier: base + extra copies} from the ledger's wire rows."""
    by_code = {row["item"]: row for row in rows}
    return {tier.lower(): by_code[content_item_pool.ITEMS[f"{tier} Relic"]]["base"]
            + by_code[content_item_pool.ITEMS[f"{tier} Relic"]]["extra"] for tier in RELIC_TIERS}


def relic_races(entries):
    """Track entries with a Relic Race: the races a tier's checks are drawn on."""
    return sum(e["kind"] == "track" and "relic" in e["modes"] for e in entries)


def required_features(requirements, entries=(), checks=(), settings=None, packs=None, racers=None, capability=None,
                      global_checks=None, item_boxes=None, bosses=None, rows=(), pad_requirements=None, fixed=None,
                      guarded=None, ctr_first=False, shop=None, wumpa_goal=False, pad_client=False, sanity_record=None,
                      repeatable_pickups=False, tizi_mask=False, tracks=(), final_only_venue=False,
                      carried_rulings=False, filled_tracks=False, weighted_boxes=False, progressive_boxes=False,
                      customs=(), team=None, grids=False, gates=False, garages=False, hidden=False, reveal=False, pickups=False, skin_items=False,
                      allow_chaos=False):
    # Cups (#133 PR 5a) declare their feature after Item Box Locations, boss
    # garages (#133 PR 6) next, the row 2 plan content, row 3's pad requirements
    # and row 4's fixed items. Row 5's features close the list in a fixed order,
    # each only when present: ctr_first, boss opponents (the bosses record has
    # `opponent_shuffle`), the Wumpa Shop and the Wumpa goal; row 6's `pad_client`
    # record comes last. `guarded` names the
    # track of the relic guard, whose Relic Race holds no tier check.
    races = relic_races(entries)
    eligible = races - (guarded is not None)
    manual = any(r["id"].startswith("manual:") for r in requirements)
    settings = settings or {}
    return (["content_plan_v1"] + ([MANUAL_FEATURE] if manual else [])
            + (["crystal_entries_v1"] if any(e['kind']=='crystal' for e in entries) else [])
            + (["crystal_pickups_v1"] if any(c['kind']=='crystal_pickup' for c in checks) else [])
            + (["arcade_crystals_v1"] if any(e['kind']=='crystal' and e['arena_id'] in arena_content.ARCADE for e in entries) else [])
            + ([MODE_FEATURE] if any(e["kind"] == "track" and e["modes"] != ["trophy"] for e in entries) else [])
            + ([PODIUM_FEATURE] if "podium_rungs" in settings else [])
            + ([WUMPA_FEATURE] if "wumpa" in settings else [])
            + ([LETTER_FEATURE] if "lettersanity" in settings else [])
            + ([PERFECT_FEATURE] if "relic_perfect" in settings else [])
            + ([PACK_FEATURE] if packs else [])
            + ([RACER_FEATURE] if racers else [])
            + ([custom_racers.FEATURE] if customs else [])
            + ([racer_team.feature(team)] if team else [])
            + ([progressive_capability.COMBINED_FEATURE] if racers and racers.get("combined") else [])
            + ([content_capability.FEATURE] if capability else [])
            + ([boost_tree.FEATURE] if set(capability or ()) & set(boost_tree.KEYS) else [])
            + ([relic_ranks.feature(capability["relic_ranks"])] if capability and capability.get("relic_ranks") else [])
            + ([content_global_checks.FEATURE] if global_checks else [])
            + ([content_item_boxes.FEATURE] if item_boxes else [])
            + ([content_item_boxes.SPOT_FEATURE] if item_boxes and item_boxes.get(content_item_boxes.SPOT_KEY) else [])
            + ([content_item_boxes.crate_exclusions.FEATURE] if item_boxes and item_boxes.get(content_item_boxes.crate_exclusions.KEY) else [])
            + ([content_item_boxes.COUNT_FEATURE] if item_boxes and "box_count" in item_boxes else [])
            + ([content_item_boxes.SEAT_SPOT_FEATURE] if item_boxes and content_item_boxes.SEAT_SPOT_KEY in item_boxes else [])
            + ([content_cups.FEATURE] if any(e["kind"] == content_cups.KIND for e in entries) else [])
            + ([content_bosses.FEATURE] if bosses is not None else [])
            + ([content_cups.GEM_FEATURE] if any(e["kind"] == content_cups.KIND
                                                 and content_cups.gem_colour(e["id"]) is not None for e in entries) else [])
            + ([SURFACE_FEATURE] if any(row["item"] in SURFACE_CODES for row in rows) else [])
            + ([RELIC_TIME_FEATURE] if "relic_time_checks" in settings else
               [RELIC_FEATURE] if rows and any(min(count, eligible) < races for count in relic_supply(rows).values())
               else [])
            + ([content_requirements.FEATURE] if pad_requirements else [])
            + ([content_fixed.FEATURE] if fixed else [])
            + ([CTR_FIRST_FEATURE] if ctr_first else [])
            + ([content_bosses.OPPONENT_FEATURE] if bosses is not None and "opponent_shuffle" in bosses else [])
            + ([content_bosses.CHAOS_FEATURE] if bosses is not None and bosses.get("final_chaos") else [])
            + ([final_challenge.FEATURE] if bosses is not None and final_challenge.KEY in bosses else [])
            + ([sanity.FEATURES[0]] if sanity_record and sanity_record["itemboxsanity"] else [])
            + ([sanity.FEATURES[1]] if sanity_record and sanity_record["wumpasanity"] else [])
            + ([sanity.EXCLUSIONS_FEATURE] if sanity_record and "exclusion_version" in sanity_record else [])
            + ([content_wumpa.SHOP_FEATURE] if shop else [])
            + ([content_wumpa.LOGIC_FEATURE] if shop and "logic_scale" in shop else [])
            + ([content_wumpa.GOAL_FEATURE] if wumpa_goal else [])
            + ([PAD_CLIENT_FEATURE] if pad_client else [])
            # Lap completion, origin letters, then the versioned optional pickup semantics.
            + ([content_laps.FEATURE] if any(c["kind"] == content_laps.KIND for c in checks) else [])
            + ([track_origins.FEATURE] if any("letters" in t for t in tracks) else [])
            + ([track_origins.PLACEMENT_FEATURE] if any("placed_letters" in t for t in tracks) else [])
            + ([content_pickups.FEATURE] if repeatable_pickups else [])
            + ([box_spots.MASK_BOOST_FEATURE] if any(box_spots.MASK_BOOST_KEY in c for c in checks) else [])
            + ([tizi_madness.FEATURE] if tizi_mask else [])
            # A6-48: a Final Challenge-only venue's checks left out.
            + ([content_pickups.FINAL_FEATURE] if final_only_venue else [])
            + ([track_rulings.FEATURE] if carried_rulings else [])
            + ([track_fill.FEATURE] if filled_tracks else [])
            + ([relic_boxes.FEATURE] if weighted_boxes else [])
            + ([relic_boxes.UPGRADE] if progressive_boxes else [])
            + ([race_grids.FEATURE] if grids else [])
            + ([hub_gates.GATE_FEATURE] if gates else [])
            + ([hub_gates.GARAGE_FEATURE] if garages else [])
            + ([hidden_mode.FEATURE] if hidden else [])
            + ([spoiler_items.FEATURE] if reveal else [])
            + ([spoiler_items.PICKUPS_FEATURE] if pickups else [])
            + ([skins.FEATURE] if skin_items else [])
            + (["allow_chaos_v1"] if allow_chaos else []))


def family_settings(options):
    """The plan's `track_checks` record from the seed's options; {} when the
    podium rungs, Wumpa checks and Lettersanity are all off (#133 PR 3b).

    `podium_rungs` lists the created rung keys in podium.SLOT_ORDER; `wumpa` is `global` or
    `per_track`; `lettersanity` is the mode 1 to 3, with `letters_per_track`
    only for the two location-bearing modes. `relic_perfect` is true when
    Relic Race Perfect checks are on (#133 PR 3c)."""
    out = {}
    rungs = podium.created_rung_keys_from_options(options)
    if rungs:
        out["podium_rungs"] = [key for key in podium.SLOT_ORDER if key in rungs]
    wumpa = int(options.wumpa_check.value)
    if wumpa:
        out["wumpa"] = "global" if wumpa == 1 else "per_track"
    letters = int(options.lettersanity.value)
    if letters:
        out["lettersanity"] = letters
        if letters in (1, 2):
            out["letters_per_track"] = int(options.letters_per_track.value)
    if options.relic_perfect_checks.value:
        out["relic_perfect"] = True
    return out


def check_settings(settings):
    """Shape and values of a plan's `track_checks` record."""
    if (not isinstance(settings, dict) or not settings
            or set(settings) - {"podium_rungs", "wumpa", "lettersanity", "letters_per_track", "relic_perfect", "relic_time_checks"}):
        error("track_checks must be a nonempty mapping of podium_rungs, wumpa, lettersanity, "
              "letters_per_track, relic_time_checks and relic_perfect.")
    if "relic_time_checks" in settings:
        tiers = settings["relic_time_checks"]
        if (not isinstance(tiers, dict) or set(tiers) != set(content_item_pool.TIERS)
                or any(type(value) is not bool for value in tiers.values())):
            error("track_checks.relic_time_checks must give a boolean for each of sapphire, gold and platinum.")
    if "relic_perfect" in settings and settings["relic_perfect"] is not True:
        error("track_checks.relic_perfect must be true when present.")
    if "podium_rungs" in settings and tuple(settings["podium_rungs"]) not in RUNG_SETS:
        error("track_checks.podium_rungs is not a rung set the podium options create.")
    if "wumpa" in settings and settings["wumpa"] not in ("global", "per_track"):
        error("track_checks.wumpa must be global or per_track.")
    mode = settings.get("lettersanity")
    if "lettersanity" in settings and (type(mode) is not int or mode not in (1, 2, 3)):
        error("track_checks.lettersanity must be 1, 2 or 3.")
    count = settings.get("letters_per_track")
    if ("letters_per_track" in settings) != (mode in (1, 2)) or (
            "letters_per_track" in settings and (type(count) is not int or count not in (1, 2, 3))):
        error("track_checks.letters_per_track (1 to 3) belongs to Lettersanity modes 1 and 2 only.")
    return settings


def pack_settings(options, pickups):
    """The plan's `item_packs` record from the seed's options; {} when
    Progressive Starting Wumpa, Turbo Grant and Tizi Helper are all off
    (#133 PR 4a). The counts are the legacy item creator's: the slider's
    value, and one copy of each grant."""
    out = {}
    if options.progressive_starting_wumpa.value:
        out["progressive_starting_wumpa"] = int(options.progressive_starting_wumpa.value)
    if options.turbo_grant.value:
        out["turbo_grant"] = True
    if options.tizi_helper.value:
        out["tizi_helper"] = True
    # Spoiler Items (#459) and the reveal settings: one item per `after_unlock`.
    pads, boxes = spoiler_items.reveal(options)
    if pads == spoiler_items.AFTER_UNLOCK:
        out["warp_pad_preview"] = True
    if boxes == spoiler_items.AFTER_UNLOCK:
        out["ap_box_colours"] = True
    if pickups == spoiler_items.AFTER_UNLOCK:
        out["ap_pickup_colours"] = True
    return out


def check_pack_settings(packs, own_reveal=False):
    """Shape and values of a plan's `item_packs` record. Key order is not a
    rule: JSON objects carry none, and native reads them sorted."""
    if not isinstance(packs, dict) or not packs or set(packs) - {key for key, _item in PACK_ITEMS}:
        error("item_packs must be a nonempty mapping of progressive_starting_wumpa, turbo_grant, "
              "tizi_helper, warp_pad_preview, ap_box_colours and ap_pickup_colours.")
    count = packs.get("progressive_starting_wumpa", 1)
    if type(count) is not int or not 1 <= count <= STARTING_WUMPA_MAX:
        error(f"item_packs.progressive_starting_wumpa must be 1 to {STARTING_WUMPA_MAX} when present.")
    if any(packs[key] is not True for key in PACK_GRANTS if key in packs):
        error("item_packs grants must be true when present.")
    if "ap_box_colours" in packs and "warp_pad_preview" not in packs and not own_reveal:
        error("item_packs.ap_box_colours needs item_packs.warp_pad_preview (both are Spoiler Items).")
    return packs


def pack_code(name):
    """The item code of one pack identity."""
    return SPOILER_PACK_CODES.get(name) or custom_racers.ITEM_CODES.get(name) \
        or skins.ITEM_CODES.get(name) or content_item_pool.ITEMS[name]


def check_spoiler_envelope(plan, co):
    """Spoiler Items (#459): the envelope's `spoiler_items` agrees with the
    plan's reveal items, and AP Box Colours exists exactly when the plan has
    coloured AP boxes. An absent key is an older room, off. A plan with its own
    `reveal` record says which item exists."""
    packs = plan.get("item_packs", {})
    on = co.get("spoiler_items", False)
    boxes = "item_boxes" in plan and co.get("color_boxes_by_item") is True
    own = plan.get(spoiler_items.KEY)
    if own:
        after = [own[name] == spoiler_items.AFTER_UNLOCK for name in ("pads", "boxes")]
        if (type(on) is not bool or on != any(after)
                or after != [name in packs for name in ("warp_pad_preview", "ap_box_colours")]
                or boxes != (own["boxes"] != spoiler_items.NEVER)):
            error("reveal settings disagree with the plan's item_packs and envelope")
        return
    if type(on) is not bool or on != ("warp_pad_preview" in packs):
        error("spoiler_items envelope disagrees with the plan's item_packs")
    if ("ap_box_colours" in packs) != (on and boxes):
        error("item_packs.ap_box_colours disagrees with the plan's coloured item boxes")


def pack_counts(packs):
    """{item name: copies} the ledger pools for an `item_packs` record."""
    return {item: (packs[key] if key == "progressive_starting_wumpa" else 1)
            for key, item in PACK_ITEMS if key in packs}


def pad_client(options):
    """The plan's `pad_client` record: two client settings, no logic and no draw."""
    return dict(race_type_selector=RACE_MENU_VALUES[int(options.race_type_selector.value)],
                tracker_pad_launch=bool(options.tracker_pad_launch.value))


HINT_FILTER_KEYS = ("pad_hints_wait_for_spoiler", "pad_hints_progression_only", "shop_hints_progression_only")


def envelope_options(options):
    """The optional content-plan `ctr_options` keys this seed sets (#133 PR
    4a), see ENVELOPE_OPTIONAL. Values use the normal seed's encoding."""
    out = {}
    if set(options.death_link_send.value) != {"follow_death_link"}:
        out["death_link_send"] = options.death_link_send.send_mask(options.death_link.value)
    if options.warp_pad_item_display.value:
        out["warp_pad_item_display"] = int(options.warp_pad_item_display.value)
    if options.itemsanity.value and options.itemsanity_roll_behavior.value:
        out["itemsanity_roll_behavior"] = int(options.itemsanity_roll_behavior.value)
    if not options.ap_item_type_colors.value:
        out["ap_item_type_colors"] = False
    if options.pad_approach_hints.value:
        out["pad_approach_hints"] = True
    for key in HINT_FILTER_KEYS:
        if getattr(options, key).value:
            out[key] = True
    return out


def trap_display_envelope(world):
    """The optional Trap Display keys, see TRAP_DISPLAY_KEYS. The salt comes
    from its own generator seeded from the multiworld seed and the player, so
    the seed's main random stream is never touched."""
    mode = int(world.options.trap_display.value)
    if not mode:
        return {}
    out = {"trap_display": mode}
    if mode == 2:
        restored = getattr(world, "_ctr_trap_display_salt", None)
        if restored is not None:  # Universal Tracker keeps the room's salt
            return dict(out, trap_display_salt=restored)
        rng = random.Random(f"ctr-trap-display:{world.multiworld.seed}:{world.player}")
        out["trap_display_salt"] = rng.randint(0, TRAP_DISPLAY_SALT_MAX)
    return out


def shop_trap_items_envelope(world):
    mode = world.options.shop_trap_items.value
    if not mode:
        return {}
    salt = getattr(world, "_ctr_shop_trap_items_salt", None)
    if salt is None:
        rng = random.Random(f"ctr-shop-trap-items:{world.multiworld.seed}:{world.player}")
        salt = rng.randint(0, TRAP_DISPLAY_SALT_MAX)
    return {"shop_trap_items": mode, "shop_trap_items_salt": salt}


def check_envelope_options(co):
    """Types and bounds of the optional envelope keys, as native reads them."""
    if "trap_display" in co and (type(co["trap_display"]) is not int or co["trap_display"] not in (1, 2)):
        error("ctr_options.trap_display must be 1 or 2 when present.")
    if ("trap_display_salt" in co) != (co.get("trap_display") == 2):
        error("ctr_options.trap_display_salt is present exactly when trap_display is 2.")
    if "trap_display_salt" in co and (type(co["trap_display_salt"]) is not int
                                      or not 0 <= co["trap_display_salt"] <= TRAP_DISPLAY_SALT_MAX):
        error("ctr_options.trap_display_salt must be 0 to 2147483647.")
    if "shop_trap_items" in co and (type(co["shop_trap_items"]) is not int
                                    or co["shop_trap_items"] not in (1, 2, 3)):
        error("ctr_options.shop_trap_items must be 1, 2 or 3 when present.")
    if ("shop_trap_items_salt" in co) != ("shop_trap_items" in co):
        error("ctr_options.shop_trap_items_salt is present exactly when shop_trap_items is present.")
    if "shop_trap_items_salt" in co and (type(co["shop_trap_items_salt"]) is not int
                                        or not 0 <= co["shop_trap_items_salt"] <= TRAP_DISPLAY_SALT_MAX):
        error("ctr_options.shop_trap_items_salt must be 0 to 2147483647.")
    # death_link is always emitted; native admits 0 off to 4 weapon_hit (#483).
    if "death_link" in co and (type(co["death_link"]) is not int or not 0 <= co["death_link"] <= 4):
        error("ctr_options.death_link must be 0 to 4.")
    if "death_link_send" in co and (type(co["death_link_send"]) is not int or not 0 <= co["death_link_send"] <= 7):
        error("ctr_options.death_link_send must be a send bitmask 0 to 7.")
    if "warp_pad_item_display" in co and (type(co["warp_pad_item_display"]) is not int
                                          or co["warp_pad_item_display"] not in (0, 1)):
        error("ctr_options.warp_pad_item_display must be 0 or 1.")
    if "itemsanity_roll_behavior" in co and (type(co["itemsanity_roll_behavior"]) is not int
                                             or co["itemsanity_roll_behavior"] not in (0, 1, 2)):
        error("ctr_options.itemsanity_roll_behavior must be 0, 1 or 2.")
    if "ap_item_type_colors" in co and type(co["ap_item_type_colors"]) is not bool:
        error("ctr_options.ap_item_type_colors must be true or false.")
    if "pad_approach_hints" in co and co["pad_approach_hints"] is not True:
        error("ctr_options.pad_approach_hints must be true when present.")
    for key in HINT_FILTER_KEYS:
        if key in co and co[key] is not True:
            error(f"ctr_options.{key} must be true when present.")
    if "starting_stat_class" in co and (type(co["starting_stat_class"]) is not int
                                        or not 1 <= co["starting_stat_class"] <= 4):
        error("ctr_options.starting_stat_class must be 1 to 4 when present.")
    if "penta_stats" in co and (type(co["penta_stats"]) is not int or co["penta_stats"] != characters.PENTA_PAL):
        error("ctr_options.penta_stats must be 1 when present.")
    trio = [key in co for key in STAT_ENVELOPE[2:]]
    # Editable stats (2, owner 1 or 2, editing on), or Progressive Stats (1,
    # owner its mode, editing off, #133 PR 4c), which wins over editable stats.
    if any(trio) and not (all(trio) and type(co["stat_source"]) is int and type(co["stat_owner"]) is int
                          and co["stat_owner"] in (1, 2)
                          and ((co["stat_source"] == characters.STAT_SOURCE_EDITABLE
                                and co["stat_editing_allowed"] is True)
                               or (co["stat_source"] == characters.STAT_SOURCE_PROGRESSIVE
                                   and co["stat_editing_allowed"] is False))):
        error("ctr_options.stat_source, stat_owner and stat_editing_allowed must be editable stats "
              "(2, 1 or 2, true) or Progressive Stats (1, 1 or 2, false) together when present.")


def check_relic_progression(co):
    if "relic_progression" not in co:
        return
    value = co["relic_progression"]
    if (type(value) is not dict or set(value) != {"Sapphire Relic", "Gold Relic", "Platinum Relic"}
            or any(type(flag) is not bool for flag in value.values())):
        error("ctr_options.relic_progression must name exactly the three relic tiers with boolean values.")


def box_envelope(world):
    """Item Box Locations (#133 PR 4e): `box_locations` and the seed's
    `color_boxes_by_item`, present exactly when the plan has its `item_boxes`
    record, so plans without boxes keep their envelope. Native reads an absent
    `color_boxes_by_item` as off (pink boxes)."""
    if "item_boxes" not in world.ctr_content_plan:
        return {}
    colours = spoiler_items.reveal(world.options)[1] != spoiler_items.NEVER
    envelope = dict(box_locations=True, color_boxes_by_item=colours)
    if "box_count" in world.ctr_content_plan["item_boxes"]:
        envelope["item_box_count"] = world.ctr_content_plan["item_boxes"]["box_count"]
    return envelope


def check_box_envelope(plan, co):
    """The envelope's box keys are present exactly with the `item_boxes`
    record: `box_locations` true and `color_boxes_by_item` true or false."""
    count = plan.get("item_boxes", {}).get("box_count")
    if ("item_box_count" in co) != (count is not None) or (count is not None and
            (type(co["item_box_count"]) is not int or co["item_box_count"] != count)):
        error("item_box_count envelope disagrees with the plan")
    if "item_boxes" in plan:
        if co.get("box_locations") is not True or type(co.get("color_boxes_by_item")) is not bool:
            error("box envelope disagrees with the plan's item_boxes record")
    elif "box_locations" in co or "color_boxes_by_item" in co:
        error("box envelope keys without the plan's item_boxes record")


def check_racer_envelope(plan, co):
    """Character packs (#133 PR 4b): the envelope's `character_unlocks` is
    true exactly when the plan has its `racers` record, and then its
    `starting_character` is the record's."""
    racers = plan.get("racers")
    if co.get("character_unlocks") is not (racers is not None) or (
            racers is not None and (type(co.get("starting_character")) is not int
                                    or co["starting_character"] != racers["starting_character"])):
        error("character envelope disagrees with the plan's racers record")


def stat_envelope(world):
    """The optional stat keys of the content-plan envelope (#133 PR 4b), see
    STAT_ENVELOPE. Absent keys mean the racer's own class, Penta's ordinary
    table and vanilla stats, as before."""
    o = world.options
    out = {}
    if o.starting_stat_class.value:
        out["starting_stat_class"] = int(o.starting_stat_class.value)
    if o.penta_stats.value:
        out["penta_stats"] = int(o.penta_stats.value)
    source, owner, editable = characters.effective_stat_config(world)
    if source:
        out.update(stat_source=source, stat_owner=owner, stat_editing_allowed=bool(editable))
    return out


def check_racer_settings(racers, customs=(), hidden=()):
    """Shape and values of a plan's `racers` record (#133 PR 4b)."""
    if not isinstance(racers, dict) or set(racers) - {"combined"} != set(RACER_KEYS):
        error("racers must be a mapping of exactly starting_character, remove_playable_oxide and requested_locks, "
              "with combined for combined racer items.")
    if racers.get("combined", True) is not True:
        error("racers.combined must be true when present.")
    start, removed, requested = (racers[key] for key in RACER_KEYS)
    numbers = characters.racer_ids(customs, hidden).values()
    if type(start) is not int or start not in numbers:
        error(f"racers.starting_character must be a racer number 0 to {max(numbers)}."
              + (" A surprise of the Final Challenge or a racer outside the team is no starting racer."
                 if start in hidden else ""))
    if type(removed) is not bool:
        error("racers.remove_playable_oxide must be true or false.")
    if removed and start == characters.ROSTER_CHARACTER_ID[characters.OXIDE]:
        error("racers: Nitros Oxide cannot be removed and be the starting racer.")
    if type(requested) is not int or not 0 <= requested <= characters.PHYSICAL_PAD_COUNT:
        error(f"racers.requested_locks must be 0 to {characters.PHYSICAL_PAD_COUNT}.")
    return racers


def racer_excluded(racers, cid):
    """A racer the plan never pools nor locks: the starting racer, and Oxide
    when Remove Playable Oxide is on (characters._excluded_racer)."""
    return cid == racers["starting_character"] or (racers["remove_playable_oxide"]
                                                   and cid == characters.ROSTER_CHARACTER_ID[characters.OXIDE])


def unlock_names(racers, customs=(), hidden=()):
    """The unlock items a `racers` record pools, in roster order with the
    custom racers last: the roster minus the starting racer, Oxide when removed
    and the originals nobody can play (`hidden`, by number)."""
    return [name for name, cid in characters.racer_ids(customs, hidden).items() if not racer_excluded(racers, cid)]


def racer_item_counts(racers, capability, customs=(), hidden=()):
    """{item name: copies} the ledger pools for a `racers` record: one unlock item
    per racer but the starter, or the combined items, which hold the boost chain
    too (progressive_capability.combined)."""
    names = unlock_names(racers, customs, hidden)
    if not racers.get("combined"):
        return dict.fromkeys(names, 1)
    boost = boost_tree.of_record(capability).line
    numbers = {number: name for name, number in characters.racer_ids(customs, hidden).items()}
    return {**{progressive_capability.combined_item_name(name): boost + 1 for name in names},
            progressive_capability.combined_item_name(numbers[racers["starting_character"]]): boost}


def predicate_met(node, held):
    """A requirement predicate against {item code: count} the slot starts with."""
    if node["op"] == "always":
        return True
    if node["op"] == "count":
        return held.get(node["item"], 0) >= node["count"]
    return sum(held.get(code, 0) for code in node["items"]) >= node["count"]


def lock_eligible(plan):
    """Pad ids, in physical order, that may carry a racer lock (#133 PR 4b).

    An occupied normal pad that does not open at the start: its hub gate needs
    Keys, or its stage-1 rule is not met by the items the slot starts with
    (from-pool and additional starts in the item ledger). Pads that open at the
    start never take a lock, so the starting checks are the same with locks on
    or off, and neither do the four N. Sanity Beach race pads (the legacy rule
    in characters.eligible_lock_pads). Vanilla requirements lock no pad. Read
    from the plan alone."""
    record = plan.get("pad_requirements")
    if record and record["mode"] == "vanilla":
        return []
    held = {row["item"]: row["start_from_pool"] + row["start_additional"] for row in plan["items"]["rows"]}
    req = {row["id"]: row["predicate"] for row in plan["requirements"]}
    out = []
    for pad in plan["pads"]:
        if (pad["kind"] != "normal" or pad["entry_id"] is None
                or (record and pad_physical(pad) in content_requirements.BOOTSTRAP_PADS)):
            continue
        first = [g["requirement_id"] for g in pad["mode_gates"] if g["stage"] == 1][:1]
        opens = pad["entrance_req"] == "free" and all(predicate_met(req[rid], held) for rid in first)
        if not opens:
            out.append(pad["id"])
    return sorted(out, key=lambda pad_id: int(pad_id.split(":")[1]))


def plan_racer_locks(plan):
    """{pad id: roster name} of the plan's racer-locked pads."""
    return {pad["id"]: characters.racer_name(plan, pad["racer_lock"])
            for pad in plan["pads"] if pad["racer_lock"] is not None}


def draw_racer_locks(world, plan, racers):
    """Seat the seed's racer locks on the plan's pads (#133 PR 4b).

    The legacy rule (characters.resolve_racer_locks): the player's count is a
    maximum, the seed takes min(requested, eligible), the pads are a sample of
    the eligible ones and the racers are spread so no racer locks a second pad
    before every candidate locks one. Never the starting racer, never Oxide
    when removed. No draw when no lock is taken."""
    pads = lock_eligible(plan)
    requested = racers["requested_locks"]
    world.ctr_racer_lock_counts = {"requested": requested, "eligible": len(pads)}
    n = min(requested, len(pads))
    if n <= 0:
        return
    chosen = sorted(world.random.sample(pads, n), key=lambda pad_id: int(pad_id.split(":")[1]))
    customs = plan.get("custom_racers", ())
    benched = racer_team.benched(plan)
    ids = characters.racer_ids(customs, benched)
    candidates = unlock_names(racers, customs, benched)
    by_id = {pad["id"]: pad for pad in plan["pads"]}
    for pad_id, name in zip(chosen, characters.spread_lock_racers(world, candidates, n)):
        by_id[pad_id]["racer_lock"] = ids[name]


def supported_modes(origin, package=None, placed_letters=False):
    """Modes a track can run, in MODES order (#133 PR 3).

    Retail tracks and Cortex Vortex run all three (Cortex Vortex's bundled
    pair has AI paths, the three letters and 100 time crates; its relic
    targets are compiled placeholders, as on the legacy pad track). A custom
    package's measured capability flags
    decide: Trophy needs an eight-kart grid with AI paths (`arcade`), the CTR
    Challenge also needs the C, T and R letters (`ctr_tokens`), and the Relic
    Race needs time crates with target times (`relic`) on a timed lap graph
    (`time_trial`). Native measures the same flags on the bytes before a
    package is admitted (ap_content_capability.h)."""
    if origin in ("retail", CORTEX_ORIGIN):
        return list(MODES)
    caps = package["capabilities"]
    out = []
    if caps["arcade"]:
        out.append("trophy")
        if caps["ctr_tokens"] or placed_letters:
            out.append("ctr")
    if caps["relic"] and caps["time_trial"]:
        out.append("relic")
    return out


def track_location(track, key, suffix):
    """(location name, code) of one of a track's checks: the named block's
    offset `key`, else the frozen `<retail track>: <suffix>`,
    `Cortex Vortex: <suffix>` or `Custom Track N: <suffix>` name."""
    if track["origin"] == "custom" and "named_block" in track:
        code = named_tracks.location_code(track["named_block"], key)
        return LOCATION_BY_CODE[code], code
    stem = (f"Custom Track {track['custom_slot']}" if track["origin"] == "custom"
            else track["display_name"])
    name = f"{stem}: {suffix}"
    return name, CTR_LOCATION_IDS[name]


def mode_checks(track, mode, relics=None):
    """[(award, location name, code, display suffix)] a track's mode owns.
    `relics` narrows a Relic Race to the tiers it holds a check for."""
    out = []
    for award, key, suffix in MODE_CHECKS[mode]:
        if mode == "relic" and relics is not None and award not in relics:
            continue
        name, code = track_location(track, key, suffix)
        out.append((award, name, code, suffix))
    return out


def plan_relics(plan, track):
    """The tiers a track's Relic Race holds a check for, read from the plan."""
    present = {check["location"] for check in plan["checks"]}
    return {award for award, _name, code, _suffix in mode_checks(track, "relic") if code in present}


def draw_relic_checks(world, tracks, totals):
    """Map each eligible race to its selected tiers. Preserve the existing
    random stream for unchanged seeds. A full tier takes no draw."""
    out = {track: set() for track in tracks}
    for tier, total in totals.items():
        for track in tracks if total >= len(tracks) else frozenset(world.random.sample(tracks, total)):
            out[track].add(tier)
    return out


def letter_glyph(track, index):
    return track.get("letters", track_origins.DEFAULT)[index]


def letter_code(track, index):
    glyph = letter_glyph(track, index)
    return track_location(track, f"letter_{glyph.lower()}", f"Letter {glyph}")[1]


def letter_item(track, index):
    """(item name, code) of a track's Letter C, T or R item: the named block's
    item offset, the generic `Letter C (Custom Track N)` family, Cortex
    Vortex's `Letter C (Cortex Vortex)` items, or the retail
    `Letter C (<track>)` item."""
    if track["origin"] == "custom" and "named_block" in track:
        key = f"letter_{letter_glyph(track, index).lower()}"
        return (named_tracks.item_name(track["room_title"], key),
                named_tracks.item_code(track["named_block"], key))
    if track["origin"] == "custom":
        return (custom_check_name("letter_item", track["custom_slot"], index),
                custom_check_code("letter_item", track["custom_slot"], index))
    if track["origin"] == CORTEX_ORIGIN:
        return (cortex_vortex.letter_item_name(LETTERS[index]),
                cortex_vortex.LETTER_ITEM_CODES[index])
    name = f"Letter {LETTERS[index]} ({track['display_name']})"
    return name, content_item_pool.ITEMS[name]


def wumpa_modes(track, package=None):
    """The track's modes, in canonical order, that can reach ten fruit: its
    Trophy Race and CTR Challenge. A custom package needs its measured `wumpa`
    capability (custom_packages.CAPABILITIES)."""
    if track["origin"] == "custom" and not (package and package["capabilities"]["wumpa"]):
        return []
    return [m for m in MODES if m in WUMPA_MODES and m in track["modes"]]


def fruit_track(track, package=None):
    """Can a race on this track reach ten fruit at all: a retail track,
    Cortex Vortex, or a custom package with its measured `wumpa` capability.
    A cup leg and a boss race are Trophy-style races (row 10i)."""
    return bool(wumpa_modes(dict(track, modes=["trophy"]), package))


def wumpa_location(track):
    """A track's `Reach 10 Wumpa` code."""
    return track_location(track, "wumpa", WUMPA_SUFFIX)[1]


def letter_layout(track, settings, location_letters=()):
    """(location letters, item letters) of a track's CTR Challenge, as letter
    indices. Lettersanity mode 1 has letter checks only, mode 2 checks and
    items for the same letters_per_track letters, mode 3 all three items and
    no checks. `location_letters` are the letters drawn for modes 1 and 2."""
    mode = settings.get("lettersanity", 0)
    if not mode or "ctr" not in track["modes"]:
        return (), ()
    if mode == 3:
        return (), (0, 1, 2)
    letters = tuple(sorted(location_letters))
    return letters, (letters if mode == 2 else ())


def plan_letters(plan, track, settings):
    """letter_layout for a track of an existing plan, reading which letters
    have checks from the plan itself."""
    present = {check["location"] for check in plan["checks"]}
    return letter_layout(track, settings, [i for i in range(3) if letter_code(track, i) in present])


def letter_requirements(plan):
    """{location code: (letter item names)} the Lettersanity items gate
    (Rules.add_lettersanity_rules on the legacy path): a mode 2 letter check
    needs its own item, and a CTR Token Challenge needs every letter item of
    its track (mode 2 the selected letters, mode 3 all three)."""
    settings = plan.get("track_checks", {})
    if settings.get("lettersanity", 0) not in (2, 3):
        return {}
    out = {}
    for track in plan["tracks"]:
        locations, items = plan_letters(plan, track, settings)
        if not items:
            continue
        names = tuple(letter_item(track, i)[0] for i in items)
        out[mode_checks(track, "ctr")[0][2]] = names
        for i in locations:
            out[letter_code(track, i)] = (letter_item(track, i)[0],)
    return out


def plan_letter_items(plan):
    """{item code: name} of every letter item the plan pools."""
    settings = plan.get("track_checks", {})
    out = {}
    for track in plan["tracks"]:
        for i in plan_letters(plan, track, settings)[1]:
            name, code = letter_item(track, i)
            out[code] = name
    return out


def lap_location(track):
    """A track's `Complete One Lap` code (#344, content_laps)."""
    return track_location(track, "lap", content_laps.SUFFIX)[1]


def room_title(track):
    """What the room and Universal Tracker call a track's checks."""
    return track.get("room_title", track["display_name"]) if track["origin"] == "custom" else track["display_name"]


def route(entry_id, mode, pad_id, award):
    return dict(entry_id=entry_id, mode=mode, leg_id=None, encounter_id=None, own_pad_id=pad_id, award=award)


def track_checks(track, entry_id, pad_id, modes, settings=None, letters=(), package=None, capability=None,
                 item_boxes=None, relics=None, ctr_first=False, carried_boxes=None):
    """Every check of a standalone track entry, in its entry's mode order.

    Each mode's own checks come first; a Trophy Race adds the seed's podium
    rungs, a CTR Challenge its letter checks (`letters`, Lettersanity modes 1
    and 2). A per-track Reach 10 Wumpa check comes last, with one route per
    mode that can reach ten fruit (#133 PR 3b). With `relic_perfect`, a Relic
    Race adds its Relic Race Perfect check after the three tiers (#133 PR 3c).

    With Progressive Boost on (#133 PR 4c), every check whose race needs a
    boost rank carries it as `boost` (content_capability.check_boost), among
    them the USF term of the perfect ruling (2026-10-13, #453 answer 1).

    With Item Box Locations on (#133 PR 4e), the track's box checks come
    last, each with a route per mode of the entry and its legacy box terms
    (content_item_boxes).

    `relics` is the set of tiers this track's Relic Race holds a check for
    (draw_relic_checks), all three when None.

    A ctr_first entry (`ctr_first`) lists its checks in the classic fixed order
    of its track's modes. The Trophy Race check and the podium rungs route from
    the CTR Challenge: first place pays the Trophy Race check, first place with
    the letters also pays the CTR Token check (ruling 2026-10-29). Every other
    family routes from the modes the entry has."""
    title = room_title(track)
    settings = settings or {}

    def check(code, kind, suffix, routes):
        return dict(location=code, owner=track["id"], kind=kind, display_name=f"{title}: {suffix}",
                    routes=[route(entry_id, mode, pad_id, award) for mode, award in routes])
    # The Trophy Race of a ctr_first entry is run as its CTR Challenge.
    race_mode = (lambda mode: "ctr" if mode == "trophy" else mode) if ctr_first else (lambda mode: mode)
    out = []
    for mode in ([m for m in MODES if m in track["modes"]] if ctr_first else modes):
        for award, _name, code, suffix in mode_checks(track, mode, relics):
            out.append(check(code, mode, suffix, [(race_mode(mode), award)]))
        if mode == "trophy":
            for key in settings.get("podium_rungs", ()):
                out.append(check(track_location(track, key, RUNG_SUFFIX[key])[1], "podium",
                                 RUNG_SUFFIX[key], [(race_mode("trophy"), key)]))
        if mode == "ctr":
            for index in letter_layout(track, settings, letters)[0]:
                out.append(check(letter_code(track, index), "letter", f"Letter {letter_glyph(track, index)}",
                                 [("ctr", LETTER_KEYS[index])]))
        if mode == "relic" and settings.get("relic_perfect"):
            out.append(check(track_location(track, "relic_perfect", PERFECT_SUFFIX)[1], "perfect",
                             PERFECT_SUFFIX, [("relic", "perfect")]))
    if settings.get("wumpa") == "per_track":
        reach = [m for m in wumpa_modes(track, package) if m in modes]
        if reach:
            out.append(check(track_location(track, "wumpa", WUMPA_SUFFIX)[1], "wumpa", WUMPA_SUFFIX,
                             [(mode, "wumpa") for mode in reach]))
    if capability and capability.get("relic_ranks") and capability["stats_mode"]:
        for item in out:
            if relic_ranks.uses_stats(capability["relic_ranks"], item["kind"]):
                item["stats"] = True
    if boost_tree.ranked(capability):
        # Lettersanity mode 2: only the drawn letters must be picked up (an
        # undrawn one is transparent); otherwise all three.
        picked = ({LETTER_KEYS[i] for i in letters} if settings.get("lettersanity") == 2 else None)
        for item in out:
            need = content_capability.check_boost(track, item["kind"], item["routes"][0]["award"],
                                                  capability, package, picked)
            if need:
                item["boost"] = need
    for slot, code, suffix in content_item_boxes.track_boxes(track, item_boxes, package):
        box = check(code, content_item_boxes.KIND, suffix, [(mode, content_item_boxes.AWARD) for mode in modes])
        ledge = content_item_boxes.toasty_ledge_spot(track, item_boxes, package, slot)
        if (ledge and ledge.get(box_spots.MASK_BOOST_KEY) and boost_tree.ranked(capability)
                and not box_spots.MASK_MODES.isdisjoint(modes)):
            box[box_spots.MASK_BOOST_KEY] = True
        if carried_boxes is not None:
            saved = carried_boxes.get(code, {})
            if ledge and (saved.get("boost", 0) != boost_tree.track_fire(capability, track, package)
                          or "stats" in saved):
                error("Toasty Terrace box boost rank disagrees with the room's capability")
            spot = saved.get("spot")
            expects_spot = (track["id"] in content_item_boxes.spot_sets(item_boxes)
                            or slot in content_item_boxes.seat_spot_sets(item_boxes).get(track["id"], ()))
            if expects_spot != (spot is not None) or (spot is not None and spot["number"] != slot):
                error("box spot number or track disagrees with the room's pick")
            if slot in content_item_boxes.seat_spot_sets(item_boxes).get(track["id"], ()) \
                    and spot != content_item_boxes.spot_of(track, item_boxes, package, slot):
                error("box spot position disagrees with the room's reviewed fallback seat")
            if spot is not None:
                box["spot"] = spot
            if "boost" in saved:
                if not (boost_tree.ranked(capability) and saved["boost"] <= content_capability.ceiling(capability)):
                    error("box boost rank exceeds the room's capability")
                box["boost"] = saved["boost"]
            if "stats" in saved:
                if not (capability and capability["stats_mode"]):
                    error("box stats need the room's Progressive Stats")
                box["stats"] = True
            out.append(box)
            continue
        spot = content_item_boxes.spot_of(track, item_boxes, package, slot)
        if spot is not None:
            box["spot"] = spot
        need, stats = content_item_boxes.box_terms(track, slot, capability, package, item_boxes)
        if need:
            box["boost"] = need
        if stats:
            box["stats"] = True
        out.append(box)
    return out


def cup_rung_check(track, key, package=None, capability=None):
    """A cup-only track's podium rung of rung key `key`, without routes
    (`cup_only_podium_rungs`, content_race_routes.extend): the rung a Trophy
    Race of that track would carry, with the same boost rank."""
    out = dict(location=track_location(track, key, RUNG_SUFFIX[key])[1], owner=track["id"], kind="podium",
               display_name=f"{room_title(track)}: {RUNG_SUFFIX[key]}", routes=[])
    need = content_capability.check_boost(track, "podium", key, capability, package) if capability else 0
    if need:
        out["boost"] = need
    return out


def global_wumpa_check(routes):
    """The one `Wumpa: Reach 10 Wumpa` check of `wumpa: global`, with a route
    for every Trophy Race and CTR Challenge that can reach ten fruit, in
    physical pad order, then mode order. None when no route exists."""
    if not routes:
        return None
    ordered = sorted(routes, key=lambda r: (int(r[1].split(":")[1]), MODES.index(r[2])))
    return dict(location=CTR_LOCATION_IDS[WUMPA_GLOBAL_NAME], owner="global", kind="wumpa",
                display_name=WUMPA_GLOBAL_NAME,
                routes=[route(entry_id, mode, pad_id, "wumpa") for entry_id, pad_id, mode in ordered])


def mode_gates(modes, first_requirement, stages, physical):
    """The pad's mode gates: the first mode uses the entrance requirement; with
    two stages the others share `stage2:<physical>`, otherwise they use the
    entrance requirement too (Wayfinder ticket 16, 2026-09-22). Every later mode
    also needs the first race won (create_regions, stage_gate)."""
    gates = [dict(mode=modes[0], stage=1, requirement_id=first_requirement)]
    for mode in modes[1:]:
        gates.append(dict(mode=mode, stage=2, requirement_id=f"{STAGE2_PREFIX}{physical}") if stages == "two"
                     else dict(mode=mode, stage=1, requirement_id=first_requirement))
    return gates


def crystal_settings(options):
    """(eligible arena LevelIDs, count) from `crystal_arenas` and
    `crystal_challenge_count`. A count above the arenas listed is the number of
    arenas (A4-83b); `pad_budget.cap_crystals` writes that back and records it."""
    eligible = [lid for lid, name in arena_content.ARENAS.items() if name in options.crystal_arenas.value]
    return eligible, min(int(options.crystal_challenge_count.value), len(eligible))


def track_modes(options):
    """(default modes, {track name: modes}) from `track_modes`, shape-checked."""
    raw = dict(options.track_modes.value)
    for name, modes in raw.items():
        if (not isinstance(modes, list) or not modes or any(m not in MODES for m in modes)
                or len(set(modes)) != len(modes)):
            error(f"track_modes {name!r} must be a nonempty list of distinct races from trophy, ctr and relic.")
        if "ctr" in modes and "trophy" not in modes:
            error(f"track_modes {name!r} lists ctr without trophy. A CTR Challenge needs the Trophy Race in the "
                  "same list.")
    return raw.pop("default", list(MODES)), raw


def retail_selection(options):
    """The LevelIDs of `retail_tracks`, in LevelID order."""
    chosen = options.retail_tracks.value
    return sorted(i for i, name in RETAIL.items() if "all" in chosen or name in chosen)


def literal_track_names(track, package):
    """The selectors supported before alternate registry keys were accepted."""
    title = track["display_name"]
    return tuple(dict.fromkeys((title, package["content_id"]))) if package else (title,)


def track_names(track, package, reserved=()):
    """The track's literal selectors, then aliases unclaimed by another literal selector."""
    exact = literal_track_names(track, package)
    if package:
        alternate = destinations.equivalent_track_keys(package["content_id"])
        if cortex_vortex.bundled_copy(package):
            alternate += (destinations.CORTEX_VORTEX,)
    else:
        alternate = destinations.equivalent_track_keys(CORTEX_TRACK_KEY) if track.get("id") == CORTEX_TRACK_ID else ()
    return tuple(dict.fromkeys((*exact, *(name for name in alternate if name not in reserved))))


def package_track_id(package):
    return "custom/" + package["content_id"] + "/" + package["revision"]


def entry_names(candidates, arenas, packages, transferred=()):
    """({selector: logical id}, the selectors a replaced Cortex Vortex copy left)."""
    names = {}
    for item in candidates + arenas:
        for name in literal_track_names(item, packages.get(item.get("package_id"))):
            names[name] = item["id"]
    reserved = set(names)
    for track in candidates:
        for name in track_names(track, packages.get(track.get("package_id")), reserved):
            names.setdefault(name, track["id"])
    candidate_ids = {track["id"] for track in candidates}
    bundled_transfers = set()
    for name, target in transferred:
        if target in candidate_ids:
            names.setdefault(name, target)
            if target == CORTEX_TRACK_ID and names[name] == target:
                bundled_transfers.add(name)
    return names, bundled_transfers


def required_ids(options, candidates, arenas, packages, transferred=()):
    """The logical ids of `required_entries`, then Cortex Vortex with `own_pad`."""
    names, bundled_transfers = entry_names(candidates, arenas, packages, transferred)
    wanted = list(options.required_entries.value)
    if (any(names.get(name) == CORTEX_TRACK_ID and name not in bundled_transfers for name in wanted)
            or (destinations.CORTEX_VORTEX in wanted and destinations.CORTEX_VORTEX not in names)):
        error("required_entries does not take Cortex Vortex. Use cortex_vortex_track: own_pad.")
    if (any(name not in names for name in wanted) or len(set(wanted)) != len(wanted)
            or len(wanted) > content_cups.PADS):
        problems = []
        unknown = [name for name in dict.fromkeys(wanted) if name not in names]
        if unknown:
            problems.append("not a track or arena this seed can use: " + ", ".join(repr(name) for name in unknown)
                            + ". For missing custom track entries, use Save YAML for a room "
                              "on the Play Solo > Custom Tracks page")
        repeated = [name for name in dict.fromkeys(wanted) if name in names and wanted.count(name) > 1]
        if repeated:
            problems.append("listed more than once: " + ", ".join(repr(name) for name in repeated))
        if len(wanted) > content_cups.PADS:
            problems.append(f"{len(wanted)} entries do not fit the {content_cups.PADS} normal pads")
        error("required_entries must be distinct tracks and arenas this seed can use, fitting the 27 normal pads. "
              + "; ".join(problems) + ".")
    out = [names[name] for name in wanted if name not in bundled_transfers]
    if int(options.cortex_vortex_track.value) == CORTEX_OWN_PAD:
        out.append(CORTEX_TRACK_ID)
    return out


#: Full draws of a plan whose opening does not fit. Random pads with their
#: simulation take the longest, and few draws fall short (content_opening).
#: 16 was too few for a garage that asks a whole family before a fixed Key:
#: dev fuzz case 581 fits about one draw in six, so 16 all fell short in about
#: 4 seeds of 100. A plan that fits within 16 draws is unchanged.
OPENING_REDRAWS = 64


@track_rulings.generation
def generate(world):
    """Draw the plan. One whose opening does not fit draws again, as the layout is
    what decides it (content_opening), and the best draw stands: no seed is refused
    for this. A plan that fits at once takes no extra draw, so it is unchanged.

    A plan whose start holds no check that can take progression, or only very few
    checks, gets its first boost as a start (sphere0_guard.start_opener, A4-82 and
    the ruling of 2026-12-26), and the whole draw runs
    again from the same random state, as if the YAML had asked for that start."""
    from .notices import adjusted

    state = world.random.getstate()
    plan = _draw_fitting(world)
    opener, open_checks = sphere0_guard.start_opener(world, plan)
    if opener:
        world.random.setstate(state)
        starts = dict(world.options.start_inventory_from_pool.value)
        for item in opener:
            starts[item] = starts.get(item, 0) + 1
        track_origins._set_slot_option(world.options, "start_inventory_from_pool", starts)
        world.ctr_start_opener = opener
        adjusted(world, "start_opener",
                 "Starting items: " + ("only very few checks are open at the start" if open_checks
                                       else "no check open at the start can hold progression")
                 + f", so the slot starts with {' and '.join(opener)}.")
        plan = _draw_fitting(world)
    # Roll only for the final layout. Opening redraws must not consume
    # cosmetic or gameplay modifier seeds for discarded layouts.
    if any(e["kind"] == "track" and "relic" in e["modes"] for e in plan["entries"]):
        boxes = relic_boxes.for_room(world)
        if boxes:
            plan["relic_boxes"] = boxes
            plan["required_features"].append(relic_boxes.FEATURE)
        if world.options.progressive_time_crates.value:
            plan["progressive_time_crates"] = dict(levels=world.options.progressive_time_crates.value,
                                                   seed=world.random.getrandbits(32))
            plan["required_features"].append(relic_boxes.UPGRADE)
    if race_grids.draw(world, plan):
        plan["required_features"].append(race_grids.FEATURE)
    plan["required_features"] += [feature for key, feature in ((hub_gates.KEY, hub_gates.GATE_FEATURE),
                                                               (hub_gates.GARAGE_KEY, hub_gates.GARAGE_FEATURE),
                                                               (hidden_mode.KEY, hidden_mode.FEATURE),
                                                               (spoiler_items.KEY, spoiler_items.FEATURE),
                                                               (spoiler_items.PICKUPS_KEY, spoiler_items.PICKUPS_FEATURE),
                                                               (skins.KEY, skins.FEATURE),
                                                               ("allow_chaos", "allow_chaos_v1"))
                                  if key in plan]
    if world.options.hidden_mode.value and hidden_mode.KEY not in plan:
        adjusted(world, "hidden_mode", "Hidden Mode: this seed shuffles no warp pad, boss garage or cup race, "
                                       "so there is nothing to hide.")
    if world.options.reveal_pickups.current_key != spoiler_items.NEVER and spoiler_items.PICKUPS_KEY not in plan:
        adjusted(world, "reveal_pickups", "Reveal Pickups: this seed has no crate, Wumpa Fruit or letter checks, "
                                          "so there is no colour to show.")
    validate(plan)
    filled = [package["display_name"] for package in plan["packages"]
              if track_fill.time_crates(package.get("fill"))]
    armed = [package["display_name"] for package in plan["packages"] if track_fill.package_weapons(package)]
    letter_packages = {p["id"] for p in plan["packages"] if track_origins.has_filled_letters(p)}
    lettered = [t["display_name"] for t in plan["tracks"] if t.get("placed_letters")
                and t.get("package_id") in letter_packages]
    fruit = [p["display_name"] for p in plan["packages"]
             if (p.get("fill") or {}).get("families", {}).get("fruit_crates")]
    if filled or armed or lettered or fruit:
        adjusted(world, "track_fill", " ".join(
            (["Track fill enables Relic Race on " + ", ".join(filled) + "."] if filled else [])
            + (["Track fill adds weapon crates on " + ", ".join(armed) + "."] if armed else [])
            + (["Track fill enables CTR Challenge on " + ", ".join(lettered) + "."] if lettered else [])
            + (["Track fill adds Wumpa crates on " + ", ".join(fruit) + "."] if fruit else [])))
    ranges = [f"{package} {kind} {first}" + (f"-{last}" if last != first else "")
              for package, kind, first, last in track_rulings.omitted_pickups(plan, enabled_only=False)]
    if ranges:
        adjusted(world, "unreviewed_pickups", "Pickups awaiting review and omitted from checks: " + ", ".join(ranges))
    # Hit Character (#133 PR 4d): the encounter block's roster seed, its only
    # draw, and the fallback from the plan's checks. Itemsanity: one weapon
    # type marked early, the legacy draw (item_creation.create_items). Neither
    # draws while its option is off, so other plans are unchanged.
    global_checks = plan.get("global_checks", {})
    world.ctr_hit_character_encounters, world.ctr_hit_character_fallback = None, {}
    if global_checks.get("hit_character"):
        content_global_checks.encounter_block(world, plan)
    if global_checks.get("itemsanity"):
        from .itemsanity import WEAPONS
        early_count = world.random.randint(1, 2)
        weapon = world.random.sample(WEAPONS, early_count)[0]
        world.multiworld.early_items.setdefault(world.player, {})[weapon] = 1
    return plan


def _draw_fitting(world):
    """The plan whose opening fits, or the best of OPENING_REDRAWS draws. Drawn hub
    gate prices that keep falling short give way to the usual Keys."""
    from . import content_opening
    best_state, best_estimate, best_gates = world.random.getstate(), True, True
    plan = draw_plan(world)
    room, need = content_opening.fit(world, plan)
    if room < need:
        for attempt in range(OPENING_REDRAWS):
            state, gates = world.random.getstate(), attempt < hub_gates.PLAN_REDRAWS
            try:
                plan = draw_plan(world, False, gates)
            except OptionError:
                continue
            found, need = content_opening.fit(world, plan)
            # A different layout can score well after a single item but
            # fail the starting minimum before AP gets to place it.
            if ((found > room or found >= need) and not plan.get("fixed_items", {}).get("keys")
                    and content_opening.has_starting_opener(world)):
                reach = content_opening.plan_reach(world, plan)
                if reach.starting_breadth() < sphere0_guard.MIN_STARTING_CHECKS or not reach.room(()):
                    continue
            if found > room:
                room, best_state, best_estimate, best_gates = found, state, False, gates
            if found >= need:
                break
        else:
            world.random.setstate(best_state)
            plan = draw_plan(world, best_estimate, best_gates)
    return plan


def move_bundled_cortex_modes(modes, names):
    """Carry a copy's mode override to the bundled row; an explicit bundled override wins."""
    moved = False
    for name in sorted(set(names) - {"default", destinations.CORTEX_VORTEX}):
        if name in modes:
            moved = moved or destinations.CORTEX_VORTEX not in modes
            modes.setdefault(destinations.CORTEX_VORTEX, modes.pop(name))
    return moved


def drop_duplicate_tracks(world):
    """Keep the first YAML descriptor per track, with bundled Cortex Vortex taking precedence."""
    options = world.options
    raw = list(options.custom_tracks.value)
    if not raw:
        return
    dropped = {}
    packages = resolve_packages(raw, dropped=dropped)
    bundled = bool(options.cortex_vortex_track.value)
    if bundled:
        for index, entry in enumerate(raw):
            descriptor = custom_packages.yaml_track_entry(entry, "custom_tracks")
            if destinations.canonical_track_key(descriptor["content_id"]) == CORTEX_TRACK_KEY:
                dropped[index] = (descriptor, None)
    if not dropped:
        return

    # Check selectors before transfer, including a malformed override that the
    # retained track would never use.
    track_modes(options)
    wanted = options.required_entries.value
    if len(wanted) != len(set(wanted)):
        repeated = [name for name in dict.fromkeys(wanted) if wanted.count(name) > 1]
        error("required_entries lists these selectors more than once: " + ", ".join(map(repr, repeated)))
    survivors = [package for package in packages
                 if not bundled or destinations.canonical_track_key(package["content_id"]) != CORTEX_TRACK_KEY]
    shortcut_knowledge = int(options.shortcut_knowledge.value)
    survivors = [package for package in survivors if not tizi_madness.is_seed_excluded(package, shortcut_knowledge)]
    reserved = {RETAIL[level] for level in retail_selection(options)} | {"default"}
    literal = reserved | {name for package in survivors for name in literal_track_names(package, package)}
    owned = reserved | {name for package in survivors for name in track_names(package, package, literal)}
    bundled_names = set(track_names(cortex_track(standalone=True), None, literal)) if bundled else set()
    targets = {}
    for index in sorted(dropped):
        package, retained = dropped[index]
        target = package_track_id(retained) if retained else CORTEX_TRACK_ID
        for name in track_names(package, package, literal):
            if name not in owned and (target == CORTEX_TRACK_ID or name not in bundled_names):
                targets.setdefault(name, set()).add(target)

    transferred = {name: next(iter(ids)) for name, ids in targets.items() if len(ids) == 1}
    arena_pool, arena_count = crystal_settings(options)
    arena_names = {arena_content.ARENAS[level] for level in arena_pool} if arena_count else set()
    if any(transferred.get(name) == CORTEX_TRACK_ID and name not in arena_names for name in wanted):
        options.cortex_vortex_track.value = CORTEX_OWN_PAD
    options.custom_tracks.value = [entry for i, entry in enumerate(raw) if i not in dropped]
    world.ctr_transferred_track_selectors = transferred
    world.ctr_duplicate_track_count = len(dropped)


def prune_transfers_for_excluded_tracks(world, excluded):
    """Drop selectors carried to a package an eligibility rule later removes."""
    transferred = getattr(world, "ctr_transferred_track_selectors", {})
    if not excluded or not transferred:
        return
    excluded_tracks = {"custom/" + package.removeprefix("package/") for package in excluded}
    names = {name for name, target in transferred.items() if target in excluded_tracks}
    options = world.options
    arena_pool, arena_count = crystal_settings(options)
    arena_names = {arena_content.ARENAS[level] for level in arena_pool} if arena_count else set()
    options.required_entries.value = [name for name in options.required_entries.value
                                      if name not in names or name in arena_names]
    options.track_modes.value = {name: modes for name, modes in options.track_modes.value.items()
                                 if name not in names}
    world.ctr_transferred_track_selectors = {name: target for name, target in transferred.items() if name not in names}


def swap_in_bundled_cortex(world):
    """Replace an exact copy of the bundled Cortex Vortex files when the option is off.

    Other copies can share the registry key and still carry different pickups or files.
    The seed with an exact duplicate behaves as `in_pool`. `in_pool` and not
    `own_pad`, because a listed custom track is never promised a pad either. A copy that
    `required_entries` names keeps that promise: the swap is `own_pad` and the entry leaves the list.
    Runs before a new plan is drawn."""
    o = world.options
    if o.cortex_vortex_track.value:
        return
    packages = resolve_packages(list(o.custom_tracks.value))
    copies = [p for p in packages if cortex_vortex.bundled_copy(p)]
    if not copies:
        return
    twins = [p["id"] for p in copies]
    reserved = set(RETAIL.values()) | set(arena_content.ARENAS.values())
    reserved.update(name for p in packages if p["id"] not in twins for name in literal_track_names(p, p))
    names = {n for p in copies for n in track_names(p, p, reserved)} - reserved
    swapped_ids = {package_track_id(p) for p in copies}
    inherited = {name for name, target in getattr(world, "ctr_transferred_track_selectors", {}).items()
                 if target in swapped_ids}
    kept = [n for n in o.required_entries.value if n not in names and n not in inherited]
    pinned = len(kept) != len(o.required_entries.value)
    o.required_entries.value = kept
    o.custom_tracks.value = [raw for raw in o.custom_tracks.value
                             if custom_packages.yaml_track_entry(raw, "custom_tracks")["id"] not in twins]
    # A track_modes override that names the copy carries over to the bundled track.
    modes = dict(o.track_modes.value)
    moved_modes = move_bundled_cortex_modes(modes, names)
    moved_modes = move_bundled_cortex_modes(modes, inherited - names) or moved_modes
    o.track_modes.value = modes
    o.cortex_vortex_track.value = CORTEX_OWN_PAD if pinned else CORTEX_IN_POOL
    world.ctr_cortex_swap = twins
    world.ctr_cortex_swap_mode = "own_pad" if pinned else "in_pool"
    from .notices import adjusted
    carried = [what for what, moved in (("its Guaranteed Warp Pads entry", pinned), ("its Track Modes entry", moved_modes))
               if moved]
    adjusted(world, "cortex_swap",
             f"Cortex Vortex Track: the downloaded Cortex Vortex ({', '.join(twins)}) was replaced by the "
             f"Cortex Vortex that comes with CTR AP, "
             f"{'on its own pad' if pinned else 'drawn into the pool like any other track'}."
             + (f" {' and '.join(carried)} carried over.".replace(" its ", " Its ", 1) if carried else ""))


@track_rulings.generation
def draw_plan(world, key_estimate=True, drawn_gates=True):
    """One draw of the plan. `key_estimate` lets the first Key's estimate pick the
    layout. It knows no boss rank and no Relic Race first, so a redraw goes without
    it, or it would keep picking layouts of the same shape (generate). A redraw also
    skips the garage draws for more second stages, each a whole simulated playthrough.
    Without `drawn_gates` randomized hub gates ask their usual Keys."""
    o = world.options
    if not hasattr(world, "ctr_requested_exclusions"):
        world.ctr_requested_exclusions = set(o.exclude_locations.value)
    track_origins._set_slot_option(o, "exclude_locations", set(world.ctr_requested_exclusions))
    selected_modes, overrides = track_modes(o)
    with_cortex = bool(o.cortex_vortex_track.value)
    transferred = getattr(world, "ctr_transferred_track_selectors", {})
    cup_spec = content_cups.settings(o)
    arena_pool, arena_count = crystal_settings(o)
    pad_budget.cap_crystals(world, len(arena_pool))
    crystal_range = (arena_count, arena_count)
    # Boss garages (#133 PR 6): the encounter settings, or None with bosses off.
    boss_record = content_bosses.settings(world)
    mode_order = o.race_mode_order.current_key
    placement = o.pad_placement.current_key
    # An explicit death_link_send list rides the envelope (#133 PR 4a). No
    # one-way DeathLink (ruling 2026-09-30): the normal seed's resolution, no draw.
    from . import forced_options
    forced_options.resolve_death_link_off_when_send_conditions_set(world)
    # Character packs (#133 PR 4b): the normal seed's refusal and notes for
    # the character options. They take no draw.
    # The surprises of the Final Challenge leave the roster before any draw, then
    # the team is drawn: `benched` originals are not playable, and `spared`
    # racers have no Hit check.
    hidden = final_challenge.reserve(world, boss_record)
    team = racer_team.draw(world, hidden)
    racer_team.install(world, custom_racers.resolve(o, team), team, hidden)
    customs, team = world.ctr_custom_racers, world.ctr_team
    benched, spared = racer_team.benched_numbers(hidden, team), hidden | set(team)
    # Nobody draws these as a garage boss.
    world.ctr_hidden_racers = ({characters.CHARACTER_ID_TO_NAME[n] for n in spared if n in characters.CHARACTER_ID_TO_NAME}
                               | {row["name"] for row in customs if custom_racers.surprise(row) or row["index"] in team})
    content_bosses.check_pool(o, customs)
    forced_options.raise_if_starting_as_removed_oxide(world)
    forced_options.raise_if_combined_items_impossible(world)
    forced_options.raise_if_slides_without_boost(world)
    forced_options.warn_racer_locked_pads_boolean_normalized(world)
    packages = resolve_packages(list(o.custom_tracks.value))
    # New rooms carry measured turbo metadata for this exact LEV. Persisted
    # rooms keep their descriptor, including the historical missing-field floor.
    from . import country_speedway, toasty_terrace
    for package in packages:
        if package["revision"] == "1.3.0" and (
                (package["content_id"] == "country-speedway" and country_speedway.matches(package))
                or (package["content_id"] == "toasty-terrace" and toasty_terrace.matches(package))):
            package["capabilities"]["super_turbo_pads"] = False
    # Field mapping (ruling of 2026-10-13): the named-block identity is the registry
    # `track_key`. The package descriptor carries it in its existing wire field
    # `content_id` (same string, e.g. "baby-t-park"); the wire name is kept so
    # schema 1 plans and the native registry do not change. Lookups below are
    # therefore by track_key.
    # #306: a package whose track key has a named block uses that block's
    # ids and frozen name; any other package keeps its generic slot ids and is
    # shown under its sanitized, clash-suffixed room title (B+). Room titles
    # are assigned once the seed's tracks are chosen (below), so validate can
    # recompute them from the plan alone.
    # (track record without its modes, package or None, named-block fields).
    pool = [(dict(id=f"retail:{i}", origin="retail", retail_id=i, display_name=RETAIL[i], laps=RETAIL_LAPS),
             None, {}) for i in retail_selection(o)]
    # Cortex Vortex is a candidate only when selected, so a plan without it
    # draws exactly as before (#133 PR 3c).
    if with_cortex:
        pool.append((cortex_track(standalone=True), None, {}))
    for slot, package in enumerate(packages, 1):
        block = destinations.named_track(package["content_id"])
        pool.append((dict(id=package_track_id(package),
                          origin="custom", package_id=package["id"], custom_slot=slot,
                          display_name=package["display_name"], laps=package["laps"]),
                     package, dict(named_block=block.block_index, room_title=block.ap_name) if block else {}))
    package_by_id = {p["id"]: p for p in packages}
    # A name of the 18 original tracks that this seed leaves out has no effect.
    reserved = set(RETAIL.values()) | {name for track, package, _addressing in pool
                                      for name in literal_track_names(track, package)}
    live_modes = {name for track, package, _addressing in pool for name in track_names(track, package, reserved)}
    known = reserved | live_modes
    unknown = sorted(set(overrides) - known - transferred.keys())
    if unknown:
        error(f"track_modes names {', '.join(unknown)}, which is not a track of this seed.")
    candidates = []
    for track, package, addressing in pool:
        placed = "named_block" in addressing and track_origins.uses_placed_letters(package)
        supported = supported_modes(track["origin"], package, placed)
        wanted = next((overrides[name] for name in track_names(track, package, reserved) if name in overrides), None)
        if wanted is None:
            wanted = next((override for name, override in overrides.items()
                           if name not in live_modes and transferred.get(name) == track["id"]
                           and set(override).intersection(supported)),
                          selected_modes)
        modes = [m for m in MODES if m in wanted and m in supported]
        if not modes:
            if package is not None:
                error(f"custom track {package['id']} can run none of the races track_modes gives it "
                      f"({', '.join(wanted)}): Trophy needs arcade, CTR needs arcade and ctr_tokens, Relic needs "
                      "relic and time_trial. Remove it from custom_tracks or give it a race it supports.")
            continue
        # Field order as the Trophy-only profile wrote it, so its wire is unchanged.
        candidates.append(dict(track, modes=modes, capabilities=list(modes), field_size=8, **addressing))
    arena_candidates=[dict(id=f'arena:{lid}', arena_id=lid, display_name=arena_content.ARENAS[lid]) for lid in arena_pool]
    if not arena_count and transferred:
        arena_candidates = [arena for arena in arena_candidates if arena["display_name"] not in transferred]
    # A track named twice (its title and its key) is one pad, not two (A4-83 review).
    required = list(dict.fromkeys(required_ids(o, candidates, arena_candidates, package_by_id, transferred.items())))
    # Tracks the player put on a pad (pad_tracks) are required too.
    pinned = {}
    if o.warp_pad_tracks.value:
        pinned = pad_tracks.resolve(pad_tracks.parse(o.warp_pad_tracks.value),
                                    entry_names(candidates, arena_candidates, package_by_id, transferred.items())[0],
                                    candidates, placement, reserved | live_modes | {destinations.CORTEX_VORTEX, CORTEX_TRACK_KEY}
                                    | set(transferred))
        required += [tid for tid in pinned.values() if tid not in required]
    chosen_arenas=[a for a in arena_candidates if a['id'] in required]
    # The 27 normal pads are one budget (A4-83): over it, the cup and Crystal
    # Challenge counts are shared out as weights. A seed that fits is untouched.
    shared = pad_budget.resolve(world, len(required) - len(chosen_arenas), len(chosen_arenas))
    if shared != (cup_spec["bounds"][0], arena_count):
        cup_spec["bounds"] = (shared[0], shared[0])
        arena_count = shared[1]
        crystal_range = (arena_count, arena_count)
    cup_count = 0
    if cup_spec["bounds"][1]:
        # Whether the cups fit, and their legs (#133 PR 5).
        legs_other, legs_custom = content_cups.leg_pools(candidates, package_by_id, cup_spec["sources"])
        fixed_legs = content_cups.fixed_legs(cup_spec, candidates,
                                             content_cups.gem_order(bool(o.purple_cup_boss_gauntlet.value)))
        pairs = content_cups.feasible_pairs(cup_spec, crystal_range, len(arena_pool), len(chosen_arenas),
                                            len(required) - len(chosen_arenas), legs_other, legs_custom, fixed_legs)
        if not pairs:
            error(f"{cup_spec['bounds'][0]} cups do not fit: crystal_challenge_count {arena_count}, "
                  f"{len(required)} required entries, {len(legs_other)} original and {len(legs_custom)} custom or "
                  f"Cortex Vortex leg tracks, cup_custom_legs {cup_spec['custom_legs'][1]}, and 27 normal pads"
                  + (f", with cup_tracks off and retail_tracks leaving {len(fixed_legs)} of the five Gem Cups "
                     "their original tracks" if fixed_legs is not None else "")
                  + ".")
        cup_count = cup_spec["bounds"][0]
    if len(chosen_arenas)>arena_count:
        error('required_entries names more arenas than crystal_challenge_count.')
    chosen_arenas+=world.random.sample([a for a in arena_candidates if a['id'] not in required],arena_count-len(chosen_arenas))
    chosen = [t for t in candidates if t["id"] in required]
    if len(chosen)+arena_count+cup_count>27:
        error('required_entries' + (', warp_pad_tracks' if pinned else '') + ' and crystal_challenge_count exceed the 27 normal pads.')
    optional = [t for t in candidates if t["id"] not in required]
    drawn = world.random.sample(optional, min(len(optional), 27 - len(chosen) - arena_count - cup_count))
    chosen += content_wumpa.keep_income_track(world, chosen + drawn, drawn, optional, package_by_id)
    chosen += chosen_arenas
    cups, fixed_cups = [], set()
    if cup_count:
        # The first five are the Gem Cups; a sixth cup onward takes a name
        # from the pool (#133 PR 5). They are seated with the other entries.
        cups = content_cups.draw_cups(world, cup_count, legs_other, legs_custom, cup_spec,
                                      bool(o.one_lap_cups.value), fixed_legs, bool(o.purple_cup_boss_gauntlet.value),
                                      content_cups.track_authors(legs_custom, package_by_id))
        fixed_cups = {cup["id"] for cup in cups[:len((fixed_legs or [])[:len(content_cups.GEM_CUPS)])]}
    # Room titles of the seed's custom tracks, also those raced only as cup legs.
    raced = [t for t in chosen if t.get("origin") == "custom"]
    for cup in cups:
        raced += [t for t in cup["legs"] if t.get("origin") == "custom" and t not in raced]
    # A cup leg is its own record: one track on a pad and in a cup still has one title.
    titles = generic_room_titles(sorted({t["custom_slot"]: t for t in raced}.values(),
                                        key=lambda t: t["custom_slot"]), package_by_id)
    for track in raced:
        if "named_block" not in track:
            track["room_title"] = titles[track["custom_slot"]]
    chosen += cups
    # The Purple Gem Cup gauntlet (ruled 2026-10-30): one message for both needs.
    if o.purple_cup_boss_gauntlet.value and not (o.boss_kit_shuffle.value and boss_record is not None
                                                 and any(cup.get("gem_cup") == PURPLE_GEM_CUP for cup in cups)):
        error("purple_cup_boss_gauntlet needs boss_kit_shuffle and at least one Gem Cup in the seed (the Purple "
              "Gem Cup is the first Gem Cup it takes). Turn on boss_kit_shuffle and keep at least one Gem Cup, or "
              "turn off purple_cup_boss_gauntlet.")
    manual = manual_rules(o)
    unlock_mode = int(o.warppad_unlock_requirements.value)
    if unlock_mode and not content_playthrough.effective_custom_weights(world)["Trophy"]:
        error("requirement_weights Trophy must stay above 0: at the start the simulated player only holds Trophies.")
    # Reserve every named physical seat for selected content, then keep the
    # other seats in their shuffled order. A rule never disappears because its
    # seat drew empty, and no content or item is added to fit it.
    if len(manual) > len(chosen):
        error(f"warp_pad_rules names {len(manual)} pads, but only {len(chosen)} "
              "entries are selected; name fewer pads or select more content. "
              "No content or items were added.")
    pinned = {physical: next(item for item in chosen if item["id"] == tid) for physical, tid in pinned.items()}
    if pinned and len(manual.keys() | pinned.keys()) > len(chosen):
        error(f"warp_pad_rules and warp_pad_tracks name {len(manual.keys() | pinned.keys())} pads, but only "
              f"{len(chosen)} entries are selected; name fewer pads or select more content.")
    settings = family_settings(o)
    capability = content_capability.settings(o)
    if capability:
        capability["relic_ranks"] = relic_ranks.CURRENT
    tree = boost_tree.of_record(capability)
    if tree.ranked:
        # Royal Raceway 1.0.0 (driven 2026-11-18): every finished-race check needs
        # two ranks. Candidates only; the record is cut to the chosen tracks below.
        floors = content_capability.finish_floor_tracks([(t, pkg) for t, pkg, _ in pool])
        if floors:
            capability[content_capability.FLOORS_KEY] = floors
        # Green Hill Raceway 2.0.0 (driven 2026-11-18): the finish line needs no rank.
        free = content_capability.finish_free_tracks([(t, pkg) for t, pkg, _ in pool])
        if free:
            capability[content_capability.FREE_KEY] = free
    held = starting_counts(o)
    # Base counts, for the colours Turbo Track's vanilla rule asks (row 10i).
    start_base = content_item_pool.normalize(o.item_pool.value)[0]
    # Items fixed to their check (one generator row 4). Nothing is drawn.
    fixed = content_fixed.settings(o, boss_record, [cup["gem_cup"] for cup in cups if cup.get("gem_cup") is not None])

    def opens_at_start(seat):
        # Hub gate free, and a manual rule or the pad's vanilla requirement met
        # by the real start. Random pads are settled by the free subset below.
        physical, _hub, keys = seat
        rule = (content_requirements.vanilla_rule(physical) if unlock_mode == 0 else manual.get(physical))
        return keys == 0 and rule_met(rule, held, start_base)

    def seat_reach(seat):
        # 2: opens at the start. 1: a vanilla pad a few Trophies behind it.
        if opens_at_start(seat):
            return 2
        rule = content_requirements.vanilla_rule(seat[0]) if unlock_mode == 0 else None
        return int(seat[2] == 0 and rule is not None and rule[0] == "Trophy" and rule[1] <= VANILLA_NEAR_TROPHIES)

    def start_checks(item):
        # Checks a pad's content opens with no items: the first race and its
        # rungs that need no boost rank. Modes in their fixed order are enough
        # to judge a start; the seed's real start is measured in generate_basic.
        if not is_track(item):
            if "gems" in fixed and item.get("gem_cup") is not None:
                return 0
            return 0 if tree.ranked and "cup_index" in item else 1
        if not tree.ranked:
            count = 1 + len(settings.get("podium_rungs", ()))
        else:
            package = package_by_id.get(item.get("package_id"))
            terms = [("trophy", "win")] + [("podium", key) for key in settings.get("podium_rungs", ())]
            count = sum(not content_capability.check_boost(item, kind, award, capability, package, None)
                        for kind, award in terms)
        # A fixed Gem Cup opens nothing, and a drawn mode order can put a race
        # with one check first, so the other open pad may be all the start has.
        return min(count, 1) if "gems" in fixed and mode_order != "fixed" else count

    first_key_floor = content_fixed.FIRST_KEY_CHECKS if unlock_mode == 0 and "keys" in fixed else 0

    def needs_own_gem(physical, item):
        return (unlock_mode == 0 and "gems" in fixed and physical == content_fixed.GEM_PAD
                and item.get("gem_cup") is not None)

    def seat_trophies(physical):
        # Trophies a near pad asks: 0 for a pad that opens with its hub.
        rule = content_requirements.vanilla_rule(physical)
        return rule[1] if rule and rule[0] == "Trophy" else 0

    def start_ranks(item):
        # Boost ranks of the checks start_checks counts, for the first Key.
        if not is_track(item):
            return [] if start_checks(item) == 0 else [0]
        package = package_by_id.get(item.get("package_id"))
        return [content_capability.check_boost(item, kind, award, capability, package, None)
                for kind, award in [("trophy", "win")] + [("podium", key) for key in settings.get("podium_rungs", ())]]

    def banks_fruit(item):
        # The shop opens with `Wumpa Income`, which needs the track's finish rank.
        package = package_by_id.get(item.get("package_id"))
        return (content_wumpa.earns_income(item, package_by_id)
                and not (tree.ranked and content_capability.finish_boost(item, capability, package)))

    def key_room(seated):
        by_physical = {seat[0]: seat for seat in all_seats}
        return content_fixed.first_key_path([(seat_trophies(physical), start_ranks(item), banks_fruit(item))
                                             for physical, item in seated.items() if seat_reach(by_physical[physical])],
                                            first_hub_slots, tree.ranked, tree.cost) is not None

    all_seats = pad_registry()
    # Wumpa Shop slots of N. Sanity Beach that can hold a Trophy.
    first_hub_slots = 0 if int(o.wumpa_shop_progression.value) else int(o.wumpa_shop_slots.value)
    chosen, registry = content_requirements.seat_content(world, chosen, all_seats, placement, manual,
                                                         len(settings.get("podium_rungs", ())),
                                                         seat_reach if unlock_mode == 0 else None, start_checks,
                                                         needs_own_gem, first_key_floor if key_estimate else 0,
                                                         key_room if first_key_floor and key_estimate else None, pinned)
    # Empty pads are valid, but a fresh Adventure must start with at least
    # sphere0_guard.MIN_STARTING_CHECKS open checks (start-check rulings
    # 2026-10-01 and 2026-10-02), or generate_basic refuses the slot. Keep
    # content/counts and every physical gate unchanged and grant no item: only
    # a layout that falls short exchanges a gated occupied seat with an open
    # empty one, until enough open seats hold content. A layout that already
    # has enough takes no draw here, so its seed is unchanged.
    need = min(len(chosen), sphere0_guard.MIN_STARTING_CHECKS)
    while sum(opens_at_start(seat) for seat in registry[:len(chosen)]) < need:
        # A named seat is never exchanged, so its rule stays where it was set.
        gated = [i for i in range(len(chosen))
                 if not opens_at_start(registry[i]) and registry[i][0] not in manual
                 and registry[i][0] not in pinned]
        empty = [i for i in range(len(chosen), len(registry)) if opens_at_start(registry[i])]
        if not gated or not empty:
            if manual:
                error(f"warp_pad_rules leave only "
                      f"{sum(opens_at_start(seat) for seat in registry[:len(chosen)])} "
                      f"of the {need} starting checks a slot needs. Rules are fixed and "
                      "no item is granted; make a named pad free or lower its count.")
            break
        source = world.random.choice(gated)
        destination = world.random.choice(empty)
        registry[source], registry[destination] = registry[destination], registry[source]
    # Per-track check families (#133 PR 3b). Lettersanity modes 1 and 2 draw
    # letters_per_track letters per CTR Challenge here, before the ledger is
    # sized, in pad order; nothing is drawn when Lettersanity is off.
    for track in chosen:
        if "named_block" in track and "ctr" in track["modes"]:
            package = package_by_id[track["package_id"]]
            placed = track_origins.uses_placed_letters(package)
            if placed:
                track["placed_letters"] = True
            if o.track_origin_letters.value:
                code = track_origins.letters_for_package(package, placed=placed)
                if code != track_origins.DEFAULT:
                    track["letters"] = code
    letters = {}
    if settings.get("lettersanity") in (1, 2):
        for index, track in enumerate(chosen):
            if "ctr" in track.get("modes", ()):
                letters[index] = tuple(sorted(LETTERS.index(letter) for letter in
                                              world.random.sample(LETTERS, settings["letters_per_track"])))
    letter_packs = {}
    for index, track in enumerate(chosen):
        if is_track(track):
            for i in letter_layout(track, settings, letters.get(index, ()))[1]:
                name, code = letter_item(track, i)
                letter_packs[name] = code
    # Select timed checks before sizing the ledger. An enabled tier always
    # appears on every eligible race, regardless of item supply.
    # With vanilla requirements and Gems fixed, the Relic Race on the physical
    # five-Gem pad holds no tier check (content_fixed); the item counts stay.
    guarded = next((chosen[i]["id"] for i in range(len(chosen)) if unlock_mode == 0 and "gems" in fixed
                    and registry[i][0] == content_fixed.GEM_PAD and is_track(chosen[i])
                    and "relic" in chosen[i]["modes"]), None)
    eligible = [t["id"] for t in chosen if is_track(t) and "relic" in t["modes"] and t["id"] != guarded]
    tiers = o.relic_time_checks.value
    totals = {tier: len(eligible) if tiers[tier] else 0 for tier in content_item_pool.TIERS}
    supply = content_item_pool.relic_totals(o.item_pool.value)
    # Equivalent selections keep the old wire shape and draw sequence. Older
    # rooms can also carry a random subset of eligible races per tier.
    if any(totals[tier] != min(supply[tier], len(eligible)) for tier in totals):
        settings["relic_time_checks"] = dict(tiers)
    relics = draw_relic_checks(world, eligible, totals)
    if guarded is not None:
        relics[guarded] = set()
    boxes = relic_boxes.configuration(o)
    extreme = bool(boxes and relic_ranks.adverse(boxes["weights"]))
    bonus = {LOCATION_BY_CODE[code] for t in chosen if t["id"] in relics
             for award, _, code, _ in mode_checks(t, "relic", relics[t["id"]])
             if relic_ranks.bonus(t["origin"] == "custom", award, o.logic_difficulty.value, extreme)}
    world.ctr_bonus_relics = bonus
    track_origins._set_slot_option(o, "exclude_locations", world.ctr_requested_exclusions | bonus)
    # Cups (#133 PR 5): the leg tracks' records, and the sweep check switch.
    track_records = {t["id"]: t for t in candidates}
    sweep = bool(o.cup_sweep_checks.value) and bool(cup_count)
    # Every check exists before the item ledger is sized; mode order and the
    # pad requirements only decide which race and gate reaches each one.
    # Item Box Locations (#133 PR 4e): per-track box checks.
    item_boxes = content_item_boxes.settings(o)
    # Hand-placed spots (A3-14): each track's pick from its spot file, on a
    # generator of its own (box_spots.pick), so the world's stream is untouched.
    content_item_boxes.add_spot_sets(item_boxes, candidates, package_by_id, world.multiworld.seed, world.player,
                                     tree.fire, capability.get("logic_difficulty"), boost_on=tree.ranked)
    # Boss garages (#133 PR 6): the four venues (the retail pairs, or the #169
    # tier 1 draw, one draw only with boss_track_shuffle on) and the Final
    # Challenge venue. Nothing is drawn with bosses off.
    boss_venues, boss_final, boss_cups, boss_opponents = ({}, None, {}, None)
    # N. Oxide's Challenge and every race of the Final Challenge (final_challenge.py).
    boss_first, boss_finals = content_bosses.OXIDE_STATION, []
    if boss_record is not None:
        # A custom track is a boss venue only where the plan also races it
        # on a pad or in a cup (#133 PR 6b; native checks its record there).
        raced = ({t["id"] for t in chosen if is_track(t)}
                 | {leg["id"] for cup in chosen if "cup_index" in cup for leg in cup["legs"]})
        boss_custom = [(content_bosses.venue_key(t),
                        content_bosses.custom_venue_points(t, package_by_id.get(t.get("package_id"))))
                       for t in candidates if (t.get("origin") == "cortex_vortex"
                                               or (t.get("origin") == "custom" and t["id"] in raced))
                       and content_bosses.in_track_pool(o, *track_names(t, package_by_id.get(t.get("package_id"))))]
        # Boss opponent shuffle (job J11): with character_home_track the
        # racers are drawn first and race their home tracks; otherwise the
        # venue draw is unchanged and the racers are drawn after it. Nothing
        # is drawn with the switches off.
        # Boss cups (#133 PR 6b): which garages hold a cup, and their legs, come
        # first: a cup garage races any racer and needs no track of its own.
        boss_cups = content_bosses.draw_cups(world, boss_record, boss_custom)
        if content_bosses.home_paired(boss_record):
            boss_venues, boss_racers, boss_final_racer = content_bosses.draw_home_venues(world, boss_record, boss_cups)
        else:
            boss_venues = content_bosses.draw_venues(world, boss_record, boss_custom, boss_cups)
            boss_racers, boss_final_racer = content_bosses.draw_racers(world, boss_record)
        # Boss kit shuffle and N. Oxide's profile (job J11), on the plan's venues.
        boss_opponents = content_bosses.draw_encounters(world, boss_record, boss_venues, boss_racers,
                                                        boss_final_racer, dict(boss_custom), boss_cups)
        # Every custom track, with the boss track pool left to the random picks.
        own = [(t, package_by_id.get(t.get("package_id"))) for t in candidates if t.get("origin") == "custom"]
        boss_first, boss_finals = final_challenge.draw(
            world, boss_record, boss_opponents, [(content_bosses.venue_key(t), track_names(t, p, reserved)) for t, p in own],
            {content_bosses.venue_key(t): content_bosses.custom_venue_points(t, p) for t, p in own}, raced)
        boss_final = boss_finals[0]
    check_count = sum(len(track_checks(t, "entry/" + t["id"], "pad:0", t["modes"], settings, letters.get(index, ()),
                                       package_by_id.get(t.get("package_id")), item_boxes=item_boxes,
                                       relics=relics.get(t["id"])))
                      if is_track(t)
                      else len(content_cups.checks(content_cups.entry(t), "pad:0", track_records, None, None,
                                                   sweep)) if "cup_index" in t
                      else len(arena_content.checks(dict(id="entry/" + t["id"], kind="crystal", arena_id=t["arena_id"],
                                                         target=20, time_limit_ticks=arena_content.TIMERS[t["arena_id"]]),
                                                    "pad:0", bool(o.crystalsanity.value)))
                      for index, t in enumerate(chosen))
    if settings.get("wumpa") == "global" and any(
            wumpa_modes(t, package_by_id.get(t.get("package_id"))) for t in chosen if is_track(t)):
        check_count += 1
    # Cup Leg Victory (#133 PR 5): one per leg track without a Trophy Race pad.
    check_count += len(cup_leg_tracks(chosen))
    # Boss garages (#133 PR 6): one check per encounter.
    if boss_record is not None:
        check_count += len(content_bosses.encounter_rows(boss_record, boss_venues, boss_final))
    # Lap completion (#344): one per track raced on a pad, a cup leg or a boss race.
    laps = bool(o.lap_completion_checks.value)
    venue_names = []
    if boss_record is not None:
        venue_names = [v for g, v in boss_venues.items() if g not in boss_cups] \
            + [leg for g in sorted(boss_cups) for leg in boss_cups[g]] + ([boss_first, boss_final]
                                                  if boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED else [])
    venue_record = lambda name: content_bosses.venue_record(name, RETAIL, cortex_track(),
                                                            {t["id"]: t for t in candidates if t.get("origin") == "custom"})
    sanity_record = sanity.settings(o)
    repeatable_pickups = bool(boss_record is not None
                             and boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED
                             and (sanity_record or settings.get("wumpa") == "per_track"))
    # Ordinary garages, boss cups and the Final Challenge remain repeatable.
    # Remove only the First Challenge's contribution to optional pickups.
    pickup_venues = ([v for g, v in boss_venues.items() if g not in boss_cups]
                     + [leg for g in sorted(boss_cups) for leg in boss_cups[g]]
                     + ([boss_final] if boss_record is not None
                        and boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED else []))
    pad_sanity_tracks = ([t for t in chosen if is_track(t) and any(m in t["modes"] for m in ("trophy", "ctr"))]
                         + [leg for t in chosen if "cup_index" in t for leg in t["legs"]])
    sanity_args = (package_by_id, item_boxes, world.multiworld.seed, world.player,
                   int(o.shortcut_knowledge.value), {t["id"] for t in chosen if is_track(t)}, capability)
    count_laps = lambda names: content_laps.count(chosen, is_track, [venue_record(name)["id"] for name in names])
    count_race_wumpa = lambda names: content_race_routes.count(
        [t for t in chosen if is_track(t)], [leg for t in chosen if "cup_index" in t for leg in t["legs"]],
        [venue_record(name) for name in names], settings,
        lambda t: fruit_track(t, package_by_id.get(t.get("package_id"))),
        lambda t: any(m in t["modes"] for m in wumpa_modes(t, package_by_id.get(t.get("package_id")))))
    # A6-48: a venue whose only allowed route is the Final Challenge gets no
    # lap, Reach 10 Wumpa or pickup checks (content_pickups.FINAL_FEATURE).
    # The feature is carried only when it leaves a check or a sanity row out,
    # so every other room keeps its wire.
    # Lap venues; the plan's track records still list every venue.
    lap_venue_names = venue_names
    final_only_venue = final_lap_left_out = final_wumpa_left_out = False
    if boss_record is not None and boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED:
        without = lambda names: [n for i, n in enumerate(names) if i != names.index(boss_final)] \
            if boss_final in names else names
        rows = lambda names: (None if sanity_record is None else len(sanity.add_tracks_probe(
            sanity_record, pad_sanity_tracks + [venue_record(n) for n in names], *sanity_args)))
        final_lap_left_out = bool(laps) and count_laps(venue_names) != count_laps(without(venue_names))
        final_wumpa_left_out = count_race_wumpa(pickup_venues) != count_race_wumpa(without(pickup_venues))
        final_only_venue = (final_lap_left_out or final_wumpa_left_out
                            or rows(pickup_venues) != rows(without(pickup_venues)))
        if final_only_venue:
            lap_venue_names, pickup_venues = without(venue_names), without(pickup_venues)
    sanity_tracks = pad_sanity_tracks + [venue_record(name) for name in pickup_venues]
    sanity.add_tracks(sanity_record, sanity_tracks, *sanity_args)
    if sanity_record:
        check_count += sum(len(row[kind]) for row in sanity_record["tracks"] for kind in sanity.KINDS)
    if laps:
        check_count += count_laps(lap_venue_names)
    # Reach 10 Wumpa through cup legs and boss races (row 10i): one per track
    # that only those races reach.
    check_count += count_race_wumpa(pickup_venues)
    # Rungs of cup leg tracks without a Trophy Race: no pad, or a pad without
    # one (cup_only_podium_rungs, rulings of 2026-11-02).
    cup_only = bool(o.cup_only_podium_rungs.value)
    check_count += content_race_routes.count_cup_only_rungs(
        [t for t in chosen if is_track(t)], [leg for t in chosen if "cup_index" in t for leg in t["legs"]], settings,
        cup_only)
    # The Wumpa Shop (job J11): five hubs of slots, after every other family.
    shop = content_wumpa.settings(o)
    check_count += content_wumpa.check_count(shop)
    # Itemsanity and Hit Character (#133 PR 4d): global checks, routed from
    # every race that can earn them once the pads are assigned.
    global_checks = content_global_checks.settings(o)
    check_count += content_global_checks.check_count(global_checks, [t for t in chosen if "cup_index" not in t],
                                                     package_by_id,
                                                     [leg for t in chosen if "cup_index" in t for leg in t["legs"]],
                                                     item_boxes, customs, spared)
    # Pool-only packs (#133 PR 4a) take ledger rows like the letter items; they
    # use slots that would otherwise be filler, as on the legacy path.
    # Without a crate, fruit or letter check there is no colour to show.
    pickups = (o.reveal_pickups.current_key if letters or sanity_record
               and any(row[kind] for row in sanity_record["tracks"] for kind in sanity.KINDS) else spoiler_items.NEVER)
    packs = pack_settings(o, pickups)
    selected = {name: 1 for name in letter_packs}
    selected.update(pack_counts(packs))
    # Character unlocks (#133 PR 4b): one ledger row per unlock racer, which
    # needs the starting racer first. A plan with unlocks off keeps its draw
    # at the end, so its seed is unchanged.
    racers = None
    if characters.unlocks_enabled(world):
        world.ctr_starting_character = characters.resolve_starting_character(world)
        racers = dict(starting_character=characters.racer_ids(customs, benched)[world.ctr_starting_character],
                      remove_playable_oxide=characters.oxide_removed(world), requested_locks=0,
                      **({"combined": True} if progressive_capability.combined(world) else {}))
        selected.update(racer_item_counts(racers, capability, customs, benched))
    elif team:
        # The starting racer's class can shorten a stat chain.
        world.ctr_starting_character = characters.resolve_starting_character(world)
    team_classes, team_ranks = racer_team.start_racers(world)
    # Capability packs (#133 PR 4c): the boost and stat chains, as many copies
    # as on the legacy path (progressive_capability.created_item_counts).
    selected.update(content_capability.item_counts(capability, world.ctr_racers, world.ctr_start_ranks,
                                                   progressive_capability.combined(world)))
    if o.progressive_time_crates.value and any(is_track(t) and "relic" in t["modes"] for t in chosen):
        selected[relic_boxes.ITEM] = o.progressive_time_crates.value
    selected.update(dict.fromkeys(custom_racers.rival_items(customs), 1))
    skin_rows = skins.resolve(o, customs)
    selected.update(dict.fromkeys(skins.items(skin_rows), 1))
    # Itemsanity (#133 PR 4d): one row per weapon item.
    selected.update(content_global_checks.item_counts(global_checks))
    # Boss garages (#133 PR 6): the Oxide goal location holds filler only
    # (issue #27, excluded from progression), so the ledger keeps one filler
    # slot for it, as the legacy rung sizer reserves one. The surface items
    # stay out of that slot and of the slots a player's exclude_locations need.
    oxide_filler = (boss_record is not None
                    and boss_record["oxide_goal"] in (content_bosses.GOAL_ANY, content_bosses.GOAL_FINAL))
    # Fixed items hold their checks first, so the ledger sizes what is left. An
    # excluded check that holds one needs no filler.
    base_counts, extra_counts = content_item_pool.normalize(o.item_pool.value)
    pins = content_fixed.placements(fixed, base_counts,
                                    {name: base_counts[name] + extra_counts[name]
                                     - o.start_inventory_from_pool.value.get(name, 0) for name in base_counts})
    # Checks only N. Oxide's Challenge can pay hold filler too (Rulebook,
    # 2026-11-30). They are ordinary filler slots of the ledger, reserved below.
    filler_pins = {}
    if "oxide_1_filler" in fixed:
        elsewhere = ({t["id"] for t in chosen if is_track(t)}
                     | {leg["id"] for t in chosen if "cup_index" in t for leg in t["legs"]}
                     | {content_bosses.track_id_of(v) for g, v in boss_venues.items() if g not in boss_cups}
                     | {content_bosses.track_id_of(leg) for legs in boss_cups.values() for leg in legs})
        first_venue = venue_record(boss_first)
        garage_racers = {(boss_opponents[g][0] if boss_opponents else content_bosses.GARAGES[g][4]) for g in range(4)}
        oxide_racer = boss_opponents[content_bosses.OXIDE_GARAGE][0] if boss_opponents else content_bosses.OXIDE_ID
        filler_pins = content_fixed.filler_pins(
            oxide_racer, garage_racers, bool(global_checks.get("hit_character")) and oxide_racer not in spared,
            lap_location(first_venue) if laps else None, first_venue["id"] in elsewhere, customs)
    held = {**pins, **filler_pins}
    filler_exclusions = set(o.exclude_locations.value) - {LOCATION_BY_CODE[code] for code in held}
    if filler_pins and oxide_filler:
        # The goal check is already one reserved slot; an explicit exclusion of it is no second.
        filler_exclusions.discard(LOCATION_BY_CODE[content_bosses.goal_location(boss_record)])
    if filler_exclusions:
        # Sanity groups expand to every frozen budget slot, including disabled
        # families, unpicked crates and tracks absent from this room. Only the
        # selected pickups consume filler. Keep the earlier families' reserve
        # policy unchanged.
        frozen_sanity = sanity.SANITY_CLASS.name_to_code()
        by_id = {t["id"]: t for t in sanity_tracks}
        selected_sanity = {sanity.code(by_id[row["track_id"]], family, number)
                           for row in (sanity_record or {}).get("tracks", ())
                           for family, kind in enumerate(sanity.KINDS) for number in row[kind]}
        selected_late_checks = {letter_code(chosen[index], slot)
                                for index, slots in letters.items() if "letters" in chosen[index]
                                for slot in slots}
        if global_checks.get("hit_character"):
            selected_late_checks.update(custom_racers.hit_code(row) for row in custom_racers.visible(customs)
                                        if row["index"] not in spared)
            filler_exclusions -= {LOCATION_BY_CODE[custom_racers.racer_hit_code(number, customs)] for number in spared}
        filler_exclusions = {name for name in filler_exclusions
                             if (name not in frozen_sanity or frozen_sanity[name] in selected_sanity)
                             and (not track_origins.late_location(CTR_LOCATION_IDS.get(name))
                                  or CTR_LOCATION_IDS[name] in selected_late_checks)}
        if repeatable_pickups and settings.get("wumpa") == "per_track":
            oxide_track = venue_record(boss_first)
            if not any(track["id"] == oxide_track["id"] for track in sanity_tracks):
                filler_exclusions.discard(LOCATION_BY_CODE[wumpa_location(oxide_track)])
        # A6-48: the final venue's omitted lap and Reach 10 Wumpa need no filler.
        if final_lap_left_out:
            filler_exclusions.discard(LOCATION_BY_CODE[lap_location(venue_record(boss_final))])
        if final_wumpa_left_out:
            filler_exclusions.discard(LOCATION_BY_CODE[wumpa_location(venue_record(boss_final))])

    preview = getattr(world, "ctr_pool_preview", None)
    if preview is not None:
        preview.clear()
        # Excluded locations are only known exactly once the checks are built.
        preview.update(reserved=int(oxide_filler) + len(filler_pins), pending_exclusions=bool(filler_exclusions))

    def resolve_items(chosen):
        return content_item_pool.resolve(
            o.item_pool.value, check_count, starts=o.start_inventory_from_pool.value,
            preview=preview if chosen is selected else None,
            reserved_checks=int(oxide_filler) + len(filler_pins),
            additional=o.start_inventory.value, trap_percentage=o.trap_fill_percentage.value,
            locked=content_fixed.locked_copies(pins), locked_checks=len(pins),
            surface=content_item_pool.SURFACE_NAMES,
            filler_reserve=int(oxide_filler) + len(filler_exclusions) + len(filler_pins),
            plain_reserve=len(filler_pins),
            registered=world.item_name_to_id, automatic_start=getattr(world, "ctr_start_opener", ()),
            **(dict(selected_packs=chosen, pack_codes={**letter_packs, **SPOILER_PACK_CODES, **custom_racers.ITEM_CODES, **skins.ITEM_CODES,
                                                          relic_boxes.ITEM: relic_boxes.CODE})
               if chosen else {}))
    try:
        world.ctr_content_items = resolve_items(selected)
    except OptionError as exc:
        # Spoiler Items (#459): when the reveal items alone overflow the
        # ledger, say so. resolve is pure, so the second call changes nothing.
        reveal = [name for name in SPOILER_PACK_CODES if name in selected]
        # Only a capacity shortage is rephrased; other ledger errors (a bad
        # start count, for example) keep their own message.
        if reveal and "free checks" in str(exc):
            try:
                resolve_items({k: v for k, v in selected.items() if k not in reveal})
            except OptionError:
                raise exc
            source = ("Spoiler Items" if o.spoiler_items.value and pickups != spoiler_items.AFTER_UNLOCK
                      else "Reveal after_unlock")
            error(f"{source} needs more checks for {' and '.join(reveal)}, which add no "
                  f"check of their own. Add checks or turn off {source}.")
        if skin_rows and "free checks" in str(exc):
            try:
                resolve_items({k: v for k, v in selected.items() if k not in skins.ITEM_CODES})
            except OptionError:
                raise exc
            error(f"skin_unlocks lists {len(skin_rows)} skins, which need more checks than this seed has free. "
                  "List fewer skins or add checks.")
        cheaper = boost_tree.cheaper(tree, len(world.ctr_racers)) if tree.wire() else ()
        if cheaper and "free checks" in str(exc):
            raise OptionError(f"{exc} Any of these settings needs fewer checks: "
                              + ", ".join(f"{setting} ({fewer} fewer)" for setting, fewer in cheaper)
                              + ". item_box_count, podium_rungs and lap_completion_checks add checks.") from None
        raise
    if oxide_filler and world.ctr_content_items.filler_count < 1:
        error("the Oxide goal check holds only filler, but the item pool fills every check: "
              f"{check_count} checks for {check_count} selected copies. Lower an item_pool count or extra, or add "
              "content, so one filler slot is left. Your settings were not changed.")
    if world.ctr_content_items.filler_count < int(oxide_filler) + len(filler_pins):
        error("with oxide_1_optional: filler, the checks only N. Oxide's Challenge can pay hold filler, but the item "
              f"pool leaves {world.ctr_content_items.filler_count} filler slots for {int(oxide_filler) + len(filler_pins)} "
              "checks that hold only filler. Lower an item_pool count or extra, or add content. "
              "Your settings were not changed.")
    # adventure_structure: ctr_first (job J11): every track entry whose
    # track has a Trophy Race and a CTR Challenge runs the CTR Challenge first
    # and has no Trophy Race; it takes no mode-order draw (decision 14). Any
    # other entry keeps the classic order (decision 4).
    ctr_first = int(o.adventure_structure.value) == 1
    first_modes = {}
    if ctr_first:
        for index, track in enumerate(chosen):
            if is_track(track) and ctr_first_modes(track["modes"]) is not None:
                first_modes[index] = ctr_first_modes(track["modes"])
    # Mode order (Wayfinder ticket 16): fixed Trophy, CTR, Relic; one order for
    # the whole seed; or one per pad. Only entries with two or more modes take a
    # draw, so a Trophy-only plan draws nothing here.
    multi = [index for index in range(len(chosen))
             if len(chosen[index].get("modes", ())) > 1 and index not in first_modes]
    # With Lettersanity 2 or 3 a CTR Challenge needs letter items, so it is
    # never a pad's first mode when the pad has another (ruling 2026-10-17):
    # a CTR-first start would open no check. A fixed or per-seed order moves
    # it one place back; a per-pad order puts it at a uniformly drawn later
    # place. Seeds without those Lettersanity modes draw exactly as before.
    ctr_last = settings.get("lettersanity") in (2, 3)

    def draw_mode_order():
        seed_order = list(MODES)
        if mode_order == "per_seed" and multi:
            world.random.shuffle(seed_order)
        # A Relic Race with no tier check is not a pad's first mode either: no check
        # proves its win, and a Perfect check is more than a win. The CTR rule wins
        # on a pad with only those two modes, whose later race then counts on its
        # items alone.
        out = {}
        for index in multi:
            modes = list(chosen[index]["modes"])
            if mode_order == "per_pad":
                world.random.shuffle(modes)
            else:
                modes.sort(key=seed_order.index)
            if modes[0] == "relic" and not relics.get(chosen[index]["id"]):
                modes.append(modes.pop(0))
            if ctr_last and modes[0] == "ctr":
                if mode_order == "per_pad":
                    modes.insert(world.random.randint(1, len(modes) - 1), modes.pop(0))
                else:
                    modes[0], modes[1] = modes[1], modes[0]
            out[index] = modes
        out.update(first_modes)
        return out

    excluded_names = set(o.exclude_locations.value)

    def first_key_ranks(index, track, modes):
        # Boost ranks of the checks of a pad's first race that can hold a Trophy or
        # a boost before the first Key. A CTR Token check on a `ctr_first` entry waits
        # for the Trophy win, a letter item's check for its letters, and a stat term
        # or a player's excluded check holds none of them.
        rows = track_checks(track, "entry/" + track["id"], "pad:0", modes, settings, letters.get(index, ()),
                            package_by_id.get(track.get("package_id")), capability, item_boxes,
                            relics.get(track["id"]), ctr_first=index in first_modes)
        win = next((c.get("boost", 0) for c in rows if c["kind"] == "trophy"), 0) if index in first_modes else 0
        gated = settings.get("lettersanity") in (2, 3)
        out = []
        for check in rows:
            rank = check.get("boost", 0)
            if check.get(box_spots.MASK_BOOST_KEY):
                if not o.itemsanity.value and modes[0] in box_spots.MASK_MODES:
                    rank = box_spots.MASK_BOOST_RANK
                elif not rank:
                    continue
            if (not any(r["mode"] == modes[0] for r in check["routes"]) or check.get("stats")
                    or LOCATION_BY_CODE[check["location"]] in excluded_names
                    or (gated and (check["kind"] == "ctr" or check["kind"] == "letter"))):
                continue
            out.append(max(rank, win) if check["kind"] == "ctr" else rank)
        return out

    def first_key_pads(orders):
        # The pads seat_content calls near the start, as first_key_fits reads them.
        out = []
        for index, item in enumerate(chosen):
            if not seat_reach(registry[index]):
                continue
            if not is_track(item):
                out.append((seat_trophies(registry[index][0]), start_ranks(item), False))
                continue
            out.append((seat_trophies(registry[index][0]), first_key_ranks(index, item, orders.get(index, item["modes"])),
                        banks_fruit(item)))
        return out

    def first_key_score(orders):
        # Room for what opens a fixed first Key, then checks open before it.
        near = first_key_pads(orders)
        return (content_fixed.first_key_path(near, first_hub_slots, tree.ranked, tree.cost) is not None,
                sum(not rank for _trophies, ranks, _track in near for rank in ranks))

    # Mode order (Wayfinder ticket 16): fixed Trophy, CTR, Relic; one order for
    # the whole seed; or one per pad. Only entries with two or more modes take a
    # draw, so a Trophy-only plan draws nothing here. A drawn order that leaves a
    # fixed first Key short of checks draws again; the best one stands.
    entry_modes = draw_mode_order()
    if first_key_floor and mode_order != "fixed" and multi:
        best = first_key_score(entry_modes)
        for _ in range(content_requirements.PLACEMENT_REDRAWS):
            if best[0] and best[1] >= first_key_floor:
                break
            orders = draw_mode_order()
            if first_key_score(orders) > best:
                entry_modes, best = orders, first_key_score(orders)
    # The start bootstrap seats this path before the fill, when too few checks stand
    # before the first Key for the fill to find it alone.
    # It pays a Trophy garage, so a garage with another price leaves it to the fill.
    world.ctr_first_key_path = ((content_fixed.first_key_path(first_key_pads(entry_modes), first_hub_slots, tree.ranked, tree.cost) or [])
                                if first_key_floor and hub_gates.garages_vanilla(o)
                                and first_key_score(entry_modes)[1] < first_key_floor else [])
    entries, pads, checks = [], [], []
    requirements = [dict(id="free", predicate=dict(op="always"))]
    requirements += [dict(id=f"keys:{n}", predicate=dict(op="count", item=35010014, count=n)) for n in range(1, 5)]
    gated = hub_gates.on(o)
    for index, (physical, hub, keys) in enumerate(registry):
        pad = dict(id=f"pad:{physical}", hub_id=f"hub:{hub}", kind="normal", entry_id=None,
                   entrance_req=hub_gates.way_in(hub, physical) if gated else f"keys:{keys}" if keys else "free",
                   mode_gates=[], racer_lock=None)
        if index < len(chosen):
            track = chosen[index]
            entry_id = "entry/" + track["id"]
            crystal='arena_id' in track
            cup = "cup_index" in track
            if cup:
                entry = content_cups.entry(track)
                entry_id = entry["id"]
            elif crystal:
                entry=dict(id=entry_id,kind='crystal',arena_id=track['arena_id'],target=20,
                           time_limit_ticks=arena_content.TIMERS[track['arena_id']])
            else:
                modes = entry_modes.get(index, track["modes"])
                entry = dict(id=entry_id, kind='track', track_id=track['id'], modes=modes, merged=False)
            entries.append(entry)
            pad.update(entry_id=entry_id)
            if cup:
                checks.extend(content_cups.checks(entry, pad["id"], track_records, capability, package_by_id, sweep))
            elif crystal:
                checks.extend(arena_content.checks(entry,pad['id'],bool(o.crystalsanity.value)))
            else:
                checks.extend(track_checks(track, entry_id, pad['id'], entry['modes'], settings,
                                           letters.get(index, ()), package_by_id.get(track.get("package_id")),
                                           capability, item_boxes, relics.get(track["id"]),
                                           ctr_first=index in first_modes))
        pads.append(pad)
    standalone = [t for t in chosen if is_track(t)]
    plan_tracks = standalone + cup_only_tracks(standalone, entries, track_records)
    if item_boxes:
        # Only pad tracks carry boxes; an empty set leaves the record as before.
        content_item_boxes.keep_spot_sets(item_boxes, {t["id"] for t in standalone})
        if not item_boxes.get(content_item_boxes.SPOT_KEY):
            item_boxes.pop(content_item_boxes.SPOT_KEY, None)
    checks.extend(content_cups.leg_victories({t["id"]: t for t in plan_tracks}, entries, pads,
                                             {t["id"]: room_title(t) for t in plan_tracks}))
    if settings.get("wumpa") == "global":
        wumpa = global_wumpa_check(global_wumpa_routes(standalone, entries, pads, package_by_id))
        if wumpa:
            checks.append(wumpa)
    gem_ids = [r.item for r in world.ctr_content_items.rows if r.name.endswith(" Gem") and r.base]
    gem_term = (dict(op="distinct", items=gem_ids, count=o.gems_required_goal.value)
                if o.gems_required_goal.value else None)
    # The Wumpa goal (job J11): its arm closes the goal's AND.
    wumpa_goal = content_wumpa.goal_count(o)
    # Boss garages (#133 PR 6): the encounters, their boss race entries,
    # requirements and checks, and the venues raced nowhere else as plan
    # tracks (the trophy mode only, like a track raced only in cups).
    encounters, boss_entries, boss_requirements, boss_checks, boss_hits = [], [], [], [], {}
    near_key = None
    # Pad requirements known before the simulation: a vanilla pad's or the player's own.
    known = (content_requirements.vanilla_requirements({pad_physical(pad): () for pad in pads if pad["entry_id"] is not None},
                                                       {row.name: row for row in world.ctr_content_items.rows}, True)[0]
             if unlock_mode == 0 else {int(row["id"].split(":")[1]): row["predicate"]
                                       for row in manual_requirements(manual, world.ctr_content_items.rows)} if manual else {})
    known = {f"pad:{physical}": rule for physical, rule in known.items()}
    own_garages = boss_record is not None and hub_gates.garages_vanilla(o) != (unlock_mode == 0)
    garage_reqs = {}
    if boss_record is not None:
        content_bosses.resolve_relic_count(world, boss_record, world.ctr_content_items.rows)
        have = {t["id"] for t in plan_tracks}
        # The Final Challenge's second race is a plan track and nothing more.
        for name in venue_names + boss_finals[1:] * (boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED):
            record = venue_record(name)
            if record["id"] not in have:
                have.add(record["id"])
                plan_tracks.append(record)
        open_pads = {pad["id"] for pad in pads if pad["entrance_req"] == "free"}
        # What can hold a garage's items in front of the first Key: a first race on
        # an open pad, not a check behind a Trophy win, letters, stats or a later race.
        by_entry = {e["id"]: e for e in entries}
        first_mode = {pad["id"]: by_entry[pad["entry_id"]].get("modes", (None,))[0] for pad in pads
                      if pad["id"] in open_pads and pad["entry_id"] is not None}

        def holds_before_key(check):
            route = check["routes"][0]
            return (route["own_pad_id"] in open_pads and first_mode.get(route["own_pad_id"]) in (None, route["mode"])
                    and check["location"] not in held and not check.get("stats")
                    and LOCATION_BY_CODE[check["location"]] not in excluded_names
                    and not (settings.get("lettersanity") in (2, 3) and check["kind"] in ("ctr", "letter")))

        open_entries = {pad["entry_id"] for pad in pads if pad["id"] in open_pads}
        banks = any(banks_fruit(t) for t in standalone if "entry/" + t["id"] in open_entries)
        near_key = sum(map(holds_before_key, checks)) + (first_hub_slots if shop and banks else 0)
        own = hub_gates.stream(world, "garages")
        try:
            garage_reqs = content_fixed.draw_garages(world.random, boss_record, world.ctr_content_items.rows,
                                                     unlock_mode == 0, pins, pads, near_key)
        except OptionError:
            if not own_garages:
                raise
        if own_garages:
            # The draw above keeps the seed's other draws where they were.
            garage_reqs = content_fixed.draw_garages(own, boss_record, world.ctr_content_items.rows,
                                                     unlock_mode != 0, pins, pads, near_key, known)
        encounters, boss_entries, boss_requirements, boss_checks = content_bosses.build(
            boss_record, boss_venues, boss_final, world.ctr_content_items.rows, gem_term, capability,
            {t["id"]: t for t in plan_tracks}, garage_reqs, boss_cups, boss_opponents,
            "vanilla" if hub_gates.garages_vanilla(o) else "randomized", package_by_id, bool(world.options.one_lap_cups.value),
            boss_first)
        boss_hits = content_bosses.hit_routes(dict(entries=boss_entries, encounters=encounters, bosses=boss_record))
    checks.extend(content_global_checks.checks(global_checks, plan_tracks, entries, pads, package_by_id, boss_hits,
                                               item_boxes, customs, spared))
    checks.extend(boss_checks)
    # Cup leg and boss race routes of the per-track checks (row 10i).
    checks.extend(content_race_routes.extend(
        checks, {t["id"]: t for t in plan_tracks}, entries + boss_entries, pads, encounters, settings,
        lambda t: fruit_track(t, package_by_id.get(t.get("package_id"))), wumpa_location,
        {t["id"]: room_title(t) for t in plan_tracks},
        (lambda t, key: cup_rung_check(t, key, package_by_id.get(t.get("package_id")), capability))
        if cup_only else None))
    if laps:
        checks.extend(content_laps.checks({t["id"]: t for t in plan_tracks}, entries + boss_entries, pads, encounters,
                                          {t["id"]: room_title(t) for t in plan_tracks}, lap_location))
    checks.extend(sanity.checks(sanity_record, plan_tracks, entries + boss_entries, pads, encounters, capability, package_by_id))
    checks = content_pickups.omit_unrepeatable(checks)
    if final_only_venue:
        checks = content_pickups.omit_final_only(checks, repeatable_pickups)
    # Wumpa Shop slots (job J11), last, each with its drawn price.
    checks.extend(content_wumpa.checks(shop, content_wumpa.draw_prices(world, shop) if shop else {}))
    for boss in range(5):
        gate = content_bosses.garage_gate(boss, any(e["pad_id"] == f"garage:{boss}" for e in encounters), gated)
        pads.append(dict(id=f"garage:{boss}", hub_id=f"hub:{26 + boss if boss < 4 else 25}",
                         kind="garage", entry_id=None, entrance_req=gate, mode_gates=[], racer_lock=None))
    assert len(checks) == check_count
    # Archipelago fills an excluded check from filler alone. The names that are
    # checks of this seed count; the ledger's reserve above is an upper bound.
    goal_check = content_bosses.goal_location(boss_record) if oxide_filler else None
    paid_exclusions = excluded_names & {LOCATION_BY_CODE[c["location"]] for c in checks
                                        if c["location"] != goal_check and c["location"] not in held}
    excluded = len(paid_exclusions)
    if preview is not None:
        preview["reserved"] += excluded
        preview["pending_exclusions"] = False
    if excluded + oxide_filler + len(filler_pins) > world.ctr_content_items.filler_count:
        automatic = len(paid_exclusions - world.ctr_requested_exclusions)
        reason = "exclude_locations names"
        advice = "Lower an item_pool count or exclude fewer checks."
        if automatic:
            reason = "Relic rules and exclude_locations exclude" if automatic < excluded else "Relic rules exclude"
            advice = f"Automatic timed Relic exclusions total {automatic}. Lower an item_pool count."
            if extreme:
                advice += " The time crate penalties rule out timed progression. Reduce penalties in relic_box_weights."
        error(f"{reason} {excluded} checks of this seed and the item pool leaves "
              f"{world.ctr_content_items.filler_count} filler slots"
              + (", one of them for the Oxide goal check" if oxide_filler else "")
              + (f" and {len(filler_pins)} for checks only N. Oxide's Challenge can pay" if filler_pins else "")
              + ". An excluded check holds only filler. " + advice)
    # The Wumpa Shop's `excluded` needs a non-progression copy per slot, beside the
    # filler the other excluded checks hold.
    content_wumpa.check_supply(shop, world.ctr_content_items.wire(), oxide_filler + len(filler_pins) + len(
        set(o.exclude_locations.value) & {LOCATION_BY_CODE[c["location"]] for c in checks
                                          if c["location"] != goal_check and c["location"] not in held
                                          and c["kind"] != content_wumpa.KIND}))
    if manual:
        requirements += manual_requirements(manual, world.ctr_content_items.rows)
        world._ctr_pad_rules = {key: manual[lid] for lid, key in PAD_KEY_BY_LEVEL_ID.items()
                                if lid in manual}
    # Pad requirements (one generator row 3), once every check, the garages and
    # the ledger exist: the reference placement needs them all.
    by_name = {row.name: row for row in world.ctr_content_items.rows}
    pad_modes = {pad_physical(pad): next(e for e in entries if e["id"] == pad["entry_id"]).get("modes", ())
                 for pad in pads if pad["entry_id"] is not None}
    density_off = not o.two_stage_density.value
    prices, garages_fit = {}, None
    if gated:
        prices = dict(hub_gates.USUAL)
        rewards = {**{content_fixed.GEM_CHECK + content_cups.gem_colour(pad["entry_id"]): pad["id"] for pad in pads
                      if pad["entry_id"] is not None and content_cups.gem_colour(pad["entry_id"]) is not None},
                   **{code: f"garage:{g}" for g, code in enumerate(content_bosses.BOSS_CODES[:4])}}
        rewards = {rewards[code]: content_item_pool.ITEMS[name] for code, name in pins.items()
                   if name != content_fixed.FILLER and code in rewards}
        supply = {row.item: row.remaining + row.start_from_pool + row.start_additional for row in by_name.values()}
        spots = Counter(check["routes"][0]["own_pad_id"] for check in checks
                        if hub_gates.opens_free(check, pad_modes, settings)
                        and check["location"] not in held and LOCATION_BY_CODE[check["location"]] not in excluded_names)

        def garages_fit(garages, prices):
            return hub_gates.payable(prices, pads, garages, known, spots, supply, rewards)

        if drawn_gates:
            prices = hub_gates.draw(hub_gates.stream(world, "hub-gates"), world.ctr_content_items.rows,
                                    o.hub_gate_requirement_level.current_key, lambda drawn: garages_fit(garage_reqs, drawn))
        requirements += [dict(id=rid, predicate=node) for rid, node in hub_gates.ways(prices).items()]
    if unlock_mode == 0:
        stage1, stage2 = content_requirements.vanilla_requirements(pad_modes, by_name, density_off)
    else:
        stage1, stage2 = draw_pad_requirements(world, pads, pad_modes, entries + boss_entries, checks, encounters,
                                               boss_requirements, manual, by_name, unlock_mode, density_off,
                                               oxide_filler and goal_check, held, boss_record, near_key,
                                               content_fixed.GARAGE_REDRAWS if key_estimate and not own_garages else 0,
                                               prices, garages_fit)
    requirements += [dict(id=f"{content_requirements.STAGE1_PREFIX}{physical}", predicate=stage1[physical])
                     for physical in sorted(stage1)]
    gate_for = {physical: "free" if rule is None else f"manual:{physical}" for physical, rule in manual.items()}
    gate_for.update({physical: f"{content_requirements.STAGE1_PREFIX}{physical}" for physical in stage1})
    for pad in pads:
        if pad["entry_id"] is not None:
            physical = pad_physical(pad)
            pad["mode_gates"] = pad_gates(next(e for e in entries if e["id"] == pad["entry_id"]),
                                          gate_for.get(physical, "free"), physical in stage2, physical)
    requirements += [dict(id=f"{STAGE2_PREFIX}{physical}", predicate=stage2[physical]) for physical in sorted(stage2)]
    if o.gems_required_goal.value > len(gem_ids):
        error("Gem goal exceeds the selected distinct base Gem colours.")
    requirements += boss_requirements
    entries += boss_entries
    relic_tracks = {entry["track_id"] for entry in entries
                    if entry["kind"] == "track" and "relic" in entry["modes"]}
    for package in packages:
        fill = package.get("fill")
        if not track_fill.time_crates(fill) or package_track_id(package) in relic_tracks:
            continue
        # Other families can serve Trophy and CTR Challenge without Relic Race.
        if not any(fill["families"][name] for name in ("weapon_crates", "letters", "fruit_crates")):
            del package["fill"], package["relic_targets"]
            package["capabilities"]["relic"] = False
    pad_record = dict(mode=content_requirements.MODES[unlock_mode])
    team_record = racer_team.record(team, racer_team.draw_openers(world, team, hidden, customs, entries),
                                    team_classes, team_ranks)
    plan = dict(version=1, packages=[p for p in packages if any(t.get("package_id") == p["id"] for t in plan_tracks)],
                tracks=plan_tracks, entries=entries, pads=pads, encounters=encounters, requirements=requirements,
                checks=checks, items=world.ctr_content_items.wire(),
                goal=plan_goal(boss_record, gem_term, wumpa_goal),
                required_features=required_features(requirements,entries,checks,settings,packs,racers,capability,
                                                    global_checks,item_boxes,boss_record,
                                                    world.ctr_content_items.wire()["rows"], pad_record, fixed, guarded,
                                                    ctr_first, shop, bool(wumpa_goal), True, sanity_record,
                                                    repeatable_pickups=repeatable_pickups, tracks=plan_tracks,
                                                    customs=customs, team=team_record),
                pad_requirements=pad_record, pad_client=pad_client(o))
    if gated:
        plan[hub_gates.KEY] = prices
    if own_garages:
        plan[hub_gates.GARAGE_KEY] = o.garage_requirements.current_key
    if ctr_first:
        plan["adventure_structure"] = CTR_FIRST
    if o.hidden_mode.value:
        places = hidden_mode.places(placement, [(seat[0], item) for seat, item in zip(registry, chosen)], pinned,
                                    fixed_cups, boss_record)
        if places:
            plan[hidden_mode.KEY] = places
    own_reveal = spoiler_items.record(o)
    if own_reveal:
        plan[spoiler_items.KEY] = own_reveal
    if pickups != spoiler_items.NEVER:
        plan[spoiler_items.PICKUPS_KEY] = pickups
    if fixed:
        plan["fixed_items"] = fixed
    if settings:
        plan["track_checks"] = settings
    if packs:
        plan["item_packs"] = packs
    if capability:
        chosen = {t["id"] for t in plan_tracks}
        marked = {key: [tid for tid in capability.get(key, ()) if tid in chosen]
                  for key in (content_capability.FLOORS_KEY, content_capability.FREE_KEY)}
        capability = {k: v for k, v in capability.items() if k not in marked}
        capability.update({key: kept for key, kept in marked.items() if kept})
        plan["capability"] = capability
    if global_checks:
        plan["global_checks"] = global_checks
        if tizi_madness.MaskGates({**plan, "bosses": boss_record}):
            plan["required_features"].append(tizi_madness.FEATURE)
    if final_only_venue:
        plan["required_features"].append(content_pickups.FINAL_FEATURE)
    if item_boxes:
        plan["item_boxes"] = item_boxes
    if plan["packages"] or item_boxes:
        plan["room_compatibility"] = 1
    if sanity_record:
        plan["sanity"] = sanity_record
    if boss_record is not None:
        plan["bosses"] = boss_record
    if shop:
        plan["wumpa_shop"] = shop
    sources = track_rulings.wire_sources(plan)
    if sources:
        plan["track_ruling_sources"] = sources
        plan["required_features"].append(track_rulings.FEATURE)
    if any("fill" in package for package in plan["packages"]):
        plan["required_features"].append(track_fill.FEATURE)
    world.ctr_racer_locks, world.ctr_racer_lock_counts = {}, {"requested": 0, "eligible": 0}
    if customs:
        plan["custom_racers"] = customs
    if skin_rows:
        plan[skins.KEY] = skin_rows
    if o.allow_chaos.value:
        plan["allow_chaos"] = True
    if team_record:
        plan[racer_team.KEY] = team_record
        racer_team.check_targets(plan)
    if fixed:
        # The checks reserved above are the ones the finished plan names.
        if filler_pins != content_fixed.plan_filler_pins(plan):
            error("the checks only N. Oxide's Challenge can pay disagree with the finished plan "
                  f"({sorted(filler_pins)} against {sorted(content_fixed.plan_filler_pins(plan))}). "
                  "Please report this seed.")
    if racers:
        # Racer locks (#133 PR 4b) go on pads that do not open at the start,
        # once the layout and the ledger are final.
        racers["requested_locks"] = characters.requested_lock_count(world, len(lock_eligible(plan)))
        plan["racers"] = racers
        draw_racer_locks(world, plan, racers)
        world.ctr_racer_locks = plan_racer_locks(plan)
    world.ctr_content_plan = plan
    # Item links (#133 PR 4f): Main.py has already formed the groups.
    content_item_pool.check_item_links(world)
    # Actual native 0.6.7 protocol/handshake validation is a release gate. This
    # room barrier already prevents the rc1 client's default 0.6.4 admission.
    world.required_client_version = (0, 6, 7)
    world.ctr_content_original_starts = copy.deepcopy(o.start_inventory_from_pool.value)
    if racers is None and not team:
        world.ctr_starting_character = characters.resolve_starting_character(world)
    return plan


def plan_goal(record, gem_term, wumpa=0):
    """The plan's goal: the Oxide, Boss and Gem arms (content_bosses.goal),
    and the Wumpa arm last (job J11). One arm is written alone."""
    terms = []
    if record is not None or gem_term is not None:
        try:
            base = content_bosses.goal(record, gem_term)
        except OptionError:
            if not wumpa:
                raise
            base = None
        if base is not None:
            terms = list(base["terms"]) if base.get("op") == "all" and record is not None else [base]
    if wumpa:
        terms.append(content_wumpa.goal_term(wumpa))
    if not terms:
        error("no goal: set gems_required_goal, an Oxide or Boss goal, or goal_wumpa.")
    return terms[0] if len(terms) == 1 else dict(op="all", terms=terms)


def pad_physical(pad):
    return int(pad["id"].split(":")[1])


def hint_text(plan):
    """{location code: "the <pad> pad"} of the checks on a pad that holds other
    content than it does in the original game: the entrance text of a hint.
    Pads Hidden Mode keeps secret are left out."""
    entries = {e["id"]: e for e in plan["entries"]}
    tracks = {t["id"]: t for t in plan["tracks"]}
    label, secret = {}, hidden_mode.hidden_pads(plan)
    for pad in plan["pads"]:
        entry = entries.get(pad["entry_id"])
        if pad["kind"] != "normal" or entry is None:
            continue
        item = tracks.get(entry.get("track_id"), entry)
        if entry["kind"] == content_cups.KIND:
            colour = content_cups.gem_colour(entry["id"])
            item = dict(cup_index=0, gem_cup=colour) if colour is not None else dict(cup_index=0)
        if content_requirements.home_pad(item) != pad_physical(pad) and pad_physical(pad) not in secret:
            label[pad["id"]] = f"the {content_requirements.KEY_BY_PHYSICAL[pad_physical(pad)]} pad"
    out = {}
    for check in plan["checks"]:
        # A check's cup leg and boss race routes (row 10i) do not move its
        # hint off its own pad.
        routes = [r for r in check["routes"] if not content_race_routes.is_race_route(r)] or check["routes"]
        own = {route["own_pad_id"] for route in routes}
        if len(own) == 1 and next(iter(own)) in label:
            out[check["location"]] = label[next(iter(own))]
    return out


def pad_gates(entry, first, two_stages, physical):
    """A pad's mode gates from its entry and stage-1 requirement id."""
    if entry["kind"] == content_cups.KIND:
        return content_cups.mode_gates(first)
    if entry["kind"] == "crystal":
        return [dict(mode="crystal", stage=1, requirement_id=first)]
    return mode_gates(entry["modes"], first, "two" if two_stages else "single", physical)


def draw_pad_requirements(world, pads, pad_modes, entries, checks, encounters, boss_requirements, manual, by_name,
                          mode, density_off, goal_check, pins, boss_record, near_key=None,
                          garage_redraws=content_fixed.GARAGE_REDRAWS, prices=None, garages_fit=None):
    """({physical: stage 1 predicate}, {physical: stage 2 predicate}) of the two
    random modes, from the simulated playthrough over the reference placement
    (content_requirements). A manual pad keeps its rule at stage 1; a pad whose
    two stages came out equal has no second stage. `prices` are the drawn hub gates,
    and `garages_fit(garages, prices)` proves them around redrawn garages."""
    skip = set(world.options.exclude_locations.value)
    skip = {code for code in LOCATION_BY_CODE if LOCATION_BY_CODE[code] in skip} | ({goal_check} if goal_check else set())
    relics = {name: by_name[name].requirement_ceiling for name in warp_pad_rules.RELICS}
    multi = sum(len(modes) > 1 for modes in pad_modes.values())

    def simulate():
        stands = content_requirements.stand_ins(world, checks, entries, pads, pad_modes,
                                                world.ctr_content_items.rows, skip, pins, prices)
        view = content_requirements.ReferenceWorld(world, pads, pad_modes, checks, encounters,
                                                   {row["id"]: row["predicate"] for row in boss_requirements},
                                                   stands, relics, ITEM_BY_CODE, frozenset(pins), prices)
        return content_requirements.draw(view, mode, density_off)

    drawn = simulate()
    # A fixed Key behind a garage the simulated player cannot open leaves every
    # later pad without a second stage. Such a roll draws the garages again; the
    # roll with the most second stages stands.
    if "Key" in pins.values() and not density_off:
        garages = [row for row in boss_requirements if row["id"].startswith("boss:")]
        seconds = lambda result: sum(pair[1] is not None for pair in result.values())
        best, kept = drawn, [row["predicate"] for row in garages]
        for _ in range(garage_redraws if seconds(drawn) < multi else 0):
            rolled = content_fixed.draw_garages(world.random, boss_record, world.ctr_content_items.rows, False, pins,
                                                pads, near_key)
            if prices and prices != hub_gates.USUAL and not garages_fit(rolled, prices):
                continue
            for row, predicate in zip(garages, rolled.values()):
                row["predicate"] = predicate
            drawn = simulate()
            if seconds(drawn) > seconds(best):
                best, kept = drawn, [row["predicate"] for row in garages]
            if seconds(best) >= multi:
                break
        for row, predicate in zip(garages, kept):
            row["predicate"] = predicate
        drawn = best
    stage1, stage2 = {}, {}
    for title, (first, second) in drawn.items():
        physical = next(lid for lid, key in PAD_KEY_BY_LEVEL_ID.items() if key == title)
        if physical in manual:
            first = manual[physical]
        elif first:
            stage1[physical] = content_requirements.rule_predicate(first, by_name)
        if second and second != first and len(pad_modes[physical]) > 1:
            stage2[physical] = content_requirements.rule_predicate(second, by_name)
    return stage1, stage2


def is_track(item):
    """A drawn standalone track, not a crystal arena or a cup (#133 PR 5)."""
    return "arena_id" not in item and "cup_index" not in item


def cup_leg_tracks(chosen):
    """Ids of the leg tracks of the drawn cups that hold no standalone Trophy
    Race, each once: the tracks that take a Cup Leg Victory check."""
    trophy = {t["id"] for t in chosen if is_track(t) and "trophy" in t["modes"]}
    return {leg["id"] for cup in chosen if "cup_index" in cup for leg in cup["legs"]} - trophy


def cup_only_tracks(standalone, entries, records):
    """Track records of cup legs whose track holds no standalone pad (#133 PR
    5), in order of first leg. Their modes are `trophy` only: a cup leg is a
    Trophy-style race, and no mode-owned check exists for them."""
    have = {t["id"] for t in standalone}
    out = []
    for entry in entries:
        for leg in entry["legs"] if entry["kind"] == content_cups.KIND else ():
            if leg["track_id"] not in have:
                have.add(leg["track_id"])
                out.append(dict(records[leg["track_id"]], modes=["trophy"], capabilities=["trophy"]))
    return out


def global_wumpa_routes(tracks, entries, pads, packages):
    """[(entry id, pad id, mode)] of every Trophy Race and CTR Challenge that
    can reach ten fruit, for `wumpa: global`."""
    by_track = {track["id"]: track for track in tracks if "arena_id" not in track}
    pad_of = {pad["entry_id"]: pad["id"] for pad in pads if pad["entry_id"] is not None}
    out = []
    for entry in entries:
        if entry["kind"] != "track" or entry["track_id"] not in by_track or entry["id"] not in pad_of:
            continue
        track = by_track[entry["track_id"]]
        out.extend((entry["id"], pad_of[entry["id"]], mode)
                   for mode in wumpa_modes(track, packages.get(track.get("package_id"))) if mode in entry["modes"])
    return out


def generic_room_titles(tracks, packages, *, carried_aliases=False):
    """{custom_slot: room title} for the generic-slot (B+) tracks among `tracks`.

    Only the seed's own tracks take part, in slot order, so a title clashes
    only with names in the same room: retail stems, every named block and an
    earlier generic track (custom_track_titles.seed_titles). A track with no
    usable title keeps its generic name."""
    rows = []
    for track in tracks:
        package = packages[track["package_id"]]
        key = package["content_id"]
        if destinations.named_track(key) is None or (
                carried_aliases and "named_block" not in track and key in destinations.TRACK_KEY_ALIASES):
            rows.append((track["custom_slot"], package))
    titles = seed_titles([(slot, p["display_name"], p["author"], p["content_id"]) for slot, p in rows])
    return {slot: titles.get(slot, f"Custom Track {slot}") for slot, _ in rows}


def predicate_term(world, node):
    """A plan predicate as a logic term: one definition for the access rule and
    the `win_logic` export (one generator row 6, Contract 7m)."""
    player = world.player
    if node["op"] == "always":
        return logic_terms.TRUE
    if node["op"] == "count":
        return logic_terms.Has(ITEM_BY_CODE[node["item"]], node["count"], player)
    if node["op"] == "sum":
        return logic_terms.ItemSum([ITEM_BY_CODE[code] for code in node["items"]], node["count"], player)
    if node["op"] == "distinct":
        return logic_terms.Distinct([ITEM_BY_CODE[code] for code in node["items"]], node["count"], player)
    if node["op"] == "checked":
        # Encounters the player personally won (#133 PR 6): their companion
        # events, never the location's checked state (content_bosses.EVENTS).
        events = [content_bosses.EVENTS[code] for code in node["locations"]]
        if sorted(node["locations"]) == sorted(content_bosses.BOSS_CODES):
            return logic_terms.BossWins(events, node["count"], player)
        return logic_terms.Local(lambda state, events=tuple(events), count=node["count"]:
                                 sum(state.has(name, player) for name in events) >= count, "a single encounter")
    if node["op"] == content_wumpa.GOAL_OP:
        # The Wumpa goal arm (job J11): fruit can be banked; the amount is time.
        return logic_terms.Local(lambda state: state.has(content_wumpa.INCOME, player), "the Wumpa goal arm")
    if node["op"] in ("all", "any"):
        terms = [predicate_term(world, term) for term in node["terms"]]
        if node["op"] == "all":
            return logic_terms.all_of(*terms) if terms else logic_terms.TRUE
        return (terms[0] if len(terms) == 1 else logic_terms.Or(*terms)) if terms else logic_terms.FALSE
    error("unsupported predicate in experimental content plan.")


def predicate(world, node):
    return predicate_term(world, node).compile()


@track_rulings.regions
def create_regions(world):
    mw, player, plan = world.multiworld, world.player, world.ctr_content_plan
    menu = Region("Menu", player, mw)
    mw.regions.append(menu)
    req = {r["id"]: r["predicate"] for r in plan["requirements"]}
    pad_by_id = {pad["id"]: pad for pad in plan["pads"]}
    # Lettersanity items a check needs on top of its route (#133 PR 3b).
    letters_needed = letter_requirements(plan)
    from .progressive_capability import gate_satisfied

    # With Itemsanity on (#133 PR 4d), the legacy weapon alternatives to a
    # first-boost floor (content_capability.weapon_arm).
    weapons = bool(plan.get("global_checks", {}).get("itemsanity"))
    track_by_id = {t["id"]: t for t in plan["tracks"]}
    package_by_id = {p["id"]: p for p in plan["packages"]}
    from .itemsanity import USEFUL_WEAPON_FAMILIES, family_count
    # A4-96: what races Tizi Madness needs the Mask with Itemsanity on.
    mask_gates = tizi_madness.MaskGates(plan)

    def with_mask(term, route):
        return tizi_madness.with_mask(world, mask_gates, term, route)

    from .progressive_capability import STAT_CHAINS

    def with_boost(term, check):
        """A check's boost rank (#133 PR 4c), and an Item Box check's stat
        term (#133 PR 4e, one copy of each stat chain), bound to its pad's racer
        lock: one racer must meet both, as the legacy box gate reads it."""
        need = check.get("boost", 0)
        profile = relic_ranks.profile(check) if check.get("stats") else 0
        stat_mins = dict(zip(STAT_CHAINS, relic_ranks.MINIMA[profile])) if profile else None
        if not need and not stat_mins:
            return term
        lock = pad_by_id[check["routes"][0]["own_pad_id"]]["racer_lock"]
        racer = characters.racer_name(plan, lock) if lock is not None else None
        track = track_by_id.get(check["owner"])
        arm = (content_capability.weapon_arm(track, check["kind"], check["routes"][0]["award"], plan["capability"],
                                             package_by_id.get(track.get("package_id")))
               if weapons and track is not None and need == 1 else None)
        gate = (logic_terms.Cap(world, need, racer) if not stat_mins else logic_terms.StatCap(world, need, racer, profile)
                if world.options.pad_approach_hints.value else logic_terms.SerializedRule(
            # A3-37b: the option-off runtime callable stays exactly as it was;
            # StatCap supplies the equivalent wire term.
            lambda state, need=need, racer=racer, stat_mins=stat_mins: gate_satisfied(
                world, state, player, boost_min=need, stat_mins=stat_mins, required_character=racer),
            logic_terms.StatCap(world, need, racer, profile)))
        if arm is not None:
            gate = logic_terms.Or(gate, logic_terms.Families(USEFUL_WEAPON_FAMILIES, arm[1], player)
                                  if arm[0] == "families" else logic_terms.HasAny(arm[1], player))
        return gate if term is None else logic_terms.And(term, gate)

    def toasty_boost_gate(check, route, racer):
        fire = logic_terms.Cap(world, check["boost"], racer) if check.get("boost") else logic_terms.FALSE
        if route["mode"] not in box_spots.MASK_MODES:
            return fire
        rank2 = logic_terms.Cap(world, box_spots.MASK_BOOST_RANK, racer)
        return logic_terms.any_of(fire, logic_terms.all_of(rank2, tizi_madness.mask_term(world)) if weapons else rank2)

    def first_race(pad):
        """Codes of the checks that prove the pad's first race was won, those
        of its first mode. Empty when the mode holds no check of its own (a
        Relic Race with no tier check): then only the items count, as on
        native. Empty too on a pad with one race, and on a plan from before
        `pad_requirements_v1`."""
        modes = [g["mode"] for g in pad["mode_gates"]]
        if len(modes) < 2 or "pad_requirements" not in plan:
            return ()
        return first_race_checks(by_pad.get(pad["id"], ()), modes[0])

    def stage_term(route):
        """The term of a route's later race, or None for a pad's first race. A
        later race counts only once the pad's first race is won, on every pad
        (ruled 2026-10-30), and a stage-2 mode also needs its requirement."""
        pad = pad_by_id[route["own_pad_id"]]
        gates = pad["mode_gates"]
        if not gates or gates[0]["mode"] == route["mode"]:
            return None
        rid = next((g["requirement_id"] for g in gates if g["mode"] == route["mode"] and g["stage"] == 2), None)
        terms = [predicate_term(world, req[rid])] if rid is not None else []
        won = [logic_terms.Reached(placed, code, pad["id"]) for code in first_race(pad)]
        if won:
            terms.append(won[0] if len(won) == 1 else logic_terms.Or(*won))
        return logic_terms.all_of(*terms) if terms else None

    def stage_gate(route):
        term = stage_term(route)
        return None if term is None else term.compile()

    def route_gate(route):
        """stage_gate and, on a cup route that races Tizi Madness, the Mask."""
        term = with_mask(stage_term(route), route)
        return None if term is None else term.compile()

    def with_letters(term, check):
        names = letters_needed.get(check["location"])
        if not names:
            return term
        letters = logic_terms.HasEach(names, player, "has_all")
        return letters if term is None else logic_terms.And(term, letters)

    # Boss garages (#133 PR 6): one region per encounter, behind its garage's
    # hub gate and its own requirement, with its check and companion event.
    # With the Wumpa goal on, the N. Oxide race that finishes the seed waits for
    # the fruit target natively (decision 19), so it also needs `Wumpa Income`.
    if plan["encounters"]:
        content_bosses.install(world, plan, menu, predicate_term, with_boost,
                               content_wumpa.INCOME if content_wumpa.goal_arm(plan["goal"]) else None)
    by_pad = {}
    # Locations by code: Universal Tracker renames custom tracks' locations, so
    # a rule holds the Location, not its name.
    placed = {}
    shared = []
    legs = []
    laps = []
    races = []
    checks_by_code = {check["location"]: check for check in plan["checks"]}
    for check in plan['checks']:
        if check["kind"] in content_bosses.KINDS + (content_wumpa.KIND,):
            continue
        if check["kind"] in sanity.KINDS or any(map(content_race_routes.is_race_route, check["routes"])) and check["kind"] in (
                content_race_routes.WUMPA_KIND, content_race_routes.PODIUM_KIND):
            races.append(check)  # row 10i: Wumpa and rungs with cup leg or boss race routes
            continue
        if check["kind"] == content_cups.LEG_KIND:
            legs.append(check)  # Cup Leg Victory (#133 PR 5), one route per leg occurrence
            continue
        if check["kind"] == content_laps.KIND:
            laps.append(check)  # Complete One Lap (#344), standalone and Cup leg routes
            continue
        pads_of = {r["own_pad_id"] for r in check["routes"]}
        # Itemsanity and Hit Character are always global checks with their
        # own rule (content_global_checks.install), also when every route is
        # on one pad (one Trophy pad among cups, A3-7): a pad check would drop
        # the weapon and hit terms.
        if len(pads_of) == 1 and check["kind"] not in content_global_checks.KINDS:
            by_pad.setdefault(check['routes'][0]['own_pad_id'], []).append(check)
        else:
            shared.append(check)  # `wumpa: global`, one route per race
    wins = win_kinds(plan)
    for pad in plan["pads"]:
        if pad["entry_id"] is None:
            continue
        region = Region(pad["entry_id"], player, mw)
        mw.regions.append(region)
        # The pad opens on its hub gate and its stage-1 requirement (every
        # stage-1 gate of a pad shares one record). A later mode's checks also
        # need the first race won and, on a stage-2 mode, that mode's own gate.
        first = [g["requirement_id"] for g in pad["mode_gates"] if g["stage"] == 1][:1]
        gates = [predicate_term(world, req[rid]) for rid in [pad["entrance_req"]] + first]
        # A racer lock (#133 PR 4b) is ANDed onto the pad's own gates, never in
        # place of them (Rules.add_racer_lock_rules on the legacy path).
        if pad["racer_lock"] is not None:
            gates.append(logic_terms.Has(characters.lock_item_name(plan, pad["racer_lock"]), 1, player))
        # A4-96: a track pad that races Tizi Madness needs the Mask with
        # Itemsanity on (tizi_madness.MaskGates).
        if mask_gates.region(pad["entry_id"]):
            gates.append(tizi_madness.mask_term(world))
        logic_terms.set_term(menu.connect(region, pad["id"]), logic_terms.all_of(*gates))
        for check in by_pad.get(pad['id'], ()):
            location = Location(player, LOCATION_BY_CODE[check['location']], check['location'], region)
            placed[check["location"]] = location
            # A check with several routes on its pad (per-track Wumpa) is open
            # when any of them is: a stage-1 route opens it with the pad.
            tests = [with_mask(stage_term(r), r) for r in check["routes"]]
            term = None
            if check.get(box_spots.MASK_BOOST_KEY):
                lock = pad["racer_lock"]
                racer = characters.racer_name(plan, lock) if lock is not None else None
                term = logic_terms.any_of(*(logic_terms.all_of(test or logic_terms.TRUE,
                                                              toasty_boost_gate(check, route, racer))
                                            for test, route in zip(tests, check["routes"])))
            else:
                if all(test is not None for test in tests):
                    term = tests[0] if len(tests) == 1 else logic_terms.Or(*tests)
                term = with_boost(with_letters(term, check), check)
            # Every check is term-backed, so win_logic exports a row for each
            # (A3-37b). Without Pad Approach Hints a free non-win keeps
            # Archipelago's default rule object; with it, the rule of main.
            if term is not None or check["location"] in wins or world.options.pad_approach_hints.value:
                logic_terms.set_term(location, term or logic_terms.TRUE)
            else:
                logic_terms.set_term(location, logic_terms.SerializedRule(location.access_rule, logic_terms.TRUE))
            region.locations.append(location)
        # ctr_first: first place pays the Trophy Race check, and first place
        # with the letters also pays the CTR Token check, so the CTR Token needs
        # everything the Trophy Race check needs. Read at call time, never looser.
        if merged_race(by_pad.get(pad["id"], ())):
            by_kind = {checks_by_code[location.address]["kind"]: location for location in region.locations}
            logic_terms.and_term(by_kind["ctr"], logic_terms.Reached(placed, by_kind["trophy"].address, pad["id"]))
    # Itemsanity and Hit Character checks (#133 PR 4d) take their rules in
    # set_rules, once every trigger location exists.
    world.ctr_global_routes = []
    for check in shared:
        location = Location(player, LOCATION_BY_CODE[check['location']], check['location'], menu)
        opens = []
        for r in check["routes"]:
            opens.append((r["entry_id"], route_gate(r)))
        if check["kind"] in ("itemsanity", "hit"):
            world.ctr_global_routes.append((check, location, [(entry, with_mask(stage_term(r), r), r)
                                                              for (entry, _test), r in zip(opens, check["routes"])]))

        def any_route(state, opens=tuple(opens)):
            return any(state.can_reach(entry, "Region", player) and (test is None or test(state))
                       for entry, test in opens)
        location.access_rule = with_boost(with_letters(any_route, check), check)
        route_term = logic_terms.any_of(*(logic_terms.all_of(logic_terms.ReachRegion(world, r["entry_id"]),
                                                        with_mask(stage_term(r), r) or logic_terms.TRUE)
                                     for r in check["routes"]))
        export = with_boost(with_letters(route_term, check), check)
        logic_terms.set_term(location, logic_terms.SerializedRule(location.access_rule, export))
        menu.locations.append(location)
    # Cup Leg Victory (#133 PR 5): any occurrence, each needing its cup's pad,
    # the finish of every earlier leg and its own leg's Trophy rank, bound to
    # the cup pad's racer lock (content_cups.route_boost).
    entry_by_id = {e["id"]: e for e in plan["entries"]}
    capability = plan.get("capability", {})
    for check in legs:
        location = Location(player, LOCATION_BY_CODE[check['location']], check['location'], menu)
        tests = []
        for r in check["routes"]:
            need = content_cups.route_boost(entry_by_id[r["entry_id"]], r["leg_id"], track_by_id, capability,
                                            package_by_id)
            lock = pad_by_id[r["own_pad_id"]]["racer_lock"]
            racer = characters.racer_name(plan, lock) if lock is not None else None
            tests.append((r["entry_id"], need, racer, with_mask(None, r)))

        def any_leg(state, tests=tuple((e, n, c, m and m.compile()) for e, n, c, m in tests)):
            return any(state.can_reach(entry, "Region", player)
                       and (not need or gate_satisfied(world, state, player, boost_min=need, required_character=racer))
                       and (mask is None or mask(state))
                       for entry, need, racer, mask in tests)
        location.access_rule = any_leg
        export = logic_terms.any_of(*(logic_terms.all_of(logic_terms.ReachRegion(world, entry),
                                                      logic_terms.Cap(world, need, racer) if need else logic_terms.TRUE,
                                                      mask or logic_terms.TRUE)
                                   for entry, need, racer, mask in tests))
        logic_terms.set_term(location, logic_terms.SerializedRule(any_leg, export))
        menu.locations.append(location)
    # Complete One Lap (#344, content_laps): any route. A standalone route
    # needs its pad, its mode's second-stage gate and the track's finish rank;
    # a Cup route the Cup pad and the finish of every leg up to its own; a boss
    # route its encounter and the same finish terms. All bound to the route
    # pad's racer lock.
    for check in laps:
        location = Location(player, LOCATION_BY_CODE[check['location']], check['location'], menu)
        track = track_by_id[check["owner"]]
        tests = []
        for r in check["routes"]:
            need = (content_capability.finish_boost(track, capability, package_by_id.get(track.get("package_id")))
                    if boost_tree.ranked(capability) else 0)
            gate = None
            if r["leg_id"] is not None:
                need = max(need, content_cups.prefix_boost(entry_by_id[r["entry_id"]], r["leg_id"], track_by_id,
                                                           capability, package_by_id))
            elif r["encounter_id"] is None:
                gate = stage_gate(r)
            mask = with_mask(None, r)
            if mask is not None:
                gate = mask.compile() if gate is None else (lambda state, g=gate, m=mask.compile(): g(state) and m(state))
            lock = pad_by_id[r["own_pad_id"]]["racer_lock"]
            racer = characters.racer_name(plan, lock) if lock is not None else None
            tests.append((r["entry_id"], gate, need, racer))

        def any_lap(state, tests=tuple(tests)):
            return any(state.can_reach(entry, "Region", player) and (gate is None or gate(state))
                       and (not need or gate_satisfied(world, state, player, boost_min=need, required_character=racer))
                       for entry, gate, need, racer in tests)
        location.access_rule = any_lap
        export = logic_terms.any_of(*(logic_terms.all_of(logic_terms.ReachRegion(world, entry),
                                                      (stage_term(route) or logic_terms.TRUE)
                                                      if gate is not None and route["leg_id"] is None
                                                      and route["encounter_id"] is None else logic_terms.TRUE,
                                                      with_mask(None, route) or logic_terms.TRUE,
                                                      logic_terms.Cap(world, need, racer) if need else logic_terms.TRUE)
                                   for (entry, gate, need, racer), route in zip(tests, check["routes"])))
        logic_terms.set_term(location, logic_terms.SerializedRule(any_lap, export))
        menu.locations.append(location)
    # Reach 10 Wumpa and podium rungs with cup leg or boss race routes (row
    # 10i, content_race_routes): any route. A pad route keeps its pad's gates;
    # a Cup route needs the Cup pad and the finish of every earlier leg; a boss
    # route its encounter. The check's own rank is on top, bound to the route
    # pad's racer lock.
    for check in races:
        location = Location(player, LOCATION_BY_CODE[check['location']], check['location'], menu)
        tests = []
        exports = []
        for r in content_pickups.logic_routes(check, content_pickups.enabled(plan)):
            need = check.get("boost", 0)
            if r["leg_id"] is not None:
                need = max(need, content_cups.prefix_boost(entry_by_id[r["entry_id"]], r["leg_id"], track_by_id,
                                                           capability, package_by_id))
            rank = with_mask(with_boost(None, dict(check, boost=need, routes=[r])), r)
            exports.append(logic_terms.all_of(logic_terms.ReachRegion(world, r["entry_id"]),
                                                logic_terms.TRUE if content_race_routes.is_race_route(r) else stage_term(r) or logic_terms.TRUE,
                                                rank or logic_terms.TRUE))
            tests.append((r["entry_id"], None if content_race_routes.is_race_route(r) else stage_gate(r),
                          None if rank is None else rank.compile()))

        def any_race(state, tests=tuple(tests)):
            return any(state.can_reach(entry, "Region", player) and (gate is None or gate(state))
                       and (rank is None or rank(state)) for entry, gate, rank in tests)
        location.access_rule = any_race
        logic_terms.set_term(location, logic_terms.SerializedRule(any_race, logic_terms.any_of(*exports)))
        menu.locations.append(location)
    # The Wumpa Shop and the Wumpa goal: the `Wumpa Income` event and the slots.
    content_wumpa.install(world, plan, menu, stage_gate, stage_term, mask_gates)
    from .custom_track_presentation import location_aliases
    world.location_id_to_alias = location_aliases(world)


def create_items(world):
    plan = world.ctr_content_items
    names = plan.selected_names()
    # Checks only N. Oxide's Challenge can pay hold a Wumpa Fruit that is
    # one of the plan's filler slots (content_fixed.plan_filler_pins): as many
    # filler items stay out of the pool, plain filler first.
    # A restore (Universal Tracker) places none: a room made before this rule has
    # no way to say its checks were free, and a tracker needs no locked copy.
    regenerated = getattr(world.multiworld, "re_gen_passthrough", {}).get(world.game)
    plain = plan.filler_count - plan.trap_count
    pinned = {} if regenerated else dict(sorted(content_fixed.plan_filler_pins(world.ctr_content_plan).items())[:plain])
    # Give AP the selected copies that have slots for replacements, including
    # copies freed from pins. Starts that make an overfull plan fit already
    # spent their slots on other selected items.
    matched = Counter({row.name: row.start_from_pool for row in plan.rows if row.start_from_pool})
    for automatic in getattr(world, "ctr_start_opener", ()):
        matched[automatic] -= 1
    replacements = min(plain - len(pinned), matched.total())
    available = [] if regenerated else list(itertools.islice(matched.elements(), replacements))
    names += traps.draw_trap_names(world, plan.trap_count)
    names += [wumpa_family.draw_filler_name(world) for _ in range(plain - len(pinned) - replacements)]
    names += available if not regenerated else ["Wumpa Fruit"] * replacements
    # The created copies, so the framework phases after creation (plando and
    # item links, #133 PR 4f) can be audited against them.
    world.ctr_created_items = [world.create_item(name) for name in names]
    # Fixed items (one generator row 4) go straight on their own checks.
    world.ctr_fixed_items = content_fixed.place(
        world, {**content_fixed.plan_placements(world.ctr_content_plan), **pinned}, LOCATION_BY_CODE)
    # AP has granted the full request. Remove only the part already used by
    # the planner, retaining the rest for AP to replace or warn about.
    pending = Counter(world.options.start_inventory_from_pool.value)
    pending.subtract({row.name: row.start_from_pool for row in plan.rows if row.start_from_pool})
    pending.update(available)
    pending = dict(+pending)
    content_item_pool.preview_pool_depletion(world, pending)
    world.multiworld.itempool.extend(world.ctr_created_items)
    track_origins._set_slot_option(world.options, "start_inventory_from_pool", pending)


def relic_progression_map(world):
    """Classify relic tiers from the plan's gates and required access."""
    tiers = {name: True for name in ("Sapphire Relic", "Gold Relic", "Platinum Relic")}
    passthrough = getattr(world.multiworld, "re_gen_passthrough", {}).get(world.game)
    if passthrough:
        wire = (passthrough.get("ctr_options") or {}).get("relic_progression")
        return dict(wire) if wire is not None else tiers
    plan = world.ctr_content_plan
    if plan.get("pad_requirements", {}).get("mode") != "vanilla":
        return tiers

    codes = {content_item_pool.ITEMS[name]: name for name in tiers}
    needed = set()

    def read(node):
        if node["op"] == "count":
            if node["item"] in codes:
                needed.add(codes[node["item"]])
        elif node["op"] in ("sum", "distinct"):
            needed.update(codes[code] for code in node["items"] if code in codes)
        elif node["op"] in ("all", "any"):
            for term in node["terms"]:
                read(term)

    final_goal = plan.get("bosses", {}).get("oxide_goal") == content_bosses.GOAL_FINAL
    access_full = world.options.accessibility.value == 0
    final_required = access_full or final_goal
    for row in plan["requirements"]:
        if row["id"] != "oxide:final" or final_required:
            read(row["predicate"])
    read(plan["goal"])
    if final_required:
        needed.add("Sapphire Relic")
    return {name: name in needed for name in tiers}


def win_kinds(plan):
    """{check code: `win_logic` kind} of the plan's win checks (Contract 7m).
    A cup's Win and sweep are the Gem's kinds on every cup, and a garage's race
    or cup is named by its encounter."""
    relic = {route: route for route in ("sapphire", "gold", "platinum")}
    kinds = {}
    for check in plan["checks"]:
        kind = check["kind"]
        if kind in ("trophy", "ctr", "crystal"):
            kinds[check["location"]] = kind
        elif kind == "relic":
            kinds[check["location"]] = relic[check["routes"][0]["award"]]
        elif kind in (content_cups.KIND, content_cups.SWEEP_KIND):
            kinds[check["location"]] = "gem"
        elif kind in content_bosses.KINDS:
            kinds[check["location"]] = {content_bosses.OXIDE_FIRST: "oxide",
                                        content_bosses.OXIDE_FINAL: "oxide_final"}.get(check["location"], "boss")
    return kinds


def set_rules(world):
    world.multiworld.completion_condition[world.player] = predicate(world, world.ctr_content_plan["goal"])
    set_access_rules(world)
    add_racer_unlock_placement_rules(world)


def set_access_rules(world):
    """The access rules that need every location to exist. pad_relief builds them
    again when it drops a racer lock."""
    for check, location, route_tests in getattr(world, "ctr_global_routes", ()):
        content_global_checks.install(world, check, location, route_tests)
    content_global_checks.tiger_temple_door(world)


def add_racer_unlock_placement_rules(world):
    """Keep each racer's unlock item off every check with a route on a pad
    that racer locks (#133 PR 4b), the legacy design b
    (Rules.add_racer_unlock_placement_rules). A check whose only routes are
    on that pad is already out of logic without the racer; this also covers a
    shared check (`wumpa: global`) that the locked pad is one route of, so the
    pad that says "requires X" never glows with X's own unlock. Item links
    count, as on the legacy path. No rule when no pad is locked. The rule reads
    the locks when it is asked, as pad_relief may drop one before the fill."""
    from worlds.generic.Rules import add_item_rule
    plan, player = world.ctr_content_plan, world.player
    locks = {pad["id"]: characters.lock_item_name(plan, pad["racer_lock"])
             for pad in plan["pads"] if pad["racer_lock"] is not None}
    if not locks:
        return
    for check in plan["checks"]:
        # Itemsanity and Hit Character checks (#133 PR 4d) route from every
        # race and glow on no pad, so a lock gives them no self-lock to guard:
        # the rule would only bar each locked racer's unlock from all 38 of
        # them, which left fills with nowhere to put the last racer item.
        if check["kind"] in ("itemsanity", "hit"):
            continue
        racers = sorted({locks[r["own_pad_id"]] for r in check["routes"] if r["own_pad_id"] in locks})
        if not racers:
            continue
        location = world.multiworld.get_location(LOCATION_BY_CODE[check["location"]], player)
        for racer in racers:
            owners = (player,) + characters.racer_link_groups(world.multiworld, player, racer)
            pads = tuple(r["own_pad_id"] for r in check["routes"] if locks.get(r["own_pad_id"]) == racer)
            add_item_rule(location, lambda item, n=racer, o=owners, ps=pads: not (
                item.name == n and item.player in o and any(p in world.ctr_racer_locks for p in ps)))


def wire(world):
    o = world.options
    plan=world.ctr_content_plan
    schema = SCHEMA
    extra=({'include_battle_arenas':True,
            'include_arcade_arenas':any(e['kind']=='crystal' and e['arena_id'] in arena_content.ARCADE for e in plan['entries']),
            'crystalsanity':any(c['kind']=='crystal_pickup' for c in plan['checks'])}
           if any(e['kind']=='crystal' for e in plan['entries']) else {})
    # #133 PR 4a: the optional envelope keys (ENVELOPE_OPTIONAL) and the
    # trap_identities block every schema-18 seed carries, so a content-plan
    # room names its trap effects the same way a normal room does.
    # Hit Character (#133 PR 4d): the normal room's encounter block, with the
    # plan's fallback, and the envelope flag that admits it.
    hit = dict(hit_character_encounters=copy.deepcopy(world.ctr_hit_character_encounters)) \
        if plan.get("global_checks", {}).get("hit_character") else {}
    relic_progression = getattr(world, "_ctr_relic_prog", None) or relic_progression_map(world)
    relic_option = ({"relic_progression": relic_progression}
                    if plan.get("pad_requirements", {}).get("mode") == "vanilla"
                    and not all(relic_progression.values()) else {})
    return dict(schema_version=schema, content_plan=copy.deepcopy(world.ctr_content_plan),
                ctr_options=dict(schema_version=schema, world_version=world.world_version.as_simple_string(), content_plan=True,
                                 goal=-1, **goal_envelope(plan),
                                 starting_character=characters.racer_ids(
                                     plan.get("custom_racers", ()))[world.ctr_starting_character],
                                 # True exactly when the plan has its `racers` record (#133 PR 4b).
                                 character_unlocks="racers" in plan,
                                 # The capability record's modes (#133 PR 4c), 0 without it.
                                 progressive_boost=plan.get("capability", {}).get("boost_mode", 0),
                                 progressive_stats=plan.get("capability", {}).get("stats_mode", 0),
                                 hit_character=bool(plan.get("global_checks", {}).get("hit_character")),
                                 death_link=o.death_link.value, deathlink_amnesty=o.deathlink_amnesty.value,**extra,
                                 **envelope_options(o), **stat_envelope(world), **box_envelope(world), **relic_option,
                                 **trap_display_envelope(world), **shop_trap_items_envelope(world)),
                trap_identities=traps.trap_identities_block(
                    world.item_name_to_id, include_expanded=not getattr(world, "_ctr_pre_chaos", False)), **hit)


def goal_envelope(plan):
    """The envelope's goal keys from the plan (#133 PR 6): `goal_oxide` and
    `goal_bosses` from the `bosses` record (3 and 0 without one, as before)
    and `goal_gems` the Gem arm's count (0 when the goal has none)."""
    record = plan.get("bosses")
    gem = content_bosses.gem_term_of(plan["goal"])
    return dict(goal_oxide=record["oxide_goal"] if record else content_bosses.GOAL_DISABLED,
                goal_bosses=record["bosses_required"] if record else 0, goal_gems=gem["count"] if gem else 0)


@track_rulings.validation
def validate(plan, *, restoring=False):
    """Closed shape plus registry/ownership/accounting for the implemented profile."""
    # WF1: seats on filled crates follow the plan's own frozen box spots.
    token = content_item_boxes.FROZEN.set(content_item_boxes.frozen_spots(plan))
    try:
        return _validate(plan, restoring=restoring)
    finally:
        content_item_boxes.FROZEN.reset(token)


def _validate(plan, *, restoring=False):
    """validate() without the frozen spot context."""
    from .content_plan_schema import validate_shape
    try:
        validate_shape(plan)
    except (ValueError, TypeError, OverflowError) as exc:
        error(str(exc))

    def require(test, message):
        if not test:
            error(message)

    def table(name, key="id"):
        result = {row[key]: row for row in plan[name]}
        require(len(result) == len(plan[name]), "duplicate identity in " + name)
        return result

    packages = table("packages")
    require(track_rulings.valid_sources(plan, packages), "invalid carried ruling sources")
    # The wire is canonical: an admitted copy of each record must equal it.
    require(resolve_packages(plan["packages"], "content_plan.packages", historical=True) ==
            sorted(plan["packages"], key=lambda p: p["id"])
            and [p["id"] for p in plan["packages"]] == sorted(packages),
            "package records are not canonical or not sorted by id")
    tracks, entries, pads = table("tracks"), table("entries"), table("pads")
    for track in tracks.values():
        if "placed_letters" in track:
            package = packages.get(track.get("package_id"))
            if track_origins.has_filled_letters(package):
                placed_identity = "letters" not in track
            else:
                placed_identity = (track.get("letters", "CNK") == "CNK"
                                   and track_origins.has_letter_placements(package))
            require(track["placed_letters"] is True and track.get("origin") == "custom"
                    and "named_block" in track and "ctr" in track.get("modes", ())
                    and placed_identity,
                    "invalid placed letter revision")
        if "letters" in track:
            code = track["letters"]
            require(track.get("origin") == "custom" and "named_block" in track and "ctr" in track.get("modes", ())
                    and isinstance(code, str) and len(code) == len(set(code)) == 3
                    and set(code) <= set(track_origins.DEFAULT + named_tracks.MINTED_ORIGIN_GLYPHS),
                    "invalid origin letter code")
    checks, requirements = table("checks", "location"), table("requirements")
    carried_boxes = checks if restoring and "room_compatibility" in plan else None
    # Boss garages (#133 PR 6): encounters exist exactly with the `bosses`
    # record, and every encounter, boss entry, boss requirement and boss check
    # is recomputed from it, the venues its entries name and the ledger.
    boss_record = plan.get("bosses")
    require((boss_record is None) == (not plan["encounters"]), "encounters without the bosses record, or the reverse")
    boss_encounters, boss_entries, boss_requirements, boss_checks, boss_tracks = [], [], [], [], {}
    if boss_record is not None:
        try:
            boss_encounters, boss_entries, boss_requirements, boss_checks, boss_tracks = content_bosses.expected(
                plan, RETAIL, cortex_track())
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            error("boss encounter records do not match the bosses record")
        require(plan["encounters"] == boss_encounters, "encounter records do not match the bosses record")
    boss_entry_ids = {e["id"] for e in boss_entries}
    require([e for e in plan["entries"] if e["kind"] in content_bosses.KINDS] == boss_entries,
            "boss race entries do not match the encounters")
    require({rid: row for rid, row in requirements.items() if rid.startswith(("boss:", "oxide:"))}
            == {row["id"]: row for row in boss_requirements}, "boss requirement records do not match the encounters")
    expected_requirements = {"free": {"id": "free", "predicate": {"op": "always"}}}
    expected_requirements.update({f"keys:{n}": dict(id=f"keys:{n}", predicate=dict(op="count", item=35010014, count=n)) for n in range(1, 5)})
    gated = hub_gates.KEY in plan
    if gated:
        expected_requirements.update({rid: dict(id=rid, predicate=node) for rid, node in
                                      hub_gates.ways(hub_gates.check(plan, plan["items"]["rows"])).items()})
    if hub_gates.GARAGE_KEY in plan:
        require("pad_requirements" in plan and boss_record is not None and plan[hub_gates.GARAGE_KEY]
                == ("randomized" if plan["pad_requirements"]["mode"] == "vanilla" else "vanilla"),
                "garage_requirements stands only on a plan whose boss garages do not follow its pads")
    manual = {rid: row for rid, row in requirements.items() if rid.startswith("manual:")}
    later = {rid: row for rid, row in requirements.items() if rid.startswith(STAGE2_PREFIX)}
    drawn = {rid: row for rid, row in requirements.items() if rid.startswith(content_requirements.STAGE1_PREFIX)}
    require({rid: row for rid, row in requirements.items() if rid not in manual and rid not in later and rid not in drawn
             and not rid.startswith(("boss:", "oxide:"))}
            == expected_requirements, "unsupported or changed physical hub requirements")
    settings = check_settings(plan["track_checks"]) if "track_checks" in plan else {}
    own_reveal = plan.get(spoiler_items.KEY)
    packs = check_pack_settings(plan["item_packs"], bool(own_reveal)) if "item_packs" in plan else {}
    if own_reveal:
        pads_show, boxes_show = own_reveal["pads"], own_reveal["boxes"]
        require((pads_show == spoiler_items.NEVER
                 or spoiler_items.NEVER != boxes_show != pads_show and "item_boxes" in plan)
                and ("item_boxes" in plan or boxes_show == spoiler_items.NEVER),
                "reveal stands only where spoiler_items and color_boxes_by_item cannot say the same")
    shown = plan.get(spoiler_items.PICKUPS_KEY, spoiler_items.NEVER)
    require((shown == spoiler_items.AFTER_UNLOCK) == ("ap_pickup_colours" in packs),
            "item_packs.ap_pickup_colours disagrees with reveal_pickups")
    require(shown == spoiler_items.NEVER or any(c["kind"] in spoiler_items.PICKUP_KINDS for c in plan["checks"]),
            "reveal_pickups needs a crate, fruit or letter check")
    if hidden_mode.KEY in plan:
        hidden_mode.check(plan, require)
    if "allow_chaos" in plan:
        require(plan["allow_chaos"] is True, "allow_chaos must be true when present")
    customs = custom_racers.check(plan["custom_racers"]) if "custom_racers" in plan else ()
    skin_rows = skins.check(plan[skins.KEY], customs) if skins.KEY in plan else ()
    benched = racer_team.benched(plan)
    racers = check_racer_settings(plan["racers"], customs, benched) if "racers" in plan else None
    racer_team.check(plan, customs, racers)
    capability = content_capability.check_settings(plan["capability"]) if "capability" in plan else {}
    carried_rulings = track_rulings.enabled(plan)
    require(not carried_rulings or track_rulings.scoped_version() > 1 or track_rulings.pickup_limits_enabled()
            or any(track_rulings.plan_sources(plan)),
            "carried rulings without an applicable track")
    if content_capability.FLOORS_KEY in capability or (carried_rulings and boost_tree.ranked(capability)):
        reviewed = content_capability.finish_floor_tracks(
            [(t, next((p for p in plan["packages"] if p["id"] == t.get("package_id")), None)) for t in plan["tracks"]])
        require(capability.get(content_capability.FLOORS_KEY, []) == reviewed,
                "capability.finish_floors does not name exactly the reviewed tracks")
    if content_capability.FREE_KEY in capability or (carried_rulings and boost_tree.ranked(capability)):
        reviewed = content_capability.finish_free_tracks(
            [(t, next((p for p in plan["packages"] if p["id"] == t.get("package_id")), None)) for t in plan["tracks"]])
        require(capability.get(content_capability.FREE_KEY, []) == reviewed,
                "capability.finish_free does not name exactly the reviewed tracks")
    combined = bool(racers and racers.get("combined"))
    require(not combined or capability.get("boost_mode") == 2, "combined racer items need boost per racer")
    global_checks = content_global_checks.check_settings(plan["global_checks"]) if "global_checks" in plan else {}
    item_boxes = (content_item_boxes.check_settings(plan["item_boxes"], capability)
                  if "item_boxes" in plan else {})
    sanity_record = plan.get("sanity")
    sanity.validate(sanity_record, plan)
    require(not content_pickups.enabled(plan) or (boss_record is not None
            and boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED
            and (sanity_record or settings.get("wumpa") == "per_track")),
            "repeatable pickup feature without Oxide pickup families")
    require(not content_pickups.final_enabled(plan) or (boss_record is not None
            and boss_record["oxide_goal"] != content_bosses.GOAL_DISABLED),
            "final-only venue feature without N. Oxide's races")
    # Row 5: ctr_first, the Wumpa Shop record and the Wumpa goal arm.
    ctr_first = plan.get("adventure_structure") == CTR_FIRST
    require("adventure_structure" not in plan or ctr_first, "adventure_structure must be ctr_first when present")
    shop = content_wumpa.check_settings(plan["wumpa_shop"]) if "wumpa_shop" in plan else None
    wumpa_arm = content_wumpa.goal_arm(plan["goal"])
    fixed = content_fixed.check_settings(plan) if "fixed_items" in plan else {}
    guarded = content_fixed.guarded_track(plan.get("pad_requirements", {}).get("mode"), fixed, plan["pads"], plan["entries"])
    tizi_mask = tizi_madness.FEATURE in plan["required_features"]
    if "relic_boxes" in plan:
        require(any(e["kind"] == "track" and "relic" in e["modes"] for e in plan["entries"]),
                "relic boxes require a Relic Race")
        relic_boxes.validate(plan["relic_boxes"])
    if "progressive_time_crates" in plan:
        require(any(e["kind"] == "track" and "relic" in e["modes"] for e in plan["entries"]),
                "progressive time crates require a Relic Race")
    require(not tizi_mask or tizi_madness.MaskGates(plan), "Tizi Mask feature without a raced Tizi track and Itemsanity")
    require(plan['required_features']==required_features(plan['requirements'],plan['entries'],plan['checks'],settings,packs,racers,capability,
                                                         global_checks,item_boxes,boss_record,plan['items']['rows'],
                                                         plan.get("pad_requirements"), fixed, guarded,
                                                         ctr_first, shop, wumpa_arm is not None, "pad_client" in plan, sanity_record,
                                                         repeatable_pickups=content_pickups.enabled(plan),
                                                         tizi_mask=tizi_mask, tracks=plan["tracks"],
                                                         final_only_venue=content_pickups.final_enabled(plan),
                                                         carried_rulings=carried_rulings,
                                                         filled_tracks=any("fill" in p for p in packages.values()),
                                                         weighted_boxes="relic_boxes" in plan,
                                                         progressive_boxes="progressive_time_crates" in plan,
                                                         customs=customs, team=plan.get(racer_team.KEY),
                                                         grids=race_grids.check(plan), gates=gated,
                                                         garages=hub_gates.GARAGE_KEY in plan,
                                                         hidden=hidden_mode.KEY in plan, reveal=spoiler_items.KEY in plan,
                                                         pickups=spoiler_items.PICKUPS_KEY in plan, skin_items=skins.KEY in plan,
                                                         allow_chaos="allow_chaos" in plan),
            'required features do not match the selected content/checks')
    crystalsanity=any(c['kind']=='crystal_pickup' for c in plan['checks'])
    expected_pads = {f"pad:{physical}": (f"hub:{hub}", hub_gates.way_in(hub, physical) if gated else
                                         f"keys:{keys}" if keys else "free")
                     for physical, hub, keys in pad_registry()}
    expected_pads.update({f"garage:{i}": (f"hub:{26+i if i<4 else 25}",
                                          content_bosses.garage_gate(i, any(e["pad_id"] == f"garage:{i}"
                                                                            for e in boss_encounters), gated))
                          for i in range(5)})
    require(set(pads) == set(expected_pads), "physical pad registry mismatch")
    # Racer locks (#133 PR 4b): only with Character Unlocks, only on a pad that
    # does not open at the start, never the starting racer or a removed Oxide,
    # and exactly min(requested, eligible) of them.
    locks = {pad_id: pad["racer_lock"] for pad_id, pad in pads.items() if pad["racer_lock"] is not None}
    if locks:
        require(racers is not None, "a racer lock needs Character Unlocks (the racers record)")
        try:
            eligible = set(lock_eligible(plan))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            eligible = set()
        for pad_id, cid in locks.items():
            require(pad_id in eligible, "a racer lock on a pad that opens at the start or holds no entry")
            require(cid in characters.racer_ids(customs, benched).values() and not racer_excluded(racers, cid),
                    "a racer lock names the starting racer, a removed Oxide, a racer nobody can play or no racer")
    if racers is not None:
        try:
            eligible_count = len(lock_eligible(plan))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            eligible_count = -1
        require(len(locks) == min(racers["requested_locks"], eligible_count),
                "racer lock count is not min(requested_locks, eligible pads)")
    occupied = []
    for pad_id, pad in pads.items():
        require((pad["hub_id"], pad["entrance_req"]) == expected_pads[pad_id], "pad has wrong hub or hub gate")
        require(pad["kind"] == ("garage" if pad_id.startswith("garage:") else "normal"), "pad kind mismatch")
        if pad["entry_id"] is None:
            require(not pad["mode_gates"], "empty pad has mode gates")
        else:
            require(pad["kind"] == "normal" and pad["entry_id"] in entries, "invalid normal entry")
            physical = pad_id.split(":")[1]
            gate = (f"manual:{physical}" if f"manual:{physical}" in manual else
                    f"{content_requirements.STAGE1_PREFIX}{physical}"
                    if f"{content_requirements.STAGE1_PREFIX}{physical}" in drawn else "free")
            require(f"manual:{physical}" not in manual or f"{content_requirements.STAGE1_PREFIX}{physical}" not in drawn,
                    "a manual rule and a drawn requirement on one pad")
            entry = entries[pad['entry_id']]
            if entry['kind'] == 'crystal':
                expected_gates = [dict(mode='crystal', stage=1, requirement_id=gate)]
            elif entry["kind"] == content_cups.KIND:
                expected_gates = content_cups.mode_gates(gate)
            else:
                stage = "two" if f"{STAGE2_PREFIX}{physical}" in later else "single"
                expected_gates = (mode_gates(entry["modes"], gate, stage, physical)
                                  if type(entry["modes"]) is list and entry["modes"] else None)
            require(pad['mode_gates'] == expected_gates, 'unsupported mode gates')
            occupied.append(pad["entry_id"])
    require(len(occupied) == len(set(occupied)) and set(occupied) | boss_entry_ids == set(entries)
            and not set(occupied) & boss_entry_ids, "entry occurrence ownership mismatch")
    require(all(f"pad:{rid.split(':')[1]}" in pads and pads[f"pad:{rid.split(':')[1]}"]["entry_id"] is not None
                for rid in {**manual, **drawn}), "manual requirement without an occupied pad")
    # A second-stage record belongs to exactly one pad, which uses it for its
    # later modes (checked by the gate comparison above).
    require(all(any(g["requirement_id"] == rid and g["stage"] == 2 for g in pads.get(f"pad:{rid[len(STAGE2_PREFIX):]}", {}).get("mode_gates", ()))
                for rid in later), "second-stage requirement without a pad that uses it")
    used_tracks, used_packages, slots, retail_ids = set(), set(), set(), set()
    expected_checks = {}
    relic_counts = {}
    # Generic-slot room titles are recomputed from the plan's own tracks; a
    # forged title (a retail or named track's name, or a repeated one) differs.
    expected_titles = {} if restoring else generic_room_titles(
        [t for t in plan["tracks"] if t["origin"] == "custom" and t["package_id"] in packages], packages,
        carried_aliases=True)
    reserved_titles = {name.casefold() for name in (*RETAIL.values(), destinations.CORTEX_VORTEX)}
    custom_titles = set()

    def check_custom_identity(track, package, slot):
        title = room_title(track)
        block = destinations.named_track(package["content_id"])
        if "named_block" in track:
            require(block is not None and track["named_block"] == block.block_index and
                    track.get("room_title") == block.ap_name, "named block does not match this build's registry")
        else:
            require(is_sanitized(title), "room title is not sanitized")
            if not restoring:
                require(block is None or package["content_id"] in destinations.TRACK_KEY_ALIASES,
                        "a track with a named block must use it")
                require(title == expected_titles.get(slot), "room title is not the seed's clash-suffixed title for this track")
        folded = title.casefold()
        require(folded not in reserved_titles and folded not in custom_titles,
                "duplicate or reserved room title")
        custom_titles.add(folded)
    arena_ids=set()
    # Cups (#133 PR 5): sweeps exist for every cup or none; leg laps share one
    # switch; leg tracks need no standalone entry. The Gem Cups come first.
    content_cups.check_lineup(plan["entries"])
    sweep = any(c["kind"] == content_cups.SWEEP_KIND for c in plan["checks"])
    shortened, cup_names, leg_tracks = None, set(), set()
    standalone_ids = {e["track_id"] for e in entries.values() if e["kind"] == "track"}
    # Hand-placed spots (A3-14): before any box check is recomputed from them.
    content_item_boxes.check_spot_sets(item_boxes, [tracks[i] for i in standalone_ids if i in tracks], packages,
                                       restoring=restoring, carried=carried_boxes is not None,
                                       require_reviewed_exclusions=bool(sanity_record and "exclusion_version" in sanity_record),
                                       boost_on=boost_tree.ranked(capability),
                                       blue_fire=boost_tree.of_record(capability).fire,
                                       logic_difficulty=capability.get("logic_difficulty"))
    for entry in entries.values():
        if entry["kind"] != content_cups.KIND:
            continue
        index, shortened = content_cups.check_entry(entry, tracks, packages, shortened)
        require(index not in cup_names, "two cups share a name")
        cup_names.add(index)
        pad_id = next(p["id"] for p in pads.values() if p["entry_id"] == entry["id"])
        for check in content_cups.checks(entry, pad_id, tracks, capability, packages, sweep):
            require(check["location"] not in expected_checks, "duplicate check identity")
            expected_checks[check["location"]] = check
        for leg in entry["legs"]:
            leg_tracks.add(leg["track_id"])
            if tracks[leg["track_id"]].get("package_id") in packages:
                used_packages.add(tracks[leg["track_id"]]["package_id"])
    for track_id in leg_tracks - standalone_ids:
        track = tracks[track_id]
        require(track["modes"] == ["trophy"] and track["capabilities"] == ["trophy"] and track["field_size"] == 8,
                "a track raced only in cups lists the trophy mode only")
    for entry in entries.values():
        if entry["kind"] in (content_cups.KIND,) + content_bosses.KINDS:
            continue
        if entry['kind']=='crystal':
            lid=entry['arena_id']
            require(lid in arena_content.ARENAS and lid not in arena_ids,'unknown or repeated arena')
            arena_ids.add(lid)
            require(entry['id']==f'entry/arena:{lid}' and entry['target']==20 and
                    (entry['time_limit_ticks']==arena_content.TIMERS[lid] or
                     restoring and entry['time_limit_ticks'] in arena_content.OLD_TIMERS.get(lid,())),
                    'arena metadata mismatch')
            pad_id=next(p['id'] for p in pads.values() if p['entry_id']==entry['id'])
            expected_checks.update({c['location']:c for c in arena_content.checks(entry,pad_id,crystalsanity)})
            continue
        require(entry["kind"] == "track" and entry["merged"] is False, "unsupported entry kind or merged mode")
        require(entry["track_id"] in tracks and entry["track_id"] not in used_tracks, "missing or repeated standalone track")
        used_tracks.add(entry["track_id"])
        track = tracks[entry["track_id"]]
        # Track modes are canonical (MODES order); the entry lists the same
        # modes in its pad's resolved order.
        # A ctr_first entry (job J11) lists the CTR Challenge and the Relic
        # Race when its track has one; its track record keeps every mode.
        first = ctr_first_modes(track["modes"]) if ctr_first and type(track["modes"]) is list else None
        require(track["modes"] == [m for m in MODES if m in track["modes"]] and track["capabilities"] == track["modes"]
                and track["field_size"] == 8
                and (entry["modes"] == first if first is not None else sorted(entry["modes"]) == sorted(track["modes"])),
                "unsupported track modes or capabilities")
        if track["origin"] == "retail":
            i = track["retail_id"]
            require(i in RETAIL and i not in retail_ids, "unknown or duplicate retail track")
            retail_ids.add(i)
            require(track["display_name"] == RETAIL[i] and track["laps"] == RETAIL_LAPS and track["id"] == f"retail:{i}",
                    "retail track metadata mismatch")
            name = RETAIL[i] + ": Trophy Race"
        elif track["origin"] == CORTEX_ORIGIN:
            # The bundled pair under its own identity; one per plan.
            require({k: v for k, v in track.items()
                     if k not in ("modes", "capabilities", "field_size", "standalone_laps", "relic_laps")}
                     == cortex_track(), "Cortex Vortex track metadata mismatch")
            require("relic_laps" not in track or "standalone_laps" in track, "relic_laps without standalone_laps")
        else:
            require(track["origin"] == "custom" and track["package_id"] in packages, "unknown custom package")
            package = packages[track["package_id"]]
            used_packages.add(package["id"])
            slot = track["custom_slot"]
            require(1 <= slot <= custom_packages.MAX_PACKAGES and slot not in slots, "unregistered or duplicate custom slot")
            slots.add(slot)
            require(track["laps"] == package["laps"] and track["display_name"] == package["display_name"] and
                    track["id"] == "custom/" + package["content_id"] + "/" + package["revision"], "custom track metadata mismatch")
            check_custom_identity(track, package, slot)
        require(set(track["modes"]) <= set(supported_modes(track["origin"], packages.get(track.get("package_id")),
                                                         track.get("placed_letters", False))),
                "a track mode its capabilities do not allow")
        pad_id = next(p["id"] for p in pads.values() if p["entry_id"] == entry["id"])
        locations, _items = plan_letters(plan, track, settings)
        require(len(locations) == (settings["letters_per_track"] if settings.get("lettersanity") in (1, 2)
                                   and "ctr" in track["modes"] else 0),
                "letter checks do not match letters_per_track")
        relics = plan_relics(plan, track) if "relic" in track["modes"] else None
        require(track["id"] != guarded or not relics, "the Relic Race on the guarded five-Gem pad holds a tier check")
        for tier in relics or ():
            relic_counts[tier] = relic_counts.get(tier, 0) + 1
        for check in track_checks(track, entry["id"], pad_id, entry["modes"], settings, locations,
                                  packages.get(track.get("package_id")), capability, item_boxes, relics,
                                  ctr_first=first is not None, carried_boxes=carried_boxes):
            require(check["location"] not in expected_checks, "duplicate check identity")
            expected_checks[check["location"]] = check
    # A track raced only in cups is checked like a standalone one (#133 PR 5).
    for track_id in sorted(leg_tracks - used_tracks):
        track = tracks[track_id]
        require("letters" not in track, "origin letters require a standalone CTR Challenge")
        if track["origin"] == "retail":
            i = track["retail_id"]
            require(i in RETAIL and i not in retail_ids, "unknown or duplicate retail track")
            retail_ids.add(i)
            require(track["display_name"] == RETAIL[i] and track["laps"] == RETAIL_LAPS and track["id"] == f"retail:{i}",
                    "retail track metadata mismatch")
        elif track["origin"] == CORTEX_ORIGIN:
            require({k: v for k, v in track.items()
                     if k not in ("modes", "capabilities", "field_size", "standalone_laps", "relic_laps")}
                    == cortex_track(), "Cortex Vortex track metadata mismatch")
            require("relic_laps" not in track or "standalone_laps" in track, "relic_laps without standalone_laps")
        else:
            require(track["origin"] == "custom" and track["package_id"] in packages, "unknown custom package")
            package = packages[track["package_id"]]
            slot = track["custom_slot"]
            require(1 <= slot <= custom_packages.MAX_PACKAGES and slot not in slots, "unregistered or duplicate custom slot")
            slots.add(slot)
            require(track["laps"] == package["laps"] and track["display_name"] == package["display_name"] and
                    track["id"] == "custom/" + package["content_id"] + "/" + package["revision"], "custom track metadata mismatch")
            check_custom_identity(track, package, slot)
        used_tracks.add(track_id)
    for check in content_cups.leg_victories(tracks, plan["entries"], plan["pads"],
                                            {t["id"]: room_title(t) for t in plan["tracks"]}):
        require(check["location"] not in expected_checks, "duplicate check identity")
        expected_checks[check["location"]] = check
    # Boss venues (#133 PR 6): a venue raced nowhere else is listed once, the
    # trophy mode only; a venue that is also a pad track or a cup leg keeps
    # that record.
    for track_id, venue in boss_tracks.items():
        if track_id in used_tracks:
            continue
        # `standalone_laps` and `relic_laps` are inert on a Cortex Vortex venue
        # raced nowhere else (native accepts and ignores them); the generator
        # never emits them there.
        record = tracks.get(track_id)
        if record is not None and record.get("origin") == CORTEX_ORIGIN:
            require("relic_laps" not in record or "standalone_laps" in record, "relic_laps without standalone_laps")
            record = {k: v for k, v in record.items() if k not in ("standalone_laps", "relic_laps")}
        require(record == venue, "a boss venue raced nowhere else is not its trophy-only record")
        if venue["origin"] == "retail":
            require(venue["retail_id"] not in retail_ids, "unknown or duplicate retail track")
            retail_ids.add(venue["retail_id"])
        used_tracks.add(track_id)
    # Lap completion (#344): every track the seed races, or none.
    if any(c["kind"] == content_laps.KIND for c in plan["checks"]):
        try:
            laps = content_laps.checks(tracks, plan["entries"], plan["pads"], boss_encounters,
                                       {t["id"]: room_title(t) for t in plan["tracks"]}, lap_location)
        except KeyError:
            laps = []
            error("a lap check names a track without a lap identity")
        for check in laps:
            require(check["location"] not in expected_checks, "duplicate check identity")
            expected_checks[check["location"]] = check
    for check in boss_checks:
        require(check["location"] not in expected_checks, "duplicate check identity")
        expected_checks[check["location"]] = check
    # Cup leg and boss race routes of the per-track checks (row 10i).
    for check in content_race_routes.extend(
            list(expected_checks.values()), tracks, plan["entries"], plan["pads"], boss_encounters, settings,
            lambda t: fruit_track(t, packages.get(t.get("package_id"))), wumpa_location,
            {t["id"]: room_title(t) for t in plan["tracks"]},
            (lambda t, key: cup_rung_check(t, key, packages.get(t.get("package_id")), capability))
            if content_race_routes.cup_only_on(plan["checks"]) else None):
        require(check["location"] not in expected_checks, "duplicate check identity")
        expected_checks[check["location"]] = check
    for check in sanity.checks(sanity_record, plan["tracks"], plan["entries"], plan["pads"], boss_encounters,
                               capability, packages, legacy_rulings=True):
        require(check["location"] not in expected_checks, "duplicate sanity identity")
        expected_checks[check["location"]] = check
    if content_pickups.enabled(plan):
        expected_checks = {c["location"]: c for c in content_pickups.omit_unrepeatable(list(expected_checks.values()))}
    if content_pickups.final_enabled(plan):
        expected_checks = {c["location"]: c for c in content_pickups.omit_final_only(list(expected_checks.values()),
                                                                                     content_pickups.enabled(plan))}
    require(used_tracks == set(tracks) and used_packages == set(packages), "unused track/package")
    if settings.get("wumpa") == "global":
        wumpa = global_wumpa_check(global_wumpa_routes(plan["tracks"], plan["entries"], plan["pads"], packages))
        if wumpa:
            require(wumpa["location"] not in expected_checks, "duplicate check identity")
            expected_checks[wumpa["location"]] = wumpa
    # Itemsanity and Hit Character (#133 PR 4d), recomputed from the layout.
    boss_hits = content_bosses.hit_routes(dict(entries=boss_entries, encounters=boss_encounters, bosses=boss_record))
    for check in content_global_checks.checks(global_checks, plan["tracks"], plan["entries"], plan["pads"], packages,
                                              boss_hits, item_boxes, customs, racer_team.spared(plan)):
        require(check["location"] not in expected_checks, "duplicate check identity")
        expected_checks[check["location"]] = check
    # Wumpa Shop slots (job J11): the last 5 x N checks, in hub and slot
    # order; each price lies in its hub's band (the draw is not recomputed).
    if shop is not None:
        shop_checks = content_wumpa.expected_checks(plan, shop)
        require(plan["checks"][-len(shop_checks):] == shop_checks, "Wumpa Shop checks are not the last checks in order")
        for check in shop_checks:
            require(check["location"] not in expected_checks, "duplicate check identity")
            expected_checks[check["location"]] = check
    require(not entries or any(p["entry_id"] is not None and p["entrance_req"] == "free" for p in pads.values()),
            "content layout has no playable starting pad")
    require(checks == expected_checks, "check registry or route ownership mismatch")
    item_plan = plan["items"]
    rows = {row["item"]: row for row in item_plan["rows"]}
    # Lettersanity modes 2 and 3 pool one copy of each letter item they use.
    letter_items = plan_letter_items(plan)
    # Pool-only packs (#133 PR 4a): one row per pack item, its count from item_packs.
    pack_rows = {pack_code(name): count for name, count in pack_counts(packs).items()}
    if "progressive_time_crates" in plan:
        pack_rows[relic_boxes.CODE] = plan["progressive_time_crates"]["levels"]
    # Character unlocks (#133 PR 4b): one row per unlock racer, or per combined item.
    pack_rows.update({pack_code(name): count for name, count in
                      (racer_item_counts(racers, capability, customs, benched) if racers else {}).items()})
    # Capability packs (#133 PR 4c): the boost and stat chains.
    pack_rows.update({pack_code(name): count for name, count in
                      content_capability.item_counts(capability, tuple(characters.racer_ids(customs, benched)),
                                                     racer_team.start_ranks(plan), combined).items()})
    pack_rows.update({pack_code(name): 1 for name in (*custom_racers.rival_items(customs), *skins.items(skin_rows))})
    # Itemsanity (#133 PR 4d): one row per weapon item.
    pack_rows.update({content_item_pool.ITEMS[name]: count
                      for name, count in content_global_checks.item_counts(global_checks).items()})
    # The five surface items are pooled together or not at all.
    surface = set(rows) & SURFACE_CODES
    require(surface in (set(), SURFACE_CODES), "the five surface items are pooled together")
    pack_rows.update(dict.fromkeys(surface, 1))
    require(len(rows) == len(item_plan["rows"]) and set(rows) == {content_item_pool.ITEMS[n] for n in content_item_pool.COUNTED_NAMES}
            | set(letter_items) | set(pack_rows), "item family registry mismatch")
    # The five-Gem guard was checked per race above. Each tier can occur
    # once per remaining race, so its total proves the all-or-none selection.
    races = relic_races(plan["entries"]) - (guarded is not None)
    if "relic_time_checks" in settings:
        require(all(relic_counts.get(tier, 0) == (races if enabled else 0)
                    for tier, enabled in settings["relic_time_checks"].items()),
                "relic tier checks do not match relic_time_checks")
    else:
        require(all(relic_counts.get(tier, 0) == min(total, races) for tier, total in relic_supply(item_plan["rows"]).items()),
                "relic tier checks do not follow the item counts")
    require(all(rows[code]["base"] == 1 and rows[code]["extra"] == 0 for code in letter_items),
            "a letter item is pooled once")
    require(all(rows[code]["base"] == count and rows[code]["extra"] == 0 for code, count in pack_rows.items()),
            "a pack, racer, capability, weapon or surface item row disagrees with its record")
    # Fixed items (one generator row 4): the ledger's locked fields are what the
    # record pins, recomputed from it.
    pins = content_fixed.plan_placements(plan)
    locked = {content_item_pool.ITEMS[name]: count for name, count in content_fixed.locked_copies(pins).items()}
    require(set(pins) <= set(checks), "a fixed item without its check")
    for row in rows.values():
        require(row["start_from_pool"] <= 10000 and row["start_additional"] <= 10000,
                "starting count exceeds the framework ItemDict bound")
        require(row["locked_selected"] == locked.get(row["item"], 0)
                and row["remaining"] == row["base"] + row["extra"] - row["start_from_pool"] - row["locked_selected"],
                "invalid remaining selected count")
        require(row["receipt_cap"] == row["base"] + row["extra"] + row["start_additional"] and
                row["requirement_ceiling"] == row["base"], "invalid receipt cap or base requirement ceiling")
    require(rows[35010014]["base"] == 4, "four base Keys are mandatory")
    require(all(rows[i]["base"] in (0, 1) for i in range(35010009, 35010014)), "base Gems are distinct colours")
    require(item_plan["coded_checks"] == len(checks) and item_plan["locked_checks"] == len(pins) and
            sum(r["remaining"] for r in rows.values()) + item_plan["filler_count"] + len(pins) == len(checks) and
            item_plan["trap_count"] <= item_plan["filler_count"], "item/check capacity mismatch")
    # Boss garages (#133 PR 6): the excluded Oxide goal check needs one filler slot.
    require(boss_record is None or boss_record["oxide_goal"] not in (content_bosses.GOAL_ANY, content_bosses.GOAL_FINAL)
            or item_plan["filler_count"] >= 1, "the Oxide goal check needs one filler slot")
    goal = plan["goal"]
    gems = [i for i in range(35010009, 35010014) if rows[i]["base"]]
    # The Gem arm counts the selected distinct base Gem colours; boss garages
    # (#133 PR 6) add the Oxide and Boss arms and allow no Gem arm.
    gem = content_bosses.gem_term_of(goal)
    require(gem is None or (gem["items"] == gems and 1 <= gem["count"] <= len(gems)),
            "goal must count selected distinct base Gem colours")
    # The Wumpa goal arm (job J11): 1 to 5000 banked fruit, last in the AND.
    require(wumpa_arm is None or (type(wumpa_arm["count"]) is int
                                  and 1 <= wumpa_arm["count"] <= content_wumpa.GOAL_MAX),
            "the Wumpa goal arm counts 1 to 5000 banked fruit")
    if boss_record is None and wumpa_arm is None:
        require(gem is not None and goal == gem, "goal must count selected distinct base Gem colours")
    else:
        try:
            want = plan_goal(boss_record, gem, wumpa_arm["count"] if wumpa_arm else 0)
        except OptionError:
            want = None
        require(goal == want, "goal does not match the bosses record and the Wumpa goal")
    # The Wumpa Shop's `excluded` supply, and a bank for the shop and goal.
    content_wumpa.check_supply(shop, item_plan, int(
        boss_record is not None and boss_record["oxide_goal"] in (content_bosses.GOAL_ANY, content_bosses.GOAL_FINAL)))
    content_wumpa.check_income(plan)
    require(not (boss_record or {}).get("gauntlet") or any(e["id"] == content_cups.gem_entry_id(PURPLE_GEM_CUP) for e in plan["entries"]),
            "bosses.gauntlet needs the Purple Gem Cup")
    require("pad_requirements" in plan or not drawn, "a stage 1 record needs the pad_requirements record")
    if "pad_requirements" in plan:
        content_requirements.check_record(plan, drawn, later, manual, [
            content_item_pool.ItemRow(name=ITEM_BY_CODE.get(r["item"], str(r["item"])), **r) for r in item_plan["rows"]],
            require)
    for rid, row in {**manual, **drawn, **later}.items():
        predicate_ = row["predicate"]
        if predicate_["op"] == "count":
            item = predicate_["item"]
            require(item in rows and ITEM_BY_CODE.get(item) in content_item_pool.COUNTED_NAMES
                    and 1 <= predicate_["count"] <= rows[item]["requirement_ceiling"],
                    f"{rid}: count rule item or count outside the base supply")
        elif predicate_["op"] == "distinct":
            # Turbo Track's vanilla five Gems, one of each colour (row 10i).
            colours = [rows[content_item_pool.ITEMS[n]]["item"] for n in warp_pad_rules.GEMS
                       if rows[content_item_pool.ITEMS[n]]["requirement_ceiling"] > 0]
            require(predicate_["items"] == colours and 1 <= predicate_["count"] <= len(colours),
                    f"{rid}: distinct rule items are not the base Gem colours, or the count is outside them")
        else:
            require(predicate_["op"] == "sum", f"{rid}: unsupported manual predicate")
            family = next((names for names in SUM_FAMILIES.values()
                           if predicate_["items"] == [rows[content_item_pool.ITEMS[n]]["item"] for n in names
                                                      if rows[content_item_pool.ITEMS[n]]["requirement_ceiling"] > 0]), None)
            require(family is not None and predicate_["items"] and
                    1 <= predicate_["count"] <= sum(rows[code]["requirement_ceiling"] for code in predicate_["items"]),
                    f"{rid}: sum rule items or count outside the base supply")
    return True


def _tracker_arrays(value, depth=0, budget=None):
    """AP room persistence stores JSON arrays as tuples; restore their JSON form.

    Keep scalar types and object keys exact so normal admission still refuses
    malformed numbers, booleans and fields. Bound this walk before copying.
    """
    if budget is None:
        budget = [0]
    budget[0] += 1
    if depth > 32 or budget[0] > 500000:
        error("content_plan: nesting/node budget")
    if type(value) in (list, tuple):
        return [_tracker_arrays(v, depth + 1, budget) for v in value]
    if type(value) is dict:
        return {k: _tracker_arrays(v, depth + 1, budget) for k, v in value.items()}
    return value


def restore(world, slot_data):
    try:
        _restore(world, slot_data)
    except OptionError as exc:
        options = slot_data.get("ctr_options")
        source = options.get("world_version") if isinstance(options, dict) else None
        source = source[:48] if isinstance(source, str) and source.isprintable() else "unknown"
        plan = slot_data.get("content_plan")
        room_format = plan.get("room_compatibility") if isinstance(plan, dict) else None
        stamp = f"room format {room_format}" if type(room_format) is int and 0 <= room_format <= 999 else "room format unknown"
        reason = str(exc).removeprefix("CTR content plan: ")
        error(f"generated with {source} ({stamp}), this build is "
              f"{world.world_version.as_simple_string()} (room format 1). {reason}")


def _restore(world, slot_data):
    co = slot_data.get("ctr_options", {})
    schema = SCHEMA
    if not isinstance(co, dict):
        error("content-plan envelope is missing or inconsistent")
    if slot_data.get("schema_version") in (18, 19) and co.get("schema_version") == slot_data["schema_version"]:
        error("this room was made for 0.3.0, open it with the 0.3.0 apworld")
    if (type(slot_data.get("schema_version")) is not int or slot_data["schema_version"] != schema or
            type(co.get("schema_version")) is not int or co["schema_version"] != schema or co.get("content_plan") is not True):
        error("content-plan envelope is missing or inconsistent")
    plan = _tracker_arrays(slot_data["content_plan"])
    validate(plan, restoring=True)
    # A tracker rebuild must retain the room's original negotiated set.
    # Recognize the complete pre-Chaos table, never copy arbitrary remote IDs.
    world._ctr_pre_chaos = slot_data.get("trap_identities") == traps.trap_identities_block(
        world.item_name_to_id, include_expanded=False)
    has_crystals=any(e['kind']=='crystal' for e in plan['entries'])
    for key,want in dict(include_battle_arenas=has_crystals,
                         include_arcade_arenas=any(e['kind']=='crystal' and e['arena_id'] in arena_content.ARCADE for e in plan['entries']),
                         crystalsanity=any(c['kind']=='crystal_pickup' for c in plan['checks'])).items():
        if has_crystals and co.get(key) is not want:
            error('Crystal option envelope disagrees with plan: '+key)
        if not has_crystals and key in co:
            error('Crystal option without selected Crystal entries: '+key)
    customs = plan.get("custom_racers", [])
    starting = co.get("starting_character")
    benched = racer_team.benched(plan)
    if type(starting) is not int or starting not in characters.racer_ids(customs, benched).values():
        error("invalid starting racer")
    if co.get("goal") != -1 or any(type(co.get(key)) is not int or co[key] != value
                                   for key, value in goal_envelope(plan).items()):
        error("goal envelope disagrees with the plan")
    check_envelope_options(co)
    if co.get("itemsanity_roll_behavior") and not plan.get("global_checks", {}).get("itemsanity"):
        error("itemsanity_roll_behavior needs Itemsanity checks.")
    check_relic_progression(co)
    check_racer_envelope(plan, co)
    check_box_envelope(plan, co)
    check_spoiler_envelope(plan, co)
    capability = plan.get("capability", {})
    content_capability.check_envelope(capability, co)
    racer_team.check_envelope(plan, co)
    racers = plan.get("racers")
    names = {**ITEM_BY_CODE, relic_boxes.CODE: relic_boxes.ITEM, **plan_letter_items(plan),
             **{code: name for name, code in (*SPOILER_PACK_CODES.items(), *custom_racers.ITEM_CODES.items(),
                                         *skins.ITEM_CODES.items())}}
    rows = tuple(content_item_pool.ItemRow(name=names[r["item"]], **r) for r in plan["items"]["rows"])
    world.ctr_content_items = content_item_pool.ItemPlan(rows, **{k: v for k, v in plan["items"].items() if k != "rows"})
    world.ctr_content_plan = plan
    world.required_client_version = (0, 6, 7)
    custom_racers.install(world, customs, benched)
    racer_team.restore(world, plan, co)
    world.ctr_starting_character = characters.racer_name(plan, starting)
    world.ctr_content_original_starts = {r.name: r.start_from_pool for r in rows if r.start_from_pool}
    world.options.start_inventory_from_pool.value = copy.deepcopy(world.ctr_content_original_starts)
    world.options.start_inventory.value = {r.name: r.start_additional for r in rows if r.start_additional}
    # The goal and the boss options (#133 PR 6) follow the plan.
    content_bosses.restore_options(world, plan)
    content_fixed.restore_options(world, plan)
    world.options.crystalsanity.value=int(any(c['kind']=='crystal_pickup' for c in plan['checks']))
    world.options.itemboxsanity.value = plan.get("sanity", {}).get("itemboxsanity", 0)
    world.options.wumpasanity.value = plan.get("sanity", {}).get("wumpasanity", 0)
    world.options.death_link.value = co.get("death_link", 0)
    # An explicit send list (#133 PR 4a) is the bits of the mask; an absent key
    # is the default, which follows death_link.
    if "death_link_send" in co:
        world.options.death_link_send.value = {key for key, bit in DL_SEND_BITS.items()
                                               if co["death_link_send"] & bit}
    else:
        # The tracking player's own YAML must not leak into a seed that omitted it.
        world.options.death_link_send.value = {"follow_death_link"}
    world.options.deathlink_amnesty.value = co.get("deathlink_amnesty", 1)
    # Optional legacy classifiers must not read the tracking player's unrelated YAML.
    # Character packs (#133 PR 4b) come from the plan and the envelope.
    world.options.character_unlocks.value = int(racers is not None)
    world.options.progressive_characters.value = int(bool(racers and racers.get("combined")))
    world.options.remove_playable_oxide.value = int(bool(racers and racers["remove_playable_oxide"]))
    world.options.racer_locked_pads.value = racers["requested_locks"] if racers else 0
    if "pad_requirements" in plan:
        world.options.warppad_unlock_requirements.value = {name: value for value, name in content_requirements.MODES.items()}[
            plan["pad_requirements"]["mode"]]
    world.options.hub_gate_requirements.value = int(hub_gates.KEY in plan)
    world.options.garage_requirements.value = {"vanilla": 1, "randomized": 2}.get(plan.get(hub_gates.GARAGE_KEY), 0)
    world.options.max_race_karts.value = max(pad.get("karts", race_grids.USUAL) for pad in plan["pads"])
    world.options.racer_locked_pads.legacy_boolean_auto = False
    world.ctr_racer_locks = plan_racer_locks(plan)
    world.ctr_racer_lock_counts = {"requested": racers["requested_locks"] if racers else 0,
                                   "eligible": len(lock_eligible(plan)) if racers else 0}
    world.options.starting_stat_class.value = co.get("starting_stat_class", 0)
    world.options.penta_stats.value = co.get("penta_stats", 0)
    world.options.editable_stats.value = co.get("stat_owner", 0) if co.get("stat_source") == characters.STAT_SOURCE_EDITABLE else 0
    # Capability packs (#133 PR 4c) come from the plan's record; Logic
    # Difficulty and Shortcut Knowledge matter only with it.
    for name, value in boost_tree.option_values(capability).items():
        getattr(world.options, name).value = value
    world.options.progressive_stats.value = capability.get("stats_mode", 0)
    if capability:
        world.options.logic_difficulty.value = capability["logic_difficulty"]
        world.options.shortcut_knowledge.value = capability["shortcut_knowledge"]
    # The plan's own check families (#133 PR 3b), for code that reads options.
    settings = plan.get("track_checks", {})
    rungs = settings.get("podium_rungs", ())
    world.options.podium_rungs.value = {key for key in world.options.podium_rungs.valid_keys
                                        if podium.RUNG_OPTION_KEYS.get(key, key) in rungs}
    world.options.wumpa_check.value = {"global": 1, "per_track": 2}.get(settings.get("wumpa"), 0)
    world.options.lettersanity.value = settings.get("lettersanity", 0)
    if "letters_per_track" in settings:
        world.options.letters_per_track.value = settings["letters_per_track"]
    world.options.relic_perfect_checks.value = int(settings.get("relic_perfect", False))
    # The recorded checks themselves retain legacy partial selections.
    timed = {c["routes"][0]["award"] for c in plan["checks"] if c["kind"] == "relic"}
    world.options.relic_time_checks.value = {tier: tier in timed for tier in content_item_pool.TIERS}
    relic_boxes.restore(world.options, plan.get("relic_boxes"))
    world.options.progressive_time_crates.value = plan.get("progressive_time_crates", {}).get("levels", 0)
    # Cups (#133 PR 5): the sweep checks and the shortened legs follow the plan.
    world.options.cup_sweep_checks.value = int(any(c["kind"] == content_cups.SWEEP_KIND for c in plan["checks"]))
    world.options.lap_completion_checks.value = int(any(c["kind"] == content_laps.KIND for c in plan["checks"]))
    world.options.cup_only_podium_rungs.value = int(content_race_routes.cup_only_on(plan["checks"]))
    # Boss cup legs carry it too (A3-6), on their own three laps.
    shortened = content_bosses.plan_shortened(plan)
    if shortened is not None:
        world.options.one_lap_cups.value = int(shortened)
    # Pool-only packs (#133 PR 4a): the ledger rows above are the items; the
    # options follow them for code that reads options.
    packs = plan.get("item_packs", {})
    world.options.progressive_starting_wumpa.value = packs.get("progressive_starting_wumpa", 0)
    world.options.turbo_grant.value = int("turbo_grant" in packs)
    world.options.tizi_helper.value = int("tizi_helper" in packs)
    # The reveal settings: a room's own record, else the two older options.
    own = plan.get(spoiler_items.KEY)
    world.options.spoiler_items.value = int(not own and "warp_pad_preview" in packs)
    for option, name in ((world.options.reveal_pad_rewards, "pads"), (world.options.reveal_box_colors, "boxes")):
        option.value = spoiler_items.VALUES.index(own[name]) if own else 0
    world.options.reveal_pickups.value = spoiler_items.VALUES.index(plan.get(spoiler_items.PICKUPS_KEY, spoiler_items.NEVER))
    world.options.color_boxes_by_item.value = 1
    world.options.hidden_mode.value = int(hidden_mode.KEY in plan)
    world.options.allow_chaos.value = int("allow_chaos" in plan)
    world.options.skin_unlocks.value = copy.deepcopy(plan.get(skins.KEY, []))
    world.options.warp_pad_item_display.value = co.get("warp_pad_item_display", 0)
    world.options.ap_item_type_colors.value = int(co.get("ap_item_type_colors", True))
    world.options.pad_approach_hints.value = int(co.get("pad_approach_hints", False))
    for key in HINT_FILTER_KEYS:
        getattr(world.options, key).value = int(co.get(key, False))
    world.options.trap_display.value = co.get("trap_display", 0)
    world._ctr_trap_display_salt = co.get("trap_display_salt")
    world.options.shop_trap_items.value = co.get("shop_trap_items", 0)
    world._ctr_shop_trap_items_salt = co.get("shop_trap_items_salt")
    # Itemsanity and Hit Character (#133 PR 4d): the plan's record, and the
    # room's encounter block verbatim (no redraw), its fallback checked against
    # the plan's unlock wins.
    global_checks = plan.get("global_checks", {})
    content_global_checks.check_encounter_block(plan, slot_data)
    # Item Box Locations (#133 PR 4e): the record's tier and the envelope's
    # colour setting.
    item_boxes = plan.get("item_boxes")
    world.options.box_locations.value = int(item_boxes is not None)
    world.options.item_box_count.value = item_boxes.get("box_count", 15) if item_boxes else 0
    if item_boxes is not None:
        world.options.shortcut_knowledge.value = item_boxes["shortcut_knowledge"]
        world.options.color_boxes_by_item.value = int(co["color_boxes_by_item"])
    world.options.itemsanity.value = int(bool(global_checks.get("itemsanity")))
    world.options.itemsanity_roll_behavior.value = co.get("itemsanity_roll_behavior", 0)
    world.options.hit_character.value = int(bool(global_checks.get("hit_character")))
    world.ctr_hit_character_encounters, world.ctr_hit_character_fallback = None, {}
    if global_checks.get("hit_character"):
        from . import hit_character
        hit_character.restore_from_wire(world, slot_data, hit_character.CONTENT_PLAN_FALLBACK_KEYS,
                                        content_global_checks.cup_indices(plan), content_bosses.identity(plan),
                                        content_bosses.seats(plan))
    # Job J11: the five Wumpa options and adventure_structure from the plan.
    content_wumpa.restore_options(world, plan)
    world.options.adventure_structure.value = int(plan.get("adventure_structure") == CTR_FIRST)
    # Row 6: the two client settings; a plan without the record has the menu's
    # default and no tracker starts.
    client = plan.get("pad_client", dict(race_type_selector="always", tracker_pad_launch=False))
    world.options.race_type_selector.value = RACE_MENU_VALUES.index(client["race_type_selector"])
    world.options.tracker_pad_launch.value = int(client["tracker_pad_launch"])
