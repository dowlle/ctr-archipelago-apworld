"""Custom racers: the index, the YAML settings, the items, racer locks, rivals,
garage bosses, their Hit checks, room names and the Universal Tracker restore."""
import copy
import io
import itertools
import json
import random
import unittest
from argparse import Namespace
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from BaseClasses import CollectionState, ItemClassification, MultiWorld, PlandoOptions
from Fill import distribute_items_restrictive
from Options import OptionError
from test.general import gen_steps
from worlds.AutoWorld import call_all

from .. import boss_encounters, characters, content_bosses, content_global_checks, content_plan, ctrAPWorld, custom_racers, hit_character, logic_terms, pad_spoiler
from .. import progressive_capability as pc
from ..content_plan_schema import validate_shape
from ..custom_track_datapackage import embed_track_names
from .test_content_plan import make_world
from .test_hit_character_route import _build, _grant, _hit_rule, _state_without

VELO = "Emperor Velo XVII"
VELO_ROW = {"index": 16, "key": "velo", "id": "ctr-ap:emperor-velo-xvii", "name": VELO, "base": 15,
            "class": "speed", "block": 0, "rival_only": False}
MINE = {"id": "test:my-racer", "name": "My Racer", "base": "Tiny Tiger", "class": "balanced"}
RICH = dict(progressive_boost="per_character", progressive_stats="per_character", item_box_count=15)
CODE = ctrAPWorld.item_name_to_id


def settings(racers=(), rivals=(), **overrides):
    """The three options as the generator holds them, from YAML values."""
    types = ctrAPWorld.options_dataclass.type_hints
    return SimpleNamespace(custom_racers=types["custom_racers"].from_any(list(racers)),
                           rival_only_racers=types["rival_only_racers"].from_any(list(rivals)),
                           custom_racer_overrides=types["custom_racer_overrides"].from_any(
                               {key.replace("_", "-"): value for key, value in overrides.items()}))


def room(*slots, seed=5):
    """A filled room with one CTR player per option mapping."""
    ids = range(1, len(slots) + 1)
    mw = MultiWorld(len(slots))
    mw.game = {p: ctrAPWorld.game for p in ids}
    mw.player_name = {p: f"P{p}" for p in ids}
    mw.set_seed(seed)
    args = Namespace()
    for name, cls in ctrAPWorld.options_dataclass.type_hints.items():
        setattr(args, name, {p: cls.from_any(copy.deepcopy(slots[p - 1].get(name, cls.default))) for p in ids})
        for option in getattr(args, name).values():
            if hasattr(option, "verify"):
                option.verify(ctrAPWorld, "player", PlandoOptions.items)
    mw.set_options(args)
    mw.set_item_links()
    mw.state = CollectionState(mw)
    for step in gen_steps:
        if step == "pre_fill":
            mw.link_items()
        call_all(mw, step)
    distribute_items_restrictive(mw)
    return mw


def logic_term(world, name):
    """The rule the room data carries for a check, as a test of a state."""
    return logic_terms.term_of(world.multiworld.get_location(name, 1)).term.compile()


def owned(mw, player=1):
    return [loc.item.name for loc in mw.get_filled_locations()
            if loc.address is not None and loc.item.player == player]


class TestIndexAndNames(unittest.TestCase):
    def test_the_bundled_index_follows_its_rules(self):
        self.assertEqual(custom_racers.INDEX["velo"], {
            "key": "velo", "id": VELO_ROW["id"], "name": VELO, "base": "Nitros Oxide", "class": "speed", "block": 0})
        rows = custom_racers.resolve(settings(custom_racers.INDEX))
        self.assertEqual(len(rows), len(custom_racers.INDEX))
        blocks = [row["block"] for row in rows]
        self.assertEqual(len(set(blocks)), len(blocks))
        self.assertTrue(all(0 <= block < custom_racers.FIRST_GENERAL_BLOCK for block in blocks))

    def test_registered_names_and_codes(self):
        for name, base in ((VELO, 35150000), ("Custom Racer 1", 35190000), ("Custom Racer 64", 35191008)):
            with self.subTest(name=name):
                self.assertEqual([CODE[item] for item in (
                    name, f"Progressive {name}", f"Progressive Boost ({name})", f"Progressive Powerslide ({name})",
                    f"Progressive Blue Fire ({name})", f"Progressive Top Speed ({name})",
                    f"Progressive Acceleration ({name})", f"Progressive Turning ({name})", f"Rival: {name}")],
                    list(range(base, base + 9)))
                self.assertEqual(ctrAPWorld.location_name_to_id[f"Hit {name}"], base)
        self.assertNotIn("Custom Racer 65", CODE)
        for name in custom_racers.NAMES:
            self.assertEqual(pc.BOOST_NAME_BY_CHARACTER[name], pc.boost_item_name(name))
            self.assertIn(pc.boost_item_name(name), CODE)
            self.assertLessEqual(set(pc.STAT_NAME_BY_CHARACTER[name].values()), set(CODE))


