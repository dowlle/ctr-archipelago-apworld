"""The 0.3.0 id step: every name and code it minted, pinned family by family.

Source of every row: the 0.3.0 minting register with the answers of
2026-10-13 22:02 CEST, and the pinned registry commit for the named blocks.
The per-name pins are in fixtures/location_class_id_stability_2026_10_15_
minting_030.json and fixtures/item_id_stability_2026_10_15_minting_030.json;
this file pins the shape (first and last code, spelling, order, what is
reserved and not minted) and that nothing here creates a location or an item.
"""
import json
import pkgutil
import unittest

from test.general import gen_steps
from . import setup_multiworld

from .. import ctrAPWorld, traps
from ..cup_checks import CUP_NAMES, CUP_NAMES_RETIRED, CUP_DRAW_INDICES, GEM_CUPS
from ..crystal_checks import CRYSTAL_ARENAS
from ..item_boxes import BOX_TRACKS
from ..Locations import CTR_LOCATION_CLASSES
from ..minted_items_030 import ITEM_DATA, MINTED_TRAP_KEYS
from .. import destinations
from .. import named_tracks as nt

L = ctrAPWorld.location_name_to_id
I = ctrAPWorld.item_name_to_id
REGISTRY_COMMIT = "0dc6e844f67c3002a559de55c7e38ebf10ea1fda"
REGISTRY_DIGEST = "afa520c9795d8ab694ddbf4952a94ad9702098f11d34e8ac0ff2be2193dca27c"
NEW_CLASSES = ("named_track", "cup_win", "cup_sweep", "cup_leg_victory", "lap_completion",
               "crystalsanity", "custom_relic", "custom_track_race_v2", "custom_wumpa",
               "custom_item_boxes", "wumpa_shop")


