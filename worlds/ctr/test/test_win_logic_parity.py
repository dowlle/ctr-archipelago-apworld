"""Helpers for the `win_logic` parity tests (test_content_plan_row6,
test_win_logic_ut): `WireEvaluator`, a reference evaluator of the slot_data
block written from the wire schema with native's inputs only (received counts
by AP item id, three `ctr_options` scalars and the bosses-won tally), and the
seed and state builders.

Race-loss DeathLink stakes (Contract 7m, `SCHEMA.md`). The original random
option parity run over normal seeds went with the original generator in one
generator row 12; the plan's parity runs in test_content_plan_row6.
"""
import collections
import copy
import json
import os
import random
from typing import Dict

from BaseClasses import CollectionState
from Options import OptionError
from . import setup_multiworld

from .. import ctrAPWorld
from ..characters import ROSTER_CHARACTER_ID, unlock_item_name
from ..progressive_capability import BOOST_CHAIN, boost_item_name
from ..win_logic import wire_size

STEPS = ("generate_early", "create_regions", "create_items", "set_rules")
PLAYER = 1
N_SEEDS = int(os.environ.get("CTR_WIN_LOGIC_SEEDS", "150"))
CHUNKS = 10
STATES_PER_SEED = 40
BOSS_FLAGS = ("Ripper Roo Boss Race Won", "Papu Papu Boss Race Won",
              "Komodo Joe Boss Race Won", "Pinstripe Boss Race Won")

#: Every logic-relevant option, drawn as `random` per seed (the research 02
#: prototype set plus the remaining rule inputs).
RANDOM_OPTS = (
    "progressive_boost", "progressive_boost_blue_fire", "progressive_stats",
    "logic_difficulty", "itemsanity", "lettersanity", "letters_per_track",
    "racer_locked_pads", "character_unlocks", "warppad_unlock_requirements",
    "shortcut_knowledge", "oxide_goal", "bosses_required_goal",
    "gems_required_goal", "oxide_final_challenge_unlock", "oxide_final_track",
    "cortex_vortex_track", "slide_coliseum_races", "turbo_track_races",
    "include_gem_cups", "randomize_gem_cup_tracks", "include_battle_arenas",
    "two_stage_density", "requirement_variety", "relic_perfect_checks",
    "warp_pad_shuffle_grouping", "box_locations", "shuffle_keys",
    "shuffle_gems", "sapphire_relic_count", "gold_relic_count",
    "platinum_relic_count", "podium_placement_checks", "hit_character",
    "oxide_1_optional", "remove_playable_oxide",
)

_TOKEN_IDS_NO_PURPLE = (35010004, 35010005, 35010006, 35010007)
# Contract section 2: (type, colour) -> the item ids a Req counts.
_TOKENS = (35010004, 35010005, 35010006, 35010007, 35010008)
_RELICS = (35010001, 35010002, 35010003)
_GEMS = (35010009, 35010010, 35010011, 35010012, 35010013)


class MalformedBlock(AssertionError):
    """The block breaks SCHEMA.md; native refuses the whole block."""


def _req_ids(rtype, colour):
    """SCHEMA.md `req`: types 3 and 5 name one colour 0..4; type 4 one tier
    0..2 or the legacy -1 (Sapphire). Any other colour on those types makes
    the block malformed (native refuses it)."""
    if rtype == 1:
        return (35010000,)
    if rtype == 2:
        return (35010014,)
    if rtype in (3, 5):
        if not 0 <= colour <= 4:
            raise MalformedBlock(f"req type {rtype} colour {colour}")
        return ((_TOKENS if rtype == 3 else _GEMS)[colour],)
    if rtype == 4:
        if not -1 <= colour <= 2:
            raise MalformedBlock(f"req type 4 tier {colour}")
        return (_RELICS[max(colour, 0)],)
    return {6: _TOKENS, 7: _RELICS, 8: _GEMS}[rtype]


