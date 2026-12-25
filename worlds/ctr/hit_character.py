"""Hit Character encounter checks and wire block (0.2.1 candidate).

WHAT THIS CLASS CHECKS AND WHERE THE SIGNAL COMES FROM. Landing a player-
attributable hit on each of the sixteen racers during an Adventure race. The
signal is a native dispatch event (`BOTS_ChangeState` after the accepted
damage-state transition, `game/BOTS.c`), owned by a later native job; the
apworld owns the names, the option, the AP location codes and the emitted
`hit_character_encounters` wire block. Nothing in this module hooks the race
loop or claims a reachability proof -- it is registration plus wire data.

WHO OWNS THE SEMANTICS. The apworld decides which engine ids exist, the
seeded draw order of every destination and the unlock triggers. Native owns the
actual hit dispatch, the model loading and the per-race draw; it never shuffles
with its own RNG, it walks the ordered lists this module emits (block schema 3,
"unhit_first_rotation", see `reference_draw`).

DATAPACKAGE STABILITY. This class claims the additive block 35025000, stride 1
in engine-character-id order, and registers all sixteen names UNCONDITIONALLY.
The block sits clear of every existing class block (the highest previously
claimed class code is 35023100). `Hit <canonical name>` reuses
`characters.CHARACTER_ID_TO_NAME`, so the location names can never drift from
the roster the rest of the world uses.

FROZEN-NAME WARNING. These names ride the 0.2.0/0.2.1 datapackage line; after
that bump they are permanent and their ids can never move.

WIRE SHAPE. The top-level `hit_character_encounters` block (schema 3) is
emitted only when the option is enabled. `ctr_options.hit_character` is always
emitted as a boolean, so a tracker can tell "off" from "pre-feature seed". Each
destination carries one seeded `order` (a permutation of all sixteen engine
ids); native draws every race's field by walking it. Schema 1 (pins, reserve,
one guest slot) and schema 2 (no `fallback_keys`) are superseded and refused.

ROSTER SWAP (ruled 2026-10-30). With random bosses a racer drawn for a garage
waits for that garage, default racers included, and an original boss raced
nowhere has an empty `any_of` with no `fallback_keys`: it races from the start.

KEY FALLBACK (2026-09-18). A guest whose authoritative unlock wins do not exist
in this seed -- N. Tropy with the trial Trophy Races off, Nitros Oxide with
`oxide_goal: disabled`, or any guest whose unlock tracks were displaced -- no
longer fails generation. It joins the opponent pool once the player holds a
fixed number of Keys (`FALLBACK_KEYS`), carried on the wire as
`unlock_triggers[guest].fallback_keys`. A guest whose unlock wins DO exist is
untouched.
"""
import random
from typing import Dict, List, Tuple

from Options import OptionError

from . import characters
from .location_class import LocationClass

#: Additive location block, stride 1 in engine-character-id order.
HIT_CHARACTER_CODE_BASE = 35025000

#: Wire-block version, independent of the seed's global `schema_version`.
#: Schema 2 (2026-09-14) replaced schema 1's pins, reserve list and single guest
#: slot with the pool draw. Schema 3 (2026-09-18) adds the optional per-guest
#: `unlock_triggers[g].fallback_keys` Key count. Schema 3 is emitted for EVERY
#: enabled seed, with or without a fallback guest, so there is one shape to
#: parse and one test matrix. A schema-1 or schema-2 block is refused, never
#: reinterpreted.
HIT_CHARACTER_SCHEMA = 3

#: `policy.draw` and `policy.max_guests`, verbatim. The engine has three extra
#: driver-model slots, so at most three non-stock opponents race at once.
POLICY_DRAW = "unhit_first_rotation"
MAX_GUESTS = 3

#: Inclusive bounds of the global `ctr_options.schema_version` this apworld
#: accepts for an enabled encounter block. The upper bound is the signed 32-bit
#: integer ceiling native's int32 reader can represent; a larger wire value is
#: refused rather than truncated to something that could activate the wrong
#: feature. Hit Character is global schema 16: it integrated after the Cortex
#: Vortex pad track took 15, so an enabled block needs at least 16.
GLOBAL_SCHEMA_MIN = 16
GLOBAL_SCHEMA_MAX = 2147483647

#: The eight retail Adventure default racers (engine ids 0..7) and the eight
#: guest racers (engine ids 8..15). The split is the engine's own
#: `ADVENTURE_STARTERS` boundary, not the apworld roster order.
DEFAULT_RACER_IDS: Tuple[int, ...] = tuple(range(8))
GUEST_RACER_IDS: Tuple[int, ...] = tuple(range(8, 16))
ALL_RACER_IDS: Tuple[int, ...] = tuple(range(16))

#: Ordinary destination level ids 0..17 and cup ids 100..104.
TRACK_LEVEL_IDS: Tuple[int, ...] = tuple(range(18))
CUP_IDS: Tuple[int, ...] = (100, 101, 102, 103, 104)

#: Content-plan cups (#133 PR 5b): a content plan seats its cups on the 27
#: normal pads, each named from the named pool (cup_checks.CUP_NAMES). Each
#: cup draws its frozen field from its own order, carried in the block's
#: optional `content_cups` object keyed by the cup's name index. The order is
#: `destination_order(seed, CONTENT_CUP_DESTINATION_BASE + name index)`, so it
#: consumes no world RNG. A normal room never carries the key.
CONTENT_CUP_DESTINATION_BASE = 200

