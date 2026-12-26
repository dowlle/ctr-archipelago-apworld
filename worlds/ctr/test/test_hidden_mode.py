"""Hidden Mode and the separate reveal settings for pads and boxes: options, room
data, hint text, refusals and the tracker restore."""
import copy
import itertools
import json
import unittest

from Options import OptionError

from .. import content_plan, content_requirements, hidden_mode, notices
from .test_content_plan import make_world
from .test_custom_racers import room

SHOWN = ("always", "after_unlock", "never")
HIDDEN = dict(hidden_mode=True)
PREVIEW, COLOURS = "warp_pad_preview", "ap_box_colours"


def plan_of(mw):
    return mw.worlds[1].ctr_content_plan


def wire_of(mw):
    return json.loads(json.dumps(mw.worlds[1].fill_slot_data()))


def pad_contents(plan):
    """{physical: the original-game pad of its content, or None} per occupied pad."""
    entries = {e["id"]: e for e in plan["entries"]}
    out = {}
    for pad in plan["pads"]:
        entry = entries.get(pad["entry_id"])
        if pad["kind"] != "normal" or entry is None:
            continue
        if entry["kind"] == "crystal":
            home = entry["arena_id"] if entry["arena_id"] in content_requirements.PHYSICAL_KIND else None
        elif entry["kind"] == "cup":
            colour = entry["id"].removeprefix("entry/gem_cup:")
            home = 100 + int(colour) if colour != entry["id"] else None
        else:
            track = entry["track_id"].removeprefix("retail:")
            home = int(track) if track != entry["track_id"] else None
        out[content_plan.pad_physical(pad)] = home
    return out


def cup_pads(plan):
    entries = {e["id"]: e["kind"] for e in plan["entries"]}
    return [content_plan.pad_physical(p) for p in plan["pads"]
            if p["kind"] == "normal" and entries.get(p["entry_id"]) == "cup"]


class TestReveal(unittest.TestCase):
    def test_every_combination(self):
        """What the contract says about the old and new options together."""
        for spoiler, colours, pads, boxes, checks in itertools.product(
                (False, True), (True, False), SHOWN, SHOWN, (True, False)):
            options = dict(spoiler_items=spoiler, color_boxes_by_item=colours, reveal_pad_rewards=pads,
                           reveal_box_colors=boxes, box_locations=checks)
            with self.subTest(**options):
                if spoiler and "never" in (pads, boxes):
                    with self.assertRaisesRegex(OptionError, "spoiler_items.*reveal_(pad_rewards|box_colors): never"):
                        make_world(options, stop_before="set_rules")
                    continue
                if not colours and boxes == "after_unlock":
                    with self.assertRaisesRegex(OptionError, "color_boxes_by_item.*reveal_box_colors"):
                        make_world(options, stop_before="set_rules")
                    continue
                want_pads = "after_unlock" if spoiler and pads == "always" else pads
                want_boxes = ("never" if not checks or not colours else
                              "after_unlock" if spoiler and boxes == "always" else boxes)
                world = make_world(options)
                wire = json.loads(json.dumps(world.fill_slot_data()))
                plan, co = wire["content_plan"], wire["ctr_options"]
                old = (want_pads != "never" and (not checks or want_boxes == "never" or want_boxes == want_pads))
                self.assertEqual(plan.get("reveal"), None if old else dict(pads=want_pads, boxes=want_boxes))
                self.assertEqual("reveal_v1" in plan["required_features"], not old)
                packs = plan.get("item_packs", {})
                self.assertEqual((PREVIEW in packs, COLOURS in packs),
                                 (want_pads == "after_unlock", want_boxes == "after_unlock"))
                pool = [item.name for item in world.multiworld.itempool]
                pool += [loc.item.name for loc in world.multiworld.get_filled_locations()]
                self.assertEqual(("Warp Pad Preview" in pool, "AP Box Colours" in pool),
                                 (want_pads == "after_unlock", want_boxes == "after_unlock"))
                self.assertEqual(co["spoiler_items"], "after_unlock" in (want_pads, want_boxes))
                self.assertEqual(co.get("color_boxes_by_item"), want_boxes != "never" if checks else None)
                restored = make_world({}, seed=999, passthrough=wire)
                self.assertEqual(json.loads(json.dumps(restored.fill_slot_data())), wire)

    def test_old_options_write_the_old_room(self):
        pairs = ((dict(spoiler_items=True), dict(reveal_pad_rewards="after_unlock", reveal_box_colors="after_unlock")),
                 (dict(color_boxes_by_item=False), dict(reveal_box_colors="never")))
        for old, new in pairs:
            with self.subTest(old):
                a = wire_of(room(dict(old, box_locations=True)))
                b = wire_of(room(dict(new, box_locations=True)))
                self.assertEqual(a, b)

    def test_validate_refuses_what_the_older_options_say(self):
        plan = plan_of(room(dict(reveal_pad_rewards="never", box_locations=True)))
        for record in (dict(pads="always", boxes="always"), dict(pads="after_unlock", boxes="after_unlock"),
                       dict(pads="after_unlock", boxes="never"), dict(pads="sometimes", boxes="always")):
            changed = copy.deepcopy(plan)
            changed["reveal"] = record
            with self.subTest(record), self.assertRaises(OptionError):
                content_plan.validate(changed)


