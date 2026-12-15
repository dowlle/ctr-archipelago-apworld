"""Offline YAML aliases must not change room semantics or historical parsing."""
import copy
import unittest
from unittest.mock import patch

from Options import OptionError
from .. import custom_packages
from ..Options import CustomTracks
from ..tools.solo import ctr_solo
from .test_content_plan import make_world


class TestCatalogue(unittest.TestCase):
    def test_all_defaults_and_editions_admit(self):
        defaults, editions = custom_packages._catalogue()
        self.assertTrue(defaults)
        for key, alias in defaults.items():
            with self.subTest(key=key):
                self.assertEqual(editions[alias]["content_id"], key)
                self.assertEqual(CustomTracks.from_any([key]).value, [editions[alias]])
        for alias, descriptor in editions.items():
            with self.subTest(alias=alias):
                self.assertTrue(alias.startswith(descriptor["content_id"] + "@"))
                self.assertEqual(CustomTracks.from_any([alias]).value, [descriptor])
                custom_packages.admit_all([descriptor])
        custom_packages.admit_all(list(defaults), yaml_input=True)

    def test_mixed_and_split_edition(self):
        full = CustomTracks.from_any("country-speedway, baby-t-park").value
        self.assertEqual(full[0]["relic_revision"], "1.3.1")
        self.assertEqual(len(full[0]["relic_files"]), 2)
        self.assertEqual(CustomTracks.from_any([full[0], "baby-t-park"]).value, full)
        self.assertEqual(CustomTracks.from_any(["country-speedway@1.3.0", full[1]]).value, full)
        full[0]["files"].clear()
        self.assertEqual(len(CustomTracks.from_any(["country-speedway"]).value[0]["files"]), 2)

    def test_invalid_key_and_historical_boundary(self):
        for bad in ["missing", "country-speedway@1.3.1", "../something"]:
            with self.assertRaisesRegex(OptionError, r"custom_tracks\[1\].*Export YAML"):
                CustomTracks.from_any(["baby-t-park", bad])
        with self.assertRaisesRegex(OptionError, "132"):
            CustomTracks.from_any(["baby-t-park"] * 133)
        with self.assertRaises(custom_packages.PackageError):
            custom_packages.admit_all(["country-speedway"], historical=True)

    def test_fixed_seed(self):
        keys = ["country-speedway", "toasty-terrace", "baby-t-park"]
        pins = CustomTracks.from_any(keys).value
        def generate(entries):
            return make_world(dict(custom_tracks=entries, required_entries=keys), seed=391)
        with patch("socket.socket.connect", side_effect=AssertionError("network access")):
            short, long = generate(keys), generate(pins)
        self.assertEqual(short.ctr_content_plan, long.ctr_content_plan)
        self.assertEqual(short.fill_slot_data(), long.fill_slot_data())
        self.assertEqual([loc.name for loc in short.multiworld.get_locations()],
                         [loc.name for loc in long.multiworld.get_locations()])

    def test_solo_before_preview(self):
        existing = CustomTracks.from_any(["baby-t-park"]).value[0]
        existing["track_key"] = existing.pop("content_id")
        doc = {"game": ctr_solo.GAME, "name": "AppieCTR",
               ctr_solo.GAME: {"custom_tracks": ["country-speedway", copy.deepcopy(existing)]}}
        with patch.object(ctr_solo, "_world_module", side_effect=AssertionError("no loaded world")):
            section = ctr_solo._player_document(doc, "player.yaml")[ctr_solo.GAME]
        ctr_solo._expand_track_keys(section, "player.yaml")
        self.assertEqual(section["custom_tracks"][0]["relic_revision"], "1.3.1")
        self.assertEqual(section["custom_tracks"][1], existing)
        section["custom_tracks"] = ["no-such-key"]
        with self.assertRaises(ctr_solo.SoloError):
            ctr_solo._expand_track_keys(section, "player.yaml")