#: Guest unlock triggers, keyed by guest engine id:
#:     (authoritative any-of AP win codes, kind)
#: A guest joins the draw pool of every Hit-supported race once ANY listed win is
#: checked. `kind` describes the trigger: a boss win or a track win. Schema 1
#: also pinned each guest to one or two destinations; that is superseded by the
#: pool draw (2026-09-14) and no destination list remains.
UNLOCK_TRIGGERS: Dict[int, Tuple[Tuple[int, ...], str]] = {
    8: ((35011103,), "boss"),                 # Pinstripe
    9: ((35011101,), "boss"),                 # Papu Papu
    10: ((35011100,), "boss"),                # Ripper Roo
    11: ((35011102,), "boss"),                # Komodo Joe
    12: ((35016200, 35016201), "track"),      # N. Tropy: Slide Coliseum / Turbo Track
    13: ((35011008, 35011010), "track"),      # Penta: Blizzard Bluff / Polar Pass
    14: ((35011000, 35011003), "track"),      # Fake Crash: Crash Cove / Sewer Speedway
    15: ((35011104, 35011105), "boss"),       # Nitros Oxide
}

#: Key fallback for a guest whose unlock wins do not exist in this seed
#: (2026-09-18 ruling): guest engine id -> the number of Keys that joins it to
#: the opponent pool instead. Fixed table for 0.2.1-alpha3; no per-seed random
#: counts yet. The four bosses (8..11) are deliberately absent: each always has
#: its own boss race, so it never needs a fallback and a `fallback_keys` field
#: on one of them is refused as malformed wire data.
#:
#: `Key` is a real item in every seed: `data/items.json` declares a static
#: count of 4 with progression classification, and `shuffle_keys` off pins the
#: same four onto the Boss Race rewards rather than removing them. So
#: `state.has("Key", player, n)` for n in 1..4 is a valid logic term in both
#: modes, and the highest count here (4) is always satisfiable.
FALLBACK_KEYS: Dict[int, int] = {
    14: 1,  # Fake Crash
    13: 2,  # Penta Penguin
    12: 3,  # N. Tropy
    15: 4,  # Nitros Oxide
}

#: Key fallback on content plans (#133 PR 4d). A content plan with its garages
#: empty (`boss_garages` off) has no boss race, so the four
#: boss guests have no unlock win either; they join through Keys like the other
#: guests. The counts follow the retail boss order (Ripper Roo, Papu Papu,
#: Komodo Joe, Pinstripe) over the same 1..4 Key range (ruled 2026-10-18).
#: With bosses on (#133 PR 6) their boss races are in the plan, so
#: `fallback_guests` gives them no fallback and they join through their wins,
#: as in a normal room. Normal rooms keep `FALLBACK_KEYS`, where a fallback on
#: a boss guest is refused.
CONTENT_PLAN_FALLBACK_KEYS: Dict[int, int] = {
    **FALLBACK_KEYS,
    10: 1,  # Ripper Roo
    9: 2,   # Papu Papu
    11: 3,  # Komodo Joe
    8: 4,   # Pinstripe
}

#: Inclusive bounds the wire accepts for `fallback_keys`.
FALLBACK_KEYS_MIN = 1
FALLBACK_KEYS_MAX = 4

#: The logic item the fallback counts.
KEY_ITEM = "Key"

#: Boss-win AP code -> engine opponent id. The shared appearance identity table;
#: both Oxide win codes map to Oxide. Not a boss loader or randomizer.
BOSS_WIN_OPPONENTS: Dict[int, int] = {
    35011100: 10,  # Ripper Roo Garage: Boss Race
    35011101: 9,   # Papu Papu Garage: Boss Race
    35011102: 11,  # Komodo Joe Garage: Boss Race
    35011103: 8,   # Pinstripe Garage: Boss Race
    35011104: 15,  # N. Oxide Garage: N. Oxide's Challenge
    35011105: 15,  # N. Oxide Garage: N. Oxide's Final Challenge
}

#: Retail track wins of the three track-kind guests, in wire order.
RETAIL_TRACK_WINS: Dict[int, Tuple[int, ...]] = {
    guest: codes for guest, (codes, kind) in UNLOCK_TRIGGERS.items() if kind == "track"}


#: The five retail bosses by engine id. One of them raced in no boss race of a
#: seed with random bosses has swapped slots with the racer that took its seat.
ORIGINAL_BOSS_IDS: Tuple[int, ...] = (8, 9, 10, 11, 15)


def boss_codes(bosses, racer: int) -> Tuple[int, ...]:
    """The boss win codes that seat `racer` in a `bosses` identity table."""
    return tuple(sorted(int(code) for code, cid in dict(bosses).items() if int(cid) == int(racer)))


def unlock_triggers_for(bosses) -> Dict[int, Tuple[Tuple[int, ...], str]]:
    """The guest unlock triggers for a `bosses` identity table {win code ->
    engine id}: the roster swap (decision 9 of 2026-10-28; ruled 2026-10-30:
    "the slots should be changed out with the bosses").

    A guest drawn as a boss waits for those boss races only, whatever its
    retail track wins say: a drawn boss leaves the opponent pool until the
    player beats them or the garage check is collected. Any other guest keeps
    its retail track wins (N. Tropy, Penta Penguin, Fake Crash). An original
    boss raced nowhere gets an empty set: it took the seat of the racer that
    took its garage, so it races from the start and needs no Keys
    (`fallback_guests`). The retail table gives the retail `UNLOCK_TRIGGERS`
    exactly. A default racer or a custom racer drawn as a boss has no entry here
    because the wire has none: both sides read it from `bosses` (`boss_codes`)."""
    out: Dict[int, Tuple[Tuple[int, ...], str]] = {}
    for guest in GUEST_RACER_IDS:
        track = RETAIL_TRACK_WINS.get(guest, ())
        boss = boss_codes(bosses, guest)
        kind = "boss" if boss else ("track" if track else UNLOCK_TRIGGERS[guest][1])
        out[guest] = (boss or track, kind)
    return out


