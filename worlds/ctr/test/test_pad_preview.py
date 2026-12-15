"""Verify the offline preview against generated content plans."""
import copy
import json
import random
import unittest

from .. import content_plan
from ..tools.solo.pad_preview import preview_pad_budget
from .test_content_plan import make_world
from .test_pad_budget import FOUR, counts


class TestPadPreview(unittest.TestCase):
    def preview(self, **values):
        source = copy.deepcopy(values)
        state = random.getstate()
        result = preview_pad_budget(values)
        self.assertEqual(source, values)
        self.assertEqual(state, random.getstate())
        self.assertEqual(json.loads(json.dumps(result)), result)
        return result

    def test_actual_generation(self):
        for options, expected in [
            ({}, (5, 4)),
            (dict(cup_count=27), (24, 3)),
            (dict(cup_count=27, cortex_vortex_track="own_pad"), (23, 3)),
            (dict(cup_count=27, required_entries=FOUR), (23, 4)),
            (dict(crystal_arenas=FOUR[:2], crystal_challenge_count=7), (5, 2)),
        ]:
            with self.subTest(options=options):
                result = self.preview(**options)
                self.assertTrue(result["ok"], result)
                actual = make_world(dict(options, accessibility="full"), seed=2).ctr_content_plan
                self.assertEqual(counts(actual), expected)
                self.assertEqual(result["allocated"], dict(zip(("cups", "crystals"), expected)))
                self.assertEqual(result["weighted"], options.get("cup_count") == 27)
                self.assertEqual(sum(result["guaranteed_tracks"].values()) + sum(expected)
                                 + result["remaining_track_slots"], 27)

    def test_mixed_guarantees_and_aliases(self):
        result = self.preview(custom_tracks=["baby-t-park"], cortex_vortex_track="own_pad",
                              required_entries=["Crash Cove", "Baby T Park", "baby-t-park", "Rocky Road"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["guaranteed_tracks"], dict(retail=1, custom=1, cortex_vortex=1))
        self.assertEqual(result["guaranteed_arenas"], 1)
        self.assertEqual(result["remaining_track_slots"], 15)
        self.assertEqual(result["optional_track_pool"], 17)

    def test_cap_then_weight(self):
        result = self.preview(cup_count=27, crystal_challenge_count=7, crystal_arenas=FOUR,
                              cortex_vortex_track="own_pad")
        self.assertEqual(result["requested"], dict(cups=27, crystals=7))
        self.assertEqual(result["allocated"], dict(cups=23, crystals=3))
        self.assertEqual(len(result["adjustments"]), 2)

    def test_unavailable_guarantees(self):
        for options, text in [
            (dict(required_entries=["Skull Rock"], crystal_challenge_count=0), "crystal_challenge_count"),
            (dict(required_entries=["Rocky Road"], crystal_arenas=[]), "Rocky Road"),
            (dict(required_entries=["Cortex Vortex"]), "own_pad"),
            (dict(required_entries=["Crash Cove"] * 2), "more than once"),
            (dict(required_entries=["Crash Cove"] * 28), "28 entries"),
            (dict(required_entries=list(content_plan.RETAIL.values()) + FOUR, gems_required_goal=5,
                  cortex_vortex_track="own_pad"), "cannot hold"),
            (dict(cup_count=28), "cup_count"),
            (dict(cup_count="random"), "Resolve"),
            (dict(cup_count={"5": 100}), "Resolve"),
        ]:
            with self.subTest(options=options):
                result = self.preview(**options)
                self.assertFalse(result["ok"], result)
                self.assertIn(text, result["error"])
                self.assertNotIn("allocated", result)

    def test_available_slots_are_not_promised_tracks(self):
        result = self.preview(retail_tracks=["Crash Cove"], cortex_vortex_track="in_pool")
        self.assertEqual(result["optional_track_pool"], 2)
        self.assertEqual(result["remaining_track_slots"], 18)
        self.assertEqual(result["guaranteed_tracks"]["cortex_vortex"], 0)

    def test_27_distinct_guarantees_plus_cortex(self):
        keys = ["acropolis", "ancient-lake", "arabian-heights-day", "arabian-heights-night",
                "baby-t-park", "coco-park-2025", "country-speedway", "cubic-circuit", "garden-speedway"]
        result = self.preview(custom_tracks=keys, required_entries=list(content_plan.RETAIL.values()) + keys,
                              cortex_vortex_track="own_pad", cup_count=0, crystal_challenge_count=0)
        self.assertFalse(result["ok"], result)
        self.assertIn("28 required track pads", result["error"])
