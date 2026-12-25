"""Team classes, starting ranks and combined racer items: YAML, item counts, logic
against the room data as the game reads it, refusals and the tracker restore."""
import copy
import io
import random
import unittest
from collections import Counter

from BaseClasses import CollectionState, ItemClassification
from Options import OptionError

from .. import content_plan, ctrAPWorld, custom_racers, racer_team
from .. import progressive_capability as pc
from ..notices import _state
from .test_content_plan import make_world
from .test_custom_racers import CODE, RICH, VELO, owned, room
from .test_racer_team import NUMBER, TeamBase, own, team_of, wire_of, world_of
from .test_win_logic_parity import WireEvaluator

COMBINED = dict(progressive_characters=True, progressive_boost="per_character")
STATS = dict(progressive_stats="per_character")
MIXED = dict(team_mode="custom", team_racers=["velo", "Crash Bandicoot", "Ripper Roo", "Polar"])
#: The game's racer numbers in the order of the item blocks.
BLOCK_ORDER = (0, 3, 6, 7, 1, 12, 10, 9, 11, 8, 5, 2, 4, 14, 15, 13)
PROFILES = {1: (1, 1, 1), 2: (1, 1, 0), 3: (2, 2, 1), 4: (3, 3, 2), 5: (1, 1, 2)}


class Client(WireEvaluator):
    """`win_logic` as the game reads it, with the racers, starting ranks and
    combined items of the room. Written from the room data alone."""

    def __init__(self, wire, received, bosses):
        super().__init__(wire["win_logic"], wire["ctr_options"], received, bosses, CODE)
        plan = wire["content_plan"]
        self.rows = plan.get("custom_racers", [])
        record = plan.get("racer_team", {})
        self.racers = record.get("team") or [*range(16), *(r["index"] for r in self.rows if not r["rival_only"])]
        self.start_ranks = dict(zip(record.get("team", ()), record.get("ranks", ())))
        self.combined = plan.get("racers", {}).get("combined", False)
        self.capability = plan.get("capability", {})

    def items(self, c):
        """(unlock, boost, first stat) codes of racer `c`."""
        if c > 15:
            block = 35150000 + 16 * self.rows[c - 16]["block"]
            return block + self.combined, block + (1 if self.combined else 2), block + 5
        slot = BLOCK_ORDER.index(c)
        chain = 35010031 + 4 * slot
        return (35010217 + slot,) * 2 + (chain + 1,) if self.combined else (35010123 + slot, chain, chain + 1)

    def _driveable(self, c):
        return c == self.start or not self.unlocks or self.count(self.items(c)[0]) >= 1

    def tree(self, c):
        """(Boost level, slide boosts, Blue Fire stage) of racer `c`, one copy at a time."""
        cap = self.capability
        most, slides_from, fire_from = cap.get("max_slides", 3), cap.get("slides", 0), cap.get("fire_tree", 0)
        stages = {0: [2], 1: [1], 2: [1, 2]}[cap.get("blue_fire", 0)] if cap.get("boost_blue_fire") else []
        own = lambda shared, place: (shared + 1 + BLOCK_ORDER.index(c) if c < 16
                                     else 35150000 + 16 * self.rows[c - 16]["block"] + place)
        level, slides, stage = (0 if self.boost_mode else 2), 0, 0
        if self.boost_mode:
            bundled = slides_from == 3
            line = [("level", 1), *[("slide", 2)] * (bundled and most > 1), ("level", 2),
                    *[("slide", n) for n in range(3, most + 1) if bundled],
                    *[("fire", n) for n in stages if not fire_from]]
            copies = (self.count(35010027) if self.boost_mode == 1
                      else self.count(self.items(c)[1]) - (self.combined and c != self.start))
            for what, value in line[:max(0, copies)]:
                if what == "level":
                    level, slides = value, max(slides, int(bundled))
                elif what == "slide":
                    slides = value
                else:
                    stage = value
        if slides_from in (1, 2):
            slides = min(most, self.count(35010233 if slides_from == 1 else own(35010233, 3)))
        elif not slides_from:
            slides = most
        if fire_from and stages:
            copies = min(len(stages), self.count(35010250 if fire_from == 1 else own(35010250, 4)))
            stage = stages[copies - 1] if copies else 0
        return level, slides if level else 0, stage if level == 2 else 0

    def _boost_ok(self, c, boost):
        if boost == 0 or self.boost_mode == 0 and self.capability.get("slides", 0) not in (1, 2):
            return True
        level, slides, stage = self.tree(c)
        return (level >= min(boost, 2) and slides >= min(boost, 3, self.capability.get("max_slides", 3))
                and stage >= boost - 2)

    def eval(self, term):
        if type(term) is bool or term[0] != "cap":
            return super().eval(term)
        _cap, boost, racer, *stats = term
        mode, profile = (stats + [0, 1])[:2] if len(stats) != 1 else (stats[0], 1)

        def meets(c):
            first = 35010028 if mode == 1 else self.items(c)[2]
            ranks = [min(4, start + self.count(first + n)) for n, start in enumerate(self.start_ranks.get(c, (0, 0, 0)))]
            return (self._driveable(c) and self._boost_ok(c, boost)
                    and (not mode or all(rank >= need for rank, need in zip(ranks, PROFILES[profile]))))
        return any(map(meets, self.racers if racer == -1 else [racer]))


