"""Plando and item links on content plans (#133 PR 4f).

The rooms below run the framework phases in Main.py's order: links formed
before generate_early, blocks parsed before generate_basic, then link_items,
plando, pre_fill, the fill and post_fill. The wire ledger stays the creation
plan; plando and links move copies the world created and never add or drop a
selected one.
"""
import copy
import json
import unittest
import zipfile
import zlib
from argparse import Namespace
from collections import Counter

import pytest

from BaseClasses import CollectionState, MultiWorld, PlandoOptions
from Fill import (FillError, distribute_items_restrictive, distribute_planned_blocks, parse_planned_blocks,
                  resolve_early_locations_for_planned)
from Generate import main as roll_room, mystery_argparse
from Main import main as generate_room
from Options import ItemLinks, OptionError, PlandoItems
from settings import get_settings
from Utils import output_path, restricted_loads
from worlds.AutoWorld import call_all
from worlds.v6 import V6World

from .. import ctrAPWorld, content_item_pool, content_plan
from .test_content_plan import make_world, profile_options
from .plan_options import plan_options

STEPS = ("generate_early", "create_regions", "create_items", "set_rules", "connect_entrances")
TROPHY = ["Crash Cove: Trophy Race", "Roo's Tubes: Trophy Race", "Mystery Caves: Trophy Race",
          "Sewer Speedway: Trophy Race", "Tiger Temple: Trophy Race", "Coco Park: Trophy Race",
          "Blizzard Bluff: Trophy Race"]


def room(players=1, plando=None, links=None, seed=7, options=None, stop=None):
    """A room of content-plan slots in Main.py's phase order. `plando` and
    `links` map a player to its option value. `stop` names the phase to stop
    before ("pre_fill", "fill" or "post_fill")."""
    ids = range(1, players + 1)
    mw = MultiWorld(players)
    mw.game = {p: ctrAPWorld.game for p in ids}
    mw.player_name = {p: f"Slot{p}" for p in ids}
    mw.set_seed(seed)
    mw.seed_name = str(seed)
    mw.plando_options = PlandoOptions.items
    opts = options or profile_options()
    args = Namespace()
    for name, cls in ctrAPWorld.options_dataclass.type_hints.items():
        setattr(args, name, {p: cls.from_any(copy.deepcopy(plan_options(opts).get(name, cls.default))) for p in ids})
    args.plando_items = {p: PlandoItems.from_any(copy.deepcopy((plando or {}).get(p, []))) for p in ids}
    args.item_links = {p: ItemLinks.from_any(copy.deepcopy((links or {}).get(p, []))) for p in ids}
    mw.set_options(args)
    mw.set_item_links()
    mw.state = CollectionState(mw)
    for step in STEPS:
        call_all(mw, step)
    mw.plando_item_blocks = parse_planned_blocks(mw)
    call_all(mw, "generate_basic")
    mw.link_items()
    mw._all_state = None
    resolve_early_locations_for_planned(mw)
    distribute_planned_blocks(mw, [b for p in mw.plando_item_blocks for b in mw.plando_item_blocks[p]])
    if stop == "pre_fill":
        return mw
    call_all(mw, "pre_fill")
    if stop == "fill":
        return mw
    distribute_items_restrictive(mw)
    if stop == "post_fill":
        return mw
    call_all(mw, "post_fill")
    return mw


def block(item, locations, from_pool=True, world=False, count=None):
    value = dict(items=item if isinstance(item, (list, dict)) else [item], locations=locations,
                 from_pool=from_pool, world=world, force=True)
    if count is not None:
        value["count"] = count
    return value


def holder(mw, name, player=1):
    return [loc for loc in mw.get_filled_locations() if loc.item.name == name and loc.item.player == player]


LINK = [{"name": "Shared", "item_pool": ["Key", "Trophy"], "replacement_item": None, "link_replacement": None}]


