"""Only the opening crate contacts on the reviewed race file lose the USF floor."""
import copy
import unittest

from .. import custom_packages, sanity
from .test_content_plan import make_world, profile_options


class TestSunkenSprint(unittest.TestCase):
    def generate(self, **options):
        args = profile_options()
        args["content_pool"]["tracks"]["custom"] = [custom_packages.expand_track_key("sunken-sprint", "test")]
        args["content_pool"]["required_entries"] = ["custom/sunken-sprint/1.0.0"]
        args.update(itemboxsanity=50, wumpasanity="crates", progressive_boost="shared_global", item_box_count=15)
        args.update(options)
        return make_world(args, seed=3, stop_before="pre_fill")

    def test_contacts_and_restore(self):
        w = self.generate()
        wire = w.fill_slot_data()
        p = wire["content_plan"]
        self.assertEqual(p["sanity"]["rules_version"], 9)
        crates = {c["display_name"].split(": ")[1]: c.get("boost", 0) for c in p["checks"]
                  if c["display_name"].startswith("Sunken Sprint: ") and c["kind"] in sanity.KINDS}
        self.assertEqual(len(crates), 28)
        free = {"Weapon Crate 1", "Weapon Crate 17", "Weapon Crate 18", "Weapon Crate 19", "Wumpa Crate 1"}
        free.update({"Weapon Crate 21", "Weapon Crate 22"})
        self.assertEqual(crates, {name: 0 if name in free else 2 for name in crates})
        restored = make_world({}, passthrough=wire, stop_before="pre_fill")
        self.assertEqual(restored.ctr_content_plan, p)

        for version, pin in [(7, sanity.SUNKEN_SPRINT_LEV), (8, "a" * 64)]:
            record = copy.deepcopy(p["sanity"])
            record["rules_version"] = version
            row = next(r for r in record["tracks"] if r["lev_sha256"] == sanity.SUNKEN_SPRINT_LEV)
            row["lev_sha256"] = pin
            packages = {pkg["id"]: copy.deepcopy(pkg) for pkg in p["packages"]}
            for pkg in packages.values():
                for file in pkg["files"]:
                    if file["sha256"] == sanity.SUNKEN_SPRINT_LEV:
                        file["sha256"] = pin
            checks = sanity.checks(record, p["tracks"], p["entries"], p["pads"], p["encounters"],
                                   p["capability"], packages)
            ranks = [c.get("boost", 0) for c in checks if c["owner"] == row["track_id"]]
            self.assertEqual(ranks, [2] * 28)

    def test_version_only_for_affected_rooms(self):
        for opts in (dict(progressive_boost="off"), dict(itemboxsanity=0, wumpasanity="off")):
            plan = self.generate(**opts).ctr_content_plan
            self.assertLess((plan.get("sanity") or {}).get("rules_version", 0), 8)
        self.assertEqual(self.generate(itemboxsanity=0).ctr_content_plan["sanity"]["rules_version"], 8)
        self.assertEqual(self.generate(wumpasanity="off").ctr_content_plan["sanity"]["rules_version"], 9)