class TestFixedFamilies(unittest.TestCase):
    def test_cup_checks(self):
        self.assertEqual(len(CUP_NAMES), 44)
        self.assertEqual(CUP_NAMES[0], "Patries Cup")
        self.assertEqual(CUP_NAMES[26], "Sphere Cup")
        self.assertEqual(CUP_NAMES[36:], ("Dex Cup", "Hiru Cup", "Spark Cup",
                                        "Sido Cup", "DM3 Productions Cup",
                                        "Boxic Cup", "Lolothesamurai Cup", "PanchoPew Cup"))
        self.assertEqual([L[f"{n}: Win"] for n in CUP_NAMES[41:]], [35027114, 35027115, 35027116])
        self.assertEqual([L[f"{n}: Win All Legs"] for n in CUP_NAMES[41:]], [35027314, 35027315, 35027316])
        for i, cup in enumerate(CUP_NAMES):
            # Index 27 and up use the growth ranges; 35027027 is Cortex Vortex's leg.
            win = 35027000 + i if i < 27 else 35027100 + i - 27
            sweep = 35027200 + i if i < 27 else 35027300 + i - 27
            self.assertEqual(L[f"{cup}: Win"], win)
            self.assertEqual(L[f"{cup}: Win All Legs"], sweep)
        for i, cup in enumerate(GEM_CUPS):
            self.assertEqual(L[f"{cup}: Win All Legs"], 35028300 + i)

    def test_retired_cup_names_keep_their_ids(self):
        """Ruled 2026-11-09: a retired name stays in CUP_NAMES and the data
        package with its ids (alpha3 rooms keep working) but leaves the draw.
        Venusyprime's tester is credited as Dex, the appended "Dex Cup"."""
        self.assertEqual(CUP_NAMES[12], "Venusyprime Cup")
        self.assertEqual(L["Venusyprime Cup: Win"], 35027012)
        self.assertEqual(L["Venusyprime Cup: Win All Legs"], 35027212)
        self.assertEqual(L["Dex Cup: Win"], 35027109)
        self.assertEqual(L["Dex Cup: Win All Legs"], 35027309)
        self.assertEqual(CUP_NAMES_RETIRED, ("Venusyprime Cup", "Turbo Cup", "Relic Cup",
                                            "Multiworld Cup", "Sphere Cup"))
        for index, name in enumerate(CUP_NAMES[23:27], 23):
            self.assertEqual(L[f"{name}: Win"], 35027000 + index)
            self.assertEqual(L[f"{name}: Win All Legs"], 35027200 + index)
        # A4-71 appends three track author names and retires none: 39 drawable.
        self.assertEqual(len(CUP_DRAW_INDICES), 39)
        self.assertFalse({CUP_NAMES.index(name) for name in CUP_NAMES_RETIRED}
                         & set(CUP_DRAW_INDICES))
        self.assertEqual(CUP_NAMES.index("Dex Cup"), 36)
        self.assertIn(36, CUP_DRAW_INDICES)

    def test_cup_leg_victory(self):
        self.assertEqual(L["Cortex Vortex: Cup Leg Victory"], 35027027)
        for i, track in enumerate(BOX_TRACKS):
            self.assertEqual(L[f"{track}: Cup Leg Victory"], 35016800 + i)
        for n in (1, 132):
            self.assertEqual(L[f"Custom Track {n}: Cup Leg Victory"], 35016820 + n - 1)

    def test_lap_checks(self):
        for i, track in enumerate(BOX_TRACKS):
            self.assertEqual(L[f"{track}: Complete One Lap"], 35028000 + i)
        self.assertEqual(L["Cortex Vortex: Complete One Lap"], 35026009)
        for n in (1, 132):
            self.assertEqual(L[f"Custom Track {n}: Complete One Lap"], 35028100 + n - 1)

    def test_retail_crystals(self):
        self.assertEqual(CRYSTAL_ARENAS, ("Skull Rock", "Rampage Ruins", "Rocky Road", "Nitro Court"))
        for a, arena in enumerate(CRYSTAL_ARENAS):
            self.assertEqual(L[f"{arena}: Crystal 01"], 35028400 + 20 * a)
            self.assertEqual(L[f"{arena}: Crystal 20"], 35028400 + 20 * a + 19)
            self.assertNotIn(f"{arena}: Crystal 21", L)

    def test_relic_families(self):
        self.assertEqual(L["Cortex Vortex: Relic Race Perfect"], 35026005)
        self.assertEqual(L["Custom Track 1: Relic Race Perfect"], 35024000)
        self.assertEqual(L["Custom Track 132: Relic Race Perfect"], 35024131)
        self.assertEqual(L["Custom Track 1: Sapphire Time Trial"], 35022000)
        self.assertEqual(L["Custom Track 132: Platinum Time Trial"], 35022395)

    def test_race_v2_only_above_slot_32(self):
        self.assertEqual(L["Custom Track 32: Trophy Race"], 35016331)  # live v1, unchanged
        self.assertEqual(L["Custom Track 33: Trophy Race"], 35019192)
        self.assertEqual(L["Custom Track 33: Held 1st"], 35019193)
        self.assertEqual(L["Custom Track 33: Finish (Any Position)"], 35019197)
        self.assertEqual(L["Custom Track 132: Finish (Any Position)"], 35019791)

    def test_generic_wumpa_and_boxes(self):
        self.assertEqual(L["Custom Track 1: Reach 10 Wumpa"], 35016600)
        self.assertEqual(L["Custom Track 132: Reach 10 Wumpa"], 35016731)
        self.assertEqual(L["Custom Track 1: Item Box 1"], 35017000)
        self.assertEqual(L["Custom Track 132: Item Box 15"], 35018979)
        self.assertNotIn("Custom Track 1: Item Box 16", L)

    def test_crystal_challenge_rename_kept_the_codes(self):
        """Ruled 2026-10-13 22:02 CEST: every arena completion check is
        `<Arena>: Crystal Challenge`; the four retail ids do not move."""
        for i, arena in enumerate(CRYSTAL_ARENAS):
            self.assertEqual(L[f"{arena}: Crystal Challenge"], 35013000 + i)
            self.assertNotIn(f"{arena}: Crystal Bonus Round", L)


