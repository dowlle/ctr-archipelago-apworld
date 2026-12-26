"""Custom racers: the bundled index, the YAML settings and the item names.

`data/custom_racers.json` lists the racers that have their own item names.
APPEND ONLY: a block number is never changed or used again. Any other racer
comes from the YAML and takes one of 64 general places, whose item names the
room changes to the racer's own (custom_track_datapackage.py).

Inside the world a custom racer goes by its registered name: the index name, or
`Custom Racer N`. On the wire it is a number from 16 up, its place in the
plan's `custom_racers` list. A plan without custom racers has no list.

Every custom racer can race against the player. A playable one joins the grid
when the player has him; a rivals-only one (`rival_only`, last in the list) when
his `Rival: <name>` item arrives. Hit Character gives each one a check.
Any of them can be a garage boss when `boss_character_pool` lists his key. Then
he joins other races only once his garage is beaten or collected as well.
One in `oxide_final_guests` comes after the rivals, marked `surprise`: he races
in the Final Challenge alone (final_challenge.py) and has no items or check.

FROZEN-NAME WARNING: once released these names and ids are permanent.
"""
import json
import pkgutil
import re

from BaseClasses import ItemClassification
from Options import OptionError

from .location_class import LocationClass

FEATURE = "custom_racers_v1"
FIRST_NUMBER = 16
MAX_RACERS = 128
CLASSES = ("balanced", "acceleration", "speed", "turning")
#: What an index entry or the YAML says about a racer.
FACTS = ("id", "name", "base", "class")
MAX_BYTES = {"id": 255, "name": 64}
KEY = re.compile(r"[a-z0-9-]{1,64}")

ITEM_BASE = 35150000
ITEM_STRIDE = 16
FIRST_GENERAL_BLOCK = 2500
GENERAL_PLACES = 64
LAST_ITEM = ITEM_BASE + ITEM_STRIDE * (FIRST_GENERAL_BLOCK + GENERAL_PLACES) - 1
RIVAL_NAME = "Rival: {}"
#: Item names by offset in a racer's block. `Progressive <name>` is the combined
#: item (progressive_capability.combined).
ITEM_NAMES = ("{}", "Progressive {}", "Progressive Boost ({})", "Progressive Powerslide ({})",
              "Progressive Blue Fire ({})", "Progressive Top Speed ({})", "Progressive Acceleration ({})",
              "Progressive Turning ({})", RIVAL_NAME)

INDEX = {row["key"]: row for row in
         json.loads(pkgutil.get_data(__package__, "data/custom_racers.json").decode("utf-8"))["racers"]}
#: {block: registered name}.
REGISTERED = {row["block"]: row["name"] for row in INDEX.values()}
INDEX_NAMES = tuple(REGISTERED.values())
REGISTERED.update({FIRST_GENERAL_BLOCK + n: f"Custom Racer {n + 1}" for n in range(GENERAL_PLACES)})
NAMES = tuple(REGISTERED.values())

ITEM_DATA = tuple({"name": pattern.format(name), "code": ITEM_BASE + ITEM_STRIDE * block + offset, "count": 0,
                   "classification": (ItemClassification.progression if pattern == RIVAL_NAME
                                      else ItemClassification.useful)}
                  for block, name in REGISTERED.items() for offset, pattern in enumerate(ITEM_NAMES))
ITEM_CODES = {row["name"]: row["code"] for row in ITEM_DATA}
RIVAL_ITEMS = frozenset(map(RIVAL_NAME.format, NAMES))


class CustomRacerHitLocationClass(LocationClass):
    """`Hit <name>` of every registered name, on the first number of its block."""

    key = "custom_racer_hit"
    display_name = "Custom Racer Hits"
    code_blocks = (ITEM_BASE, 35190000, 35191000)

    def all_locations(self):
        return [(self.location_name(name), ITEM_BASE + ITEM_STRIDE * block, "Menu")
                for block, name in REGISTERED.items()]

    def location_name(self, name):
        return f"Hit {name}"

    def created_location_names(self, options):
        """The content plan creates them, from the racers of the seed."""
        return []


