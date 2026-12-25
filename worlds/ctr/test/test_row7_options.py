"""The flat YAML of one generator row 7: every option of plan section 2, and the
default that makes every YAML a plan."""
import logging
import unittest

from Options import OptionError, Visibility

from .. import content_fixed, content_requirements
from ..Options import ctrAPOptions, CustomTracks, CupTracks, CortexVortexTrack, ap_ctr_option_groups
from ..custom_packages import BABY_T_PARK_CURRENT
from .test_content_plan import make_world
from .test_content_plan_row3 import SHAPE  # noqa: F401, the module's inputs stay importable

#: Plan section 2, by table.
SECTION_2 = """
retail_tracks track_modes custom_tracks track_fill cortex_vortex_track required_entries
relic_box_preset relic_box_cycling relic_box_cycle_behavior relic_box_cycle_interval
relic_box_cycle_min_interval relic_box_cycle_max_interval relic_box_weights progressive_time_crates
cup_count cup_tracks cup_track_variety cup_custom_legs one_lap_cups crystal_challenge_count crystal_arenas
boss_garages boss_cups garage_requirement_level boss_track_shuffle boss_track_pool boss_opponent_shuffle
boss_character_pool boss_track_assignment boss_kit_shuffle boss_attack_assignment boss_attack_intensity
boss_loss_easing boss_weapon_pool oxide_attack_profile oxide_weapon_pool purple_cup_boss_gauntlet
oxide_goal oxide_1_optional bosses_required_goal gems_required_goal goal_wumpa oxide_final_challenge_unlock
oxide_final_challenge_relic_count oxide_challenge_track oxide_final_track oxide_final_rivals oxide_final_format
oxide_final_cup_tracks oxide_final_guests oxide_final_kits
pad_placement race_mode_order adventure_structure warppad_unlock_requirements requirement_weights two_stage_density
warp_pad_rules racer_locked_pads shuffle_keys shuffle_gems
podium_rungs cup_only_podium_rungs relic_perfect_checks relic_time_checks lettersanity letters_per_track track_origin_letters placed_track_letters cup_sweep_checks
lap_completion_checks box_locations item_box_count itemboxsanity wumpasanity itemsanity itemsanity_roll_behavior
crystalsanity wumpa_check hit_character wumpa_shop_slots wumpa_shop_prices wumpa_shop_logic_scale wumpa_shop_progression wumpa_shop_hints
item_pool start_inventory_from_pool trap_fill_percentage trap_weights wumpa_bundles reserve_top_up character_looks
progressive_starting_wumpa turbo_grant tizi_helper trap_display
starting_character character_unlocks remove_playable_oxide starting_stat_class penta_stats editable_stats
progressive_stats
progressive_boost progressive_boost_blue_fire logic_difficulty shortcut_knowledge
death_link death_link_send deathlink_amnesty
warp_pad_item_display ap_item_type_colors color_boxes_by_item spoiler_items pad_approach_hints pad_hints_wait_for_spoiler pad_hints_progression_only
shop_hints_progression_only shop_trap_items race_type_selector
tracker_pad_launch
custom_racers rival_only_racers custom_racer_overrides team_mode team_size team_racers
team_classes team_starting_stats progressive_characters
max_powerslide_boosts progressive_powerslide blue_fire_tree
max_race_karts hub_gate_requirements hub_gate_requirement_level garage_requirements warp_pad_tracks
reveal_pad_rewards reveal_box_colors reveal_pickups hidden_mode skin_unlocks allow_chaos
""".split()
#: Plan section 2, what happens to every current option: the names that go.
RETIRED = """
content_pool pad_layout boss_track_allowlist boss_track_blocklist boss_character_allowlist boss_character_blocklist
boss_oxide_in_pool boss_powerup_blocklist oxide_powerup_blocklist boss_encounter_repeats
bossgarage_unlock_requirements include_gem_cups randomize_gem_cup_tracks include_battle_arenas include_arcade_arenas
slide_coliseum_races turbo_track_races warp_pad_shuffle_categories warp_pad_shuffle_grouping requirement_variety
podium_placement_checks podium_held_rungs podium_held_fifth_rung podium_finish_rungs podium_any_position_rung
sapphire_relic_count gold_relic_count platinum_relic_count
""".split()
DEFAULTS = dict(cup_count=5, cup_track_variety=0, cup_custom_legs=4, crystal_challenge_count=4, boss_cups=0, boss_garages=1,
                one_lap_cups=1, shuffle_keys=1, shuffle_gems=1, two_stage_density=4, wumpa_shop_slots=10,
                item_box_count=15, track_origin_letters=1, placed_track_letters=0, track_fill=0)