class TestPlandoFromPool(unittest.TestCase):
    def test_takes_the_created_copy_and_keeps_the_wire(self):
        plain = room()
        mw = room(plando={1: [block("Red Gem", ["Crash Cove: Trophy Race"])]})
        world = mw.worlds[1]
        location = mw.get_location("Crash Cove: Trophy Race", 1)
        self.assertEqual(location.item.name, "Red Gem")
        self.assertTrue(location.locked)
        self.assertIn(id(location.item), {id(i) for i in world.ctr_created_items})
        self.assertEqual(len(holder(mw, "Red Gem")), 1)
        # The wire is the creation ledger: plando changes no row.
        wire = json.loads(json.dumps(world.fill_slot_data()))
        self.assertEqual(wire["content_plan"], json.loads(json.dumps(plain.worlds[1].fill_slot_data()))["content_plan"])
        self.assertEqual(world.ctr_framework_accounting["from_pool"], Counter({"Red Gem": 1}))
        self.assertTrue(all(loc.item for loc in mw.get_locations(1)))

    def test_more_copies_than_created_is_refused(self):
        with self.assertRaisesRegex(OptionError, "could not take 1 × 'Red Gem' from the pool"):
            room(plando={1: [block(["Red Gem", "Red Gem"], TROPHY[:2])]})

    def test_blocks_add_up(self):
        with self.assertRaisesRegex(OptionError, "could not take 1 × 'Red Gem' from the pool"):
            room(plando={1: [block("Red Gem", TROPHY[:1]), block("Red Gem", TROPHY[1:2])]})

    def test_the_count_is_clamped_to_the_named_locations(self):
        # Review finding 3: Fill.py clamps a count to the block's locations, so
        # two Red Gems on one location take one copy and are not refused.
        mw = room(plando={1: [dict(block(["Red Gem", "Red Gem"], TROPHY[:1], count=2), force=False)]})
        self.assertEqual(mw.get_location(TROPHY[0], 1).item.name, "Red Gem")
        self.assertEqual(len(holder(mw, "Red Gem")), 1)

    def test_an_unselected_item_is_refused(self):
        with self.assertRaisesRegex(OptionError, "could not take 1 × 'Purple CTR Token' from the pool"):
            room(plando={1: [block("Purple CTR Token", TROPHY[:1])]})

    def test_a_linked_item_is_refused(self):
        with self.assertRaisesRegex(OptionError, "could not take 1 × 'Key' from the pool"):
            room(players=2, links={1: LINK, 2: LINK}, plando={1: [block("Key", TROPHY[:1])]})

    def test_a_synthesized_copy_is_refused(self):
        mw = room(stop="pre_fill")
        world = mw.worlds[1]
        location = next(loc for loc in mw.get_unfilled_locations(1))
        location.place_locked_item(world.create_item("Key"))
        with self.assertRaisesRegex(OptionError, "placed a new copy of Key"):
            call_all(mw, "pre_fill")


class TestExplicitPlando(unittest.TestCase):
    def test_filler_pays_for_the_added_item(self):
        mw = room(plando={1: [block(["Wumpa Fruit"] * 2, TROPHY[:2], from_pool=False)]}, stop="fill")
        world = mw.worlds[1]
        self.assertEqual(len(world.ctr_plando_removed), 2)
        self.assertTrue(all(i.name in content_item_pool.filler_family(world)[0] for i in world.ctr_plando_removed))
        self.assertEqual(len(mw.itempool), len(mw.get_unfilled_locations()))
        distribute_items_restrictive(mw)
        call_all(mw, "post_fill")
        self.assertTrue(all(loc.item for loc in mw.get_locations(1)))
        # Every selected copy still goes out.
        for row in world.ctr_content_items.rows:
            self.assertEqual(len(holder(mw, row.name)), row.remaining, row.name)

    def test_a_ledger_item_is_refused(self):
        with self.assertRaisesRegex(OptionError, "adds Key with from_pool: false"):
            room(plando={1: [block("Key", TROPHY[:1], from_pool=False)]})

    def test_no_filler_left_is_refused(self):
        filler = room().worlds[1].ctr_content_items.filler_count
        self.assertLess(filler, len(TROPHY))
        with self.assertRaisesRegex(OptionError, "Removing a selected item instead is not allowed"):
            room(plando={1: [block({"Wumpa Fruit": len(TROPHY)}, TROPHY, from_pool=False)]})

    def test_a_trap_pays_when_no_plain_filler_is_left(self):
        options = profile_options()
        options["trap_fill_percentage"] = 100
        mw = room(options=options, plando={1: [block("Wumpa Fruit", TROPHY[:1], from_pool=False)]}, stop="fill")
        world = mw.worlds[1]
        self.assertEqual([i.name in world.item_name_groups["Traps"] for i in world.ctr_plando_removed], [True])


class TestItemLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        options = profile_options()
        options["item_pool"]["base"]["trophies"] = 5
        cls.mw = room(players=2, links={1: LINK, 2: LINK}, options=options)

    def test_members_receive_their_whole_supply(self):
        mw = self.mw
        self.assertEqual(len(mw.groups), 1)
        group = next(iter(mw.groups))
        # The bootstrap removes paid group copies from the pool when it locks
        # them. Ordinary filled copies remain in itempool, so only locked
        # placements are added here to count the shared supply exactly once.
        supply = [i for i in mw.itempool if i.player == group]
        supply += [loc.item for loc in mw.get_filled_locations()
                   if loc.locked and loc.item.player == group]
        supply = {id(item): item for item in supply}
        self.assertEqual(sum(i.name == "Key" for i in supply.values()), 4)
        state = mw.get_all_state(False)
        for player in (1, 2):
            self.assertEqual(state.count("Key", player), 4)
            self.assertEqual(state.count("Trophy", player), 5)
            accounting = mw.worlds[player].ctr_framework_accounting
            self.assertEqual(accounting["linked"], Counter({"Key": 4, "Trophy": 5}))
        self.assertTrue(mw.can_beat_game())

    def test_wire_is_unchanged_by_the_link(self):
        options = profile_options()
        options["item_pool"]["base"]["trophies"] = 5
        plain = room(players=2, options=options)
        for player in (1, 2):
            self.assertEqual(json.loads(json.dumps(self.mw.worlds[player].fill_slot_data()))["content_plan"],
                             json.loads(json.dumps(plain.worlds[player].fill_slot_data()))["content_plan"])

    def test_tracker_restores_a_linked_slot(self):
        wire = json.loads(json.dumps(self.mw.worlds[1].fill_slot_data()))
        other = make_world({}, seed=999, passthrough=wire)
        self.assertEqual(other.ctr_content_plan, wire["content_plan"])

    def test_a_ledger_replacement_item_is_refused(self):
        link = [dict(LINK[0], replacement_item="Red Gem")]
        with self.assertRaisesRegex(OptionError, "names 'Red Gem' as its replacement_item"):
            room(players=2, links={1: link, 2: link})

    def test_cross_world_plando_and_links_fill(self):
        mw = room(players=2, links={1: LINK, 2: LINK},
                  plando={1: [block("Blue Gem", TROPHY[:3], world=True)],
                          2: [block("Wumpa Fruit", TROPHY[:1], from_pool=False)]})
        placed = holder(mw, "Blue Gem", 1)
        self.assertEqual([loc.player for loc in placed], [2])
        self.assertEqual(len(mw.worlds[2].ctr_plando_removed), 1)
        self.assertTrue(all(loc.item for loc in mw.get_locations() if loc.address is not None))


@pytest.fixture
def mixed_room(tmp_path, monkeypatch):
    players = tmp_path / "players"
    players.mkdir()
    destination = tmp_path / "output"
    monkeypatch.setattr(output_path, "cached_path", str(destination), raising=False)
    monkeypatch.setattr(get_settings().generator, "panic_method", "swap")
    monkeypatch.setattr(get_settings().generator, "race", False)

    def generate(foreign_options=None, *, accessibility="full", ctr_profile=None, second_game=V6World.game,
                 seed=7):
        ctr_options = plan_options(ctr_profile if ctr_profile is not None else profile_options())
        ctr_options["accessibility"] = accessibility
        games = [(ctrAPWorld.game, ctr_options, "AppieCTR"),
                 (second_game, dict(foreign_options or {}, accessibility="full"), "AppieCTR2")]
        for player, (game, options, name) in enumerate(games, 1):
            (players / f"{player}.yaml").write_text(json.dumps({"name": name, "game": game, game: options}))
        args, seed = roll_room(mystery_argparse([
            "--player_files_path", str(players), "--outputpath", str(destination),
            "--weights_file_path", "weights.yaml", "--meta_file_path", "meta.yaml", "--plando", "items",
            "--multi", "2", "--seed", str(seed), "--spoiler", "2",
        ]))
        mw = generate_room(args, seed)
        with zipfile.ZipFile(destination / f"AP_{mw.seed_name}.zip") as archive:
            data = archive.read(f"AP_{mw.seed_name}.archipelago")
            spoiler = archive.read(f"AP_{mw.seed_name}_Spoiler.txt").decode()
        assert data[0] == 3
        multidata = restricted_loads(zlib.decompress(data[1:]))
        assert "CTR warp-pad unlock requirements" in spoiler
        wire = json.loads(json.dumps(multidata["slot_data"][1]))
        assert content_plan.validate(wire["content_plan"], restoring=True)
        assert set(multidata["locations"][1]) == {
            loc.address for loc in mw.get_locations(1) if loc.address is not None
        }
        return mw, multidata

    return generate


