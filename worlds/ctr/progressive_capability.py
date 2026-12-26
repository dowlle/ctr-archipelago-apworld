"""Progressive Boost / Progressive Stats item packs (issues #12, #13).

Both packs are staged, ruled shape-for-shape: `off` (no items, byte-identical
to a pre-#12/#13 seed) / `shared_global` (one set of chains for every
character) / `per_character` (a separate set of chains per racer).

ROSTER is the 16 playable racers, source-verified against
`ctr-native-ap`/`ctr-native-spike` decomp (`game/zGlobal_DATA.c`, the
`characterID_Champion` enum values across the grand-prix hub table) rather
than assumed from memory -- the project's own verify-first rule
(CTR Archipelago -- Lessons Learned #1/#16). There is no in-repo character
roster anywhere else (the character-swap feature itself is still an unfiled
parent issue), so this module is the first place one is written down; keep it
in sync if that future work settles a different canonical list.

ITEM SUPPLY AND LOGIC
---------------------
The frozen table keeps these option-created items at count 0 and classification
`useful`. `ctrAPWorld.create_item` upgrades exactly the active chains that a
seed's capability rules read to `progression`.

  * shared_global: Progressive Boost (up to 3 copies) + 3 stat chains x4
    copies (12) = up to 15 new pool items. Verified against CTR's own
    location ceiling (101 static + up to 80 podium rungs = 181; existing
    fixed item count is 99) -- fits with podium checks on, can overflow the
    101-location floor with podium fully off AND both packs maxed, so
    `raise_if_capability_items_exceed_location_supply` below guards that
    combination with a clean OptionError instead of a raw FillError.
  * per_character: 16x the shared_global pool (Boost up to 48, stats 192),
    up to 240 new items. Authored item-box locations now provide enough supply
    for rich seeds; the same live per-seed supply guard rejects combinations
    that still cannot seat the selected packs.

Slide boosts and Blue Fire can join the Boost chain or have chains of their own;
boost_tree.py has the rules and `line_items` the names.
"""
from typing import Dict, Tuple

from . import boost_tree, custom_racers

# Source-verified 16-racer roster -- see the module docstring.
ROSTER: Tuple[str, ...] = (
    "Crash Bandicoot", "Coco Bandicoot", "Polar", "Pura", "Neo Cortex",
    "N. Tropy", "Ripper Roo", "Papu Papu", "Komodo Joe", "Pinstripe",
    "Dingodile", "Tiny Tiger", "N. Gin", "Fake Crash", "Nitros Oxide",
    "Penta Penguin",
)
assert len(ROSTER) == 16

STAT_CHAINS: Tuple[str, ...] = (
    "Progressive Top Speed", "Progressive Acceleration", "Progressive Turning",
)
STAT_COPIES_PER_CHAIN = 4  # five-rank ladder (VERY LOW..VERY HIGH), 08-07 ruling

BOOST_CHAIN = "Progressive Boost"
#: Slide boosts and Blue Fire with items of their own (boost_tree.py).
SLIDE_CHAIN = "Progressive Powerslide"
FIRE_CHAIN = "Progressive Blue Fire"

# One combined chain per racer (`progressive_characters`): it replaces the racer's
# unlock item and Progressive Boost items. The first copy makes a racer playable
# and each further one is a boost rank. The starting racer, who is playable
# already, gets a boost rank from every copy.
COMBINED_FEATURE = "combined_racers_v1"
COMBINED_CODE_BASE = 35010217


def boost_item_name(character: str = None) -> str:
    return BOOST_CHAIN if character is None else f"{BOOST_CHAIN} ({character})"


def combined_item_name(character: str) -> str:
    return f"Progressive {character}"


def stat_item_name(chain: str, character: str = None) -> str:
    assert chain in STAT_CHAINS
    return chain if character is None else f"{chain} ({character})"