GARAGE_POOL = ["Crash Cove", "Roo's Tubes", "Mystery Caves", "Sewer Speedway"]


def own_options():
    common = {"local_items", "non_local_items", "start_inventory", "start_hints", "start_location_hints",
              "exclude_locations", "priority_locations", "item_links", "plando_items", "progression_balancing",
              "accessibility"}
    return set(ctrAPOptions.type_hints) - common


class TestOptionSet(unittest.TestCase):
    def test_section_2_is_the_option_set(self):
        self.assertEqual(own_options(), set(SECTION_2))
        self.assertEqual(len(SECTION_2), 144)

    def test_every_retired_name_is_gone(self):
        self.assertFalse(own_options() & set(RETIRED))

    def test_every_visible_option_has_one_group(self):
        grouped = [cls for classes in ap_ctr_option_groups.values() for cls in classes]
        self.assertEqual(len(grouped), len(set(grouped)))
        hints = ctrAPOptions.type_hints
        custom_visible = {cls for name, cls in hints.items()
                          if name in SECTION_2 and name != "start_inventory_from_pool"
                          and cls.visibility != Visibility.none}
        self.assertEqual(custom_visible, set(grouped))

    def test_defaults_are_the_plan_table(self):
        for name, value in DEFAULTS.items():
            self.assertEqual(ctrAPOptions.type_hints[name].default, value, name)
        hints = ctrAPOptions.type_hints
        self.assertEqual(hints["pad_placement"].default, hints["pad_placement"].option_shuffle)
        self.assertEqual(hints["race_mode_order"].default, hints["race_mode_order"].option_fixed)
        self.assertEqual(hints["garage_requirement_level"].default, hints["garage_requirement_level"].option_high)
        self.assertEqual(CortexVortexTrack.default, CortexVortexTrack.option_off)
        self.assertEqual(CupTracks.default, CupTracks.option_random_no_repeats)
        self.assertEqual(set(hints["podium_rungs"].default), {"held_1st", "held_3rd", "finish_on_podium", "finish_any"})
        self.assertEqual(hints["track_modes"].default, {"default": ["trophy", "ctr", "relic"]})
        self.assertEqual(len(hints["boss_character_pool"].default), 15)
        self.assertEqual(len(hints["boss_weapon_pool"].default), 10)
        self.assertEqual(len(hints["oxide_weapon_pool"].default), 11)
        self.assertEqual(len(hints["crystal_arenas"].valid_keys), 7)
        self.assertEqual(len(hints["crystal_arenas"].default), 7)

    def test_cup_tracks_takes_the_word_random(self):
        self.assertEqual(CupTracks.from_any("random").value, CupTracks.option_random_repeats)
        self.assertEqual(CupTracks.from_any(False).value, CupTracks.option_off)

    def test_old_baby_t_park_mapping_is_refused(self):
        with self.assertRaisesRegex(OptionError, "Purple Gem Cup"):
            CustomTracks.from_any({"baby-t-park": dict(BABY_T_PARK_CURRENT, replaces="purple_gem_cup")})
        self.assertEqual(CustomTracks.from_any({}).value, [])


class TestDefaultSeed(unittest.TestCase):
    def test_no_content_settings_give_the_vanilla_shape(self):
        plan = make_world({}).ctr_content_plan
        kinds = [e["kind"] for e in plan["entries"]]
        self.assertEqual(kinds.count("track"), 18)
        self.assertEqual(kinds.count("cup"), 5)
        self.assertEqual(kinds.count("crystal"), 4)
        self.assertEqual(sum(p["entry_id"] is not None for p in plan["pads"] if p["kind"] == "normal"), 27)
        self.assertEqual(len(plan["encounters"]), 6)
        for entry in plan["entries"]:
            if entry["kind"] == "track":
                self.assertEqual(entry["modes"], ["trophy", "ctr", "relic"], entry["id"])
        self.assertEqual(plan["pad_requirements"]["mode"], "randomized")

    def test_cortex_vortex_states(self):
        plan = make_world({}).ctr_content_plan
        self.assertFalse(any(e.get("track_id") == "cortex_vortex" for e in plan["entries"] if e["kind"] == "track"))
        for seed in range(6):
            plan = make_world(dict(cortex_vortex_track="own_pad"), seed).ctr_content_plan
            self.assertTrue(any(e.get("track_id") == "cortex_vortex" for e in plan["entries"] if e["kind"] == "track"))

    def test_required_entries_refuse_cortex_vortex(self):
        with self.assertRaisesRegex(OptionError, "own_pad"):
            make_world(dict(required_entries=["Cortex Vortex"]))

    def test_required_entries_take_names(self):
        plan = make_world(dict(retail_tracks=GARAGE_POOL + ["Slide Coliseum"], cup_count=0, crystal_challenge_count=1,
                               required_entries=["Slide Coliseum", "Rocky Road"], boss_garages=False,
                               oxide_goal="disabled", gems_required_goal=1, wumpa_shop_slots=0,
                               item_pool=dict(base=dict(trophies=0, relics=dict(sapphire=0, gold=0),
                                                        tokens=dict(red=0, green=0, blue=0, yellow=0, purple=0))),
                               podium_rungs=[], character_unlocks=False, two_stage_density="off")).ctr_content_plan
        self.assertTrue(any(e["kind"] == "crystal" for e in plan["entries"]))

    def test_ctr_needs_trophy(self):
        with self.assertRaisesRegex(OptionError, "without trophy"):
            make_world(dict(track_modes={"default": ["ctr", "relic"]}))

    def test_a_track_name_replaces_default(self):
        plan = make_world(dict(track_modes={"Slide Coliseum": ["relic"], "Turbo Track": ["relic"]})).ctr_content_plan
        modes = {t["display_name"]: t["modes"] for t in plan["tracks"]}
        self.assertEqual(modes["Slide Coliseum"], ["relic"])
        self.assertEqual(modes["Crash Cove"], ["trophy", "ctr", "relic"])

    def test_every_single_rung_set_generates(self):
        for rung in ctrAPOptions.type_hints["podium_rungs"].valid_keys:
            plan = make_world(dict(podium_rungs=[rung], item_pool=dict(base=dict(relics=dict(sapphire=4, gold=4))))).ctr_content_plan
            self.assertEqual(len(plan["track_checks"]["podium_rungs"]), 1)


