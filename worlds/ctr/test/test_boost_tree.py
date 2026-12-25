"""Slide boosts and Blue Fire trees: item counts, ranks, logic against the room data
as the game reads it, refusals, old Blue Fire values and the tracker restore."""
import itertools
import random
from collections import Counter
from types import SimpleNamespace

from BaseClasses import ItemClassification
from Options import OptionError

from .. import boost_tree, content_capability, content_opening, content_plan, sphere0_guard
from .. import progressive_capability as pc
from ..Options import BlueFireTree, MaxPowerslideBoosts, ProgressiveBoostBlueFire, ProgressivePowerslide
from .test_custom_racers import CODE, VELO, room
from .test_racer_progression import Client, compare, pool_of
from .test_content_plan import make_world
from .test_racer_team import TeamBase, wire_of, world_of
from .test_start_opener import fixture, generate

PLATINUM = dict(item_pool=dict(base=dict(relics=dict(sapphire=18, gold=18, platinum=18))),
                relic_time_checks=dict(platinum=True))
ROOMY = dict(item_box_count=25, lap_completion_checks=True)
SUPER = {"Hot Air Skyway", "Cortex Castle", "N. Gin Labs", "Oxide Station", "Turbo Track"}


def record(**extra):
    return {**dict(boost_mode=1, boost_blue_fire=False, stats_mode=0, logic_difficulty=0, shortcut_knowledge=0, relic_ranks=1), **extra}


def every_tree():
    for boost, most, slides, fire, fire_tree in itertools.product(range(3), range(1, 6), range(4), range(4), range(3)):
        if slides != 3 or boost:
            yield boost_tree._tree(boost, most, slides, fire, fire_tree)


def platinum_ranks(world):
    titles = {t["id"]: t["display_name"] for t in world.ctr_content_plan["tracks"]}
    return {titles[c["owner"]]: c.get("boost", 0) for c in world.ctr_content_plan["checks"]
            if c["kind"] == "relic" and c["routes"][0]["award"] == "platinum"}


class TestTree(TeamBase):
    def test_needs_are_the_least_copies(self):
        """Against the game's walk over the copies of each line."""
        for tree in set(every_tree()):
            wire = dict(win_logic={"checks": {}}, ctr_options=dict(boost_mode=tree.boost, starting_character=0),
                        content_plan=dict(capability=dict(boost_mode=tree.boost, boost_blue_fire=bool(tree.fire), **tree.wire())))
            client = Client.__new__(Client)
            client.boost_mode, client.capability, client.combined, client.start, client.rows = tree.boost, wire["content_plan"]["capability"], False, 0, []
            chain = (35010027 if tree.boost == 1 else 35010031, 35010233 + (tree.slides == 2), 35010250 + (tree.fire_tree == 2))
            for copies in itertools.product(range(tree.line + 1), range(tree.most + 1 if tree.slide_items else 1),
                                            range(tree.stages + 1 if tree.fire_tree else 1)):
                client.count = lambda code: dict(zip(chain, copies)).get(code, 0)
                for rank in range(tree.top_rank + 1):
                    self.assertEqual(all(have >= need for have, need in zip(copies, tree.needs(rank))),
                                     client._boost_ok(0, rank) or not tree.ranked, (tree, copies, rank))
            self.assertEqual(boost_tree.of_record(wire["content_plan"]["capability"]), tree)

    def test_the_bundled_order(self):
        tree = boost_tree._tree(2, 5, 3, boost_tree.STAGES, 0)
        self.assertEqual((tree.line, tree.cost), (8, [0, 1, 3, 7, 8]))
        self.assertEqual(boost_tree._tree(1, 1, 3, 0, 0).line, 2)
        self.assertEqual(boost_tree._tree(1, 3, 0, 1, 0).cost[:4], [0, 1, 2, 3])

    def test_defaults_write_nothing(self):
        self.assertEqual(boost_tree._tree(1, 3, 0, 1, 0).wire(), {})
        self.assertNotIn("capability", world_of(progressive_powerslide="off").ctr_content_plan)
        for value in (True, 1, "true", "on", "1"):
            world = world_of(progressive_boost=1, progressive_boost_blue_fire=value)
            self.assertFalse(set(world.ctr_content_plan["capability"]) & set(boost_tree.KEYS))
            self.assertNotIn(boost_tree.FEATURE, world.ctr_content_plan["required_features"])
        self.assertEqual(boost_tree._tree(0, 3, 0, 3, 2).wire(), {}, "Blue Fire does nothing without boost")