class TestSettings(unittest.TestCase):
    def refuse(self, *words, racers=(), rivals=(), **overrides):
        with self.assertRaises(OptionError) as caught:
            custom_racers.resolve(settings(racers, rivals, **overrides))
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_velo_by_short_name(self):
        self.assertEqual(custom_racers.resolve(settings(["velo"])), [VELO_ROW])
        self.assertEqual(custom_racers.resolve(settings()), [])

    def test_override_changes_only_what_it_names(self):
        self.assertEqual(custom_racers.resolve(settings(["velo"], velo={"class": "turning"})),
                         [{**VELO_ROW, "class": "turning"}])
        row, = custom_racers.resolve(settings(["velo"], velo={"base": "n_gin", "name": "Velo", "id": "x"}))
        self.assertEqual(row, {**VELO_ROW, "base": 4, "name": "Velo", "id": "x"})
        self.assertEqual(custom_racers.INDEX["velo"]["class"], "speed")

    def test_private_racers_take_the_general_places_in_order(self):
        rows = custom_racers.resolve(settings(
            ["my-racer", "velo", "other"], my_racer=MINE, other={**MINE, "id": "test:other", "name": "Other"}))
        self.assertEqual([(r["index"], r["key"], r["block"]) for r in rows],
                         [(16, "my-racer", 2500), (17, "velo", 0), (18, "other", 2501)])
        self.assertEqual(rows[0], {"index": 16, "key": "my-racer", "id": "test:my-racer", "name": "My Racer",
                                   "base": 2, "class": "balanced", "block": 2500, "rival_only": False})

    def test_rivals_come_after_the_playable_racers(self):
        rows = custom_racers.resolve(settings(
            ["my-racer"], ["other", "velo"], my_racer=MINE, other={**MINE, "id": "test:other", "name": "Other"}))
        self.assertEqual([(r["index"], r["key"], r["block"], r["rival_only"]) for r in rows],
                         [(16, "my-racer", 2500, False), (17, "other", 2501, True), (18, "velo", 0, True)])
        self.assertEqual(list(rows[0]), ["index", "key", "id", "name", "base", "class", "block", "rival_only"])

    def test_rival_errors_name_the_racer(self):
        self.refuse("'velo'", "both custom_racers and rival_only_racers", racers=["velo"], rivals=["velo"])
        self.refuse("'velo' is listed twice", rivals=["velo", "velo"])
        self.refuse("'vello'", "id, name, base, class", rivals=["vello"])
        self.refuse("'polar'", "original racer", rivals=["polar"], polar=MINE)
        self.refuse("'my-racer'", "'velo'", "same name", racers=["velo"], rivals=["my-racer"],
                    my_racer={**MINE, "name": VELO})
        self.refuse("'other'", "rival_only_racers", rivals=["velo"], other=MINE)
        with self.assertRaisesRegex(OptionError, "'velo' is in rival_only_racers"):
            make_world(dict(rival_only_racers=["velo"], starting_character="velo"), seed=4)

    def test_missing_fields_and_unknown_racers_are_named(self):
        self.refuse("'my-racer'", "base, class", racers=["my-racer"], my_racer={"id": "a", "name": "b"})
        self.refuse("'vello'", "id, name, base, class", racers=["vello"])

    def test_unknown_fields_and_values_are_named(self):
        self.refuse("'velo'", "unknown fields: colour", racers=["velo"], velo={"colour": "red"})
        self.refuse("'velo'", "class 'fast'", racers=["velo"], velo={"class": "fast"})
        self.refuse("'velo'", "base 'Mario'", racers=["velo"], velo={"base": "Mario"})
        self.refuse("'velo'", "base ['Polar']", racers=["velo"], velo={"base": ["Polar"]})
        self.refuse("'velo'", "class: turning", racers=["velo"], velo="turning")

    def test_duplicates_are_named(self):
        self.refuse("'velo' is listed twice", racers=["velo", "velo"])
        self.refuse("'my-racer'", "'velo'", "same id", racers=["velo", "my-racer"],
                    my_racer={**MINE, "id": VELO_ROW["id"]})
        self.refuse("'my-racer'", "'velo'", "same name", racers=["velo", "my-racer"], my_racer={**MINE, "name": VELO})

    def test_an_override_needs_its_racer(self):
        self.refuse("'velo'", "not in custom_racers", velo={"class": "turning"})

    def test_original_racers_cannot_be_used(self):
        for key in ("polar", "crash-bandicoot", "random", "random-any"):
            self.refuse(repr(key), "original racer", racers=[key], **{key: MINE})
        self.refuse("'my-racer'", "'Polar'", racers=["my-racer"], my_racer={**MINE, "name": "Polar"})
        self.refuse("'my-racer'", "'polar'", racers=["my-racer"], my_racer={**MINE, "id": "polar"})

    def test_bad_keys_and_texts_are_named(self):
        for key in ("Velo", "my racer", "my_racer", "a" * 65, 7, {"velo": 1}):
            self.refuse(repr(key), "not a racer key", racers=[key])
        for field, text in (("id", ""), ("id", "x" * 256), ("name", "\u00e9" * 33), ("name", "a\nb"), ("name", 5)):
            self.refuse("'my-racer'", field, racers=["my-racer"], my_racer={**MINE, field: text})

    def test_limits(self):
        many = {f"mine-{n}": {**MINE, "id": f"test:{n}", "name": f"Mine {n}"} for n in range(65)}
        names = list(many)
        rows = custom_racers.resolve(settings(names[:64], **{name: many[name] for name in names[:64]}))
        self.assertEqual(rows[-1]["block"], 2563)
        self.refuse("'mine-64'", "at most 64", racers=names, **many)
        self.refuse("'mine-64'", "at most 64", racers=names[:40], rivals=names[40:], **many)
        index = {f"i{n}": dict(key=f"i{n}", id=f"i:{n}", name=f"I {n}", base="Polar", block=n, **{"class": "speed"})
                 for n in range(129)}
        with patch.dict(custom_racers.INDEX, index, clear=True):
            self.assertEqual(custom_racers.resolve(settings(list(index)[:128]))[-1]["index"], 143)
            self.refuse("'i128'", "at most 128", racers=index)
            self.refuse("'i128'", "at most 128", racers=list(index)[:9], rivals=list(index)[9:])


class TestPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = make_world(dict(RICH, custom_racers=["velo"], starting_character="crash_bandicoot",
                                    racer_locked_pads=27), seed=3)
        cls.plan = cls.world.ctr_content_plan

    def test_no_custom_racers_leaves_no_trace(self):
        world = make_world(dict(RICH, racer_locked_pads=8), seed=3)
        self.assertNotIn("custom_racers", world.ctr_content_plan)
        self.assertNotIn(custom_racers.FEATURE, world.ctr_content_plan["required_features"])
        self.assertFalse(set(custom_racers.ITEM_CODES) & {i.name for i in world.multiworld.itempool})

    def test_record_and_feature(self):
        self.assertEqual(self.plan["custom_racers"], [VELO_ROW])
        features = self.plan["required_features"]
        self.assertEqual(features[features.index(content_plan.RACER_FEATURE) + 1], custom_racers.FEATURE)
        self.assertTrue(content_plan.validate(self.plan))

    def test_velo_has_the_items_of_any_racer(self):
        rows = {row["item"]: row["base"] for row in self.plan["items"]["rows"]}
        self.assertEqual({code: count for code, count in rows.items() if custom_racers.is_item(code)},
                         {35150000: 1, 35150002: 2, 35150005: 4, 35150006: 4, 35150007: 4})
        for pattern in ("{}", "Progressive Boost ({})", "Progressive Turning ({})"):
            mine, retail = (next(i for i in self.world.multiworld.itempool if i.name == pattern.format(name))
                            for name in (VELO, "Polar"))
            self.assertEqual(rows[mine.code], rows[retail.code])
            self.assertEqual(mine.classification, retail.classification)
            if pattern == "Progressive Turning ({})":
                self.assertEqual(mine.classification, ItemClassification.useful)
            else:
                self.assertTrue(mine.advancement)

    def test_a_pad_locked_to_velo_needs_him_and_his_boost(self):
        locks = {pad["id"]: pad["racer_lock"] for pad in self.plan["pads"] if pad["racer_lock"] is not None}
        self.assertIn(16, locks.values())
        checks = [check for check in self.plan["checks"] if check.get("boost") and all(
            locks.get(route["own_pad_id"]) == 16 for route in check["routes"])]
        self.assertTrue(checks)
        mw = self.world.multiworld
        boost = pc.boost_item_name(VELO)
        for check in checks:
            location = mw.get_location(content_plan.LOCATION_BY_CODE[check["location"]], 1)
            with self.subTest(check=location.name):
                state = _state_without(mw, VELO, boost)
                for _ in range(check["boost"]):
                    _grant(state, self.world, boost)
                self.assertFalse(location.can_reach(state), "locked without Velo")
                state = _state_without(mw, VELO, boost)
                _grant(state, self.world, VELO)
                for _ in range(check["boost"]):
                    self.assertFalse(location.can_reach(state), "another racer's boost must not count")
                    _grant(state, self.world, boost)
                self.assertTrue(location.can_reach(state))
        self.assertIn(VELO, "\n".join(pad_spoiler.lines(self.plan)))

    def test_logic_leaves_name_him_by_number(self):
        text = json.dumps(self.world.fill_slot_data()["win_logic"])
        self.assertRegex(text, r'\["cap", \d, 16')
        self.assertIn("35150000", text)

    def test_velo_can_start(self):
        world = make_world(dict(RICH, custom_racers=["velo"], starting_character="velo", racer_locked_pads=27), seed=4)
        plan, wire = world.ctr_content_plan, world.fill_slot_data()
        self.assertEqual(world.ctr_starting_character, VELO)
        self.assertEqual((plan["racers"]["starting_character"], wire["ctr_options"]["starting_character"]), (16, 16))
        names = [item.name for item in world.multiworld.itempool]
        self.assertNotIn(VELO, names)
        self.assertEqual(names.count("Nitros Oxide"), 1)
        self.assertNotIn(16, [pad["racer_lock"] for pad in plan["pads"]])

    def test_starter_must_be_listed(self):
        with self.assertRaisesRegex(OptionError, "'velo'.*custom_racers"):
            make_world(dict(starting_character="velo"), seed=4)

    def test_random_starts(self):
        types = ctrAPWorld.options_dataclass.type_hints
        drawn = {}
        for key in ("random_any", "random_starter"):
            world = SimpleNamespace(options=SimpleNamespace(
                starting_character=types["starting_character"].from_any(key),
                character_unlocks=types["character_unlocks"].from_any(True)),
                random=SimpleNamespace(choice=lambda names: drawn.setdefault(key, names)[0]))
            custom_racers.install(world, [VELO_ROW])
            characters.resolve_starting_character(world)
        self.assertEqual(drawn["random_any"], [*pc.ROSTER, VELO])
        self.assertNotIn(VELO, drawn["random_starter"])

    def test_character_unlocks_off(self):
        world = make_world(dict(RICH, custom_racers=["velo"], character_unlocks=False, starting_character="velo",
                                racer_locked_pads=5), seed=6)
        plan = world.ctr_content_plan
        self.assertNotIn("racers", plan)
        self.assertEqual(plan["custom_racers"], [VELO_ROW])
        self.assertIn(custom_racers.FEATURE, plan["required_features"])
        self.assertEqual(world.fill_slot_data()["ctr_options"]["starting_character"], 16)
        names = {item.name for item in world.multiworld.itempool}
        self.assertNotIn(VELO, names)
        self.assertIn(pc.boost_item_name(VELO), names)
        self.assertFalse(any(pad["racer_lock"] for pad in plan["pads"]))

    def test_changed_records_are_refused(self):
        changes = {
            "no list": lambda p: p.pop("custom_racers"),
            "empty list": lambda p: p.update(custom_racers=[]),
            "no feature": lambda p: p["required_features"].remove(custom_racers.FEATURE),
            "number": lambda p: p["custom_racers"][0].update(index=17),
            "block": lambda p: p["custom_racers"][0].update(block=2500),
            "extra field": lambda p: p["custom_racers"][0].update(team=1),
            "missing field": lambda p: p["custom_racers"][0].pop("id"),
            "base": lambda p: p["custom_racers"][0].update(base=16),
            "class": lambda p: p["custom_racers"][0].update({"class": "fast"}),
            "rival only": lambda p: p["custom_racers"][0].update(rival_only=True),
            "rival only text": lambda p: p["custom_racers"][0].update(rival_only="no"),
            "no rival only": lambda p: p["custom_racers"][0].pop("rival_only"),
            "starter": lambda p: p["racers"].update(starting_character=17),
            "second racer": lambda p: p["custom_racers"].append({**VELO_ROW, "index": 17}),
            "lock": lambda p: next(x for x in p["pads"] if x["racer_lock"] == 16).update(racer_lock=17),
        }
        for label, change in changes.items():
            forged = copy.deepcopy(self.plan)
            change(forged)
            with self.subTest(label), self.assertRaises(OptionError):
                content_plan.validate(forged)

    def test_only_a_racer_id_may_be_longer_than_other_texts(self):
        plan = copy.deepcopy(self.plan)
        plan["custom_racers"][0]["id"] = "x" * 255
        self.assertTrue(content_plan.validate(plan))
        plan["custom_racers"][0]["id"] += "x"
        with self.assertRaises(ValueError):
            validate_shape(plan)
        plan = copy.deepcopy(self.plan)
        plan["entries"][0]["id"] = "x" * 129
        with self.assertRaises(ValueError):
            validate_shape(plan)


