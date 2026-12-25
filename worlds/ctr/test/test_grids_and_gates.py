"""Larger race grids, drawn hub gates, garages apart from the pads and tracks on
chosen pads: options, room data, logic, refusals and the tracker restore."""
import copy
import io
import json
import random
import unittest

from BaseClasses import CollectionState
from Options import OptionError

from .. import content_bosses, content_item_pool, content_plan, hub_gates, race_grids
from ..Options import ctrAPOptions
from .test_content_plan import make_world
from .test_custom_racers import room
from .test_racer_progression import compare

KEY = content_item_pool.ITEMS["Key"]
GATED = dict(hub_gate_requirements="randomized")


def plan_of(mw):
    return mw.worlds[1].ctr_content_plan


def refused(case, plan):
    with case.assertRaises(OptionError):
        content_plan.validate(plan)


def spoiler(mw):
    text = io.StringIO()
    mw.worlds[1].write_spoiler(text)
    return text.getvalue()


def track_on(plan, pad):
    entry = next(e for e in plan["entries"] if e["id"] == pad["entry_id"])
    return next(t for t in plan["tracks"] if t["id"] == entry["track_id"])


class TestGrids(unittest.TestCase):
    def test_default_draws_nothing(self):
        plan = plan_of(room({}))
        self.assertFalse(any("karts" in pad for pad in plan["pads"]))
        self.assertNotIn(race_grids.FEATURE, plan["required_features"])

    def test_sizes_only_change_the_pads(self):
        plain, sized = plan_of(room({}, seed=8)), copy.deepcopy(plan_of(room(dict(max_race_karts=16), seed=8)))
        self.assertEqual(sized["required_features"].pop(), race_grids.FEATURE)
        entries = {e["id"]: e for e in sized["entries"]}
        sizes = [pad.pop("karts") for pad in sized["pads"] if "karts" in pad and race_grids.takes(entries[pad["entry_id"]])]
        self.assertEqual(sized, plain)
        self.assertTrue(sizes)
        self.assertTrue(set(sizes) <= set(range(9, 17)))

    def test_which_entries_take_a_size(self):
        track = lambda *modes: dict(kind="track", id="entry/x", modes=modes)
        cup = lambda name: dict(kind=content_plan.content_cups.KIND, id=name)
        self.assertTrue(race_grids.takes(track("trophy", "relic")))
        self.assertFalse(race_grids.takes(track("relic")))
        self.assertFalse(race_grids.takes(dict(kind="crystal", id="entry/arena:18")))
        self.assertTrue(race_grids.takes(cup("entry/gem_cup:3")))
        self.assertFalse(race_grids.takes(cup("entry/gem_cup:4")))
        self.assertTrue(race_grids.takes(cup("entry/cup:5")))

    def test_validate_refuses_other_sizes(self):
        plan = plan_of(room(dict(max_race_karts=16)))
        pad = next(i for i, p in enumerate(plan["pads"]) if "karts" in p)
        purple = next(i for i, p in enumerate(plan["pads"]) if p["entry_id"] == "entry/gem_cup:4")
        garage = next(i for i, p in enumerate(plan["pads"]) if p["kind"] == "garage")
        for index, karts in ((pad, 8), (pad, 17), (pad, True), (purple, 12), (garage, 12)):
            changed = copy.deepcopy(plan)
            changed["pads"][index]["karts"] = karts
            with self.subTest(index=index, karts=karts):
                refused(self, changed)

    def test_restore_and_spoiler(self):
        mw = room(dict(max_race_karts=12))
        wire = json.loads(json.dumps(mw.worlds[1].fill_slot_data()))
        self.assertEqual(json.loads(json.dumps(make_world({}, seed=9, passthrough=wire).fill_slot_data())), wire)
        text = spoiler(mw)
        for pad in plan_of(mw)["pads"]:
            if "karts" in pad:
                self.assertIn(f", {pad['karts']} karts", text)


