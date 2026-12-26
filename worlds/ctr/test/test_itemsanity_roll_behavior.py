"""Itemsanity roll preferences must not change checks, items or placement logic."""
import copy
import unittest

from Options import OptionError

from .test_content_plan import make_world
from .test_global_checks import global_options

KEY = "itemsanity_roll_behavior"


class TestItemsanityRollBehavior(unittest.TestCase):
    def test_default_and_restore(self):
        default = make_world(global_options()).fill_slot_data()
        self.assertNotIn(KEY, default["ctr_options"])
        restored = make_world({KEY: "priority"}, seed=999, passthrough=copy.deepcopy(default))
        self.assertEqual(restored.options.itemsanity_roll_behavior.value, 0)
        for option, number in (("classic", 0), ("weighted", 1), ("priority", 2)):
            with self.subTest(option=option):
                wire = make_world(global_options(**{KEY: option})).fill_slot_data()
                self.assertEqual(wire["ctr_options"].get(KEY, 0), number)
                restored = make_world({}, seed=999, passthrough=copy.deepcopy(wire))
                self.assertEqual(restored.options.itemsanity_roll_behavior.value, number)
                self.assertEqual(restored.fill_slot_data()["ctr_options"].get(KEY, 0), number)
                wire["ctr_options"].pop(KEY, None)
                self.assertEqual(wire, default)

    def test_off_does_not_change_room(self):
        wire = make_world(global_options(items=False, **{KEY: "priority"})).fill_slot_data()
        self.assertNotIn(KEY, wire["ctr_options"])
        wire["ctr_options"][KEY] = 2
        with self.assertRaisesRegex(OptionError, KEY):
            make_world({}, passthrough=wire)

    def test_invalid_slot_values(self):
        wire = make_world(global_options()).fill_slot_data()
        for value in (False, True, 1.0, -1, 3, "priority", None):
            with self.subTest(value=value), self.assertRaisesRegex(OptionError, KEY):
                bad = copy.deepcopy(wire)
                bad["ctr_options"][KEY] = value
                make_world({}, passthrough=bad)