#: `policy` block, verbatim.
POLICY_SELF_CHARACTER = "never_seat_player"


class HitCharacterLocationClass(LocationClass):
    """The sixteen Hit Character checks as a `LocationClass` (#176 shape).

    Global, not per-track: a hit can land wherever you race, so every check
    parents to the world's root `Menu` region exactly as itemsanity does.
    """

    key = "hit_character"
    display_name = "Hit Character Encounters"
    code_blocks = (HIT_CHARACTER_CODE_BASE,)

    #: The AP region every Hit Character check parents to.
    REGION = "Menu"

    def all_locations(self):
        return [
            (self.location_name(cid), HIT_CHARACTER_CODE_BASE + cid, self.REGION)
            for cid in sorted(characters.CHARACTER_ID_TO_NAME)
        ]

    def location_name(self, engine_id: int) -> str:
        """AP location name for an engine character id, e.g. 'Hit N. Tropy'."""
        return f"Hit {characters.CHARACTER_ID_TO_NAME[int(engine_id)]}"

    def created_location_names(self, options):
        """All sixteen checks when the toggle is on, otherwise none."""
        if options is None:
            return []
        toggle = getattr(options, "hit_character", None)
        if toggle is None:
            return []
        value = getattr(toggle, "value", toggle)
        if not bool(value):
            return []
        return list(self.names())


#: The registered Hit Character class. `Locations.py` registers this instance.
HIT_CHARACTER_CLASS = HitCharacterLocationClass()


# ---------------------------------------------------------------------------
# Deterministic resolution
# ---------------------------------------------------------------------------

def enabled(world) -> bool:
    """Whether this seed enables Hit Character encounters."""
    return bool(world.options.hit_character.value)


def destination_order(seed: int, destination: int) -> List[int]:
    """The seeded draw order for one destination: a permutation of 0..15.

    Derived from the roster seed and the destination key only, through a
    string-seeded `random.Random` (SHA-512 based, independent of
    PYTHONHASHSEED), so it consumes no world RNG and is reproducible anywhere.
    """
    order = list(ALL_RACER_IDS)
    random.Random(f"ctr-hit-order:{int(seed)}:{int(destination)}").shuffle(order)
    return order


def build_encounters(seed: int, fallback=None, content_cups=(), bosses=None, seats=None) -> Dict[str, object]:
    """Build the `hit_character_encounters` block (schema 3) for a uint32 seed.

    `fallback` is the optional `{guest engine id: Key count}` mapping produced
    by `fallback_guests`. It cannot be decided here -- it depends on which
    locations the seed created -- so `resolve_for_generation` builds the block
    without it and `apply_fallback` stamps it in once locations are final.

    `content_cups` is the name indices of a content plan's cups (#133 PR 5b);
    when nonempty the block gains `content_cups` with one order per cup.

    `bosses` is the {boss win code -> raced engine id} table (decision 9);
    None is the retail table. The unlock triggers derive from `seats`
    (`content_bosses.seats`: a code raced nowhere seats -1), `bosses` when None.
    """
    identity = dict(BOSS_WIN_OPPONENTS if bosses is None else bosses)
    derived = unlock_triggers_for(identity if seats is None else seats)
    locations = {
        str(cid): HIT_CHARACTER_CODE_BASE + cid
        for cid in sorted(characters.CHARACTER_ID_TO_NAME)
    }
    tracks = {str(lid): {"order": destination_order(seed, lid)}
              for lid in TRACK_LEVEL_IDS}
    cups = {str(cup): {"order": destination_order(seed, cup)}
            for cup in CUP_IDS}
    fallback = dict(fallback or {})
    triggers: Dict[str, Dict[str, object]] = {}
    for guest in GUEST_RACER_IDS:
        codes, kind = derived[guest]
        entry: Dict[str, object] = {"kind": kind, "any_of": list(codes)}
        if guest in fallback:
            entry["fallback_keys"] = int(fallback[guest])
        triggers[str(guest)] = entry
    bosses = {str(code): int(opponent)
              for code, opponent in sorted(identity.items())}
    block = {
        "schema": HIT_CHARACTER_SCHEMA,
        "locations": locations,
        "policy": {
            "seed": seed,
            "self_character": POLICY_SELF_CHARACTER,
            "draw": POLICY_DRAW,
            "max_guests": MAX_GUESTS,
        },
        "tracks": tracks,
        "cups": cups,
        "unlock_triggers": triggers,
        "bosses": bosses,
    }
    if content_cups:
        block["content_cups"] = {
            str(index): {"order": destination_order(seed, CONTENT_CUP_DESTINATION_BASE + index)}
            for index in sorted(int(i) for i in content_cups)}
    return block


# ---------------------------------------------------------------------------
# The per-race draw (reference; native owns the runtime implementation)
# ---------------------------------------------------------------------------
#
# Generation never simulates races. This reference documents the exact native
# draw ("unhit_first_rotation") and is what the guarantee tests run, so the
# logic below can rely on the guarantees it proves:
#
#   G1  at most three unhit unlocked guests (not the player): all of them are
#       seated in every race.
#   G2  more than three: a window of three rotates through them; each is seated
#       at least once in any ceil(n / 3) consecutive fresh races at one
#       destination while that set is unchanged.
#   G3  the eligible stock ids of the player's pack take every seat the
#       extras leave and rotate. With no default racer held that is at least
#       four seats for seven ids, so each appears within two fresh races. A
#       default racer drawn as a boss is not eligible until its garage is won
#       or collected, and never takes a seat early: with k held, 7 - k stock
#       ids fill at least 4 - k seats, every one of them seated in each race
#       when fewer remain than seats, and the race runs with fewer karts when
#       the extras cannot cover the rest. A held racer's Hit check follows its
#       boss race, which the boss route already implies.
#   G4  the other non-stock ids (checked guests, and Pura when the player is a
#       non-default racer) rotate through the remaining extra-model slots.
#   G5  the sets above change only when a Hit is checked or a guest unlocks,
#       which is monotone and finite, so re-racing one destination and hitting
#       every seated unchecked target reaches every eligible non-player target.

