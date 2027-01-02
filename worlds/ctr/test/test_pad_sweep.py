"""Locked pads through PlanReach's production sweep.

The opening search reads `_sweep` and `room`. `_pad_open` answers for one pad and
only tests call it, so a lock has to be tested on the checks a sweep opens.
"""
import unittest
from unittest import mock

from .. import content_opening, tizi_madness
from ..characters import lock_item_name
from . import test_tizi_madness as tizi
from .test_content_plan import make_world

LOCKS = dict(progressive_boost="per_character", character_unlocks=True, racer_locked_pads=8)
SEED = 1


def unused(*_args):
    raise AssertionError("the production sweep does not read _pad_open")


def plenty(reach, without=None):
    """More copies than any gate asks of every ledger item, but none of `without`."""
    held = {row.item: 40 for row in reach.rows}
    if without is not None:
        assert without in held
        held[without] = 0
    return held


def reach_of(world):
    reach = content_opening.plan_reach(world, world.ctr_content_plan)
    reach.rows = world.ctr_content_items.rows
    return reach


def codes_on(reach, pad_id, every):
    """Modelled checks with every (or any) route on this pad."""
    test = all if every else any
    return {code for code, _spot, _floor, routes in reach.checks
            if routes and test(route["own_pad_id"] == pad_id for _own, _later, route, _spend in routes)}


@mock.patch.object(content_opening.PlanReach, "_pad_open", unused)
class TestRacerLockedPads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = make_world(dict(LOCKS), seed=SEED, stop_before="create_regions")
        cls.plan = cls.world.ctr_content_plan
        cls.locked = [pad for pad in cls.plan["pads"] if pad["racer_lock"] is not None]

    def test_the_sweep_needs_each_pads_racer(self):
        reach = reach_of(self.world)
        self.assertTrue(self.locked)
        opened = reach._sweep(plenty(reach))
        for pad in self.locked:
            name = lock_item_name(self.plan, pad["racer_lock"])
            with self.subTest(pad=pad["id"], racer=name):
                own = codes_on(reach, pad["id"], every=True)
                self.assertTrue(own)
                self.assertLessEqual(own, opened)
                without = reach._sweep(plenty(reach, reach.code[name]))
                self.assertFalse(own & without)
                # Nothing beyond the pads locked to this racer shuts.
                same = [p["id"] for p in self.locked if p["racer_lock"] == pad["racer_lock"]]
                self.assertLessEqual(opened - without,
                                     set().union(*(codes_on(reach, pad_id, every=False) for pad_id in same)))

    def test_room_with_the_real_pool_drops_without_the_racer(self):
        reach = reach_of(self.world)
        pool = [name for name, count in sorted(reach.pool.items()) for _ in range(count)]
        full = reach.room(tuple(pool))
        for pad in self.locked:
            name = lock_item_name(self.plan, pad["racer_lock"])
            with self.subTest(pad=pad["id"], racer=name):
                self.assertIn(name, pool)
                self.assertLess(reach.room(tuple(n for n in pool if n != name)), full)

    def test_the_check_notices_a_sweep_that_forgets_the_lock(self):
        door = content_opening.PlanReach._door
        with mock.patch.object(content_opening.PlanReach, "_door",
                               lambda reach, pad: door(reach, dict(pad, racer_lock=None))):
            broken = reach_of(self.world)
        for pad in self.locked:
            racer = broken.code[lock_item_name(self.plan, pad["racer_lock"])]
            self.assertTrue(codes_on(broken, pad["id"], every=True) & broken._sweep(plenty(broken, racer)))


@mock.patch.object(tizi_madness, "EXCLUDE_FROM_ALL_SEEDS", False)
@mock.patch.object(content_opening.PlanReach, "_pad_open", unused)
class TestMaskPad(unittest.TestCase):
    def test_the_sweep_keeps_a_tizi_madness_pad_closed_without_the_mask(self):
        # The seed of test_tizi_madness.TestOpeningEstimate.
        world = tizi.world_with(tizi.tizi_descriptor(), "hard", itemsanity=True)
        reach = reach_of(world)
        pad = next(p for p in world.ctr_content_plan["pads"] if reach.mask_gates.region(p["entry_id"]))
        own = codes_on(reach, pad["id"], every=True)
        self.assertTrue(own)
        self.assertTrue(own & reach._sweep(plenty(reach)))
        self.assertFalse(own & reach._sweep(plenty(reach, reach.mask)))


if __name__ == "__main__":
    unittest.main()
