"""The 0.2.0 datapackage name freeze (#177).

0.2.0 spends exactly ONE datapackage bump. A name's id is global to the game and
permanent once shipped, so a family discovered after the bump costs a second one
-- which churns the datapackage for everyone running a server or a tracker. #177
makes completeness a build gate rather than a tidiness preference, and this file
is that gate in test form.

Three properties are asserted here, and each one guards a different failure:

  1. THE CENSUS. Every family's exact name count and code block, so a future edit
     that drops or duplicates a name fails loudly with the family named, instead
     of showing up as a one-line manifest diff nobody reads.
  2. INERTNESS. Every frozen name is registered and creates nothing: the location
     classes return empty per-seed subsets and every appended item carries
     count 0. This is what makes the freeze safe to merge ahead of the features
     -- the spine-1 precedent, where 64 per-character capability names shipped
     with the feature gated behind an OptionError.
  3. NO DRIFT BETWEEN THE TWO SIDES. Families that mint BOTH items and locations
     (itemsanity, lettersanity) keep their item order pinned to the module
     constant the location order is built from, so the two halves of one family
     can never be reordered independently.

The per-name id pins live in the two fixtures the #168 / #176 stability tests
read: fixtures/item_id_stability_v0_2_0.json and
fixtures/location_class_id_stability_v0_2_0.json.
"""
import unittest

from worlds.AutoWorld import AutoWorldRegister

from .. import (
    FROZEN_TRAP_ITEM_NAMES,
    REWORK_TRAP_ITEM_NAMES,
    TRAP_ITEM_NAMES,
    item_boxes,
    itemsanity,
    lettersanity,
    relic_perfect,
    wumpa_checks,
)
from ..destinations import TRIAL_TRACKS
from ..Items import load_item_table
from ..Locations import CTR_LOCATION_CLASSES
from ..tizi_helper import TIZI_HELPER_CODE, TIZI_HELPER_ITEM
from ..turbo_grant import TURBO_GRANT_CODE, TURBO_GRANT_ITEM

#: (registry key, name count, code blocks) for every location class, in
#: registration order. Registration order IS datapackage order.
EXPECTED_CLASSES = [
    ("podium", 127, (35015000, 35015100, 35015200, 35026010)),
    ("relic_perfect", 18, (35012400,)),
    ("lettersanity", 54, (35012500,)),
    # The alpha3 data package (ruled 2026-11-06): Item Box 16 to 50 per track.
    ("item_boxes", 900, (35014000, 35014300)),
    ("itemsanity", 22, (35016000,)),
    # WIDENED by the approved 2026-08-29 unfreeze: the permanent global
    # code, the 18 retail destination codes behind it, and the custom
    # destination-slot block. See wumpa_checks.py for the block layout.
    ("wumpa", 21, (35016100, 35016101, 35016120, 35016121)),
    ("trial_trophy", 4, (35016200, 35016210)),
    ("custom_track_race", 192, (35016300, 35016400, 35016500)),
    ("custom_lettersanity", 396, (35020000,)),
    ("custom_ctr_challenge", 132, (35023000, 35023100)),
    # The approved 2026-09-13 Cortex Vortex pad-track unfreeze: Trophy, three
    # Time Trials, CTR Token Challenge and three letters at 35026000..008
    # (35026005 reserved, not minted). Its five rungs are podium's, above.
    ("cortex_vortex_track", 8, (35026000,)),
    # 0.2.1 candidate: the sixteen Hit Character encounter checks, appended
    # last so every earlier class keeps its datapackage order.
    ("hit_character", 16, (35025000,)),
    # #306 named custom-track blocks: the 0.3.0 id step minted the 82 `mint`
    # entries of registry commit e01959a, 32 names each (offsets 0..16, 20..34);
    # the third step (2026-10-29) added blocks 85 to 88 from registry commit 9f61917;
    # the alpha3 data package (ruled 2026-11-06) added Item Box 16 to 50 (offsets 35..69);
    # the fourth step (A4-62b, 2026-11-11) added block 89 from registry commit 70e2885.
    # A6-18 appends the K and N name families to each named block.
    ("named_track", 89 * 69, tuple(range(35200000, 35219000, 1000))),
    # The rest of the 0.3.0 id step (ruled 2026-10-13 22:02 CEST), appended
    # after the named blocks. All inert until their feature PRs.
    ("cup_win", 44, (35027000,)),
    ("cup_sweep", 49, (35027200, 35028300)),
    ("cup_leg_victory", 151, (35016800, 35027000)),
    ("lap_completion", 151, (35028000, 35026000)),
    ("crystalsanity", 80, (35028400,)),
    ("custom_relic", 529, (35022000, 35024000, 35026000)),
    ("custom_track_race_v2", 600, (35019000,)),
    ("custom_wumpa", 132, (35016000,)),
    ("custom_item_boxes", 1980, (35017000, 35018000)),
    ("arcade_arena", 63, (35028500,35028520)),
    # 0.3.0 second id step: Wumpa Shop slots (#249), 5 hubs x 25.
    ("wumpa_shop", 125, (35028600,)),
    # Named blocks 89 through 91 add 128 pickup names each.
    ("sanity", 11558 + 3 * 128, (35026000, 35029000) + tuple(range(37200000, 37212000, 1000))),
    # Hit checks of one indexed custom racer and 64 general places.
    ("custom_racer_hit", 65, (35150000, 35190000, 35191000)),
]