class TestRivals(unittest.TestCase):
    """Rival items, Hit checks and their logic. `twin` has Velo's base, `mine` Tiny Tiger's."""
    OVERRIDES = {"twin": {**MINE, "id": "test:twin", "name": "Twin", "base": "Nitros Oxide"}, "mine": MINE}

    def build(self, racers=(), rivals=(), seed=3, **options):
        named = {*racers, *rivals}
        return make_world({"starting_character": "crash_bandicoot", "hit_character": True, **options,
                           "custom_racers": list(racers), "rival_only_racers": list(rivals),
                           "custom_racer_overrides": {k: v for k, v in self.OVERRIDES.items() if k in named}}, seed=seed)

    def can_hit(self, world, name, *held):
        """Is `Hit <name>` in logic with every item but the racers', plus `held`?"""
        mw = world.multiworld
        state = _state_without(mw, *characters.ROSTER_CHARACTER_ID, *custom_racers.ITEM_CODES)
        for item in held:
            _grant(state, world, item)
        # Every other item is held, so only the racers decide.
        rule = mw.get_location(f"Hit {name}", 1).access_rule
        self.assertEqual(rule(state), logic_term(world, f"Hit {name}")(state), "rule and exported term")
        return rule(state)

    def test_items_and_checks_of_a_mixed_seed(self):
        world = self.build(["velo"], ["twin", "mine"], **RICH)
        plan = world.ctr_content_plan
        self.assertTrue(content_plan.validate(plan))
        rows = {row["item"]: row["base"] for row in plan["items"]["rows"] if custom_racers.is_item(row["item"])}
        self.assertEqual(rows, {35150000: 1, 35150002: 2, 35150005: 4, 35150006: 4, 35150007: 4,
                                35190008: 1, 35190024: 1})
        hits = {c["location"]: c for c in plan["checks"] if c["kind"] == "hit"}
        self.assertEqual(list(hits), [*range(35025000, 35025016), 35150000, 35190000, 35190016])
        self.assertEqual([hits[code]["display_name"] for code in (35150000, 35190000, 35190016)],
                         [f"Hit {VELO}", "Hit Twin", "Hit My Racer"])
        for code in (35150000, 35190000, 35190016):
            self.assertEqual(hits[code]["routes"],
                             [r for r in hits[35025000]["routes"] if r["mode"] not in content_bosses.MODES])
            self.assertTrue(all(r["encounter_id"] is None for r in hits[code]["routes"]))
        for item in world.multiworld.itempool:
            if item.name in custom_racers.RIVAL_ITEMS:
                self.assertTrue(item.advancement)
        block = world.fill_slot_data()["hit_character_encounters"]
        self.assertEqual((block["schema"], len(block["locations"])), (3, 16))
        self.assertEqual(world.ctr_racers, (*pc.ROSTER, VELO))

    def test_balance(self):
        """A rivals-only racer adds one item and one check, a playable one a check beside its items."""
        plain = self.build().ctr_content_plan["items"]
        rival = self.build(rivals=["velo", "mine"]).ctr_content_plan["items"]
        playable = self.build(["velo"]).ctr_content_plan["items"]
        self.assertEqual((rival["coded_checks"], rival["filler_count"]), (plain["coded_checks"] + 2, plain["filler_count"]))
        self.assertEqual((playable["coded_checks"], playable["filler_count"]),
                         (plain["coded_checks"] + 1, plain["filler_count"]))
        off = self.build(hit_character=False).ctr_content_plan["items"]
        world = self.build(rivals=["velo", "mine"], hit_character=False)
        items = world.ctr_content_plan["items"]
        self.assertEqual((items["coded_checks"], items["filler_count"]), (off["coded_checks"], off["filler_count"] - 2))
        self.assertFalse(any(check["kind"] == "hit" for check in world.ctr_content_plan["checks"]))
        rivals = [item for item in world.multiworld.itempool if item.name in custom_racers.RIVAL_ITEMS]
        self.assertEqual([item.classification for item in rivals], [ItemClassification.filler] * 2)

    def test_a_rival_needs_his_item_and_another_base(self):
        world = self.build(rivals=["velo", "twin"], starting_character="nitros_oxide")
        twin = "Custom Racer 1"
        self.assertFalse(self.can_hit(world, VELO, f"Rival: {VELO}"), "the player drives his base")
        self.assertFalse(self.can_hit(world, VELO, "Polar"), "not joined")
        self.assertFalse(self.can_hit(world, VELO, "Polar", f"Rival: {twin}"), "another racer's item")
        self.assertTrue(self.can_hit(world, VELO, "Polar", f"Rival: {VELO}"))
        self.assertTrue(self.can_hit(world, twin, "Polar", f"Rival: {twin}", f"Rival: {VELO}"))
        world = self.build(rivals=["velo", "twin"])
        self.assertTrue(self.can_hit(world, twin, f"Rival: {twin}"), "the starter has another base")

    def test_a_playable_racer_joins_when_the_player_has_him(self):
        world = self.build(["velo", "twin"])
        twin = "Custom Racer 1"
        self.assertFalse(self.can_hit(world, VELO, twin, "Polar"))
        self.assertTrue(self.can_hit(world, VELO, VELO))
        world = self.build(["velo", "twin"], starting_character="velo")
        self.assertFalse(self.can_hit(world, VELO, twin, "Nitros Oxide"), "three racers with one base")
        self.assertFalse(self.can_hit(world, twin, twin))
        self.assertTrue(self.can_hit(world, VELO, "Polar"), "the starter is there at once")
        world = self.build(["velo"], ["twin"], character_unlocks=False)
        self.assertTrue(self.can_hit(world, VELO))
        self.assertFalse(self.can_hit(world, twin))
        self.assertTrue(self.can_hit(world, twin, f"Rival: {twin}"))

    def test_a_lock_with_the_same_base_proves_nothing(self):
        """Each pad route with a lock counts only for that racer, by base."""
        from ..content_global_checks import install
        world = self.build(["twin"], ["velo", "mine"], starting_character="nitros_oxide")
        mw, plan = world.multiworld, world.ctr_content_plan
        check = next(c for c in plan["checks"] if c["location"] == 35150000)
        route = check["routes"][0]
        pad = next(p for p in plan["pads"] if p["id"] == route["own_pad_id"])
        for lock, racer, opens in ((16, "Custom Racer 1", False), (15, None, False), (6, "Polar", True)):
            pad["racer_lock"] = lock
            install(world, check, mw.get_location(f"Hit {VELO}", 1), [(route["entry_id"], None, route)])
            with self.subTest(lock=lock):
                self.assertEqual(self.can_hit(world, VELO, f"Rival: {VELO}", "Polar", *([racer] if racer else [])), opens)
        self.assertFalse(self.can_hit(world, VELO, f"Rival: {VELO}", "Pura"), "the lock's racer, not any other")

    def test_a_weapon_is_needed_with_itemsanity(self):
        world = self.build(rivals=["velo"], itemsanity=True)
        state = _state_without(world.multiworld, *hit_character.HIT_METHOD_ITEMS)
        rule = world.multiworld.get_location(f"Hit {VELO}", 1).access_rule
        self.assertFalse(rule(state))
        _grant(state, world, hit_character.HIT_METHOD_ITEMS[0])
        self.assertTrue(rule(state))

    def test_a_rival_is_never_playable(self):
        for seed in range(12):
            world = self.build(["velo"], ["twin", "mine"], seed=seed, starting_character="random_any",
                               racer_locked_pads=27, **RICH)
            plan = world.ctr_content_plan
            self.assertLess(plan["racers"]["starting_character"], 17)
            self.assertFalse({p["racer_lock"] for p in plan["pads"]} & {17, 18})
            self.assertNotRegex(json.dumps(world.fill_slot_data()["win_logic"]), r'\["cap", \d, 1[78]')
            self.assertFalse({"Custom Racer 1", "Custom Racer 2"} & {i.name for i in world.multiworld.itempool})
        for change in (lambda p: p["racers"].update(starting_character=17),
                       lambda p: next(x for x in p["pads"] if x["racer_lock"] is not None).update(racer_lock=17),
                       lambda p: p["custom_racers"].reverse()):
            forged = copy.deepcopy(plan)
            change(forged)
            with self.assertRaises(OptionError):
                content_plan.validate(forged)

    def test_no_room_for_a_rival_item_is_refused(self):
        """Like any selected item: the ledger names the shortage and changes nothing."""
        filler = self.build(hit_character=False).ctr_content_items.filler_count
        with self.assertRaisesRegex(OptionError, "Short by"):
            self.build(rivals=["velo"], hit_character=False, item_pool={"extra": {"trophies": filler + 5}})

    def test_groups_of_hit_checks_skip_racers_the_seed_does_not_have(self):
        for rivals, kept in ((["velo"], {f"Hit {VELO}"}), ([], set())):
            mw = room(dict(rival_only_racers=rivals, hit_character=True, exclude_locations=["Hit Characters"]))
            names = {f"Hit {name}" for name in characters.ROSTER_CHARACTER_ID}
            self.assertEqual(mw.worlds[1].options.exclude_locations.value, names | kept)

    def test_128_racers(self):
        index = {f"i{n}": dict(key=f"i{n}", id=f"i:{n}", name=NAMES_128[n], base=list(characters.ROSTER_CHARACTER_ID)[n % 16],
                               block=(2500 + n if n < 64 else n), **{"class": "speed"}) for n in range(128)}
        # 64 general places and 64 made-up index racers, registered for this test only.
        own = {k: {f: v[f] for f in custom_racers.FACTS} for k, v in list(index.items())[:64]}
        with made_up_index({k: v for k, v in list(index.items())[64:]}):
            keys = list(index)
            for racers, rivals in ((keys[:40], keys[40:]), ([], keys)):
                world = make_world(dict(custom_racers=racers, rival_only_racers=rivals, custom_racer_overrides=own,
                                        hit_character=True, starting_character="crash_bandicoot"), seed=5)
                plan = world.ctr_content_plan
                self.assertTrue(content_plan.validate(plan))
                self.assertEqual(plan["custom_racers"][-1]["index"], 143)
                self.assertEqual(sum(c["kind"] == "hit" for c in plan["checks"]), 16 + 128)
                wire = json.loads(json.dumps(world.fill_slot_data()))
                self.assertEqual(json.loads(json.dumps(make_world({}, seed=9, passthrough=wire).fill_slot_data())), wire)
                distribute_items_restrictive(world.multiworld)
                self.assertTrue(world.multiworld.can_beat_game())
                self.assertTrue(world.multiworld.fulfills_accessibility())


NAMES_128 = [f"Custom Racer {n + 1}" if n < 64 else f"Index Racer {n}" for n in range(128)]


