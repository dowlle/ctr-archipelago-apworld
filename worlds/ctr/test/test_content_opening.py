"""The opening of a content plan (one generator row 8b): the search, the plan's
reach model against the real rules, the redraw, and the seating."""
import unittest
import json
import random
from pathlib import Path
from unittest import mock
import yaml

from BaseClasses import CollectionState
from worlds.AutoWorld import call_all
from Fill import distribute_items_restrictive

from .. import ctrAPWorld, content_opening, content_plan, sphere0_guard
from .plan_options import plan_options
from .test_content_plan import make_world

VANILLA = dict(warppad_unlock_requirements="vanilla")
TIGHT = dict(VANILLA, shuffle_keys=False, podium_rungs=[], progressive_boost="shared_global")
LETTERS = dict(TIGHT, adventure_structure="ctr_first", lettersanity="locations_and_items", shuffle_gems=False)


def spots(start, gates):
    """`room` of a start of `start` spots and gates of ({name: count}, spots)."""
    def room(held):
        return start + sum(gain for need, gain in gates if all(held.count(n) >= c for n, c in need.items()))
    return room


class TestSearch(unittest.TestCase):
    def test_many_free_checks_do_not_enumerate_impossible_item_groups(self):
        class GuardedPool(dict):
            reads = 0

            def get(self, name, default=None):
                self.reads += 1
                if self.reads > 4 * content_opening.PROBES:
                    raise AssertionError("Search enumerated unavailable item copies")
                return super().get(name, default)

        # Three single copies can open the goal together. Neither a pair nor
        # thousands of copies of one item can. Keep a deterministic work guard
        # instead of a machine-dependent timing assertion or an enormous list.
        pool = GuardedPool(A=1, B=1, C=1)
        room = spots(10_000, [(dict(A=1, B=1, C=1), 4)])
        held, free = content_opening.search(pool, room, 10_001)
        self.assertEqual(sorted(held), ["A", "B", "C"])
        self.assertEqual(free, 10_001)

    def test_key_goal_grouped_fallback_reaches_goal_after_default_fails(self):
        pool = {"Aux": 1, "Boost": 2}
        room = spots(2, [(dict(Boost=2), 8)])
        reached = lambda held: held.count("Boost") == 2
        goals = [("Aux",)]
        default, _ = content_opening.search(pool, room, content_opening.KEY_SLACK,
                                             reached, goals=goals)
        grouped, grouped_room = content_opening.search(
            pool, room, content_opening.KEY_SLACK, reached, goals=goals, groups_with_singles=True)
        self.assertFalse(reached(default))
        self.assertTrue(reached(grouped))
        self.assertEqual(content_opening.key_goal_room(pool, room, reached, (), goals), grouped_room)

    def test_key_slack_never_drops_below_default_search_on_bounded_groups(self):
        pool = {"Aux": 1, "Relic": 3, **{f"X{i:02}": 1 for i in range(28)}}
        room = spots(2, [(dict(Aux=1), 12), (dict(Relic=3), 3)] +
                     [(dict(**{f"X{i:02}": 1}), 1) for i in range(28)])
        reached = lambda held: held.count("Relic") >= 3
        goals = [("Relic",) * 3]
        default_held, default_room = content_opening.search(pool, room, content_opening.KEY_SLACK,
                                                             reached, goals=goals)
        grouped_held, _ = content_opening.search(pool, room, content_opening.KEY_SLACK,
                                                  reached, goals=goals, groups_with_singles=True)
        self.assertTrue(reached(default_held))
        self.assertFalse(reached(grouped_held))
        self.assertEqual(content_opening.key_goal_room(pool, room, reached, (), goals), default_room)

    def test_auxiliary_single_gains_do_not_starve_a_requested_goal(self):
        calls = []

        def room(held):
            calls.append(tuple(held))
            return 15 + held.count("Auxiliary") + (20 if held.count("Boost") >= 2 else 0)

        names, free = content_opening.search(dict(Auxiliary=20, Boost=2), room, 15,
            reached=lambda held: held.count("Boost") >= 2, probes=20, groups_with_singles=True)
        self.assertEqual(names, ["Boost", "Boost"])
        self.assertEqual(free, 33)
        self.assertLessEqual(len(calls), 20)

    def test_garage_demand_pays_for_its_support_items(self):
        room = spots(5, [(dict(Boost=2), 8)])
        held, free = content_opening.search(dict(Boost=2, Relic=3), room, 12,
                                            reached=lambda items: items.count("Relic") >= 3,
                                            goals=[("Relic",) * 3])
        self.assertEqual(sorted(held), ["Boost", "Boost", "Relic", "Relic", "Relic"])
        self.assertEqual(free, 8)  # 13 reachable slots minus all five items.

    def test_a_garage_demand_larger_than_the_opening_is_not_seated(self):
        held, free = content_opening.search(dict(Relic=4), spots(3, []), 12,
                                            reached=lambda items: items.count("Relic") >= 4,
                                            goals=[("Relic",) * 4])
        self.assertEqual((held, free), ([], 3))

    def test_a_wide_start_needs_nothing(self):
        self.assertEqual(content_opening.search(dict(Key=4), spots(5, []), 5), ([], 5))

    def test_a_gate_of_several_items_is_taken_whole(self):
        names, room = content_opening.search(dict(Trophy=4, Boost=1), spots(2, [(dict(Trophy=1, Boost=1), 8)]), 5)
        self.assertEqual(sorted(names), ["Boost", "Trophy"])
        self.assertEqual(room, 8)

    def test_a_gate_that_needs_more_than_the_start_is_no_step(self):
        self.assertEqual(content_opening.search(dict(Trophy=4), spots(2, [(dict(Trophy=3), 8)]), 5), ([], 2))

    def test_each_step_pays_for_the_next(self):
        gates = [(dict(Trophy=1), 2), (dict(Trophy=2, Key=1), 8)]
        names, room = content_opening.search(dict(Trophy=4, Key=1), spots(1, gates), 5)
        self.assertEqual(sorted(names), ["Key", "Trophy", "Trophy"])
        self.assertEqual(room, 8)

    def test_a_gate_of_three_different_items_is_a_group(self):
        names, room = content_opening.search(dict(Red=1, Blue=1, Green=1), spots(3, [(dict(Red=1, Blue=1, Green=1), 8)]), 5)
        self.assertEqual(sorted(names), ["Blue", "Green", "Red"])
        self.assertEqual(room, 8)

    def test_a_gate_of_a_mixed_group_opens(self):
        gate = dict(Trophy=2, Racer=1, Boost=1)
        names, room = content_opening.search(dict(Trophy=4, Racer=1, Boost=1), spots(4, [(gate, 9)]), 5)
        self.assertEqual(sorted(names), ["Boost", "Racer", "Trophy", "Trophy"])
        self.assertEqual(room, 9)

    def test_the_probe_budget_bounds_the_groups(self):
        calls = []

        def room(held):
            calls.append(held)
            return 7

        content_opening.search({f"Item {n}": 3 for n in range(14)}, room, 9, probes=300)
        self.assertLess(len(set(calls)), 340)

    def test_copies_of_one_kind_come_before_pairs_of_many_kinds(self):
        # Row 13: a boost per racer gives some thirty kinds the pool cannot do
        # without; their pairs spent the probes before three of one kind.
        pool = {f"Boost {n}": 2 for n in range(30)}
        pool["Token"] = 4
        gates = [(dict(Token=3), 12)] + [({f"Boost {n}": 2}, 1) for n in range(30)]
        names, room = content_opening.search(pool, spots(5, gates), 6)
        self.assertEqual(names, ["Token"] * 3)
        self.assertEqual(room, 14)

    def test_a_bundle_is_taken_whole(self):
        # Row 13: one track's letters open its letter checks and Token together.
        gates = [(dict(LetterC=1), 1), (dict(LetterT=1), 1), (dict(LetterC=1, LetterT=1), 1)]
        pool = dict(Trophy=4, LetterC=1, LetterT=1)
        self.assertEqual(content_opening.search(pool, spots(2, gates), 5, bundles=[("LetterC", "LetterT")]),
                         (["LetterC", "LetterT"], 3))

    def test_bundle_names_are_no_step_of_their_own(self):
        gates = [(dict(LetterC=1, LetterT=1), 6)]
        self.assertEqual(content_opening.search(dict(LetterC=1, LetterT=1), spots(2, gates), 5,
                                                bundles=[("LetterC", "LetterT", "LetterR")]), ([], 2))

    def test_bundle_can_seat_each_letter_in_the_check_the_previous_letter_opens(self):
        bundle = ("LetterC", "LetterT", "LetterR")
        gates = [({name: 1}, 1) for name in bundle] + [(dict.fromkeys(bundle, 1), 1)]
        held, free = content_opening.search(dict.fromkeys(bundle, 1), spots(1, gates), 2,
                                            bundles=[bundle])
        self.assertEqual(tuple(held), bundle)
        self.assertEqual(free, 2)  # Five checks, all three copies paid.

    def test_bundle_cannot_spend_a_later_check_before_it_opens(self):
        bundle = ("LetterC", "LetterT", "LetterR")
        gates = [(dict.fromkeys(bundle, 1), 5)]
        self.assertEqual(content_opening.search(dict.fromkeys(bundle, 1), spots(1, gates), 2,
                                                bundles=[bundle]), ([], 1))

    def test_bundle_prefixes_obey_the_existing_probe_budget(self):
        bundle = ("LetterC", "LetterT", "LetterR")
        gates = [({name: 1}, 1) for name in bundle] + [(dict.fromkeys(bundle, 1), 1)]
        self.assertEqual(content_opening.search(dict.fromkeys(bundle, 1), spots(1, gates), 2,
                                                probes=1, bundles=[bundle]), ([], 1))

    def test_the_search_stops_at_its_target(self):
        names, room = content_opening.search(dict(Key=4), spots(1, [(dict(Key=1), 6), (dict(Key=2), 90)]), 5)
        self.assertEqual((names, room), (["Key"], 6))

    def test_a_useless_item_is_not_seated(self):
        self.assertEqual(content_opening.search(dict(Relic=9), spots(3, []), 5), ([], 3))