#: (label, first item code, last item code, count) for each appended item block,
#: in append order. The order of the first two is the ruled freeze order (ruled,
#: 2026-08-10 11:38: itemsanity block first, the H-dossier families after it).
EXPECTED_ITEM_BLOCKS = [
    ("itemsanity weapons", 35010095, 35010105, 11),
    ("H-dossier traps/useful/wumpa", 35010106, 35010122, 17),
    ("character unlocks", 35010123, 35010138, 16),
    ("lettersanity letters", 35010139, 35010186, 48),
    ("gas pedal", 35010187, 35010187, 1),
    # #223, the FIRST ruled reopening of the frozen namespace. The freeze is
    # still the freeze: this is an append-only amendment that renumbers and
    # renames nothing, and it rides 0.2.0's single datapackage bump rather than
    # buying a second one. Listed as its own block so the census stays honest
    # about what was signed off in #177 and what was added on top of it.
    ("223 tizi helper amendment", 35010188, 35010188, 1),
    # #224, the SECOND and last ruled amendment, at the code the slot_data
    # Contract's #223 datapackage note reserved for it. Same append-only terms:
    # nothing renumbered, nothing renamed, no second datapackage bump. Its own
    # block for the same reason as the one above.
    ("224 turbo grant amendment", 35010189, 35010189, 1),
    # #280, the 0.2.0 trap rework. Four NEW trap identities (Upside Down,
    # Mirror Mode, Warpball Ambush, Demo Camera), appended on the same terms as the two
    # amendments above: nothing renumbered, no second datapackage bump. The
    # rework also RENAMED 16 existing traps in place; renames move no id and so
    # add no block here -- test_trap_rework.py owns that half.
    ("280 trap rework identities", 35010190, 35010193, 4),
    ("approved trial letters", 35010194, 35010199, 6),
]