class TestGates(unittest.TestCase):
    def test_records(self):
        plan = plan_of(room(GATED))
        prices, req = plan["hub_gates"], {r["id"]: r["predicate"] for r in plan["requirements"]}
        both = lambda *terms: dict(op="all", terms=list(terms))
        self.assertEqual({k: v for k, v in req.items() if k.startswith("hub:")}, {
            "hub:valley": prices["valley"], "hub:glacier": prices["glacier"],
            "hub:citadel": both(prices["glacier"], prices["citadel"]), "hub:cups": both(prices["valley"], prices["cups"]),
            "hub:oxide": both(prices["valley"], dict(op="count", item=KEY, count=4))})
        self.assertEqual({k for k in req if k.startswith("keys:")}, {f"keys:{n}" for n in range(1, 5)})
        ways = {pad["id"]: pad["entrance_req"] for pad in plan["pads"]}
        self.assertEqual([ways[f"garage:{g}"] for g in range(5)], ["free", "hub:valley", "hub:glacier", "hub:citadel", "hub:oxide"])
        self.assertEqual((ways["pad:3"], ways["pad:100"], ways["pad:16"], ways["pad:0"]),
                         ("free", "hub:cups", "hub:valley", "hub:valley"))
        self.assertEqual(plan["required_features"][-1], hub_gates.GATE_FEATURE)

    def test_every_level_fills_and_matches_the_room_data(self):
        for seed, level in enumerate(("standard", "high", "very_high", "chaotic")):
            for fixed in (dict(), dict(shuffle_keys=False, shuffle_gems=False), dict(warppad_unlock_requirements="vanilla")):
                with self.subTest(level=level, fixed=fixed):
                    mw = room(dict(GATED, hub_gate_requirement_level=level, wumpa_shop_slots=5, **fixed), seed=40 + seed)
                    self.assertTrue(mw.can_beat_game())
                    self.assertTrue(mw.fulfills_accessibility())
                    compare(mw, random.Random(seed), 5)

    def test_a_shut_gate_shuts_its_hub(self):
        mw = room(dict(GATED, wumpa_shop_slots=5), seed=6)
        world, plan = mw.worlds[1], plan_of(mw)
        names = content_plan.ITEM_BY_CODE
        hubs = {"hub:valley": {25, 27}, "hub:glacier": {28}, "hub:citadel": {29}}
        gate_items = lambda node: {names[c] for c in node.get("items", [node.get("item")])}
        for rid, places in hubs.items():
            node = plan["hub_gates"][rid[4:]]
            state = CollectionState(mw)
            for loc in mw.get_filled_locations():
                if loc.address and loc.item.advancement and loc.item.name not in gate_items(node):
                    state.collect(loc.item, True)
            pads = {p["id"] for p in plan["pads"] if int(p["hub_id"][4:]) in places
                    and not (rid == "hub:valley" and p["entrance_req"] == "hub:cups")}
            for check in plan["checks"]:
                own = {r["own_pad_id"] for r in check["routes"]}
                if own and own <= pads:
                    name = content_plan.LOCATION_BY_CODE[check["location"]]
                    self.assertFalse(world.get_location(name).can_reach(state), (rid, name))

    def test_payable(self):
        # Two free pads with four checks each pay two Trophies at each step, no more.
        prices = {gate: dict(op="count", item=1, count=n) for gate, n in
                  zip(hub_gates.GATES, (2, 3, 4, 4))}
        pads = [dict(id="pad:3", entrance_req="free", entry_id="a"), dict(id="pad:6", entrance_req="free", entry_id="b"),
                dict(id="pad:0", entrance_req="hub:valley", entry_id="c")]
        fits = lambda supply, spots=4, **rules: hub_gates.payable(
            prices, pads, {}, rules, {pad["id"]: spots for pad in pads}, {1: supply}, {})
        self.assertTrue(fits(4))
        self.assertFalse(fits(3))
        self.assertFalse(fits(4, 1))
        shut = {"pad:6": dict(op="count", item=2, count=1), "pad:3": dict(op="count", item=2, count=1)}
        self.assertFalse(fits(4, **shut))

    def test_usual_keys_when_nothing_fits(self):
        rows = make_world({}).ctr_content_items.rows
        self.assertEqual(hub_gates.draw(random.Random(1), rows, "high", lambda prices: False), hub_gates.USUAL)

    def test_validate_refuses_other_prices(self):
        plan = plan_of(room(GATED))
        for gate, price in (("valley", dict(op="count", item=KEY, count=4)), ("cups", dict(op="always")),
                            ("glacier", dict(op="count", item=content_item_pool.ITEMS["Trophy"], count=99)),
                            ("citadel", dict(op="sum", items=[KEY, KEY], count=1))):
            changed = copy.deepcopy(plan)
            changed["hub_gates"][gate] = price
            with self.subTest(gate=gate):
                refused(self, changed)
        changed = copy.deepcopy(plan)
        del changed["hub_gates"]["cups"]
        refused(self, changed)
        changed = copy.deepcopy(plan)
        del changed["hub_gates"]
        refused(self, changed)

    def test_restore_and_spoiler(self):
        mw = room(GATED)
        wire = json.loads(json.dumps(mw.worlds[1].fill_slot_data()))
        tracker = make_world({}, seed=9, passthrough=wire)
        self.assertEqual(json.loads(json.dumps(tracker.fill_slot_data())), wire)
        self.assertTrue(tracker.options.hub_gate_requirements.value)
        self.assertEqual(spoiler(mw).count("Hub gate to "), 4)


