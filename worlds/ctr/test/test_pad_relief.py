"""Dropping one racer lock when a racer's unlock fits on no check open at the
start (pad_relief, ruling 2026-12-26).

The fixture is a nightly YAML whose open checks nearly all have a route on a
racer-locked pad. AP seed 499443912 failed on it with "No more spots to place 1
items ... Coco Bandicoot"."""
import copy
import random
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

import yaml

from BaseClasses import CollectionState, MultiWorld
from Fill import distribute_items_restrictive
from worlds.AutoWorld import call_all

from .. import content_plan, ctrAPWorld, pad_relief
from .test_racer_progression import compare
from .test_racer_team import TeamBase, wire_of
from .test_start_opener import generate

FIXTURE = Path(__file__).parent / "fixtures" / "racer_unlock_fits_nowhere.yaml"
SEEDS = {10: "pad:1", 14: "pad:11", 209: "pad:7"}


def fixture():
    return yaml.safe_load(FIXTURE.read_text())[ctrAPWorld.game]


def before(seed):
    """The slot as pad_relief finds it."""
    with mock.patch.object(pad_relief, "relieve"):
        world = generate(fixture(), seed, until="generate_basic")
        call_all(world.multiworld, "pre_fill")
    return world


def two_slots(seed):
    mw = MultiWorld(2)
    mw.game = {p: ctrAPWorld.game for p in (1, 2)}
    mw.player_name = {1: "Locked", 2: "Plain"}
    mw.set_seed(seed)
    mw.seed_name = str(seed)
    slots = {1: fixture(), 2: {}}
    args = Namespace()
    for name, cls in ctrAPWorld.options_dataclass.type_hints.items():
        setattr(args, name, {p: cls.from_any(copy.deepcopy(slots[p].get(name, cls.default))) for p in (1, 2)})
    mw.set_options(args)
    mw.state = CollectionState(mw)
    for step in ("generate_early", "create_regions", "create_items", "set_rules", "connect_entrances", "generate_basic"):
        call_all(mw, step)
    return mw


class TestDroppedLock(TeamBase):
    def test_one_lock_goes_and_the_unlock_fits(self):
        for seed, pad_id in SEEDS.items():
            with self.subTest(seed=seed):
                world = before(seed)
                locks, wire = dict(world.ctr_racer_locks), wire_of(world)
                names = pad_relief._stranded(world)
                self.assertIn(locks[pad_id], names)
                draw = world.random.getstate()
                pad_relief.relieve(world)
                self.assertEqual(world.random.getstate(), draw)
                self.assertEqual(world.ctr_racer_locks, {p: r for p, r in locks.items() if p != pad_id})
                self.assertLess(len(pad_relief._stranded(world)), len(names))
                # Only that lock and the lock count differ in the plan.
                plan = copy.deepcopy(wire["content_plan"])
                next(pad for pad in plan["pads"] if pad["id"] == pad_id)["racer_lock"] = None
                plan["racers"]["requested_locks"] = len(locks) - 1
                self.assertEqual(wire_of(world)["content_plan"], plan)
                self.check(world)

    def test_the_seed_fills_and_the_logic_matches_the_room(self):
        for seed, pad_id in SEEDS.items():
            with self.subTest(seed=seed):
                world = generate(fixture(), seed)
                self.assertNotIn(pad_id, world.ctr_racer_locks)
                self.assertTrue(world.multiworld.fulfills_accessibility())
                self.assertTrue(world.multiworld.can_beat_game())
                self.assertGreater(compare(world.multiworld, random.Random(seed), 12), 0)

    def test_a_rebuild_of_an_unchanged_plan_changes_no_answer(self):
        world = before(10)
        mw, rng = world.multiworld, random.Random(10)
        wire, regions = wire_of(world), list(mw.get_regions(1))
        items = [item for item in mw.itempool if item.advancement]
        states = []
        for part in (0, .2, .5, .8, 1):
            state = CollectionState(mw)
            for item in items:
                if rng.random() < part:
                    state.collect(item, True)
            states.append(state)

        def answers():
            for state in states:
                state.stale[1] = True
            return [[loc.can_reach(state) for loc in mw.get_locations(1)] for state in states]

        first, goal = answers(), mw.completion_condition[1]
        pad_relief.rebuild_rules(world)
        self.assertEqual(answers(), first)
        self.assertEqual(wire_of(world), wire)
        self.assertEqual(list(mw.get_regions(1)), regions)
        self.assertIs(mw.completion_condition[1], goal)
        self.assertTrue(pad_relief._rules_untouched(world))


class TestLeftAlone(unittest.TestCase):
    def test_a_slot_where_every_unlock_fits(self):
        world = before(9)
        self.assertEqual(pad_relief._stranded(world), [])
        with mock.patch.object(pad_relief, "_drop_lock") as drop:
            pad_relief.relieve(world)
        drop.assert_not_called()

    def test_a_pad_with_a_manual_rule_keeps_its_lock(self):
        world = before(10)
        names = pad_relief._stranded(world)
        pad = pad_relief._best_lock(world, names)
        self.assertEqual(pad["id"], SEEDS[10])
        plan = world.ctr_content_plan
        plan["requirements"].append({"id": f"manual:{content_plan.pad_physical(pad)}", "predicate": {"op": "true"}})
        other = pad_relief._best_lock(world, names)
        self.assertNotEqual(other and other["id"], pad["id"])

    def test_rules_another_world_wrapped(self):
        world = before(10)
        location = next(iter(world.multiworld.get_locations(1)))
        rule = location.access_rule
        location.access_rule = lambda state: rule(state)
        locks = dict(world.ctr_racer_locks)
        pad_relief.relieve(world)
        self.assertEqual(world.ctr_racer_locks, locks)

    def test_measuring_leaves_the_slot_as_it_was(self):
        world = before(10)
        wire, locks = wire_of(world), world.ctr_racer_locks
        pad_relief._best_lock(world, pad_relief._stranded(world))
        self.assertIs(world.ctr_racer_locks, locks)
        self.assertEqual(wire_of(world), wire)
        self.assertTrue(pad_relief._rules_untouched(world))


class TestTwoSlots(unittest.TestCase):
    def test_the_other_slot_keeps_its_plan_and_rules(self):
        for seed in range(1, 40):
            mw = two_slots(seed)
            plain, rules = wire_of(mw.worlds[2]), [loc.access_rule for loc in mw.get_locations(2)]
            locks = dict(mw.worlds[1].ctr_racer_locks)
            call_all(mw, "pre_fill")
            if mw.worlds[1].ctr_racer_locks != locks:
                break
        else:
            self.fail("no seed dropped a lock")
        self.assertEqual(wire_of(mw.worlds[2]), plain)
        self.assertEqual([loc.access_rule for loc in mw.get_locations(2)], rules)
        distribute_items_restrictive(mw)
        call_all(mw, "post_fill")
        self.assertTrue(mw.fulfills_accessibility())
        self.assertGreater(compare(mw, random.Random(1), 8), 0)


if __name__ == "__main__":
    unittest.main()
