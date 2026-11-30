"""Oxide 1 as filler covers every check only it can pay (OX1, Rulebook 2026-11-30)."""
import copy
import json
import unittest

from BaseClasses import ItemClassification
from Options import OptionError

from .. import content_bosses, content_fixed, content_item_pool, content_plan, hit_character
from .test_content_plan import make_world
from .test_content_plan_row3 import filled, options

LOCATION = content_plan.LOCATION_BY_CODE
HIT_BASE = hit_character.HIT_CHARACTER_CODE_BASE
HIT = LOCATION[HIT_BASE + content_bosses.OXIDE_ID]
LAP = "Oxide Station: Complete One Lap"
OXIDE_FIRST = LOCATION[content_bosses.OXIDE_FIRST]
#: Oxide Station sits on a pad of the retail pool, so every race that is not his first reaches it.
OXIDE_STATION_PAD = 13
#: Every racer, N. Oxide included: he can take a garage, and another racer takes his races.
EVERYONE = ["Nitros Oxide", "Crash Bandicoot", "Coco Bandicoot", "Dr. Neo Cortex", "Tiny Tiger", "Dingodile", "Polar",
            "Pura", "Ripper Roo", "Papu Papu", "Komodo Joe", "Pinstripe Potoroo", "N. Gin"]


def build(value="filler", station_on_a_pad=False, seed=420, **extra):
    o = options(oxide_goal="101_percent", oxide_1_optional=value, hit_character=True, lap_completion_checks=True, **extra)
    if not station_on_a_pad:
        o["content_pool"]["tracks"]["retail"] = [i for i in range(18) if i != OXIDE_STATION_PAD]
    return make_world(o, seed=seed)


def holder(world, name):
    location = world.multiworld.get_location(name, world.player)
    return location.item.name if location.item is not None else None, location.locked


def pinned(world):
    return {LOCATION[code] for code in content_fixed.plan_filler_pins(world.ctr_content_plan)}


class TestOnlyOxide1(unittest.TestCase):
    def test_hit_and_lap_hold_wumpa(self):
        world = build()
        self.assertEqual(pinned(world), {HIT, LAP})
        for name in (HIT, LAP, OXIDE_FIRST):
            self.assertEqual(holder(world, name), ("Wumpa Fruit", True), name)

    def test_the_wire_does_not_change(self):
        # Native recomputes the locked checks from the record: only the race win is locked.
        plan = build().ctr_content_plan
        self.assertEqual(plan["fixed_items"], dict(oxide_1_filler=True))
        self.assertEqual(plan["items"]["locked_checks"], 1)

    def test_the_pool_stays_balanced(self):
        world = build()
        items = world.ctr_content_items
        plain = build("optional").ctr_content_items
        # The two extra pins sit on ordinary filler slots, the race win on none.
        self.assertEqual(items.filler_count, plain.filler_count - 1)
        mine = [i for i in world.multiworld.itempool if i.player == world.player]
        free = [l for l in world.multiworld.get_locations(world.player) if l.item is None]
        self.assertEqual(len(mine), len(free))
        self.assertEqual(len(mine), plain.coded_checks - 1 - 2)

    def test_traps_never_take_a_pinned_slot(self):
        world = build(trap_fill_percentage=100)
        items = world.ctr_content_items
        created = [i for i in world.multiworld.itempool if i.player == world.player]
        traps = [i for i in created if i.classification & ItemClassification.trap]
        self.assertEqual(len(traps), items.trap_count)
        self.assertEqual(items.trap_count, items.filler_count - 2)
        self.assertEqual(holder(world, HIT), ("Wumpa Fruit", True))

    def test_the_seed_fills_and_the_pins_are_filler(self):
        world = build()
        multiworld = filled(world)
        for name in (HIT, LAP, OXIDE_FIRST):
            self.assertEqual(multiworld.get_location(name, 1).item.name, "Wumpa Fruit")
        self.assertEqual(sum(l.item is None for l in multiworld.get_locations(1)), 0)

    def test_the_final_challenge_is_not_another_race(self):
        world = build(oxide_final_track="oxide_station")
        self.assertEqual(pinned(world), {HIT, LAP})

    def test_a_tight_pool_is_refused(self):
        plain = build().ctr_content_items
        extra = dict(extra=dict(trophies=plain.filler_count - 1 + len(content_item_pool.SURFACE_NAMES)))
        o = options(oxide_goal="101_percent", oxide_1_optional="filler", hit_character=True,
                    lap_completion_checks=True, item_pool=extra)
        o["content_pool"]["tracks"]["retail"] = [i for i in range(18) if i != OXIDE_STATION_PAD]
        with self.assertRaisesRegex(OptionError, "hold only filler|filler slots"):
            make_world(o)


