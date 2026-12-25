"""Races with more than eight karts (0.4.0, CONTRACT-8).

`max_race_karts` gives every pad whose entry has a Trophy Race or CTR Challenge, and
every cup but the Purple Gem Cup, one grid size between eight and that number. The
pad carries it as `karts`; eight is not written.
"""
import random

from . import content_cups

FEATURE = "race_grid_v1"
KEY = "karts"
USUAL, MOST = 8, 16
PURPLE_CUP = 4


def takes(entry):
    """May this pad entry race with more than eight karts?"""
    if entry["kind"] == content_cups.KIND:
        return content_cups.gem_colour(entry["id"]) != PURPLE_CUP
    return entry["kind"] == "track" and bool({"trophy", "ctr"} & set(entry["modes"]))


def draw(world, plan):
    """Write each pad's grid size, from a stream of its own. True when one is above eight."""
    most = int(world.options.max_race_karts.value)
    if most <= USUAL:
        return False
    rng = random.Random(f"ctr-race-grids:{world.multiworld.seed}:{world.player}")
    entries = {entry["id"]: entry for entry in plan["entries"]}
    for pad in sorted((pad for pad in plan["pads"] if pad["entry_id"] is not None),
                      key=lambda pad: int(pad["id"].split(":")[1])):
        if takes(entries[pad["entry_id"]]) and (karts := rng.randint(USUAL, most)) > USUAL:
            pad[KEY] = karts
    return any(KEY in pad for pad in plan["pads"])


def check(plan):
    """Refuse a size on a pad that takes none. True when the plan has one."""
    entries = {entry["id"]: entry for entry in plan["entries"]}
    sized = [pad for pad in plan["pads"] if KEY in pad]
    for pad in sized:
        karts, entry = pad[KEY], entries.get(pad["entry_id"])
        if type(karts) is not int or not USUAL < karts <= MOST or pad["kind"] != "normal" or entry is None or not takes(entry):
            content_cups.error(f"{pad['id']}: karts must be 9 to 16, on a pad with a Trophy Race, a CTR Challenge or a "
                               "cup other than the Purple Gem Cup.")
    return bool(sized)
