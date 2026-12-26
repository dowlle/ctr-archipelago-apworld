"""The Final Challenge options: its field, format, tracks, weapons and surprise
racers, their room data, logic and errors, and the Universal Tracker restore."""
import copy
import io
import json
import unittest

from BaseClasses import CollectionState
from Options import OptionError

from .. import boss_encounters as be
from .. import (characters, content_bosses, content_plan, ctrAPWorld, custom_racers,
                final_challenge, pad_spoiler)
from ..content_capability import finish_boost
from .test_content_plan import make_world
from .test_custom_racers import MINE, RICH, VELO, VELO_ROW, room

OS, CV = "retail:13", "cortex_vortex"
FINAL = 35011105
RETAIL_BOSSES = [15, 10, 9, 11, 8]
WITH_OXIDE = [*be.OPPONENT_NAMES, "Nitros Oxide"]


def world_of(seed=7, **options):
    return make_world(options, seed=seed)


def final_of(world):
    return world.ctr_content_plan["bosses"].get("final")


def wire_of(world):
    return json.loads(json.dumps(world.fill_slot_data()))


def boss_entry(plan, index):
    return next(e for e in plan["entries"] if e["id"] == f"entry/boss:4/{index}")


def weapon_families(kit):
    return {be.WEAPON_FAMILY[row[2]] for row in kit if row[2] != 0x0F}


class FinalBase(unittest.TestCase):
    def check(self, world):
        """The plan validates and the tracker gives the same room back."""
        self.assertTrue(content_plan.validate(world.ctr_content_plan))
        wire = wire_of(world)
        tracker = make_world({}, seed=999, passthrough=wire)
        self.assertEqual(wire_of(tracker), wire)
        self.assertEqual(tracker.ctr_racers, world.ctr_racers)
        return tracker

    def refuse(self, *words, **options):
        with self.assertRaises(OptionError) as caught:
            world_of(**options)
        for word in words:
            self.assertIn(word, str(caught.exception))
        self.assertNotIn("\u2014", str(caught.exception))


class TestOldRooms(FinalBase):
    def test_what_the_old_data_can_say_stays_old(self):
        for options, track, chaos in (
                ({}, CV, False), (dict(oxide_final_track="oxide_station"), OS, False),
                (dict(oxide_final_track="vanilla_chaos"), OS, True), (dict(oxide_final_track="vortex_chaos"), CV, True),
                (dict(oxide_final_rivals="chaos"), CV, True),
                (dict(oxide_final_rivals="chaos", oxide_final_track="Oxide Station"), OS, True),
                (dict(oxide_final_kits=["default"]), CV, False),
                # The old chaos tracks choose the field whatever oxide_final_rivals says.
                (dict(oxide_final_track="vortex_chaos", oxide_final_rivals="duo"), CV, True)):
            with self.subTest(options=options):
                world = world_of(**options)
                plan = world.ctr_content_plan
                self.assertNotIn("final", plan["bosses"])
                self.assertNotIn(final_challenge.FEATURE, plan["required_features"])
                self.assertEqual(plan["bosses"].get("final_chaos", False), chaos)
                self.assertEqual("final_chaos_v1" in plan["required_features"], chaos)
                self.assertEqual([boss_entry(plan, n)["track_id"] for n in (0, 1)], [OS, track])
                self.check(world)

    def test_the_new_spelling_of_an_old_room_is_the_same_room(self):
        for new, old in ((dict(oxide_final_rivals="chaos"), dict(oxide_final_track="vortex_chaos")),
                         (dict(oxide_final_track="oxide_station", oxide_final_rivals="chaos"),
                          dict(oxide_final_track="vanilla_chaos")),
                         (dict(oxide_challenge_track="oxide_station", oxide_final_track="Cortex Vortex"), {})):
            with self.subTest(new=new):
                self.assertEqual(wire_of(world_of(**new)), wire_of(world_of(**old)))

    def test_default_options_take_no_draw(self):
        world = world_of()
        record = copy.deepcopy(world.ctr_content_plan["bosses"])
        state = world.random.getstate()
        first, venues = final_challenge.draw(world, record, None, [], {}, set())
        self.assertEqual((first, venues), ("Oxide Station", ["Cortex Vortex"]))
        self.assertEqual(world.random.getstate(), state)
        self.assertEqual(record, world.ctr_content_plan["bosses"])

    def test_random_keeps_picking_the_four_old_tracks(self):
        option = ctrAPWorld.options_dataclass.type_hints["oxide_final_track"]
        self.assertEqual(list(option.name_lookup), [0, 1, 2, 3])

    def test_a_disabled_oxide_ignores_the_options(self):
        off = dict(oxide_goal="disabled", bosses_required_goal=2)
        ignored = dict(oxide_final_track="No Such Track", oxide_challenge_track="random_track", oxide_final_rivals="duo",
                       oxide_final_format="two_races", oxide_final_cup_tracks=["Crash Cove"],
                       oxide_final_kits=["mixed", "mixed", "mixed"])
        self.assertEqual(wire_of(world_of(**off, **ignored)), wire_of(world_of(**off)))