class TestFreeElsewhere(unittest.TestCase):
    def test_mandatory_and_optional_pin_nothing(self):
        for value in ("mandatory", "optional"):
            world = build(value)
            self.assertNotIn("fixed_items", world.ctr_content_plan)
            self.assertEqual(content_fixed.plan_filler_pins(world.ctr_content_plan), {})
            for name in (HIT, LAP, OXIDE_FIRST):
                self.assertFalse(holder(world, name)[1], (value, name))

    def test_another_race_on_oxide_station_frees_the_lap(self):
        world = build(station_on_a_pad=True)
        self.assertEqual(pinned(world), {HIT})
        self.assertFalse(holder(world, LAP)[1])
        self.assertTrue(holder(world, HIT)[1])

    def test_another_race_against_oxide_frees_the_hit(self):
        seen = set()
        for seed in range(12):
            world = build(seed=seed, boss_opponent_shuffle=True, boss_character_pool=EVERYONE)
            plan = world.ctr_content_plan
            entries = {e["id"]: e for e in plan["entries"]}
            racers = {e["pad_id"]: entries[e["entry_id"]]["opponent"]["character_id"] for e in plan["encounters"]
                      if e["index"] == 0}
            in_garage = content_bosses.OXIDE_ID in {racers[f"garage:{g}"] for g in range(4)}
            seen.add(in_garage)
            # Oxide in a garage is met there: his Hit check is free. The racer who takes his
            # races is met nowhere else, so that racer's Hit check follows him.
            seated = LOCATION[HIT_BASE + racers["garage:4"]]
            self.assertIn(seated, pinned(world))
            self.assertEqual(HIT in pinned(world), racers["garage:4"] == content_bosses.OXIDE_ID)
            self.assertEqual(holder(world, seated), ("Wumpa Fruit", True))
            if in_garage:
                self.assertFalse(holder(world, HIT)[1])
            self.assertIn(LAP, pinned(world))
        self.assertEqual(seen, {True, False})

    def test_a_pad_and_a_garage_both_leave_the_pins_alone(self):
        world = build(station_on_a_pad=True, seed=3, boss_opponent_shuffle=True, boss_character_pool=EVERYONE)
        self.assertNotIn(LAP, pinned(world))

    def test_other_goals_ignore_it(self):
        o = options(oxide_goal="any_percent", oxide_1_optional="filler", hit_character=True, lap_completion_checks=True)
        o["content_pool"]["tracks"]["retail"] = [i for i in range(18) if i != OXIDE_STATION_PAD]
        world = make_world(o)
        self.assertEqual(content_fixed.plan_filler_pins(world.ctr_content_plan), {})

    def test_the_global_checks_off_leave_nothing_to_pin(self):
        o = options(oxide_goal="101_percent", oxide_1_optional="filler")
        o["content_pool"]["tracks"]["retail"] = [i for i in range(18) if i != OXIDE_STATION_PAD]
        world = make_world(o)
        self.assertEqual(content_fixed.plan_filler_pins(world.ctr_content_plan), {})


class TestPlanAgrees(unittest.TestCase):
    def test_the_estimate_matches_the_finished_plan_over_many_shapes(self):
        # content_plan refuses a seed whose reserved checks differ from the plan's, so building is the check.
        for seed in range(6):
            for extra in (dict(), dict(boss_track_shuffle=True), dict(oxide_final_track="oxide_station"),
                          dict(boss_opponent_shuffle=True, boss_character_pool=EVERYONE)):
                for pad in (False, True):
                    build(station_on_a_pad=pad, seed=seed, **extra)

    def test_a_saved_plan_gives_the_same_pins(self):
        world = build()
        plan = copy.deepcopy(world.ctr_content_plan)
        self.assertEqual(content_fixed.plan_filler_pins(plan), {code: "Wumpa Fruit" for code in
                                                                 (HIT_BASE + content_bosses.OXIDE_ID, *[
                                                                     c["location"] for c in plan["checks"]
                                                                     if c["display_name"] == LAP])})


class TestTracker(unittest.TestCase):
    def test_restore_keeps_the_race_win_and_places_no_extra_copy(self):
        # A room made before this rule cannot say its Hit and lap checks were free,
        # so a restore locks only what the record names and leaves the pool whole.
        world = build()
        wire = json.loads(json.dumps(world.fill_slot_data()))
        content_plan.validate(json.loads(json.dumps(world.ctr_content_plan)))
        restored = make_world({}, passthrough=wire)
        self.assertEqual(restored.ctr_content_plan, world.ctr_content_plan)
        self.assertEqual(holder(restored, OXIDE_FIRST), ("Wumpa Fruit", True))
        for name in (HIT, LAP):
            self.assertIsNone(holder(restored, name)[0], name)
        mine = [i for i in restored.multiworld.itempool if i.player == restored.player]
        free = [l for l in restored.multiworld.get_locations(restored.player) if l.item is None]
        self.assertEqual(len(mine), len(free))


class TestOpening(unittest.TestCase):
    def test_the_lap_is_no_slot_for_the_opening_estimate(self):
        from .. import content_opening
        for value, spot in (("filler", False), ("optional", True)):
            world = build(value)
            reach = content_opening.plan_reach(world, world.ctr_content_plan)
            lap = next(c["location"] for c in world.ctr_content_plan["checks"] if c["display_name"] == LAP)
            self.assertEqual(next(row[1] for row in reach.checks if row[0] == lap), spot, value)


class TestReserve(unittest.TestCase):
    def test_excluding_the_goal_check_costs_no_second_slot(self):
        plain = build().ctr_content_items
        again = build(exclude_locations=[LOCATION[content_bosses.OXIDE_FINAL]]).ctr_content_items
        self.assertEqual((again.filler_count, again.rows), (plain.filler_count, plain.rows))
