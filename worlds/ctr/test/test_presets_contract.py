"""The presets are one shared set (2026-10-28 ruling). The client release
build takes them from its paired checkout and AP-Pie's YAML Builder reads the
same files from the matching packed apworld. This locks the contract AP-Pie
relies on: the index file, the preset names, one game block per YAML, and only
real option names in it. Whether each preset generates is test_solo_runtime."""
import json
import os
import unittest

import yaml

from ..Options import ctrAPOptions

PRESETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "solo", "presets")
GAME = "Crash Team Racing"


class PresetsContractTest(unittest.TestCase):
    def index(self):
        with open(os.path.join(PRESETS, "presets.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_index_lists_the_presets_in_order(self):
        index = self.index()
        self.assertEqual(index["schema"], 1)
        self.assertEqual([(p["id"], p["label"]) for p in index["presets"]],
                         [("quick", "Quick"), ("standard", "Standard"), ("full_adventure", "Full Adventure"),
                          ("relic_mix", "Relic Mix"), ("cupsanity", "Cupsanity"),
                          ("custom_chaos", "Custom Chaos"), ("trophy_hunt", "Trophy Hunt"),
                          ("chaos_adventure", "Chaos Adventure")])
        self.assertEqual([p["category"] for p in index["presets"]],
                         ["Core"] * 3 + ["Special"] * 3 + ["Expert"] * 2)
        for preset in index["presets"]:
            for key in ("summary", "requirements", "detail", "length", "difficulty"):
                self.assertTrue(preset[key].strip())
            self.assertLessEqual(len(preset["detail"]), 90)

    def test_every_preset_file_is_one_ctr_game_block_of_real_options(self):
        known = set(ctrAPOptions.type_hints)
        for preset in self.index()["presets"]:
            with self.subTest(preset=preset["id"]):
                with open(os.path.join(PRESETS, preset["file"]), encoding="utf-8") as handle:
                    doc = yaml.safe_load(handle)
                self.assertEqual(doc["game"], GAME)
                self.assertEqual(set(doc) - {"name", "game", GAME}, set())
                # accessibility and the other core options are Archipelago's own
                unknown = set(doc[GAME]) - known - {"accessibility", "progression_balancing"}
                self.assertEqual(unknown, set())
                self.assertEqual(doc[GAME]["death_link"], "off")

    def test_each_preset_id_names_its_own_file(self):
        # Swapping two files in the index would pass every other check.
        for p in self.index()["presets"]:
            self.assertEqual(p["file"], p["id"] + ".yaml")

    def test_core_race_modes_and_upgrades(self):
        for name, mode, upgrades in (("quick", "trophy_ctr_combined", "off"),
                                     ("standard", "classic", "shared_global"),
                                     ("full_adventure", "classic", "per_character")):
            with open(os.path.join(PRESETS, name + ".yaml"), encoding="utf-8") as handle:
                opts = yaml.safe_load(handle)[GAME]
            self.assertEqual(opts["adventure_structure"], mode)
            for key in ("progressive_boost", "progressive_powerslide", "progressive_stats"):
                self.assertEqual(opts.get(key, "off"), upgrades, (name, key))

    def test_relic_mix_starts_with_cycling_time_crates(self):
        with open(os.path.join(PRESETS, "relic_mix.yaml"), encoding="utf-8") as handle:
            opts = yaml.safe_load(handle)[GAME]
        self.assertEqual(opts["track_modes"], {"default": ["relic"]})
        self.assertTrue(opts["relic_box_cycling"])
        self.assertEqual(opts["progressive_time_crates"], 3)
        self.assertEqual(opts["relic_box_preset"], "risky")
        self.assertEqual(opts["relic_box_cycle_behavior"], "staggered")
        self.assertEqual(opts["relic_box_cycle_interval"], "2")
        self.assertEqual(opts["relic_time_checks"], dict(sapphire=True, gold=True, platinum=True))
        self.assertTrue(opts["relic_perfect_checks"])
        self.assertEqual(opts["logic_difficulty"], "easy")
        self.assertEqual(opts["oxide_final_challenge_unlock"], "total_relics")
        self.assertEqual(opts["oxide_final_challenge_relic_count"], 18)
        self.assertFalse(opts.get("custom_tracks"))
        self.assertEqual(len(opts["warp_pad_rules"]), 5)
        self.assertTrue(all(rule == {"item": "free", "count": 0} for rule in opts["warp_pad_rules"].values()))

    def test_every_file_in_the_folder_is_indexed(self):
        listed = {p["file"] for p in self.index()["presets"]} | {"presets.json"}
        self.assertEqual(set(os.listdir(PRESETS)), listed)


if __name__ == "__main__":
    unittest.main()