class TestOptions(TeamBase):
    def test_old_blue_fire_values(self):
        for value in (True, 1, "true", "True", "on", "yes", "1", "all_pads"):
            self.assertEqual(ProgressiveBoostBlueFire.from_any(value).current_key, "all_pads", value)
        for value in (False, 0, "false", "off", "no", "none", "0"):
            self.assertEqual(ProgressiveBoostBlueFire.from_any(value).current_key, "off", value)
        self.assertEqual((MaxPowerslideBoosts.default, ProgressivePowerslide.default, BlueFireTree.default,
                          ProgressiveBoostBlueFire.default), (3, 0, 0, 0))

    def test_bundled_slides_need_boost(self):
        with self.assertRaisesRegex(OptionError, "progressive_powerslide.*progressive_boost"):
            world_of(progressive_powerslide="with_boost")

    def test_too_few_checks_names_settings_that_help(self):
        with self.assertRaises(OptionError) as caught:
            world_of(progressive_boost=2, progressive_powerslide="per_character", max_powerslide_boosts=5, progressive_stats=2,
                     item_box_count=0, podium_rungs=[], custom_racers=["velo"])
        text = str(caught.exception)
        for words in ("free checks", "progressive_powerslide: shared_global (80 fewer)", "max_powerslide_boosts: 1 (68 fewer)", "item_box_count"):
            self.assertIn(words, text)


    def test_the_settings_that_help_name_their_gain(self):
        plain = dict(progressive_boost=0, max_powerslide_boosts=3, progressive_powerslide=0, progressive_boost_blue_fire=0, blue_fire_tree=0)
        for tree in set(every_tree()):
            options = dict(zip(plain, tree))

            def copies(options):
                shim = SimpleNamespace(ctr_racers=pc.ROSTER, options=SimpleNamespace(progressive_stats=SimpleNamespace(value=0),
                                       **{name: SimpleNamespace(value=value) for name, value in options.items()}))
                return sum(pc.created_item_counts(shim).values())
            for setting, fewer in boost_tree.cheaper(tree, len(pc.ROSTER)):
                name, value = setting.split(": ")
                changed = dict(options, **{name: int(value) if value.isdigit() else dict(off=0, shared_global=1)[value]})
                self.assertEqual(copies(options) - copies(changed), fewer, (tree, setting))


class TestItems(TeamBase):
    def test_codes(self):
        for name, first, place in (("Progressive Powerslide", 35010233, 3), ("Progressive Blue Fire", 35010250, 4)):
            self.assertEqual(CODE[name], first)
            for slot, racer in enumerate(pc.ROSTER):
                self.assertEqual(CODE[f"{name} ({racer})"], first + 1 + slot)
            self.assertEqual((CODE[f"{name} ({VELO})"] - 35150000) % 16, place)

    def test_counts(self):
        for options, want in (
                (dict(progressive_boost=1, progressive_powerslide="with_boost", max_powerslide_boosts=4, progressive_boost_blue_fire="progressive"), {"Progressive Boost": 7}),
                (dict(progressive_boost=1, progressive_powerslide=1, progressive_boost_blue_fire="usf_only", blue_fire_tree=1),
                 {"Progressive Boost": 2, "Progressive Powerslide": 3, "Progressive Blue Fire": 1}),
                (dict(progressive_powerslide=1, max_powerslide_boosts=5, progressive_boost_blue_fire="progressive", blue_fire_tree=1), {"Progressive Powerslide": 5}),
                (dict(max_powerslide_boosts=1), {})):
            world = world_of(**options)
            pool = pool_of(world)
            self.assertEqual({k: v for k, v in pool.items() if k.split(" (")[0] in ("Progressive Boost", "Progressive Powerslide", "Progressive Blue Fire")}, want)
            self.check(world)

    def test_combined_and_team(self):
        world = world_of(**ROOMY, team_mode="bandicoots", progressive_characters=True, progressive_boost=2, starting_character="polar",
                         progressive_powerslide="with_boost", max_powerslide_boosts=5, progressive_boost_blue_fire="progressive")
        pool = pool_of(world)
        self.assertEqual([pool[f"Progressive {n}"] for n in ("Polar", "Pura", "N. Gin")], [8, 9, 0])
        world = world_of(**ROOMY, team_mode="bandicoots", progressive_boost=1, progressive_powerslide=2, progressive_boost_blue_fire="progressive", blue_fire_tree=2)
        pool = pool_of(world)
        self.assertEqual([(pool[f"Progressive Powerslide ({n})"], pool[f"Progressive Blue Fire ({n})"]) for n in ("Polar", "N. Gin")], [(3, 2), (0, 0)])
        self.check(world)

    def test_classification(self):
        blue = dict(progressive_boost=1, progressive_powerslide=1, progressive_boost_blue_fire="progressive", blue_fire_tree=1)
        for options, fire in ((dict(blue, logic_difficulty="medium"), ItemClassification.useful),
                              (dict(blue, logic_difficulty="easy", **PLATINUM), ItemClassification.progression)):
            world = world_of(**options)
            kinds = {item.name: item.classification for item in world.multiworld.itempool}
            self.assertEqual(kinds["Progressive Powerslide"], ItemClassification.progression)
            self.assertEqual(kinds["Progressive Blue Fire"], fire)