class TestGarageDemands(unittest.TestCase):
    names = {1: "Sapphire", 2: "Gold", 3: "Red"}

    def test_summed_relics_keep_every_available_distribution(self):
        node = dict(op="sum", count=3, items=[1, 2])
        self.assertEqual(set(content_opening.garage_demands(node, dict(Sapphire=2, Gold=2), {}, self.names)),
                         {("Sapphire", "Gold", "Gold"), ("Sapphire", "Sapphire", "Gold")})

    def test_precollected_copies_need_no_slot(self):
        node = dict(op="count", count=3, item=1)
        self.assertEqual(content_opening.garage_demands(node, dict(Sapphire=2), {1: 1}, self.names),
                         [("Sapphire", "Sapphire")])

    def test_fixed_items_are_not_invented(self):
        self.assertEqual(content_opening.garage_demands(dict(op="count", count=1, item=3), {}, {}, self.names), [])

    def test_overlapping_all_terms_share_the_same_copies(self):
        node = dict(op="all", terms=[dict(op="count", count=2, item=1), dict(op="count", count=1, item=1)])
        self.assertEqual(content_opening.garage_demands(node, dict(Sapphire=2), {}, self.names),
                         [("Sapphire", "Sapphire")])

    def test_distinct_does_not_count_an_already_held_kind_twice(self):
        node = dict(op="distinct", count=2, items=[1, 2, 3])
        self.assertEqual(set(content_opening.garage_demands(node, dict(Sapphire=4, Gold=1, Red=1), {1: 1}, self.names)),
                         {("Gold",), ("Red",)})


class TestPlanReach(unittest.TestCase):
    def assert_matches(self, options, seeds):
        for seed in seeds:
            world = make_world(dict(options), seed=seed, stop_before="pre_fill")
            mw = world.multiworld
            plan = world.ctr_content_plan
            boost = sphere0_guard.starting_boost_item(world) if plan.get("capability", {}).get("boost_mode") else None
            reach = content_opening.PlanReach(plan, world.ctr_content_items.rows, set(), boost)
            state = sphere0_guard._base_state(world)
            pool = {}
            for item in mw.itempool:
                if item.advancement:
                    pool.setdefault(item.name, []).append(item)
            orders = [(), ("Trophy",), ("Trophy",) * 2, ("Trophy",) * 4, ("Key",), ("Trophy",) * 4 + ("Key",)]
            for held in orders:
                if boost in pool:
                    held += (boost,)
                if all(name in pool for name in held):
                    items = [pool[name][held[:i].count(name)] for i, name in enumerate(held)]
                    with self.subTest(seed=seed, held=held):
                        self.assertEqual(reach.room(tuple(sorted(held))),
                                         len(sphere0_guard._room(world, sphere0_guard._collect(world, state, items))))

    def test_it_reads_the_default(self):
        self.assert_matches({}, range(3))

    def test_it_reads_vanilla_requirements(self):
        self.assert_matches(VANILLA, range(3))

    def test_a_locked_pad_counts_its_own_racers_boost(self):
        world = make_world(dict(progressive_boost="per_character", character_unlocks=True, racer_locked_pads=8),
                           seed=1, stop_before="pre_fill")
        plan = world.ctr_content_plan
        start = sphere0_guard.starting_boost_item(world)
        reach = content_opening.PlanReach(plan, world.ctr_content_items.rows, set(), start)
        locked = [pad["id"] for pad in plan["pads"] if pad["racer_lock"] is not None]
        self.assertTrue(locked)
        for _code, _spot, _floor, routes in reach.checks:
            for _own, _later, route, spend in routes or ():
                if route["own_pad_id"] in locked:
                    self.assertNotIn(reach.code[start], dict(spend))

    def test_it_reads_a_fixed_first_key(self):
        self.assert_matches(TIGHT, range(3))

    def test_a_ctr_first_token_waits_for_its_letters_and_the_win(self):
        self.assert_matches(LETTERS, range(3))


class TestFirstKeyCapacity(unittest.TestCase):
    def test_a_token_behind_letters_does_not_skip_the_path(self):
        """A raw count of the first races reaches nine on these seeds: every Token
        counted. The checks that can hold a Trophy do not, so the path is seated."""
        paths = 0
        for seed in range(6):
            world = make_world(dict(LETTERS), seed=seed, stop_before="pre_fill")
            near = sum(c["kind"] == "ctr" for c in world.ctr_content_plan["checks"]) >= 9
            paths += near and bool(world.ctr_first_key_path)
        self.assertGreater(paths, 0)

    def test_each_tracks_letters_are_one_bundle(self):
        world = make_world(dict(LETTERS), seed=0, stop_before="pre_fill")
        plan = world.ctr_content_plan
        pool = {row.name: row.remaining for row in world.ctr_content_items.rows}
        bundles = content_opening.letter_bundles(plan, pool)
        tokens = {names for names in content_plan.letter_requirements(plan).values() if len(names) > 1}
        self.assertTrue(bundles)
        self.assertTrue(set(bundles) <= {names for names in content_plan.letter_requirements(plan).values()})
        self.assertTrue(tokens <= set(bundles))
        self.assertEqual(content_opening.letter_bundles(make_world(dict(TIGHT), seed=0, stop_before="pre_fill")
                                                        .ctr_content_plan, pool), [])

    def test_the_tight_opening_fits(self):
        for seed in range(6):
            world = make_world(dict(LETTERS), seed=seed, stop_before="pre_fill")
            room, need = content_opening.fit(world, world.ctr_content_plan)
            self.assertGreaterEqual(room, need)


