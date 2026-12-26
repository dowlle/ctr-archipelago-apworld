"""Reveal Pickups: the option, its item, the room data, the refusals and the tracker restore."""
import copy
import json
import unittest

from Options import OptionError

from .. import content_plan, notices
from .test_content_plan import make_world
from .test_custom_racers import room

ITEM, PACK, FEATURE = "AP Pickup Colours", "ap_pickup_colours", "reveal_pickups_v1"
#: Each check family alone, then none.
PICKUPS = (dict(itemboxsanity=2), dict(wumpasanity="crates"), dict(wumpasanity="fruit"), dict(lettersanity=1), dict(lettersanity=2),
           dict(itemboxsanity=2, wumpasanity="both", lettersanity=2))
NOTHING = (dict(), dict(lettersanity=3), dict(box_locations=True, crystalsanity=True))


def copies(mw):
    return [loc.item.name for loc in mw.get_filled_locations()].count(ITEM)


class TestRevealPickups(unittest.TestCase):
    def test_every_family_and_setting(self):
        for options in PICKUPS + NOTHING:
            for when in ("never", "always", "after_unlock"):
                with self.subTest(when=when, **options):
                    mw = room(dict(options, reveal_pickups=when))
                    wire = json.loads(json.dumps(mw.worlds[1].fill_slot_data()))
                    plan = wire["content_plan"]
                    shown = when if options in PICKUPS else "never"
                    self.assertEqual(plan.get("reveal_pickups"), None if shown == "never" else shown)
                    self.assertEqual(plan["required_features"][-1] == FEATURE, shown != "never")
                    self.assertEqual(plan.get("item_packs", {}).get(PACK, False), shown == "after_unlock")
                    self.assertEqual(copies(mw), int(shown == "after_unlock"))
                    self.assertFalse(wire["ctr_options"]["spoiler_items"])
                    self.assertEqual("Reveal Pickups" in "\n".join(notices.summary_lines(mw.worlds[1])), when != shown)
                    restored = make_world({}, seed=999, passthrough=wire)
                    self.assertEqual(json.loads(json.dumps(restored.fill_slot_data())), wire)
                    self.assertEqual(restored.options.reveal_pickups.current_key, shown)

    def test_beside_the_other_reveal_items(self):
        for other in (dict(spoiler_items=True), dict(reveal_pad_rewards="never", reveal_box_colors="after_unlock")):
            with self.subTest(other):
                options = dict(other, box_locations=True, itemboxsanity=2)
                plain = room(options).worlds[1].ctr_content_plan
                plan = room(dict(options, reveal_pickups="after_unlock")).worlds[1].ctr_content_plan
                self.assertEqual(plan["item_packs"], {**plain["item_packs"], PACK: True})
                self.assertEqual(plan.get("reveal"), plain.get("reveal"))

    def test_older_name_choices_leave_the_item_out(self):
        """Groups and random rolls in a YAML know the item only in a room that has it."""
        for when in ("never", "after_unlock"):
            with self.subTest(when):
                base = dict(wumpasanity="crates", reveal_pickups=when)
                hints = room(dict(base, start_hints=["Everything"])).worlds[1].options.start_hints.value
                self.assertEqual(ITEM in hints, when == "after_unlock")
                link = [dict(name="L", item_pool=["Everything"], replacement_item="Wumpa Fruit", link_replacement=None)]
                mw = room(*[dict(base, item_links=link)] * 2)
                self.assertEqual(ITEM in next(iter(mw.groups.values()))["item_pool"], when == "after_unlock")

    def test_validate_refuses_other_records(self):
        options = dict(wumpasanity="crates", reveal_pickups="after_unlock")
        good = room(options).worlds[1].ctr_content_plan
        for value in ("always", "never", "sometimes", None):
            changed = copy.deepcopy(good)
            changed.pop("reveal_pickups") if value is None else changed.update(reveal_pickups=value)
            with self.subTest(value), self.assertRaises(OptionError):
                content_plan.validate(changed)
        changed = copy.deepcopy(room({}).worlds[1].ctr_content_plan)
        changed.update(reveal_pickups="always", required_features=changed["required_features"] + [FEATURE])
        with self.assertRaisesRegex(OptionError, "needs a crate"):
            content_plan.validate(changed)


if __name__ == "__main__":
    unittest.main()