# Per-character item names, built once. `gate_satisfied` runs inside AP's fill
# sweep and re-derived these f-strings 14.3 million times on one archived
# timing-out seed (2026-08-16 fuzz receipt, seed 1508); the tables make that a
# dict lookup. Same strings as the two helpers above, which stay the public
# spelling for every caller outside the hot loop.
BOOST_NAME_BY_CHARACTER: Dict[str, str] = {
    character: boost_item_name(character) for character in ROSTER + custom_racers.NAMES
}
STAT_NAME_BY_CHARACTER: Dict[str, Dict[str, str]] = {
    character: {chain: stat_item_name(chain, character) for chain in STAT_CHAINS}
    for character in ROSTER + custom_racers.NAMES
}
COMBINED_NAME_BY_CHARACTER: Dict[str, str] = {
    character: combined_item_name(character) for character in ROSTER + custom_racers.NAMES
}
#: The originals' combined items; a custom racer's is in their own block.
COMBINED_CODES: Dict[str, int] = {
    combined_item_name(character): COMBINED_CODE_BASE + slot for slot, character in enumerate(ROSTER)}
SLIDE_NAME_BY_CHARACTER: Dict[str, str] = {
    character: f"{SLIDE_CHAIN} ({character})" for character in ROSTER + custom_racers.NAMES
}
FIRE_NAME_BY_CHARACTER: Dict[str, str] = {
    character: f"{FIRE_CHAIN} ({character})" for character in ROSTER + custom_racers.NAMES
}
#: Each line's shared item, then one per original.
TREE_CODES: Dict[str, int] = {
    name: base + slot for base, shared, own in ((35010233, SLIDE_CHAIN, SLIDE_NAME_BY_CHARACTER),
                                                (35010250, FIRE_CHAIN, FIRE_NAME_BY_CHARACTER))
    for slot, name in enumerate((shared, *map(own.get, ROSTER)))}
SHARED_STAT_NAME: Dict[str, str] = {chain: chain for chain in STAT_CHAINS}


def combined(world) -> bool:
    """Whether this seed has combined racer items. They need Character Unlocks and
    per-character boost (forced_options.raise_if_combined_items_impossible)."""
    option = getattr(world.options, "progressive_characters", None)
    return bool(option is not None and option.value)


def line_items(tree, character: str, one_chain: bool = False):
    """The (Boost, slide, Blue Fire) item names that count for a racer, None
    where the seed has no such items."""
    def of(mode, shared, own):
        return shared if mode == boost_tree.SHARED else own[character] if mode == boost_tree.PER_RACER else None
    return (of(tree.boost, BOOST_CHAIN, COMBINED_NAME_BY_CHARACTER if one_chain else BOOST_NAME_BY_CHARACTER),
            of(tree.slides, SLIDE_CHAIN, SLIDE_NAME_BY_CHARACTER), of(tree.fire_tree, FIRE_CHAIN, FIRE_NAME_BY_CHARACTER))


def created_item_counts(world) -> Dict[str, int]:
    """{item name: count to create THIS seed} for both ownership modes. With
    combined items the boost chains are part of those (content_plan.racer_item_counts).
    A teammate's stat chain is shorter by their starting rank (racer_team.py), a
    shared one by the lowest of the four."""
    o = world.options
    ranks = getattr(world, "ctr_start_ranks", {})
    racers = getattr(world, "ctr_racers", ROSTER)
    out: Dict[str, int] = {}
    tree = boost_tree.of_options(o)
    lines = [line_items(tree, character) for character in racers]
    for place, copies in enumerate((0 if combined(world) else tree.line, tree.most, tree.stages)):
        out.update({names[place]: copies for names in lines if names[place] and copies})
    if o.progressive_stats.value == 1:  # shared_global
        for chain in STAT_CHAINS:
            out[stat_item_name(chain)] = STAT_COPIES_PER_CHAIN - min((row[chain] for row in ranks.values()), default=0)
    elif o.progressive_stats.value == 2:  # per_character
        for character in racers:
            for chain in STAT_CHAINS:
                out[stat_item_name(chain, character)] = STAT_COPIES_PER_CHAIN - ranks.get(character, {}).get(chain, 0)
    return out