class TestCostedFixedKeyCapacity(unittest.TestCase):
    def test_capacity_and_victory_share_one_sweep_per_inventory_and_garage(self):
        reach = object.__new__(content_opening.PlanReach)
        reach._held = tuple
        reach._spots = len
        reach._sweep = mock.Mock(return_value=set(range(content_opening.KEY_SLACK)))
        # Demand and capacity probes for the same inventory must not redo
        # the route traversal. A different garage has a fresh Key allowance.
        for attempts, code in enumerate((1, 2), 1):
            room = reach._garage_room({"completion_location": code}, {}, (), ())
            self.assertEqual(room, content_opening.KEY_SLACK)
            self.assertEqual(reach._sweep.call_count, attempts)

    def test_unreachable_fixed_key_stops_the_minimum_search(self):
        with mock.patch.object(content_opening.PlanReach, "key_slack", return_value=12):
            world = make_world(self.options("letters"), seed=170, stop_before="pre_fill")
        reach = self.reach(world)
        base, pins = reach.base, reach.pins
        self.assertGreater(sum(item == reach.code["Key"] for item in pins.values()), 1)
        with mock.patch.object(reach, "_garage_room", return_value=-1) as score:
            self.assertEqual(reach.key_slack(), -1)
            score.assert_called_once()
        self.assertIs(reach.base, base)
        self.assertIs(reach.pins, pins)

    def test_actual_vanilla_letter_prefix_failure_fills_and_reaches_all_checks(self):
        path = Path(__file__).parent / "fixtures" / "row13_vanilla_sequential_letters.yaml"
        options = yaml.safe_load(path.read_text())["Crash Team Racing"]
        world = make_world(options, seed=264, stop_before="fill")
        self.assertEqual(world.ctr_content_plan["pad_requirements"]["mode"], "vanilla")
        self.assertTrue(world.ctr_content_plan["fixed_items"]["keys"])
        distribute_items_restrictive(world.multiworld)
        state = CollectionState(world.multiworld)
        state.sweep_for_advancements(locations=world.multiworld.get_locations(world.player))
        self.assertTrue(world.multiworld.can_beat_game())
        self.assertTrue(all(location.can_reach(state) for location in world.multiworld.get_locations(world.player)
                            if location.address is not None))

    # racers: 58 before the nine tester cup names joined the pool (A3-42), 65 from A3-42 to A4-16c, and 58
    # again since the three track author names (A4-71) grew the draw to 39; seed 83 draws other cup names.
    # The A4-71 author preference changes no cup of this seed (it has no custom tracks).
    # Whole-family hub bands give letters seed 169 enough paid slack (12).
    # Seed 170 still advertises 43 checks while paid support leaves only six.
    # A7-1: the 2026-11-24 retail box spots let racers seed 83 open 68 (from 58).
    cases = (("letters", 170, 43), ("racers", 83, 68))

    def options(self, name):
        path = Path(__file__).parent / "fixtures" / f"row13_fixed_key_{name}.yaml"
        return yaml.safe_load(path.read_text())["Crash Team Racing"]

    def reach(self, world):
        boost = sphere0_guard.starting_boost_item(world)
        return content_opening.PlanReach(world.ctr_content_plan, world.ctr_content_items.rows, set(), boost)

    def test_actual_first_draws_do_not_get_their_support_items_for_free(self):
        for name, seed, advertised in self.cases:
            with self.subTest(name=name), mock.patch.object(content_opening.PlanReach, "key_slack", return_value=12):
                world = make_world(self.options(name), seed=seed, stop_before="pre_fill")
            reach = self.reach(world)
            key = reach.code["Key"]
            held = tuple(item for item, count in reach.pool.items() if item != "Key" for _ in range(count))
            counts = reach._held(held)
            counts[key] = 1
            fixed = {code: item for code, item in reach.pins.items() if item != key}
            opened = reach._sweep(counts, fixed)
            self.assertEqual(sum(spot and code in opened for code, spot, _floor, _routes in reach.checks), advertised)
            base, pins = reach.base, reach.pins
            self.assertLess(reach.key_slack(), content_opening.KEY_SLACK)
            self.assertIs(reach.base, base)
            self.assertIs(reach.pins, pins)
            # Nonlocal support cannot be budgeted as a local placement.
            self.assertLess(reach.key_slack(non_local=set(reach.pool)), content_opening.KEY_SLACK)

    def test_meeting_a_garage_demand_does_not_grant_its_boss_boost(self):
        world = make_world(self.options("letters"), seed=169, stop_before="pre_fill")
        reach = self.reach(world)
        checks = {check["location"]: check for check in world.ctr_content_plan["checks"]}
        encounter = next(encounter for encounter in reach.encounters.values()
                         if checks[encounter["completion_location"]].get("boost", 0))
        reach.base = dict(reach.base)
        reach.base[reach.code["Key"]] = 4
        all_items = tuple(name for name, count in reach.pool.items() for _ in range(count))
        no_boost = tuple(name for name in all_items if not name.startswith("Progressive Boost"))
        counts = reach._held(no_boost)
        reach._sweep(counts)
        self.assertTrue(reach._met(encounter["requirement_id"], counts))
        self.assertFalse(reach.encounter_reached(encounter, no_boost))
        self.assertTrue(reach.encounter_reached(encounter, all_items))

    def test_both_actual_failures_fill_and_reach_every_addressed_location(self):
        for name, seed, _advertised in self.cases:
            with self.subTest(name=name):
                world = make_world(self.options(name), seed=seed, stop_before="fill")
                mw = world.multiworld
                distribute_items_restrictive(mw)
                state = CollectionState(mw)
                state.sweep_for_advancements(locations=mw.get_locations(world.player))
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(all(location.can_reach(state) for location in mw.get_locations(world.player)
                                    if location.address is not None))


def legacy_opening(options, seed, stop_before="pre_fill"):
    """Recreate the pre-rank layouts used to exercise specific seating branches.

    The historical capability record has no Relic version and no automatic
    bonus exclusions. TestRankedOpenings also fills every seed with today's rules.
    """
    from .. import content_capability, relic_ranks

    class LegacyRecord(dict):
        def __setitem__(self, key, value):
            if key != "relic_ranks":
                super().__setitem__(key, value)

    settings = content_capability.settings
    with mock.patch.object(content_capability, "settings", lambda o: LegacyRecord(settings(o))), \
            mock.patch.object(relic_ranks, "bonus", return_value=False):
        return make_world(options, seed=seed, stop_before=stop_before)


