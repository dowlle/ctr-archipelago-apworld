"""Items fixed to their own check on a content plan (one generator row 4).

The plan's optional `fixed_items` record names what the seed fixes:

  * `keys`: `shuffle_keys: off` on a plan with boss garages. Each base Key stays
    on its boss completion check. Without garages there is no boss check, so the
    Keys shuffle.
  * `gems`: `shuffle_gems: off` with all five Gem Cups in the seed. Each base Gem
    stays on `<Colour> Gem Cup: Gem`. With any Gem Cup missing all five shuffle,
    with no message, also on a Gems goal (ruled 2026-10-30).
  * `oxide_1_filler`: `oxide_1_optional: filler` with `oxide_goal: 101_percent`.
    N. Oxide's Challenge holds a Wumpa Fruit, as on the original generator. That
    copy is no ledger row and no filler slot, so it never enters the trap draw,
    and the goal check keeps its own filler slot.

    Every other check that only N. Oxide's Challenge can pay holds a Wumpa Fruit
    too (Rulebook, 2026-11-30): "Hit Nitros Oxide" when he is met nowhere else
    (or the Hit check of the racer who takes his races),
    and every check of Oxide Station when no other race uses the track. Those
    are `filler_pins`, derived from the plan alone, so the wire does not change.
    Unlike the race win they are ordinary filler slots of the ledger: the plan
    reserves them (`filler_reserve`) and `create_items` leaves as many filler
    items out of the pool as it locks Wumpa Fruit there.

The record is present only with something in it, so other plans keep their wire.
Which check holds what is not on the wire: `placements` reads it from the record
and the ledger, on both sides. Extras stay shuffled. A from-pool start takes an
extra first, then a pinned copy: a colour with no copy left leaves its Gem Cup a
free check, and with fewer than four Keys left the last garages are free checks.

With vanilla requirements and Gems fixed, the physical five-Gem pad keeps that
gate whatever sits on it. A Gem Cup there could need its own Gem, so the placement
draws again (seat_content), and the Relic Race there holds no tier check: 17
counts eligible checks, and the item counts stay exact (relic guard, dispatcher
decision of 2026-10-30, `guarded_track`). A Turbo Track on another pad is an
ordinary track.

With vanilla requirements a fixed first Key sits behind 4 Trophies, and the later
races of every pad behind that Key, so few checks are open before it. The
placement and the mode order draw again until FIRST_KEY_CHECKS are, and until
`first_key_path` finds room for what opens the Key. Only a check that can hold
progression in front of the Key counts: not a CTR Token behind a Trophy win or
letter items, a stat term or an excluded check. The best draw stands: no seed is
refused for this. The start bootstrap seats that path before the fill, which would
otherwise fill those few checks with other items. A whole plan is judged once it
exists (content_opening), and draws again when its opening does not fit.

Random garages draw their kind before the fill, so a fixed Key or Gem can sit
behind a garage that needs it: `draw_garages` draws again, and what stays stuck
asks Trophies instead (Rulebook: a requirement that cannot be proven is replaced).
Pads need nothing of the kind: the simulated playthrough holds the pins as its
stand-ins, so a pad only asks for what the simulated player holds there.
"""
from Options import OptionError

from . import content_bosses, content_cups, content_item_pool, content_requirements, custom_racers, hub_gates, sphere0_guard

FEATURE = "fixed_items_v1"
KEYS = ("keys", "gems", "oxide_1_filler")
#: The check of Gem Cup colour 0 (Red) to 4 (Purple).
GEM_CHECK = 35011200
GEM_NAMES = tuple(f"{colour.title()} Gem" for colour in content_item_pool.COLOURS)
FILLER = "Wumpa Fruit"
#: The physical pad that asks for all five Gems with vanilla requirements.
GEM_PAD = next(physical for physical, kind in content_requirements.PHYSICAL_KIND.items()
               if kind == "track" and content_requirements.vanilla_rule(physical) == ("EachGem", 5))
GARAGE_REDRAWS = content_requirements.PLACEMENT_REDRAWS
#: With vanilla requirements a fixed first Key sits behind 4 Trophies, and every
#: multi-race pad's later races need that Key. Fill failures sit on seeds with
#: fewer checks than this open before it (measured on row 4's CI failures), so the
#: placement and the mode order draw again below it.
FIRST_KEY_CHECKS = 9
#: The first fixed Key sits behind this many Trophies with vanilla requirements.
FIRST_KEY_TROPHIES = content_bosses.VANILLA_TROPHIES[0]
#: Steps of first_key_path.
TROPHY, BOOST = "Trophy", "boost"