class TestField(FinalBase):
    def test_duel_duo_and_chaos(self):
        for kind, seats in (("duel", 1), ("duo", 2), ("chaos", 5)):
            with self.subTest(kind=kind):
                world = world_of(oxide_final_rivals=kind, oxide_final_format="two_races")
                final = final_of(world)
                self.assertEqual(list(final), ["legs", "rivals", "surprise", "kits"])
                self.assertEqual(len(final["rivals"]), seats)
                self.assertEqual(final["rivals"][0], 15)
                self.assertEqual(final["surprise"], [])
                self.assertEqual(len(final["kits"]), 2 if kind == "duo" else 1)
                self.assertIsNone(final["kits"][0])
                if kind == "duo":
                    self.assertIn(final["rivals"][1], RETAIL_BOSSES[1:])
                    self.assertIsNotNone(final["kits"][1])
                if kind == "chaos":
                    self.assertEqual(final["rivals"], RETAIL_BOSSES)
                self.assertNotIn("final_chaos", world.ctr_content_plan["bosses"])
                self.check(world)

    def test_the_feature_stands_after_the_boss_features(self):
        features = world_of(oxide_final_rivals="duo", boss_kit_shuffle=True, wumpa_shop_slots=2
                            ).ctr_content_plan["required_features"]
        self.assertEqual(features.count("final_challenge_v1"), 1)
        self.assertLess(features.index("boss_opponents_v1"), features.index("final_challenge_v1"))
        self.assertLess(features.index("final_challenge_v1"), features.index("wumpa_shop_v1"))

    def test_drawn_bosses_fill_the_field(self):
        for seed in range(4):
            world = world_of(seed, boss_opponent_shuffle=True, boss_character_pool=WITH_OXIDE, oxide_final_rivals="chaos",
                             oxide_final_format="two_races")
            seats = content_bosses.identity(world.ctr_content_plan)
            self.assertEqual(final_of(world)["rivals"], [seats[FINAL], *(seats[35011100 + g] for g in range(4))])
        partners = {final_of(world_of(seed, oxide_final_rivals="duo"))["rivals"][1] for seed in range(14)}
        self.assertGreater(len(partners), 2, "the partner is drawn")

    def test_surprises_take_the_last_seats(self):
        rows = (("duel", ["Polar"], [6]), ("duo", ["Polar"], [15, 6]), ("duo", ["polar", "Pura"], [6, 7]),
                ("chaos", ["Polar", "Pura"], [15, 10, 9, 6, 7]),
                ("chaos", ["Polar", "Pura", "N. Gin", "Coco Bandicoot", "velo"], [6, 7, 4, 3, 16]))
        for kind, guests, rivals in rows:
            with self.subTest(kind=kind, guests=guests):
                world = world_of(oxide_final_rivals=kind, oxide_final_guests=guests)
                final = final_of(world)
                self.assertEqual(final["rivals"], rivals)
                self.assertEqual(final["surprise"], rivals[len(rivals) - len(guests):])
                # The racer of N. Oxide's garage still races the first challenge, and stays both opponents.
                self.assertEqual([boss_entry(world.ctr_content_plan, n)["opponent"]["character_id"] for n in (0, 1)], [15, 15])
                self.check(world)

    def test_too_many_surprises(self):
        self.refuse("oxide_final_guests lists 2 racers", "duel", "room for 1", oxide_final_guests=["Polar", "Pura"])
        self.refuse("lists 3 racers", "duo", oxide_final_rivals="duo", oxide_final_guests=["Polar", "Pura", "velo"])