class TestReservedNotMinted(unittest.TestCase):
    RESERVED = (
        (35019000, 35019191, "race v2 codes of slots 1..32, never used"),
        # The nine alpha3 tester cup names (A3-42) took 35027100 to 35027108
        # and 35027300 to 35027308, and Dex Cup (A4-16) took 35027109 and
        # 35027309. A4-16c took 35027110..35027113 and 35027310..35027313,
        # A4-71 35027114..35027116 and 35027314..35027316.
        # The rest of both growth ranges stays reserved.
        (35027117, 35027199, "later cup names, Win"),
        (35027317, 35027399, "later cup names, Win All Legs"),
        (35028503, 35028519, "arcade completion expansion"),
        (35028580, 35028599, "arcade crystal expansion"),
        (35028625, 35028639, "Wumpa Shop expansion, N. Sanity Beach"),
        (35028665, 35028679, "Wumpa Shop expansion, Gem Stone Valley"),
        (35028705, 35028719, "Wumpa Shop expansion, Lost Ruins"),
        (35028745, 35028759, "Wumpa Shop expansion, Glacier Park"),
        (35028785, 35028799, "Wumpa Shop expansion, Citadel City"),
    )

    def test_reserved_ranges_hold_no_id(self):
        codes = set(L.values()) | set(I.values())
        for first, last, label in self.RESERVED:
            with self.subTest(label):
                self.assertFalse({c for c in codes if first <= c <= last})
                self.assertTrue(any(lo <= first and last <= hi
                                    for lo, hi, _l in nt.RESERVED_ID_RANGES), label)

    def test_reserved_named_offsets_hold_no_id(self):
        for track in nt.NAMED_TRACKS:
            base = nt.NAMED_LOCATION_BASE + nt.LOCATION_BUDGET * track.block_index
            used = {code - base for _n, code in nt.track_locations(track)}
            self.assertEqual(used, set(range(0, 17)) | set(range(20, 70)) | {151, 154})
            self.assertEqual(L[f"{track.ap_name}: Letter K"], base + 151)
            self.assertEqual(L[f"{track.ap_name}: Letter N"], base + 154)
        self.assertEqual([(lo, hi) for lo, hi, _l in nt.RESERVED_LOCATION_OFFSETS],
                         [(17, 19), (70, 119), (120, 140), (141, 150), (152, 153), (155, 176), (177, 199)])

    def test_arcade_names_belong_to_the_separate_259_mint(self):
        for a,arena in enumerate(("Parking Lot", "The North Bowl", "Lab Basement")):
            self.assertEqual(L[arena+": Crystal Challenge"],35028500+a)
            self.assertEqual([L[f"{arena}: Crystal {n:02d}"] for n in range(1,21)],
                             list(range(35028520+20*a,35028540+20*a)))


