"""The opening search's sweeps: the same answers as reading the plan check by
check, and a bounded amount of work for each.

The PR-tier fuzz (2026-12-29) killed cases 3771, 4147 and 4376 after 120 s. No
draw of theirs fits its fixed Keys, so 65 layouts are each searched to the probe
limit, and every probe used to walk all checks, pads and requirements again.
"""
import random
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import yaml

from .. import box_spots, content_opening, content_plan, tizi_madness
from ..characters import lock_item_name
from . import test_tizi_madness as tizi
from .test_content_opening import LETTERS, TIGHT
from .test_content_plan import make_world

#: Fuzz case: its reproduction seed.
TIMEOUTS = {3771: 337480683, 4147: 664418413, 4376: 533869553}


def fixture(case):
    path = Path(__file__).parent / "fixtures" / f"opening_timeout_{case}.yaml"
    return yaml.safe_load(path.read_text())["Crash Team Racing"]


def plain_open(reach, held):
    """The open codes, from each check's own routes and nothing worked out ahead."""
    def has(item, copies=1):
        return held.get(item, 0) >= copies

    def met(requirement):
        return content_opening.term_met(reach.req[requirement], held)

    def mask(needed):
        return not needed or (reach.mask is not None and has(reach.mask))

    def region(own):
        if own in reach.pads:
            pad = reach.pads[own]
            lock = None if pad["racer_lock"] is None else reach.code.get(lock_item_name(reach.plan, pad["racer_lock"]))
            return (pad["entry_id"] is not None and met(pad["entrance_req"]) and (lock is None or has(lock))
                    and mask(reach.mask_gates.region(pad["entry_id"]))
                    and all(met(gate["requirement_id"]) for gate in pad["mode_gates"][:1]))
        encounter = reach.encounters[own]
        return (met(reach.pads[encounter["pad_id"]]["entrance_req"]) and met(encounter["requirement_id"])
                and mask(reach.mask_gates.region(encounter["entry_id"])))

    def paid(spend):
        return all(has(item, copies) for item, copies in spend)

    def later_open(pad_id, mode, first):
        gates = reach.pads[pad_id]["mode_gates"]
        won = reach.first.get(pad_id, ())
        return (all(met(gate["requirement_id"]) for gate in gates if gate["mode"] == mode and gate["stage"] == 2)
                and (not won or any(code in first for code in won)))

    regions = {own: region(own) for own in (*reach.pads, *reach.encounters)}

    def route_open(code, row, first):
        own, late, route, spend = row
        if late and (first is None or not later_open(route["own_pad_id"], route["mode"], first)):
            return False
        needs_mask = route.get(box_spots.MASK_BOOST_KEY) or reach.mask_gates.route(route)
        return (regions[own] and paid(spend) and mask(needs_mask)
                and all(has(reach.code.get(name)) for name in reach.letters.get(code, ())))

    def codes(first):
        return {code for code, _spot, _floor, routes in reach.checks
                if routes is not None and any(route_open(code, row, first) for row in routes)}

    first = codes(None)
    opened = codes(first)
    opened -= {code for code, trophy in reach.merged.items() if trophy not in opened}
    if any(regions[way["own_pad_id"]] and paid(way["spend"]) and mask(way.get("mask"))
           and (not way["later"] or later_open(way["own_pad_id"], way["mode"], first)) for way in reach.income):
        opened |= {code for code, _spot, need, routes in reach.checks
                   if routes is None and has(reach.code.get("Key"), need[0]) and met(need[1])}
    return opened


def plain_sweep(reach, held):
    waiting = dict(reach.pins)
    while True:
        opened = plain_open(reach, held)
        gained = [code for code in waiting if code in opened]
        if not gained:
            return opened
        for code in gained:
            item = waiting.pop(code)
            held[item] = held.get(item, 0) + 1