class TestTracks(FinalBase):
    def test_a_named_track(self):
        for text in ("Hot Air Skyway", "hot_air_skyway", "hot air skyway"):
            world = world_of(oxide_final_track=text, oxide_challenge_track="Roo's Tubes")
            plan = world.ctr_content_plan
            self.assertEqual([boss_entry(plan, n)["track_id"] for n in (0, 1)], ["retail:6", "retail:7"])
            self.assertEqual(final_of(world), dict(legs=["retail:7"], rivals=[15], surprise=[], kits=[None]))
            self.check(world)

    def test_only_the_first_challenge_moves(self):
        world = world_of(oxide_challenge_track="Cortex Vortex", oxide_final_rivals="chaos")
        self.assertEqual(final_of(world), dict(legs=[CV], rivals=RETAIL_BOSSES, surprise=[], kits=[None]))
        self.assertEqual(boss_entry(world.ctr_content_plan, 0)["track_id"], CV)
        self.assertNotIn("final_chaos", world.ctr_content_plan["bosses"])
        self.check(world)

    def test_random_tracks_keep_to_the_pools(self):
        pool = ["Crash Cove", "Tiger Temple", "Coco Park"]
        for seed in range(6):
            world = world_of(seed, retail_tracks=["Crash Cove", "Coco Park", "Blizzard Bluff", "Sewer Speedway"],
                             boss_track_pool=pool, oxide_challenge_track="random_track", oxide_final_track="random_track")
            plan = world.ctr_content_plan
            names = {t["id"]: t["display_name"] for t in plan["tracks"]}
            for n in (0, 1):
                self.assertIn(names[boss_entry(plan, n)["track_id"]], ("Crash Cove", "Coco Park"))
        self.refuse("oxide_final_track", "no track left", oxide_final_track="random_track", retail_tracks=["Crash Cove"],
                    boss_track_pool=["Coco Park"], cup_count=0)

    def test_two_races(self):
        orders = set()
        for seed in range(10):
            orders.add(tuple(final_of(world_of(seed, oxide_final_format="two_races"))["legs"]))
        self.assertEqual(orders, {(OS, CV), (CV, OS)})
        world = world_of(oxide_final_format="two_races", oxide_final_cup_tracks=["Turbo Track", "Crash Cove"])
        self.assertEqual(final_of(world)["legs"], ["retail:17", "retail:3"])
        self.check(world)
        for seed in range(8):
            legs = final_of(world_of(seed, oxide_final_format="two_races", boss_track_pool=["Crash Cove", "Coco Park"],
                                     oxide_final_cup_tracks=["random_track", "Crash Cove"]))["legs"]
            self.assertEqual(legs, ["retail:14", "retail:3"], "never the track the list names")

    def test_the_old_chaos_tracks_only_give_two_races_their_field(self):
        final = final_of(world_of(oxide_final_track="vanilla_chaos", oxide_final_format="two_races",
                                  oxide_final_cup_tracks=["Crash Cove", "Coco Park"]))
        self.assertEqual((final["legs"], final["rivals"]), (["retail:3", "retail:14"], RETAIL_BOSSES))

    def test_the_cup_list_errors(self):
        two = dict(oxide_final_format="two_races")
        self.refuse("lists 1 track.", oxide_final_cup_tracks=["Crash Cove"], **two)
        self.refuse("lists 3 tracks.", oxide_final_cup_tracks=["Crash Cove", "Coco Park", "Polar Pass"], **two)
        self.refuse("oxide_final_cup_tracks", "'crash_cove' twice", oxide_final_cup_tracks=["Crash Cove", "crash_cove"], **two)
        self.assertNotIn("final", world_of(oxide_final_cup_tracks=["Crash Cove"]).ctr_content_plan["bosses"])

    def test_custom_tracks(self):
        own = dict(custom_tracks=["inferno-island", "baby-t-park"], required_entries=["inferno-island", "baby-t-park"])
        for name in ("inferno-island", "Inferno Island"):
            world = world_of(oxide_final_track=name, oxide_challenge_track=name, **own)
            self.assertEqual(final_of(world)["legs"], ["custom/inferno-island/1.3.0"])
            self.check(world)
        world = world_of(oxide_final_format="two_races", oxide_final_cup_tracks=["Crash Cove", "inferno-island"], **own)
        self.assertEqual(final_of(world)["legs"], ["retail:3", "custom/inferno-island/1.3.0"])
        self.assertIn("package/inferno-island/1.3.0", [p["id"] for p in world.ctr_content_plan["packages"]])
        self.check(world)
        self.refuse("oxide_final_track", "'baby-t-park'", "computer racers", oxide_final_track="baby-t-park", **own)
        self.refuse("oxide_challenge_track", "'Nowhere'", "not an original race track", oxide_challenge_track="Nowhere", **own)
        self.refuse("oxide_final_track", "'inferno-island'", oxide_final_track="inferno-island")

    def test_a_custom_track_the_seed_does_not_race(self):
        tracks = dict(custom_tracks=["inferno-island"], retail_tracks=["all"], cup_custom_legs=0,
                      oxide_final_track="inferno-island")
        outcomes = set()
        for seed in range(30):
            try:
                world_of(seed, **tracks)
                outcomes.add("raced")
            except OptionError as exc:
                self.assertIn("'inferno-island', but this seed races that track on no warp pad", str(exc))
                outcomes.add("refused")
        self.assertIn("raced", outcomes)


