"""Hub gates with a drawn price, and garages that do not follow the pads (0.4.0).

`hub_gate_requirements: randomized` gives each of the four hub gates a price of its
own, drawn as a boss garage's: one item with a count, or one family sum. The plan
then has `hub_gates` (GATE_FEATURE) and one requirement record per way in (`ways`),
which every pad and garage behind a gate names instead of `keys:<n>`.
`garage_requirements` lets the garages ask the Trophy table or a drawn price
whatever the pads do; the plan's key of that name stands only where the two differ
(GARAGE_FEATURE).

Draws come from streams of their own (`stream`), so one setting moves no other draw.
A set of prices counts only when `payable` finds a way through all four gates in the
checks in front of them, with fixed Keys and Gems on their own checks. When none does
within REDRAWS the gates ask their usual Keys, which every layout is made for. With
all gates open nothing else changes, so what the usual Keys prove still holds.
"""
import random
from collections import Counter

from . import content_bosses, content_item_pool

KEY, GATE_FEATURE = "hub_gates", "hub_gates_v1"
GARAGE_KEY, GARAGE_FEATURE = "garage_requirements", "garage_requirements_v1"
#: Every gate in the bit order the game records doors in: (depth on the garages'
#: scale, usual Keys).
GATES = {"valley": (0, 1), "glacier": (1, 2), "citadel": (2, 3), "cups": (1, 2)}
KEY_ITEM = content_bosses.KEY_ITEM
USUAL = {gate: dict(op="count", item=KEY_ITEM, count=keys) for gate, (_depth, keys) in GATES.items()}
REDRAWS = 64
#: Full draws of a plan that may still draw prices (content_plan._draw_fitting).
PLAN_REDRAWS = 16
CUPS_ROOM = range(100, 105)


def on(options):
    return bool(options.hub_gate_requirements.value)


def garages_vanilla(options):
    """Do the garages ask the Trophy table?"""
    own = int(options.garage_requirements.value)
    return own == 1 or own == 0 and int(options.warppad_unlock_requirements.value) == 0


def garage_mode(plan):
    """The requirement mode the garages of a plan follow."""
    return plan.get(GARAGE_KEY, plan.get("pad_requirements", {}).get("mode"))


def stream(world, name):
    """A random stream of its own for this draw of the plan. It reads the world's
    stream without moving it, so a replayed draw repeats it."""
    peek = random.Random()
    peek.setstate(world.random.getstate())
    return random.Random(f"ctr-{name}:{peek.getrandbits(64)}")


def ways(prices=USUAL):
    """{requirement id: predicate} of the five ways in."""
    both = lambda *terms: dict(op="all", terms=list(terms))
    return {"hub:valley": prices["valley"], "hub:glacier": prices["glacier"],
            "hub:citadel": both(prices["glacier"], prices["citadel"]),
            "hub:cups": both(prices["valley"], prices["cups"]),
            "hub:oxide": both(prices["valley"], dict(op="count", item=KEY_ITEM, count=content_bosses.OXIDE_KEYS))}


def way_in(hub, physical=None):
    """The requirement id of a place in `hub` (its LevelID)."""
    return ("hub:cups" if physical in CUPS_ROOM else
            {25: "hub:valley", 26: "free", 27: "hub:valley", 28: "hub:glacier", 29: "hub:citadel"}[hub])


def missing(node, held, supply):
    """The item codes a counted requirement still asks, out of `supply` ({code:
    copies}, the plentiful first), or None when it does not hold them."""
    if node["op"] == "always":
        return []
    codes = node["items"] if "items" in node else [node["item"]]
    if node["op"] == "distinct":
        have = [code for code in codes if held[code]]
        free = [code for code in codes if not held[code] and supply[code] > 0]
        need = max(0, node["count"] - len(have))
    else:
        need = max(0, node["count"] - sum(held[code] for code in codes))
        free = [code for code in sorted(codes, key=lambda code: -supply[code]) for _ in range(supply[code])]
    return free[:need] if len(free) >= need else None


