import unittest

from .. import relic_ranks, relic_boxes
from .test_capability_packs import first_world, cap_options, check_of, LOOP, retail, RECORD
from .. import content_capability
from ..content_plan import LOCATION_BY_CODE


class RelicTrial(unittest.TestCase):
    def test_boost_and_legacy(self):
        cove = retail("Crash Cove")
        for difficulty in range(3):
            old = dict(RECORD, logic_difficulty=difficulty)
            new = dict(old, relic_ranks=1)
            need = content_capability.check_boost
            self.assertEqual(need(cove, "relic", "sapphire", old), 0)
            for award, regular, custom in (("sapphire", (1,1,0), (2,2,1)),
                                           ("gold", (2,1,1), (2,2,2)),
                                           ("platinum", (2,2,2), (2,2,2))):
                self.assertEqual(need(cove, "relic", award, new), regular[difficulty])
                self.assertEqual(relic_ranks.boost(True, award, difficulty), custom[difficulty])
                self.assertEqual(need(cove, "relic", award, dict(new, boost_mode=0)), 0)
            self.assertEqual(need(retail("Oxide Station"), "relic", "gold",
                                  dict(new, shortcut_knowledge=2)), 2)
        self.assertEqual(need(cove, "relic", "platinum",
                              dict(new, logic_difficulty=0, boost_blue_fire=True)), 3)

    def test_stat_boundaries(self):
        from ..logic_terms import StatCap
        from ..progressive_capability import STAT_CHAINS
        from BaseClasses import CollectionState
        w = first_world(cap_options(stats="shared_global", boost="off"))
        for award, ranks in (("sapphire", (1,1,0)), ("gold", (2,2,1)),
                             ("platinum", (3,3,2)), ("perfect", (1,1,2))):
            gate = StatCap(w, 0, None, relic_ranks.PROFILES[award]).compile()
            for missing in (None, 0, 1, 2):
                state = CollectionState(w.multiworld)
                for i, count in enumerate(ranks):
                    for _ in range(count - (i == missing)):
                        state.add_item(STAT_CHAINS[i], 1)
                self.assertEqual(gate(state), missing is None or ranks[missing] == 0)

    def test_bonus(self):
        for difficulty in range(3):
            for custom in (False, True):
                for award in ("sapphire", "gold", "platinum"):
                    self.assertEqual(relic_ranks.bonus(custom, award, difficulty, False),
                                     (custom and difficulty < 2 and award != "sapphire")
                                     or (difficulty == 0 and award == "platinum"))
                    self.assertTrue(relic_ranks.bonus(custom, award, difficulty, True))
        self.assertFalse(relic_ranks.bonus(True, "perfect", 0, True))

    def test_weights(self):
        for preset, weights in relic_boxes.PRESETS.items():
            if weights:
                self.assertEqual(relic_ranks.adverse([weights.get(i, 0) for i in relic_boxes.VALUES]),
                                 preset == "chaos")
        self.assertFalse(relic_ranks.adverse([-1] * 21))
        self.assertTrue(relic_ranks.adverse([1] + [0] * 20))

    def test_custom(self):
        w = first_world(cap_options(stats="shared_global", loop_pads=False, relic_perfect_checks=True))
        plan = w.ctr_content_plan
        for tier in ("sapphire", "gold"):
            c = check_of(plan, LOOP, "relic", tier)
            self.assertEqual(c["boost"], 2)
            self.assertNotIn("stats", c)
            self.assertEqual(LOCATION_BY_CODE[c["location"]] in w.options.exclude_locations.value, tier == "gold")
        self.assertTrue(check_of(plan, LOOP, "perfect")["stats"])

    def test_timed_stat_removal_preserves_perfect_and_existing_rooms(self):
        from .. import content_plan
        from Options import OptionError
        for difficulty in ("easy", "medium", "hard"):
            w = first_world(cap_options(stats="shared_global", difficulty=difficulty, loop_pads=False,
                                        relic_perfect_checks=True, relic_time_checks={"platinum": True}))
            plan = w.ctr_content_plan
            self.assertEqual(plan["capability"]["relic_ranks"], 2)
            self.assertIn("relic_ranks_v2", plan["required_features"])
            self.assertNotIn("relic_ranks_v1", plan["required_features"])
            for c in plan["checks"]:
                if c["kind"] == "relic":
                    self.assertNotIn("stats", c)
                elif c["kind"] == "perfect":
                    self.assertIs(c.get("stats"), True)
            self.assertEqual(check_of(plan, LOOP, "relic", "platinum")["boost"], 2)
            self.assertTrue(check_of(plan, LOOP, "perfect")["stats"])
        for v in (1, 2):
            record = dict(RECORD, stats_mode=1, relic_ranks=v)
            content_capability.check_settings(record)
            checks = content_plan.track_checks(retail("Crash Cove") | {"id": "retail:0", "modes": ["relic"]},
                                               "entry/retail:0", "pad:0", ["relic"], capability=record)
            self.assertTrue(checks)
            self.assertTrue(all(bool(c.get("stats")) == (v == 1) for c in checks))
        with self.assertRaises(OptionError):
            content_capability.check_settings(dict(RECORD, relic_ranks=3))