class TestGarages(unittest.TestCase):
    def test_all_pairs(self):
        for pads in ("vanilla", "randomized", "random_without_4_keys"):
            for own in ("same_as_pads", "vanilla", "randomized"):
                with self.subTest(pads=pads, own=own):
                    mw = room(dict(warppad_unlock_requirements=pads, garage_requirements=own))
                    plan = plan_of(mw)
                    vanilla = own == "vanilla" or own == "same_as_pads" and pads == "vanilla"
                    differs = vanilla != (pads == "vanilla")
                    self.assertEqual(plan.get("garage_requirements"), own if differs else None)
                    self.assertEqual(hub_gates.GARAGE_FEATURE in plan["required_features"], differs)
                    if vanilla:
                        req = {r["id"]: r["predicate"] for r in plan["requirements"]}
                        self.assertEqual([req[f"boss:{g}"] for g in range(4)],
                                         [dict(op="count", item=content_item_pool.ITEMS["Trophy"], count=n)
                                          for n in content_bosses.VANILLA_TROPHIES])
                    self.assertTrue(mw.can_beat_game())

    def test_validate_refuses_a_key_that_repeats_the_pads(self):
        plan = plan_of(room({}))
        plan["garage_requirements"] = "randomized"
        plan["required_features"].append(hub_gates.GARAGE_FEATURE)
        refused(self, plan)

    def test_own_garages_move_no_other_content(self):
        a, b = (plan_of(room(dict(warppad_unlock_requirements="vanilla", **x), seed=12))
                for x in ({}, dict(garage_requirements="randomized")))
        self.assertEqual(a["pads"], b["pads"])
        self.assertEqual(a["tracks"], b["tracks"])

    def test_no_key_without_garages(self):
        plan = plan_of(room(dict(boss_garages=False, oxide_goal="disabled", gems_required_goal=2, garage_requirements="vanilla")))
        self.assertNotIn("garage_requirements", plan)