def error(message):
    raise OptionError("CTR content plan: " + message)


def settings(options, bosses, gem_cups):
    """The plan's `fixed_items` record; {} when nothing is fixed. `gem_cups` lists
    the Gem Cup colours in the seed."""
    out = {}
    if not options.shuffle_keys.value and bosses is not None:
        out["keys"] = True
    if not options.shuffle_gems.value and set(gem_cups) == set(range(len(GEM_NAMES))):
        out["gems"] = True
    if bosses is not None and bosses["oxide_goal"] == content_bosses.GOAL_FINAL and int(options.oxide_1_optional.value) == 2:
        out["oxide_1_filler"] = True
    return out


def first_key_path(pads, shop=0, boost_ladder=False, cost=range(5)):
    """The items to seat, in order, to reach a first Key fixed behind
    FIRST_KEY_TROPHIES Trophies: a list of `TROPHY` and `BOOST`, or None when there
    is no room. `pads` lists the pads open before the Key, as (Trophies the pad
    asks, [boost ranks of the checks its first race opens], does it bank fruit).
    Every Trophy and boost rank takes one of the open checks, so a step only counts
    while a check is free, and the start needs its own minimum of open checks.
    `shop` slots of the first hub join once a pad banks fruit. With `boost_ladder`
    the first rank has to fit too, or the first Key opens races nobody can win.
    Arenas, cups and boost terms on the near pads can leave too few. `cost` is the
    number of items each boost rank takes (boost_tree.BoostTree.cost)."""
    if sum(not rank for asked, ranks, _track in pads if not asked for rank in ranks) < sphere0_guard.MIN_STARTING_CHECKS:
        return None
    top = max([rank for _trophies, ranks, _track in pads for rank in ranks] + [int(boost_ladder)])
    paths = {(0, 0): []}
    todo = [(0, 0)]
    while todo:
        trophies, boost = todo.pop(0)
        if trophies >= FIRST_KEY_TROPHIES and boost >= int(boost_ladder):
            return paths[(trophies, boost)]
        open_ranks = [(rank, track) for asked, ranks, track in pads if asked <= trophies for rank in ranks
                      if rank <= boost]
        free = len(open_ranks) + (shop if any(track for _rank, track in open_ranks) else 0) - trophies - cost[boost]
        for step, item in (((trophies + 1, boost), TROPHY), ((trophies, boost + 1), BOOST)):
            if (step not in paths and step[1] <= top and step[0] <= FIRST_KEY_TROPHIES
                    and free >= (cost[step[1]] - cost[boost] or 1)):
                paths[step] = paths[(trophies, boost)] + [item]
                todo.append(step)
    return None


def check_settings(plan):
    """Shape of a plan's `fixed_items` record, and that what it fixes exists."""
    record = plan["fixed_items"]
    if not isinstance(record, dict) or not record or set(record) - set(KEYS) or any(v is not True for v in record.values()):
        error("fixed_items must be a nonempty mapping of keys, gems and oxide_1_filler, each true when present.")
    bosses = plan.get("bosses")
    if "keys" in record and bosses is None:
        error("fixed_items.keys needs boss garages.")
    if "gems" in record and {e["id"] for e in plan["entries"] if e["kind"] == content_cups.KIND
                             and content_cups.gem_colour(e["id"]) is not None} \
            != {f"entry/gem_cup:{colour}" for colour in range(len(GEM_NAMES))}:
        error("fixed_items.gems needs all five Gem Cups.")
    if "oxide_1_filler" in record and (bosses is None or bosses["oxide_goal"] != content_bosses.GOAL_FINAL
                                       or not bosses["oxide_1_optional"]):
        error("fixed_items.oxide_1_filler belongs to oxide_goal 101_percent with oxide_1_optional.")
    return record


def placements(record, base, copies):
    """{location code: item name} of a `fixed_items` record. `base` holds the base
    copies of the Keys and Gems, `copies` what the pool has of them after from-pool
    starts."""
    out = {}
    if record.get("keys"):
        out.update(dict.fromkeys(content_bosses.BOSS_CODES[:max(0, min(base["Key"], copies["Key"]))], "Key"))
    if record.get("gems"):
        out.update({GEM_CHECK + colour: name for colour, name in enumerate(GEM_NAMES)
                    if base[name] and copies[name] > 0})
    if record.get("oxide_1_filler"):
        out[content_bosses.OXIDE_FIRST] = FILLER
    return out


