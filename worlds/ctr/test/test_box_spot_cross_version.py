"""BOXPORT1: authored AP box spots shared to other revisions of the same course.

A spot file now also pins same-course LEVs on which the collision around a spot
is identical, the ground map gives the same result, the box stays in pickup
reach and no pickup of that LEV (or of its track_fill file) is within the
clearance. A spot that fails on one added LEV carries a per-spot lev_sha256
without it, so its number stays reserved there. Numbers, positions, angles and
logic fields never change, and the pins a file had on main pick exactly what
they picked before. Sid's House 1.1.0 and Sid's House LRG2Pancho are one LEV
under two registry keys; sids-house gets the same spots under its own block.
The evidence (per-spot gates for every candidate LEV) is outside this repository.
"""
import copy
import json
import unittest

from .. import box_spots, content_item_boxes, content_plan, destinations
from ..Locations import CTR_LOCATION_IDS
from . import cross_version
from .test_box_spots import spot_set
from .test_content_item_boxes import box_options, boxes, btp, first_world
from .test_content_plan import make_world
from .test_relic_files import toasty_merged

TRACKS = cross_version.TRACKS
SID = "985663bf855f45fd8b71fe23ada322effb738c5fcf55cbd6c2710f95c631b112"
SETTINGS = [(k, b, d) for k in (0, 1, 2) for b in (False, True) for d in (None, "easy", "medium", "hard")]


def lev(pin):
    return dict(files=[dict(role="lev", sha256=pin)])


def package(key, pin, crates=8):
    """A catalogue package of the named track `key` on the LEV `pin`."""
    d = btp(crates)
    old = d["files"][0]["sha256"]
    block = destinations.named_track(key).block_index
    d.update(content_id=key, display_name=destinations.named_track(key).ap_name, id=f"package/{key}/1.0.0",
             revision="1.0.0", uuid=f"11111111-2222-4333-8444-{block:012d}")
    d["files"][0]["sha256"] = pin
    for evidence in d.get("evidence", []):
        evidence["file_hashes"] = [pin if h == old else h for h in evidence["file_hashes"]]
    return d


def wire(world):
    return json.loads(json.dumps(world.fill_slot_data()))


class TestFiles(unittest.TestCase):
    def test_every_added_pin_is_recorded_and_spots_follow_the_record(self):
        with cross_version.before():
            base = {k: copy.deepcopy(e["doc"]) for k, e in box_spots.CUSTOM_FILES.items()}
        self.assertEqual(set(TRACKS) - set(box_spots.CUSTOM_FILES), set())
        for key, entry in box_spots.CUSTOM_FILES.items():
            doc = entry["doc"]
            if key == "sids-house":
                continue
            with self.subTest(key=key):
                old = base[key]
                self.assertEqual(doc["track"]["lev_sha256"], cross_version.pins(key, old["track"]["lev_sha256"]))
                self.assertEqual(doc["retired"], old["retired"])
                self.assertEqual(len(doc["spots"]), len(old["spots"]))
                for spot, was in zip(doc["spots"], old["spots"]):
                    strip = lambda s: {k: v for k, v in s.items() if k not in ("lev_sha256", "provenance")}
                    self.assertEqual(strip(spot), strip(was))
                    self.assertEqual(spot.get("lev_sha256"),
                                     cross_version.spot_pins(key, spot["number"], was.get("lev_sha256")))
                    self.assertEqual(spot["provenance"], [cross_version.record(key, was["provenance"][0]),
                                                          was["provenance"][1]])

    def test_new_records_copy_the_old_rows_with_the_widened_pins(self):
        for key, row in TRACKS.items():
            pins = box_spots.CUSTOM_FILES[key]["doc"]["track"]["lev_sha256"]
            for old_id, new_id in row["records"].items():
                with self.subTest(record=new_id):
                    old, new = box_spots.SOURCE_RECORDS[old_id], box_spots.SOURCE_RECORDS[new_id]
                    self.assertEqual(old["pins"], row["base_pins"])
                    self.assertEqual(new["pins"], pins)
                    self.assertEqual({k: v for k, v in new.items() if k not in ("pins", "record")},
                                     {k: v for k, v in old.items() if k not in ("pins", "record")})
                    self.assertIn("BOXPORT1", new["record"])

    def test_pins_on_main_pick_what_they_picked_before(self):
        with cross_version.before():
            before = {(k, p, s): box_spots.eligible(e, *s, package=dict(lev(p), content_id=k))
                      for k, e in box_spots.CUSTOM_FILES.items() for p in e["doc"]["track"]["lev_sha256"]
                      for s in SETTINGS}
        for (key, pin, setting), numbers in before.items():
            entry = box_spots.CUSTOM_FILES[key]
            self.assertEqual(box_spots.eligible(entry, *setting, package=dict(lev(pin), content_id=key)), numbers,
                             (key, pin[:8], setting))

    def test_added_pins_hold_only_the_recorded_spots(self):
        for key, row in TRACKS.items():
            entry = box_spots.CUSTOM_FILES[key]
            for pin in row["added"]:
                with self.subTest(key=key, pin=pin[:8]):
                    numbers = set(box_spots.eligible(entry, 2, True, "hard", dict(lev(pin), content_id=key)))
                    everything = {s["number"] for s in entry["doc"]["spots"]
                                  if "lev_sha256" not in s or set(s["lev_sha256"]) - set(row["added"])}
                    held = set(row["held"].get(pin, ()))
                    self.assertFalse(numbers & held)
                    self.assertTrue(numbers)
                    # A spot is missing on an added pin only when it is held there or was
                    # already limited to other pins on main.
                    for n in everything - numbers - held:
                        spot = box_spots.spots_by_number(entry)[n]
                        self.assertNotIn(pin, spot.get("lev_sha256", [pin]), (key, n))

    def test_sids_house_carries_sid_house_spots_on_its_own_block(self):
        sid = box_spots.CUSTOM_FILES["sid-house"]["doc"]
        sids = box_spots.CUSTOM_FILES["sids-house"]["doc"]
        self.assertEqual(sids["track"], dict(kind="custom", track_key="sids-house", name="Sid's House", lev_sha256=[SID]))
        self.assertIn(SID, sid["track"]["lev_sha256"])
        strip = lambda s: {k: v for k, v in s.items() if k not in ("lev_sha256", "provenance")}
        self.assertEqual([strip(s) for s in sids["spots"]], [strip(s) for s in sid["spots"]])
        self.assertTrue(all(s["provenance"][0] == "im1-sids-house" for s in sids["spots"]))
        self.assertEqual(box_spots.SOURCE_RECORDS["im1-sids-house"]["rows"], box_spots.SOURCE_RECORDS["im1-sid-house"]["rows"])
        self.assertEqual(destinations.named_track("sids-house").block_index, 86)
        for s in sids["spots"]:
            self.assertIn(f"Sid's House: Item Box {s['number']}", CTR_LOCATION_IDS)