class WireEvaluator:
    """Evaluates `win_logic` version 1 exactly as SCHEMA.md specifies, from
    native's inputs only."""

    def __init__(self, block, ctr_options, received: Dict[int, int],
                 bosses_won: int, item_ids: Dict[str, int]):
        """`received`: native's tally, `_received` of the server's entries."""
        assert block["version"] in (1, 2)
        self.block = block
        self.received = received
        self.start_table = {}
        for key, n in block["start"].items():
            if not (key.isdigit() and key[0] != "0") or type(n) is not int or n < 1:
                raise MalformedBlock(f"start {key!r}: {n!r}")
            self.start_table[int(key)] = n
        self.bosses_won = bosses_won
        self.boost_mode = int(ctr_options.get("boost_mode", ctr_options.get("progressive_boost", 0)))
        self.start = int(ctr_options["starting_character"])
        self.unlocks = bool(ctr_options["character_unlocks"])
        by_id = {cid: name for name, cid in ROSTER_CHARACTER_ID.items()}
        self.unlock_id = {cid: item_ids[unlock_item_name(n)] for cid, n in by_id.items()}
        self.boost_id = {cid: item_ids[boost_item_name(n)] for cid, n in by_id.items()}
        self.shared_boost = item_ids[BOOST_CHAIN]
        self.used = collections.Counter()

    def count(self, item_id):
        """SCHEMA.md "Received count": the tally plus the `start` table."""
        return self.received.get(item_id, 0) + self.start_table.get(item_id, 0)

    def in_logic(self, location_id: int) -> bool:
        entry = self.block["checks"][str(location_id)]
        return (self.eval(self.block["regions"][entry["region"]])
                and self.eval(entry["rule"]))

    def _driveable(self, c):
        return c == self.start or not self.unlocks or self.count(self.unlock_id[c]) >= 1

    def _boost_ok(self, c, boost):
        if boost == 0 or self.boost_mode == 0:
            return True
        n = (self.count(self.shared_boost) if self.boost_mode == 1
             else self.count(self.boost_id[c]))
        return n >= boost

    def eval(self, t) -> bool:
        if t is True or t is False:
            return t
        tag = t[0]
        self.used[tag] += 1
        if tag == "all":
            return all(self.eval(c) for c in t[1:])
        if tag == "any":
            return any(self.eval(c) for c in t[1:])
        if tag == "req":
            _, rtype, count, colour = t
            assert 1 <= rtype <= 8
            return sum(self.count(i) for i in _req_ids(rtype, colour)) >= count
        if tag == "tokens_no_purple":
            return sum(self.count(i) for i in _TOKEN_IDS_NO_PURPLE) >= t[1]
        if tag == "items":
            _, mode, count, ids = t
            assert ids and len(set(ids)) == len(ids)
            if mode == "sum":
                return sum(self.count(i) for i in ids) >= count
            assert mode == "distinct"
            return sum(1 for i in ids if self.count(i) >= 1) >= count
        if tag == "cap":
            _, boost, racer, *extension = t
            if extension:
                assert len(extension) in (1, 2) and type(extension[0]) is int and 0 <= extension[0] <= 2
                profile = extension[1] if len(extension) == 2 else 1
                ranks = {1:(1,1,1), 2:(1,1,0), 3:(2,2,1), 4:(3,3,2), 5:(1,1,2)}[profile]
                if extension[0]:
                    return any(self._driveable(c) and self._boost_ok(c, boost)
                               and all(self.count((35010027 if extension[0] == 1 else self.boost_id[c]) + n) >= ranks[n-1]
                                       for n in (1, 2, 3))
                               for c in ([racer] if racer >= 0 else range(16)))
            if racer >= 0:
                return self._driveable(racer) and self._boost_ok(racer, boost)
            if boost == 0 or self.boost_mode == 0:
                return True
            return any(self._driveable(c) and self._boost_ok(c, boost)
                       for c in range(16))
        if tag == "bosses":
            return self.bosses_won >= t[1]
        if tag == "families":
            held = sum(1 for fam in self.block["families"]
                       if any(self.count(i) >= 1 for i in fam))
            return held >= t[1]
        if tag == "ref":
            return self.in_logic(t[1])
        raise AssertionError(f"unknown tag {tag!r}")


