"""Hidden Mode: the places the seed shuffled, which the client keeps secret.

The room lists them in the plan's `hidden` record and the client never guesses:
`pads` holds the occupied warp pads whose destination was shuffled, `legs` the
cup pads (and 200 + garage for a boss cup) whose track list was shuffled, and
`garages` the four boss garages whose boss or boss track was shuffled. A group
that was shuffled lists every member, also one that got its own content back,
or the gaps would tell. Tracks the player put on a pad are not secret. Nothing
here draws, and the record exists only with `hidden_mode` on and something to hide.
"""
from . import content_cups, content_requirements

KEY = "hidden"
FEATURE = "hidden_mode_v1"
LISTS = ("pads", "legs", "garages")
#: The client's node number of garage 0 for the legs of a boss cup.
GARAGE_NODE = 200
GARAGES = 4


def places(placement, seated, pinned, fixed_cups, bosses):
    """The `hidden` record, or None with nothing shuffled. `seated` is [(pad,
    content)] as drawn, `pinned` the pads the player filled, `fixed_cups` the ids
    of the cups that race their original tracks and `bosses` the plan's `bosses`
    record or None."""
    pads, legs, garages = [], [], []
    for physical, item in seated:
        # Vanilla placement leaves content at home; the rest lands where the seed put it.
        if physical not in pinned and (placement != "vanilla" or content_requirements.home_pad(item) != physical):
            pads.append(physical)
        if "cup_index" in item and item["id"] not in fixed_cups:
            legs.append(physical)
    if bosses is not None:
        cups = bosses["cups"]
        # A boss cup draws its four tracks on every seed.
        legs += [GARAGE_NODE + garage for garage in cups]
        if bosses.get("opponent_shuffle") or (bosses["track_shuffle"] and len(cups) < GARAGES):
            garages = list(range(GARAGES))
    record = dict(pads=sorted(pads), legs=sorted(legs), garages=garages)
    return record if any(record.values()) else None


def check(plan, require):
    """A plan's `hidden` record against its own pads, entries and bosses."""
    record = plan[KEY]
    require(all(record[name] == sorted(set(record[name])) for name in LISTS) and any(record.values()),
            "hidden must list places in ascending order, each once, and at least one")
    entries = {entry["id"]: entry["kind"] for entry in plan["entries"]}
    kinds = {int(pad["id"].split(":")[1]): entries.get(pad["entry_id"]) for pad in plan["pads"] if pad["kind"] == "normal"}
    bosses = plan.get("bosses")
    cups = bosses["cups"] if bosses else []
    require(all(kinds.get(n) is not None for n in record["pads"]), "hidden.pads names a pad without content")
    require(all(kinds.get(n) == content_cups.KIND or n - GARAGE_NODE in cups for n in record["legs"]),
            "hidden.legs names a place without a cup")
    require(not record["garages"] or bosses is not None and set(record["garages"]) <= set(range(GARAGES)),
            "hidden.garages names a garage without a boss")


def hidden_pads(plan):
    """The warp pads hint text leaves out: listed pads and pads of listed cups."""
    record = plan.get(KEY, {})
    return {*record.get("pads", ()), *(n for n in record.get("legs", ()) if n < GARAGE_NODE)}