def compare(mw, rng, states):
    """Every check of the first player in random states: the generator's logic
    against the room data. Returns how often a check was in logic."""
    world = mw.worlds[1]
    wire = wire_of(world)
    filled = [loc.item for loc in mw.get_filled_locations() if loc.address is not None and loc.item.player == 1]
    placed = {id(item) for item in filled}
    items = filled + [item for item in mw.itempool if item.player == 1 and id(item) not in placed and item.location is None]
    items = [item for item in items if item.advancement]
    events = [loc for loc in mw.get_locations(1) if loc.item is not None and loc.address is None]
    checks = [loc for loc in mw.get_locations(1) if loc.address is not None]
    yes = 0
    for number in range(states):
        part = (0, 1)[number] if number < 2 else rng.choice((.15, .35, .6, .85))
        state, received = CollectionState(mw), Counter()
        for item in items:
            if rng.random() < part:
                state.add_item(item.name, 1)
                received[item.code] += 1
        # The room data writes out what an event stands for, so collect each one that is open.
        won = []
        while opened := [loc for loc in events if loc not in won and loc.can_reach(state)]:
            won += opened
            for loc in opened:
                state.add_item(loc.item.name, 1)
            state.stale[1] = True
        client = Client(wire, received, sum(loc.item.name.endswith("Boss Race Won") for loc in won))
        for loc in checks:
            got = loc.can_reach(state)
            assert got == client.in_logic(loc.address), (number, loc.name, got, client.block["checks"][str(loc.address)])
            yes += got
    return yes


def record_of(world):
    return world.ctr_content_plan["racer_team"]


def pool_of(world):
    return Counter({row.name: row.base for row in world.ctr_content_items.rows if row.base})


def ignored(world):
    return " ".join(_state(world)["ignored"])


class TestTeamClasses(TeamBase):
    def test_class_stats(self):
        world = world_of(**MIXED, team_classes={"ripper_roo": "speed", "velo": "turning"}, starting_stat_class="turning",
                         starting_character="polar")
        self.assertEqual(team_of(world), [0, 6, 10, 16])
        self.assertEqual(record_of(world)["classes"], [None, None, 2, 3])
        self.assertNotIn("ranks", record_of(world))
        self.assertEqual(wire_of(world)["ctr_options"]["starting_stat_class"], 4)
        tracker = self.check(world)
        self.assertEqual(tracker.options.team_classes.value, {"Ripper Roo": "speed", "velo": "turning"})
        self.assertNotIn("classes", record_of(world_of(**MIXED, starting_stat_class="turning")))

    def test_refusals(self):
        for words, entries in ((("Pura", "not on your team"), {"Pura": "speed"}),
                               (("'mine'", "not on your team"), {"mine": "speed"}),
                               (("'Crash Bandicot'",), {"Crash Bandicot": "speed"}),
                               (("'polar' twice",), {"Polar": "speed", "polar": "speed"}),
                               (("'Polar'", "'fast'", "balanced"), {"Polar": "fast"}),
                               (("'Polar'", "[]"), {"Polar": []})):
            with self.subTest(entries):
                self.refuse("team_classes", *words, **MIXED, team_classes=entries)

    def test_ignored_with_a_notice(self):
        plain = world_of()
        world = world_of(team_classes={"nobody": "x"})
        self.assertEqual(wire_of(world), wire_of(plain))
        self.assertIn("Team Classes (Team Mode off)", ignored(world))
        self.assertEqual(ignored(plain), "")
        world = world_of(**MIXED, team_classes={"Polar": "speed"}, editable_stats="per_character")
        self.assertNotIn("classes", record_of(world))
        self.assertIn("Team Classes (Editable Stats on)", ignored(world))
        self.check(world)
        world = world_of(team_mode="random", starting_character="polar", team_classes={name: "speed" for name in NUMBER})
        self.assertEqual(record_of(world)["classes"], [2] * 4)
        self.assertIn("not drawn for the team", ignored(world))
        self.assertNotIn("Polar", ignored(world))