@contextmanager
def made_up_index(rows):
    """More indexed racers for one test, with their names registered everywhere."""
    names = {row["block"]: row["name"] for row in rows.values()}
    pairs = [(pattern.format(name), 35150000 + 16 * block + offset) for block, name in names.items()
             for offset, pattern in enumerate(custom_racers.ITEM_NAMES)]
    hits = {35150000 + 16 * block: f"Hit {name}" for block, name in names.items()}
    data = {name: dict(name=name, code=code, count=0, classification=ItemClassification.useful) for name, code in pairs}
    rivals = custom_racers.RIVAL_ITEMS | {f"Rival: {name}" for name in names.values()}
    with patch.dict(custom_racers.INDEX, rows), patch.dict(custom_racers.REGISTERED, names), \
            patch.dict(custom_racers.ITEM_CODES, dict(pairs)), patch.object(custom_racers, "RIVAL_ITEMS", rivals), \
            patch.dict(ctrAPWorld.item_name_to_id, dict(pairs)), patch.dict(ctrAPWorld._item_data_by_name, data), \
            patch.dict(ctrAPWorld.item_id_to_name, {code: name for name, code in pairs}), \
            patch.dict(content_plan.LOCATION_BY_CODE, hits), \
            patch.dict(content_plan.CTR_LOCATION_IDS, {name: code for code, name in hits.items()}), \
            patch.dict(ctrAPWorld.location_name_to_id, {name: code for code, name in hits.items()}), \
            patch.dict(ctrAPWorld.location_id_to_name, hits), \
            patch.dict(pc.BOOST_NAME_BY_CHARACTER, {n: pc.boost_item_name(n) for n in names.values()}), \
            patch.dict(pc.STAT_NAME_BY_CHARACTER, {n: {c: pc.stat_item_name(c, n) for c in pc.STAT_CHAINS}
                                                   for n in names.values()}):
        yield


class TestTracker(unittest.TestCase):
    def test_restore_from_slot_data(self):
        for start, unlocks in (("velo", True), ("polar", True), ("my-racer", False)):
            with self.subTest(start=start, unlocks=unlocks):
                world = make_world(dict(RICH, custom_racers=["my-racer", "velo"], starting_character=start,
                                        rival_only_racers=["twin"],
                                        character_unlocks=unlocks, racer_locked_pads=20, hit_character=True,
                                        custom_racer_overrides={"my-racer": MINE, "velo": {"class": "turning"},
                                                                "twin": {**MINE, "id": "t:twin", "name": "Twin"}}),
                                   seed=8)
                wire = json.loads(json.dumps(world.fill_slot_data()))
                other = make_world({}, seed=999, passthrough=wire)
                self.assertEqual(other.ctr_content_plan, world.ctr_content_plan)
                self.assertEqual(json.loads(json.dumps(other.fill_slot_data())), wire)
                self.assertEqual(other.ctr_starting_character, world.ctr_starting_character)
                self.assertEqual(other.ctr_racers, world.ctr_racers)
                self.assertEqual(other.ctr_racer_locks, world.ctr_racer_locks)
                self.assertEqual(other.multiworld.get_location("Hit Twin", 1).address, 35190016)
                self.assertEqual({(i.name, i.classification) for i in other.multiworld.itempool if i.code in range(35150000, 35200000)},
                                 {(i.name, i.classification) for i in world.multiworld.itempool if i.code in range(35150000, 35200000)})


class TestHitRoutes(unittest.TestCase):
    def test_a_custom_racer_cannot_prove_a_hit_on_his_base(self):
        """The game never seats the original racer a custom racer is based on."""
        for start in ("nitros_oxide", "velo"):
            with self.subTest(start=start):
                mw = _build(seed=1, hit_character=True, custom_racers=["velo"], starting_character=start,
                            oxide_goal="disabled", bosses_required_goal=0, gems_required_goal=5)
                world = mw.worlds[1]
                state = _state_without(mw, *characters.ROSTER_CHARACTER_ID, VELO)
                _grant(state, world, VELO)
                self.assertFalse(_hit_rule(mw, 15)(state))
                self.assertTrue(_hit_rule(mw, 0)(state), "Velo can hit anyone else")
                _grant(state, world, "Polar")
                self.assertTrue(_hit_rule(mw, 15)(state))

    def test_locked_pads_follow_the_same_rule(self):
        from ..content_global_checks import _appearance
        world = SimpleNamespace()
        custom_racers.install(world, [VELO_ROW])
        self.assertEqual(_appearance(15, VELO, world), ())
        self.assertEqual(_appearance(0, VELO, world), (VELO,))
        self.assertEqual(set(_appearance(15, None, world)), set(pc.ROSTER) - {"Nitros Oxide"})
        self.assertEqual(set(_appearance(0, None, world)), set(pc.ROSTER) - {"Crash Bandicoot"} | {VELO})


class TestRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        common = dict(RICH, racer_locked_pads=8, starting_character="crash_bandicoot")
        cls.mw = room(
            dict(common, custom_racers=["fast"], custom_racer_overrides={"fast": {**MINE, "name": "Fast"}}),
            dict(common, custom_racers=["slow", "velo"], custom_racer_overrides={
                "slow": {**MINE, "name": "Slow"}, "velo": {"name": "Velo"}}))

    def test_the_room_can_be_finished_and_has_every_item(self):
        self.assertTrue(self.mw.can_beat_game())
        self.assertTrue(self.mw.fulfills_accessibility())
        for player, names in ((1, ["Custom Racer 1"]), (2, ["Custom Racer 1", VELO])):
            for name in names:
                self.assertEqual(owned(self.mw, player).count(name), 1)
                self.assertEqual(owned(self.mw, player).count(pc.boost_item_name(name)), 2)

    def test_one_general_place_with_two_racers(self):
        game = ctrAPWorld.game
        registered = ctrAPWorld.get_data_package_data()
        multidata = {"datapackage": {game: registered}}
        embed_track_names(self.mw, multidata, game)
        package = multidata["datapackage"][game]
        names = {code: name for name, code in package["item_name_to_id"].items()}
        self.assertEqual(len(names), len(CODE))
        self.assertEqual(names[35190000], "Fast (P1, P1) / Slow (P2, P2)")
        self.assertEqual(names[35190002], "Progressive Boost (Fast) (P1, P1) / Progressive Boost (Slow) (P2, P2)")
        self.assertEqual(names[35190016], "Custom Racer 2")
        self.assertEqual(names[35150000], "Velo")
        self.assertEqual(names[35150005], "Progressive Top Speed (Velo)")
        self.assertEqual(package["item_name_groups"]["Custom Racer 1"], [names[35190000]])
        self.assertIn(names[35190000], package["item_name_groups"]["Characters"])
        self.assertEqual(registered["item_name_to_id"]["Custom Racer 1"], 35190000)

    def test_two_players_with_the_same_racer_share_his_name(self):
        slot = dict(custom_racers=["fast"], custom_racer_overrides={"fast": {**MINE, "name": "Fast"}})
        game = ctrAPWorld.game
        multidata = {"datapackage": {game: ctrAPWorld.get_data_package_data()}}
        embed_track_names(room(slot, slot), multidata, game)
        self.assertEqual(multidata["datapackage"][game]["item_name_to_id"]["Fast"], 35190000)


    def test_rivals_have_their_own_names_in_the_room(self):
        slots = [dict(rival_only_racers=["foe"], hit_character=hit, starting_character="polar",
                      custom_racer_overrides={"foe": {**MINE, "name": name}})
                 for name, hit in (("Fast", True), ("Slow", True), ("Plain", False))]
        mw = room(*slots)
        self.assertTrue(mw.can_beat_game() and mw.fulfills_accessibility())
        game = ctrAPWorld.game
        multidata = {"datapackage": {game: ctrAPWorld.get_data_package_data()}}
        embed_track_names(mw, multidata, game)
        package = multidata["datapackage"][game]
        items = {code: name for name, code in package["item_name_to_id"].items()}
        checks = {code: name for name, code in package["location_name_to_id"].items()}
        self.assertEqual(items[35190008], "Rival: Fast (P1, P1) / Rival: Slow (P2, P2) / Rival: Plain (P3, P3)")
        self.assertEqual(checks[35190000], "Hit Fast (P1, P1) / Hit Slow (P2, P2)")
        self.assertEqual(checks[35190016], "Hit Custom Racer 2")
        self.assertIn(checks[35190000], package["location_name_groups"]["Hit Characters"])
        self.assertIn(items[35190008], package["item_name_groups"]["Rivals"])
        text = io.StringIO()
        mw.worlds[1].write_spoiler(text)
        self.assertIn("CTR custom racer Custom Racer 1: Fast (foe), rival only\n", text.getvalue())


