"""Skin Unlocks: the list, its items, the room data, the refusals and the tracker restore."""
import copy
import json
import unittest

from BaseClasses import ItemClassification
from Options import OptionError

from .. import content_plan, skins
from ..custom_track_presentation import item_aliases
from .test_content_plan import make_world
from .test_custom_racers import room

TUX, GOLD = dict(id="author:tuxedo-crash", name="Tuxedo Crash"), dict(id="gold", name="Gold Pura")
FIRST, SECOND = "Skin: Custom Skin 1", "Skin: Custom Skin 2"


def placed(mw, name):
    return [loc.item for loc in mw.get_filled_locations() if loc.item.name == name]


class TestSkins(unittest.TestCase):
    def test_off_writes_nothing(self):
        plan = room({}).worlds[1].ctr_content_plan
        self.assertNotIn("skins", plan)
        self.assertNotIn(skins.FEATURE, plan["required_features"])

    def test_items_and_room(self):
        mw = room(dict(skin_unlocks=[TUX, GOLD], custom_racers=["velo"], spoiler_items=True))
        world = mw.worlds[1]
        wire = json.loads(json.dumps(world.fill_slot_data()))
        plan = wire["content_plan"]
        self.assertEqual(plan["skins"], [TUX, GOLD])
        self.assertEqual(plan["required_features"][-1], skins.FEATURE)
        for name, code in ((FIRST, 35195000), (SECOND, 35195001)):
            item, = placed(mw, name)
            self.assertEqual((item.code, item.classification), (code, ItemClassification.filler))
        self.assertFalse(placed(mw, "Skin: Custom Skin 3"))
        aliases = item_aliases(world)
        self.assertEqual((aliases[35195000], aliases[35195001]), ("Skin: Tuxedo Crash", "Skin: Gold Pura"))
        restored = make_world({}, seed=999, passthrough=wire)
        self.assertEqual(json.loads(json.dumps(restored.fill_slot_data())), wire)
        self.assertEqual(restored.options.skin_unlocks.value, [TUX, GOLD])

    def test_only_the_filler_changes(self):
        """The skins take filler places and nothing else moves."""
        counts = []
        for options in ({}, dict(skin_unlocks=[TUX, GOLD])):
            plan = room(options).worlds[1].ctr_content_plan
            rows = {row["item"]: row for row in plan["items"]["rows"] if not skins.is_item(row["item"])}
            counts.append((rows, plan["checks"], plan["items"]["filler_count"] + plan["items"]["trap_count"]))
        self.assertEqual(counts[0][:2], counts[1][:2])
        self.assertEqual(counts[0][2] - counts[1][2], 2)

    def test_refusals(self):
        long = "x" * 256
        for rows, text in (([dict(id="a")], "exactly an id and a name"), ([dict(TUX, base="Polar")], "exactly an id and a name"),
                           (["tux"], "exactly an id and a name"), ([dict(TUX, name=" ")], "name must be text"),
                           ([dict(TUX, id=long)], "id must be text of 1 to 255"), ([dict(TUX, name="a\nb")], "name must be text"),
                           ([TUX, dict(TUX, name="Other")], "same id"), ([TUX, dict(TUX, id="other")], "same name"),
                           ([dict(TUX, id="ctr-ap:emperor-velo-xvii")], "is a racer"), ([dict(TUX, id="polar")], "is a racer"),
                           ([dict(id=f"s{n}", name=f"S{n}") for n in range(65)], "at most 64")):
            with self.subTest(text), self.assertRaisesRegex(OptionError, "skin_unlocks: .*" + text):
                make_world(dict(skin_unlocks=rows, custom_racers=["velo"]), stop_before="set_rules")

    def test_too_many_for_the_seed(self):
        many = [dict(id=f"s{n}", name=f"S{n}") for n in range(64)]
        small = dict(skin_unlocks=many, wumpa_shop_slots=0)
        with self.assertRaisesRegex(OptionError, "skin_unlocks lists 64 skins"):
            make_world(small, stop_before="set_rules")

    def test_older_name_choices_leave_them_out(self):
        for rows in ([], [TUX]):
            with self.subTest(rows):
                hints = room(dict(start_hints=["Filler"], skin_unlocks=rows)).worlds[1].options.start_hints.value
                self.assertEqual({name for name in hints if name.startswith("Skin: ")}, {FIRST} if rows else set())

    def test_validate_refuses_other_records(self):
        good = room(dict(skin_unlocks=[TUX, GOLD])).worlds[1].ctr_content_plan
        for rows in ([TUX], [TUX, TUX], []):
            changed = copy.deepcopy(good)
            changed["skins"] = rows
            with self.subTest(rows), self.assertRaises(OptionError):
                content_plan.validate(changed)


if __name__ == "__main__":
    unittest.main()
