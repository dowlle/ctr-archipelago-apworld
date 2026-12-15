"""Frozen weighted relic time boxes for the content plan.

Index 0 adds ten seconds, 10 is neutral and 20 freezes for ten seconds.
A track's final LEV (including authored fills) is only available to the
client. Inherit its percentages explicitly, without shipping disc data.
"""
import re
from decimal import Decimal

from Options import OptionError


FEATURE = "relic_boxes_v1"
UPGRADE = "progressive_time_crates_v1"
ITEM = "Progressive Time Crates"
CODE = 35010216
VALUES = range(-10, 11)
INHERIT = -1
MAX_WEIGHT = 100_000
PRESETS = {
    "classic_mix": {1: 50, 2: 32, 3: 18},
    "extended": {1: 55, 2: 27, 3: 14, 4: 3, 5: 1},
    "risky": {-2: 2, -1: 3, 0: 5, 1: 36, 2: 32, 3: 15, 4: 5, 5: 2},
    "hard": {1: 65, 2: 25, 3: 10},
    "generous": {1: 15, 2: 25, 3: 30, 4: 20, 5: 10},
    "chaos": dict.fromkeys(VALUES, 1),
    "custom": {},
}


def milliseconds(raw):
    text = str(raw).strip()
    if re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,3})?", text):
        value = int(Decimal(text) * 1000)
        if 500 <= value <= 10000:
            return value
    raise OptionError("CTR relic box interval must be 0.5 to 10 seconds, with at most three decimal places.")


def overrides(raw):
    if type(raw) is not dict:
        raise OptionError("CTR relic_box_weights must be a mapping.")
    result = {}
    for key, weight in raw.items():
        if type(key) not in (int, str) or not re.fullmatch(r"[+-]?(?:10|[0-9])", str(key)):
            raise OptionError("CTR relic_box_weights keys must be integers from -10 to 10.")
        value = int(key)
        if value in result:
            raise OptionError(f"CTR relic_box_weights has duplicate entries for {value}.")
        if type(weight) is not int or not 0 <= weight <= MAX_WEIGHT:
            raise OptionError(f"CTR relic_box_weights weight for {value} must be an integer from 0 to {MAX_WEIGHT}.")
        result[value] = weight
    return result


def validate(record):
    # JSON shape and numeric bounds are checked in content_plan_schema.
    if record["min_ms"] > record["max_ms"]:
        raise OptionError("CTR relic_box_cycle_min_interval cannot exceed relic_box_cycle_max_interval.")
    weights = record["weights"]
    if not record["track_balanced"] and INHERIT in weights:
        raise OptionError("CTR only track-balanced relic boxes can inherit weights.")
    if not (any(w > 0 for w in weights) or INHERIT in weights[11:14]):
        raise OptionError("CTR relic_box_weights needs at least one possible box with positive weight.")


def configuration(o):
    preset = o.relic_box_preset.current_key
    cycling = bool(o.relic_box_cycling.value)
    edits = overrides(o.relic_box_weights.value)
    if preset == "vanilla":
        if not cycling and not edits:
            return None
        preset = "track_balanced"
    balanced = preset == "track_balanced"
    table = dict.fromkeys(VALUES, INHERIT) if balanced else PRESETS[preset].copy()
    table.update(edits)
    record = dict(mode="cycling" if cycling else "static",
                  behavior=o.relic_box_cycle_behavior.current_key,
                  interval_ms=milliseconds(o.relic_box_cycle_interval.value),
                  min_ms=milliseconds(o.relic_box_cycle_min_interval.value),
                  max_ms=milliseconds(o.relic_box_cycle_max_interval.value),
                  track_balanced=balanced, weights=[table.get(v, 0) for v in VALUES])
    validate(record)
    return record


def for_room(world):
    record = configuration(world.options)
    if not record:
        return None
    record["seed"] = world.random.getrandbits(32)
    return record


def restore(o, record):
    # The room owns the resolved weights. Never replay a local preset over them.
    if record is None:
        return
    o.relic_box_cycling.value = int(record["mode"] == "cycling")
    o.relic_box_cycle_behavior.value = o.relic_box_cycle_behavior.options[record["behavior"]]
    o.relic_box_cycle_interval.value = f'{record["interval_ms"] / 1000:g}'
    o.relic_box_cycle_min_interval.value = f'{record["min_ms"] / 1000:g}'
    o.relic_box_cycle_max_interval.value = f'{record["max_ms"] / 1000:g}'
    preset = "track_balanced" if record["track_balanced"] else "custom"
    o.relic_box_preset.value = o.relic_box_preset.options[preset]
    o.relic_box_weights.value = {v: w for v, w in zip(VALUES, record["weights"]) if w != INHERIT}


def spoiler_line(record):
    mode = record["behavior"].replace("_", " ") if record["mode"] == "cycling" else "static"
    if record["mode"] == "cycling":
        if record["behavior"] == "random_intervals":
            mode += f' {record["min_ms"] / 1000:g}–{record["max_ms"] / 1000:g}s'
        else:
            mode += f' {record["interval_ms"] / 1000:g}s'
    weights = record["weights"]
    if INHERIT in weights[11:14]:
        summary = "track-balanced, expected benefit varies by layout"
    else:
        positive = {v: w for v, w in zip(VALUES, weights) if w > 0}
        total = sum(positive.values())
        mean = sum(v * w for v, w in positive.items()) / total
        penalty = sum(w for v, w in positive.items() if v < 0) / total
        summary = f"expected benefit {mean:.2f}s per box, {penalty:.1%} penalty chance"
    return f"CTR relic boxes: {mode}, {summary}.\n"