class TestFrameworkOptions(unittest.TestCase):
    def test_item_links_share_a_rival(self):
        slot = dict(rival_only_racers=["velo"], hit_character=True, item_links=[
            dict(name="Rivals", item_pool=["Rivals"], replacement_item="Wumpa Fruit", link_replacement=None)])
        mw = room(slot, slot)
        group, = mw.groups
        self.assertEqual(owned(mw, group).count(f"Rival: {VELO}"), 1)
        self.assertTrue(mw.can_beat_game() and mw.fulfills_accessibility())

    def test_item_links_share_a_custom_racer(self):
        slot = dict(custom_racers=["velo"], starting_character="crash_bandicoot", item_links=[
            dict(name="Racers", item_pool=["Characters"], replacement_item="Wumpa Fruit", link_replacement=None)])
        mw = room(slot, slot)
        group, = mw.groups
        self.assertIn(VELO, mw.groups[group]["item_pool"])
        self.assertEqual(owned(mw, group).count(VELO), 1)
        self.assertNotIn(VELO, owned(mw, 1))

    def test_a_custom_racer_can_be_a_starting_item_or_local(self):
        world = make_world(dict(custom_racers=["velo"], starting_character="polar",
                                start_inventory_from_pool={VELO: 1}), seed=2)
        self.assertIn(VELO, [item.name for item in world.multiworld.precollected_items[1]])
        self.assertNotIn(VELO, [item.name for item in world.multiworld.itempool])
        world = make_world(dict(custom_racers=["velo"], starting_character="polar", local_items=[VELO]), seed=2)
        self.assertEqual(world.options.local_items.value, {VELO})

    def test_groups_and_random_names_skip_racers_the_seed_does_not_have(self):
        types = ctrAPWorld.options_dataclass.type_hints
        for racers, kept in ((["velo"], {VELO}), ([], set())):
            with self.subTest(racers=racers):
                mw = room(dict(custom_racers=racers, starting_character="polar", local_items=["Characters"]))
                self.assertEqual(mw.worlds[1].options.local_items.value - set(pc.ROSTER), kept)
        from ..track_origins import legacy_option_world
        for view in (legacy_option_world(ctrAPWorld), legacy_option_world(ctrAPWorld, for_random=True)):
            self.assertFalse(view.item_names & set(custom_racers.ITEM_CODES))
            for members in view.item_name_groups.values():
                self.assertFalse(set(members) & set(custom_racers.ITEM_CODES))
        self.assertEqual(types["starting_character"].from_any("nitros_oxide").value, 16)

    def test_unused_items_stay_useful(self):
        world = make_world(dict(RICH, racer_locked_pads=5), seed=2)
        self.assertEqual(world.create_item(VELO).classification, ItemClassification.useful)