class TestPooledKeyOpening(unittest.TestCase):
    def world(self):
        path = Path(__file__).parent / "fixtures" / "row13_shuffled_key_support.yaml"
        return legacy_opening(yaml.safe_load(path.read_text())["Crash Team Racing"], seed=985)

    # The early items are what is tested, not the first boost a narrow start gets.
    @mock.patch.object(sphere0_guard, "NARROW_BOOST_CHECKS", 0)
    def test_key_cannot_take_the_last_legal_racer_check_in_the_132_track_seed(self):
        # CI content-plan-132-ut run 448 uses the same descriptor catalog as
        # the auxiliary-start fixture. The separate options are its actual roll.
        fixtures = Path(__file__).parent / "fixtures"
        options = json.loads((fixtures / "pooled_key_racer_448.json").read_text())
        catalog = json.loads((fixtures / "row13_auxiliary_start_132.json").read_text())
        options["custom_tracks"] = catalog["options"]["custom_tracks"]
        world = legacy_opening(options, seed=976354188)
        mw = world.multiworld
        state = sphere0_guard._base_state(world)
        tiny = next(item for item in mw.itempool if item.name == "Tiny Tiger")
        opening = sphere0_guard._room(world, state)
        self.assertEqual(len(opening), 2)
        self.assertTrue(all(loc.can_fill(state, tiny, True) for loc in opening))
        draw, pool = world.random.getstate(), list(mw.itempool)
        self.assertIs(sphere0_guard._seat_first_key(world, state), state)
        self.assertEqual(world.random.getstate(), draw)
        self.assertEqual([id(i) for i in mw.itempool], [id(i) for i in pool])
        self.assertTrue(all(loc.item is None for loc in opening))
        call_all(mw, "pre_fill")
        after = sphere0_guard._base_state(world)
        self.assertTrue(any(loc.can_fill(after, tiny, True) for loc in sphere0_guard._room(world, after)))
        self.assertFalse(mw.precollected_items[world.player])
        distribute_items_restrictive(mw)
        completed = CollectionState(mw)
        completed.sweep_for_advancements()
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(all(loc.can_reach(completed) for loc in mw.get_locations(world.player)
                            if loc.address is not None))

    def test_actual_key_and_support_are_paid_and_acquired_from_reachable_placements(self):
        world = self.world()
        mw = world.multiworld
        state = sphere0_guard._base_state(world)
        initial = len(sphere0_guard._room(world, state))
        pool = list(mw.itempool)
        starts = list(mw.precollected_items[world.player])
        self.assertEqual(initial, 13)
        self.assertFalse(state.has("Key", world.player))
        after = sphere0_guard._seat_first_key(world, state)
        self.assertTrue(after.has("Key", world.player))
        self.assertGreaterEqual(len(sphere0_guard._room(world, after)), initial)
        self.assertEqual(mw.precollected_items[world.player], starts)
        seated = [item for item in pool if item.location is not None]
        self.assertCountEqual([item.name for item in seated], ["Key", "Progressive Boost"])
        self.assertEqual(len(pool) - len(mw.itempool), len(seated))
        self.assertTrue(all(item.location.address is not None and item.location.locked for item in seated))
        self.assertTrue(all(item.location.can_reach(after) for item in seated))
        distribute_items_restrictive(mw)
        completed = CollectionState(mw)
        completed.sweep_for_advancements(locations=mw.get_locations(world.player))
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(all(loc.can_reach(completed) for loc in mw.get_locations(world.player)
                            if loc.address is not None))

    def test_narrow_start_still_reserves_key_and_support_when_path_has_more_room(self):
        world = self.world()
        state = sphere0_guard._base_state(world)
        for loc in sorted(sphere0_guard._room(world, state), key=lambda loc: loc.name)[:8]:
            prior = loc.access_rule
            loc.access_rule = lambda probe, prior=prior: (prior(probe) and
                probe.has("Key", world.player) and probe.has("Progressive Boost", world.player))
        initial = len(sphere0_guard._room(world, state))
        target = sphere0_guard.bootstrap_target(world)
        self.assertEqual((initial, target), (5, 12))
        ordinary, ordinary_room = sphere0_guard.plan_opening(world, state, target, set())
        key_items, key_room = sphere0_guard.plan_opening(world, state, target, set(), "Key")
        self.assertEqual([item.name for item in ordinary], ["Progressive Boost"])
        self.assertEqual(sorted(item.name for item in key_items), ["Key", "Progressive Boost"])
        self.assertGreater(key_room, ordinary_room)
        after = sphere0_guard._seat_first_key(world, state)
        self.assertTrue(after.has("Key", world.player))
        self.assertCountEqual([name for name, _ in world._ctr_start_bootstrap],
                              ["Key", "Progressive Boost"])
        self.assertTrue(all(world.multiworld.get_location(name, world.player).locked
                            for _, name in world._ctr_start_bootstrap))

    def test_nonlocal_key_is_not_reserved_or_granted(self):
        world = self.world()
        world.options.non_local_items.value.add("Key")
        state = sphere0_guard._base_state(world)
        pool = list(world.multiworld.itempool)
        draw = world.random.getstate()
        self.assertIs(sphere0_guard._seat_first_key(world, state), state)
        self.assertEqual(world.multiworld.itempool, pool)
        self.assertEqual(world.random.getstate(), draw)
        self.assertFalse(state.has("Key", world.player))

    def test_reachable_plando_key_needs_no_second_reservation(self):
        world = self.world()
        state = sphere0_guard._base_state(world)
        key = next(item for item in world.multiworld.itempool if item.name == "Key")
        location = next(loc for loc in sphere0_guard._open_empty(world, state) if loc.can_fill(state, key, True))
        sphere0_guard._lock(world, [(key, location)])
        state = sphere0_guard._base_state(world)
        self.assertTrue(state.has("Key", world.player))
        pool = list(world.multiworld.itempool)
        draw = world.random.getstate()
        self.assertIs(sphere0_guard._seat_first_key(world, state), state)
        self.assertEqual(world.multiworld.itempool, pool)
        self.assertEqual(world.random.getstate(), draw)

    def test_later_reservation_failure_restores_rng_and_locks_nothing(self):
        world = self.world()
        for location in world.multiworld.get_locations(world.player):
            location.item_rule = lambda item: item.name != "Progressive Boost"
        state = sphere0_guard._base_state(world)
        pool = list(world.multiworld.itempool)
        draw = world.random.getstate()
        filled = list(world.multiworld.get_filled_locations(world.player))
        reserve = sphere0_guard._reserve
        seen = []

        def observed(*args):
            chosen = reserve(*args)
            seen.append((chosen, world.random.getstate() != draw))
            return chosen

        with mock.patch.object(sphere0_guard, "_reserve", observed):
            self.assertIs(sphere0_guard._seat_first_key(world, state), state)
        self.assertEqual(seen, [(None, True)])
        self.assertEqual(world.random.getstate(), draw)
        self.assertEqual(world.multiworld.itempool, pool)
        self.assertEqual(world.multiworld.get_filled_locations(world.player), filled)

    def test_a_wide_start_keeps_pool_placements_and_rng_unchanged(self):
        world = make_world(dict(box_locations=True, podium_rungs=["held_3rd", "held_5th", "finish_any"]),
                           seed=1, stop_before="pre_fill")
        state = sphere0_guard._base_state(world)
        self.assertGreater(len(sphere0_guard._room(world, state)), 30)
        pool = list(world.multiworld.itempool)
        draw = world.random.getstate()
        filled = list(world.multiworld.get_filled_locations(world.player))
        self.assertIs(sphere0_guard._seat_first_key(world, state), state)
        self.assertEqual(world.random.getstate(), draw)
        self.assertEqual(world.multiworld.itempool, pool)
        self.assertEqual(world.multiworld.get_filled_locations(world.player), filled)


