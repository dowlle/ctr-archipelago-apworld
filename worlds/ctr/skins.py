"""Skins a seed hands out as filler items (`skin_unlocks`).

Installed skins are free to use. One that the YAML lists stays away from the
player until its item arrives. The room names each by the id in its
character.ini; the client knows whose skin it is. Nothing in logic reads them.

The item names are general places. The room calls them after the skin
(custom_track_datapackage.py), like custom racers outside the index.

FROZEN-NAME WARNING: once released these names and ids are permanent.
"""
from BaseClasses import ItemClassification
from Options import OptionError

KEY = "skins"
FEATURE = "skin_unlocks_v1"
PLACES = 64
ITEM_BASE = 35195000
ITEM_NAME = "Skin: {}"
#: What an entry says, with the most bytes of each.
FACTS = {"id": 255, "name": 64}
NAMES = tuple(ITEM_NAME.format(f"Custom Skin {n + 1}") for n in range(PLACES))
ITEM_CODES = {name: ITEM_BASE + n for n, name in enumerate(NAMES)}
ITEM_DATA = tuple({"name": name, "code": code, "count": 0, "classification": ItemClassification.filler}
                  for name, code in ITEM_CODES.items())


def fail(message):
    raise OptionError("CTR skin_unlocks: " + message)


def is_item(code):
    return ITEM_BASE <= code < ITEM_BASE + PLACES


def check(rows, racers):
    """The rules every list keeps, from a YAML or from a room. `racers` is the
    plan's `custom_racers` list."""
    from .characters import ROSTER_CHARACTER_ID
    if not isinstance(rows, list) or len(rows) > PLACES:
        fail(f"must be a list of at most {PLACES} skins.")
    retail = {name.casefold() for name in ROSTER_CHARACTER_ID}
    owned = {row["id"] for row in racers}
    seen = {field: set() for field in FACTS}
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != set(FACTS):
            fail(f"skin {number} needs exactly an id and a name, for example {{id: \"author:my-skin\", name: My Skin}}.")
        for field, limit in FACTS.items():
            text = row[field]
            if (not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > limit
                    or any(ord(c) < 32 or ord(c) == 127 for c in text)):
                fail(f"skin {number}: {field} must be text of 1 to {limit} bytes.")
            if text in seen[field]:
                fail(f"two skins have the same {field}, {text!r}.")
            seen[field].add(text)
        if row["id"] in owned or row["id"].casefold() in retail:
            fail(f"{row['id']!r} is a racer of this seed. Only skins of a racer can be listed.")
    return rows


def resolve(options, racers):
    """The plan's `skins` list, in YAML order."""
    return [{field: row[field] for field in FACTS} for row in check(options.skin_unlocks.value, racers)]


def items(rows):
    """The seed's skin items, one copy each."""
    return NAMES[:len(rows)]


def item_aliases(rows):
    return {ITEM_CODES[name]: ITEM_NAME.format(row["name"]) for name, row in zip(NAMES, rows)}