class TestBosses(unittest.TestCase):
    """Custom racers in the garages. `twin` has Velo's base, `mine` and `foe` Tiny Tiger's."""
    OVERRIDES = {**TestRivals.OVERRIDES, "foe": {**MINE, "id": "test:foe", "name": "Foe"}}
    build, can_hit = TestRivals.build, TestRivals.can_hit

    def bosses(self, pool, racers=("velo",), rivals=("mine",), **options):
        return self.build(list(racers), list(rivals), boss_opponent_shuffle=True, boss_character_pool=list(pool), **options)

    @staticmethod
    def seats(plan):
        """{garage: racer number}, 4 for N. Oxide's."""
        return {g: rows[0]["character_id"] for g, rows in content_bosses.plan_opponents(plan).items()}

    def test_garages_seat_custom_racers(self):
        world = self.bosses(["velo", "mine", "Polar", "Pura"])
        plan, wire = world.ctr_content_plan, world.fill_slot_data()
        self.assertTrue(content_plan.validate(plan))
        seats = self.seats(plan)
        self.assertEqual({seats[g] for g in range(4)}, {16, 17, 6, 7})
        self.assertEqual(seats[4], 15)
        block = wire["hit_character_encounters"]
        self.assertEqual({int(code): cid for code, cid in block["bosses"].items()},
                         {**{35011100 + g: seats[g] for g in range(4)}, 35011104: 15, 35011105: 15})
        self.assertEqual((block["schema"], len(block["locations"]), len(block["unlock_triggers"])), (3, 16, 8))
        # The bosses who lost their garage race from the start. No custom racer stands for the racer on his base.
        for guest in (8, 9, 10, 11):
            self.assertEqual(block["unlock_triggers"][str(guest)], {"kind": "boss", "any_of": []})
        self.assertEqual(block["unlock_triggers"]["15"], {"kind": "boss", "any_of": [35011104, 35011105]})
        hits = {c["location"]: c["routes"] for c in plan["checks"] if c["kind"] == "hit"}
        for number, code in ((16, 35150000), (17, 35190000)):
            garage = next(g for g in range(4) if seats[g] == number)
            route, = [r for r in hits[code] if r["mode"] in content_bosses.MODES]
            self.assertEqual(route, hits[code][-1])
            self.assertEqual((route["encounter_id"], route["award"]), (f"encounter/garage:{garage}/0", "hit"))
        self.assertFalse([r for r in hits[35025002] if r["mode"] in content_bosses.MODES], "Tiny Tiger sits nowhere")
        text = "\n".join(content_bosses.spoiler_lines(plan))
        self.assertIn(f"vs {VELO}", text)
        self.assertIn("vs My Racer", text)

    def test_names_that_are_no_racer_of_the_seed(self):
        for pool, name in ((["velo", "Polar", "Pura", "Vello"], "'Vello'"), (["twin", "Polar", "Pura", "N. Gin"], "'twin'"),
                           (["Velo", "Polar", "Pura", "N. Gin"], "'Velo'")):
            for on in (True, False):
                with self.assertRaisesRegex(OptionError, f"boss_character_pool names {name}.*custom_racers or rival_only"):
                    self.build(["velo"], boss_character_pool=pool, boss_opponent_shuffle=on)
        option = ctrAPWorld.options_dataclass.type_hints["boss_character_pool"]
        option.from_any(["velo"]).verify(ctrAPWorld, "player", PlandoOptions.items)
        self.assertNotIn("velo", option.default)

    def test_only_listed_racers_are_drawn(self):
        """Not listed, or the switch off: the plan is the one without the option."""
        plain = self.build(["velo"], ["mine"]).ctr_content_plan
        self.assertEqual(self.build(["velo"], ["mine"], boss_character_pool=["velo", "mine"]).ctr_content_plan, plain)
        for seed in range(6):
            plan = self.build(["velo"], ["mine"], boss_opponent_shuffle=True, seed=seed).ctr_content_plan
            self.assertLess(max(self.seats(plan).values()), 16)

    def test_oxides_garage_can_draw_a_custom_racer(self):
        for seed in range(30):
            world = self.bosses(["Nitros Oxide", "velo", "mine", "twin", "Polar"], rivals=["mine", "twin"], seed=seed,
                                oxide_goal="101_percent", oxide_1_optional="filler")
            plan = world.ctr_content_plan
            final = self.seats(plan)[4]
            if final >= 16:
                break
        self.assertGreaterEqual(final, 16)
        self.assertEqual(plan["bosses"]["oxide_in_pool"], True)
        self.assertTrue(content_plan.validate(plan))
        code = custom_racers.hit_code(plan["custom_racers"][final - 16])
        routes = next(c["routes"] for c in plan["checks"] if c["location"] == code)
        self.assertEqual([r["encounter_id"] for r in routes if r["mode"] == "boss_race"],
                         ["encounter/garage:4/0", "encounter/garage:4/1"])
        # Only N. Oxide's Challenge leads to him, so his check holds filler like an original racer's.
        location = world.multiworld.get_location(content_plan.LOCATION_BY_CODE[code], 1)
        self.assertEqual((location.item.name, location.locked), ("Wumpa Fruit", True))

    def test_home_tracks_are_those_of_the_base(self):
        shared = set()
        for seed in range(8):
            plan = self.bosses(["Nitros Oxide", "velo", "twin", "mine", "foe", "Tiny Tiger", "Polar", "N. Gin", "Pinstripe"],
                               rivals=["twin", "mine", "foe"], boss_track_shuffle=True, seed=seed).ctr_content_plan
            self.assertEqual(plan["bosses"]["track_assignment"], "character_home_track")
            self.assertTrue(content_plan.validate(plan))
            seats, tracks = self.seats(plan), {e["id"]: e.get("track_id") for e in plan["entries"]}
            venues = [tracks[content_bosses.entry_id(g)] for g in range(4)]
            self.assertEqual(len(set(venues)), 4)
            for g in range(4):
                base = seats[g] if seats[g] < 16 else plan["custom_racers"][seats[g] - 16]["base"]
                home = boss_encounters.HOME_TRACK[characters.CHARACTER_ID_TO_NAME[base]]
                self.assertEqual(venues[g], content_bosses.track_id_of(home))
                shared.update({seats[g]} & set(range(16, 20)))
        self.assertTrue(shared)
        forged = copy.deepcopy(plan)
        g, old = next((g, n) for g, n in seats.items() if g < 4)
        opponent = next(e for e in forged["entries"] if e["id"] == content_bosses.entry_id(g))["opponent"]
        opponent["character_id"] = 16 if old != 16 and old != 15 else 18
        with self.assertRaises(OptionError) as caught:
            content_plan.validate(forged)
        self.assertIn("races their home track", str(caught.exception.__context__))

    def test_too_few_home_tracks_are_refused(self):
        with self.assertRaisesRegex(OptionError, "home track of the racer it is based on.*My Racer, Foe"):
            self.bosses(["Tiny Tiger", "mine", "foe", "Polar"], rivals=["mine", "foe"], boss_track_shuffle=True)
        self.bosses(["Tiny Tiger", "mine", "foe", "Polar"], rivals=["mine", "foe"])
        # Garages with a boss cup race their legs, so there the home track does not count.
        self.bosses(["Tiny Tiger", "mine", "foe", "Polar"], rivals=["mine", "foe"], boss_track_shuffle=True, boss_cups=4)

    def test_the_distinct_draw_knows_when_it_is_possible(self):
        """Against every assignment, on small random pools."""
        rng = random.Random(4)
        for _ in range(400):
            names = "abcdefgh"[:rng.randint(2, 8)]
            home = {name: rng.choice("XYZW") for name in names}
            pools = [rng.sample(names, rng.randint(1, len(names))) for _ in range(rng.randint(2, 4))]
            homes = [rng.choice((home, home, {})) for _ in pools]
            good = {pick for pick in itertools.product(*pools) if len(set(pick)) == len(pick)
                    and len({h[n] for n, h in zip(pick, homes) if h}) == sum(map(bool, homes))}
            picked = boss_encounters._distinct_draw(rng, pools, homes)
            self.assertEqual(picked is not None, bool(good))
            if good:
                self.assertIn(tuple(picked), good)

    def shut(self, **options):
        """A world with Velo and My Racer behind Keys, and {name: (check, boss region)}."""
        for seed in range(40):
            world = self.bosses(["velo", "mine", "Polar", "Pura"], seed=seed, **options)
            garage = {cid: g for g, cid in self.seats(world.ctr_content_plan).items()}
            if garage[16] and garage[17]:
                return world, {VELO: content_bosses.entry_id(garage[16]), "Custom Racer 1": content_bosses.entry_id(garage[17])}
        self.fail("no seed")

    def test_a_boss_can_be_hit_by_any_racer_once_his_garage_opens(self):
        for start in ("nitros_oxide", "tiny_tiger", "velo"):
            with self.subTest(start=start):
                world, _regions = self.shut(starting_character=start)
                self.assertTrue(self.can_hit(world, VELO), "no unlock item, any base")
                self.assertTrue(self.can_hit(world, "Custom Racer 1"), "no Rival item, any base")
        world, _regions = self.shut(starting_character="nitros_oxide", boss_cups=4)
        self.assertTrue(self.can_hit(world, VELO))
        self.assertIn("boss_cup", {r["mode"] for c in world.ctr_content_plan["checks"] if c["location"] == 35150000
                                   for r in c["routes"]})

    def test_a_boss_waits_for_his_garage(self):
        """His item alone no longer brings him to the other races."""
        world, regions = self.shut()
        mw = world.multiworld
        for name, region in regions.items():
            location = mw.get_location(f"Hit {name}", 1)
            state = _state_without(mw, "Key")
            with self.subTest(name=name):
                self.assertTrue(state.has(name if name == VELO else f"Rival: {name}", 1))
                self.assertTrue(mw.get_location("Hit Coco Bandicoot", 1).can_reach(state), "races are open")
                self.assertFalse(state.can_reach(region, "Region", 1))
                self.assertFalse(location.access_rule(state))
                self.assertFalse(logic_term(world, f"Hit {name}")(state))

    def test_the_other_races_need_his_item_and_his_garage(self):
        """Without the boss route: his item AND the garage check, and a racer with another base."""
        world, regions = self.shut(starting_character="nitros_oxide")
        mw, plan = world.multiworld, world.ctr_content_plan
        tests = {check["location"]: tests for check, _location, tests in world.ctr_global_routes}
        for name, code, item in ((VELO, 35150000, VELO), ("Custom Racer 1", 35190000, "Rival: Custom Racer 1")):
            check = next(c for c in plan["checks"] if c["location"] == code)
            ordinary = [t for t in tests[code] if t[2]["mode"] not in content_bosses.MODES]
            self.assertEqual(len(ordinary), len(tests[code]) - 1)
            content_global_checks.install(world, check, mw.get_location(f"Hit {name}", 1), ordinary)
            with self.subTest(name=name):
                self.assertFalse(self.can_hit(world, name, "Polar"), "his item is missing")
                self.assertTrue(self.can_hit(world, name, "Polar", item))
                if name == VELO:
                    self.assertFalse(self.can_hit(world, name, item), "only racers with his base")
                state = _state_without(mw, "Key")
                self.assertFalse(mw.get_location(f"Hit {name}", 1).access_rule(state), "his garage is shut")
                self.assertFalse(logic_term(world, f"Hit {name}")(state))

    def test_changed_records_are_refused(self):
        world = self.bosses(["velo", "mine", "Polar", "Pura"])
        garage = {cid: g for g, cid in self.seats(world.ctr_content_plan).items()}
        opponent = lambda p, g: next(e for e in p["entries"] if e["id"] == content_bosses.entry_id(g))["opponent"]
        changes = {
            "no such racer": lambda p: opponent(p, garage[16]).update(character_id=18),
            "twice": lambda p: opponent(p, garage[17]).update(character_id=16),
            "swapped, routes left": lambda p: (opponent(p, garage[16]).update(character_id=17),
                                               opponent(p, garage[17]).update(character_id=16)),
            "in Oxide's garage": lambda p: opponent(p, 4).update(character_id=16),
            "no boss route": lambda p: next(c for c in p["checks"] if c["location"] == 35150000)["routes"].pop(),
        }
        for label, change in changes.items():
            forged = copy.deepcopy(world.ctr_content_plan)
            change(forged)
            with self.subTest(label), self.assertRaises(OptionError):
                content_plan.validate(forged)
        for number in (18, 6, 15):
            wire = json.loads(json.dumps(world.fill_slot_data()))
            wire["hit_character_encounters"]["bosses"][str(35011100 + garage[16])] = number
            with self.assertRaises(OptionError):
                make_world({}, seed=9, passthrough=wire)

    def test_restore_from_slot_data(self):
        for options in (dict(boss_cups=2, boss_kit_shuffle=True, purple_cup_boss_gauntlet=True),
                        dict(boss_track_shuffle=True, oxide_final_track="vortex_chaos"), dict(hit_character=False)):
            world = self.bosses(["Nitros Oxide", "velo", "mine", "twin", "Polar", "Pura"], rivals=["mine", "twin"], seed=8,
                                **options)
            wire = json.loads(json.dumps(world.fill_slot_data()))
            other = make_world({}, seed=999, passthrough=wire)
            self.assertEqual(json.loads(json.dumps(other.fill_slot_data())), wire)
            self.assertEqual(content_bosses.spoiler_lines(other.ctr_content_plan),
                             content_bosses.spoiler_lines(world.ctr_content_plan))
        with self.subTest("chaos and gauntlet texts"):
            plan = self.bosses(["velo", "mine", "Polar", "Pura"], boss_kit_shuffle=True, purple_cup_boss_gauntlet=True,
                               oxide_final_track="vortex_chaos").ctr_content_plan
            lines = [line for line in content_bosses.spoiler_lines(plan) if "chaos" in line or "gauntlet" in line]
            self.assertEqual(len(lines), 2)
            for line in lines:
                self.assertIn(VELO, line)
                self.assertIn("My Racer", line)

    def test_random_rooms_fill_and_finish(self):
        """Every check can be reached, with custom racers in the garages."""
        seated = set()
        for seed in range(12):
            pick = random.Random(seed)
            pool = ["velo", "mine", "twin", "foe", *pick.sample(boss_encounters.POOL_NAMES, 5)]
            slot = dict(custom_racers=["velo", "foe"], rival_only_racers=["twin", "mine"],
                        custom_racer_overrides={k: v for k, v in self.OVERRIDES.items()},
                        boss_opponent_shuffle=True, boss_character_pool=pool, boss_track_shuffle=seed % 2 == 0,
                        boss_cups=(0, 1, 4)[seed % 3], boss_kit_shuffle=seed % 4 == 0, hit_character=seed % 5 != 0,
                        itemsanity=seed % 3 == 0, character_unlocks=seed % 4 != 1, racer_locked_pads=(0, 27)[seed % 2],
                        starting_character=("random_any", "velo", "tiny_tiger", "random_starter")[seed % 4],
                        progressive_boost=("per_character", "shared_global")[seed % 2])
            with self.subTest(seed=seed):
                mw = room(*[slot] * (1 + seed % 2), seed=seed)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                seated.update(self.seats(mw.worlds[1].ctr_content_plan).values())
        self.assertLessEqual({16, 17, 18, 19}, seated)


