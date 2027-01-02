"""Relic Race gates of the bundled presets against the approved rank table.

The table is written out here on purpose. Reading it from relic_ranks would let
a changed rank pass unnoticed. Source: the Relic time logic decisions of
2026-12-14, and of 2026-12-25 (timed checks read no stats, Perfect still does).
"""
import json
import random
import unittest
from pathlib import Path
from unittest import mock

import yaml

from BaseClasses import CollectionState
from Options import OptionDict, OptionError, OptionList, OptionSet

from .. import relic_ranks
from ..Options import ctrAPOptions
from ..content_plan import LOCATION_BY_CODE
from .test_content_plan import make_world

PRESETS = Path(__file__).resolve().parents[1] / "solo" / "presets"
GAME = "Crash Team Racing"
#: Retail Boost ranks on Easy, Medium and Hard. A course may ask more.
RETAIL = {"sapphire": (1, 1, 0), "gold": (2, 1, 1), "platinum": (2, 2, 2), "perfect": (2, 2, 2)}
#: Presets with Relic Races. Cupsanity has only cups, Custom Chaos no Relic mode.
WITH_RELICS = {"quick", "standard", "full_adventure", "relic_mix", "trophy_hunt", "chaos_adventure"}


def preset_options(name, **extra):
    """The preset's settings. A weighted choice takes its heaviest value, the
    first of equals, since make_world does not roll weights."""
    document = yaml.safe_load((PRESETS / f"{name}.yaml").read_text(encoding="utf-8"))
    options = {}
    for key, value in {**document[GAME], **extra}.items():
        kind = ctrAPOptions.type_hints[key]
        if isinstance(value, dict) and not issubclass(kind, (OptionDict, OptionList, OptionSet)):
            value = max(value, key=value.get)
        options[key] = value
    return options


def preset_world(name, **extra):
    """The first seed the narrow-start guard accepts, before any placement."""
    for seed in range(700, 720):
        random.seed(seed)  # random and random-range settings read the module's stream
        try:
            return make_world(preset_options(name, **extra), seed=seed, stop_before="pre_fill")
        except OptionError as exc:
            if "at the start" not in str(exc):
                raise
    raise AssertionError(f"no seed in 20 passed the starting-check guard for {name}")


def relic_problems(world):
    """Every Relic Race check that departs from the approved rules."""
    plan = world.ctr_content_plan
    difficulty = int(world.options.logic_difficulty.value)
    capability = plan.get("capability") or {}
    boxes = plan.get("relic_boxes")
    # Check all three pure layouts independently. Every mixed layout is a
    # weighted average of these outcomes.
    adverse = bool(boxes) and all(
        sum(seconds * (weight if weight >= 0 else 100 * (seconds == layout))
            for seconds, weight in zip(range(-10, 11), boxes["weights"])) <= 0
        for layout in (1, 2, 3))
    problems = []
    for check in plan["checks"]:
        if check["kind"] not in ("relic", "perfect"):
            continue
        award = check["routes"][0]["award"]
        name = LOCATION_BY_CODE[check["location"]]
        if capability.get("boost_mode") and check.get("boost", 0) < RETAIL[award][difficulty]:
            problems.append(f"{name}: Boost rank")
        if bool(check.get("stats")) != (award == "perfect" and bool(capability.get("stats_mode"))):
            problems.append(f"{name}: stats")
        bonus = award != "perfect" and (adverse or (award == "platinum" and difficulty == 0))
        if bonus != (name in world.options.exclude_locations.value):
            problems.append(f"{name}: bonus")
    return problems


class PresetRelicGates(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())

    def test_every_preset_with_relic_races_is_listed(self):
        ids = {row["id"] for row in json.loads((PRESETS / "presets.json").read_text(encoding="utf-8"))["presets"]}
        self.assertEqual(ids - WITH_RELICS, {"cupsanity", "custom_chaos"})

    def test_presets_follow_the_table_and_reach_every_relic_check(self):
        for name in sorted(WITH_RELICS):
            with self.subTest(preset=name):
                world = preset_world(name)
                self.assertEqual(relic_problems(world), [])
                state = world.multiworld.get_all_state()
                relics = [LOCATION_BY_CODE[check["location"]] for check in world.ctr_content_plan["checks"]
                          if check["kind"] in ("relic", "perfect")]
                self.assertTrue(relics)
                self.assertEqual([loc for loc in relics
                                  if not world.multiworld.get_location(loc, 1).can_reach(state)], [])

    def test_chaos_time_crates_leave_only_perfect_for_progression(self):
        # The preset rolls Chaos crates one time in six, so ask for them.
        world = preset_world("chaos_adventure", relic_box_preset="chaos")
        self.assertEqual(relic_problems(world), [])
        excluded = world.options.exclude_locations.value
        for check in world.ctr_content_plan["checks"]:
            if check["kind"] in ("relic", "perfect"):
                self.assertEqual(LOCATION_BY_CODE[check["location"]] in excluded, check["kind"] == "relic")

    def test_shared_upgrades_open_a_timed_check_without_stats(self):
        world = preset_world("standard")
        gold = world.multiworld.get_location("Crash Cove: Gold Time Trial", 1)
        items = [item for item in world.multiworld.itempool if item.advancement]
        for dropped, opens in (("Progressive Speed", True), ("Progressive Acceleration", True),
                               ("Progressive Turning", True), ("Boost", False)):
            with self.subTest(without=dropped):
                state = CollectionState(world.multiworld)
                for item in items:
                    if dropped not in item.name and not (dropped == "Boost" and "Slide" in item.name):
                        state.collect(item, True)
                state.sweep_for_advancements(
                    locations=[loc for loc in world.multiworld.get_locations(1) if loc.address is None])
                self.assertEqual(gold.can_reach(state), opens)

    def test_the_comparison_notices_changed_rules(self):
        with mock.patch.object(relic_ranks, "bonus", return_value=False):
            self.assertTrue(any(p.endswith("bonus") for p in relic_problems(preset_world("relic_mix"))))
        with mock.patch.object(relic_ranks, "uses_stats", return_value=True):
            self.assertTrue(any(p.endswith("stats") for p in relic_problems(preset_world("standard"))))
        with mock.patch.object(relic_ranks, "boost", return_value=0):
            self.assertTrue(any(p.endswith("Boost rank") for p in relic_problems(preset_world("standard"))))


if __name__ == "__main__":
    unittest.main()
