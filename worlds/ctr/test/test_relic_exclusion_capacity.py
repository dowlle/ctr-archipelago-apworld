"""Time crate penalties that shut progression out of every timed Relic check can
leave more excluded checks than filler.

Relic Mix is the bundled preset with the least filler: 132 checks, 54 of them
timed, and one filler slot kept for the Oxide goal check. At a -10 weight of 30 a
track-balanced mix cannot average a gain (relic_ranks.adverse), at 29 it can.
Before the inherited-weight rule both weights generated.
"""
import random
import unittest
from unittest import mock

from Options import OptionError

from .. import content_item_pool, content_plan
from .test_content_plan import make_world
from .test_preset_relic_gates import preset_options

SEED = 10725
CHECKS, TIMED, PLATINUM, GOAL = 132, 54, 18, 1
SURFACE = set(content_item_pool.SURFACE_NAMES)


def pool(trophies):
    """The default pool without CTR Tokens, which leaves room for the filler."""
    return dict(base=dict(trophies=trophies, tokens=dict.fromkeys(content_item_pool.COLOURS, 0)))


class RelicExclusionCapacity(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())

    def world(self, penalty, **extra):
        random.seed(SEED)
        options = preset_options("relic_mix", relic_box_preset="track_balanced",
                                 relic_box_weights={-10: penalty}, **extra)
        # The first draw decides the capacity. Redraws only look for a better layout.
        with mock.patch.object(content_plan, "OPENING_REDRAWS", 0):
            return make_world(options, seed=SEED, stop_before="create_regions")

    def ledger(self, world):
        plan = world.ctr_content_plan
        self.assertEqual(world.ctr_requested_exclusions, set())  # the player excluded nothing
        self.assertEqual(len(plan["checks"]), CHECKS)
        self.assertEqual(sum(check["kind"] == "relic" for check in plan["checks"]), TIMED)
        return (len(world.ctr_bonus_relics), plan["items"]["filler_count"],
                SURFACE <= {row.name for row in world.ctr_content_items.rows})

    def refused(self, penalty, excluded, filler, **extra):
        with self.assertRaisesRegex(OptionError, rf"\b{excluded} checks of this seed.*\b{filler} filler slots") as raised:
            self.world(penalty, **extra)
        self.assertIn("relic_box_weights", str(raised.exception))
        self.assertNotIn("exclude_locations", str(raised.exception))

    def test_one_weight_point_refuses_the_bundled_relic_mix(self):
        self.assertEqual(self.ledger(self.world(29)), (PLATINUM, 28, True))
        # The reserve gives up the five surface items first. 28 + 5 is still short of 54 + 1.
        self.refused(30, TIMED, 33)

    def test_the_last_filler_slot_decides(self):
        fits = self.world(30, item_pool=pool(14))
        self.assertEqual(self.ledger(fits), (TIMED, TIMED + GOAL, False))
        self.refused(30, TIMED, TIMED, item_pool=pool(15))
        # The same pool one point lower keeps its filler and the surface items.
        self.assertEqual(self.ledger(self.world(29, item_pool=pool(15))), (PLATINUM, 49, True))


if __name__ == "__main__":
    unittest.main()