HIT_CLASS = CustomRacerHitLocationClass()


def fail(message):
    raise OptionError("CTR custom_racers: " + message)


def is_item(code):
    return ITEM_BASE <= code <= LAST_ITEM


#: Hit locations use the same numbers as the items.
is_location = is_item


def registered_name(row):
    return REGISTERED[row["block"]]


def surprise(row):
    """Is this racer only in the Final Challenge?"""
    return row.get("surprise", False)


def visible(rows):
    """The racers a player can meet before the Final Challenge."""
    return [row for row in rows if not surprise(row)]


def playable(rows):
    return [row for row in rows if not row["rival_only"]]


def rival_items(rows):
    """The items that bring this seed's rivals-only racers to the grid, one copy each."""
    return [RIVAL_NAME.format(registered_name(row)) for row in visible(rows) if row["rival_only"]]


def hit_code(row):
    return ITEM_BASE + ITEM_STRIDE * row["block"]


def racer_hit_code(number, rows):
    """The Hit check of a racer number, original or custom."""
    from .hit_character import HIT_CHARACTER_CODE_BASE
    return HIT_CHARACTER_CODE_BASE + number if number < FIRST_NUMBER else hit_code(rows[number - FIRST_NUMBER])


def item_aliases(rows):
    """{item code: name in this room} for racers whose name is not the registered one.
    A surprise racer has no items, and his name would give him away."""
    return {ITEM_BASE + ITEM_STRIDE * row["block"] + offset: pattern.format(row["name"])
            for row in visible(rows) if row["name"] != registered_name(row) for offset, pattern in enumerate(ITEM_NAMES)}


def install(world, rows, hidden=()):
    """Keep this seed's custom racers and all its playable racers on the world.
    `hidden` holds the numbers of the originals nobody can play (racer_team.py)."""
    from .characters import racer_ids
    world.ctr_custom_racers = rows
    world.ctr_racers = tuple(racer_ids(rows, hidden))


def _blocks(keys):
    """Each racer's block: its own from the index, else the next general place."""
    general = iter(range(FIRST_GENERAL_BLOCK, FIRST_GENERAL_BLOCK + GENERAL_PLACES))
    out = []
    for key in keys:
        block = INDEX[key]["block"] if key in INDEX else next(general, None)
        if block is None:
            fail(f"{key!r} is one too many: a seed can have at most {GENERAL_PLACES} racers that do not come "
                 "with the game.")
        out.append(block)
    return out


def _check_keys(keys):
    from .characters import RESERVED_KEYS
    for place, key in enumerate(keys):
        if not isinstance(key, str) or not KEY.fullmatch(key):
            fail(f"{key!r} is not a racer key. Use lower case letters, digits and hyphens, at most 64.")
        if key.replace("-", "_") in RESERVED_KEYS:
            fail(f"{key!r} is an original racer or a Starting Character choice. Use another key.")
        if key in keys[:place]:
            fail(f"{key!r} is listed twice.")
    if len(keys) > MAX_RACERS:
        fail(f"a seed can have at most {MAX_RACERS} custom racers, {keys[MAX_RACERS]!r} is one too many.")