class TestHiddenMode(unittest.TestCase):
    def test_off_writes_nothing(self):
        plan = plan_of(room(dict(boss_opponent_shuffle=True)))
        self.assertNotIn("hidden", plan)
        self.assertNotIn(hidden_mode.FEATURE, plan["required_features"])

    def test_only_the_record_and_hints_change(self):
        plain, secret = room({}, seed=8), room(HIDDEN, seed=8)
        a, b = wire_of(plain), wire_of(secret)
        self.assertEqual(b["content_plan"]["required_features"].pop(), hidden_mode.FEATURE)
        del b["content_plan"]["hidden"]
        self.assertEqual(a, b)
        self.assertEqual(plain.random.random(), secret.random.random())

    def test_every_pad_of_a_shuffled_group(self):
        for placement in ("shuffle", "shuffle_within_kind"):
            with self.subTest(placement):
                plan = plan_of(room(dict(HIDDEN, pad_placement=placement)))
                self.assertEqual(plan["hidden"]["pads"], sorted(pad_contents(plan)))
                self.assertEqual(plan["hidden"]["legs"], sorted(cup_pads(plan)))
                self.assertEqual(plan["hidden"]["garages"], [])

    def test_vanilla_lists_only_what_left_home(self):
        options = dict(HIDDEN, pad_placement="vanilla", retail_tracks=[
            name for name in content_plan.RETAIL.values() if name not in ("Crash Cove", "Roo's Tubes")],
            custom_tracks=["inferno-island"], required_entries=["inferno-island"])
        moved = 0
        for seed in range(5, 15):
            with self.subTest(seed=seed):
                plan = plan_of(room(options, seed=seed))
                homes = pad_contents(plan)
                away = sorted(physical for physical, home in homes.items() if home != physical)
                # Both ways: no pad with its original content listed, none with other content left out.
                self.assertEqual(plan["hidden"]["pads"], away)
                self.assertLess(len(away), len(homes))
                moved += len(away)
        self.assertGreater(moved, 0)

    def test_nothing_shuffled(self):
        options = dict(HIDDEN, pad_placement="vanilla", cup_tracks="off", crystal_challenge_count=0)
        mw = room(options)
        self.assertIn("Hidden Mode", "\n".join(notices.summary_lines(mw.worlds[1])))
        self.assertNotIn("hidden", plan_of(mw))
        self.assertNotIn(hidden_mode.FEATURE, plan_of(mw)["required_features"])

    def test_original_cup_tracks_are_not_secret(self):
        plan = plan_of(room(dict(HIDDEN, cup_tracks="off", cup_count=7)))
        drawn = sorted(content_plan.pad_physical(p) for p in plan["pads"]
                       if str(p["entry_id"]).startswith("entry/cup:"))
        self.assertEqual(len(drawn), 2)
        self.assertEqual(plan["hidden"]["legs"], drawn)

    def test_pinned_tracks_are_not_secret(self):
        plan = plan_of(room(dict(HIDDEN, warp_pad_tracks={"Crash Cove": "Tiger Temple", "Coco Park": "Coco Park"})))
        self.assertEqual(plan["hidden"]["pads"], sorted(set(pad_contents(plan)) - {3, 14}))

    def test_garages_and_boss_cups(self):
        all_four = [0, 1, 2, 3]
        for options, garages, cups in (
                (dict(boss_track_shuffle=True), all_four, 0),
                (dict(boss_opponent_shuffle=True), all_four, 0),
                (dict(boss_track_shuffle=True, boss_cups=1), all_four, 1),
                (dict(boss_cups=2), [], 2),
                (dict(boss_track_shuffle=True, boss_cups=4), [], 4),
                (dict(boss_opponent_shuffle=True, boss_cups=4), all_four, 4),
                (dict(boss_garages=False, oxide_goal="disabled", gems_required_goal=3, boss_track_shuffle=True), [], 0)):
            with self.subTest(options):
                plan = plan_of(room(dict(HIDDEN, pad_placement="vanilla", cup_tracks="off", **options)))
                record = plan.get("hidden", dict(garages=[], legs=[]))
                self.assertEqual(record["garages"], garages)
                held = [200 + g for g in plan.get("bosses", {}).get("cups", ())]
                self.assertEqual((record["legs"], len(held)), (held, cups))

    def test_hint_text_leaves_the_places_out(self):
        options = dict(warp_pad_tracks={"Crash Cove": "Tiger Temple"})
        plain, secret = room(options, seed=8), room(dict(options, **HIDDEN), seed=8)
        a, b = {}, {}
        plain.worlds[1].extend_hint_information(a)
        secret.worlds[1].extend_hint_information(b)
        pinned = "the Crash Cove pad"
        self.assertGreater(len(set(a[1].values())), 1)
        self.assertEqual(set(b[1].values()), {pinned})
        self.assertEqual(b[1], {code: text for code, text in a[1].items() if text == pinned})

    def test_tracker_restore(self):
        for options in (dict(boss_opponent_shuffle=True, boss_cups=1), dict(pad_placement="shuffle_within_kind"),
                        dict(reveal_pad_rewards="never", box_locations=True)):
            with self.subTest(options):
                mw = room(dict(options, **HIDDEN))
                wire = wire_of(mw)
                restored = make_world({}, seed=999, passthrough=wire)
                self.assertEqual(json.loads(json.dumps(restored.fill_slot_data())), wire)
                self.assertTrue(restored.options.hidden_mode.value)
                a, b = {}, {}
                mw.worlds[1].extend_hint_information(a)
                restored.extend_hint_information(b)
                self.assertEqual(a, b)

    def test_validate_refuses_other_records(self):
        plan = plan_of(room(dict(HIDDEN, pad_placement="vanilla", boss_cups=1)))
        good = plan["hidden"]
        empty = next(content_plan.pad_physical(p) for p in plan_of(room(dict(cup_count=0)))["pads"]
                     if p["kind"] == "normal")
        self.assertIsNotNone(empty)
        track = next(p for p in pad_contents(plan) if p not in cup_pads(plan))
        cup = plan["bosses"]["cups"][0]
        for name, value in (("pads", [track, track]), ("pads", [99]), ("legs", [track]),
                            ("legs", [200 + (cup + 1) % 4]), ("garages", [4]), ("garages", [1, 0])):
            changed = copy.deepcopy(plan)
            changed["hidden"] = dict(good, **{name: value})
            with self.subTest(name=name, value=value), self.assertRaises(OptionError):
                content_plan.validate(changed)
        changed = copy.deepcopy(plan)
        changed["hidden"] = dict(pads=[], legs=[], garages=[])
        with self.assertRaises(OptionError):
            content_plan.validate(changed)


if __name__ == "__main__":
    unittest.main()