class TestBossPools(unittest.TestCase):
    def test_four_boss_cups_need_no_track_each(self):
        world = make_world(dict(boss_cups=4, boss_track_shuffle=True, boss_track_pool=GARAGE_POOL))
        plan = world.ctr_content_plan
        self.assertEqual(plan["bosses"]["cups"], [0, 1, 2, 3])
        legs = {leg["track_id"] for e in plan["entries"] if e["kind"] == "boss_cup" for leg in e["legs"]}
        self.assertEqual(len(legs), 4)

    def test_a_boss_cup_needs_four_tracks(self):
        with self.assertRaisesRegex(OptionError, "boss_track_pool"):
            make_world(dict(boss_cups=1, boss_track_shuffle=True, boss_track_pool=GARAGE_POOL[:3]))

    def test_boss_races_need_their_own_tracks(self):
        with self.assertRaisesRegex(OptionError, "boss_track_pool"):
            make_world(dict(boss_track_shuffle=True, boss_track_pool=GARAGE_POOL[:3]))

    def test_the_pool_is_ignored_with_the_switch_off(self):
        plan = make_world(dict(boss_track_pool=GARAGE_POOL[:1])).ctr_content_plan
        self.assertEqual(len(plan["encounters"]), 6)

    def test_pool_takes_cortex_vortex(self):
        names = {}
        for seed in range(8):
            world = make_world(dict(boss_track_shuffle=True, cortex_vortex_track="in_pool",
                                    boss_track_pool=GARAGE_POOL[:3] + ["Cortex Vortex"]), seed)
            names.update(world.options._boss_track_venues)
        self.assertIn("Cortex Vortex", names.values())

    def test_listing_oxide_lets_him_be_a_boss(self):
        pool = ["Nitros Oxide", "Crash Bandicoot", "Coco Bandicoot", "Polar", "Pura", "Neo Cortex"]
        plan = make_world(dict(boss_opponent_shuffle=True, boss_character_pool=pool)).ctr_content_plan
        self.assertTrue(plan["bosses"]["oxide_in_pool"])
        plan = make_world(dict(boss_opponent_shuffle=True, boss_character_pool=pool[1:])).ctr_content_plan
        self.assertFalse(plan["bosses"]["oxide_in_pool"])


class TestQuietOutput(unittest.TestCase):
    def test_settings_with_no_effect_print_nothing(self):
        options = dict(boss_track_pool=GARAGE_POOL, boss_weapon_pool=["bomb"], oxide_weapon_pool=["bomb"],
                       boss_character_pool=["Polar"], boss_loss_easing=False, boss_attack_intensity="mayhem",
                       editable_stats="global", progressive_stats="shared_global", penta_stats="pal",
                       racer_locked_pads=3, character_unlocks=False, remove_playable_oxide=True,
                       letters_per_track=1, warppad_unlock_requirements="vanilla",
                       requirement_weights=dict(Key=50))
        with self.assertNoLogs(level=logging.INFO):
            make_world(options, stop_before="create_regions")