class TestRedraw(unittest.TestCase):
    def test_first_win_and_weapon_can_use_up_the_opening(self):
        # Royal Raceway 739617911 and Sanity 192 both had two checks,
        # a Key opening one Crystal Challenge, and an early weapon.
        reach = object.__new__(content_opening.PlanReach)
        reach.plan = {"global_checks": {"itemsanity": True},
                      "checks": [{"location": 3, "kind": "crystal"}]}
        reach.checks = [(code, code != 5, None, ()) for code in range(1, 6)]
        reach._held = lambda held: held
        opened = {(): {1, 2}, ("Key",): {1, 2, 3, 5}, ("Trophy",): {1, 2, 4}}
        reach._sweep = opened.__getitem__
        pool = {"Key": 4, "Trophy": 16}
        self.assertTrue(reach.tight_first_win(pool, 2))  # 5 is excluded
        opened[("Trophy",)].add(3)
        self.assertFalse(reach.tight_first_win(pool, 2))  # another win opener leaves two spots
        self.assertFalse(reach.tight_first_win({}, 2))
        # Royal Raceway 739617918 had four spots and only one new check.
        reach.checks += [(6, True, None, ()), (7, True, None, ())]
        opened[()] = {1, 2, 6, 7}
        opened[("Key",)] |= {6, 7}
        self.assertTrue(reach.tight_first_win({"Key": 4}, content_opening.FIT_ROOM))
        reach.plan["checks"][0]["kind"] = "trophy"
        self.assertFalse(reach.tight_first_win({"Key": 4}, content_opening.FIT_ROOM))
        reach.plan["checks"][0]["kind"] = "crystal"
        opened[()] = {1, 3}
        self.assertFalse(reach.tight_first_win({"Key": 4}, 5))  # win already reachable
        opened[()] = {1, 2}
        reach.plan["global_checks"] = {}
        opened[("Key", "Key")] = opened[("Key",)]
        self.assertTrue(reach.tight_first_win({"Key": 4}, 5))
        # Without the weapon, a single Key leaves two spots free.
        self.assertFalse(reach.tight_first_win({"Key": 4}, 2))

    def test_two_early_tokens_can_spend_both_starting_spots(self):
        # content-plan-132, seed 326. The early pass opens a Crystal
        # Challenge with two tokens. Its second new check is auxiliary.
        reach = object.__new__(content_opening.PlanReach)
        reach.plan = {"checks": [{"location": 3, "kind": "crystal"}]}
        reach.checks = [(code, True, None, ()) for code in range(1, 8)]
        reach._held = lambda held: held
        token = "Green CTR Token"
        opened = {(): {1, 2}, (token,): {1, 2}, (token, token): {1, 2, 3, 4}}
        reach._sweep = opened.__getitem__
        self.assertTrue(reach.tight_first_win({token: 2}, 5))
        opened[("Key",)] = {1, 2}
        opened[(token, token, "Key")] = set(range(1, 9))
        reach.checks.append((8, True, None, ()))
        self.assertFalse(reach.tight_first_win({token: 2, "Key": 1}, 5))
        self.assertFalse(reach.tight_first_win({token: 1}, 5))
        opened[(token, token)].update({5, 6, 7})
        self.assertFalse(reach.tight_first_win({token: 2}, 5))

    def test_a_plan_that_fits_takes_no_further_draw(self):
        calls = []
        real = content_plan.draw_plan

        def counted(world, *estimate):
            calls.append(1)
            return real(world, *estimate)

        with mock.patch.object(content_plan, "draw_plan", counted):
            make_world({}, seed=1, stop_before="pre_fill")
        self.assertEqual(len(calls), 1)

    def test_a_short_opening_draws_again_until_it_fits(self):
        answers = iter([(0, 5), (2, 5), (5, 5)])
        with mock.patch.object(content_opening, "fit", lambda _world, _plan: next(answers)):
            make_world({}, seed=1, stop_before="pre_fill")
        self.assertIsNone(next(answers, None))

    def test_redraw_does_not_replace_a_tight_start_with_a_single_check(self):
        # content-plan-132, seed 511. The next layout can reach the target
        # after a Key, but has only one starting check before AP's fill.
        # The first draw determines the starting assistance. Check the
        # alternative layouts only once that assistance has been assigned.
        answers = iter([(5, 5), (3, 5), (5, 5), (2, 2), (5, 5)])
        with mock.patch.object(sphere0_guard, "start_opener", return_value=(("Progressive Boost",), 2)), \
                mock.patch.object(content_opening, "fit", lambda _world, _plan: next(answers)), \
                mock.patch.object(content_opening.PlanReach, "starting_breadth", side_effect=[1, 1, 2]):
            make_world(dict(progressive_boost="shared_global"), seed=1, stop_before="pre_fill")
        self.assertIsNone(next(answers, None))

    def test_redraw_breadth_excludes_shop_and_pinned_checks(self):
        world = make_world(dict(shuffle_keys=False, wumpa_shop_slots=2), seed=1, stop_before="pre_fill")
        plan = world.ctr_content_plan
        reach = content_opening.plan_reach(world, plan)
        shop = reach.shop_checks[0][0]
        pin = next(iter(reach.pins))
        empty = [code for code, spot, floor, _ in reach.checks if spot and floor is None]
        with mock.patch.object(reach, "_sweep", return_value={shop, pin, empty[0]}):
            self.assertEqual(reach.starting_breadth(), 1)

    def test_redraw_needs_a_progression_spot_even_when_broad_enough(self):
        first, excluded, valid = ({"fixed_items": {}} for _ in range(3))
        with mock.patch.object(content_plan, "draw_plan", side_effect=[first, excluded, valid]), \
                mock.patch.object(content_opening, "fit", side_effect=[(1, 5), (5, 5), (5, 5)]), \
                mock.patch.object(content_opening, "has_starting_opener", return_value=True), \
                mock.patch.object(content_opening, "plan_reach") as reach:
            reach.return_value.starting_breadth.return_value = 2
            reach.return_value.room.side_effect = [0, 1]
            self.assertIs(content_plan._draw_fitting(mock.Mock()), valid)

    def test_fixed_key_draw_does_not_use_crystal_redraw_guard(self):
        first, best = ({"fixed_items": {"keys": True}} for _ in range(2))
        with mock.patch.object(content_plan, "draw_plan", side_effect=[first, best]), \
                mock.patch.object(content_opening, "fit", side_effect=[(1, 5), (5, 5)]), \
                mock.patch.object(content_opening, "has_starting_opener", return_value=True), \
                mock.patch.object(content_opening, "plan_reach") as reach:
            self.assertIs(content_plan._draw_fitting(mock.Mock()), best)
            reach.assert_not_called()

    def test_the_best_draw_stands(self):
        draws = []
        real = content_plan.draw_plan

        def traced(world, *estimate):
            state = world.random.getstate()
            plan = real(world, *estimate)
            draws.append((state, plan))
            return plan

        rooms = iter([1, 3] + [2] * content_plan.OPENING_REDRAWS)
        with mock.patch.object(content_plan, "draw_plan", traced), \
                mock.patch.object(content_opening, "fit", lambda _world, _plan: (next(rooms), 5)):
            world = make_world({}, seed=1, stop_before="pre_fill")
        self.assertEqual(draws[-1][0], draws[1][0])
        self.assertEqual(world.ctr_content_plan["pads"], draws[1][1]["pads"])

    def test_the_tight_mix_fits(self):
        for seed in range(12):
            world = make_world(dict(TIGHT), seed=seed, stop_before="pre_fill")
            room, need = content_opening.fit(world, world.ctr_content_plan)
            self.assertGreaterEqual(room, need)


class TestExhaustedRedraws(unittest.TestCase):
    """Dev fuzz case 581 (2026-11-05): random requirements, fixed Keys, and the
    third Key's garage asking all 20 CTR Tokens. About one draw in six fits, so
    16 redraws all fell short in about 4 seeds of 100 and seed 101 failed the
    fill. The budget only matters once a draw falls short."""

    def options(self):
        path = Path(__file__).parent / "fixtures" / "fuzz_20261105_581-0.yaml"
        return yaml.safe_load(path.read_text())["Crash Team Racing"]

    def test_case_581_draws_until_it_fits_and_fills(self):
        world = make_world(self.options(), seed=101, stop_before="fill")
        room, need = content_opening.fit(world, world.ctr_content_plan)
        self.assertGreaterEqual(room, need)
        mw = world.multiworld
        distribute_items_restrictive(mw)
        state = CollectionState(mw)
        state.sweep_for_advancements(locations=mw.get_locations(world.player))
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(all(location.can_reach(state) for location in mw.get_locations(world.player)
                            if location.address is not None))