@pytest.mark.parametrize("items,seed", [("Trophy", 7), (["Key", "Trophy"], 10)])
def test_from_pool_plando_uses_a_copy_left_after_linking(mixed_room, items, seed):
    profile = profile_options()
    profile["item_pool"]["base"]["trophies"] = 5
    profile.update(shuffle_keys=True, trap_fill_percentage=0, item_links=LINK)
    mw, _ = mixed_room(
        plan_options(dict(profile, plando_items=[block(items, TROPHY[:1], count=1)])),
        ctr_profile=dict(profile, start_inventory_from_pool={"Trophy": 5}),
        second_game=ctrAPWorld.game,
        seed=seed,
    )
    placed = mw.get_location(TROPHY[0], 2).item
    world = mw.worlds[2]
    assert (placed.player, placed.name) == (2, "Trophy")
    assert any(item is placed for item in world.ctr_created_items)
    assert world.ctr_framework_accounting["linked"] == {"Key": 4}
    assert world.ctr_framework_accounting["from_pool"] == {"Trophy": 1}
    assert mw.can_beat_game() and mw.fulfills_accessibility()


def test_plando_all_copies_excludes_starting_trophy(mixed_room):
    profile = profile_options()
    profile["item_pool"]["base"]["trophies"] = 5
    profile.update(shuffle_keys=True, trap_fill_percentage=0, start_inventory_from_pool={"Trophy": 1},
                   plando_items=[block({"Trophy": True}, TROPHY)])
    mw, _ = mixed_room(ctr_profile=profile)
    assert mw.worlds[1].ctr_framework_accounting["from_pool"] == {"Trophy": 4}
    assert mw.can_beat_game() and mw.fulfills_accessibility()


def test_plando_all_copies_excludes_depleted_trap(mixed_room, caplog):
    weights = dict.fromkeys(ctrAPWorld.options_dataclass.type_hints["trap_weights"].default, 0)
    weights.update(nitro=1, icy_road=1)
    profile = dict(shuffle_gems=False, progressive_boost="off", character_unlocks=False,
                   wumpa_bundles=False, reserve_top_up=False, trap_fill_percentage=1, trap_weights=weights,
                   start_inventory_from_pool={"Nitro Drop": 2, "Red Gem": 1},
                   plando_items=[block({"Nitro Drop": True}, TROPHY)])
    mw, _ = mixed_room(ctr_profile=profile)
    assert "don't exist: {'Nitro Drop': 1}" in caplog.text
    assert not mw.worlds[1].ctr_framework_accounting["from_pool"]
    assert mw.can_beat_game() and mw.fulfills_accessibility()


@pytest.mark.parametrize("replacement", [None, "Wumpa Fruit", "Nitro Drop"])
def test_plando_recognizes_actual_link_replacement(mixed_room, replacement):
    profile = profile_options()
    profile["item_pool"]["base"]["trophies"] = 5
    link = [dict(LINK[0], item_pool=["Wumpa Fruit"], replacement_item=replacement)]
    profile.update(shuffle_keys=True, trap_fill_percentage=0, item_links=link, wumpa_bundles=False,
                   start_inventory_from_pool={"Trophy": 1})
    options = plan_options(dict(profile, plando_items=[block("Wumpa Fruit", TROPHY[:1])]))
    if replacement == "Nitro Drop":
        with pytest.raises(OptionError, match="could not take 1 × 'Wumpa Fruit' from the pool"):
            mixed_room(options, ctr_profile=profile, second_game=ctrAPWorld.game)
        return

    mw, _ = mixed_room(options, ctr_profile=profile, second_game=ctrAPWorld.game)
    world = mw.worlds[2]
    assert world.ctr_framework_accounting["from_pool"] == {"Wumpa Fruit": 1}
    assert not world.ctr_framework_accounting["added"]
    assert mw.can_beat_game() and mw.fulfills_accessibility()


