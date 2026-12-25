"""Racer teams: who is on the team, what follows for items, locks, Hit checks and
bosses, the racers who open the field, and the Universal Tracker restore."""
import copy
import io
import json
import unittest

from Options import OptionError

from .. import boss_encounters as be
from .. import characters, content_bosses, content_plan, ctrAPWorld, custom_racers, racer_team
from .. import progressive_capability as pc
from .test_content_plan import make_world
from .test_custom_racers import MINE, RICH, VELO, logic_term, owned, room
from .test_hit_character_route import _grant, _hit_rule, _state_without

NUMBER = characters.ROSTER_CHARACTER_ID
THEMES = {"bandicoots": [0, 3, 6, 7], "cortex": [1, 2, 4, 5], "bosses": [8, 9, 10, 11], "misfits": [12, 13, 14, 15]}
WITH_OXIDE = [*be.OPPONENT_NAMES, "Nitros Oxide"]


def own(*keys, base="Tiny Tiger"):
    return {key: {**MINE, "id": f"test:{key}", "name": key.title(), "base": base} for key in keys}


def world_of(seed=7, **options):
    return make_world(options, seed=seed)


def wire_of(world):
    return json.loads(json.dumps(world.fill_slot_data()))


def team_of(world):
    return world.ctr_content_plan.get("racer_team", {}).get("team")


def openers_of(world):
    return world.ctr_content_plan.get("racer_team", {}).get("openers")


def hits(plan):
    return {check["location"] for check in plan["checks"] if check["kind"] == "hit"}


def garages(plan):
    return [e["opponent"]["character_id"] for e in plan["entries"] if "opponent" in e]


class TeamBase(unittest.TestCase):
    def check(self, world):
        """The plan validates and the tracker gives the same room back."""
        self.assertTrue(content_plan.validate(world.ctr_content_plan))
        wire = wire_of(world)
        tracker = make_world({}, seed=999, passthrough=wire)
        self.assertEqual(wire_of(tracker), wire)
        self.assertEqual((tracker.ctr_racers, tracker.ctr_team), (world.ctr_racers, world.ctr_team))
        return tracker

    def refuse(self, *words, **options):
        with self.assertRaises(OptionError) as caught:
            world_of(**options)
        for word in words:
            self.assertIn(word, str(caught.exception))
        self.assertNotIn("\u2014", str(caught.exception))