def payable(prices, pads, garages, rules, spots, supply, rewards):
    """Is there a way through all four gates that spends at most half of the checks
    open at each step? `pads` holds the plan's pads, `garages` {garage: predicate},
    `rules` {pad id: first requirement} where it is known, `spots` {pad id: checks
    its first race opens}, `supply` the free copies per item code and `rewards`
    {pad or garage id: item code fixed there}."""
    from .content_opening import term_met
    way, held, spent, taken = ways(prices), Counter(), 0, set()
    supply, rules = Counter(supply), {**rules, **{f"garage:{g}": node for g, node in garages.items()}}
    way["free"] = dict(op="always")
    entrance = {pad["id"]: way[pad["entrance_req"]] for pad in pads if pad["entry_id"] is not None}
    entrance.update({f"garage:{g}": way[way_in(26 + g)] for g in garages})
    while True:
        near = [place for place, node in entrance.items() if term_met(node, held)]
        opened = [place for place in near if place not in rules or term_met(rules[place], held)]
        fixed = [place for place in opened if place in rewards and place not in taken]
        if fixed:
            taken.update(fixed)
            held.update(rewards[place] for place in fixed)
            continue
        closed = [node for node in prices.values() if not term_met(node, held)]
        if not closed:
            return True
        room = sum(spots.get(place, 0) for place in opened) // 2 - spent
        steps = [(0, cost) for node in closed if (cost := missing(node, held, supply)) is not None]
        for place in near:
            if place not in opened and (cost := missing(rules[place], held, supply)) is not None:
                # A pad that pays for itself, or a fixed item, when no gate can be paid.
                if place in rewards or spots.get(place, 0) > 2 * len(cost):
                    steps.append((1, cost))
        steps = [step for step in steps if len(step[1]) <= room]
        if not steps:
            return False
        cost = min(steps, key=lambda step: (step[0], len(step[1]), step[1]))[1]
        held.update(cost)
        supply.subtract(cost)
        spent += len(cost)


def opens_free(check, pad_modes, settings):
    """Can this check of a pad's first race hold any item, needing none itself?"""
    pads = {route["own_pad_id"] for route in check["routes"]}
    pad = next(iter(pads), "")
    if len(pads) != 1 or not pad.startswith("pad:") or check.get("boost") or check.get("stats"):
        return False
    modes = pad_modes.get(int(pad.removeprefix("pad:")), ())
    return ((not modes or any(route["mode"] == modes[0] for route in check["routes"]))
            and not (settings.get("lettersanity") in (2, 3) and check["kind"] in ("ctr", "letter")))


def draw(rng, rows, level, fits):
    """The price of each gate: the first roll that `fits(prices)`, or the usual Keys."""
    for _ in range(REDRAWS):
        prices = dict(zip(GATES, content_bosses.roll_prices(
            rng, rows, level, [(depth, 1, f"hub gate {gate}") for gate, (depth, _keys) in GATES.items()])))
        if fits(prices):
            return prices
    return dict(USUAL)


def check(plan, rows):
    """The plan's prices, each one the draw can produce."""
    prices = plan[KEY]
    if not isinstance(prices, dict) or set(prices) != set(GATES):
        content_bosses.error("hub_gates must be a mapping of exactly " + ", ".join(GATES) + ".")
    for gate, node in prices.items():
        content_bosses.check_price(node, rows, f"hub gate {gate}", 1)
    return prices


def seat_prices(world, prices, checks, supply, out):
    """Reference placement (content_requirements.stand_ins): the items of each gate
    stand on checks open in front of it, so the simulated player walks on to the next
    hub. `checks` is [(location, entrance id)] of the first races."""
    from .content_opening import term_met
    code, held = content_item_pool.ITEMS, Counter()
    names = {code[name]: name for name in supply}
    way = {"free": dict(op="always"), **ways(prices)}
    while True:
        closed = [node for node in prices.values() if not term_met(node, held)]
        free = sorted(location for location, rid in checks if location not in out and term_met(way[rid], held))
        costs = [cost for node in closed
                 if (cost := missing(node, held, Counter({code[name]: n for name, n in supply.items()}))) is not None
                 and len(cost) <= len(free)]
        if not costs:
            return
        for item, location in zip(cost := min(costs, key=lambda cost: (len(cost), cost)), world.random.sample(free, len(cost))):
            out[location] = names[item]
            supply[names[item]] -= 1
        held.update(cost)