@pytest.mark.parametrize("recipient,item_name", [(1, "Wumpa Fruit"), (2, "Trinket 20")])
def forbid_pool_copy(monkeypatch, recipient, item_name, *, advancement):
    def apply_rule(world):
        mw = world.multiworld
        excluded = next(item for item in mw.itempool if item.player == recipient and item.name == item_name)
        assert excluded.advancement == advancement and not excluded.useful
        for location in mw.get_unfilled_locations():
            original = location.item_rule
            location.item_rule = lambda item, rule=original: item is not excluded and rule(item)

    monkeypatch.setattr(V6World, "pre_fill", apply_rule)


@pytest.mark.parametrize("recipient,item_name", [(1, "Wumpa Fruit"), (2, "Trinket 20")])
def test_surplus_filler_reaches_mixed_game_output(mixed_room, monkeypatch, caplog, recipient, item_name):
    # Foreign explicit plando adds exactly one item. Select which existing
    # filler is left over so each test exercises its intended recipient.
    forbid_pool_copy(monkeypatch, recipient, item_name, advancement=False)
    mw, _ = mixed_room({"plando_items": [block("Trinket 19", TROPHY[:1], from_pool=False, world=True)]})
    leftover, = (item for item in mw.itempool if item.location is None)
    assert (leftover.player, leftover.name) == (recipient, item_name)
    created = mw.worlds[1].ctr_created_items
    assert any(item is leftover for item in created) == (recipient == 1)
    assert len(created) + len(mw.worlds[1].ctr_fixed_items) == len(mw.get_locations(1))
    assert mw.can_beat_game() and mw.fulfills_accessibility()
    assert "Unable to place all items" in caplog.text


def test_ap_start_inventory_repair_is_exported(mixed_room, monkeypatch, caplog):
    monkeypatch.setattr(get_settings().generator, "panic_method", "start_inventory")
    forbid_pool_copy(monkeypatch, 1, "Red Gem", advancement=True)
    mw, multidata = mixed_room()
    gem = mw.worlds[1].item_name_to_id["Red Gem"]
    wire = multidata["slot_data"][1]
    assert multidata["precollected_items"][1].count(gem) == 1
    assert wire["win_logic"]["start"][str(gem)] == 1
    assert mw.can_beat_game() and mw.fulfills_accessibility()
    assert "items moved to start inventory" in caplog.text


def test_ap_fill_error_reaches_caller(mixed_room, monkeypatch):
    def add_unfillable_check(world):
        location = world.multiworld.get_unfilled_locations(2)[0]
        location.item_rule = lambda item: False

    monkeypatch.setattr(V6World, "pre_fill", add_unfillable_check)
    with pytest.raises(FillError, match="Remaining locations are invalid"):
        mixed_room()


@pytest.mark.parametrize("accessibility", ["minimal", "full"])
def test_ap_output_decides_accessibility(mixed_room, monkeypatch, caplog, accessibility):
    def close_check(world):
        blocked = next(loc for loc in world.multiworld.get_filled_locations(1)
                       if loc.item.player == 1 and loc.item.name == "Wumpa Fruit")
        blocked.access_rule = lambda state: False

    # Inject a reachability defect after fill so Main's output check owns the verdict.
    monkeypatch.setattr(V6World, "finalize_multiworld", close_check, raising=False)
    if accessibility == "full" and __debug__:
        with pytest.raises(FillError, match="Could not access required locations for accessibility check"):
            mixed_room(accessibility=accessibility)
        return
    mw, _ = mixed_room(accessibility=accessibility)
    assert mw.can_beat_game()
    assert mw.fulfills_accessibility() == (accessibility == "minimal")
    if accessibility == "full":
        assert "Location Accessibility requirements not fulfilled" in caplog.text


def test_ap_output_rejects_unbeatable_goal(mixed_room, monkeypatch):
    def disable_goal(world):
        world.multiworld.completion_condition[1] = lambda state: False

    monkeypatch.setattr(V6World, "finalize_multiworld", disable_goal, raising=False)
    with pytest.raises(FillError, match="Game appears as unbeatable"):
        mixed_room()


if __name__ == "__main__":
    unittest.main()
