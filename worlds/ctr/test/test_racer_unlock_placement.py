"""Placement and accessibility of racer unlocks in a multiworld."""
import unittest
from argparse import Namespace

from BaseClasses import CollectionState, Item, ItemClassification, MultiWorld, Region
from Fill import FillError, distribute_items_restrictive
from Options import ItemLinks
from test.general import TestWorld as PeerWorld
from worlds.AutoWorld import call_all

from . import setup_multiworld
from .. import content_plan, ctrAPWorld
from ..progressive_capability import ROSTER

LOCKED = {"racer_locked_pads": 6, "starting_character": "crash_bandicoot",
          "accessibility": "full"}
SHARED_RACERS = [r for r in ROSTER if r != "Crash Bandicoot"]
GEN_STEPS = ("generate_early", "create_regions", "create_items", "set_rules",
             "connect_entrances", "generate_basic")


def _linked_room(seed):
    """Two CTR slots sharing every non-starting racer through one item link,
    filled the way Main.py does it (links resolved before pre_fill)."""
    mw = MultiWorld(2)
    mw.game = {1: ctrAPWorld.game, 2: ctrAPWorld.game}
    mw.player_name = {1: "Linked1", 2: "Linked2"}
    mw.set_seed(seed)
    link = [{"name": "SharedRacers", "item_pool": SHARED_RACERS,
             "replacement_item": "Wumpa Fruit", "link_replacement": None}]
    args = Namespace()
    for name, option in ctrAPWorld.options_dataclass.type_hints.items():
        setattr(args, name, {p: option.from_any(LOCKED.get(name, option.default))
                             for p in (1, 2)})
    args.item_links = {p: ItemLinks.from_any(link) for p in (1, 2)}
    mw.set_options(args)
    mw.set_item_links()
    mw.state = CollectionState(mw)
    for step in GEN_STEPS:
        call_all(mw, step)
    mw.link_items()
    call_all(mw, "pre_fill")
    distribute_items_restrictive(mw)
    return mw


class TestLinkedRacerUnlocks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mw = _linked_room(777)

    def test_fill_excludes_personal_and_linked_unlocks_from_their_pad_checks(self):
        world = self.mw.worlds[1]
        group, = self.mw.groups
        covered = set()
        for check in world.ctr_content_plan["checks"]:
            if check["kind"] in ("itemsanity", "hit"):
                continue
            pads = {route["own_pad_id"] for route in check["routes"]}
            for pad in pads & world.ctr_racer_locks.keys():
                racer = world.ctr_racer_locks[pad]
                location = world.get_location(content_plan.LOCATION_BY_CODE[check["location"]])
                with self.subTest(location=location, racer=racer):
                    self.assertFalse(location.item_rule(world.create_item(racer)))
                    self.assertFalse(location.item_rule(self.mw.worlds[group].create_item(racer)))
                    self.assertTrue(location.item_rule(self.mw.worlds[2].create_item(racer)))
                covered.add(racer)
        self.assertEqual(covered, set(world.ctr_racer_locks.values()))
        self.assertTrue(covered)

    def test_ap_full_accessibility_rejects_a_circular_linked_placement(self):
        world = self.mw.worlds[1]
        group, = self.mw.groups
        holder = next(loc for loc in self.mw.get_filled_locations()
                      if loc.player != group and loc.item.player == group
                      and loc.item.name in world.ctr_racer_locks.values())
        self.assertTrue(self.mw.fulfills_accessibility())
        original = holder.access_rule
        try:
            holder.access_rule = lambda state: original(state) and state.has(holder.item.name, world.player)
            with self.assertRaises(FillError):
                self.mw.fulfills_accessibility()
        finally:
            holder.access_rule = original


class TestRemoteRacerUnlock(unittest.TestCase):
    def test_reachable_foreign_location_with_an_exact_count_rule(self):
        # Models Sly 3's episode gate without requiring the external apworld.
        mw = setup_multiworld([ctrAPWorld, PeerWorld], steps=GEN_STEPS, seed=777, options=[LOCKED, {}])
        menu = Region("Menu", 2, mw)
        mw.regions.append(menu)
        menu.add_locations({"Episode unlock": 1, "Episode reward": 2})
        episode = Item("Episode", ItemClassification.progression, 1, 2)
        mw.get_location("Episode unlock", 2).place_locked_item(episode)
        reward = mw.get_location("Episode reward", 2)
        reward.access_rule = lambda state: state.count("Episode", 2) == 1

        call_all(mw, "pre_fill")
        locks = mw.worlds[1].ctr_racer_locks
        racer = next(item for item in mw.itempool if item.name in locks.values())
        self.assertTrue(reward.item_rule(racer))
        mw.itempool.remove(racer)
        reward.place_locked_item(racer)
        mw.itempool.append(Item("Peer filler", ItemClassification.filler, 2, 2))
        distribute_items_restrictive(mw)
        # Ordinary filled items also remain in the item pool. A post-fill
        # get_all_state collects the pool and sweeps the same placements.
        mw.itempool.extend([racer, episode])
        self.assertEqual(mw.get_all_state().count("Episode", 2), 2)
        call_all(mw, "post_fill")
        self.assertTrue(mw.fulfills_accessibility())
        self.assertTrue(mw.can_beat_game())