class TestTheFour(TeamBase):
    def test_no_team_draws_nothing_and_writes_nothing(self):
        world = world_of()
        plan = world.ctr_content_plan
        self.assertNotIn("racer_team", plan)
        self.assertNotIn(racer_team.FEATURE, plan["required_features"])
        state = world.random.getstate()
        self.assertEqual(racer_team.draw(world, frozenset()), ())
        self.assertEqual(racer_team.draw_openers(world, (), frozenset(), (), plan["entries"]), [])
        self.assertEqual(world.random.getstate(), state)
        self.assertEqual(wire_of(world_of(team_racers=["Polar", "nobody"])), wire_of(world))
        self.check(world)

    def test_the_named_teams(self):
        for mode, team in THEMES.items():
            for unlocks in (True, False):
                with self.subTest(mode=mode, unlocks=unlocks):
                    world = world_of(team_mode=mode, character_unlocks=unlocks)
                    self.assertEqual(team_of(world), team)
                    self.assertEqual({NUMBER[name] for name in world.ctr_racers}, set(team))
                    self.assertIn(NUMBER[world.ctr_starting_character], team)
                    self.assertEqual("racers" in world.ctr_content_plan, unlocks)
                    self.check(world)

    def test_a_custom_team(self):
        for unlocks in (True, False):
            world = world_of(team_mode="custom", team_racers=["Polar", "velo", "n_gin", "mine"], custom_racers=["extra"],
                             rival_only_racers=["foe"], custom_racer_overrides=own("mine", "extra", "foe"),
                             character_unlocks=unlocks, hit_character=True)
            rows = world.ctr_content_plan["custom_racers"]
            self.assertEqual([(row["index"], row["key"], row["rival_only"]) for row in rows],
                             [(16, "velo", False), (17, "mine", False), (18, "extra", True), (19, "foe", True)])
            self.assertEqual(team_of(world), [4, 6, 16, 17])
            self.assertEqual(world.ctr_racers, ("Polar", "N. Gin", VELO, "Custom Racer 1"))
            self.check(world)

    def test_a_random_team(self):
        options = dict(custom_racers=["velo", "mine"], rival_only_racers=["foe"], custom_racer_overrides=own("mine", "foe"),
                       oxide_final_guests=["Polar"], remove_playable_oxide=True)
        teams = [team_of(world_of(seed, team_mode="random", **options)) for seed in range(25)]
        self.assertGreater(len({tuple(team) for team in teams}), 15)
        for team in teams:
            self.assertEqual(len(set(team)), 4)
            self.assertFalse(set(team) & {6, 15, 18})
        self.assertTrue(any(n > 15 for team in teams for n in team))
        for starter, number in (("nitros_oxide", 15), ("fake_crash", 14)):
            for seed in range(5):
                world = world_of(seed, team_mode="random", starting_character=starter)
                self.assertIn(number, team_of(world))
                self.assertEqual(NUMBER[world.ctr_starting_character], number)
        for seed in range(5):
            world = world_of(seed, team_mode="random", starting_character="velo", custom_racers=["velo"])
            self.assertIn(16, team_of(world))
            self.assertEqual(world.ctr_starting_character, VELO)
        self.check(world)

    def test_a_random_team_is_never_on_one_base(self):
        keys = [f"r-{n}" for n in range(40)]
        for seed in range(4):
            world = world_of(seed, team_mode="random", custom_racers=keys, custom_racer_overrides=own(*keys),
                             starting_character="tiny_tiger")
            rows = world.ctr_content_plan["custom_racers"]
            self.assertGreater(len({n if n < 16 else rows[n - 16]["base"] for n in team_of(world)}), 1)

    def test_the_word_random(self):
        option = ctrAPWorld.options_dataclass.type_hints["team_mode"]
        self.assertEqual({option.from_any("random").current_key for _ in range(20)}, {"random_team"})

    def test_starters(self):
        for text in ("random_starter", "random_any"):
            seen = {world_of(seed, team_mode="misfits", starting_character=text).ctr_starting_character for seed in range(25)}
            self.assertEqual(seen, {CID for CID in NUMBER if NUMBER[CID] in THEMES["misfits"]})
        world = world_of(team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"], starting_character="velo")
        self.assertEqual(wire_of(world)["ctr_options"]["starting_character"], 16)


class TestErrors(TeamBase):
    def test_the_list(self):
        self.refuse("exactly 4", "lists 0", team_mode="custom")
        self.refuse("lists 3", team_mode="custom", team_racers=["Polar", "Pura", "velo"])
        self.refuse("lists 5", team_mode="custom", team_racers=["Polar", "Pura", "velo", "N. Gin", "Tiny Tiger"])
        self.refuse("'polar' twice", team_mode="custom", team_racers=["Polar", "polar", "Pura", "velo"])
        self.refuse("'Crash Bandicot'", team_mode="custom", team_racers=["Crash Bandicot", "Polar", "Pura", "velo"])
        self.refuse("'nobody'", "custom_racer_overrides", team_mode="custom", team_racers=["nobody", "Polar", "Pura", "velo"])
        self.refuse("listed twice", team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"],
                    custom_racers=["velo", "velo"])

    def test_the_starter(self):
        self.refuse("Polar", "cortex", "not on your team", team_mode="cortex", starting_character="polar")
        self.refuse("'velo'", "cortex", team_mode="cortex", starting_character="velo", custom_racers=["velo"])
        self.refuse("unknown value 'nobody'", team_mode="cortex", starting_character="nobody")

    def test_both_roles_are_named(self):
        self.refuse("Polar", "on your team", "oxide_final_guests", team_mode="bandicoots", oxide_final_guests=["polar"])
        mine = dict(team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"])
        self.refuse("'velo'", "on your team", "oxide_final_guests", oxide_final_guests=["velo"], **mine)
        self.refuse("'velo'", "on your team", "rival_only_racers", rival_only_racers=["velo"], **mine)
        self.refuse("Nitros Oxide", "on your team", "remove_playable_oxide", team_mode="misfits", remove_playable_oxide=True)
        # Without unlock items remove_playable_oxide does nothing.
        self.assertEqual(team_of(world_of(team_mode="misfits", remove_playable_oxide=True, character_unlocks=False)),
                         [12, 13, 14, 15])

    def test_one_base_for_all_four(self):
        four = dict(team_mode="custom", team_racers=["a", "b", "c", "d"], custom_racer_overrides=own("a", "b", "c", "d"))
        self.refuse("can hit Tiny Tiger", "same racer", "hit_character", hit_character=True, **four)
        self.check(world_of(**four))
        # A garage boss can be hit in the garage, whatever racer the player drives.
        roo = dict(four, custom_racer_overrides=own("a", "b", "c", "d", base="Ripper Roo"))
        self.check(world_of(hit_character=True, **roo))

    def test_an_override_for_an_ignored_teammate(self):
        world_of(team_racers=["mine"], custom_racer_overrides=own("mine"))
        self.refuse("'other'", "team_racers", team_racers=["mine"], custom_racer_overrides=own("other"))


class TestItemsAndLocks(TeamBase):
    def test_items_for_the_four_only(self):
        team = ["velo", "Polar", "Pura", "N. Gin"]
        names = {VELO, "Polar", "Pura", "N. Gin"}
        for unlocks in (True, False):
            mw = room(dict(RICH, team_mode="custom", team_racers=team, custom_racers=["mine"],
                           custom_racer_overrides=own("mine"), character_unlocks=unlocks))
            world, items = mw.worlds[1], owned(mw)
            every = set(NUMBER) | {VELO, "Custom Racer 1"}
            self.assertEqual({item for item in items if item in every},
                             names - {world.ctr_starting_character} if unlocks else set())
            self.assertEqual({item for item in items if item.endswith(")") and item.startswith("Progressive ")},
                             {pc.boost_item_name(n) for n in names}
                             | {pc.stat_item_name(chain, n) for n in names for chain in pc.STAT_CHAINS})
            self.assertEqual(items.count("Rival: Custom Racer 1"), 1)
            self.assertTrue(mw.can_beat_game())
            self.assertTrue(mw.fulfills_accessibility())

    def test_shared_chains_stay(self):
        shared = dict(progressive_boost="shared_global", progressive_stats="shared_global")
        def counts(world):
            names = [item.name for item in world.multiworld.itempool if item.name.startswith("Progressive ")]
            return {name: names.count(name) for name in names}
        self.assertTrue(counts(world_of(**shared)))
        self.assertEqual(counts(world_of(team_mode="cortex", **shared)), counts(world_of(**shared)))

    def test_locks_name_teammates(self):
        for seed in range(5):
            world = world_of(seed, team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"],
                             racer_locked_pads=27)
            locks = {pad["racer_lock"] for pad in world.ctr_content_plan["pads"]} - {None}
            start = wire_of(world)["ctr_options"]["starting_character"]
            self.assertEqual(locks, set(team_of(world)) - {start})
            self.check(world)


class TestHits(TeamBase):
    def test_who_has_a_check(self):
        world = world_of(team_mode="custom", team_racers=["velo", "Polar", "Ripper Roo", "N. Gin"], custom_racers=["mine"],
                         custom_racer_overrides=own("mine"), hit_character=True, oxide_final_guests=["Pura"])
        plan = world.ctr_content_plan
        self.assertEqual(hits(plan), {35025000 + n for n in range(16) if n not in (4, 6, 7, 10)} | {35190000})
        # Ripper Roo keeps his garage, and hitting him there is no check.
        self.assertIn(10, garages(plan))
        # The game still gets the sixteen racers.
        self.assertEqual(len(wire_of(world)["hit_character_encounters"]["locations"]), 16)
        self.check(world)

    def test_a_teammate_in_n_oxides_garage(self):
        for final in ("duel", "duo", "chaos"):
            world = world_of(team_mode="misfits", hit_character=True, oxide_goal="101_percent", oxide_1_optional="filler",
                             oxide_final_rivals=final)
            self.assertNotIn(35025015, hits(world.ctr_content_plan))
            self.assertEqual(garages(world.ctr_content_plan)[-1], 15)
            self.check(world)

    def test_the_player_needs_another_base(self):
        world = world_of(team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"], starting_character="velo",
                         hit_character=True, oxide_goal="disabled", bosses_required_goal=0, gems_required_goal=5)
        mw = world.multiworld
        state = _state_without(mw, *NUMBER, VELO)
        self.assertFalse(_hit_rule(mw, 15)(state), "Velo has N. Oxide's base")
        self.assertTrue(_hit_rule(mw, 1)(state))
        _grant(state, world, "Neo Cortex")
        self.assertFalse(_hit_rule(mw, 15)(state), "Neo Cortex is not on the team")
        _grant(state, world, "Polar")
        self.assertTrue(_hit_rule(mw, 15)(state))

    def test_openers_are_hit_from_the_start(self):
        world = world_of(team_mode="bandicoots", hit_character=True)
        self.assertEqual(openers_of(world), [12, 13, 14])
        state = _state_without(world.multiworld, *pc.ROSTER, "Key", "Trophy")
        for number in (12, 13, 14):
            name = f"Hit {characters.CHARACTER_ID_TO_NAME[number]}"
            self.assertTrue(world.multiworld.get_location(name, 1).access_rule(state), name)
            self.assertTrue(logic_term(world, name)(state), name)
        self.assertFalse(_hit_rule(world.multiworld, 8)(state), "Pinstripe waits for his garage")
        text = io.StringIO()
        world.write_spoiler(text)
        self.assertNotIn("Fake Crash has no unlock race", text.getvalue())

    def test_an_opener_with_a_garage_waits(self):
        shut = 0
        for seed in range(30):
            world = world_of(seed, team_mode="bandicoots", hit_character=True, boss_opponent_shuffle=True)
            state = _state_without(world.multiworld, *pc.ROSTER, "Key", "Trophy")
            held = set(garages(world.ctr_content_plan))
            routes = {check["location"]: tests for check, _location, tests in world.ctr_global_routes}
            for number in openers_of(world):
                name = f"Hit {characters.CHARACTER_ID_TO_NAME[number]}"
                got = world.multiworld.get_location(name, 1).access_rule(state)
                self.assertEqual(got, logic_term(world, name)(state))
                doors = [state.can_reach(region, "Region", 1) for region, _test, route in routes[35025000 + number]
                         if route["mode"] in content_bosses.MODES]
                self.assertEqual(bool(doors), number in held)
                self.assertEqual(got, any(doors) if doors else True, (seed, name))
                shut += bool(doors) and not got
        self.assertGreater(shut, 0)


class TestOpeners(TeamBase):
    def opening(self, team=(), hidden=(), bases=(), seated=(8, 9, 10, 11, 15)):
        rows = [dict(base=base, rival_only=False) for base in bases]
        numbers = [*team, *range(16, 16 + len(rows))]
        count, groups = racer_team._opening(numbers, frozenset(hidden), rows, set(seated))
        return count, [group for group in groups if group]

    def test_the_count(self):
        count = lambda *a, **k: self.opening(*a, **k)[0]
        self.assertEqual(count([0, 3, 6, 7]), 3)
        self.assertEqual(count([12, 13, 14, 15]), 0)
        self.assertEqual(count([0, 6, 10], bases=[15]), 1)
        # A custom teammate on Tiny Tiger: nobody of the group on that base races them.
        self.assertEqual(count([0, 6, 10], bases=[2]), 2)
        # The base has left the group itself.
        self.assertEqual(count([0, 6, 10], bases=[0]), 1)
        self.assertEqual(count([], bases=[2, 2, 3, 4]), 0)
        # Without a team every racer can be the player.
        self.assertEqual([count([], hidden=range(n)) for n in range(6)], [0, 1, 2, 3, 4, 5])
        self.assertEqual(count([0, 1, 2, 3], hidden=[4, 5, 6, 7, 12]), 7)

    def test_the_order(self):
        self.assertEqual(self.opening([0, 3, 6, 7])[1], [[12, 13, 14], [10], [9], [11], [8], [15]])
        self.assertEqual(self.opening([0, 3, 6, 7], seated=(12, 9, 0, 1, 15))[1],
                         [[13, 14], [12], [10], [11], [8], [9], [15]])
        # Fake Crash's seat is the player's on one racer, so another opener makes it the fewest.
        self.assertEqual(self.opening([0, 3, 6], bases=[14]), (2, [[12, 13], [10], [9], [11], [8], [15]]))

    def test_every_playable_racer_has_seven_opponents(self):
        for seed in range(30):
            keys = [f"r-{n}" for n in range(6)]
            overrides = {key: {**own(key)[key], "base": list(NUMBER)[(seed * 5 + n * 3) % 16]} for n, key in enumerate(keys)}
            guests = ["Polar", "Pura", "Coco Bandicoot"][:seed % 4]
            world = world_of(seed, team_mode=("random", "off")[seed % 3 == 0], custom_racers=keys, oxide_final_rivals="chaos",
                             custom_racer_overrides=overrides, oxide_final_guests=guests, boss_opponent_shuffle=seed % 2 == 0)
            plan = world.ctr_content_plan
            rows = plan["custom_racers"]
            team = set(team_of(world) or ())
            away = team | {NUMBER[name] for name in guests}
            field = set(range(8)) - away
            extra = set(openers_of(world) or ())
            self.assertFalse(extra & (away | field))
            bases = {n if n < 16 else rows[n - 16]["base"] for n in team or [*set(range(16)) - away, *range(16, 22)]}
            enough = lambda extra: all(len((field | extra) - {base}) >= 7 for base in bases)
            self.assertTrue(enough(extra))
            for one in extra:
                self.assertFalse(enough(extra - {one}))
            self.check(world)

    def test_surprises_without_a_team(self):
        world = world_of(oxide_final_guests=["Polar"], hit_character=True)
        self.assertEqual(team_of(world), [])
        self.assertEqual(len(openers_of(world)), 1)
        self.assertIn(racer_team.FEATURE, world.ctr_content_plan["required_features"])
        seen = {openers_of(world_of(seed, oxide_final_guests=["Polar"]))[0] for seed in range(20)}
        self.assertEqual(seen, {12, 13, 14})
        self.check(world)
        for guests in (["Fake Crash"], ["velo"]):
            self.assertNotIn("racer_team", world_of(oxide_final_guests=guests).ctr_content_plan)


class TestBosses(TeamBase):
    def test_teammates_are_not_drawn(self):
        for seed in range(12):
            for extra in ({}, dict(boss_track_shuffle=True, boss_track_assignment="character_home_track")):
                world = world_of(seed, team_mode="custom", team_racers=["velo", "Pinstripe", "Polar", "Nitros Oxide"],
                                 custom_racers=["velo"], boss_opponent_shuffle=True,
                                 boss_character_pool=[*WITH_OXIDE, "velo"], **extra)
                self.assertFalse(set(garages(world.ctr_content_plan)) & set(team_of(world)))
        self.check(world)

    def test_the_notice(self):
        notice = lambda **options: "\n".join(content_notices(world_of(team_mode="bandicoots", boss_opponent_shuffle=True, **options)))
        self.assertEqual(notice(), "")
        self.assertIn("left out Polar,", notice(boss_character_pool=["Polar", "N. Gin", "Tiny Tiger", "Pinstripe", "Dingodile"]))
        self.assertEqual(notice(boss_character_pool=["N. Gin", "Tiny Tiger", "Pinstripe", "Dingodile"]), "")

    def test_too_few_left(self):
        self.refuse("boss_opponent_shuffle", "on your team are left out", "Pinstripe", team_mode="bosses",
                    boss_opponent_shuffle=True, boss_character_pool=["Pinstripe", "Polar", "Pura", "N. Gin"])

    def test_without_the_shuffle_the_garages_stay(self):
        plan = world_of(team_mode="bosses", oxide_final_rivals="chaos", boss_kit_shuffle=True,
                        purple_cup_boss_gauntlet=True).ctr_content_plan
        self.assertEqual(garages(plan), [10, 9, 11, 8, 15, 15])


def content_notices(world):
    from ..notices import summary_lines
    return [line for line in summary_lines(world) if line.startswith("Boss Character Pool")]


class TestRoomData(TeamBase):
    def test_the_record_and_its_feature(self):
        world = world_of(team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"], hit_character=True,
                         progressive_boost="per_character")
        plan = world.ctr_content_plan
        self.assertEqual(list(plan["racer_team"]), ["team", "openers"])
        features = plan["required_features"]
        at = features.index("racer_team_v1")
        self.assertEqual(features[at - 2:at + 2],
                         ["character_unlocks_v1", "custom_racers_v1", "racer_team_v1", "capability_packs_v1"])

    def test_changed_room_data_is_refused(self):
        world = world_of(team_mode="custom", team_racers=["velo", "Polar", "Pura", "N. Gin"], custom_racers=["mine"],
                         custom_racer_overrides=own("mine"), hit_character=True, racer_locked_pads=6,
                         progressive_boost="per_character", starting_character="polar")
        plan = world.ctr_content_plan
        self.assertEqual((team_of(world), len(openers_of(world))), ([4, 6, 7, 16], 2))
        absent = next(n for n in (12, 13, 14) if n not in openers_of(world))
        changes = {
            "no record": lambda p, r: p.pop("racer_team"),
            "no feature": lambda p, r: p["required_features"].remove("racer_team_v1"),
            "both empty": lambda p, r: r.update(team=[], openers=[]),
            "no team": lambda p, r: r.update(team=[]),
            "three": lambda p, r: r.update(team=[4, 6, 16]),
            "order": lambda p, r: r.update(team=[6, 4, 7, 16]),
            "another original": lambda p, r: r.update(team=[3, 4, 6, 16]),
            "the rival": lambda p, r: r.update(team=[4, 6, 16, 17]),
            "nobody": lambda p, r: r.update(team=[4, 6, 7, 18]),
            "without the custom one": lambda p, r: r.update(team=[3, 4, 6, 7]),
            "no openers": lambda p, r: r.update(openers=[]),
            "one opener": lambda p, r: r["openers"].pop(),
            "a third opener": lambda p, r: r.update(openers=[12, 13, 14]),
            "opener order": lambda p, r: r["openers"].reverse(),
            "a boss first": lambda p, r: r.update(openers=[10, r["openers"][0]]),
            "opener of the first group": lambda p, r: r.update(openers=[3, *r["openers"][:1]]),
            "no opener list": lambda p, r: r.pop("openers"),
            "an extra key": lambda p, r: r.update(name="x"),
            "an outside starter": lambda p, r: p["racers"].update(starting_character=0),
            "an outside lock": lambda p, r: next(x for x in p["pads"] if x["racer_lock"] is not None).update(racer_lock=0),
            "a rival who plays": lambda p, r: p["custom_racers"][1].update(rival_only=False),
            "a missing Hit check": lambda p, r: p.update(checks=[c for c in p["checks"] if c["location"] != 35025001]),
        }
        for label, change in changes.items():
            forged = copy.deepcopy(plan)
            change(forged, forged["racer_team"])
            with self.subTest(label), self.assertRaises(OptionError):
                content_plan.validate(forged)
        # Which of the three opens is the seed's own choice.
        forged = copy.deepcopy(plan)
        forged["racer_team"]["openers"] = sorted([absent, openers_of(world)[0]])
        self.assertTrue(content_plan.validate(forged))

    def test_a_drawn_teammate_is_refused(self):
        plan = copy.deepcopy(world_of(team_mode="bandicoots", boss_opponent_shuffle=True).ctr_content_plan)
        next(e for e in plan["entries"] if e["id"] == content_bosses.entry_id(0))["opponent"]["character_id"] = 6
        with self.assertRaises(OptionError):
            content_plan.validate(plan)

    def test_a_starter_outside_the_team_is_refused_without_unlocks(self):
        wire = wire_of(world_of(team_mode="misfits", character_unlocks=False))
        wire["ctr_options"]["starting_character"] = 0
        with self.assertRaises(OptionError):
            make_world({}, seed=9, passthrough=wire)

    def test_the_tracker_options(self):
        world = world_of(team_mode="random", custom_racers=["velo"], starting_character="velo")
        options = self.check(world).options
        self.assertEqual(options.team_mode.current_key, "custom")
        rows = world.ctr_content_plan["custom_racers"]
        self.assertEqual(options.team_racers.value, [characters.CHARACTER_ID_TO_NAME[n] if n < 16 else rows[n - 16]["key"]
                                                     for n in team_of(world)])
        leaked = make_world(dict(team_mode="cortex", team_racers=["Polar"]), seed=3, passthrough=wire_of(world_of()))
        self.assertEqual((leaked.options.team_mode.current_key, leaked.options.team_racers.value), ("off", []))
        self.assertEqual(leaked.ctr_racers, pc.ROSTER)

    def test_the_spoiler(self):
        text = io.StringIO()
        world_of(team_mode="bandicoots", starting_character="crash_bandicoot").write_spoiler(text)
        self.assertIn("Team: Crash Bandicoot (start), Coco Bandicoot, Polar, Pura\n"
                      "Racing from the start: N. Tropy, Penta Penguin, Fake Crash\n", text.getvalue())
        text = io.StringIO()
        world_of().write_spoiler(text)
        self.assertNotIn("Racing from the start", text.getvalue())
        self.assertNotIn("Team:", text.getvalue())

    def test_the_texts_are_plain(self):
        for name in ("team_mode", "team_racers", "starting_character"):
            text = ctrAPWorld.options_dataclass.type_hints[name].__doc__
            self.assertTrue(text.isascii(), name)
            self.assertNotIn("--", text)


class TestTeamSizes(TeamBase):
    def test_sizes_and_legacy_draw(self):
        sizes = ctrAPWorld.options_dataclass.type_hints["team_size"]
        self.assertEqual(set(sizes.options.values()), {4, 8, 16, 24, 32})
        self.assertEqual(sizes.default, 4)
        with self.assertRaises(KeyError):
            sizes.from_any(12)
        for mode in ("random", "bandicoots", "off"):
            self.assertEqual(wire_of(world_of(team_mode=mode)), wire_of(world_of(team_mode=mode, team_size=4)))
        self.assertEqual(team_of(world_of(team_mode="misfits", team_size=32)), THEMES["misfits"])
        self.assertEqual(len(team_of(world_of(team_mode="random", team_size=8))), 8)

    def test_random_sizes_leave_seven_opponents_and_hold_the_starter(self):
        keys = [f"r-{n}" for n in range(34)]
        for size in (4, 8, 16, 24, 32):
            with self.subTest(size=size):
                world = world_of(team_mode="random", team_size=size, custom_racers=keys, starting_character=keys[0],
                                 custom_racer_overrides=own(*keys), oxide_final_guests=["Polar"],
                                 team_classes={keys[0]: "speed"})
                team = set(team_of(world))
                rows = world.ctr_content_plan["custom_racers"]
                self.assertEqual(len(team), size)
                self.assertIn(16, team)
                self.assertNotIn(6, team)
                self.assertEqual(wire_of(world)["ctr_options"]["starting_character"], 16)
                self.assertEqual(len(world.ctr_content_plan["racer_team"]["classes"]), size)
                opponents = (set(range(8)) | set(openers_of(world))) - team - {6}
                for n in team:
                    base = n if n < 16 else rows[n - 16]["base"]
                    self.assertGreaterEqual(len(opponents - {base}), 7)
                self.assertEqual(self.check(world).options.team_size.value, size)

    def test_explicit_sizes_keep_rival_unlocks_and_per_racer_items_separate(self):
        for size in (4, 8, 16, 24, 32):
            with self.subTest(size=size):
                keys = [f"r-{n}" for n in range(size - 1)]
                mw = room(dict(team_mode="custom", team_racers=["Crash Bandicoot", *keys],
                               custom_racers=["extra"], custom_racer_overrides=own(*keys, "extra"),
                               starting_character="crash_bandicoot", progressive_boost="per_character",
                               hit_character=True, character_unlocks=True))
                world, items = mw.worlds[1], owned(mw)
                self.assertEqual(len(team_of(world)), size)
                self.assertEqual(sum(name in world.ctr_racers for name in items), size - 1)
                self.assertEqual(items.count(f"Rival: Custom Racer {size}"), 1)
                self.assertEqual(sum(name.startswith("Progressive Boost (") for name in items), 2 * size)
                self.assertEqual(len(hits(world.ctr_content_plan)), 16)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                self.check(world)

    def test_wire_and_ranks(self):
        keys = [f"r-{n}" for n in range(32)]
        world = world_of(team_mode="custom", team_racers=keys, custom_racer_overrides=own(*keys),
                         progressive_stats="shared_global", team_starting_stats="class")
        self.check(world)
        plan = world.ctr_content_plan
        self.assertEqual(len(plan["racer_team"]["ranks"]), 32)
        self.assertIn("racer_team_v2", plan["required_features"])
        self.assertNotIn("racer_team_v1", plan["required_features"])
        for key in ("team", "ranks", "feature"):
            forged = copy.deepcopy(plan)
            if key == "feature":
                features = forged["required_features"]
                features[features.index("racer_team_v2")] = "racer_team_v1"
            else:
                forged["racer_team"][key].pop()
            with self.subTest(key=key), self.assertRaises(OptionError):
                content_plan.validate(forged)

    def test_no_room_for_an_opening_grid(self):
        self.refuse("team_size 32", "custom racers", team_mode="random", team_size=32)
        self.refuse("seven starting opponents", team_mode="custom", team_racers=list(NUMBER))

    def test_exactly_seven_opponents(self):
        keys = [f"r-{n}" for n in range(7)]
        world = world_of(team_mode="random", team_size=16, starting_character="crash_bandicoot",
                         custom_racers=keys, custom_racer_overrides=own(*keys))
        self.assertIn(NUMBER["Tiny Tiger"], team_of(world))
        self.assertEqual(len(set(range(16)) - set(team_of(world))), 7)
        self.check(world)
        self.refuse("seven opponents", team_mode="random", team_size=16, custom_racers=keys,
                    remove_playable_oxide=True, custom_racer_overrides=own(*keys, base="Nitros Oxide"))


class TestRooms(TeamBase):
    def test_rooms_fill_and_finish(self):
        for seed, mode in enumerate(("bandicoots", "cortex", "bosses", "misfits", "random", "custom")):
            with self.subTest(mode=mode):
                mw = room(dict(RICH, team_mode=mode, team_racers=["velo", "Polar", "mine", "N. Tropy"],
                               custom_racers=["velo", "mine"], custom_racer_overrides=own("mine"), hit_character=True,
                               racer_locked_pads=27, boss_opponent_shuffle=seed % 2 == 0, itemsanity=seed % 3 == 0), seed=seed)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                self.check(mw.worlds[1])