class TestStartingRanks(TeamBase):
    def test_the_ranks(self):
        options = dict(MIXED, team_classes={"Ripper Roo": "acceleration"}, starting_character="polar", **STATS)
        full = [[1, 1, 2], [0, 2, 3], [2, 3, 1], [3, 0, 0]]
        for mode, want in ((None, [[0, 0, 1], [0, 1, 2], [1, 2, 0], [2, 0, 0]]), ("class", full), ("very_low", None)):
            with self.subTest(mode=mode):
                world = world_of(**options, **({"team_starting_stats": mode} if mode else {}))
                self.assertEqual(record_of(world).get("ranks"), want)
                self.assertNotIn("classes", record_of(world))
                counts = pool_of(world)
                for name, row in zip(("Crash Bandicoot", "Polar", "Ripper Roo", VELO), want or [[0, 0, 0]] * 4):
                    self.assertEqual([counts[pc.stat_item_name(chain, name)] for chain in pc.STAT_CHAINS],
                                     [4 - rank for rank in row])
                tracker = self.check(world)
                self.assertEqual(tracker.options.team_starting_stats.current_key, mode or "one_below_class")
                self.assertEqual(tracker.options.team_classes.value, {"Ripper Roo": "acceleration"} if want else {})
                self.assertEqual(tracker.ctr_start_ranks, world.ctr_start_ranks)

    def test_the_own_classes(self):
        want = {0: 0, 1: 0, 11: 0, 14: 0, 15: 0, 3: 1, 4: 1, 8: 1, 2: 2, 5: 2, 9: 2, 12: 2, 6: 3, 7: 3, 10: 3, 13: 3}
        self.assertEqual(racer_team.OWN_CLASS, want)

    def test_the_class_of_the_starter(self):
        options = dict(team_mode="bandicoots", starting_stat_class="speed", starting_character="pura",
                       team_starting_stats="class", **STATS)
        for unlocks in (True, False):
            world = world_of(character_unlocks=unlocks, **options)
            self.assertEqual(record_of(world)["ranks"], [[1, 1, 2], [2, 3, 1], [0, 2, 3], [3, 0, 0]])
            self.assertEqual(self.check(world).options.team_classes.value, {})
        world = world_of(team_classes={"Pura": "balanced"}, **options)
        self.assertEqual(record_of(world)["ranks"][3], [1, 1, 2])
        self.assertEqual(self.check(world).options.team_classes.value, {"Pura": "balanced"})

    def test_shared_chains_reach_the_top_for_the_lowest(self):
        world = world_of(team_mode="cortex", team_starting_stats="class", progressive_stats="shared_global",
                         team_classes={"Tiny Tiger": "balanced", "Dingodile": "acceleration"})
        self.assertEqual(record_of(world)["ranks"], [[1, 1, 2], [1, 1, 2], [2, 3, 1], [2, 3, 1]])
        self.assertEqual([pool_of(world)[chain] for chain in pc.STAT_CHAINS], [3, 3, 3])
        self.check(world)

    def test_without_a_team_or_stats_nothing_changes(self):
        for base in ({}, dict(progressive_stats="shared_global")):
            self.assertEqual(wire_of(world_of(**base, team_starting_stats="class")), wire_of(world_of(**base)))
        plain = world_of(team_mode="bandicoots")
        self.assertEqual(wire_of(world_of(team_mode="bandicoots", team_starting_stats="class")), wire_of(plain))
        self.assertEqual(set(record_of(plain)), {"team", "openers"})

    def test_one_racer_meets_the_whole_gate(self):
        for mode, chains in (("shared_global", pc.SHARED_STAT_NAME), ("per_character", pc.STAT_NAME_BY_CHARACTER["Polar"])):
            world = world_of(team_mode="bandicoots", starting_character="crash_bandicoot", team_starting_stats="class",
                             progressive_stats=mode, relic_perfect_checks=True)
            top, _acceleration, _turning = pc.STAT_CHAINS
            state = CollectionState(world.multiworld)
            meets = lambda *mins, racer=None: pc.gate_satisfied(world, state, 1, stat_mins=dict(zip(pc.STAT_CHAINS, mins)),
                                                                required_character=racer)
            state.prog_items[1].clear()
            self.assertTrue(meets(1, 1, 2))
            self.assertFalse(meets(0, 2, 0), "Coco Bandicoot and Polar are locked")
            state.add_item("Polar", 1)
            self.assertTrue(meets(0, 2, 3))
            self.assertFalse(meets(1, 2, 0), "Crash Bandicoot has the speed and Polar the acceleration")
            self.assertFalse(meets(0, 2, 3, racer="Crash Bandicoot"))
            state.add_item(chains[top], 1)
            self.assertTrue(meets(1, 2, 3, racer="Polar"))
            self.assertEqual(meets(2, 0, 0, racer="Crash Bandicoot"), mode == "shared_global")
            self.assertEqual(world.create_item("Polar").classification, ItemClassification.progression)