class TestSecondPassWumpaShop(unittest.TestCase):
    """The 0.3.0 second id step (2026-10-27): the 125 Wumpa Shop slots of the
    #249 design, `35028600 + 40 * hub + (n - 1)`. No item is minted."""

    HUBS = ("N. Sanity Beach", "Gem Stone Valley", "Lost Ruins", "Glacier Park", "Citadel City")

    def test_names_and_codes(self):
        for h, hub in enumerate(self.HUBS):
            with self.subTest(hub):
                self.assertEqual([L[f"{hub} Shop: Slot {n}"] for n in range(1, 26)],
                                 list(range(35028600 + 40 * h, 35028625 + 40 * h)))
                self.assertNotIn(f"{hub} Shop: Slot 26", L)
                self.assertNotIn(f"{hub} Shop: Slot 01", L)
                self.assertEqual(ctrAPWorld.location_name_to_id[f"{hub} Shop: Slot 1"],
                                 35028600 + 40 * h)

    def test_whole_shop_reservation_holds_only_shop_names(self):
        codes = {n: c for n, c in L.items() if 35028600 <= c <= 35028799}
        self.assertEqual(len(codes), 125)
        self.assertTrue(all(" Shop: Slot " in n for n in codes))
        self.assertFalse({c for c in I.values() if 35028600 <= c <= 35028799})

    def test_shop_stems_are_reserved_for_custom_titles(self):
        """Like every minted stem, `<Hub> Shop` now clashes with a custom
        title of that exact name, which gets the `(Custom)` suffix (#306)."""
        from ..custom_track_titles import reserved_stems, room_title
        for hub in self.HUBS:
            self.assertIn(f"{hub} Shop".casefold(), reserved_stems())
        self.assertEqual(room_title("Glacier Park Shop"), "Glacier Park Shop (Custom)")
        self.assertEqual(room_title("Glacier Park Shopping"), "Glacier Park Shopping")

    def test_no_event_or_item_identity(self):
        self.assertNotIn("Wumpa Income", L)
        self.assertNotIn("Wumpa Income", I)
        self.assertNotIn("Wumpa Tax", I)


class TestNamedBatch(unittest.TestCase):
    def test_pinned_registry_commit_and_mint_entries_only(self):
        doc = json.loads(pkgutil.get_data("worlds.ctr", "data/named_tracks.json").decode("utf-8"))
        self.assertEqual(doc["registry"], {"repository": "https://github.com/dowlle/ctr-track-registry",
                                           "commit": REGISTRY_COMMIT, "digest": REGISTRY_DIGEST})
        blocks = [row["block_index"] for row in doc["tracks"]]
        self.assertEqual(blocks, sorted(set(range(92)) - {14, 16, 68}))
        keys = {row["track_key"] for row in doc["tracks"]}
        # 14 and 68 are `reserved` (hubs, no race mode confirmed); 16 is
        # `builtin` (the hard-coded Cortex Vortex block).
        self.assertFalse(keys & {"christmas-hub", "st-patricks-day-hub-world", "cortex-vortex"})
        self.assertEqual(len(nt.NAMED_TRACKS), 89)

    def test_offset_layout_of_the_0_3_0_step(self):
        self.assertEqual(L["Baby T Park: Cup Leg Victory"], nt.location_code(8, "cup_leg_victory"))
        self.assertEqual(nt.location_code(8, "cup_leg_victory"), 35201615)
        self.assertEqual(L["Baby T Park: Complete One Lap"], 35201616)
        self.assertEqual(L["Baby T Park: Item Box 1"], 35201620)
        self.assertEqual(L["Baby T Park: Item Box 15"], 35201634)
        self.assertEqual(I["Letter R (Baby T Park)"], 35100042)
        self.assertEqual(L["Acid Lake: Trophy Race"], 35200000)
        self.assertEqual(L["Yoshi Circuit Legacy: Item Box 15"], 35216834)


class TestThirdPassLrg2Blocks(unittest.TestCase):
    """The 0.3.0 third id step (2026-10-29): blocks 85 to 88, the four new
    LRG2Pancho entries of the track registry, in case-folded title order. No
    other name or id changes; the 15 LRG2 revisions of existing tracks add only
    content ids to `named_tracks.json`."""

    BLOCKS = ((85, "sewer-baby-park", "Sewer Baby Park", 35217000, 35100425),
              (86, "sids-house", "Sid's House", 35217200, 35100430),
              (87, "specter-station", "Specter Station", 35217400, 35100435),
              (88, "tizi-challenge", "Tizi Challenge", 35217600, 35100440))

    def test_blocks_keys_and_names(self):
        rows = {r.block_index: r for r in nt.NAMED_TRACKS}
        for block, key, name, first_location, first_letter in self.BLOCKS:
            with self.subTest(name):
                self.assertEqual((rows[block].track_key, rows[block].ap_name), (key, name))
                self.assertEqual(L[f"{name}: Trophy Race"], first_location)
                self.assertEqual(nt.location_code(block, "trophy"), first_location)
                self.assertEqual(L[f"{name}: Item Box 15"], first_location + 34)
                self.assertEqual([I[f"Letter {c} ({name})"] for c in "CTR"],
                                 [first_letter, first_letter + 1, first_letter + 2])
                self.assertEqual(sum(1 for n in L if n.startswith(f"{name}: ")), 69 + 128)  # Ordinary pickups own a separate range.

    def test_sids_house_key_has_no_dash_before_the_s(self):
        self.assertIn("sids-house", {r.track_key for r in nt.NAMED_TRACKS})
        self.assertNotIn("sid-s-house", {r.track_key for r in nt.NAMED_TRACKS})