class TestGeneration(unittest.TestCase):
    CASES = (("ancient-lake", "256d1ed4597aacd081d2806130c28969681ce35df5a5ba53200545cbd1835eb8"),
             ("country-speedway", "afe36db1745f65290c551090515bd742d1ecb0e84d97d7267ae330be9d3160e9"),
             ("jungle-boogie-n-gage", "a76595cd5a72e0b612698f0011b4607bce53567a4b3578c78cad50332412c1b2"),
             ("tv-world", "e55a14baab68d763d78c09b50237a0e28f90183288f4551ddf62f583c59f8eab"),
             ("sids-house", SID))

    def test_added_revisions_stand_their_spots(self):
        for key, pin in self.CASES:
            with self.subTest(key=key):
                if key != "sids-house":
                    self.assertIn(pin, TRACKS[key]["added"])
                plan = first_world(box_options(custom=[package(key, pin)], item_box_count=50,
                                               progressive_boost="shared_global", logic_difficulty="hard")).ctr_content_plan
                self.assertTrue(content_plan.validate(plan))
                tid = next(t["id"] for t in plan["tracks"] if t["origin"] == "custom")
                record = spot_set(plan, tid)
                self.assertEqual(record["lev_sha256"], pin)
                entry = box_spots.CUSTOM_FILES[key]
                self.assertEqual(record["file_sha256"], entry["sha256"])
                held = set(TRACKS.get(key, {}).get("held", {}).get(pin, ()))
                own = boxes(plan, tid)
                self.assertTrue(own)
                self.assertFalse({c["spot"]["number"] for c in own} & held)
                spots = box_spots.spots_by_number(entry)
                for check in own:
                    self.assertEqual(check["spot"], box_spots.wire_spot(spots[check["spot"]["number"]]))

    def test_country_speedway_lrg2_keeps_3_and_4_off(self):
        pin = "afe36db1745f65290c551090515bd742d1ecb0e84d97d7267ae330be9d3160e9"
        self.assertEqual(TRACKS["country-speedway"]["held"][pin], [3, 4])
        plan = first_world(box_options(custom=[package("country-speedway", pin, 25)], item_box_count=50)).ctr_content_plan
        record = spot_set(plan, "custom/country-speedway/1.0.0")
        self.assertNotIn(3, record["picked"])
        self.assertNotIn(4, record["picked"])
        forged = copy.deepcopy(record)
        forged["picked"] = sorted(forged["picked"][1:] + [3])
        track = next(t for t in plan["tracks"] if t["id"] == "custom/country-speedway/1.0.0")
        with self.assertRaises(box_spots.SpotFileError):
            box_spots.check_spot_set(track, package("country-speedway", pin, 25), plan["item_boxes"]["shortcut_knowledge"],
                                     {k: v for k, v in forged.items() if k != "track_id"}, 50)

    def test_held_revisions_keep_crate_seating(self):
        for key, pin, crates, seats in (
                ("neonstadion", "27e41e0e9c429c500ec9197fb18f66418e395d8d50731c72ba525547a39c59b6", 0, 0),
                ("country-speedway", "454ec5e80701a2d8945749e0f5268ab83c707a8351d07464af3b53ed23001862", 0, 0)):
            with self.subTest(key=key):
                # Neon Stadion LRG2Pancho and Country Speedway 1.0.0: other collision; no spot passes.
                plan = first_world(box_options(custom=[package(key, pin, crates)])).ctr_content_plan
                tid = next(t["id"] for t in plan["tracks"] if t["origin"] == "custom")
                self.assertIsNone(spot_set(plan, tid))
                self.assertEqual(len(boxes(plan, tid)), seats)
                self.assertTrue(all("spot" not in c for c in boxes(plan, tid)))

    def test_merged_toasty_picks_all_reviewed_shared_spots(self):
        options = box_options(custom=[toasty_merged()], item_box_count=50, progressive_boost="shared_global",
                              progressive_boost_blue_fire=True)
        with cross_version.before():
            old = first_world(copy.deepcopy(options)).ctr_content_plan
        new = first_world(copy.deepcopy(options)).ctr_content_plan
        tid = next(t["id"] for t in new["tracks"] if t["origin"] == "custom")
        a, b = spot_set(old, tid), spot_set(new, tid)
        self.assertEqual(a["lev_sha256"], b["lev_sha256"])
        self.assertEqual(b["pool"], 48)
        self.assertEqual(len(b["picked"]), 48)
        self.assertEqual(len(boxes(new, tid)), 48)

    def test_merged_toasty_restores_partial_relic_pool_with_mask_route(self):
        merged = toasty_merged()
        partial = "2afae9c7380253cbe60a649174883a87bbbe07172ef358df21bf733b74e1b5b1"
        merged["relic_files"][0]["sha256"] = partial
        opts = box_options(custom=[merged], item_box_count=50, progressive_boost="shared_global",
                           progressive_boost_blue_fire=False)
        slot = wire(first_world(opts))
        plan = slot["content_plan"]
        tid = next(t["id"] for t in plan["tracks"] if t["origin"] == "custom")
        rows = boxes(plan, tid)
        held = set(TRACKS["toasty-terrace"]["held"][partial])
        self.assertTrue(held)
        self.assertEqual(set(spot_set(plan, tid)["picked"]),
                         set(range(1, 50)) - {4} - held)
        self.assertEqual({r["spot"]["number"] for r in rows if r.get("boost_with_mask")},
                         (set(range(32, 36)) | set(range(38, 47))) - held)
        self.assertEqual(wire(make_world({}, passthrough=slot)), slot)