class TestSeeds(unittest.TestCase):
    def test_seeds_fill_and_never_self_lock(self):
        overrides = {"my-racer": MINE}
        for seed in range(10):
            options = dict(custom_racers=["velo", "my-racer"], custom_racer_overrides=overrides,
                           starting_character=("random_any", "velo", "my-racer", "random_starter")[seed % 4],
                           racer_locked_pads=(0, 4, 27)[seed % 3], hit_character=seed % 2 == 0,
                           progressive_boost=("per_character", "shared_global")[seed % 2],
                           progressive_stats=("per_character", "off")[seed % 2])
            with self.subTest(seed=seed):
                mw = room(options, seed=seed)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                world = mw.worlds[1]
                by_code = {c["location"]: c for c in world.ctr_content_plan["checks"]}
                for loc in mw.get_filled_locations(1):
                    if loc.item.name in world.ctr_racers and loc.address in by_code:
                        if by_code[loc.address]["kind"] in content_global_checks.KINDS:
                            # These glow on no pad and may hold a lock's racer
                            # (add_racer_unlock_placement_rules), when another race gives the check too.
                            self.assertTrue(loc.can_reach(_state_without(mw, loc.item.name)), loc.name)
                            continue
                        pads = {r["own_pad_id"] for r in by_code[loc.address]["routes"]}
                        self.assertFalse(any(world.ctr_racer_locks.get(p) == loc.item.name for p in pads), loc.name)

    def test_seeds_with_rivals_fill(self):
        """Every check, the Hit checks of all custom racers included, can be reached."""
        for seed in range(10):
            slot = dict(custom_racers=[[], ["velo"]][seed % 2], rival_only_racers=["foe", "velo"][:2 - seed % 2],
                        custom_racer_overrides={"foe": MINE}, hit_character=seed % 5 != 0, itemsanity=seed % 3 == 0,
                        starting_character=("random_any", "tiny_tiger", "random_starter")[seed % 3],
                        character_unlocks=seed % 4 != 0, racer_locked_pads=(0, 27)[seed % 2],
                        progressive_boost=("per_character", "shared_global")[seed % 2])
            with self.subTest(seed=seed):
                mw = room(*[slot] * (1 + seed % 2), seed=seed)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                self.assertEqual(sum(name in custom_racers.RIVAL_ITEMS for name in owned(mw)), 2 - seed % 2)


if __name__ == "__main__":
    unittest.main()