class TestSeating(unittest.TestCase):
    def test_fixed_key_route_uses_last_check_before_relic_gate(self):
        # pads-fixed-ut-vanilla case 449. A Trophy opens Dragon Mines.
        # The thirteenth Sapphire Relic must fit in the last open check.
        fixture = Path(__file__).parent / "fixtures" / "fixed_key_449.json"
        world = make_world(json.loads(fixture.read_text()), seed=702724170, stop_before="fill")
        mw = world.multiworld
        self.assertTrue(sphere0_guard._base_state(world).has("Key", world.player))
        self.assertNotIn("N. Tropy Clock", mw.early_items[world.player])
        distribute_items_restrictive(mw)
        self.assertTrue(any(loc.item.name == "N. Tropy Clock" for loc in mw.get_locations(world.player)))
        state = CollectionState(mw)
        state.sweep_for_advancements(locations=mw.get_locations(world.player))
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(all(loc.can_reach(state) for loc in mw.get_locations(world.player)
                            if loc.address is not None))

    def test_a_reservation_locks_nothing(self):
        world = make_world(dict(TIGHT), seed=2, stop_before="pre_fill")
        mw = world.multiworld
        pool = [item for item in mw.itempool if item.name == "Trophy"][:2]
        before = sum(loc.item is not None for loc in mw.get_locations(1))
        chosen = sphere0_guard._reserve(world, sphere0_guard._base_state(world), pool)
        self.assertEqual(len(chosen), 2)
        self.assertNotEqual(chosen[0][1], chosen[1][1])
        self.assertEqual(sum(loc.item is not None for loc in mw.get_locations(1)), before)

    def test_a_path_that_does_not_fit_seats_nothing(self):
        world = make_world(dict(TIGHT), seed=2, stop_before="pre_fill")
        mw = world.multiworld
        state = sphere0_guard._base_state(world)
        with mock.patch.object(sphere0_guard, "_reserve", lambda *_args: None), \
                mock.patch.object(sphere0_guard, "_first_key_tight", lambda *_args: True):
            sphere0_guard._seat_first_key(world, state)
        self.assertEqual(sum(loc.item is not None and loc.item.name == "Trophy" and loc.address is not None
                             for loc in mw.get_locations(1)), 0)

    def test_a_wide_first_key_is_left_to_the_fill(self):
        world = make_world(dict(TIGHT), seed=2, stop_before="pre_fill")
        with mock.patch.object(sphere0_guard, "_first_key_tight", lambda *_args: False):
            state = sphere0_guard._base_state(world)
            self.assertIs(sphere0_guard._seat_first_key(world, state), state)

    def test_an_opening_that_falls_short_is_taken_back(self):
        world = make_world(dict(TIGHT), seed=2, stop_before="pre_fill")
        mw = world.multiworld
        pool = list(mw.itempool)
        trophy = next(item for item in pool if item.name == "Trophy")
        spot = sphere0_guard._open_empty(world, sphere0_guard._base_state(world))[0]
        spot.place_locked_item(trophy)
        mw.itempool.remove(trophy)
        sphere0_guard._unlock(world, [("Trophy", spot.name)])
        self.assertIsNone(spot.item)
        self.assertFalse(spot.locked)
        self.assertIsNone(trophy.location)

    def assert_fills(self, options, seeds):
        for seed in seeds:
            with self.subTest(seed=seed):
                world = make_world(dict(options), seed=seed, stop_before="fill")
                distribute_items_restrictive(world.multiworld)
                self.assertTrue(world.multiworld.can_beat_game())

    def test_the_failing_shapes_fill(self):
        self.assert_fills(TIGHT, range(8))
        self.assert_fills(LETTERS, range(8))


class TestFillRegression(unittest.TestCase):
    def crystal_start(self):
        # Local seed 1252 using case 461's rolled options and the shared catalogue.
        fixtures = Path(__file__).parent / "fixtures"
        options = json.loads((fixtures / "crystal_opening_461.json").read_text())
        catalogue = json.loads((fixtures / "row13_auxiliary_start_132.json").read_text())
        options["custom_tracks"] = catalogue["options"]["custom_tracks"]
        world = make_world(options, seed=1252, stop_before="pre_fill")
        with mock.patch.object(sphere0_guard, "rescue_crystal_opening"):
            call_all(world.multiworld, "pre_fill")
        self.assertEqual(world._ctr_first_win_early, ("Blue CTR Token", 2))
        return world

    def test_crystal_start_leaves_a_route_past_skull_rock(self):
        world = self.crystal_start()
        mw = world.multiworld
        initial = mw.random.getstate()
        self.assertEqual(mw.local_early_items[1], {
            "Progressive Boost": 1, "Progressive Powerslide (Polar)": 1, "Blue CTR Token": 2})
        with mock.patch("Fill.distribute_items_restrictive", side_effect=AssertionError):
            sphere0_guard.rescue_crystal_opening(world)
        self.assertEqual(mw.random.getstate(), initial)
        self.assertFalse(mw.precollected_items[1])
        self.assertEqual(mw.local_early_items[1], {"Progressive Boost": 1, "Blue CTR Token": 2, "Key": 1})
        early = sphere0_guard._early_spots(world)
        self.assertEqual(len(early), 4)
        distribute_items_restrictive(mw)
        self.assertCountEqual([loc.item.name for loc in early],
                              ["Blue CTR Token", "Blue CTR Token", "Progressive Boost", "Key"])
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(mw.fulfills_accessibility())

    def test_crystal_start_preserves_marks_without_a_route(self):
        world = self.crystal_start()
        mw = world.multiworld
        marks = dict(mw.local_early_items[1])
        with mock.patch.object(sphere0_guard, "plan_opening", return_value=([], 1)):
            sphere0_guard.rescue_crystal_opening(world)
        self.assertEqual(mw.local_early_items[1], marks)
        with mock.patch.object(sphere0_guard, "plan_opening", side_effect=AssertionError):
            mw.early_items[1] = {"Key": 1}
            sphere0_guard.rescue_crystal_opening(world)
        self.assertEqual(mw.local_early_items[1], marks)

    def test_seed_445_narrow_start_keeps_key_and_seats_boost_past_target(self):
        world = self.fixture_world("row13_pooled_key_regression_445.yaml", 445, "pre_fill", legacy_opening)
        state = sphere0_guard._base_state(world)
        target = sphere0_guard.bootstrap_target(world)
        self.assertEqual((len(sphere0_guard._room(world, state)), target), (10, 12))
        ordinary, ordinary_room = sphere0_guard.plan_opening(world, state, target, set())
        key_items, key_room = sphere0_guard.plan_opening(world, state, target, set(), "Key")
        self.assertEqual([item.name for item in ordinary], ["Trophy"])
        self.assertEqual(sorted(item.name for item in key_items), ["Key", "Trophy"])
        self.assertEqual((ordinary_room, key_room), (13, 12))
        sphere0_guard.bootstrap_start(world)
        self.assertEqual([name for name, _ in world._ctr_start_bootstrap],
                         ["Key", "Trophy", "Progressive Boost"])
        self.assertTrue(all(world.multiworld.get_location(name, world.player).locked
                            for _, name in world._ctr_start_bootstrap))
        after = sphere0_guard._base_state(world)
        self.assertGreaterEqual(len(sphere0_guard._open_empty(world, after)), target + 1)

    def test_narrow_key_path_below_ordinary_room_still_reserves_key(self):
        world = self.fixture_world("row13_pooled_key_regression_445.yaml", 445, "pre_fill", legacy_opening)
        state = sphere0_guard._base_state(world)
        target = sphere0_guard.bootstrap_target(world)
        self.assertEqual(len(sphere0_guard._room(world, state)), 10)
        self.assertTrue(any(pad["entrance_req"].startswith("keys:")
                            for pad in world.ctr_content_plan["pads"]))
        original = sphere0_guard.plan_opening

        def with_extra_later_check(*args, **kwargs):
            # Model one further check opened by either Trophy route, while
            # retaining the real pooled Key, support items, and Key-gated pads.
            items, room = original(*args, **kwargs)
            return items, room + 1

        with mock.patch.object(sphere0_guard, "plan_opening", side_effect=with_extra_later_check):
            ordinary, ordinary_room = sphere0_guard.plan_opening(world, state, target, set())
            key_items, key_room = sphere0_guard.plan_opening(world, state, target, set(), "Key")
            self.assertEqual([item.name for item in ordinary], ["Trophy"])
            self.assertCountEqual([item.name for item in key_items], ["Key", "Trophy"])
            self.assertEqual((ordinary_room, key_room, target), (14, 13, 12))
            after = sphere0_guard._seat_first_key(world, state)
        self.assertTrue(after.has("Key", world.player))
        self.assertCountEqual([name for name, _ in world._ctr_start_bootstrap], ["Key", "Trophy"])

    def fixture_world(self, fixture, seed, stop_before, factory=make_world):
        path = Path(__file__).parent / "fixtures" / fixture
        base = plan_options(yaml.safe_load(path.read_text())["Crash Team Racing"])
        if base.get("custom_tracks") == {}:
            base.pop("custom_tracks")
        keep = {"track_modes", "item_pool", "trap_weights", "requirement_weights", "warp_pad_rules",
                "start_inventory_from_pool", "start_inventory"}
        rng = random.Random(seed)
        options = {name: (rng.choice([value for value, weight in setting.items()
                                      for _ in range(weight)])
                          if isinstance(setting, dict) and name not in keep and setting
                          and all(type(weight) is int for weight in setting.values()) else setting)
                   for name, setting in base.items() if name in ctrAPWorld.options_dataclass.type_hints}
        return factory(options, seed=seed, stop_before=stop_before)

    def test_fill_regression_seeds(self):
        cases = (("row13_fill_regression_4697.yaml", (137, 1668)),
                 ("row13_pooled_key_regression_445.yaml", (445,)))
        for fixture, seeds in cases:
            for seed in seeds:
                with self.subTest(fixture=fixture, seed=seed):
                    self.assert_fills_seed(fixture, seed)

    def assert_fills_seed(self, fixture, seed):
        world = self.fixture_world(fixture, seed, "fill")
        mw = world.multiworld
        distribute_items_restrictive(mw)
        state = CollectionState(mw)
        state.sweep_for_advancements(locations=mw.get_locations(world.player))
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(all(loc.can_reach(state) for loc in mw.get_locations(world.player)
                            if loc.address is not None))


