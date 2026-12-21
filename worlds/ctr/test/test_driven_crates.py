"""Only verified race-file ordinals can cross an inherited pickup bound."""
import copy
import unittest

from Options import OptionError
from .. import content_plan, custom_packages, sanity, track_rulings
from .test_content_plan import make_world, profile_options


class TestDrivenCrates(unittest.TestCase):
    def generate(self, **options):
        args = profile_options()
        pkg = custom_packages.expand_track_key("snowy-valley", "test")
        args["content_pool"]["tracks"]["custom"] = [pkg]
        args["content_pool"]["required_entries"] = ["custom/snowy-valley/1.1.0"]
        args.update(itemboxsanity=50, wumpasanity="crates", progressive_boost="shared_global", item_box_count=15)
        args.update(options)
        return make_world(args, seed=3, stop_before="pre_fill").fill_slot_data()

    def test_selected_ordinals_only(self):
        for opts in ({}, {"progressive_boost": "off"}, {"item_box_count": 0}, {"itemboxsanity": 2}):
            wire = self.generate(**opts)
            plan = wire["content_plan"]
            self.assertEqual(plan["sanity"]["rules_version"], 9)
            row = next(r for r in plan["sanity"]["tracks"] if "snowy-valley" in r["track_id"])
            self.assertEqual(row["wumpa_crate"], [1, 2, 4])
            self.assertEqual(len(row["weapon_crate"]), opts.get("itemboxsanity", 6))
            self.assertTrue(set(row["weapon_crate"]) <= {2, 3, 6, 10, 14, 19})
            self.assertEqual(row["counts"][:2], [20, 4])
            self.assertTrue(content_plan.validate(plan))
            self.assertEqual(make_world({}, passthrough=wire, stop_before="pre_fill").ctr_content_plan, plan)
            forged = copy.deepcopy(plan)
            next(r for r in forged["sanity"]["tracks"] if "snowy-valley" in r["track_id"])["wumpa_crate"][2] = 3
            with self.assertRaises(OptionError):
                content_plan.validate(forged)

    def test_version_and_hash(self):
        for pin, record in sanity.DRIVEN_CRATES.items():
            self.assertEqual(len(bytes.fromhex(pin)), 32)
            for family, budget in zip(sanity.KINDS, sanity.BUDGETS):
                numbers = record.get(family, [])
                self.assertEqual(numbers, sorted(set(numbers)))
                self.assertTrue(all(1 <= n <= budget for n in numbers))
                self.assertFalse(sanity.driven_ordinals(pin, family, {"rules_version": 8}))
                self.assertFalse(sanity.driven_ordinals("aa" * 32, family, {"rules_version": 9}))

    def test_summary_excludes_reviewed_ordinals(self):
        @track_rulings.validation
        def gaps(plan):
            return [(family, first, last) for pkg, family, first, last in
                    track_rulings.omitted_pickups(plan, enabled_only=False) if "snowy-valley" in pkg]

        plan = self.generate()["content_plan"]
        self.assertIn(("Wumpa Crate", 3, 3), gaps(plan))
        omitted = {n for family, start, end in gaps(plan) if family == "Weapon Crate"
                   for n in range(start, end + 1)}
        self.assertEqual(omitted, set(range(1, 21)) - {2, 3, 6, 10, 14, 19})