class TestWeapons(FinalBase):
    def kits(self, seed=7, **options):
        world = world_of(seed, **options)
        self.assertTrue(content_plan.validate(world.ctr_content_plan))
        final = final_of(world)
        for kit in final["kits"]:
            if kit is not None:
                self.assertEqual([row[0] for row in kit], list(be.OXIDE_CHECKPOINTS))
                self.assertTrue(all(len(row) == 6 for row in kit))
        return final["kits"]

    def test_the_named_sets(self):
        for name, weapons in (("ripper_roo", {0x03}), ("papu_papu", {0x66, 0x0F}), ("komodo_joe", {0x64, 0x0F}),
                              ("pinstripe", {0x01, 0x0F})):
            for field in ("duel", "chaos"):
                kit, = self.kits(oxide_final_rivals=field, oxide_final_kits=[name])
                self.assertEqual({row[2] for row in kit}, weapons)
        kit, = self.kits(oxide_final_kits=["n_oxide"])
        # data.BossWeaponOxide, row for row.
        self.assertEqual(kit, [
            [0x00, 2, 0x66, 1, 0x02, 0], [0x10, 2, 0x64, 1, 0x02, 0], [0x21, 3, 0x03, 1, 0x0C, 1],
            [0x2F, 3, 0x01, 1, 0x0C, 0], [0x3B, 2, 0x0F, 1, 0x0C, 1], [0x40, 3, 0x01, 1, 0x0C, 0],
            [0x46, 2, 0x04, 1, 0x0C, 1], [0x56, 2, 0x0F, 1, 0x0C, 1], [0x5D, 2, 0x04, 1, 0x0C, 1],
            [0x60, 2, 0x0F, 1, 0x0C, 1], [0x65, 2, 0x04, 1, 0x0C, 1], [0x66, 2, 0x0F, 1, 0x0C, 1],
            [0x7F, 2, 0x04, 1, 0x0C, 1]])

    def test_a_mixed_set_keeps_to_the_weapon_pool(self):
        pool = {"bomb", "shield", "clock"}
        for seed in range(5):
            kit, = self.kits(seed, oxide_final_kits=["mixed"], boss_weapon_pool=sorted(pool))
            self.assertLessEqual(weapon_families(kit), pool)
            self.assertGreaterEqual(len(weapon_families(kit)), 2)
        self.refuse("at least 2 weapon types", oxide_final_kits=["mixed"], boss_weapon_pool=["bomb"])

    def test_the_attack_intensity_scales_the_cooldowns(self):
        for intensity, factor in ((0, 1.5), (3, 0.5)):
            kit, = self.kits(oxide_final_kits=["pinstripe"], boss_kit_shuffle=True, boss_attack_intensity=intensity)
            self.assertEqual({row[4] for row in kit}, {int(0x0F * factor)})
            kit, = self.kits(oxide_final_kits=["n_oxide"], boss_kit_shuffle=True, boss_attack_intensity=intensity)
            self.assertEqual(kit[0][4], max(2, int(2 * factor)))

    def test_the_partner_keeps_his_garage_weapons(self):
        for seed in range(6):
            world = world_of(seed, oxide_final_rivals="duo", boss_kit_shuffle=True)
            final, plan = final_of(world), world.ctr_content_plan
            seats = content_bosses.identity(plan)
            garage = next(g for g in range(4) if seats[35011100 + g] == final["rivals"][1])
            entry = next(e for e in plan["entries"] if e["id"] == f"entry/boss:{garage}/0")
            own = [row[1:] for row in entry["opponent"]["schedule"]]
            if weapon_families(entry["opponent"]["schedule"]) != {"potion", "tnt", "bomb"}:
                spread = [row[1:] for row in final["kits"][1]]
                self.assertEqual([row for n, row in enumerate(spread) if n in (0, 3, 6, 8, 11)], own)

    def test_the_default_partner_set_is_an_original_one(self):
        seen = set()
        for seed in range(16):
            _lead, kit = self.kits(seed, oxide_final_rivals="duo", boss_weapon_pool=["tnt", "bomb"])
            seen.add(frozenset(weapon_families(kit)))
        self.assertEqual(seen, {frozenset({"tnt"}), frozenset({"bomb"})})
        # A pool without a whole original set gives a mixed one.
        _lead, kit = self.kits(oxide_final_rivals="duo", boss_weapon_pool=["shield", "clock"])
        self.assertEqual(weapon_families(kit), {"shield", "clock"})

    def test_two_sets_differ(self):
        duo = dict(oxide_final_rivals="duo")
        for seed in range(8):
            for kits in (["mixed", "mixed"], ["mixed"], ["ripper_roo"], ["default", "n_oxide"], ["n_oxide", "default"],
                         ["mixed", "pinstripe"], ["papu_papu", "mixed"]):
                lead, partner = self.kits(seed, oxide_final_kits=kits, boss_weapon_pool=["tnt", "potion", "bomb"], **duo)
                own = weapon_families(lead) if lead else {"potion", "tnt", "bomb"}
                self.assertNotEqual(own, weapon_families(partner), kits)
        # Only a default is drawn again: his own weapons give way to the host's choice for the partner.
        self.assertIsNotNone(self.kits(oxide_final_kits=["default", "n_oxide"], **duo)[0])
        self.refuse("pinstripe and pinstripe", oxide_final_kits=["pinstripe", "pinstripe"], **duo)
        self.refuse("ripper_roo and komodo_joe", "same weapon types", oxide_final_kits=["ripper_roo", "komodo_joe"], **duo)
        self.refuse("too few weapon types", oxide_final_kits=["mixed", "mixed"], boss_weapon_pool=["shield", "clock"], **duo)

    def test_too_many_or_unknown_sets(self):
        for field, limit in (("duel", 1), ("chaos", 1), ("duo", 2)):
            self.refuse(f"lists {limit + 1} weapon sets", field, oxide_final_rivals=field,
                        oxide_final_kits=["mixed", "pinstripe", "n_oxide"][:limit + 1])
        self.refuse("'velo'", "ripper_roo", oxide_final_kits=["velo"])