def resolve(options, team=()):
    """The plan's `custom_racers` list from the YAML: the playable racers in YAML
    order, then the rivals-only ones, then the surprises of the Final Challenge.
    With a team (racer_team.draw) its custom racers are the playable ones, and
    the others of `custom_racers` lead the rivals."""
    from .characters import OPTION_KEY_TO_CHARACTER, ROSTER_CHARACTER_ID
    from .final_challenge import custom_guests
    racers, rivals = options.custom_racers.value, options.rival_only_racers.value
    for key in rivals:
        if key in racers:
            fail(f"{key!r} is in both custom_racers and rival_only_racers. Keep it in one of them.")
    guests = custom_guests(options)
    if team:
        _check_keys([*racers, *rivals, *guests])
        rivals = [*(key for key in racers if key not in team), *rivals]
        racers = [member for member in team if member not in ROSTER_CHARACTER_ID]
    keys, overrides = [*racers, *rivals, *guests], options.custom_racer_overrides.value
    _check_keys(keys)
    listed = getattr(options, "team_racers", None)
    for key, changes in overrides.items():
        if key not in keys:
            if listed is not None and key in listed.value:
                continue  # Team Mode ignores the list in this seed.
            fail(f"custom_racer_overrides names {key!r}, which is not in custom_racers, "
                 "rival_only_racers, team_racers or oxide_final_guests.")
        if not isinstance(changes, dict):
            fail(f"custom_racer_overrides for {key!r} must hold fields such as class: turning.")
        unknown = sorted(str(field) for field in changes if field not in FACTS)
        if unknown:
            fail(f"custom_racer_overrides for {key!r} has unknown fields: {', '.join(unknown)}. "
                 f"Use {', '.join(FACTS)}.")
    facts = {key: {**INDEX.get(key, {}), **overrides.get(key, {})} for key in keys}
    for key, row in facts.items():
        missing = [field for field in FACTS if field not in row]
        if missing:
            fail(f"{key!r} does not come with the game. Check the spelling, or set its "
                 f"{', '.join(missing)} in custom_racer_overrides.")
        base = OPTION_KEY_TO_CHARACTER.get(str(row["base"]).lower(), row["base"])
        if not isinstance(base, str) or base not in ROSTER_CHARACTER_ID:
            fail(f"{key!r}: base {base!r} is not an original racer. Use one of {', '.join(ROSTER_CHARACTER_ID)}.")
        row["base"] = ROSTER_CHARACTER_ID[base]
    return check([{"index": number, "key": key, **{field: facts[key][field] for field in FACTS}, "block": block,
                   "rival_only": number >= FIRST_NUMBER + len(racers), **({"surprise": True} if key in guests else {})}
                  for number, (key, block) in enumerate(zip(keys, _blocks(keys)), FIRST_NUMBER)])


def check(rows):
    """The rules every list keeps, from a YAML or from a room."""
    from .characters import ROSTER_CHARACTER_ID
    keys = [row["key"] for row in rows]
    _check_keys(keys)
    retail = {name.casefold() for name in ROSTER_CHARACTER_ID}
    used = {}
    for number, (row, block) in enumerate(zip(rows, _blocks(keys)), FIRST_NUMBER):
        key = row["key"]
        if row["index"] != number or row["block"] != block:
            fail(f"{key!r} has the wrong number in this room.")
        if number > FIRST_NUMBER and rows[number - FIRST_NUMBER - 1]["rival_only"] > row["rival_only"]:
            fail(f"{key!r} is playable but comes after a rivals-only racer in this room.")
        if surprise(row) and not row["rival_only"]:
            fail(f"{key!r} is a surprise of the Final Challenge and playable in this room.")
        if number > FIRST_NUMBER and surprise(rows[number - FIRST_NUMBER - 1]) > surprise(row):
            fail(f"{key!r} comes after a surprise of the Final Challenge in this room.")
        for field, limit in MAX_BYTES.items():
            text = row[field]
            if (not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > limit
                    or any(ord(c) < 32 or ord(c) == 127 for c in text)):
                fail(f"{key!r}: {field} must be text of 1 to {limit} bytes.")
            if text.casefold() in retail:
                fail(f"{key!r}: {field} {text!r} is the name of an original racer. Use another {field}.")
            other = used.setdefault((field, text), key)
            if other != key:
                fail(f"{key!r} and {other!r} have the same {field}, {text!r}.")
        if row["class"] not in CLASSES:
            fail(f"{key!r}: class {row['class']!r} is unknown. Use one of {', '.join(CLASSES)}.")
    return rows