def filler_pins(oxide_1_racer, garage_racers, hit_checked, lap_code, raced_elsewhere, customs=()):
    """{location code: FILLER} of the checks only N. Oxide's Challenge can pay,
    before the plan's checks exist (`plan_filler_pins` reads the finished plan).

    The Hit check of the racer his two races seat (N. Oxide himself, or the racer
    who takes his races with `boss_oxide_in_pool`), when no ordinary garage seats
    that racer: a garage racer joins the pads only once their own garage is
    beaten, and the first race is then the only way to meet the other. The Final
    Challenge ends the seed, so it is no other route. Oxide Station's lap when no
    pad, cup or garage races the track. `customs` is the seed's custom racers."""
    out = {}
    if hit_checked and oxide_1_racer not in garage_racers:
        out[custom_racers.racer_hit_code(oxide_1_racer, customs)] = FILLER
    if lap_code is not None and not raced_elsewhere:
        out[lap_code] = FILLER
    return out


def plan_filler_pins(plan):
    """`filler_pins` read from a finished plan: the same checks, from its
    encounters, boss entries and routes. Any check of the first race's track
    whose every route is one of N. Oxide's two races, the first among them,
    counts, so a check the track keeps after the rules of 2026-11-18 and 2026-11-20 follows."""
    if not plan.get("fixed_items", {}).get("oxide_1_filler"):
        return {}
    entries = {e["id"]: e for e in plan["entries"]}
    own = [enc for enc in plan["encounters"] if enc["pad_id"] == f"garage:{content_bosses.OXIDE_GARAGE}"]
    first = next((enc for enc in own if enc["index"] == 0), None)
    if first is None:
        return {}
    racer = lambda enc: entries[enc["entry_id"]]["opponent"]["character_id"]
    garages = {racer(enc) for enc in plan["encounters"] if enc not in own}
    codes = {check["location"] for check in plan["checks"]}
    customs = plan.get("custom_racers", ())
    out = filler_pins(racer(first), garages, custom_racers.racer_hit_code(racer(first), customs) in codes, None, True,
                      customs)
    track = entries[first["entry_id"]]["track_id"]
    races = {enc["id"] for enc in own}
    for check in plan["checks"]:
        encounters = {route.get("encounter_id") for route in check["routes"]}
        if check.get("owner") == track and encounters <= races and first["id"] in encounters:
            out[check["location"]] = FILLER
    return out


def plan_placements(plan):
    """`placements` read from a finished plan's record and ledger."""
    names = {content_item_pool.ITEMS[name]: name for name in ("Key",) + GEM_NAMES}
    rows = [row for row in plan["items"]["rows"] if row["item"] in names]
    return placements(plan.get("fixed_items", {}), {names[r["item"]]: r["base"] for r in rows},
                      {names[r["item"]]: r["base"] + r["extra"] - r["start_from_pool"] for r in rows})


def locked_copies(pins):
    """{item name: copies} the pins take from the ledger. The Wumpa Fruit is no
    ledger row."""
    out = {}
    for name in pins.values():
        if name != FILLER:
            out[name] = out.get(name, 0) + 1
    return out


def guarded_track(mode, record, pads, entries):
    """The track id whose Relic Race stands on the physical five-Gem pad under
    the relic guard, or None. `mode` is the pad requirement mode."""
    if mode != "vanilla" or not record.get("gems"):
        return None
    pad = next((p for p in pads if p["id"] == f"pad:{GEM_PAD}"), None)
    entry = next((e for e in entries if pad is not None and e["id"] == pad["entry_id"]), None)
    return entry["track_id"] if entry is not None and entry["kind"] == "track" and "relic" in entry["modes"] else None