class TestPadTracks(unittest.TestCase):
    CUSTOM = dict(custom_tracks=["inferno-island"], cortex_vortex_track="in_pool")

    def test_named_tracks_stand_on_their_pads(self):
        want = {"Crash Cove": "cortex-vortex", "Red Cup": "inferno-island", "Hot Air Skyway": "Coco Park"}
        ids = {3: "cortex", 100: "inferno-island", 7: "retail:14"}
        for seed in range(6):
            plan = plan_of(room(dict(self.CUSTOM, warp_pad_tracks=want), seed=seed))
            pads = {int(p["id"].split(":")[1]): p for p in plan["pads"] if p["kind"] == "normal"}
            for physical, part in ids.items():
                self.assertIn(part, track_on(plan, pads[physical])["id"])

    def test_vanilla_and_kind_placement(self):
        rest = [n for n in content_plan.RETAIL.values() if n != "Crash Cove"]
        plan = plan_of(room(dict(self.CUSTOM, pad_placement="vanilla", retail_tracks=rest,
                                 warp_pad_tracks={"Crash Cove": "inferno-island", "Coco Park": "Coco Park"})))
        pads = {p["id"]: p for p in plan["pads"]}
        self.assertIn("inferno-island", track_on(plan, pads["pad:3"])["id"])
        self.assertEqual(track_on(plan, pads["pad:14"])["id"], "retail:14")
        plan = plan_of(room(dict(pad_placement="shuffle_within_kind", warp_pad_tracks={"Crash Cove": "Polar Pass"})))
        self.assertEqual(track_on(plan, {p["id"]: p for p in plan["pads"]}["pad:3"])["id"], "retail:12")

    def test_refusals(self):
        cases = (
            ({"Moon Pad": "Coco Park"}, {}, "not a warp pad"), ({"Crash Cove Warp Pad": "Coco Park"}, {}, "without 'Warp Pad'"),
            ({"Crash Cove": "Moon Track"}, {}, "not a track this seed knows"),
            ({"Crash Cove": "Coco Park", "Coco Park": "Coco Park"}, {}, "on two pads"),
            ({"Crash Cove": "Coco Park", "crash cove": "Polar Pass"}, {}, "listed twice"),
            ({"Crash Cove": "Coco Park"}, dict(retail_tracks=["Crash Cove", "Polar Pass", "Tiger Temple"]), "not in this seed"),
            ({"Crash Cove": "cortex-vortex"}, dict(cortex_vortex_track="off"), "not in this seed"),
            ({"Crash Cove": "Skull Rock"}, {}, "not a track"), ({"Crash Cove": "Red Gem Cup"}, {}, "not a track"),
            ({"Red Cup": "Coco Park"}, dict(pad_placement="shuffle_within_kind"), "cannot hold a track"),
            ({"Crash Cove": "Coco Park"}, dict(pad_placement="vanilla"), "on its own pad"),
            ({"Crash Cove": "inferno-island"}, dict(self.CUSTOM, pad_placement="vanilla"), "the pad's own track"),
            ({"Crash Cove": 3}, {}, "both text"))
        for tracks, options, text in cases:
            with self.subTest(tracks=tracks), self.assertRaisesRegex(OptionError, text):
                room(dict(options, warp_pad_tracks=tracks))

    def test_with_pad_rules(self):
        plan = plan_of(room(dict(warp_pad_tracks={"Crash Cove": "Coco Park"},
                                 warp_pad_rules={"Crash Cove": dict(item="free", count=0), "Skull Rock": dict(item="Trophy", count=1)})))
        pads = {p["id"]: p for p in plan["pads"]}
        self.assertEqual(track_on(plan, pads["pad:3"])["id"], "retail:14")
        self.assertIsNotNone(pads["pad:21"]["entry_id"])


class TestOptions(unittest.TestCase):
    def test_defaults(self):
        types = ctrAPOptions.type_hints
        self.assertEqual([types[name].default for name in ("max_race_karts", "hub_gate_requirements", "hub_gate_requirement_level",
                                                           "garage_requirements", "warp_pad_tracks")], [8, 0, 0, 0, {}])