#: Every name the freeze appended to data/items.json, in append order.
FROZEN_ITEM_NAMES = (
    list(itemsanity.ITEM_NAMES)
    + FROZEN_TRAP_ITEM_NAMES
    + ["Passive Shield", "Invincibility Mask", "Invisibility"]
    + ["Small Wumpa Bundle", "Big Wumpa Bundle", "Progressive Starting Wumpa"]
    + ["Crash Bandicoot", "Coco Bandicoot", "Polar", "Pura", "Neo Cortex",
       "N. Tropy", "Ripper Roo", "Papu Papu", "Komodo Joe", "Pinstripe",
       "Dingodile", "Tiny Tiger", "N. Gin", "Fake Crash", "Nitros Oxide",
       "Penta Penguin"]
    + list(lettersanity.ITEM_NAMES)
    + ["Gas Pedal"]
    + [TIZI_HELPER_ITEM]   # #223 ruled amendment, appended after the freeze
    + [TURBO_GRANT_ITEM]   # #224 ruled amendment, appended after #223
    + REWORK_TRAP_ITEM_NAMES  # #280 trap rework, appended after #224
    + list(lettersanity.ALL_ITEM_NAMES[len(lettersanity.ITEM_NAMES):])
)


class TestNameFreezeCensus(unittest.TestCase):
    """Property 1: the counts and blocks are exactly what was signed off."""

    def test_registration_order_and_counts(self) -> None:
        live = [(c.key, len(c.all_locations()), tuple(c.code_blocks))
                for c in CTR_LOCATION_CLASSES]
        self.assertEqual(live, EXPECTED_CLASSES)

    def test_total_registered_names(self) -> None:
        world_type = AutoWorldRegister.world_types["Crash Team Racing"]
        # 188 frozen by #177, plus the two ruled amendments (#223, #224), plus
        # the three trap identities the rework minted (#280).
        # + the three Cortex Vortex pad-track letter items (2026-09-13).
        # + the 0.3.0 id step: five items and 82 x 3 named-block letters.
        # + the third step (2026-10-29): 4 x 3 letters of the LRG2 blocks 85 to 88.
        # + the alpha3 data package (2026-11-06): seven traps.
        # + the fourth step (A4-62b, 2026-11-11): 3 letters of block 89.
        # + three regular letters for each HS3 block.
        # + two origin letter families for all 89 named blocks.
        # + the first character look, Joe Mama (JL2, 2026-11-24).
        # + Progressive Time Crates (35010216).
        # + custom racers: one indexed racer and 64 general places, nine names each.
        # + the combined items of the 16 originals (35010217 to 35010232).
        # + slide boost and Blue Fire items: one shared and one per original each (35010233 to 35010266).
        # + AP Pickup Colours (35010267).
        # + 64 skin places (35195000 to 35195063).
        # + the three Expanded traps (35010268 to 35010270).
        self.assertEqual(len(world_type.item_name_to_id), 599 + 5 + 246 + 12 + 7 + 3 + 6 + 89 * 2 + 1 + 1 + 65 * 9 + 16 + 34 + 1 + 64 + 3)
        self.assertEqual(world_type.item_name_to_id["Progressive Time Crates"], 35010216)
        # 574 through the trap rework, plus the 19 names the approved
        # 2026-08-29 Wumpa unfreeze appended, plus 32 frozen generic custom
        # race slots with one Trophy and five podium identities apiece.
        # + 13 Cortex Vortex pad-track names (2026-09-13 unfreeze).
        # + the 16 Hit Character encounter names (0.2.1 candidate).
        # + the 0.3.0 id step: 3,682 fixed-family names and 82 x 32 named.
        # + the third step (2026-10-29): 4 x 32 for the LRG2 blocks 85 to 88.
        # + the alpha3 data package (2026-11-06): 18 x 35 retail and 86 x 35 named box names.
        # + the nine tester cup names (A3-42, 2026-11-08): Win and Win All Legs each.
        # + Dex Cup (A4-16, 2026-11-09): Win and Win All Legs.
        # + four Discord cup names (A4-16c): Win and Win All Legs each.
        # + 11,558 ordinary pickup sanity names (A4-23).
        # + the fourth step (A4-62b, 2026-11-11): block 89, 67 block names and 128 pickup names.
        # + three track author cup names (A4-71, 2026-11-12): Win and Win All Legs each.
        # + two HS3 blocks with 67 block names and 128 pickup names each.
        # + two origin letter families for all 89 named blocks.
        # + one Hit check for each registered custom racer name.
        self.assertEqual(len(world_type.location_name_to_id), 1361 + 3682 + 86 * 32 + 63 + 125 + 18 * 35 + 86 * 35
                         + 9 * 2 + 2 + 4 * 2 + 11558 + 3 * (67 + 128) + 3 * 2 + 89 * 2 + 65)

    def test_each_class_codes_sit_inside_its_declared_blocks(self) -> None:
        for location_class in CTR_LOCATION_CLASSES:
            with self.subTest(location_class=location_class.key):
                for name, code, _region in location_class.all_locations():
                    self.assertTrue(
                        any(base <= code < base + 1000
                            for base in location_class.code_blocks),
                        f"{name!r} at {code} escapes {location_class.key}'s "
                        f"declared blocks {location_class.code_blocks}",
                    )

    def test_item_blocks_are_contiguous_and_in_the_ruled_order(self) -> None:
        table = load_item_table()
        codes = [item["code"] for item in table]
        self.assertEqual(codes, list(range(35010000, 35010000 + len(table))),
                         "item codes must stay contiguous from the prefix -- "
                         "ids are positional per #168 and an inserted entry "
                         "renumbers everything after it")
        for label, first, last, count in EXPECTED_ITEM_BLOCKS:
            with self.subTest(block=label):
                self.assertEqual(last - first + 1, count)

    def test_appended_names_match_the_frozen_list_in_order(self) -> None:
        table = load_item_table()
        appended = [item["name"] for item in table
                    if item["code"] >= 35010095]
        self.assertEqual(appended, FROZEN_ITEM_NAMES)

    def test_the_ruled_amendments_sit_one_past_the_freeze(self) -> None:
        """#223 and #224 reopened the namespace for exactly one name each, and
        #280 for four. Pin the boundary: the frozen set still ends at Gas
        Pedal, and those six are the only entries after it, in ruling order."""
        table = load_item_table()
        by_code = {item["code"]: item["name"] for item in table}
        self.assertEqual(by_code[35010187], "Gas Pedal")
        self.assertEqual(by_code[TIZI_HELPER_CODE], TIZI_HELPER_ITEM)
        self.assertEqual(by_code[TURBO_GRANT_CODE], TURBO_GRANT_ITEM)
        self.assertEqual(TURBO_GRANT_CODE, TIZI_HELPER_CODE + 1)
        self.assertEqual(
            [by_code[TURBO_GRANT_CODE + i] for i in (1, 2, 3, 4)],
            REWORK_TRAP_ITEM_NAMES)
        # The September 12 approved trial amendment follows those historical
        # identities; it does not change their names or positions.
        self.assertEqual(max(by_code), 35010199)
        self.assertEqual([by_code[code] for code in range(35010194, 35010200)],
                         list(lettersanity.ALL_ITEM_NAMES[48:]))

    def test_the_three_families_the_sweep_recovered_are_registered(self) -> None:
        """Character unlocks (#54/#209), the gas pedal (R-I) and the trial-track
        trophy races (#203) were absent from the freeze session's input list and
        were recovered by the #177 item-9 exhaustiveness sweep. Pinned by name so
        a later edit cannot quietly drop them again."""
        item_names = {item["name"] for item in load_item_table()}
        self.assertIn("Gas Pedal", item_names)
        self.assertIn("Nitros Oxide", item_names)
        self.assertIn("Penta Penguin", item_names)
        location_names = {n for n, _c, _r in CTR_LOCATION_CLASSES.all_locations()}
        self.assertIn("Slide Coliseum: Trophy Race", location_names)
        self.assertIn("Turbo Track: Trophy Race", location_names)

    def test_sixteen_character_names_not_fifteen(self) -> None:
        """#209 pins FIFTEEN unlock items per seed, but 15 is a pool count: the
        starting character is a YAML choice, so any of the 16 can be the unlock
        item in some seed and all 16 names must exist. Registered vs created."""
        item_names = {item["name"] for item in load_item_table()}
        characters = FROZEN_ITEM_NAMES[31:47]
        self.assertEqual(len(characters), 16)
        for character in characters:
            with self.subTest(character=character):
                self.assertIn(character, item_names)


