import copy
import json
import unittest
from unittest.mock import patch

from .. import content_plan, sanity
from .test_content_plan import make_world
from .test_green_hill_raceway import TRACK as GREEN_HILL, green_options, state_at


HOT_AIR_SKYWAY = "retail:7"


def room_options(**extra):
    options = green_options(item_box_count=0, **extra)
    options["content_pool"]["required_entries"] = [GREEN_HILL, HOT_AIR_SKYWAY]
    return options


def version_six_room():
    # Generate with the catalog as it was before the Hot Air Skyway correction.
    old_needs = {"wumpa_crate": {"4": {"needs": "usf", "reviewed": False}}}
    with patch.dict(sanity.CATALOG[HOT_AIR_SKYWAY], needs=old_needs):
        return make_world(room_options(), seed=3, stop_before="pre_fill").fill_slot_data()


def crate_ranks(plan):
    return {check["display_name"]: check.get("boost", 0)
            for check in plan["checks"] if check["owner"] == HOT_AIR_SKYWAY
            and check["kind"] in ("weapon_crate", "wumpa_crate")}


class TestHotAirSkywayCrates(unittest.TestCase):
    def test_rooms_keep_their_own_rules_on_restore(self):
        old_wire = json.loads(json.dumps(version_six_room()))
        new_world = make_world(room_options(), seed=3, stop_before="pre_fill")
        new_wire = json.loads(json.dumps(new_world.fill_slot_data()))
        old_plan, new_plan = (wire["content_plan"] for wire in (old_wire, new_wire))
        self.assertEqual(old_plan["sanity"]["rules_version"], 6)
        self.assertEqual(new_plan["sanity"]["rules_version"], 7)
        self.assertEqual(old_plan["sanity"]["tracks"], new_plan["sanity"]["tracks"])
        old_ranks = {f"Hot Air Skyway: Weapon Crate {n}": 0 for n in range(1, 25)}
        old_ranks.update({f"Hot Air Skyway: Wumpa Crate {n}": 0 for n in range(1, 4)})
        new_ranks = dict(old_ranks)
        new_ranks.update({f"Hot Air Skyway: Weapon Crate {n}": 2 for n in range(5, 17)})
        new_ranks["Hot Air Skyway: Wumpa Crate 2"] = 2

        for wire, expected in ((old_wire, old_ranks), (new_wire, new_ranks)):
            plan = wire["content_plan"]
            self.assertTrue(content_plan.validate(plan))
            self.assertEqual(crate_ranks(plan), expected)
            restored = make_world({}, passthrough=copy.deepcopy(wire), stop_before="pre_fill")
            self.assertEqual(restored.ctr_content_plan, plan)
            for rank in range(3):
                state = state_at(restored, rank)
                for name, required_rank in expected.items():
                    with self.subTest(version=plan["sanity"]["rules_version"], rank=rank, crate=name):
                        self.assertEqual(restored.multiworld.get_location(name, 1).can_reach(state),
                                         rank >= required_rank)

    def test_progressive_boost_off_keeps_crates_unranked(self):
        plan = make_world(room_options(progressive_boost="off"), seed=3,
                          stop_before="pre_fill").ctr_content_plan
        self.assertEqual(plan["sanity"]["rules_version"], 7)
        self.assertEqual(len(crate_ranks(plan)), 27)
        self.assertEqual(set(crate_ranks(plan).values()), {0})