def gate_satisfied(world, state, player, *, boost_min: int = 0,
                   stat_mins: Dict[str, int] = None,
                   required_character: str = None) -> bool:
    """Evaluate one capability gate under the #252 single-racer ruling.

    A locked gate tests only its required racer. An unlocked gate existentially
    tests every currently driveable racer. All boost and stat requirements are
    checked inside that single racer iteration, so they cannot be split across
    characters.

    SHARED-MODE COLLAPSE. When neither pack is `per_character`, every candidate
    reads the SAME item names, so all iterations are identical evaluations. The existential then collapses to "the shared counts hold" AND
    "some candidate is driveable" -- and the starting character is never skipped
    by the unlock filter, so an unlocked gate always has one. Evaluating the
    counts once is an identity, not a relaxation: the loop below returns exactly
    the same answer. It matters because this function is on AP's fill sweep.
    Starting ranks differ per racer, so a stat gate of a team that has them takes
    the loop.
    """
    from . import characters

    stat_mins = stat_mins or {}
    tree = boost_tree.of_options(world.options)
    stats_mode = int(world.options.progressive_stats.value)
    check_boost = bool(boost_min and tree.ranked)
    needs = tree.needs(boost_min) if check_boost else ()
    check_stats = bool(stats_mode and stat_mins)

    if not check_boost and not check_stats:
        # Nothing to test per racer; the loop below would return True on its
        # first driveable candidate, and the start racer always is one.
        if required_character is None:
            return True

    unlocks_on = characters.unlocks_enabled(world)
    start = world.ctr_starting_character
    one_chain = combined(world)
    ranks = getattr(world, "ctr_start_ranks", {}) if check_stats else {}

    if required_character is None and not tree.per_racer and stats_mode != 2 and not ranks:
        if any(need and state.count(name, player) < need for name, need in zip(line_items(tree, start), needs)):
            return False
        if check_stats:
            for chain, minimum in stat_mins.items():
                if state.count(SHARED_STAT_NAME[chain], player) < minimum:
                    return False
        return True

    candidates = ((required_character,) if required_character is not None
                  else getattr(world, "ctr_racers", ROSTER))
    for character in candidates:
        if unlocks_on and character != start \
                and not state.has(characters.unlock_item_name(character, one_chain), player):
            continue

        if check_boost:
            boost, slides, fire = line_items(tree, character, one_chain)
            # The first combined copy is the unlock.
            if (needs[0] and state.count(boost, player) < needs[0] + (one_chain and character != start)
                    or needs[1] and state.count(slides, player) < needs[1]
                    or needs[2] and state.count(fire, player) < needs[2]):
                continue

        stats_ok = True
        if check_stats:
            names = (STAT_NAME_BY_CHARACTER[character]
                     if stats_mode == 2 else SHARED_STAT_NAME)
            own = ranks.get(character)
            for chain, minimum in stat_mins.items():
                if state.count(names[chain], player) + (own[chain] if own else 0) < minimum:
                    stats_ok = False
                    break
        if stats_ok:
            return True
    return False


def unlock_items_are_logic_inputs(world) -> bool:
    """Whether per-character gates can make racer ownership progression."""
    if not getattr(world, "ctr_starting_character", None):
        return False
    if not bool(world.options.character_unlocks.value):
        return False
    tree = boost_tree.of_options(world.options)
    if boost_tree.PER_RACER in (tree.boost, tree.slides):
        return True  # static USF finish gates always read boost
    if tree.fire_tree == boost_tree.PER_RACER and fire_is_read(world):
        return True
    # Shared stats too, when the racers of a team start on different ranks.
    return ((int(world.options.progressive_stats.value) == 2 or bool(getattr(world, "ctr_start_ranks", {}))) and
            (relic_stats(world) or (bool(world.options.box_locations.value)
                                    and int(world.options.shortcut_knowledge.value) == 2)))


def fire_is_read(world):
    """Does a check of this seed need Blue Fire?"""
    plan = getattr(world, "ctr_content_plan", None) or {}
    return any(check.get("boost", 0) > boost_tree.USF for check in plan.get("checks", ()))


def boost_is_progression(world, name) -> bool:
    """Is `name` a boost, slide or Blue Fire item that this seed's logic reads?"""
    from . import characters
    tree = boost_tree.of_options(world.options)
    lines = [line_items(tree, character, combined(world)) for character in characters.racers(world)]
    return (any(name in names[:2] for names in lines)
            or any(name == names[2] for names in lines) and fire_is_read(world))


def relic_stats(world):
    plan = getattr(world, "ctr_content_plan", None) or {}
    return bool(plan.get("capability", {}).get("relic_ranks") and
                any(c.get("stats") and c["kind"] in ("perfect", "relic") for c in plan["checks"]))