class TestFourthPassGossamersCastle(unittest.TestCase):
    """The fourth id step (A4-62b, 2026-11-11): block 89, Gossamer's Castle,
    promoted in the track registry so its box spot file can ship. The registry
    commit also adds Country Speedway 1.3.1 as a revision of block 17, which only
    adds its content id. No other name or id changes."""

    def test_block_key_and_names(self):
        row = {r.block_index: r for r in nt.NAMED_TRACKS}[89]
        name = "Gossamer's Castle"
        # The key keeps the registry's title rule, so it equals the catalogue
        # package content_id that player YAMLs carry.
        self.assertEqual((row.track_key, row.ap_name), ("gossamer-s-castle", name))
        self.assertEqual(L[f"{name}: Trophy Race"], 35217800)
        self.assertEqual(nt.location_code(89, "trophy"), 35217800)
        self.assertEqual(L[f"{name}: Item Box 15"], 35217834)
        self.assertEqual([I[f"Letter {c} ({name})"] for c in "CTR"], [35100445, 35100446, 35100447])
        self.assertEqual(sum(1 for n in L if n.startswith(f"{name}: ")), 69 + 128)

    def test_country_speedway_1_3_1_is_a_revision_of_block_17(self):
        row = destinations.named_track("country-speedway")
        self.assertEqual(row.block_index, 17)
        self.assertIn("9cf03bb8d60c7c675c25bbbc97e269e5cadccb91ab40bfce7072ed7558a045b6", row.revisions)

    def test_sunday_registry_blocks_follow_the_previous_catalogue(self):
        tail = {r.track_key: r.block_index for r in nt.NAMED_TRACKS if r.block_index >= 90}
        self.assertEqual(tail, {"nina-s-nightmare": 90, "acropolis": 91})