#: Draw cursors start here, so the first walk begins at order position 0.
CURSOR_INIT = 15


def stock(player: int) -> List[int]:
    """The seven ids the player's arcade pack carries (what LOAD_Robots1P writes).

    Seven ids counted up from 0, skipping the player: the seven other defaults
    for a default player, 0..6 for a guest player (Pura then needs an extra).
    """
    out: List[int] = []
    nxt = 0
    for _ in range(7):
        if nxt == player:
            nxt += 1
        out.append(nxt)
        nxt += 1
    return out


def _take(order, member, cursor: int, want: int):
    """Walk `order` cyclically from `cursor + 1`, collecting up to `want` members."""
    picked: List[int] = []
    pos = cursor
    for step in range(1, 17):
        if len(picked) >= want:
            break
        p = (cursor + step) % 16
        if member(order[p]):
            picked.append(order[p])
            pos = p
    return picked, pos


def reference_draw(order, player: int, eligible, unchecked, ai_seats: int,
                   cursors):
    """One fresh field: returns `(field, new_cursors)`.

    `eligible[i]` / `unchecked[i]` are truthy per engine id 0..15 (`unchecked`
    means the Hit location is in the seed and not yet checked). `cursors` is
    `[unhit guests, other non-stock, stock]`. Seat order is unhit guests, then
    other non-stock ids, then stock ids. Never the player, never a duplicate,
    at most `MAX_GUESTS` non-stock ids, at most `ai_seats` opponents: fewer
    only when racers held behind their garages leave the pool short.
    """
    st = set(stock(player))
    c_p, c_x, c_t = cursors
    unhit, c_p = _take(
        order,
        lambda i: i >= 8 and i != player and eligible[i] and unchecked[i],
        c_p, min(MAX_GUESTS, ai_seats))
    free = MAX_GUESTS - len(unhit)
    other, c_x = _take(
        order,
        lambda i: i != player and i not in st and eligible[i] and i not in unhit,
        c_x, min(free, ai_seats - len(unhit)))
    fill, c_t = _take(order, lambda i: i in st and eligible[i], c_t,
                      ai_seats - len(unhit) - len(other))
    # A default racer waiting behind its garage never takes a seat early: when
    # three extra models cannot cover four or more of them, the race runs with
    # fewer karts (ruled 2026-10-30, dispatcher 2026-11-02).
    return unhit + other + fill, [c_p, c_x, c_t]


def reference_opportunity(player: int, eligible, unchecked) -> int:
    """The pad's Hit opportunity: lowest eligible non-player unchecked id, or -1."""
    for cid in ALL_RACER_IDS:
        if cid != player and eligible[cid] and unchecked[cid]:
            return cid
    return -1


# ---------------------------------------------------------------------------
# Key fallback for guests without an unlock win (2026-09-18)
# ---------------------------------------------------------------------------
#
# WHY THIS IS NOT DECIDED IN `generate_early`. A guest is a fallback guest iff
# NONE of its authoritative any-of win locations exists in this seed, and that
# is only final once `create_regions` has run: it depends on option values
# (`slide_coliseum_races`, `turbo_track_races`, `oxide_goal`) AND on per-seed
# displacement draws (the Cortex Vortex pad track drops one destination and
# removes its checks; a custom track can displace another). So the block is
# drawn in `generate_early` (the ONLY RNG consumer here, unchanged) and the
# fallback is stamped into it in `install_rules`, which `Rules.set_rules` calls
# last -- after every location is created and every rule installed, and before
# `fill_slot_data` and `write_spoiler` read the block. No RNG is consumed by
# any of the functions below, so the existing RNG consumption order is
# untouched and generation stays deterministic.

def fallback_guests(created_codes, table=None, triggers=None) -> Dict[int, int]:
    """`{guest engine id: Key count}` for the guests with no unlock win here.

    Pure function of the seed's created AP location codes, so it is directly
    testable without a world. A guest qualifies only when it has a
    `FALLBACK_KEYS` entry (the four bosses never do) and none of its
    authoritative `UNLOCK_TRIGGERS` codes is in `created_codes`. A content
    plan passes `CONTENT_PLAN_FALLBACK_KEYS` as `table`. `triggers` is the
    seed's derived trigger table (`unlock_triggers_for`), retail when None.
    """
    created = {int(code) for code in created_codes}
    triggers = UNLOCK_TRIGGERS if triggers is None else triggers
    return {
        guest: keys
        for guest, keys in sorted((FALLBACK_KEYS if table is None else table).items())
        if not created.intersection(triggers[guest][0])
        and (triggers[guest][0] or guest not in ORIGINAL_BOSS_IDS)
    }


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _fail(message: str) -> None:
    raise OptionError(f"CTR hit_character_encounters: {message}")