class TestCombinedItems(TeamBase):
    def test_codes(self):
        self.assertEqual([CODE[f"Progressive {name}"] for name in pc.ROSTER], list(range(35010217, 35010233)))
        self.assertEqual((CODE["Progressive Crash Bandicoot"], CODE["Progressive Penta Penguin"]), (35010217, 35010232))
        self.assertLessEqual(set(pc.COMBINED_NAME_BY_CHARACTER.values()), set(CODE))
        self.assertLessEqual(set(pc.COMBINED_CODES), set(ctrAPWorld.item_name_groups["Characters"]))

    def test_the_refusal_names_both_options(self):
        for options in (dict(COMBINED, character_unlocks=False), dict(COMBINED, progressive_boost="shared_global"),
                        dict(progressive_characters=True)):
            self.refuse("progressive_characters", "character_unlocks", "progressive_boost", "per_character", **options)

    def test_the_items(self):
        for fire in (False, True):
            for team in (False, True):
                with self.subTest(fire=fire, team=team):
                    mw = room(dict(COMBINED, progressive_boost_blue_fire=fire, item_box_count=15, custom_racers=["velo", "mine"],
                                   rival_only_racers=["foe"], custom_racer_overrides=own("mine", "foe"),
                                   starting_character="polar", **(MIXED if team else {})))
                    items = Counter(owned(mw))
                    racers = {"Crash Bandicoot", "Ripper Roo", "Polar", VELO} if team else {*NUMBER, VELO, "Custom Racer 1"}
                    top = 3 if fire else 2
                    every = {*NUMBER, *custom_racers.NAMES}
                    self.assertEqual({name: n for name, n in items.items() if name in pc.COMBINED_NAME_BY_CHARACTER.values()},
                                     {f"Progressive {name}": top + (name != "Polar") for name in racers})
                    self.assertFalse([name for name in items if name in every or name.startswith("Progressive Boost")])
                    self.assertTrue(mw.can_beat_game() and mw.fulfills_accessibility())
                    world = mw.worlds[1]
                    self.assertIs(world.ctr_content_plan["racers"]["combined"], True)
                    self.assertTrue(world.create_item("Progressive Ripper Roo").advancement)
                    self.assertTrue(self.check(world).options.progressive_characters.value)

    def test_a_removed_oxide_has_none(self):
        self.assertNotIn("Progressive Nitros Oxide", pool_of(world_of(**COMBINED, remove_playable_oxide=True)))

    def test_names_of_your_own_racer(self):
        world = world_of(**COMBINED, custom_racers=["mine"], custom_racer_overrides=own("mine"))
        self.assertEqual(custom_racers.item_aliases(world.ctr_custom_racers)[35190001], "Progressive Mine")
        self.assertEqual(pool_of(world)["Progressive Custom Racer 1"], 3)

    def test_the_copies(self):
        world = world_of(**COMBINED, progressive_boost_blue_fire=True, starting_character="polar")
        state = CollectionState(world.multiworld)
        rank = lambda racer: next(n for n in range(3, -1, -1)
                                  if pc.gate_satisfied(world, state, 1, boost_min=n, required_character=racer))
        self.assertEqual(rank("Polar"), 0)
        self.assertFalse(pc.gate_satisfied(world, state, 1, required_character="Pura"))
        got = {"Polar": [], "Pura": []}
        for name, ranks in got.items():
            for _ in range(4):
                state.add_item(f"Progressive {name}", 1)
                ranks.append(rank(name))
        self.assertEqual(got, {"Polar": [1, 2, 3, 3], "Pura": [0, 1, 2, 3]})

    def test_a_lock_opens_with_the_first_copy(self):
        world = world_of(**COMBINED, racer_locked_pads=27)
        mw, locks = world.multiworld, 0
        for pad in world.ctr_content_plan["pads"]:
            if pad["racer_lock"] is None:
                continue
            name = f"Progressive {next(n for n in NUMBER if NUMBER[n] == pad['racer_lock'])}"
            state = CollectionState(mw)
            for item in mw.itempool:
                if item.advancement and item.name != name:
                    state.add_item(item.name, 1)
            door = mw.get_entrance(pad["id"], 1)
            self.assertFalse(door.access_rule(state))
            state.add_item(name, 1)
            self.assertTrue(door.access_rule(state))
            locks += 1
        self.assertGreater(locks, 10)
        self.check(world)

    def test_the_feature_place(self):
        features = world_of(**COMBINED, **MIXED).ctr_content_plan["required_features"]
        at = features.index("combined_racers_v1")
        self.assertEqual(features[at - 1:at + 2], ["racer_team_v1", "combined_racers_v1", "capability_packs_v1"])
        plain = world_of(progressive_boost="per_character").ctr_content_plan
        self.assertNotIn("combined", plain["racers"])
        self.assertNotIn("combined_racers_v1", plain["required_features"])

    def test_the_opening_model_never_sees_more_than_the_seed(self):
        """content_opening.PlanReach against the rules, with boost and locks."""
        from ..content_opening import plan_reach
        seen = 0
        for seed in range(4):
            world = world_of(seed, **COMBINED, racer_locked_pads=27, logic_difficulty="easy")
            reach, rng = plan_reach(world, world.ctr_content_plan), random.Random(seed)
            pool = [name for name, count in reach.pool.items() for _ in range(count)]
            by_code = {loc.address: loc for loc in world.multiworld.get_locations(1)}
            for part in (.2, .5, .8):
                held = [name for name in pool if rng.random() < part]
                state = CollectionState(world.multiworld)
                for name in held:
                    state.collect(world.create_item(name), True)
                state.sweep_for_advancements()
                for code in reach._sweep(reach._held(held)):
                    self.assertTrue(by_code[code].can_reach(state), by_code[code].name)
                    seen += 1
        self.assertGreater(seen, 200)


