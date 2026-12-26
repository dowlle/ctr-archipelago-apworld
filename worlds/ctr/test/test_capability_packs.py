"""Capability packs on content plans (#133 PR 4c).

Progressive Boost (with Blue Fire), Progressive Stats and Logic Difficulty in a
content-plan seed. The plan's `capability` record carries the settings, the
item ledger pools the chains, and every check whose race needs a boost rank
carries it as `boost`. Retail tracks keep their legacy terms (the USF finish
gate, the difficulty rules), a custom track with a super turbo pad takes the
Hot Air Skyway finish rule (ruling 2026-10-17), the CTR Token Challenge waits
for the first boost and the Relic Race Perfect needs USF. The paired native
parser reads the same records (native tools/test-content-plan-parity.py).
"""
import copy
import json
import unittest
from unittest import mock

from BaseClasses import CollectionState
from Options import OptionError
from worlds.AutoWorld import call_all

from .. import content_capability, content_item_pool, content_plan, custom_packages, progressive_capability, sphere0_guard
from .test_content_plan import make_world
from .test_custom_packages import UNKNOWN
from .test_track_checks import check_options

BTP = "custom/baby-t-park/1.0.2"
LOOP = "custom/fixture-loop/2.1"
RECORD = dict(boost_mode=1, boost_blue_fire=False, stats_mode=0, logic_difficulty=1, shortcut_knowledge=0)


def cap_options(boost="shared_global", stats="off", difficulty="medium", blue_fire=False, knowledge="easy",
                loop_pads=None, **extra):
    loop = copy.deepcopy(UNKNOWN)
    if loop_pads is not None:
        loop["capabilities"]["super_turbo_pads"] = loop_pads
    options = check_options(rungs=True, custom=[copy.deepcopy(content_plan.PACKAGES[1]), loop])
    options.update(progressive_boost=boost, progressive_stats=stats, logic_difficulty=difficulty,
                   progressive_boost_blue_fire=blue_fire, shortcut_knowledge=knowledge, **extra)
    return options


def first_world_before_fill(options, seed):
    """`first_world`, stopped before pre_fill."""
    for attempt in range(seed, seed + 20):
        try:
            return make_world(options, seed=attempt, stop_before="pre_fill")
        except OptionError as exc:
            if "at the start" not in str(exc):
                raise
    raise AssertionError("no seed in 20 passed the starting-check guard")


def first_world(options, seed=0):
    """The first seed from `seed` on that the starting-check guard accepts:
    boost terms can leave a narrow start, which the guard refuses as on the
    legacy path (sphere0_guard.raise_if_narrow)."""
    for attempt in range(seed, seed + 20):
        try:
            return make_world(options, seed=attempt)
        except OptionError as exc:
            if "at the start" not in str(exc):
                raise
    raise AssertionError("no seed in 20 passed the starting-check guard")


def check_of(plan, owner, kind, award=None):
    return next(c for c in plan["checks"] if c["owner"] == owner and c["kind"] == kind
                and (award is None or c["routes"][0]["award"] == award))


def refused(plan):
    try:
        content_plan.validate(plan)
    except OptionError:
        return True
    return False


def retail(name):
    return dict(origin="retail", display_name=name)


class TestOffKeepsTheWire(unittest.TestCase):
    def test_both_off_means_no_record_feature_rank_or_row(self):
        world = make_world(cap_options(boost="off"), seed=4)
        plan = world.ctr_content_plan
        self.assertNotIn("capability", plan)
        self.assertNotIn(content_capability.FEATURE, plan["required_features"])
        self.assertFalse(any("boost" in c for c in plan["checks"]))
        co = world.fill_slot_data()["ctr_options"]
        self.assertEqual((co["progressive_boost"], co["progressive_stats"]), (0, 0))
        self.assertFalse(any(i.name.startswith("Progressive") for i in world.multiworld.itempool
                             if i.name != "Progressive Starting Wumpa"))

    def test_packs_preserve_track_and_check_selection(self):
        # Compare the same seed before the start guard can reject a narrow opening.
        off = make_world(cap_options(boost="off"), seed=9, stop_before="generate_basic").ctr_content_plan
        on = make_world(cap_options(stats="shared_global", blue_fire=True), seed=9,
                        stop_before="generate_basic").ctr_content_plan
        self.assertEqual(on["tracks"], off["tracks"])
        # Opening repair can reorder modes when Sapphire is no longer free.
        for key in ("pads", "checks"):
            field = "id" if key == "pads" else "location"
            self.assertCountEqual([c[field] for c in on[key]], [c[field] for c in off[key]])