class TestEntranceHints(unittest.TestCase):
    def test_a_moved_check_names_its_physical_pad(self):
        world = make_world({}, 420)
        hints = {}
        world.extend_hint_information(hints)
        text = hints[world.player]
        self.assertTrue(all(value.startswith("the ") and value.endswith(" pad") for value in text.values()))
        plan = world.ctr_content_plan
        check = next(c for c in plan["checks"] if c["location"] in text and c["kind"] == "trophy")
        pad = check["routes"][0]["own_pad_id"]
        self.assertIn(content_requirements.KEY_BY_PHYSICAL[int(pad.split(":")[1])], text[check["location"]])

    def test_vanilla_placement_has_no_hints(self):
        world = make_world(dict(pad_placement="vanilla", crystal_arenas=["Rocky Road", "Rampage Ruins", "Skull Rock", "Nitro Court"]), 420)
        hints = {}
        world.extend_hint_information(hints)
        self.assertEqual(hints, {})


class TestStartGuardOnThePlan(unittest.TestCase):
    def test_a_start_with_no_open_check_is_refused(self):
        refused = 0
        for seed in range(12):
            try:
                make_world(dict(podium_rungs=[], progressive_boost="shared_global", logic_difficulty="easy",
                                crystal_challenge_count=0, cup_count=0, wumpa_shop_slots=0, warppad_unlock_requirements="vanilla",
                                track_modes={"default": ["trophy"]}, item_pool=dict(base=dict(
                                    relics=dict(sapphire=0, gold=0), trophies=8,
                                    tokens=dict(red=0, green=0, blue=0, yellow=0, purple=0)))), seed)
            except OptionError as caught:
                refused += "at the start" in str(caught) or "start" in str(caught)
        self.assertGreater(refused, 0)


class TestFirstKeyPath(unittest.TestCase):
    def test_four_open_checks_hold_four_trophies(self):
        pads = [(0, [0], False), (0, [0], False), (1, [0], False), (3, [0], False)]
        self.assertEqual(content_fixed.first_key_path(pads), ["Trophy"] * 4)

    def test_the_ladder_needs_a_fifth_check(self):
        pads = [(0, [0], False), (0, [0], False), (1, [0], False), (3, [0], False)]
        self.assertIsNone(content_fixed.first_key_path(pads, 0, True))
        self.assertEqual(content_fixed.first_key_path(pads[:3] + [(0, [0], True)], 10, True).count("boost"), 1)

    def test_a_start_of_one_check_does_not_fit(self):
        self.assertIsNone(content_fixed.first_key_path([(0, [1], True), (0, [0], False), (1, [0], False)], 10))

    def test_a_boost_gated_pad_costs_a_check(self):
        pads = [(0, [0], False), (0, [0], False), (1, [1], False), (3, [0], False)]
        self.assertIsNone(content_fixed.first_key_path(pads))

    def test_the_shop_joins_once_a_track_pays(self):
        arenas = [(0, [0], False), (0, [0], False)]
        self.assertIsNone(content_fixed.first_key_path(arenas, 10))
        self.assertIsNotNone(content_fixed.first_key_path(arenas[:1] + [(0, [0], True)], 10))

    def test_vanilla_redraw_seats_the_path(self):
        world = make_world(dict(warppad_unlock_requirements="vanilla", shuffle_keys=False, podium_rungs=[],
                                progressive_boost="shared_global"), 2, stop_before="fill")
        self.assertEqual(world.ctr_first_key_path.count("Trophy"), content_fixed.FIRST_KEY_TROPHIES)
        self.assertGreaterEqual(sum(loc.item is not None and loc.item.name == "Trophy" and loc.address is not None
                                    for loc in world.multiworld.get_locations(world.player)), 4)

    def test_non_local_items_stay_off_the_path(self):
        world = make_world(dict(warppad_unlock_requirements="vanilla", shuffle_keys=False, podium_rungs=[],
                                progressive_boost="shared_global", non_local_items=["Trophy"]), 2, stop_before="fill")
        self.assertFalse(any(loc.item is not None and loc.item.name == "Trophy" and loc.address is not None
                             for loc in world.multiworld.get_locations(world.player)))

    def test_a_drawn_first_garage_fits_the_checks_in_front_of_it(self):
        rows = make_world({}, stop_before="create_regions").ctr_content_items.rows
        record = dict(requirement_level="chaotic")
        world = make_world({}, stop_before="create_regions")
        for _ in range(40):
            out = content_fixed.draw_garages(world.random, record, rows, False, {35011100: "Key"}, [], 6)
            self.assertLessEqual(out[0]["count"], 3)

    def test_redraws_stay_a_draw(self):
        self.assertGreater(content_requirements.FIRST_KEY_REDRAWS, content_requirements.PLACEMENT_REDRAWS)