class TestRoomData(TeamBase):
    def refuse_changes(self, plan, changes):
        for label, change in changes.items():
            forged = copy.deepcopy(plan)
            change(forged)
            with self.subTest(label), self.assertRaises(OptionError):
                content_plan.validate(forged)

    def test_changed_classes_and_ranks(self):
        classes = world_of(**MIXED, team_classes={"Polar": "speed"}).ctr_content_plan
        ranks = world_of(**MIXED, **STATS).ctr_content_plan
        team = lambda **values: lambda p: p["racer_team"].update(values)
        self.refuse_changes(classes, {
            "three": team(classes=[None, 2, None]), "none set": team(classes=[None] * 4), "a fifth class": team(classes=[4] * 4),
            "ranks without stats": team(ranks=[[0, 0, 1]] * 4), "text": team(classes=["speed"] * 4)})
        self.refuse_changes(ranks, {
            "classes with stats": team(classes=[2] * 4), "three": team(ranks=ranks["racer_team"]["ranks"][:3]),
            "no class": team(ranks=[[1, 1, 1]] * 4), "two modes": team(ranks=[[1, 1, 2], *ranks["racer_team"]["ranks"][1:]]),
            "all lowest": team(ranks=[[0, 0, 0]] * 4), "a rank of 4": team(ranks=[[4, 0, 0]] * 4),
            "not the item counts": team(ranks=[[0, 0, 1]] * 4), "no ranks": lambda p: p["racer_team"].pop("ranks")})
        wire = wire_of(world_of(**MIXED, team_classes={"Polar": "speed"}))
        wire["ctr_options"].update(stat_source=2, stat_owner=1, stat_editing_allowed=True)
        with self.assertRaises(OptionError):
            make_world({}, seed=9, passthrough=wire)

    def test_changed_combined_items(self):
        plan = world_of(**COMBINED).ctr_content_plan
        self.refuse_changes(plan, {
            "false": lambda p: p["racers"].update(combined=False), "absent": lambda p: p["racers"].pop("combined"),
            "no feature": lambda p: p["required_features"].remove("combined_racers_v1"),
            "shared boost": lambda p: p["capability"].update(boost_mode=1)})

    def test_the_spoiler(self):
        def text(**options):
            out = io.StringIO()
            world_of(starting_character="crash_bandicoot", team_mode="bandicoots", **options).write_spoiler(out)
            return out.getvalue()
        first = "Team: Crash Bandicoot (start), Coco Bandicoot, Polar, Pura\n"
        self.assertIn(first + "Racing", text())
        self.assertIn(first + "  Crash Bandicoot: balanced class\n  Coco Bandicoot: speed class\n", text(team_classes={
            "Coco Bandicoot": "speed"}))
        self.assertIn(first + "  Crash Bandicoot: turning class, starts on Top Speed VERY LOW, Acceleration LOW, Turning "
                      "MEDIUM\n", text(starting_stat_class="turning", **STATS))
        self.assertIn("Polar: speed class, starts on Top Speed VERY LOW, Acceleration VERY LOW, Turning VERY LOW\n",
                      text(team_classes={"Polar": "speed"}, team_starting_stats="very_low", **STATS))
        self.assertIn(first + "  Crash Bandicoot: balanced class\n", text(**COMBINED))

    def test_the_texts_are_plain(self):
        for name in ("team_classes", "team_starting_stats", "progressive_characters", "starting_stat_class"):
            text = ctrAPWorld.options_dataclass.type_hints[name].__doc__
            self.assertTrue(text.isascii(), name)
            self.assertNotIn("--", text)