class TestRecordRowsAndEnvelope(unittest.TestCase):
    def rows(self, plan):
        names = {code: name for name, code in content_item_pool.ITEMS.items()}
        return {names[r["item"]]: r["base"] for r in plan["items"]["rows"] if names.get(r["item"], "").startswith(
            ("Progressive Boost", "Progressive Top", "Progressive Acc", "Progressive Turn"))}

    def test_shared_chains(self):
        world = first_world(cap_options(stats="shared_global", blue_fire=True, difficulty="hard"), seed=2)
        plan = world.ctr_content_plan
        self.assertEqual(plan["capability"], dict(boost_mode=1, boost_blue_fire=True, stats_mode=1,
                                                  logic_difficulty=2, shortcut_knowledge=0, relic_ranks=2))
        self.assertIn(content_capability.FEATURE, plan["required_features"])
        self.assertEqual(self.rows(plan), {"Progressive Boost": 3, "Progressive Top Speed": 4,
                                           "Progressive Acceleration": 4, "Progressive Turning": 4})
        co = world.fill_slot_data()["ctr_options"]
        self.assertEqual((co["progressive_boost"], co["progressive_stats"]), (1, 1))
        self.assertEqual((co["stat_source"], co["stat_owner"], co["stat_editing_allowed"]), (1, 1, False))
        # With timed tiers alone and no hard boxes, stats assist driving.
        pool = world.multiworld.itempool
        self.assertTrue(all(i.advancement for i in pool if i.name == "Progressive Boost"))
        self.assertTrue(any(i.name == "Progressive Turning" for i in pool))
        self.assertFalse(any(i.advancement for i in pool if i.name == "Progressive Turning"))
        self.assertTrue(content_plan.validate(plan))

    def test_per_racer_chains(self):
        counts = content_capability.item_counts(dict(boost_mode=2, boost_blue_fire=False, stats_mode=2))
        self.assertEqual(len(counts), 64)
        self.assertEqual(counts["Progressive Boost (Coco Bandicoot)"], 2)
        self.assertEqual(counts["Progressive Turning (Penta Penguin)"], 4)
        # 48 boosts and 192 stat copies outgrow this profile's checks: the
        # ledger refuses with its message, as for any pack.
        with self.assertRaisesRegex(OptionError, "free checks"):
            make_world(cap_options(boost="per_character", stats="per_character"), seed=3)
        plan = first_world(cap_options(boost="per_character", character_unlocks=True), seed=3).ctr_content_plan
        rows = self.rows(plan)
        self.assertEqual(len(rows), 16)
        self.assertEqual(rows["Progressive Boost (Coco Bandicoot)"], 2)

    def test_boost_only_and_stats_only(self):
        plan = first_world(cap_options(), seed=1).ctr_content_plan
        self.assertEqual(self.rows(plan), {"Progressive Boost": 2})
        plan = first_world(cap_options(boost="off", stats="shared_global", blue_fire=True), seed=1).ctr_content_plan
        self.assertEqual(plan["capability"]["boost_blue_fire"], False)
        self.assertEqual(set(self.rows(plan)), {"Progressive Top Speed", "Progressive Acceleration", "Progressive Turning"})
        self.assertTrue(any(c["kind"] == "relic" for c in plan["checks"]))
        self.assertFalse(any(c.get("stats") for c in plan["checks"] if c["kind"] == "relic"))
        self.assertFalse(any("boost" in c for c in plan["checks"]))