class TestSurprises(FinalBase):
    ALL = dict(RICH, hit_character=True, itemsanity=True, racer_locked_pads=27, boss_opponent_shuffle=True,
               boss_kit_shuffle=True, purple_cup_boss_gauntlet=True, starting_character="random_any",
               oxide_final_rivals="chaos")

    def test_a_surprise_is_nowhere_before_the_final(self):
        for seed in range(6):
            world = world_of(seed, oxide_final_guests=["Polar", "Crash Bandicoot", "velo", "my-racer"],
                             custom_racer_overrides={"my-racer": MINE}, **self.ALL)
            plan, wire = world.ctr_content_plan, wire_of(world)
            hidden = {0, 6, 16, 17}
            self.assertEqual(set(final_of(world)["surprise"]), hidden)
            self.assertNotIn(wire["ctr_options"]["starting_character"], hidden)
            self.assertFalse(hidden & {pad["racer_lock"] for pad in plan["pads"]})
            self.assertFalse(hidden & {e["opponent"]["character_id"] for e in plan["entries"] if "opponent" in e})
            hits = {c["location"] for c in plan["checks"] if c["kind"] == "hit"}
            self.assertEqual(len(hits), 14)
            self.assertFalse(hits & {35025000, 35025006, 35150000, 35190000})
            names = ("Polar", "Crash Bandicoot", VELO, "Custom Racer 1", "My Racer")
            items = {item.name for item in world.multiworld.itempool} | {i.name for i in world.multiworld.precollected_items[1]}
            for name in names:
                self.assertFalse({item for item in items if item == name or item.endswith(f"({name})")
                                  or item in (f"Rival: {name}", f"Progressive {name}")}, name)
            self.assertFalse(set(names) & set(world.ctr_racers))
            self.check(world)

    def test_the_rows_of_custom_surprises(self):
        world = world_of(custom_racers=["velo"], rival_only_racers=["foe"], oxide_final_guests=["my-racer"],
                         custom_racer_overrides={"my-racer": MINE, "foe": {**MINE, "id": "t:foe", "name": "Foe"}})
        rows = world.ctr_content_plan["custom_racers"]
        self.assertEqual(rows[0], VELO_ROW)
        self.assertNotIn("surprise", rows[1])
        self.assertEqual(rows[2], {"index": 18, "key": "my-racer", "id": "test:my-racer", "name": "My Racer", "base": 2,
                                   "class": "balanced", "block": 2501, "rival_only": True, "surprise": True})
        self.assertEqual(final_of(world)["rivals"], [18])
        self.check(world)

    def test_a_surprise_name_stays_out_of_the_item_names(self):
        rows = [{**VELO_ROW, "name": "Secret", "rival_only": True, "surprise": True}]
        self.assertEqual(custom_racers.item_aliases(rows), {})
        self.assertEqual(custom_racers.rival_items(rows), [])

    def test_no_default_starter_draw_finds_him(self):
        hidden = [n for n in characters.ADVENTURE_STARTERS if n not in ("Pura", "Polar", "Neo Cortex")]
        for seed in range(6):
            world = world_of(seed, oxide_final_rivals="chaos", oxide_final_guests=hidden, character_unlocks=bool(seed % 2))
            self.assertIn(world.ctr_starting_character, ("Pura", "Polar", "Neo Cortex"))

    def test_clashing_roles_are_all_named(self):
        self.refuse("Polar", "starting_character", "start_inventory", oxide_final_guests=["Polar"], starting_character="polar",
                    start_inventory={"Polar": 1})
        self.refuse("'velo'", "custom_racers", "starting_character", oxide_final_guests=["velo"], custom_racers=["velo"],
                    starting_character="velo")
        self.refuse("'velo'", "rival_only_racers", "boss_character_pool", oxide_final_guests=["velo"],
                    rival_only_racers=["velo"], boss_opponent_shuffle=True,
                    boss_character_pool=["velo", "Polar", "Pura", "N. Gin", "Tiny Tiger"])
        self.refuse("Pinstripe", "garage boss", "boss_opponent_shuffle", oxide_final_guests=["Pinstripe"])
        self.refuse("Polar", "boss_character_pool", oxide_final_guests=["Polar"], boss_opponent_shuffle=True,
                    boss_character_pool=["Polar", "Pura", "N. Gin", "Tiny Tiger", "Pinstripe"])

    def test_the_default_boss_pool_lets_him_go(self):
        for seed in range(8):
            world = world_of(seed, boss_opponent_shuffle=True, oxide_final_guests=["Pinstripe"])
            self.assertNotIn(8, content_bosses.identity(world.ctr_content_plan).values())
            world = world_of(seed, boss_opponent_shuffle=True, boss_character_pool=WITH_OXIDE, oxide_final_guests=["Polar"])
            self.assertNotIn(6, content_bosses.identity(world.ctr_content_plan).values())

    def test_n_oxide_as_a_surprise(self):
        for text in ("Nitros Oxide", "N. Oxide", "nitros_oxide"):
            self.refuse("Nitros Oxide", "his own garage", "boss_character_pool", oxide_final_guests=[text])
        self.refuse("his own garage", oxide_final_guests=["Nitros Oxide"], boss_opponent_shuffle=True)
        for seed in range(10):
            world = world_of(seed, oxide_final_guests=["Nitros Oxide"], boss_opponent_shuffle=True,
                             boss_character_pool=WITH_OXIDE)
            self.assertNotIn(15, content_bosses.identity(world.ctr_content_plan).values())
            self.assertEqual(final_of(world)["rivals"], [15])
            self.assertNotIn("Nitros Oxide", world.ctr_racers)
        self.check(world)

    def test_other_errors(self):
        self.refuse("needs the Final Challenge", oxide_final_guests=["Polar"], oxide_goal="disabled", bosses_required_goal=1)
        self.refuse("needs the Final Challenge", oxide_final_guests=["Polar"], boss_garages=False, oxide_goal="disabled",
                    gems_required_goal=1)
        self.refuse("'polar' twice", oxide_final_guests=["Polar", "polar"], oxide_final_rivals="duo")
        self.refuse("'Nobody Here'", oxide_final_guests=["Nobody Here"])
        self.refuse("'nobody'", "custom_racer_overrides", oxide_final_guests=["nobody"])