class TestTheGameAgrees(TeamBase):
    """The generator's logic and the room data give the same answer everywhere."""

    def test_random_states(self):
        rich = dict(RICH, shortcut_knowledge="hard", racer_locked_pads=12, hit_character=True)
        cases = {
            "ranks": dict(rich, **MIXED, team_starting_stats="class"),
            "shared ranks": dict(rich, **MIXED, progressive_stats="shared_global", progressive_boost="shared_global"),
            "combined": dict(rich, **COMBINED, progressive_boost_blue_fire=True, custom_racers=["velo"], progressive_stats="off"),
            "combined team": dict(rich, **MIXED, progressive_characters=True, itemsanity=True),
            "combined, shared stats": dict(rich, **MIXED, progressive_characters=True, progressive_stats="shared_global"),
        }
        for seed, (label, options) in enumerate(cases.items()):
            with self.subTest(label):
                self.assertGreater(compare(room(options, seed=seed), random.Random(seed), 10), 500)


class TestRooms(TeamBase):
    def test_rooms_fill_and_finish(self):
        for seed, mode in enumerate(("off", "misfits", "random", "custom")):
            with self.subTest(mode=mode):
                mw = room(dict(RICH, team_mode=mode, team_racers=["velo", "Polar", "mine", "N. Tropy"], racer_locked_pads=27,
                               progressive_characters=True, custom_racers=["velo", "mine"], custom_racer_overrides=own("mine"),
                               progressive_stats="shared_global" if seed % 2 else "per_character", hit_character=True,
                               team_starting_stats="class"), seed=seed)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                self.check(mw.worlds[1])


if __name__ == "__main__":
    unittest.main()