class TestRanks(unittest.TestCase):
    def need(self, track, kind, award="win", package=None, letters=None, **record):
        return content_capability.check_boost(track, kind, award, dict(RECORD, **record), package, letters)

    def test_retail_terms(self):
        has, cove, oxide, castle = (retail(n) for n in ("Hot Air Skyway", "Crash Cove", "Oxide Station", "Cortex Castle"))
        self.assertEqual(self.need(has, "trophy"), 2)
        self.assertEqual(self.need(castle, "trophy"), 2)
        self.assertEqual(self.need(cove, "trophy"), 1)
        self.assertEqual(self.need(cove, "trophy", logic_difficulty=2), 0)
        self.assertEqual(self.need(oxide, "trophy"), 2)
        self.assertEqual(self.need(oxide, "trophy", shortcut_knowledge=2), 0)
        # A CTR Challenge waits for the first boost; Oxide Station's T and R need USF.
        self.assertEqual(self.need(cove, "ctr", "win_letters", logic_difficulty=2), 1)
        self.assertEqual(self.need(oxide, "ctr", "win_letters", shortcut_knowledge=2), 2)
        self.assertEqual(self.need(oxide, "ctr", "win_letters", shortcut_knowledge=2, letters={"letter_c"}), 1)
        self.assertEqual(self.need(retail("Papu's Pyramid"), "letter", "letter_c", logic_difficulty=2), 1)
        self.assertEqual(self.need(retail("Papu's Pyramid"), "letter", "letter_r", logic_difficulty=2), 0)
        self.assertEqual(self.need(oxide, "letter", "letter_t", shortcut_knowledge=2), 2)
        self.assertEqual(self.need(has, "letter", "letter_c"), 2)

    def test_rungs(self):
        has, cove = retail("Hot Air Skyway"), retail("Crash Cove")
        self.assertEqual(self.need(has, "podium", "held_1st", logic_difficulty=2), 2)
        self.assertEqual(self.need(cove, "podium", "held_1st"), 1)
        self.assertEqual(self.need(cove, "podium", "held_1st", logic_difficulty=2), 0)
        self.assertEqual(self.need(has, "podium", "held_3rd"), 0)
        self.assertEqual(self.need(has, "podium", "finish_any"), 2)
        self.assertEqual(self.need(cove, "podium", "finish_podium"), 0)
        self.assertEqual(self.need(cove, "podium", "finish_podium", logic_difficulty=0), 1)

    def test_relic_tiers_and_perfect(self):
        cove, labs = retail("Crash Cove"), retail("N. Gin Labs")
        self.assertEqual(self.need(cove, "relic", "sapphire"), 0)
        self.assertEqual(self.need(cove, "relic", "gold"), 1)
        self.assertEqual(self.need(cove, "relic", "platinum"), 2)
        self.assertEqual(self.need(cove, "relic", "platinum", logic_difficulty=2), 1)
        self.assertEqual(self.need(labs, "relic", "platinum", logic_difficulty=2), 2)
        self.assertEqual(self.need(cove, "relic", "platinum", logic_difficulty=0, boost_blue_fire=True), 3)
        self.assertEqual(self.need(cove, "perfect", "perfect", logic_difficulty=2), 2)
        self.assertEqual(self.need(cove, "wumpa", "wumpa"), 0)

    def test_custom_tracks_follow_their_super_turbo_pads(self):
        track = dict(origin="custom", display_name="Loop")
        pads = dict(capabilities=dict(super_turbo_pads=True))
        none = dict(capabilities=dict(super_turbo_pads=False))
        unstated = dict(capabilities={})
        # Any super turbo pad: the Hot Air Skyway finish rule on every finish.
        for kind, award in (("trophy", "win"), ("relic", "sapphire"), ("ctr", "win_letters"),
                            ("podium", "finish_any"), ("letter", "letter_c")):
            self.assertEqual(self.need(track, kind, award, pads, logic_difficulty=2), 2, kind)
        self.assertEqual(self.need(track, "trophy", "win", unstated, logic_difficulty=2), 2)
        # None: only the generic terms.
        self.assertEqual(self.need(track, "trophy", "win", none), 1)
        self.assertEqual(self.need(track, "trophy", "win", none, logic_difficulty=2), 0)
        self.assertEqual(self.need(track, "relic", "sapphire", none), 0)
        self.assertEqual(self.need(track, "ctr", "win_letters", none, logic_difficulty=2), 1)
        self.assertEqual(self.need(track, "perfect", "perfect", none, logic_difficulty=2), 2)
        self.assertEqual(self.need(track, "podium", "held_1st", pads, logic_difficulty=2), 0)

    def test_per_track_rulings(self):
        # the project's per-track rulings (2026-10-18), by content id, decide before
        # the measured flag, whatever the package states.
        self.assertEqual({k: v for k, v in content_capability.USF_FINISH_RULINGS.items() if k[1] is None}, {
            ("arabian-heights-night", None, None): 2, ("cortex-vortex", None, None): 2,
            ("tv-world", None, None): 0, ("north-pole", None, None): 0, ("baby-t-park", None, None): 0})
        track = dict(origin="custom", display_name="Loop")
        for key, stated, want in (("arabian-heights-night", False, 2), ("cortex-vortex", None, 2),
                                  ("tv-world", True, 0), ("north-pole", True, 0), ("baby-t-park", True, 0)):
            caps = {} if stated is None else dict(super_turbo_pads=stated)
            package = dict(content_id=key, capabilities=caps)
            with self.subTest(key=key):
                self.assertEqual(content_capability.finish_boost(track, RECORD, package), want)
                self.assertEqual(self.need(track, "relic", "sapphire", package, logic_difficulty=2), want)
        # The bundled Cortex Vortex track keeps its confirmed USF finish.
        cortex = dict(origin="cortex_vortex", display_name="Cortex Vortex")
        self.assertEqual(self.need(cortex, "trophy", "win", logic_difficulty=2), 2)
        # A track with no ruling keeps the measured default: super pads
        # stated or unstated need USF, none stated take the generic terms.
        for caps, want in (({"super_turbo_pads": True}, 2), ({}, 2), ({"super_turbo_pads": False}, 0)):
            package = dict(content_id="arabian-heights-night-bplus", capabilities=caps)
            self.assertEqual(content_capability.finish_boost(track, RECORD, package), want)

    def test_rulings_file_shape_is_enforced(self):
        import json as _json
        raw = _json.loads(open(content_capability.__file__.replace("content_capability.py",
                                                                    "data/usf_finish_rulings.json")).read())
        self.assertEqual(raw["version"], 2)
        self.assertTrue(all("2026-" in row["ruling"] for row in raw["rulings"]))

    def rulings(self, rows):
        """The loader's verdict on a forged rulings file."""
        from unittest import mock
        import json as _json
        data = _json.dumps(dict(description="", version=2, rulings=rows)).encode()
        with mock.patch.object(content_capability.pkgutil, "get_data", return_value=data):
            return content_capability._load_rulings()

    def test_per_package_rulings(self):
        # A2-22: a row may name one revision and its LEV pin; it covers only
        # that exact package and wins over a row for every revision. A ruling
        # may also set the first boost.
        lev = "ab" * 32
        rows = [dict(content_id="loop", finish_rank=2, ruling="ruling 2026-11-05"),
                dict(content_id="loop", revision="1.0.2", lev_sha256=lev, finish_rank=0, ruling="ruling 2026-11-05"),
                dict(content_id="jumps", revision="1.0.0", lev_sha256=lev, finish_rank=1, ruling="ruling 2026-11-05")]
        table = self.rulings(rows)
        self.assertEqual(table, {("loop", None, None): 2, ("loop", "1.0.2", lev): 0, ("jumps", "1.0.0", lev): 1})
        track = dict(origin="custom", display_name="Loop")

        def package(key, revision, pin, pads=True):
            return dict(content_id=key, revision=revision, capabilities=dict(super_turbo_pads=pads),
                        files=[dict(role="lev", sha256=pin), dict(role="vrm", sha256="cd" * 32)])
        from unittest import mock
        with mock.patch.object(content_capability, "USF_FINISH_RULINGS", table):
            finish = lambda pkg: content_capability.finish_boost(track, RECORD, pkg)
            self.assertEqual(finish(package("loop", "1.0.2", lev)), 0)
            # Another revision, or the same revision with other bytes: the
            # row for every revision.
            self.assertEqual(finish(package("loop", "1.0.1", lev)), 2)
            self.assertEqual(finish(package("loop", "1.0.2", "ef" * 32)), 2)
            # A one-revision row alone: other revisions keep the measured default.
            self.assertEqual(finish(package("jumps", "1.0.0", lev, pads=False)), 1)
            self.assertEqual(finish(package("jumps", "1.0.1", lev, pads=False)), 0)
            self.assertEqual(finish(package("jumps", "1.0.1", lev)), 2)
            # The first-boost finish carries into every finish check, with no
            # weapon alternative, and lowers no other floor.
            jumps = package("jumps", "1.0.0", lev, pads=False)
            self.assertEqual(self.need(track, "trophy", "win", jumps, logic_difficulty=2), 1)
            self.assertEqual(self.need(track, "relic", "sapphire", jumps, logic_difficulty=2), 1)
            self.assertEqual(self.need(track, "perfect", "perfect", jumps, logic_difficulty=2), 2)
            self.assertIsNone(content_capability.weapon_arm(track, "trophy", "win",
                                                            dict(RECORD, logic_difficulty=0), jumps))
            # A lowered finish keeps the CTR Challenge, Perfect and difficulty floors.
            loop = package("loop", "1.0.2", lev)
            self.assertEqual(self.need(track, "ctr", "win_letters", loop, logic_difficulty=2), 1)
            self.assertEqual(self.need(track, "perfect", "perfect", loop, logic_difficulty=2), 2)
            self.assertEqual(self.need(track, "trophy", "win", loop, logic_difficulty=0), 1)

    def test_registry_revision_rulings(self):
        # Project rulings of 2026-11-05 07:19 CET (A2-27), one row per registry
        # revision and its LEV pin. A tester report is not certification.
        pins = {
            ("ancient-lake", "1.0.0"): ("7e5b776f312f500112061b3b95a1f371571fd7dfe7fbd1dc404e7b3d3a3a1e78", 0),
            ("ancient-lake", "1.0.1"): ("2fc45ad5edaf735426b99229cc561293d02badc6a578ef53f328ad3fc2f85360", 0),
            ("ancient-lake", "1.0.2"): ("c4497a621a97a8df1c763e0b6a2dc75cd9f3a57b217b0cefa6a938fc83ee6c70", 0),
            ("bowser-castle-1", "1.0.0"): ("0b59b54ac3d902d43ee7b798d45dd4979aa5859520460282d22fb6bc85dcbcd9", 0),
            ("drive-thru-danger", "1.0.0"): ("77706a3b5d46cdd75ffa05e4da316cf5dc400d6e17aad7ccdf0c3f5cd62eee79", 0),
            ("lights-out", "1.0.0"): ("5ebdb9f235ba0c07ba5c72b715c949afdd6062fcf3208f45a1c13936ffb529c6", 1),
            ("neon-paradise", "1.0.0"): ("665d19819c437ab9ab6cbccac7c0202979405f16e1af39e06d9ea1d3286be9d0", 0),
            ("neon-paradise", "1.1.0"): ("639434d84fe6de4ba88a31a1dd5a11291d640617ab25af9c7bfbd5d383b53d5d", 0),
            # Project ruling of 2026-11-20 07:55 CET (A6-33d2): in-game pass.
            ("sunset-vista", "1.2.0"): ("97fd76f06e3c57207560751728eb23dbf81980887e5f7e25f2296917578735b5", 0),
        }
        table = content_capability.USF_FINISH_RULINGS
        self.assertEqual({k: v for k, v in table.items() if len(k) == 3 and k[1] is not None},
                         {(c, r, lev): rank for (c, r), (lev, rank) in pins.items()})
        self.assertEqual({k[:3]: rank for k, rank in table.items() if len(k) == 4 and k[3] == 5}, {
            ("arabian-heights-day", "1.0.0",
             "a84dcf7132574b3b2cdd3d51ac4511cd68bbdd38e77ea31208be2029bbb72900"): 0,
            ("arabian-heights-night", "1.1.0",
             "8093b663855d3fd0096fd2980a85bc6efe334c0aff250e8a33eea11909e5c21c"): 0,
        })
        track = dict(origin="custom", display_name="Loop")
        for (key, revision), (lev, rank) in pins.items():
            def package(pin, rev=revision, pads=True):
                return dict(content_id=key, revision=rev, capabilities=dict(super_turbo_pads=pads),
                            files=[dict(role="lev", sha256=pin), dict(role="vrm", sha256="cd" * 32)])
            with self.subTest(key=key, revision=revision):
                self.assertEqual(content_capability.finish_boost(track, RECORD, package(lev)), rank)
                self.assertEqual(self.need(track, "trophy", "win", package(lev), logic_difficulty=2), rank)
                self.assertEqual(self.need(track, "relic", "sapphire", package(lev), logic_difficulty=2), rank)
                # Other bytes under the same revision: the measured default.
                self.assertEqual(content_capability.finish_boost(track, RECORD, package("ef" * 32)), 2)
                # The CTR Challenge's first boost and the Perfect's USF stay.
                self.assertEqual(self.need(track, "perfect", "perfect", package(lev), logic_difficulty=2), 2)
                self.assertEqual(self.need(track, "ctr", "win_letters", package(lev), logic_difficulty=2), 1)
        # Not ruled: Green Hill Raceway stays USF in every revision.
        self.assertFalse([k for k in table if k[0] == "green-hill-raceway"])
        # A revision no row names keeps the measured default.
        other = dict(content_id="ancient-lake", revision="LRG2Pancho", capabilities=dict(super_turbo_pads=True),
                     files=[dict(role="lev", sha256="256d1ed4597aacd081d2806130c28969681ce35df5a5ba53200545cbd1835eb8")])
        self.assertEqual(content_capability.finish_boost(track, RECORD, other), 2)

    def test_new_revision_can_inherit_a_finish_ruling_on_the_same_lev(self):
        from .. import track_rulings
        from .test_crate_exclusions import ancient
        from .test_content_item_boxes import box_options

        lev = track_rulings.REVIEWS["lights-out"][0][0]
        package = ancient(17, lev)
        package.update(content_id="lights-out", display_name="Lights Out", revision="9.0.0",
                       id="package/lights-out/9.0.0")
        package["capabilities"]["super_turbo_pads"] = False
        options = box_options(custom=[package], progressive_boost="shared_global", logic_difficulty="hard")
        world = make_world(options, seed=3, stop_before="pre_fill")
        plan = world.ctr_content_plan
        self.assertTrue(track_rulings.enabled(plan))
        self.assertEqual(plan["track_ruling_sources"]["packages"][0]["reviews"], [{"revision": "1.0.0", "lev_sha256": lev}])
        trophy = next(c for c in plan["checks"] if c["owner"] == "custom/lights-out/9.0.0" and c["kind"] == "trophy")
        self.assertEqual(trophy["boost"], 1)

    def test_malformed_rulings_are_refused(self):
        lev = "ab" * 32
        good = dict(content_id="loop", finish_rank=0, ruling="ruling 2026-11-05")
        for bad in (dict(good, finish_rank=3), dict(good, finish_rank=True), dict(good, ruling="undated"),
                    dict(good, revision="1.0.0"), dict(good, lev_sha256=lev),
                    dict(good, revision="1.0.0", lev_sha256=lev.upper()),
                    dict(good, revision="", lev_sha256=lev), dict(good, extra=1), dict(good, content_id=""),
                    dict(good, ruling=["2026-11-05"])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.rulings([bad])
        with self.assertRaises(ValueError):
            self.rulings([good, dict(good)])

    def test_boost_off_means_no_rank(self):
        self.assertEqual(self.need(retail("Hot Air Skyway"), "trophy", boost_mode=0, stats_mode=1), 0)


class TestPlanRanks(unittest.TestCase):
    def test_generated_ranks_match_the_table(self):
        for seed, (difficulty, pads) in enumerate((("easy", None), ("medium", False), ("hard", True))):
            world = first_world(cap_options(difficulty=difficulty, loop_pads=pads, relic_perfect_checks=True,
                                           wumpa_check="per_track"), seed=seed * 20)
            plan = world.ctr_content_plan
            with self.subTest(difficulty=difficulty):
                self.assertEqual(check_of(plan, "retail:7", "trophy").get("boost"), 2)  # Hot Air Skyway
                self.assertEqual(check_of(plan, "retail:3", "ctr").get("boost"), 1)     # Crash Cove
                self.assertEqual(check_of(plan, "retail:3", "perfect").get("boost"), 2)
                loop = check_of(plan, LOOP, "relic", "sapphire").get("boost", 0)
                self.assertEqual(loop, 2)
                self.assertNotIn("boost", check_of(plan, "retail:3", "wumpa"))

    def test_a_ranked_check_needs_the_boosts(self):
        # Keep both boosts in the pool before bootstrap can place either one.
        world = first_world_before_fill(cap_options(difficulty="hard"), seed=5)
        mw, plan = world.multiworld, world.ctr_content_plan
        trophy = check_of(plan, "retail:7", "trophy")
        location = mw.get_location(content_plan.LOCATION_BY_CODE[trophy["location"]], 1)
        state = CollectionState(mw)
        for item in mw.itempool:
            if item.name != "Progressive Boost":
                state.collect(item, True)
        self.assertFalse(location.can_reach(state))
        boosts = [i for i in mw.itempool if i.name == "Progressive Boost"]
        state.collect(boosts[0], True)
        self.assertFalse(location.can_reach(state))
        state.collect(boosts[1], True)
        self.assertTrue(location.can_reach(state))

    def test_a_locked_pad_binds_its_racer(self):
        world = first_world(cap_options(boost="per_character", difficulty="hard", character_unlocks=True,
                                       racer_locked_pads=27), seed=7)
        mw, plan = world.multiworld, world.ctr_content_plan
        pads = {p["id"]: p for p in plan["pads"]}
        check = next(c for c in plan["checks"] if c.get("boost") == 2
                     and pads[c["routes"][0]["own_pad_id"]]["racer_lock"] is not None)
        lock = pads[check["routes"][0]["own_pad_id"]]["racer_lock"]
        from .. import characters
        racer = characters.CHARACTER_ID_TO_NAME[lock]
        other = next(n for n in progressive_capability.ROSTER if n != racer)
        location = mw.get_location(content_plan.LOCATION_BY_CODE[check["location"]], 1)
        state = CollectionState(mw)
        for item in mw.itempool:
            if not item.name.startswith("Progressive Boost (") or item.name == f"Progressive Boost ({other})":
                state.collect(item, True)
        self.assertFalse(location.can_reach(state))
        for item in mw.itempool:
            if item.name == f"Progressive Boost ({racer})":
                state.collect(item, True)
        self.assertTrue(location.can_reach(state))


class TestEarlyBoost(unittest.TestCase):
    """Ruling 2026-10-18: with boost on and a narrow start (fewer than
    sphere0_guard.BOOST_NARROW_START_CHECKS checks reachable without boost),
    the starting racer's first Progressive Boost is a local early item."""

    def worlds(self, **extra):
        from .. import sphere0_guard
        out = []
        for seed in range(40):
            try:
                world = make_world(cap_options(**extra), seed=seed, stop_before="pre_fill")
            except OptionError:
                continue
            out.append((world, sphere0_guard.sphere0_breadth(world)))
        return out

    # The early items are what is tested, not the first boost a narrow start gets.
    @mock.patch.object(sphere0_guard, "NARROW_BOOST_CHECKS", 0)
    def test_narrow_boost_starts_mark_the_starting_racers_boost(self):
        from .. import sphere0_guard
        seen = {True: 0, False: 0}
        for boost in ("shared_global", "per_character"):
            for world, breadth in self.worlds(boost=boost, character_unlocks=True, racer_locked_pads=21):
                early = world.multiworld.local_early_items.get(1, {})
                name = sphere0_guard.starting_boost_item(world)
                narrow = breadth < sphere0_guard.BOOST_NARROW_START_CHECKS
                seen[narrow] += 1
                # A second boost rank can be the second early item (racer locks).
                second = 1 if getattr(world, "_ctr_early_second", None) == name else 0
                with self.subTest(boost=boost, breadth=breadth):
                    self.assertEqual(early.get(name, 0), 1 + second if narrow else 0)
                    self.assertEqual(getattr(world, "_ctr_early_boost", None), name if narrow else None)
                    self.assertFalse(world.multiworld.precollected_items[1])
                    if boost == "per_character":
                        self.assertEqual(name, f"Progressive Boost ({world.ctr_starting_character})")
        self.assertTrue(seen[True] and seen[False], seen)

    def test_boost_off_never_marks_a_boost(self):
        for world, _ in self.worlds(boost="off", stats="shared_global"):
            self.assertIsNone(getattr(world, "_ctr_early_boost", None))
            self.assertFalse(any(n.startswith("Progressive Boost")
                                 for n in world.multiworld.local_early_items.get(1, {})))

    # The early items are what is tested, not the first boost a narrow start gets.
    @mock.patch.object(sphere0_guard, "NARROW_BOOST_CHECKS", 0)
    def test_second_opener_only_with_racer_locks_and_a_narrow_start(self):
        """Second ruling 2026-10-18: with racer locks as well, a narrow boost
        start also marks the next widest opener early. Wide starts and seeds
        without racer locks mark nothing more."""
        from .. import sphere0_guard
        seen = 0
        for locks in (0, 21):
            for world, breadth in self.worlds(boost="per_character", character_unlocks=True,
                                              racer_locked_pads=locks):
                second = getattr(world, "_ctr_early_second", None)
                with self.subTest(locks=locks, breadth=breadth):
                    if locks and world.ctr_racer_locks and breadth < sphere0_guard.BOOST_NARROW_START_CHECKS:
                        self.assertIsNotNone(second)
                        seen += 1
                    else:
                        self.assertIsNone(second)
                    self.assertFalse(world.multiworld.precollected_items[1])
        self.assertTrue(seen)

    def test_seed_527_fills_with_the_second_early_item(self):
        """Seed 527 of the racer stress profile dead-ended with the early first
        boost alone (start of 2 checks, 19 locked pads). With independent
        Relic times seed 4 reproduces the two-rank opener on Polar."""
        import yaml
        from pathlib import Path
        from Fill import distribute_items_restrictive
        from .. import sphere0_guard
        path = Path(__file__).parent / "fixtures" / "content_plan_boost_racer_locks_527.yaml"
        options = yaml.safe_load(path.read_text())["Crash Team Racing"]
        options.setdefault("wumpa_shop_slots", 0)  # captured before row 5
        world = make_world(options, seed=4, stop_before="pre_fill")
        mw = world.multiworld
        self.assertEqual(sphere0_guard.sphere0_breadth(world), 4)
        self.assertEqual(len(world.ctr_racer_locks), 17)
        boost = "Progressive Boost (Polar)"
        self.assertEqual(mw.local_early_items[1], {boost: 2})
        self.assertEqual(world._ctr_early_second, boost)
        self.assertFalse(mw.precollected_items[1])
        # No win is open at the start, and the two marked copies are what
        # opens one: the first-win step keeps both marks, locks nothing, and
        # Archipelago's early pass seats both copies on the starting checks.
        start = sphere0_guard._early_spots(world)
        call_all(mw, "pre_fill")
        self.assertEqual(world._ctr_first_win_early, (boost, 2))
        self.assertEqual(mw.local_early_items[1], {boost: 2})
        self.assertIsNone(getattr(world, "_ctr_start_bootstrap", None))
        distribute_items_restrictive(mw)
        self.assertEqual(sum(loc.locked and loc.item.name == boost for loc in start), 2)
        self.assertTrue(mw.can_beat_game())



class TestStartBootstrap(unittest.TestCase):
    """0.3.0 review finding 1: pre_fill places openers in a narrow content-plan
    start until sphere0_guard.BOOTSTRAP_START_CHECKS checks are open, so the
    fill no longer dead-ends on the few starting checks. Nothing is
    precollected."""

    @staticmethod
    def fixture(name):
        import yaml
        from pathlib import Path
        path = Path(__file__).parent / "fixtures" / name
        options = yaml.safe_load(path.read_text())["Crash Team Racing"]
        # Captured before content plans took the Wumpa Shop (job J11), which
        # was forced off then.
        options.setdefault("wumpa_shop_slots", 0)
        return options

    def fills(self, world):
        from Fill import distribute_items_restrictive
        mw = world.multiworld
        self.assertFalse(mw.precollected_items[1])
        distribute_items_restrictive(mw)
        self.assertTrue(mw.can_beat_game())
        state = CollectionState(mw)
        state.sweep_for_advancements()
        self.assertTrue(all(loc.can_reach(state) for loc in mw.get_locations(1)))

    def test_ci_fuzz_505_seed_2601_fills(self):
        """Dead-ended before: two early Pura boosts filled a start of 2. Fuzz
        seed 2601 of this YAML, moved when relic checks came to follow the item
        counts and when pads came to draw a stage 1; the YAML drops its stat
        chains and letter items to fit. Since cup legs became routes of their
        tracks' rungs (row 10i), this YAML's start holds enough checks for one
        boost (none of seeds 0 to 119 seat two), so the test fills the
        one-boost bootstrap it still draws. Since trial tracks became cup legs
        (A3-9), the first bootstrap seed seats a Gold Relic, so the test takes
        the first that seats a boost."""
        from .. import sphere0_guard
        options = self.fixture("content_plan_bosses_fuzz505_2601.yaml")
        worlds = (make_world(copy.deepcopy(options), seed=seed) for seed in range(40))
        world = next(w for w in worlds if getattr(w, "_ctr_start_bootstrap", ())
                     and w._ctr_start_bootstrap[0][0].startswith("Progressive Boost"))
        placed = world._ctr_start_bootstrap
        self.assertTrue(placed[0][0].startswith("Progressive Boost"))
        self.assertEqual(world.multiworld.local_early_items[1], {})
        self.assertEqual(sphere0_guard.bootstrap_target(world), sphere0_guard.BOOTSTRAP_START_CHECKS)
        self.assertGreaterEqual(sphere0_guard.sphere0_breadth(world), sphere0_guard.BOOTSTRAP_START_CHECKS)
        self.fills(world)


    def test_two_copies_open_when_one_does_not(self):
        """Fuzz seed 4088: no single item opens a check, two Red CTR Tokens do.
        A drawn stage 1 no longer lands on this shape by seed."""
        from unittest import mock
        from .. import sphere0_guard

        class FakeState:
            def __init__(self, held=()):
                self.held = list(held)

            def copy(self):
                return FakeState(self.held)

            def collect(self, item, _prevent=True):
                self.held.append(item)

        def open_empty(_world, state):
            return [object()] * (2 + (3 if state.held.count("Red CTR Token") >= 2 else 0))

        pool = {"Red CTR Token": ["Red CTR Token"] * 4, "Key": ["Key"]}
        with mock.patch.object(sphere0_guard, "_open_empty", open_empty):
            self.assertEqual(sphere0_guard._next_openers(None, FakeState(), 2, pool), ["Red CTR Token"] * 2)

    def test_openers_must_fit_in_the_open_checks(self):
        """Codex review round 1: with two open checks, three copies of A open
        checks but do not fit; the pair B + C does and must be chosen."""
        from unittest import mock
        from .. import sphere0_guard

        class FakeState:
            def __init__(self, held=()):
                self.held = list(held)

            def copy(self):
                return FakeState(self.held)

            def collect(self, item, _prevent=True):
                self.held.append(item)

        def open_empty(_world, state):
            held = state.held
            opens = held.count("A") >= 3 or ("B" in held and "C" in held)
            return [object()] * (2 + (3 if opens else 0))

        pool = {"A": ["A"] * 4, "B": ["B"], "C": ["C"]}
        with mock.patch.object(sphere0_guard, "_open_empty", open_empty):
            self.assertEqual(sphere0_guard._next_openers(None, FakeState(), 2, pool), ["B", "C"])
            # With room for three, the single-item group is still preferred.
            self.assertEqual(sphere0_guard._next_openers(None, FakeState(), 3, pool), ["A"] * 3)

    def test_non_local_items_stay_out_of_the_start(self):
        options = self.fixture("content_plan_boost_pair_opener_4088.yaml")
        options["non_local_items"] = ["Red CTR Token", "Key"]
        world = make_world(options, seed=66)
        names = {name for name, _ in getattr(world, "_ctr_start_bootstrap", ())}
        self.assertFalse(names & {"Red CTR Token", "Key"})

    def test_placed_items_sit_in_starting_checks_of_the_slot(self):
        # A plan draws again when its opening does not fit, so look for a narrow start.
        worlds = (make_world(self.fixture("content_plan_bosses_fuzz505_2601.yaml"), seed=seed) for seed in range(5, 40))
        world = next(world for world in worlds if hasattr(world, "_ctr_start_bootstrap"))
        mw = world.multiworld
        state = CollectionState(mw)
        for name, location in world._ctr_start_bootstrap:
            loc = mw.get_location(location, 1)
            self.assertEqual(loc.item.name, name)
            self.assertTrue(loc.locked)
            self.assertTrue(loc.can_reach(state), location)
            state.sweep_for_advancements(locations=[loc])
            self.assertFalse(any(item is loc.item for item in mw.itempool))

    def test_the_bootstrap_leaves_room_for_the_early_weapon(self):
        # Review round 1: Itemsanity marks its weapon in early_items; the
        # bootstrap must not fill the start before AP's early pass seats it.
        from Fill import distribute_items_restrictive
        from worlds.AutoWorld import call_single
        from .test_content_bosses import varied
        options = varied(3)
        options["progressive_boost"] = "shared_global"  # room for the weapon items
        options["podium_placement_checks"] = True  # a start, now a Relic Race waits for the first race
        world = first_world_before_fill(options, 14)
        mw = world.multiworld
        weapon = next(iter(mw.early_items[1]))
        call_single(mw, "pre_fill", 1)
        distribute_items_restrictive(mw)
        location = next(loc for loc in mw.get_locations(1)
                        if loc.item is not None and loc.item.name == weapon)
        # Seated by the early pass: reachable with nothing collected.
        self.assertTrue(location.can_reach(CollectionState(mw)), location.name)

    def test_the_early_weapon_is_not_taken_by_the_bootstrap(self):
        # Review round 2: an item named in early_items stays out of the bootstrap
        # pool, and the early pass still seats it in the initial sphere.
        from Fill import distribute_items_restrictive
        from worlds.AutoWorld import call_single
        options = self.fixture("content_plan_boost_pair_opener_4088.yaml")
        options["itemsanity"] = True
        for seed in range(60, 80):
            try:
                world = make_world(options, seed=seed, stop_before="pre_fill")
            except OptionError as exc:  # the boost terms can leave a narrow start
                self.assertIn("at the start", str(exc))
                continue
            mw = world.multiworld
            weapons = set(mw.early_items.get(1, {}))
            if not weapons:
                continue
            call_single(mw, "pre_fill", 1)
            self.assertFalse(weapons & {n for n, _ in getattr(world, "_ctr_start_bootstrap", ())})
            kept = weapons & set(mw.early_items.get(1, {}))  # a start with no spare check lets it go
            distribute_items_restrictive(mw)
            for loc in mw.get_locations(1):
                if loc.item is not None and loc.item.name in kept:
                    self.assertTrue(loc.can_reach(CollectionState(mw)), (seed, loc.name))

    def test_a_marginal_wide_start_pays_for_its_key_support(self):
        from .. import sphere0_guard
        before = make_world(cap_options(boost="off", stats="off"), seed=29,
                            stop_before="pre_fill")
        mw = before.multiworld
        self.assertEqual(sphere0_guard.sphere0_breadth(before), 13)
        self.assertEqual(sphere0_guard.bootstrap_target(before), 12)
        call_all(mw, "pre_fill")
        placed = before._ctr_start_bootstrap
        self.assertEqual([name for name, _ in placed], ["Key", "Trophy"])
        # Actual placed rewards are reachable in order, without a free Key
        # or borrowing a future check to pay for the Trophy.
        state = CollectionState(mw)
        for _name, location_name in placed:
            location = mw.get_location(location_name, 1)
            self.assertTrue(location.can_reach(state), location_name)
            state.collect(location.item, True)
        self.assertEqual(state.count("Key", 1), 1)
        self.assertEqual(len(sphere0_guard._room(before, state)), 24)
        self.assertEqual(len(placed), 2)
        self.assertLess(13 - len(placed), 12)

    def test_a_wide_start_is_unchanged(self):
        from .. import sphere0_guard
        seen = 0
        for seed in range(12):
            try:
                # A marginal thirteen-check start can need a paid Key path:
                # two copies would leave eleven, below the twelve-check cut.
                # Boxes give this unchanged-start control ample spare checks.
                before = make_world(cap_options(boost="off", stats="shared_global", box_locations=True), seed=seed,
                                    stop_before="pre_fill")
            except OptionError:
                continue
            if sphere0_guard.sphere0_breadth(before) < sphere0_guard.bootstrap_target(before):
                continue
            self.assertGreaterEqual(sphere0_guard.sphere0_breadth(before), 30)
            seen += 1
            state = before.multiworld.random.getstate()
            pool = list(before.multiworld.itempool)
            call_all(before.multiworld, "pre_fill")
            self.assertIsNone(getattr(before, "_ctr_start_bootstrap", None))
            self.assertEqual(before.multiworld.itempool, pool)
            self.assertEqual(before.multiworld.random.getstate(), state)
        self.assertTrue(seen)

class TestForgedPlans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = first_world(cap_options(stats="shared_global", relic_perfect_checks=True), seed=7).ctr_content_plan

    def forged(self, change):
        plan = copy.deepcopy(self.plan)
        change(plan)
        return refused(plan)

    def test_unchanged_copy_is_accepted(self):
        self.assertFalse(self.forged(lambda p: None))

    def test_forgeries_refuse(self):
        boost_code = content_item_pool.ITEMS["Progressive Boost"]
        ranked = next(i for i, c in enumerate(self.plan["checks"]) if c.get("boost") == 2)
        free = next(i for i, c in enumerate(self.plan["checks"]) if "boost" not in c)

        def drop_record(p):
            p.pop("capability")
            p["required_features"].remove(content_capability.FEATURE)

        def row(p):
            return next(r for r in p["items"]["rows"] if r["item"] == boost_code)

        cases = {
            "rank lowered": lambda p: p["checks"][ranked].__setitem__("boost", 1),
            "rank dropped": lambda p: p["checks"][ranked].pop("boost"),
            "rank added": lambda p: p["checks"][free].__setitem__("boost", 1),
            "rank above the chain": lambda p: p["checks"][ranked].__setitem__("boost", 3),
            "rank as Boolean": lambda p: p["checks"][ranked].__setitem__("boost", True),
            "record dropped": drop_record,
            "feature dropped": lambda p: p["required_features"].remove(content_capability.FEATURE),
            "difficulty changed": lambda p: p["capability"].__setitem__("logic_difficulty", 2),
            "knowledge changed": lambda p: p["capability"].__setitem__("shortcut_knowledge", 2),
            "Blue Fire without its copy": lambda p: p["capability"].__setitem__("boost_blue_fire", True),
            "boost mode changed": lambda p: p["capability"].__setitem__("boost_mode", 2),
            "both modes off": lambda p: p["capability"].update(boost_mode=0, stats_mode=0),
            "unknown record field": lambda p: p["capability"].__setitem__("hit_character", 0),
            "record field missing": lambda p: p["capability"].pop("stats_mode"),
            "boost row with an extra copy": lambda p: row(p).update(base=3, remaining=3, receipt_cap=3,
                                                                    requirement_ceiling=3),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.assertTrue(self.forged(change), name)

    def test_envelope_must_match(self):
        wire = json.loads(json.dumps(first_world(cap_options(stats="shared_global"), seed=3).fill_slot_data()))
        for change in (dict(progressive_boost=0), dict(progressive_boost=2), dict(progressive_stats=0),
                       dict(stat_source=2, stat_editing_allowed=True), dict(stat_owner=2),
                       dict(stat_editing_allowed=True), dict(progressive_boost=True)):
            forged = copy.deepcopy(wire)
            forged["ctr_options"].update(change)
            with self.subTest(change=change), self.assertRaises(OptionError):
                make_world({}, seed=999, passthrough=forged)


class TestSuperTurboPadsDescriptor(unittest.TestCase):
    def test_flag_is_optional_and_boolean(self):
        d = copy.deepcopy(UNKNOWN)
        self.assertNotIn("super_turbo_pads", custom_packages.admit(d)["capabilities"])
        d["capabilities"]["super_turbo_pads"] = False
        self.assertIs(custom_packages.admit(d)["capabilities"]["super_turbo_pads"], False)
        for bad in (1, "yes", None):
            d["capabilities"]["super_turbo_pads"] = bad
            with self.subTest(bad=bad), self.assertRaises(custom_packages.PackageError):
                custom_packages.admit(d)


class TestTrackerAndFill(unittest.TestCase):
    def test_tracker_restores_the_options_and_plan(self):
        world = first_world(cap_options(boost="per_character", stats="shared_global", blue_fire=True,
                                       difficulty="easy", knowledge="hard", character_unlocks=True,
                                       racer_locked_pads=4), seed=11)
        wire = json.loads(json.dumps(world.fill_slot_data()))
        other = make_world({}, seed=999, passthrough=wire)
        self.assertEqual(other.ctr_content_plan, world.ctr_content_plan)
        self.assertEqual(other.fill_slot_data(), wire)
        o = other.options
        self.assertEqual((o.progressive_boost.value, o.progressive_boost_blue_fire.value, o.progressive_stats.value,
                          o.logic_difficulty.value, o.shortcut_knowledge.value), (2, 1, 1, 0, 2))
        self.assertTrue(all(i.advancement for i in other.multiworld.itempool if i.name.startswith("Progressive Boost (")))

    def test_seeds_fill_and_beat(self):
        from Fill import distribute_items_restrictive
        modes = ("shared_global", "per_character")
        filled = 0
        for seed in range(8):
            options = cap_options(boost=modes[seed % 2], stats=("off", "shared_global")[seed % 2 == 0 and seed % 4 == 0],
                                  difficulty=("easy", "medium", "hard")[seed % 3], blue_fire=seed % 3 == 1,
                                  character_unlocks=seed % 2 == 1, racer_locked_pads=(0, 4)[seed % 2],
                                  relic_perfect_checks=True, wumpa_check=("off", "per_track")[seed % 2])
            try:
                world = make_world(options, seed=seed)
            except OptionError as exc:
                # The starting-check guard may refuse a narrow start, as on the legacy path.
                self.assertIn("at the start", str(exc))
                continue
            mw = world.multiworld
            with self.subTest(seed=seed):
                distribute_items_restrictive(mw)
                self.assertTrue(mw.can_beat_game())
                self.assertTrue(mw.fulfills_accessibility())
                filled += 1
        self.assertGreaterEqual(filled, 6)


if __name__ == "__main__":
    unittest.main()