class TestNameFreezeInertness(unittest.TestCase):
    """Property 2: registered, creating nothing."""

    def test_unimplemented_frozen_items_have_count_zero(self) -> None:
        for item in load_item_table():
            if item["code"] >= 35010095 and item["name"] not in itemsanity.ITEM_NAMES:
                with self.subTest(item=item["name"]):
                    self.assertEqual(
                        item["count"], 0,
                        "a frozen name that creates pool items is not inert; "
                        "the count belongs to the feature's own build",
                    )

    def test_every_unimplemented_location_class_creates_nothing(self) -> None:
        for location_class in CTR_LOCATION_CLASSES:
            if location_class.key in {"podium", "itemsanity", "custom_track_race"}:
                continue  # shipped / this build genuinely option-driven
            with self.subTest(location_class=location_class.key):
                self.assertEqual(location_class.created_location_names(None), [])
                self.assertFalse(location_class.is_enabled(None))

    def test_every_frozen_trap_is_now_in_the_buildable_draw_list(self) -> None:
        """The completed native roster activates every reserved identity."""
        # #455 and #248 activate the minted traps; the alpha3 data package adds seven.
        self.assertEqual(len(TRAP_ITEM_NAMES), 32)
        self.assertEqual(len(FROZEN_TRAP_ITEM_NAMES), 11)
        self.assertEqual(len(REWORK_TRAP_ITEM_NAMES), 4)
        newly_buildable = (set(FROZEN_TRAP_ITEM_NAMES)
                           | set(REWORK_TRAP_ITEM_NAMES))
        self.assertTrue(newly_buildable <= set(TRAP_ITEM_NAMES))

    def test_frozen_traps_are_in_the_datapackage_group_anyway(self) -> None:
        """item_name_groups is part of the checksummed payload, so a trap added
        to its own group later would spend a second bump."""
        world_type = AutoWorldRegister.world_types["Crash Team Racing"]
        trap_group = set(world_type.item_name_groups["Traps"])
        # Every registered trap, including the 0.3.0 and alpha3 traps.
        self.assertEqual(
            trap_group,
            set(TRAP_ITEM_NAMES) | set(FROZEN_TRAP_ITEM_NAMES)
            | set(REWORK_TRAP_ITEM_NAMES) | {"Clocked Out", "Reverse Camera"}
            | {"Always Jumping", "No Drifting", "Rival Surge", "Mud Season",
               "Limp Mode", "Stuck Steering", "Wumpa Leak"})
        self.assertEqual(len(trap_group), 32)


