"""AP's fill takes items from the end of the progression pool and holds every
item still waiting, so what it takes last has to fit near the start. Relics
taken last filled those checks, and the items that widen the start had none
left (nightly fuzz, apworld #229).
"""
import unittest
from pathlib import Path

import yaml

from BaseClasses import CollectionState
from Fill import distribute_items_restrictive

from .test_content_plan import make_world

#: Nightly fuzz case: its failing seed.
NIGHTLIES = {333: 657495128, 64: 772755034}


def fixture(case):
    path = Path(__file__).parent / "fixtures" / f"fill_order_{case}.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["Crash Team Racing"]


class TestFillOrder(unittest.TestCase):
    def test_nightly_seeds_fill_and_reach_every_check(self):
        for case, seed in NIGHTLIES.items():
            with self.subTest(case=case):
                world = make_world(fixture(case), seed=seed)
                mw = world.multiworld
                distribute_items_restrictive(mw)
                state = CollectionState(mw)
                state.sweep_for_advancements()
                self.assertEqual([loc.name for loc in mw.get_locations(1) if not loc.can_reach(state)], [])
                self.assertTrue(mw.has_beaten_game(state, 1))

    def test_only_this_slots_places_are_reordered(self):
        world = make_world(fixture(333), seed=NIGHTLIES[333])
        names = ("Trophy", "Progressive Boost", "Gold Relic", "Progressive Powerslide", "Sapphire Relic")
        pool = [world.create_item(name) for name in names]
        other = world.create_item("Trophy")
        other.player = 2
        pool.insert(2, other)
        before = list(pool)
        world.fill_hook(pool, [], [], [])
        self.assertIs(pool[2], other)
        mine = [item.name for item in pool if item is not other]
        # The end of the pool is placed first.
        self.assertEqual(mine, ["Trophy", "Progressive Boost", "Progressive Powerslide", "Gold Relic",
                                "Sapphire Relic"])
        self.assertCountEqual(map(id, pool), map(id, before))