def _pick(rng, cls):
    """A concrete random value for one option class, drawn from `rng` so a
    failing draw is reproducible (the "random" option string resolves through
    the unseeded global RNG)."""
    from Options import Choice, Range, Toggle
    if issubclass(cls, Toggle):
        return rng.random() < 0.5
    if issubclass(cls, Choice):
        return rng.choice(sorted(cls.name_lookup.values()))
    if issubclass(cls, Range):
        return rng.randint(cls.range_start, cls.range_end)
    return cls.default


def _random_options(rng):
    from ..Options import ctrAPOptions
    hints = ctrAPOptions.type_hints
    opts = {k: _pick(rng, hints[k]) for k in RANDOM_OPTS}
    opts["accessibility"] = "minimal"  # rules do not read it; raises the valid rate
    if rng.random() < 0.25:
        from ..custom_packages import BABY_T_PARK_CURRENT
        entry = copy.deepcopy(BABY_T_PARK_CURRENT)
        entry["modes"] = {"ctr_challenge": rng.random() < 0.7}
        opts["custom_tracks"] = {"baby-t-park": entry}
    return opts


START_LOCATION = -2  # MultiServer: start inventory is NetworkItem(id, -2, 0)


def _player_items(mw):
    """Every item this slot can receive during play: the pool and the items
    locked onto locations (vanilla-pinned Purple tokens, Gems, ...), whatever
    their classification, as (item, server location). Pool items are not
    placed yet; any found location is positive, so 1 stands in for it. The
    start inventory is not here: the server always sends it (`_start_entries`)
    and every `CollectionState` already holds it."""
    items = [(it, 1) for it in mw.itempool if it.player == PLAYER]
    items += [(loc.item, int(loc.address)) for loc in mw.get_locations()
              if loc.item is not None and loc.item.player == PLAYER
              and loc.address is not None]
    return items


def _start_entries(mw):
    """The start inventory exactly as MultiServer sends it: every precollected
    item with a code, as (id, -2, flags 0), whatever its classification."""
    return [(int(it.code), START_LOCATION, 0)
            for it in mw.precollected_items[PLAYER] if it.code is not None]


def _received(entries):
    """Native's tally from ReceivedItems entries (id, location, flags): only
    progression-flagged copies off location -2 (SCHEMA.md "Received count").
    The block's `start` table supplies the start inventory."""
    out = collections.Counter()
    for item_id, location, flags in entries:
        if location != START_LOCATION and flags & 0b001:
            out[item_id] += 1
    return out


def _states(mw, rng, n):
    """(Archipelago state, native's tally) pairs. The state is a fresh
    `CollectionState`, which holds the precollected items, plus the chosen
    advancement copies, as collection does. Native's entries are the start
    inventory as the server sends it plus the chosen copies with their own
    flags."""
    items = _player_items(mw)
    start = _start_entries(mw)
    events = [loc.item.name for loc in mw.get_locations(PLAYER)
              if loc.item is not None and loc.address is None]

    def build(chosen, chosen_events):
        state = CollectionState(mw)
        for it, _ in chosen:
            if it.advancement:
                state.add_item(it.name, PLAYER)
        for name in chosen_events:
            state.add_item(name, PLAYER)
        entries = start + [(int(it.code), loc, it.flags)
                           for it, loc in chosen if it.code is not None]
        return state, _received(entries)

    yield build([], [])
    yield build(items, events)
    for _ in range(n):
        p = rng.choice((0.15, 0.35, 0.6, 0.85))
        yield build([it for it in items if rng.random() < p],
                    [name for name in events if rng.random() < 0.5])