class TestRanks(TeamBase):
    def test_blue_fire_by_track(self):
        base = dict(progressive_boost=1, logic_difficulty="easy", **PLATINUM)
        for fire, here, elsewhere in (("off", 2, 2), ("all_pads", 3, 3), ("usf_only", 3, 2), ("progressive", 3, 4)):
            ranks = platinum_ranks(world_of(**base, progressive_boost_blue_fire=fire))
            self.assertEqual(len(ranks), 18)
            self.assertEqual(ranks, {name: here if name in SUPER else elsewhere for name in ranks}, fire)

    def test_custom_super_pads(self):
        track = dict(origin="custom", display_name="Turbo Track")
        for stated, want in ((True, 3), (False, 4), (None, 4)):
            package = dict(capabilities={} if stated is None else dict(super_turbo_pads=stated))
            self.assertEqual(boost_tree.track_fire(record(boost_blue_fire=True, blue_fire=2), track, package), want)
            self.assertEqual(boost_tree.track_fire(record(boost_blue_fire=True, blue_fire=1), track, package), 3 if stated else 0)

    def test_blue_fire_only_checks_go_without_a_super_pad(self):
        """Toasty Terrace has no super pad and TV World has one."""
        def seen(track, fire):
            world = world_of(custom_tracks=[track], required_entries=[track], progressive_boost=1, logic_difficulty="easy", itemboxsanity=50, wumpasanity="both",
                             item_box_count=50, progressive_boost_blue_fire=fire)
            self.check(world)
            ids = {t["id"] for t in world.ctr_content_plan["tracks"] if t["origin"] == "custom"}
            return Counter(c.get("boost", 0) for c in world.ctr_content_plan["checks"] if c["owner"] in ids and c["kind"] not in ("relic", "perfect"))
        toasty = {fire: seen("toasty-terrace", fire) for fire in ("off", "all_pads", "usf_only", "progressive")}
        self.assertEqual(toasty["usf_only"], toasty["off"])
        self.assertGreater(toasty["all_pads"][3], 0)
        self.assertEqual((toasty["progressive"][4], toasty["progressive"][3]), (toasty["all_pads"][3], 0))
        tv = {fire: seen("tv-world", fire) for fire in ("off", "all_pads", "usf_only", "progressive")}
        self.assertGreater(tv["all_pads"][3], 0)
        self.assertEqual(tv["all_pads"], tv["usf_only"])
        self.assertEqual(tv["all_pads"], tv["progressive"])
        self.assertEqual(tv["off"][3], 0)

    def test_slides_without_boost_keep_the_ranks(self):
        for extra in ({}, dict(custom_tracks=["royal-raceway"], required_entries=["royal-raceway"], logic_difficulty="hard")):
            on, off = (world_of(**extra, **o) for o in (dict(progressive_boost=1, progressive_powerslide=1), dict(progressive_powerslide=1)))
            capabilities = [dict(w.ctr_content_plan["capability"], boost_mode=0) for w in (on, off)]
            self.assertEqual(*capabilities)
            tracks = {t["id"]: t for t in off.ctr_content_plan["tracks"]}
            packages = {p["id"]: p for p in off.ctr_content_plan["packages"]}
            for check in off.ctr_content_plan["checks"]:
                if check["owner"] in tracks and check["kind"] in content_capability.RACE_KINDS:
                    track, award = tracks[check["owner"]], check["routes"][0]["award"]
                    self.assertEqual(*(content_capability.check_boost(track, check["kind"], award, w.ctr_content_plan["capability"], packages.get(track.get("package_id")))
                                       for w in (on, off)))
            self.assertEqual({c.get("boost", 0) for c in off.ctr_content_plan["checks"]}, {0, 1, 2})

    def test_turbo_weapon(self):
        """Using Turbo asks for Boost (and its slide), so nothing without Progressive Boost."""
        for boost, want in ((0, False), (1, True)):
            world = world_of(itemsanity=True, progressive_boost=boost, progressive_powerslide=1)
            rule = wire_of(world)["win_logic"]["checks"][str(CODE_OF_TURBO)]["rule"]
            self.assertEqual("'cap'" in str(rule), want, rule)


CODE_OF_TURBO = next(code for code, name in content_plan.LOCATION_BY_CODE.items() if name == "Itemsanity: Turbo")