class TestOlderRooms(unittest.TestCase):
    def test_rooms_from_before_restore_unchanged(self):
        """Rooms generated before BOXPORT1: on an added revision they had crate
        seats and keep them; on a pinned revision they keep their spot set."""
        packages = [package("jungle-boogie-n-gage", TestGeneration.CASES[2][1], 12),
                    package("country-speedway", "504946fdd87d040cce6dfadcf158759b53962d2a08b41002ad97949051b3d996", 25),
                    package("tv-world", TestGeneration.CASES[3][1], 12)]
        with cross_version.before():
            old = wire(first_world(box_options(custom=packages, item_box_count=15)))
        sets = {s["track_id"]: s for s in old["content_plan"]["item_boxes"]["spot_sets"]}
        self.assertIn("custom/country-speedway/1.0.0", sets)
        self.assertNotIn("custom/jungle-boogie-n-gage/1.0.0", sets)
        self.assertNotIn("custom/tv-world/1.0.0", sets)
        restored = wire(make_world({}, seed=999, passthrough=old))
        self.assertEqual(restored, old)
        # The same options today use the spots on the added revisions.
        new = first_world(box_options(custom=packages, item_box_count=15)).ctr_content_plan
        now = content_item_boxes.spot_sets(new["item_boxes"])
        self.assertIn("custom/jungle-boogie-n-gage/1.0.0", now)
        self.assertIn("custom/tv-world/1.0.0", now)
        self.assertEqual({k: v for k, v in now["custom/country-speedway/1.0.0"].items() if k != "file_sha256"},
                         {k: v for k, v in sets["custom/country-speedway/1.0.0"].items() if k != "file_sha256"})


if __name__ == "__main__":
    unittest.main()