class TestRankedOpenings(unittest.TestCase):
    """Run the original narrow-start seeds through current Relic rules and AP exclusions."""

    def test_fill_with_ranked_relics(self):
        from worlds.generic.Rules import exclusion_rules

        fixtures = Path(__file__).parent / "fixtures"
        auxiliary = json.loads((fixtures / "row13_auxiliary_start_132.json").read_text())
        pooled = json.loads((fixtures / "pooled_key_racer_448.json").read_text())
        pooled["custom_tracks"] = auxiliary["options"]["custom_tracks"]
        shuffled = yaml.safe_load((fixtures / "row13_shuffled_key_support.yaml").read_text())
        cases = [
            (985, shuffled["Crash Team Racing"]),
            (976354188, pooled),
            (auxiliary["seed"], auxiliary["options"]),
            (20866683, json.loads((fixtures / "large_pool_crystal_start_291.json").read_text())),
            (187121806, json.loads((fixtures / "pickup_start_187121806.json").read_text())),
            (445, None),
        ]
        for seed, options in cases:
            with self.subTest(seed=seed):
                world = (make_world(options, seed=seed, stop_before="pre_fill") if options is not None
                         else TestFillRegression().fixture_world("row13_pooled_key_regression_445.yaml",
                                                                seed, "pre_fill"))
                mw = world.multiworld
                self.assertTrue(world.ctr_bonus_relics <= world.options.exclude_locations.value)
                exclusion_rules(mw, world.player, world.options.exclude_locations.value)
                call_all(mw, "pre_fill")
                distribute_items_restrictive(mw)
                call_all(mw, "finalize_multiworld")
                state = CollectionState(mw)
                state.sweep_for_advancements()
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(all(loc.can_reach(state) for loc in mw.get_locations(world.player)
                                    if loc.address is not None))