class TestMintedItems(unittest.TestCase):
    def test_codes_and_classes(self):
        self.assertEqual([(r["name"], r["code"], r["classification"].name) for r in ITEM_DATA], [
            ("Reserve Top-Up", 35010203, "filler"),
            ("Warp Pad Preview", 35010204, "useful"),
            ("AP Box Colours", 35010205, "useful"),
            ("Clocked Out", 35010206, "trap"),
            ("Reverse Camera", 35010207, "trap"),
            ("Always Jumping", 35010208, "trap"),
            ("No Drifting", 35010209, "trap"),
            ("Rival Surge", 35010210, "trap"),
            ("Mud Season", 35010211, "trap"),
            ("Limp Mode", 35010212, "trap"),
            ("Stuck Steering", 35010213, "trap"),
            ("Wumpa Leak", 35010214, "trap"),
            ("Joe Mama", 35010215, "filler"),
            ("Progressive Time Crates", 35010216, "useful"),
            # The combined racer items, in roster order.
            ("Progressive Crash Bandicoot", 35010217, "useful"),
            ("Progressive Coco Bandicoot", 35010218, "useful"),
            ("Progressive Polar", 35010219, "useful"),
            ("Progressive Pura", 35010220, "useful"),
            ("Progressive Neo Cortex", 35010221, "useful"),
            ("Progressive N. Tropy", 35010222, "useful"),
            ("Progressive Ripper Roo", 35010223, "useful"),
            ("Progressive Papu Papu", 35010224, "useful"),
            ("Progressive Komodo Joe", 35010225, "useful"),
            ("Progressive Pinstripe", 35010226, "useful"),
            ("Progressive Dingodile", 35010227, "useful"),
            ("Progressive Tiny Tiger", 35010228, "useful"),
            ("Progressive N. Gin", 35010229, "useful"),
            ("Progressive Fake Crash", 35010230, "useful"),
            ("Progressive Nitros Oxide", 35010231, "useful"),
            ("Progressive Penta Penguin", 35010232, "useful"),
            # Slide boost and Blue Fire items: shared, then in roster order.
            ("Progressive Powerslide", 35010233, "useful"),
            ("Progressive Powerslide (Crash Bandicoot)", 35010234, "useful"),
            ("Progressive Powerslide (Coco Bandicoot)", 35010235, "useful"),
            ("Progressive Powerslide (Polar)", 35010236, "useful"),
            ("Progressive Powerslide (Pura)", 35010237, "useful"),
            ("Progressive Powerslide (Neo Cortex)", 35010238, "useful"),
            ("Progressive Powerslide (N. Tropy)", 35010239, "useful"),
            ("Progressive Powerslide (Ripper Roo)", 35010240, "useful"),
            ("Progressive Powerslide (Papu Papu)", 35010241, "useful"),
            ("Progressive Powerslide (Komodo Joe)", 35010242, "useful"),
            ("Progressive Powerslide (Pinstripe)", 35010243, "useful"),
            ("Progressive Powerslide (Dingodile)", 35010244, "useful"),
            ("Progressive Powerslide (Tiny Tiger)", 35010245, "useful"),
            ("Progressive Powerslide (N. Gin)", 35010246, "useful"),
            ("Progressive Powerslide (Fake Crash)", 35010247, "useful"),
            ("Progressive Powerslide (Nitros Oxide)", 35010248, "useful"),
            ("Progressive Powerslide (Penta Penguin)", 35010249, "useful"),
            ("Progressive Blue Fire", 35010250, "useful"),
            ("Progressive Blue Fire (Crash Bandicoot)", 35010251, "useful"),
            ("Progressive Blue Fire (Coco Bandicoot)", 35010252, "useful"),
            ("Progressive Blue Fire (Polar)", 35010253, "useful"),
            ("Progressive Blue Fire (Pura)", 35010254, "useful"),
            ("Progressive Blue Fire (Neo Cortex)", 35010255, "useful"),
            ("Progressive Blue Fire (N. Tropy)", 35010256, "useful"),
            ("Progressive Blue Fire (Ripper Roo)", 35010257, "useful"),
            ("Progressive Blue Fire (Papu Papu)", 35010258, "useful"),
            ("Progressive Blue Fire (Komodo Joe)", 35010259, "useful"),
            ("Progressive Blue Fire (Pinstripe)", 35010260, "useful"),
            ("Progressive Blue Fire (Dingodile)", 35010261, "useful"),
            ("Progressive Blue Fire (Tiny Tiger)", 35010262, "useful"),
            ("Progressive Blue Fire (N. Gin)", 35010263, "useful"),
            ("Progressive Blue Fire (Fake Crash)", 35010264, "useful"),
            ("Progressive Blue Fire (Nitros Oxide)", 35010265, "useful"),
            ("Progressive Blue Fire (Penta Penguin)", 35010266, "useful"),
            ("AP Pickup Colours", 35010267, "useful"),
            ("Classic GTA", 35010268, "trap"),
            ("Wrong Kart Game", 35010269, "trap"),
            ("Tilt Panic", 35010270, "trap"),
        ])
        for row in ITEM_DATA:
            self.assertEqual(I[row["name"]], row["code"])
            self.assertEqual(row["count"], 0)

    def test_every_minted_trap_is_registered(self):
        """Every minted trap has its registry row with the minted key (the
        alpha3 traps were minted and built in one change, ruled 2026-11-06)."""
        registered = {e.name: e.key for e in traps.TRAP_REGISTRY}
        self.assertEqual({n: registered[n] for n in MINTED_TRAP_KEYS}, MINTED_TRAP_KEYS)
        self.assertLessEqual(set(MINTED_TRAP_KEYS), set(ctrAPWorld.item_name_groups["Traps"]))