class TestOpening(TeamBase):
    def test_the_forecast_reads_every_line(self):
        for options in (dict(progressive_boost=1, progressive_powerslide=1), dict(progressive_powerslide=2, character_unlocks=True, racer_locked_pads=8),
                        dict(progressive_boost=2, progressive_powerslide="with_boost", character_unlocks=True, racer_locked_pads=8),
                        dict(progressive_boost=2, progressive_powerslide=1, max_powerslide_boosts=1)):
            world = make_world(dict(options, logic_difficulty="easy"), seed=2, stop_before="pre_fill")
            lines = sphere0_guard.starting_lines(world)
            reach = content_opening.PlanReach(world.ctr_content_plan, world.ctr_content_items.rows, set(), *lines)
            state = sphere0_guard._base_state(world)
            pool = {}
            for item in world.multiworld.itempool:
                if item.advancement:
                    pool.setdefault(item.name, []).append(item)
            seen = set()
            for boost, slides, trophies in itertools.product(range(4), range(4), (0, 2)):
                held = (lines[0],) * boost + (lines[1],) * slides + ("Trophy",) * trophies
                if None in held or any(held.count(name) > len(pool.get(name, ())) for name in held):
                    continue
                with self.subTest(options=options, held=held):
                    items = [pool[name][held[:i].count(name)] for i, name in enumerate(held)]
                    room_left = reach.room(tuple(sorted(held)))
                    self.assertEqual(room_left, len(sphere0_guard._room(world, sphere0_guard._collect(world, state, items))))
                    seen.add(room_left)
            self.assertGreater(len(seen), 1)

    def test_a_shut_start_takes_boost_and_a_slide(self):
        for options, want in ((dict(progressive_powerslide=1), ("Progressive Boost", "Progressive Powerslide")),
                              (dict(progressive_powerslide=1, progressive_boost="off"), ("Progressive Powerslide",)),
                              (dict(progressive_powerslide="with_boost"), ("Progressive Boost",))):
            world = generate(fixture(**options), 1)
            self.assertEqual(world.ctr_start_opener, want)
            self.assertEqual(sorted(item.name for item in world.multiworld.precollected_items[1]), sorted(want))
            self.assertTrue(world.multiworld.fulfills_accessibility())


class TestRooms(TeamBase):
    def test_logic_is_the_room_data(self):
        velo = dict(ROOMY, custom_racers=["velo"], character_unlocks=True, logic_difficulty="easy", **PLATINUM)
        bundle = dict(velo, progressive_boost=2, progressive_powerslide="with_boost", max_powerslide_boosts=5, progressive_boost_blue_fire="progressive")
        for name, options in {
                "bundle": dict(bundle, progressive_characters=True, racer_locked_pads=9, hit_character=True),
                "apart": dict(velo, progressive_boost=2, progressive_powerslide=2, progressive_boost_blue_fire="progressive", blue_fire_tree=2, racer_locked_pads=6),
                "fire apart": dict(velo, progressive_boost=1, progressive_boost_blue_fire="progressive", blue_fire_tree=2, max_powerslide_boosts=1),
                "shared": dict(ROOMY, progressive_boost=1, progressive_powerslide=1, max_powerslide_boosts=2, progressive_boost_blue_fire="usf_only", blue_fire_tree=1, logic_difficulty="easy", **PLATINUM),
                "slides": dict(velo, progressive_powerslide=2, max_powerslide_boosts=4, racer_locked_pads=9, itemsanity=True),
                "team": dict(ROOMY, team_mode="cortex", progressive_boost=1, progressive_powerslide=2, progressive_stats=2, team_starting_stats="class")}.items():
            with self.subTest(name):
                mw = room(options, seed=11)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                self.assertGreater(compare(mw, random.Random(3), 10), 0)
                tracker = self.check(mw.worlds[1])
                for option in boost_tree.option_values({}):
                    want = getattr(mw.worlds[1].options, option).value
                    if option in ("progressive_boost_blue_fire", "blue_fire_tree") and not options.get("progressive_boost"):
                        want = 0
                    self.assertEqual(getattr(tracker.options, option).value, want, option)

    def test_the_features(self):
        world = world_of(max_powerslide_boosts=5)
        plan = world.ctr_content_plan
        at = plan["required_features"].index(boost_tree.FEATURE)
        self.assertEqual(plan["required_features"][at - 1], content_capability.FEATURE)
        self.assertEqual((plan["capability"]["boost_mode"], plan["capability"]["max_slides"]), (0, 5))
        self.assertFalse(any(c.get("boost") for c in plan["checks"]))

    def test_check_settings(self):
        ok = record(boost_blue_fire=True, max_slides=4, slides=3, blue_fire=2)
        content_capability.check_settings(ok)
        for change in (dict(max_slides=3), dict(max_slides=6), dict(slides=0), dict(blue_fire=3), dict(fire_tree=True),
                       dict(boost_blue_fire=False), dict(boost_mode=0, boost_blue_fire=False, blue_fire=None), dict(extra=1)):
            changed = {k: v for k, v in dict(ok, **change).items() if v is not None}
            with self.subTest(change), self.assertRaises(Exception):
                content_capability.check_settings(changed)