class TestLogic(FinalBase):
    def test_the_second_race_is_no_check_and_no_route(self):
        options = dict(oxide_goal="101_percent", lap_completion_checks=True, wumpa_check="per_track", hit_character=True,
                       retail_tracks=["Crash Cove", "Tiger Temple", "Coco Park", "Polar Pass", "Dragon Mines"],
                       required_entries=["Crash Cove"], cup_count=0)
        one = world_of(oxide_final_track="Turbo Track", oxide_final_kits=["n_oxide"], **options).ctr_content_plan
        for second in ("Slide Coliseum", "Crash Cove"):
            two = world_of(oxide_final_format="two_races", oxide_final_cup_tracks=["Turbo Track", second],
                           oxide_final_kits=["n_oxide"], **options).ctr_content_plan
            checks = lambda plan: {c["location"]: c["routes"] for c in plan["checks"]}
            self.assertEqual(checks(one), checks(two))
            self.assertEqual([t for t in two["tracks"] if t["id"] not in {t["id"] for t in one["tracks"]}],
                             [dict(id="retail:16", origin="retail", retail_id=16, display_name="Slide Coliseum", laps=3,
                                   modes=["trophy"], capabilities=["trophy"], field_size=8)] if second != "Crash Cove" else [])
            self.assertEqual(len([e for e in two["encounters"] if e["pad_id"] == "garage:4"]), 2)

    def test_the_win_needs_every_track(self):
        # Crash Cove needs one rank, Hot Air Skyway the last one.
        for tracks, rank in ((["Crash Cove", "Hot Air Skyway"], 2), (["Hot Air Skyway", "Crash Cove"], 2),
                             (["Crash Cove", "Coco Park"], 1)):
            world = world_of(oxide_final_format="two_races", oxide_final_cup_tracks=tracks, progressive_boost=1)
            plan = world.ctr_content_plan
            by_id = {t["id"]: t for t in plan["tracks"]}
            self.assertEqual(max(finish_boost(by_id[leg], plan["capability"], None) for leg in final_of(world)["legs"]),
                             0 if rank == 1 else rank)
            self.assertEqual(next(c["boost"] for c in plan["checks"] if c["location"] == FINAL), rank)
            state = CollectionState(world.multiworld)
            for name, count in (("Key", 4), ("Sapphire Relic", 18), ("Trophy", 16)):
                for _ in range(count):
                    state.collect(world.create_item(name), True)
            final = world.multiworld.get_location(content_plan.LOCATION_BY_CODE[FINAL], 1)
            for held in range(1, 3):
                state.collect(world.create_item("Progressive Boost"), True)
                self.assertEqual(final.access_rule(state), held >= rank, (tracks, held))

    def test_the_hit_route_of_the_final(self):
        routes = lambda **options: [r["encounter_id"] for c in world_of(hit_character=True, **options).ctr_content_plan["checks"]
                                    if c["location"] == 35025015 for r in c["routes"] if r.get("encounter_id")]
        both = ["encounter/garage:4/0", "encounter/garage:4/1"]
        self.assertEqual(routes(), both)
        self.assertEqual(routes(oxide_final_rivals="duo", oxide_final_guests=["Polar"]), both)
        self.assertEqual(routes(oxide_final_guests=["Polar"]), both[:1])
        self.assertEqual(routes(oxide_final_rivals="duo", oxide_final_guests=["Polar", "velo"]), both[:1])

    def test_a_filler_first_challenge_follows_its_track(self):
        world = world_of(oxide_1_optional="filler", oxide_goal="101_percent", oxide_challenge_track="Slide Coliseum",
                         lap_completion_checks=True, oxide_final_track="Turbo Track",
                         retail_tracks=["Crash Cove", "Tiger Temple", "Coco Park", "Polar Pass", "Dragon Mines"])
        from .. import content_fixed
        lap = next(c["location"] for c in world.ctr_content_plan["checks"]
                   if c["kind"] == "laps" or "One Lap" in c["display_name"] and "Slide" in c["display_name"])
        self.assertIn(lap, content_fixed.plan_filler_pins(world.ctr_content_plan))
        self.check(world)

    def test_rooms_fill_and_finish(self):
        for seed in range(3):
            mw = room(dict(RICH, oxide_goal="101_percent", oxide_final_rivals="chaos", oxide_final_format="two_races",
                           oxide_final_guests=["Polar", "velo"], hit_character=True, racer_locked_pads=10), seed=seed)
            self.assertTrue(mw.can_beat_game())
            self.assertTrue(mw.fulfills_accessibility())


