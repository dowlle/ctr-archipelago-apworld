"""The host's Chaos mode permission and the three weighted effects are independent."""
import copy
import unittest

from BaseClasses import ItemClassification
from Options import OptionError

from .. import content_plan
from ..traps import DEFAULT_TRAP_WEIGHTS, TRAP_WEIGHT_KEYS
from .test_content_plan import make_world
from .test_item_packs import pack_options


class TestExpandedChaos(unittest.TestCase):
    def test_tracker_preserves_room_37_trap_agreement(self):
        room = make_world({}, seed=120).fill_slot_data()
        self.assertEqual(len(room["trap_identities"]["items"]), 32)
        old = copy.deepcopy(room)
        for key in ("35010268", "35010269", "35010270"):
            del old["trap_identities"]["items"][key]
        self.assertEqual(make_world({}, passthrough=old).fill_slot_data(), old)
        self.assertEqual(make_world({}, passthrough=room).fill_slot_data(), room)

    def test_only_host_opt_in_emits_permission(self):
        baseline = make_world({}, seed=120).fill_slot_data()
        self.assertEqual(make_world({"allow_chaos": False}, seed=120).fill_slot_data(), baseline)
        self.assertNotIn("allow_chaos", baseline["content_plan"])
        self.assertNotIn("allow_chaos_v1", baseline["content_plan"]["required_features"])
        wire = make_world({"allow_chaos": True}, seed=120).fill_slot_data()
        plan = wire["content_plan"]
        self.assertIs(plan["allow_chaos"], True)
        self.assertIn("allow_chaos_v1", plan["required_features"])
        self.assertEqual(make_world({}, seed=121, passthrough=wire).fill_slot_data(), wire)
        for bad in (False, 1, None, "true"):
            with self.subTest(bad=bad), self.assertRaises(OptionError):
                content_plan.validate(dict(plan, allow_chaos=bad))
        missing = copy.deepcopy(plan)
        missing["required_features"].remove("allow_chaos_v1")
        with self.assertRaises(OptionError):
            content_plan.validate(missing)

    def test_traps_require_a_positive_weight_but_no_mode_permission(self):
        for key, name, code in (("classic_gta", "Classic GTA", 35010268),
                                ("wrong_kart_game", "Wrong Kart Game", 35010269),
                                ("tilt_panic", "Tilt Panic", 35010270)):
            with self.subTest(key=key):
                self.assertEqual(DEFAULT_TRAP_WEIGHTS[key], 0)
                options = pack_options(trap_fill_percentage=100,
                                       trap_weights={k: int(k == key) for k in TRAP_WEIGHT_KEYS})
                world = make_world(options, seed=122)
                traps = {(i.name, i.code) for i in world.multiworld.itempool
                         if i.player == world.player and i.classification == ItemClassification.trap}
                self.assertEqual(traps, {(name, code)})
                wire = world.fill_slot_data()
                self.assertNotIn("allow_chaos", wire["content_plan"])
                self.assertEqual(wire["trap_identities"]["items"][str(code)], key)