def _as_mapping(value, label: str) -> Dict[str, object]:
    """Return a JSON object, or refuse a malformed non-mapping.

    `None` reads as an absent object (the legacy shape); anything else that is
    not a `dict` is malformed wire data and raises `OptionError` here rather
    than surfacing an `AttributeError` from a later `.get`.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        _fail(f"{label} must be a JSON object, got {type(value).__name__}")
    return value


def _is_uint32(value) -> bool:
    return type(value) is int and 0 <= value <= 0xFFFFFFFF


def _is_positive_code(value) -> bool:
    """A positive AP code, bounded to the unsigned 32-bit wire range."""
    return type(value) is int and 0 < value <= 0xFFFFFFFF


def _validate_engine_list(value, label: str, *, expected_set=None,
                          exact_length=None) -> None:
    if not isinstance(value, list):
        _fail(f"{label} must be a list of engine ids, got {type(value).__name__}")
    if any(type(v) is not int or not 0 <= v <= 15 for v in value):
        _fail(f"{label} must contain only engine ids 0..15")
    if len(set(value)) != len(value):
        _fail(f"{label} contains a duplicate engine id")
    if exact_length is not None and len(value) != exact_length:
        _fail(f"{label} must hold exactly {exact_length} engine ids")
    if expected_set is not None and set(value) != set(expected_set):
        _fail(f"{label} must be a permutation of {sorted(expected_set)}, "
              f"got {value}")


def _validate_order(entry, label: str) -> None:
    if not isinstance(entry, dict):
        _fail(f"{label} must be an object with one order list")
    if set(entry) != {"order"}:
        _fail(f"{label} must carry exactly order")
    _validate_engine_list(entry["order"], f"{label}.order",
                          expected_set=ALL_RACER_IDS, exact_length=16)


def _validate_block(block, table=None, content_cups=(), bosses=None, seats=None) -> None:
    """Strictly validate a `hit_character_encounters` block.

    Every structural commitment of the schema-3 contract is enforced exactly:
    exact integer types (bool is rejected even where it compares equal to 0/1),
    the canonical location mapping, the draw policy, one `order` permutation of
    all sixteen engine ids per destination and cup, the six canonical boss-win
    keys with engine-id values, and the guest trigger kinds and authoritative
    any-of win-code sets. `fallback_keys` is optional, must be a real integer
    equal to that guest's `FALLBACK_KEYS` table value, and is refused outright
    on a guest with no table entry. The ORDER itself is not constrained -- any
    permutation is accepted and preserved verbatim -- so a tracker can
    round-trip a block it did not draw.

    `table` is the fallback table the room uses: `FALLBACK_KEYS` for a normal
    room (the default), `CONTENT_PLAN_FALLBACK_KEYS` for a content plan.

    `content_cups` is the name indices of a content plan's cups (#133 PR 5b):
    the block carries `content_cups` exactly when it is nonempty, with exactly
    those keys, each one order. A normal room passes nothing and is refused
    the key.

    `bosses` is the room's {boss win code -> raced racer number} table
    (decision 9), 16 and up for a custom racer; when given, the block's `bosses` must equal it exactly and
    the triggers must be `unlock_triggers_for` it. None keeps the retail
    trigger sets and only range-checks `bosses` (content plans). `seats`, when
    given, is the table the triggers derive from (`build_encounters`).
    """
    expected_triggers = (UNLOCK_TRIGGERS if bosses is None and seats is None
                         else unlock_triggers_for(bosses if seats is None else seats))
    fallback_table = FALLBACK_KEYS if table is None else table
    expected_cups = {str(int(i)) for i in content_cups}
    if not isinstance(block, dict):
        _fail("block must be an object")
    keys = {"schema", "locations", "policy", "tracks", "cups",
            "unlock_triggers", "bosses"}
    if set(block) != (keys | {"content_cups"} if expected_cups else keys):
        _fail("block must carry exactly schema, locations, policy, tracks, "
              "cups, unlock_triggers and bosses, plus content_cups exactly "
              "when the content plan has cups")
    if expected_cups:
        orders = block["content_cups"]
        if not isinstance(orders, dict) or set(orders) != expected_cups:
            _fail("content_cups must map exactly the plan's cup name indices "
                  f"{sorted(expected_cups, key=int)}")
        for index in sorted(expected_cups, key=int):
            _validate_order(orders[index], f"content_cups[{index!r}]")
    schema = block.get("schema")
    if type(schema) is not int or schema != HIT_CHARACTER_SCHEMA:
        _fail(f"unknown schema {schema!r}; expected integer "
              f"{HIT_CHARACTER_SCHEMA} (schema 1 pins are superseded by the "
              "pool draw, and schema 2 carries no fallback_keys, so neither "
              "can be modelled by this apworld)")

    locations = block.get("locations")
    if not isinstance(locations, dict) or set(locations) != {
            str(cid) for cid in range(16)}:
        _fail("locations must map exactly engine ids 0..15 to AP codes")
    codes = []
    for cid in range(16):
        code = locations[str(cid)]
        if type(code) is not int or code != HIT_CHARACTER_CODE_BASE + cid:
            _fail(f"locations[{cid!r}] must be the canonical AP code "
                  f"{HIT_CHARACTER_CODE_BASE + cid}")
        codes.append(code)
    if len(set(codes)) != 16:
        _fail("locations must map to sixteen distinct AP codes")

    policy = block.get("policy")
    if not isinstance(policy, dict):
        _fail("policy must be an object")
    if set(policy) != {"seed", "self_character", "draw", "max_guests"}:
        _fail("policy must carry exactly seed, self_character, draw and "
              "max_guests")
    if not _is_uint32(policy.get("seed")):
        _fail("policy.seed must be an unsigned 32-bit integer")
    if policy.get("self_character") != POLICY_SELF_CHARACTER:
        _fail("policy.self_character must be "
              f"{POLICY_SELF_CHARACTER!r}")
    if policy.get("draw") != POLICY_DRAW:
        _fail(f"policy.draw must be {POLICY_DRAW!r}")
    if type(policy.get("max_guests")) is not int \
            or policy["max_guests"] != MAX_GUESTS:
        _fail(f"policy.max_guests must be the integer {MAX_GUESTS}")

    tracks = block.get("tracks")
    if not isinstance(tracks, dict) or set(tracks) != {
            str(lid) for lid in TRACK_LEVEL_IDS}:
        _fail("tracks must map exactly level ids 0..17")
    for lid in TRACK_LEVEL_IDS:
        _validate_order(tracks[str(lid)], f"tracks[{lid!r}]")

    cups = block.get("cups")
    if not isinstance(cups, dict) or set(cups) != {
            str(cup) for cup in CUP_IDS}:
        _fail("cups must map exactly cup ids 100..104")
    for cup in CUP_IDS:
        _validate_order(cups[str(cup)], f"cups[{cup!r}]")

    triggers = block.get("unlock_triggers")
    if not isinstance(triggers, dict) or set(triggers) != {
            str(cid) for cid in GUEST_RACER_IDS}:
        _fail("unlock_triggers must map exactly guest engine ids 8..15")
    for cid in GUEST_RACER_IDS:
        entry = triggers[str(cid)]
        if not isinstance(entry, dict) or set(entry) not in (
                {"kind", "any_of"}, {"kind", "any_of", "fallback_keys"}):
            _fail(f"unlock_triggers[{cid!r}] must carry exactly kind and "
                  "any_of, optionally plus fallback_keys")
        if "fallback_keys" in entry:
            if cid not in fallback_table:
                _fail(f"unlock_triggers[{cid!r}] must not carry fallback_keys: "
                      "this guest always has its own boss race and has no "
                      "fallback entry")
            count = entry["fallback_keys"]
            if type(count) is not int:
                _fail(f"unlock_triggers[{cid!r}].fallback_keys must be an "
                      f"integer, got {type(count).__name__}")
            if not FALLBACK_KEYS_MIN <= count <= FALLBACK_KEYS_MAX:
                _fail(f"unlock_triggers[{cid!r}].fallback_keys must be in "
                      f"{FALLBACK_KEYS_MIN}..{FALLBACK_KEYS_MAX}, got {count}")
            if count != fallback_table[cid]:
                _fail(f"unlock_triggers[{cid!r}].fallback_keys must be the "
                      f"table value {fallback_table[cid]}, got {count}")
        expected_codes, expected_kind = expected_triggers[cid]
        if entry.get("kind") != expected_kind:
            _fail(f"unlock_triggers[{cid!r}].kind must be {expected_kind!r}")
        any_of = entry.get("any_of")
        if not isinstance(any_of, list) or (expected_codes and not any_of):
            _fail(f"unlock_triggers[{cid!r}].any_of must be a non-empty list")
        if any(not _is_positive_code(code) for code in any_of):
            _fail(f"unlock_triggers[{cid!r}].any_of must hold positive "
                  "bounded integer AP codes")
        if len(set(any_of)) != len(any_of):
            _fail(f"unlock_triggers[{cid!r}].any_of contains a duplicate code")
        if set(any_of) != set(expected_codes):
            _fail(f"unlock_triggers[{cid!r}].any_of must be exactly "
                  f"{sorted(expected_codes)}")

    wire_bosses = block.get("bosses")
    canonical_boss_keys = {str(code) for code in BOSS_WIN_OPPONENTS}
    if not isinstance(wire_bosses, dict) or set(wire_bosses) != canonical_boss_keys:
        _fail("bosses must map exactly the six canonical boss-win AP codes "
              f"{sorted(canonical_boss_keys)}")
    for code, opponent in block["bosses"].items():
        if type(opponent) is not int or not (0 <= opponent <= 15 or opponent in (bosses or {}).values()):
            _fail(f"bosses[{code!r}] must be an engine id 0..15, or a custom racer that boss race seats")
    if bosses is not None and {int(c): o for c, o in block["bosses"].items()} != {
            int(c): int(o) for c, o in dict(bosses).items()}:
        _fail("bosses must name the racer each boss race actually seats "
              f"{ {int(c): int(o) for c, o in dict(bosses).items()} }")


# ---------------------------------------------------------------------------
# Universal Tracker restore
# ---------------------------------------------------------------------------

def restore_from_wire(world, passthrough: Dict[str, object], table=None,
                      content_cups=(), bosses=None, seats=None) -> None:
    """Pin the connected seed's Hit Character block instead of re-drawing.

    The scalar, the global schema and the block must agree, and every malformed
    shape is refused rather than silently re-rolled:

      * an enabled scalar with no block is a contradiction (a fresh enabled
        seed always emits the block);
      * a false or absent scalar with ANY present block -- including an
        explicit null -- is a contradiction;
      * an enabled feature whose global `ctr_options.schema_version` is
        missing, a non-integer/bool, below the schema-16 boundary, or above the
        signed 32-bit ceiling native's int32 reader can represent is refused:
        the native legacy early return would otherwise admit the scalar while
        ignoring the block, so the apworld refuses instead of accepting a block
        that can never be activated or one that a truncating reader could
        misread. An integer global schema in 16..2147483647 is accepted as long
        as the block's own known version 3 validates;
      * a present block with an unknown schema or a malformed shape is
        refused. That includes the superseded schema 1 AND schema 2: a schema-2
        seed (0.2.1-alpha2) carries no `fallback_keys`, so reading it as
        schema 3 would silently assert "no guest needs a fallback", which is
        not something the older apworld ever decided. Refusing with the named
        expected schema is the same visible break alpha1 to alpha2 had, and
        matches the native client's admission refusal for the same seed.

    A pre-feature wire (neither scalar nor block) restores to off, which is the
    correct reading of a seed that has no encounters, regardless of the global
    schema. `ctr_options.hit_character`, when present, must be an actual JSON
    boolean. The restored block is kept verbatim: no seed and no array is
    redrawn. Any previously cached block is cleared before validation so a
    refused restore never leaves a stale valid seed active. A content plan
    passes `CONTENT_PLAN_FALLBACK_KEYS` as `table` and its cups' name indices
    as `content_cups` (#133 PR 5b), and the {boss win code -> raced engine
    id} table its plan's encounters seat as `bosses` (job J11, decision 9),
    with `seats` for the triggers (`build_encounters`).
    """
    world.ctr_hit_character_encounters = None
    world.ctr_hit_character_seed = None
    world.ctr_hit_character_fallback = {}
    world.ctr_hit_character_restored = False

    passthrough = _as_mapping(passthrough, "slot_data passthrough")
    co = _as_mapping(passthrough.get("ctr_options"), "ctr_options")

    scalar_present = "hit_character" in co
    raw_scalar = co.get("hit_character")
    if scalar_present and type(raw_scalar) is not bool:
        raise OptionError(
            "CTR hit_character_encounters: ctr_options.hit_character must be "
            f"a boolean, got {type(raw_scalar).__name__}.")
    enabled = raw_scalar is True

    if "hit_character_encounters" not in passthrough:
        if enabled:
            raise OptionError(
                "CTR hit_character_encounters: this seed reports "
                "ctr_options.hit_character enabled but carries no "
                "hit_character_encounters block. Refusing to re-roll the "
                "encounter data; the seed and tracker disagree.")
        return

    if not enabled:
        raise OptionError(
            "CTR hit_character_encounters: this seed carries an encounter "
            "block but ctr_options.hit_character is false or absent. Refusing "
            "to guess which is authoritative.")

    block = passthrough.get("hit_character_encounters")
    if block is None:
        raise OptionError(
            "CTR hit_character_encounters: the encounter block is present but "
            "null; refusing a malformed block.")

    global_schema = co.get("schema_version")
    if (type(global_schema) is not int
            or not GLOBAL_SCHEMA_MIN <= global_schema <= GLOBAL_SCHEMA_MAX):
        raise OptionError(
            "CTR hit_character_encounters: ctr_options.hit_character is "
            "enabled but ctr_options.schema_version is "
            f"{global_schema!r}; an enabled encounter block requires an "
            f"integer global schema_version in {GLOBAL_SCHEMA_MIN}.."
            f"{GLOBAL_SCHEMA_MAX}.")

    # A server's JSON slot_data carries lists, but slot_data read back from a
    # packed .archipelago (the tracker fuzz hook does this) carries tuples.
    # Both are the same wire value, so normalize before the strict list checks.
    # A JSON block is kept as the same object (restore is verbatim).
    if _has_tuple(block):
        block = _tuples_to_lists(block)
    _validate_block(block, table, content_cups, bosses=bosses, seats=seats)
    world.ctr_hit_character_encounters = block
    world.ctr_hit_character_seed = int(block["policy"]["seed"])
    # The fallback determination is part of the restored data, not something a
    # tracker may re-derive: a UT regeneration does not have the original
    # seed's option values or displacement draws. `resolve_fallback` reads it
    # back out of this block because of the flag below.
    world.ctr_hit_character_restored = True
    world.ctr_hit_character_fallback = {
        int(guest): int(entry["fallback_keys"])
        for guest, entry in block["unlock_triggers"].items()
        if "fallback_keys" in entry
    }


def _has_tuple(value) -> bool:
    """Whether `value` contains a tuple anywhere, recursively."""
    if isinstance(value, tuple):
        return True
    if isinstance(value, dict):
        return any(_has_tuple(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_tuple(item) for item in value)
    return False


def _tuples_to_lists(value):
    """Copy `value` with every tuple turned into a list, recursively."""
    if isinstance(value, dict):
        return {key: _tuples_to_lists(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_tuples_to_lists(item) for item in value]
    return value


# ---------------------------------------------------------------------------
# Encounter predicates and all-sixteen reachability (tickets 07 / 08)
# ---------------------------------------------------------------------------
#
# Every enabled Hit check gets a real rule here. The rule is an OR over the
# target's structurally available encounter routes, ANDed with the seed's hit
# method. A route proves four things, exactly as the contract's reachability
# section requires:
#
#   1. the route is enabled and available (a retail ordinary track or an
#      enabled boss race; missing or custom-displaced content is dropped);
#   2. the route is accessible (the physical pad's hub and final entrance rule
#      for an ordinary route, the boss race location's region and rule for a
#      boss route), respecting racer-locked pads through the seed's
#      destination -> physical pad map;
#   3. the target actually appears there for SOME obtainable, selectable player
#      racer, never the target itself (`never_seat_player`). Owning the target's
#      playable unlock item is never an appearance proof, and the starting
#      racer is never assumed to be the only choice;
#   4. a reachable hit method exists (HIT_METHOD_ITEMS with Itemsanity, ordinary
#      vanilla supply otherwise).
#
# ORDINARY ROUTES (pool draw, block schema 3). Every Hit-supported ordinary
# destination (the sixteen retail tracks and the two trial Trophy tracks) is a
# route for every target, because native draws each race from the whole pool
# (`reference_draw`). The guarantees G1 to G5 above make "the pad is accessible
# with a selectable racer other than the target" sufficient: re-racing that
# destination and hitting each seated unchecked target seats every eligible
# target within a bounded number of races, and native keeps a won pad offering
# a Trophy re-race while any eligible non-player target has an unchecked Hit.
# Since #133 PR 5c the legacy custom content counts the same way: the Cortex
# Vortex pad track and a custom track that took a Gem Cup over seat the same
# pool draw (`_build_custom_routes`).
# A guest additionally needs its authoritative any-of trigger (a reachable
# completed win), captured once after every Trophy rule is installed. A boss is
# therefore in the pool only after its clear. Cups are extra opportunities and
# are not modelled. Schema 1 pinned each guest to one or two destinations and
# reserved a guest seat against default targets; both are superseded.
#
# ROSTER SWAP. A racer drawn as a boss waits for that boss race, default racers
# too: its ordinary routes need the boss win, which the boss route already
# implies, so its Hit check follows the garage. An original boss raced nowhere
# has an empty any-of, no Key term, and its ordinary routes open at once.
#
# KEY FALLBACK. A guest whose any-of wins do not EXIST in this seed carries
# `Key >= N` in place of the trigger term (`FALLBACK_KEYS`). Because that term
# sits inside the Hit check's own rule, the generator guarantees those Keys are
# reachable whenever the Hit check must be; under `accessibility: minimal` the
# check may be left unreachable like any other non-goal check.
#
# BOSS ROUTES. A racer can be hit during a boss race that seats it whether or
# not the boss is cleared. The route comes from the emitted `bosses` identity
# table (the shared resolved-identity source), so a resolved identity
# substitution moves the route with the table: with boss opponent shuffle
# (decision 9 of 2026-10-28) the route follows the racer drawn for that
# garage, the garage's retail boss loses it, and a default racer drawn as a
# boss gains one. The guest unlock triggers derive from the same table
# (`unlock_triggers_for`). A boss race removed by options (for example
# `oxide_goal: disabled`) simply produces no boss route.
#
# SELF. `never_seat_player`: the target is never the player's own racer, so a
# route's appearance players are every roster racer except the target, or the
# pad's racer lock when that lock is not the target. Owning the target is never
# an appearance proof.
#
# STRUCTURAL FAILURES RAISE. A target with no structurally available route at
# all -- every retail route missing/displaced, or every route pad locked to the
# target itself -- is a configuration error, not an inventory state, and raises
# a clear `OptionError`. A missing trigger alone is no longer such a failure
# for the four fallback guests; for a boss-kind guest without a fallback entry
# it still is, since only its own boss race could seat it.
# Ordinary missing inventory stays a False predicate, because
# receiving the missing items can resolve it. No target is ever omitted.

#: Turbo can earn a squash, but progression never requires that collision.
#: N. Tropy Clock has no attributed attacker. Both still have their use checks.
HIT_METHOD_ITEMS: Tuple[str, ...] = (
    "Bomb", "Missile", "TNT", "Beaker", "Shield Bubble", "Mask", "Warpball",
    "Bomb x3", "Missile x3",
)
LEGACY_HIT_METHOD_ITEMS = ("Bomb", "Missile", "Bomb x3", "Missile x3")


def hit_methods_for(world, code: int) -> Tuple[str, ...]:
    """UT regenerates the connected room. Read its exported Hit gate so old
    rooms keep their original four weapons even with the updated world.

    AP persistence can change lists to tuples. The weapon order is immaterial.
    Look only at the mandatory gate, never at an optional route alternative.
    Rooms without exported hint rows conservatively use the original rule.
    """
    slot_data = getattr(world.multiworld, "re_gen_passthrough", {}).get(world.game)
    if not slot_data:
        return HIT_METHOD_ITEMS
    logic = slot_data.get("win_logic")
    rows = logic.get("checks") if isinstance(logic, dict) else None
    row = rows.get(str(code)) if isinstance(rows, dict) else None
    if not isinstance(row, dict) or row.get("kind") != "hint":
        return LEGACY_HIT_METHOD_ITEMS
    rule = row.get("rule")
    if not isinstance(rule, (list, tuple)) or not rule:
        return LEGACY_HIT_METHOD_ITEMS
    expected = {world.item_name_to_id[name] for name in HIT_METHOD_ITEMS}
    for term in (rule[1:] if rule[0] == "all" else (rule,)):
        if (isinstance(term, (list, tuple)) and len(term) == 4
                and tuple(term[:3]) == ("items", "sum", 1)
                and isinstance(term[3], (list, tuple)) and len(term[3]) == len(expected)
                and all(type(i) is int for i in term[3]) and set(term[3]) == expected):
            return HIT_METHOD_ITEMS
    return LEGACY_HIT_METHOD_ITEMS


#: AI opponents in an ordinary/trial race: eight drivers including the player.
ORDINARY_FIELD_SIZE = 7
#: AI opponents in the retail Purple cup: five drivers including the player.
#: Cups are optional extra opportunities, so required logic never uses this.
PURPLE_CUP_FIELD_SIZE = 4


def _location_name_by_code(world) -> Dict[int, str]:
    """Invert the world's frozen location name -> code table."""
    return {int(code): name for name, code in world.location_name_to_id.items()}


#: Trial destinations and the option that gives each a Trophy Race. A trial
#: pad always exists (its Time Trials live there), but it only hosts an AI race
#: when its race option is at least `trophy_race`; native refuses a Hit
#: opportunity on an invalid trial row the same way.
TRIAL_RACE_OPTIONS: Dict[int, str] = {
    16: "slide_coliseum_races",
    17: "turbo_track_races",
}