class TestBuildScript(unittest.TestCase):
    """tools/build_named_tracks.py against a throwaway registry repository."""

    def _repo(self, tamper=False):
        import hashlib, os, subprocess, tempfile
        from ..tools import build_named_tracks as b
        root = tempfile.mkdtemp(prefix="ctr-registry-test-")
        self.addCleanup(__import__("shutil").rmtree, root, True)
        os.makedirs(os.path.join(root, "tracks"))
        rows = [("alpha-track", 0, "Alpha Track", "mint"), ("hub-world", 1, "Hub World", "reserved"),
                ("cortex-vortex", 2, "Cortex Vortex", "builtin")]
        registry = {"schema_version": 1, "tracks": [
            {"track_key": k, "block_index": i, "ap_name": n, "mint_status": s, "shipped_in": None,
             "maps_to": "Cortex Vortex" if s == "builtin" else None,
             "revisions": [{"content_id": hashlib.sha256(k.encode()).hexdigest()}]}
            for k, i, n, s in rows]}
        files = {"registry.json": json.dumps(registry).encode()}
        for k, *_ in rows:
            files[f"tracks/{k}.json"] = json.dumps({"track_key": k}).encode()
        digest = b.digest_of(files)
        named = {"format": 1, "registry": {"digest": "0" * 64 if tamper else digest},
                 "tracks": b.mint_rows(registry)}
        files["named_tracks.json"] = json.dumps(named).encode()
        files["DIGEST.json"] = json.dumps({"digest": digest}).encode()
        for rel, data in files.items():
            with open(os.path.join(root, rel), "wb") as f:
                f.write(data)
        git = ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(git[:3] + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-qm", "seed"], check=True)
        commit = subprocess.run(git[:3] + ["rev-parse", "HEAD"], check=True,
                                capture_output=True, text=True).stdout.strip()
        return b, __import__("pathlib").Path(root), commit, digest

    def test_only_mint_entries_with_provenance(self):
        b, root, commit, digest = self._repo()
        doc = b.build(root, commit)
        self.assertEqual(doc["registry"]["commit"], commit)
        self.assertEqual(doc["registry"]["digest"], digest)
        self.assertEqual([r["track_key"] for r in doc["tracks"]], ["alpha-track"])

    def test_digest_mismatch_is_refused(self):
        b, root, commit, _digest = self._repo(tamper=True)
        with self.assertRaises(SystemExit):
            b.build(root, commit)

    def test_cli_refuses_a_pin_without_an_origin_catalogue(self):
        from unittest.mock import patch

        b, root, commit, _digest = self._repo()
        outputs = {name: root / name for name in ("OUTPUT", "CREDITS_OUTPUT", "ORIGINS_OUTPUT")}
        for path in outputs.values():
            path.write_bytes(b"{}\n")
        with patch.multiple(b, **outputs):
            for mode in ([], ["--check"]):
                with self.subTest(mode=mode), self.assertRaisesRegex(SystemExit, "lacks origins.json"):
                    b.main(["--registry", str(root), "--commit", commit, *mode])
        self.assertTrue(all(path.read_bytes() == b"{}\n" for path in outputs.values()))

    def test_dropping_a_shipped_block_is_refused(self):
        b, root, commit, _digest = self._repo()
        doc = b.build(root, commit)
        previous = {"tracks": [{"track_key": "gone", "block_index": 5, "ap_name": "Gone"}]}
        self.assertTrue(b.append_only_problems(previous, doc))
        self.assertFalse(b.append_only_problems(doc, doc))