class TestSpoilerAndRoom(FinalBase):
    def test_the_spoiler_names_the_whole_field(self):
        world = world_of(oxide_final_rivals="chaos", oxide_final_format="two_races", oxide_final_guests=["Polar", "velo"],
                         oxide_final_cup_tracks=["Crash Cove", "Coco Park"], oxide_final_kits=["pinstripe"],
                         boss_opponent_shuffle=True, hit_character=True)
        text = io.StringIO()
        world.write_spoiler(text)
        plan, text = world.ctr_content_plan, text.getvalue()
        names = [content_bosses._names_by_number(plan["custom_racers"])[n] for n in final_of(world)["rivals"]]
        self.assertIn("Final Challenge: chaos, two races, Crash Cove then Coco Park, against "
                      f"{names[0]}, {names[1]}, {names[2]}, Polar (surprise), {VELO} (surprise)\n", text)
        self.assertIn("Final Challenge weapons of every rival: bomb\n", text)
        self.assertIn("(velo), Final Challenge surprise\n", text)
        self.assertNotIn("N. Oxide Garage (Final Challenge)", text)
        self.assertIn("Final Challenge: Crash Cove then Coco Park (", "\n".join(pad_spoiler.lines(plan)))

    def test_changed_room_data_is_refused(self):
        world = world_of(oxide_final_rivals="duo", oxide_final_format="two_races", oxide_final_guests=["velo"],
                         hit_character=True)
        plan = world.ctr_content_plan
        self.assertTrue(content_plan.validate(plan))

        def changed(change):
            copied = copy.deepcopy(plan)
            change(copied, copied["bosses"]["final"])
            with self.assertRaises(OptionError):
                content_plan.validate(copied)
        kit = plan["bosses"]["final"]["kits"][1]
        for number, change in enumerate((
                lambda p, f: f["legs"].reverse(), lambda p, f: f["legs"].append(OS),
                lambda p, f: f.update(legs=[f["legs"][0], "custom/nowhere/1.0.0"]), lambda p, f: f.update(rivals=[15, 6]),
                lambda p, f: f.update(rivals=[16, 15]), lambda p, f: f.update(surprise=[]),
                lambda p, f: f.update(rivals=[15, 16, 6]), lambda p, f: f.update(rivals=[8, 16]),
                lambda p, f: f.update(kits=[None]), lambda p, f: f.update(kits=[None, None]),
                lambda p, f: f.update(kits=[kit, kit]), lambda p, f: f.update(kits=[None, kit[:12]]),
                lambda p, f: f.update(kits=[None, [[0, *row[1:]] for row in kit]]),
                lambda p, f: f.update(extra=1), lambda p, f: f.pop("surprise"),
                lambda p, f: p["bosses"].update(final_chaos=True), lambda p, f: p["bosses"].pop("final"),
                lambda p, f: p["required_features"].remove("final_challenge_v1"),
                lambda p, f: p["custom_racers"][0].pop("surprise"),
                lambda p, f: p["custom_racers"][0].update(rival_only=False),
                lambda p, f: p.update(checks=[c for c in p["checks"] if c["location"] != 35025006]))):
            with self.subTest(number=number):
                changed(change)
        # What the old data can say has no `final`.
        plan = copy.deepcopy(world_of().ctr_content_plan)
        plan["bosses"]["final"] = dict(legs=[CV], rivals=[15], surprise=[], kits=[None])
        plan["required_features"].insert(plan["required_features"].index("boss_encounters_v1") + 1, "final_challenge_v1")
        with self.assertRaises(OptionError):
            content_plan.validate(plan)

    def test_the_tracker_options_follow_the_room(self):
        world = world_of(oxide_final_rivals="duo", oxide_final_format="two_races", oxide_final_guests=["Polar", "velo"],
                         oxide_challenge_track="Crash Cove", oxide_final_kits=["pinstripe", "papu_papu"])
        o = self.check(world).options
        self.assertEqual((o.oxide_final_rivals.current_key, o.oxide_final_format.current_key), ("duo", "two_races"))
        self.assertEqual(o.oxide_challenge_track.value, "Crash Cove")
        self.assertEqual(o.oxide_final_guests.value, ["Polar", "velo"])
        wire = wire_of(world_of())
        leaked = make_world(dict(oxide_final_guests=["Polar"], oxide_final_rivals="chaos", oxide_final_format="two_races"),
                            seed=3, passthrough=wire).options
        self.assertEqual((leaked.oxide_final_guests.value, leaked.oxide_final_rivals.value, leaked.oxide_final_format.value),
                         ([], 0, 0))


class TestOptionTexts(unittest.TestCase):
    def test_the_texts_are_plain(self):
        types = ctrAPWorld.options_dataclass.type_hints
        for name in ("oxide_challenge_track", "oxide_final_track", "oxide_final_rivals", "oxide_final_format",
                     "oxide_final_cup_tracks", "oxide_final_guests", "oxide_final_kits"):
            text = types[name].__doc__
            self.assertTrue(text.isascii(), name)
            self.assertNotIn("--", text)
        self.assertIn("without a custom racer's files", types["oxide_final_guests"].__doc__)