def draw(options, seed):
    """(world, the best of its first two draws), without the full redraw budget."""
    with mock.patch.object(content_plan, "OPENING_REDRAWS", 1):
        world = make_world(options, seed=seed, stop_before="create_regions")
    return world, world.ctr_content_plan


class TestSameAnswers(unittest.TestCase):
    def assert_same(self, world, plan, seed=3):
        reach = content_opening.plan_reach(world, plan)
        copies = [name for name, count in sorted(reach.pool.items()) for _ in range(count)]
        gates = content_opening.gate_names(plan, content_plan.ITEM_BY_CODE, reach.boost_items)
        # Letters and other items without a gate would crowd the gates out.
        priced = [name for name in copies if name in gates]
        rng = random.Random(seed)
        seen = Counter()
        for part in (0, .02, .1, .25, .5, .75, .9, 1):
            for source in (copies, priced):
                for _ in range(2):
                    held = tuple(sorted(name for name in source if rng.random() < part))
                    ours, plain = reach._held(held), reach._held(held)
                    opened = reach._sweep(ours)
                    self.assertEqual(opened, plain_sweep(reach, plain), held)
                    self.assertEqual(ours, plain, held)
                    spots = sum(spot and code in opened for code, spot, _floor, _routes in reach.checks)
                    self.assertEqual(reach.room(held), spots, held)
                    seen[len(opened)] += 1
        self.assertGreater(len(seen), 5)  # the inventories open different amounts
        return reach

    def test_the_fuzz_timeouts(self):
        for case, seed in TIMEOUTS.items():
            with self.subTest(case=case):
                self.assert_same(*draw(fixture(case), seed), seed)

    def test_other_openings(self):
        families = dict(
            default={}, tight=TIGHT, letters=LETTERS,
            shop=dict(wumpa_shop_slots=24, wumpa_shop_progression="allowed", shuffle_keys=False),
            two_stage=dict(two_stage_density="deep", warppad_unlock_requirements="random_without_4_keys"),
            locks=dict(progressive_boost="per_character", character_unlocks=True, racer_locked_pads=27),
            weapons=dict(itemsanity=True, cup_count=5, boss_garages=True))
        for name, options in families.items():
            with self.subTest(family=name):
                self.assert_same(*draw(dict(options), 3))

    def test_tizi_madness_pads_and_cups_with_and_without_the_mask(self):
        with mock.patch.object(tizi_madness, "EXCLUDE_FROM_ALL_SEEDS", False):
            for world in (tizi.world_with(tizi.tizi_descriptor(), "hard", itemsanity=True),
                          make_world(tizi.TestEveryCheck.cups27(0), seed=0)):
                reach = self.assert_same(world, world.ctr_content_plan)
                self.assertTrue(reach.mask_gates)


class TestBoundedWork(unittest.TestCase):
    def test_a_sweep_reads_each_requirement_once_and_never_walks_the_checks(self):
        for case, seed in TIMEOUTS.items():
            with self.subTest(case=case):
                world, plan = draw(fixture(case), seed)
                reach = content_opening.plan_reach(world, plan)
                held = tuple(sorted(name for name, count in reach.pool.items() for _ in range(count)))
                checks, reach.checks = reach.checks, None  # any walk of them fails
                self.addCleanup(setattr, reach, "checks", checks)
                for items in ((), held):
                    with mock.patch.object(reach, "_met", wraps=reach._met) as read:
                        opened = reach._open(reach._held(items))
                    self.assertLessEqual(max(Counter(call.args[0] for call in read.call_args_list).values()), 1)
                    self.assertEqual(reach._spots(opened),
                                     sum(spot and code in opened for code, spot, _floor, _routes in checks))

    def test_repeated_codes_are_still_counted_one_by_one(self):
        reach = object.__new__(content_opening.PlanReach)
        reach.checks = [(1, True, None, ()), (1, True, None, ()), (2, False, None, ()), (3, True, None, ())]
        self.assertIsNone(reach.spot_codes)
        self.assertEqual(reach._spots({1, 2}), 2)