class TestAuxiliaryOnlyOpening(unittest.TestCase):
    def world(self):
        path = Path(__file__).parent / "fixtures" / "row13_auxiliary_start_132.json"
        fixture = json.loads(path.read_text())
        return legacy_opening(fixture["options"], seed=fixture["seed"])

    def crystal_start(self):
        fixture = Path(__file__).parent / "fixtures" / "large_pool_crystal_start_291.json"
        return legacy_opening(json.loads(fixture.read_text()), seed=20866683)

    def assert_first_win_from_early_items(self, world, name, count):
        """pre_fill marks `count` copies of `name` as local early items and locks,
        removes and precollects nothing; AP's own fill then seats exactly those
        copies on checks open at the start, a win opens with them, and the
        slot fills completely."""
        mw, player = world.multiworld, world.player
        wins, _arena = sphere0_guard._unreached_wins(world, sphere0_guard._base_state(world))
        self.assertTrue(wins)
        start = sphere0_guard._early_spots(world)
        filled = [(loc, loc.item) for loc in mw.get_filled_locations(player)]
        pool = [id(item) for item in mw.itempool]
        call_all(mw, "pre_fill")
        self.assertEqual(world._ctr_first_win_early, (name, count))
        self.assertEqual(mw.local_early_items[player][name], count)
        self.assertIsNone(getattr(world, "_ctr_start_bootstrap", None))
        self.assertEqual([(loc, loc.item) for loc in mw.get_filled_locations(player)], filled)
        self.assertEqual([id(item) for item in mw.itempool], pool)
        self.assertFalse(mw.precollected_items[player])
        distribute_items_restrictive(mw)
        seated = [loc for loc in start if loc.locked and loc.item.name == name and loc.item.player == player]
        self.assertEqual(len(seated), count)
        events = [loc for loc in mw.get_locations() if loc.address is None and loc.item is not None]
        opening = CollectionState(mw)
        opening.sweep_for_advancements(locations=events)
        for loc in seated:
            opening.collect(loc.item, True)
        opening.sweep_for_advancements(locations=events)
        self.assertTrue(any(loc.can_reach(opening) for loc in wins))
        complete = CollectionState(mw)
        complete.sweep_for_advancements()
        self.assertTrue(mw.can_beat_game())
        self.assertTrue(all(loc.item and loc.can_reach(complete) for loc in mw.get_locations(player)
                            if loc.address is not None))
        return seated

    def test_single_crystal_arena_opens_another_win_through_early_items(self):
        # #323, case 291, seed 20866683: all 21 starting checks are Rampage
        # Ruins; every other win needs two Boosts.
        world = self.crystal_start()
        opening = sphere0_guard._room(world, sphere0_guard._base_state(world))
        self.assertEqual(len(opening), 21)
        self.assertTrue(all(loc.name.startswith("Rampage Ruins:") for loc in opening))
        seated = self.assert_first_win_from_early_items(world, "Progressive Boost", 2)
        self.assertTrue(all(loc in opening for loc in seated))

    def test_arena_with_a_single_item_exit_keeps_the_fill_and_rng(self):
        world = self.crystal_start()
        start = sphere0_guard._base_state(world)
        exit_win = next(loc for loc in self.wins(world) if not loc.can_reach(start))
        before = self.snapshot(world)
        # Another winning route opens with a single Key. The two-Boost path
        # still has more free checks, but the normal fill can use this exit.
        with mock.patch.object(exit_win, "can_reach", lambda state: state.has("Key", world.player)):
            self.assertIs(sphere0_guard._seat_first_win(world, start), start)
        self.assertEqual(self.snapshot(world), before)

    def test_arena_respects_nonlocal_boost_when_no_local_exit_exists(self):
        from worlds.generic.Rules import add_rule
        world = self.crystal_start()
        world.options.non_local_items.value.add("Progressive Boost")
        state = sphere0_guard._base_state(world)
        for loc in self.wins(world):
            if not loc.can_reach(state):
                add_rule(loc, lambda probe: probe.has("Progressive Boost", world.player, 2))
        before = self.snapshot(world)
        self.assertIs(sphere0_guard._seat_first_win(world, state), state)
        self.assertEqual(self.snapshot(world), before)

    # The early items are what is tested, not the first boost a narrow start gets.
    @mock.patch.object(sphere0_guard, "NARROW_BOOST_CHECKS", 0)
    def test_itemsanity_start_337034747_opens_a_win_through_early_items(self):
        # 132-track tracker arm, seed 337034747. The start is two Wumpa checks.
        # On main the bootstrap's weapons opened twelve Itemsanity checks and no
        # win, backwards fill put Relics on them and failed with 79 items left.
        # Every exit needs two Boosts or three Keys.
        fixture = Path(__file__).parent / "fixtures" / "itemsanity_start_337034747.json"
        world = make_world(json.loads(fixture.read_text()), seed=337034747, stop_before="pre_fill")
        start = sphere0_guard._early_spots(world)
        self.assertEqual(sorted(loc.name for loc in start),
                         ["Custom Track 108: Reach 10 Wumpa", "Custom Track 127: Reach 10 Wumpa"])
        self.assert_first_win_from_early_items(world, "Progressive Boost", 2)

    # The early items are what is tested, not the first boost a narrow start gets.
    @mock.patch.object(sphere0_guard, "NARROW_BOOST_CHECKS", 0)
    def test_pickup_start_187121806_opens_a_win_through_early_items(self):
        # Same arm, seed 187121806. On main two Sapphire Relics on the two
        # starting Wumpa checks opened thirteen Cortex Castle pickups and no
        # win, and the fill failed with 111 items left. The exit needs two Boosts.
        fixture = Path(__file__).parent / "fixtures" / "pickup_start_187121806.json"
        world = legacy_opening(json.loads(fixture.read_text()), seed=187121806)
        self.assertEqual(len(sphere0_guard._early_spots(world)), 2)
        self.assert_first_win_from_early_items(world, "Progressive Boost", 2)

    def test_first_win_never_marks_or_locks_more_than_two_copies(self):
        # Every win in reach of the start's tracks needs three Trophies: the
        # early pass is not asked for them and the fixed-Key reservation does
        # not lock them. With the limit raised the same start would ask for
        # three, so the limit is what refuses.
        world = self.world()
        mw, player = world.multiworld, world.player
        state = sphere0_guard._base_state(world)
        for loc in self.wins(world):
            if loc.parent_region.can_reach(state):
                loc.access_rule = lambda probe: probe.has("Trophy", player, 3)
        self.assertEqual(sphere0_guard.FIRST_WIN_MAX_COPIES, 2)
        before = self.snapshot(world)
        marks = (dict(mw.local_early_items[player]), dict(mw.early_items[player]))
        self.assertIsNone(sphere0_guard.mark_first_win_early(world))
        self.assertIs(sphere0_guard._seat_first_win(world, state), state)
        self.assertEqual((dict(mw.local_early_items[player]), dict(mw.early_items[player])), marks)
        self.assertEqual(self.snapshot(world), before)
        with mock.patch.object(sphere0_guard, "FIRST_WIN_MAX_COPIES", 3):
            self.assertEqual(sphere0_guard.mark_first_win_early(world), ("Trophy", 3))

    def test_fixed_key_plans_keep_the_reservation(self):
        world = self.world()
        world.ctr_content_plan.setdefault("fixed_items", {})["keys"] = True
        with mock.patch.object(sphere0_guard, "_seat_first_win") as seat:
            self.assertIsNone(sphere0_guard.mark_first_win_early(world))
            sphere0_guard.bootstrap_start(world)
        seat.assert_called_once()
        self.assertIsNone(getattr(world, "_ctr_first_win_early", None))

    def wins(self, world):
        kinds = content_plan.win_kinds(world.ctr_content_plan)
        return [loc for loc in world.multiworld.get_locations(world.player) if loc.address in kinds]

    def snapshot(self, world):
        mw = world.multiworld
        return (world.random.getstate(), [id(item) for item in mw.itempool],
                [(id(loc), id(loc.item), loc.locked) for loc in mw.get_filled_locations()],
                [id(item) for item in mw.precollected_items[world.player]])

    def test_real_wide_auxiliary_start_asks_for_both_boost_copies_early(self):
        world = self.world()
        state = sphere0_guard._base_state(world)
        self.assertEqual(len(sphere0_guard._room(world, state)), 27)
        self.assertFalse(any(loc.can_reach(state) for loc in self.wins(world)))
        self.assertEqual(sum(item.name == "Progressive Boost" for item in world.multiworld.itempool), 2)
        self.assert_first_win_from_early_items(world, "Progressive Boost", 2)

    def test_productive_wide_start_keeps_pool_placements_and_rng(self):
        world = make_world(dict(box_locations=True, progressive_boost="off", racer_locked_pads=0),
                           seed=1, stop_before="pre_fill")
        state = sphere0_guard._base_state(world)
        self.assertGreater(len(sphere0_guard._room(world, state)), 30)
        self.assertTrue(any(loc.can_reach(state) for loc in self.wins(world)))
        before = self.snapshot(world)
        self.assertIs(sphere0_guard._seat_first_win(world, state), state)
        self.assertEqual(self.snapshot(world), before)

    def test_capacity_only_fallback_is_not_a_winning_witness(self):
        world = self.world()
        state = sphere0_guard._base_state(world)
        key = next(item for item in world.multiworld.itempool if item.name == "Key")
        held = sphere0_guard._collect(world, state, [key])
        room = len(sphere0_guard._room(world, held))-1
        self.assertEqual(room, 27)
        self.assertFalse(any(loc.can_reach(held) for loc in self.wins(world)))
        before = self.snapshot(world)
        with mock.patch.object(sphere0_guard, "plan_opening", return_value=([key], room)):
            self.assertIs(sphere0_guard._seat_first_win(world, state), state)
        self.assertEqual(self.snapshot(world), before)

    def test_nonlocal_required_boost_is_not_reserved_or_granted(self):
        from worlds.generic.Rules import add_rule
        world = self.world()
        player = world.player
        world.options.non_local_items.value.add("Progressive Boost")
        for location in self.wins(world):
            add_rule(location, lambda state: state.has("Progressive Boost", player, 2))
        state = sphere0_guard._base_state(world)
        before = self.snapshot(world)
        self.assertIs(sphere0_guard._seat_first_win(world, state), state)
        self.assertEqual(self.snapshot(world), before)
        self.assertFalse(state.has("Progressive Boost", player))

    def test_later_copy_refusal_restores_rng_and_seats_nothing(self):
        world = self.world()
        copies = [item for item in world.multiworld.itempool if item.name == "Progressive Boost"]
        self.assertEqual(len(copies), 2)
        for location in world.multiworld.get_locations(world.player):
            old = location.item_rule
            location.item_rule = lambda item, old=old: old(item) and item is not copies[1]
        state = sphere0_guard._base_state(world)
        before = self.snapshot(world)
        reserve = sphere0_guard._reserve
        seen = []

        def observed(*args):
            chosen = reserve(*args)
            seen.append((chosen, world.random.getstate() != before[0]))
            return chosen

        with mock.patch.object(sphere0_guard, "_reserve", observed):
            self.assertIs(sphere0_guard._seat_first_win(world, state), state)
        self.assertEqual(seen, [(None, True)])
        self.assertEqual(self.snapshot(world), before)
