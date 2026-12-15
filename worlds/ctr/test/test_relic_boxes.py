"""Relic box presets, scheduling settings, frozen slot data and spoiler output."""
import copy
from io import StringIO

import pytest

from NetUtils import convert_to_base_types
from Options import OptionError

from .. import content_plan, relic_boxes
from ..Options import RelicBoxCycleInterval, RelicBoxPreset, RelicBoxWeights
from .test_content_plan import make_world, profile_options
from .test_track_fill import fill_options


@pytest.mark.parametrize("levels", [1, 2, 3, 4, 5])
@pytest.mark.parametrize("preset", ["vanilla", "risky"])
def test_progressive_crate_ledger(levels, preset):
    options = dict(progressive_time_crates=levels, relic_box_preset=preset)
    world = make_world(options)
    wire = world.fill_slot_data()
    plan = wire["content_plan"]
    assert plan["progressive_time_crates"]["levels"] == levels
    assert plan["required_features"][-1] == relic_boxes.UPGRADE
    assert ("relic_boxes" in plan) == (preset != "vanilla")
    assert [r["base"] for r in plan["items"]["rows"] if r["item"] == relic_boxes.CODE] == [levels]
    assert make_world({}, seed=999, passthrough=convert_to_base_types(wire)).fill_slot_data() == wire
    bad = copy.deepcopy(plan)
    bad["progressive_time_crates"]["levels"] = 6 - levels if levels != 3 else 4
    with pytest.raises(OptionError, match="pack|item|count|base"):
        content_plan.validate(bad)


def test_random_preset_does_not_require_separate_weights(monkeypatch):
    seen = []
    def choose(values):
        seen.extend(values)
        return values[-1]
    monkeypatch.setattr("random.choice", choose)
    assert RelicBoxPreset.from_any("random").current_key != "custom"
    assert set(seen) == set(RelicBoxPreset.name_lookup) - {RelicBoxPreset.option_custom}
    assert RelicBoxPreset.from_any("custom").current_key == "custom"


def test_vanilla_and_no_relic_entries_keep_original_wire():
    default = make_world({}).fill_slot_data()
    explicit = make_world(dict(relic_box_preset="vanilla", relic_box_cycling=False)).fill_slot_data()
    assert default == explicit
    assert "relic_boxes" not in default["content_plan"]
    assert relic_boxes.FEATURE not in default["content_plan"]["required_features"]
    original = make_world(profile_options()).fill_slot_data()
    assert make_world(dict(profile_options(), relic_box_cycling=True)).fill_slot_data() == original


@pytest.mark.parametrize("behavior", [
    "staggered", "simultaneous_individual", "simultaneous_shared", "random_intervals"])
def test_cycles_preserve_milliseconds_and_room_on_tracker(behavior):
    options = dict(relic_box_cycling=True, relic_box_cycle_behavior=behavior,
                   relic_box_cycle_interval=1.125, relic_box_cycle_min_interval=0.5,
                   relic_box_cycle_max_interval=10, relic_box_weights={"-2": 1, 1: 0})
    wire = make_world(options).fill_slot_data()
    plan = wire["content_plan"]
    assert plan["required_features"][-1] == relic_boxes.FEATURE
    record = plan["relic_boxes"]
    assert record["mode"] == "cycling" and record["behavior"] == behavior
    assert (record["min_ms"], record["max_ms"], record["interval_ms"]) == (500, 10000, 1125)
    assert record["track_balanced"]
    assert record["weights"] == [-1] * 8 + [1, -1, -1, 0] + [-1] * 9
    assert make_world(options).fill_slot_data() == wire
    tracker = make_world({}, seed=999, passthrough=convert_to_base_types(wire))
    assert tracker.fill_slot_data() == wire
    assert tracker.options.relic_box_cycle_behavior.current_key == behavior
    assert tracker.options.relic_box_weights.value == {-2: 1, 1: 0}


@pytest.mark.parametrize("name", ["classic_mix", "extended", "risky", "hard", "generous", "chaos"])
def test_static_preset_and_partial_overrides(name):
    world = make_world(dict(relic_box_preset=name, relic_box_weights={-1: 0, "10": 3}))
    record = world.ctr_content_plan["relic_boxes"]
    assert record["mode"] == "static"
    assert record["track_balanced"] is False
    expected = {**relic_boxes.PRESETS[name], -1: 0, 10: 3}
    assert record["weights"] == [expected.get(v, 0) for v in range(-10, 11)]


def test_custom_fill_feature_stacks_and_tracker_uses_frozen_custom_weights():
    world = make_world(dict(fill_options(), relic_box_preset="custom", relic_box_weights={-10: 100000}))
    wire = world.fill_slot_data()
    assert wire["schema_version"] == 19
    assert wire["content_plan"]["required_features"][-2:] == ["track_fill_v1", "relic_boxes_v1"]
    assert wire["content_plan"]["relic_boxes"]["weights"] == [100000] + [0] * 20
    assert make_world({}, seed=99, passthrough=wire).fill_slot_data() == wire


def test_only_spoiler_reports_expected_benefit(caplog):
    world = make_world(dict(relic_box_preset="risky", relic_box_cycling=True))
    out = StringIO()
    world.write_spoiler(out)
    assert out.getvalue().count("CTR relic boxes:") == 1
    assert "expected benefit 1.68s per box, 5.0% penalty chance" in out.getvalue()
    assert "CTR relic boxes:" not in caplog.text
    out = StringIO()
    make_world({}).write_spoiler(out)
    assert "CTR relic boxes:" not in out.getvalue()


@pytest.mark.parametrize("bad", [0.499, 10.01, "nan", True, "2.0001", None, "1s"])
def test_bad_delays(bad):
    with pytest.raises(OptionError):
        RelicBoxCycleInterval.from_any(bad)


@pytest.mark.parametrize("bad", [{1: 1, "1": 2}, {"1.0": 1}, {True: 8}, {-11: 4}, {11: 1},
                                  {0: -1}, {1: 100001}, {2: True}, {3: 1.5}])
def test_bad_weights(bad):
    with pytest.raises(OptionError):
        RelicBoxWeights.from_any(bad).verify_keys()


def test_invalid_distributions_and_delays():
    for options in [dict(relic_box_preset="custom"),
                    dict(relic_box_preset="custom", relic_box_weights={1: 0}),
                    dict(relic_box_preset="track_balanced", relic_box_weights={1: 0, 2: 0, 3: 0}),
                    dict(relic_box_cycling=True, relic_box_cycle_min_interval=5, relic_box_cycle_max_interval=4)]:
        with pytest.raises(OptionError, match="relic_box"):
            make_world(options)


def test_refuse_tampered_wire():
    plan = make_world(dict(relic_box_preset="classic_mix")).ctr_content_plan
    for changes in ({"seed": True}, {"seed": 2 ** 32}, {"behavior": "invalid"}, {"interval_ms": 499},
                    {"min_ms": 9999}, {"weights": [0] * 21}, {"weights": [1] * 20}, {"weights": [-1] * 21}):
        bad = copy.deepcopy(plan)
        bad["relic_boxes"].update(changes)
        with pytest.raises(OptionError):
            content_plan.validate(bad, restoring=True)
    for field in ("relic_boxes", "required_features"):
        bad = copy.deepcopy(plan)
        if field == "required_features":
            bad[field].remove(relic_boxes.FEATURE)
        else:
            del bad[field]
        with pytest.raises(OptionError):
            content_plan.validate(bad, restoring=True)
