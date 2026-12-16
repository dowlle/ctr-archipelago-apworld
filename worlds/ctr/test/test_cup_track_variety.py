"""Ordinary cup variety (#813) is optional and cannot narrow the feasible pad budget."""
import unittest

from .. import content_bosses, content_cups, content_plan, cup_checks
from .test_author_cups import _custom, _retail, _spec, _World
from .test_content_plan import make_world
from .test_content_plan_row2 import cups_of, plan_options, tracker


class TestCupTrackVariety(unittest.TestCase):
    def test_seeded_default_and_wire(self):
        opts = plan_options(dict(count=4))
        default = make_world(opts).ctr_content_plan
        self.assertEqual(default, make_world(dict(opts, cup_track_variety="unrestricted")).ctr_content_plan)
        opts["cup_track_variety"] = "prefer_unique"
        world = make_world(opts)
        plan = world.ctr_content_plan
        self.assertEqual(len({leg["track_id"] for cup in cups_of(plan) for leg in cup["legs"]}), 16)
        self.assertTrue(content_plan.validate(plan))
        self.assertEqual(plan, make_world(opts).ctr_content_plan)
        self.assertEqual(plan, tracker(world).ctr_content_plan)

    def test_pool_exhaustion_and_custom_limit(self):
        for seed in range(10):
            for cap in range(5):
                for within in (True, False):
                    spec = dict(_spec(cap, within), prefer_unique=True)
                    other = [_retail(i) for i in range(12 - 3 * cap)]
                    custom = [_custom(i, str(i)) for i in range(12)]
                    cups = content_cups.draw_cups(_World(seed), 5, other, custom, spec, False)
                    self.assertEqual(len({t["id"] for cup in cups[:3] for t in cup["legs"]}), 12)
                    for cup in cups:
                        self.assertLessEqual(sum(t["origin"] != "retail" for t in cup["legs"]), cap)
                        if not within:
                            self.assertEqual(len({t["id"] for t in cup["legs"]}), 4)

    def test_repeats_allowed_when_only_one_track(self):
        spec = dict(_spec(0, True), prefer_unique=True)
        cups = content_cups.draw_cups(_World(0), 27, [_retail(0)], [], spec, False)
        self.assertEqual([cup["legs"] for cup in cups], [[_retail(0)] * 4] * 27)

    def test_fixed_gems_and_author_tracks_take_priority(self):
        other = [_retail(i) for i in range(18)]
        custom = [_custom(1, "a")]
        fixed = [other[:4] for _ in range(5)]
        spec = dict(_spec(1), prefer_unique=True)
        world = _World(3)
        index = cup_checks.CUP_NAMES.index("Boxic Cup")
        # Pick an author name without tying the test to a specific RNG sequence.
        from unittest.mock import patch
        with patch.object(cup_checks, "CUP_DRAW_INDICES", (index,)):
            cups = content_cups.draw_cups(world, 6, other, custom, spec, False, fixed,
                                          authors={custom[0]["id"]: {"boxic"}})
        self.assertEqual([c["legs"] for c in cups[:5]], [other[:4]] * 5)
        self.assertIn(custom[0], cups[-1]["legs"])
        self.assertFalse(any(t in other[:4] for t in cups[-1]["legs"]))

    def test_boss_cups_remain_separate(self):
        world = make_world(dict(cup_count=4, cup_track_variety="prefer_unique", boss_cups=4))
        bosses = [e for e in world.ctr_content_plan["entries"] if e["kind"] == content_bosses.CUP_KIND]
        self.assertEqual(len(bosses), 4)
        for cup in bosses:
            self.assertEqual(len({leg["track_id"] for leg in cup["legs"]}), 4)