class TestNameFreezeCrossSideConsistency(unittest.TestCase):
    """Property 3: the item half and the location half of one family agree."""

    def test_itemsanity_item_order_matches_its_location_order(self) -> None:
        table = {item["name"]: item["code"] for item in load_item_table()}
        for wi, weapon in enumerate(itemsanity.WEAPONS):
            with self.subTest(weapon=weapon):
                self.assertEqual(table[weapon], 35010095 + wi)
                self.assertEqual(
                    itemsanity.ITEMSANITY_CLASS.code_for(weapon, False),
                    itemsanity.ITEMSANITY_CODE_BASE + wi * 2)
                self.assertEqual(
                    itemsanity.ITEMSANITY_CLASS.code_for(weapon, True),
                    itemsanity.ITEMSANITY_CODE_BASE + wi * 2 + 1)

    def test_lettersanity_item_order_matches_its_location_order(self) -> None:
        table = {item["name"]: item["code"] for item in load_item_table()}
        self.assertEqual(len(lettersanity.ITEM_NAMES), 48)
        for i, item_name in enumerate(lettersanity.ITEM_NAMES):
            with self.subTest(item=item_name):
                self.assertEqual(table[item_name], 35010139 + i)
        for ti, track in enumerate(lettersanity.LETTER_TRACKS):
            for li, letter in enumerate(lettersanity.LETTERS):
                with self.subTest(track=track, letter=letter):
                    self.assertEqual(
                        lettersanity.LETTERSANITY_CLASS.code_for(track, letter),
                        lettersanity.LETTERSANITY_CODE_BASE + ti * 3 + li)

    def test_the_eighteen_track_families_share_one_canonical_order(self) -> None:
        """Boxes and relic perfects both derive their track order from the
        Sapphire trial block, so they cannot drift apart."""
        self.assertEqual(item_boxes.BOX_TRACKS, relic_perfect.RELIC_TRACKS)
        self.assertEqual(len(item_boxes.BOX_TRACKS), 18)
        self.assertEqual(item_boxes.BOX_TRACKS[-2:],
                         list(TRIAL_TRACKS))

    def test_lettersanity_covers_exactly_the_token_challenge_tracks(self) -> None:
        self.assertEqual(len(lettersanity.LETTER_TRACKS), 16)
        self.assertEqual(lettersanity.LETTER_TRACKS,
                         item_boxes.BOX_TRACKS[:16])

    def test_the_box_ceiling_is_the_full_grid_not_the_authored_set(self) -> None:
        """Ruled 2026-08-10 16:23: freeze 18 x 15, not the 241 authored boxes, so
        curation and lap-skip additions never need a second bump. The alpha3
        data package (ruled 2026-11-06) raises the grid to 18 x 50."""
        self.assertEqual(item_boxes.SLOTS_PER_TRACK, 15)
        self.assertEqual(len(item_boxes.ITEM_BOX_CLASS.all_locations()), 900)
        for track in item_boxes.BOX_TRACKS:
            with self.subTest(track=track):
                self.assertEqual(
                    item_boxes.ITEM_BOX_CLASS.location_name(track, 1),
                    f"{track}: Item Box 1")

    def test_the_wumpa_block_is_the_approved_unfreeze_layout(self) -> None:
        """The 2026-08-29 approved unfreeze, pinned entry by entry.

        The 2026-08-10 16:28 ruling made this family one global location. The
        2026-08-29 specification widened it to a three-way mode, and the
        permanent codes were approved the same day: the global code stays
        exactly where it was, the 18 retail destinations sit contiguously behind it in
        the canonical retail track order, and the custom DESTINATION SLOTS start
        at a spaced base so a future role appends rather than collides.
        """
        entries = wumpa_checks.WUMPA_CLASS.all_locations()
        self.assertEqual(len(entries), 21)

        # The global check never moves, and it is still first.
        self.assertEqual(entries[0],
                         ("Wumpa: Reach 10 Wumpa", 35016100, "Menu"))

        # The 18 retail destinations, in the SAME order as the Sapphire relic
        # canon and the item-box track mapping, each parented to its own track
        # region so it inherits that track's pad access.
        self.assertEqual(list(wumpa_checks.WUMPA_RETAIL_TRACKS),
                         item_boxes.BOX_TRACKS)
        self.assertEqual(
            entries[1:19],
            [(f"{track}: Reach 10 Wumpa", 35016101 + index, track)
             for index, track in enumerate(item_boxes.BOX_TRACKS)])

        # One custom destination SLOT, named for the destination ROLE rather
        # than for whichever package currently occupies it.
        self.assertEqual(
            entries[19],
            ("Purple Gem Cup Custom Race: Reach 10 Wumpa", 35016120,
             "Purple Gem Cup"))

        self.assertEqual(
            entries[20],
            ("Cortex Vortex: Reach 10 Wumpa", 35016121,
             "N. Oxide Garage"))

        # The whole family stays clear of trial_trophy at 35016200.
        self.assertTrue(all(code < 35016200 for _n, code, _r in entries))