def stuck_garages(requirements, rows, pins, pads, rules=None):
    """Garages that stay shut with every free copy held, when a pinned Key or Gem
    only comes from its check. A pad is taken as open once its hub Keys are held:
    a pad's requirement is drawn after the garages, around them. `rules` {pad id:
    predicate} names those that are not (vanilla pads). Drawn hub gates are proven
    around the garages (hub_gates.payable), so the usual Keys count here too."""
    from .content_opening import term_met
    way = {"free": dict(op="always"), **hub_gates.ways()}
    held = {row.item: row.remaining + row.start_from_pool + row.start_additional for row in rows}
    key = content_item_pool.ITEMS["Key"]
    gem_gates = {}
    for pad in pads:
        colour = content_cups.gem_colour(pad["entry_id"]) if pad["entry_id"] else None
        if colour is not None:
            physical = int(pad["id"].removeprefix("pad:"))
            gem_gates[GEM_CHECK + colour] = (way[hub_gates.way_in(int(pad["hub_id"].removeprefix("hub:")), physical)],
                                             (rules or {}).get(pad["id"], way["free"]))
    waiting = {code: name for code, name in pins.items() if name != FILLER}

    def met(predicate):
        if predicate["op"] == "count":
            return held.get(predicate["item"], 0) >= predicate["count"]
        return sum(held.get(code, 0) for code in predicate["items"]) >= predicate["count"]

    while True:
        shut = {g for g, predicate in requirements.items()
                if content_bosses.GARAGES[g][2] > held.get(key, 0) or not met(predicate)}
        gained = [code for code in waiting if (all(term_met(node, held) for node in gem_gates[code]) if code in gem_gates
                                               else content_bosses.BOSS_CODES.index(code) not in shut)]
        if not gained:
            return sorted(shut)
        for code in gained:
            item = content_item_pool.ITEMS[waiting.pop(code)]
            held[item] = held.get(item, 0) + 1


def draw_garages(rng, record, rows, vanilla, pins, pads, near=None, rules=None):
    """{garage: predicate} of the four ordinary garages. Without a pin, or with
    the Trophy table of vanilla requirements, this is the plain draw. Otherwise a
    roll that leaves a garage stuck behind its own pins is drawn again, at most
    GARAGE_REDRAWS times. A garage still stuck asks for the first kind no pin holds,
    Trophies when the seed has them, and a pool with no such kind is refused.
    `near` counts the checks in front of a fixed first Key: its garage may ask at
    most half of them (the final capacity check, see `first_key_path`). `rules` as
    in `stuck_garages`."""
    out = content_bosses.draw_requirements(rng, record, rows, vanilla)
    if vanilla or not locked_copies(pins):
        return out
    limit = max(1, near // 2) if near is not None and "Key" in pins.values() else None

    def too_wide(drawn):
        return limit is not None and drawn[0]["count"] > limit

    for _ in range(GARAGE_REDRAWS):
        if not stuck_garages(out, rows, pins, pads, rules) and not too_wide(out):
            return out
        out = content_bosses.draw_requirements(rng, record, rows, vanilla)
    by_name = {row.name: row for row in rows}
    pinned = set(locked_copies(pins))
    for g in stuck_garages(out, rows, pins, pads, rules):
        kinds = [o for o in content_bosses.garage_options(by_name, g, record["requirement_level"]) if not pinned & set(o[1])]
        if not kinds:
            error("a boss garage can only ask for Keys or Gems that sit behind the garages themselves. Add other "
                  "items to item_pool or shuffle the Keys or Gems. No content was changed.")
        _label, names, _weight, low, high = kinds[0]
        out[g] = content_bosses._predicate(by_name, names, rng.randint(low, high))
    if too_wide(out):
        kinds = [o for o in content_bosses.garage_options(by_name, 0, record["requirement_level"])
                 if not pinned & set(o[1]) and o[3] <= limit]
        if kinds:
            _label, names, _weight, low, high = min(kinds, key=lambda o: o[3])
            out[0] = content_bosses._predicate(by_name, names, rng.randint(low, min(high, limit)))
    return out


def place(world, pins, names):
    """Lock the pins on their checks. Returns the placed copies: they are no
    created pool items (content_item_pool)."""
    items = []
    for code, name in sorted(pins.items()):
        item = world.create_item(name)
        world.get_location(names[code]).place_locked_item(item)
        items.append(item)
    return items


def restore_options(world, plan):
    """Universal Tracker: the options follow the record, for code that reads them."""
    record = plan.get("fixed_items", {})
    world.options.shuffle_keys.value = int("keys" not in record)
    world.options.shuffle_gems.value = int("gems" not in record)
    if "oxide_1_filler" in record:
        world.options.oxide_1_optional.value = 2
