"""The opening of a content plan: which items open the seed, and whether the
layout has room for them (one generator row 8b).

AP's fill places items backwards, so the items the start depends on come last,
when only a few checks are left for them. Each of those items takes a spot, and a
gate that needs several items pays for all of them before it opens anything. A
layout whose best opening leaves no room fails the fill whatever the order, and
the room left separates the seeds well: measured on six failing YAMLs, 150 seeds
each, no seed left with 5 or more failed, and nearly all left with 3 or fewer did.

`search` finds the opening. It is pure and works on any `room(held)`: the real
rules in the start bootstrap (sphere0_guard), and `PlanReach` in generate, where
no rule exists yet. A plan that leaves less than FIT_ROOM spots draws again
(content_plan.generate). Neither refuses a seed: the best draw stands.
"""
import heapq
import itertools
from collections import Counter

from . import boost_tree, box_spots, content_bosses, content_capability, content_cups, content_fixed, content_laps, content_pickups, content_wumpa, hub_gates

#: Spots an opening has to leave, or a quarter of the plan's checks on a small one.
FIT_ROOM = 5
#: Spots to spare in front of each fixed Key. Dense pools fill most of them with
#: other progression (row 8b: 16 Relics asked of 21 spots stalled the fill).
KEY_SLACK = 12
#: Largest group of three or more kinds of item.
MIXED_GROUP = 4
#: Spots to spare in front of each drawn hub gate, and the steps that reach the last.
GATE_SLACK = 3
GATE_STEPS = 24
#: `room` calls of one search. A fair search takes a few dozen.
PROBES = 300


def search(pool, room, target, reached=None, probes=PROBES, bundles=(), goals=(), groups_with_singles=False):
    """(names to seat in order, spots they leave open). `pool` is {name: copies},
    `room(held)` counts the spots open with the sorted tuple `held`, and an item
    takes one of them. A step needs its spots open before it, so a gate that needs
    several items is taken as one group, and one that does not fit is no step.
    Stops at `target` spots left; else the best opening found stands. With
    `reached(held)`, an opening also has to reach what it tests, and one that does
    beats one that does not. `bundles` are groups taken only whole: one track's
    letter items (letter_bundles). Their names are in `pool` but in no other step.
    `groups_with_singles` lets an unmet explicit goal search costed groups beside
    auxiliary single-copy gains; the default keeps the existing greedy branching."""
    memo = {}
    spent = [0]
    loose = {name for bundle in bundles for name in bundle}

    def free(held):
        key = tuple(sorted(held))
        if key not in memo:
            memo[key] = room(key) - len(key)
        return memo[key]

    def done(held):
        return reached is None or reached(tuple(sorted(held)))

    start = free(())
    if start >= target and done(()):
        return [], start
    # A gate's items: what the whole pool cannot do without. Groups use only those.
    names = [name for name in sorted(pool) if name not in loose]
    rich = tuple(name for name in names for _ in range(pool[name]))
    full = free(rich) + len(rich)
    needed = [name for name in names
              if free(tuple(n for n in rich if n != name)) + len(rich) - pool[name] < full]

    def left(held, name):
        return pool.get(name, 0) - held.count(name)

    def opening(held, spots, groups):
        """The groups that open something, within the probe budget."""
        out = []
        for group in itertools.islice(groups, max(0, probes - spent[0])):
            spent[0] += 1
            if free(held + group) + len(group) > spots:
                out.append(group)
        return out

    def fits(held, group):
        return all(left(held, name) >= group.count(name) for name in set(group))

    def bundle_seats(held, group):
        # A letter can open its own check before the next letter is seated.
        # Pay every prefix; a jointly gated bundle still needs all its slots.
        for n in range(len(group)):
            if spent[0] >= probes:
                return False
            spent[0] += 1
            if free(held + group[:n]) <= 0:
                return False
        return True

    def moves(held, spots):
        spent[0] += len(names)
        singles = sorted(((free(held + (name,)), name) for name in names if left(held, name)), reverse=True)
        found = [(name,) for after, name in singles if after + 1 > spots]
        # A fixed-Key garage can need many copies that open nothing until
        # its whole demand is held. Seat those together when they fit, paying
        # for every copy, alongside the ordinary capacity-opening moves.
        for goal in goals:
            remaining = tuple(name for name, count in Counter(goal).items()
                              for _ in range(max(0, count - held.count(name))))
            if remaining and len(remaining) <= spots and fits(held, remaining):
                found.append(remaining)
        if found and (not groups_with_singles or reached is None or any(done(held + group) for group in found)):
            return found
        # Auxiliary single-copy gains must not hide a support bundle when
        # none of those moves reaches the requested goal. Keep the gains as
        # alternatives, alongside the existing bounded group search.
        auxiliary = found
        # A track's letters are one search move, with each seat proved in order.
        if bundles:
            found = opening(held, spots, [bundle for bundle in bundles if fits(held, bundle) and bundle_seats(held, bundle)])
            if found or spent[0] >= probes:
                return auxiliary + found
        # One kind first, then two: a garage asks that, at any count. Then any mix.
        # Copies of one kind come at every count before any pair, or the pairs of
        # many kinds (a boost per racer) spend the probes before three of a kind.
        # Only valid groups reach opening() and spend probes. Enumerate that
        # same prefix lazily, bounded by copies left rather than open checks:
        # a wide sanity layout can have thousands of spots but one copy of
        # each needed item. Building/filtering every impossible large group
        # first used unbounded work outside the probe budget.
        available = {name: left(held, name) for name in needed}
        live = [name for name in needed if available[name] > 0]
        most = max(available.values(), default=0)
        found = opening(held, spots, ((name,) * size for size in range(2, min(spots, most) + 1)
                                      for name in live if size <= available[name]))
        if found or spent[0] >= probes:
            return auxiliary + found
        pairs = list(itertools.combinations(live, 2))
        most = max((available[a] + available[b] for a, b in pairs), default=0)
        for size in range(2, min(spots, most) + 1):
            groups = ((a,) * n + (b,) * (size - n) for a, b in pairs
                      for n in range(max(1, size - available[b]), min(size - 1, available[a]) + 1))
            found = opening(held, spots, groups)
            if found or spent[0] >= probes:
                return auxiliary + found
        for size in range(3, min(spots, MIXED_GROUP) + 1):
            found = opening(held, spots, (group for group in itertools.combinations_with_replacement(live, size)
                                          if len(set(group)) > 2 and fits(held, group)))
            if found or spent[0] >= probes:
                return auxiliary + found
        return auxiliary

    best = (done(()), start, ())
    todo = [(not best[0], -start, 0, ())]
    seen = {()}
    while todo and spent[0] < probes:
        _undone, _rank, _length, held = heapq.heappop(todo)
        spots = free(held)
        finished = done(held)
        if (finished, spots, -len(held)) > (best[0], best[1], -len(best[2])):
            best = (finished, spots, held)
        if finished and spots >= target:
            break
        if spots > 0:
            for group in moves(held, spots):
                after = held + group
                key = tuple(sorted(after))
                if key not in seen:
                    seen.add(key)
                    heapq.heappush(todo, (not done(after), -free(after), len(after), after))
    return list(best[2]), best[1]


def key_goal_room(pool, room, reached, bundles, goals):
    """Score the fixed-Key route without lowering the ordinary search's result."""
    held, free = search(pool, room, KEY_SLACK, reached, bundles=bundles, goals=goals)
    if reached(held):
        return free
    held, free = search(pool, room, KEY_SLACK, reached, bundles=bundles, goals=goals,
                        groups_with_singles=True)
    return free if reached(held) else -1


def term_met(node, held):
    """A plan predicate against {item code: count}. Boss wins and the Wumpa goal arm
    stand far behind an opening, and count as shut."""
    op = node["op"]
    if op == "always":
        return True
    if op == "count":
        return held.get(node["item"], 0) >= node["count"]
    if op == "sum":
        return sum(held.get(code, 0) for code in node["items"]) >= node["count"]
    if op == "distinct":
        return sum(bool(held.get(code, 0)) for code in node["items"]) >= node["count"]
    if op == "all":
        return all(term_met(term, held) for term in node["terms"])
    if op == "any":
        return any(term_met(term, held) for term in node["terms"])
    return False


def gate_names(plan, by_code, boost_items):
    """Names of the items an opening can spend on requirements and capabilities.
    Other items open little more than their own check, so an opening
    can do without them, and Lettersanity alone would add over a hundred names to
    the search. That only ever finds less room than the seed has."""
    from .characters import lock_item_name, racer_name
    from .progressive_capability import line_items
    from .tizi_madness import MASK_ITEM
    codes = set()

    def walk(node):
        codes.update(node.get("items", ()))
        if "item" in node:
            codes.add(node["item"])
        for term in node.get("terms", ()):
            walk(term)

    for row in plan["requirements"]:
        walk(row["predicate"])
    names = {by_code[code] for code in codes if code in by_code}
    locks = {pad["racer_lock"] for pad in plan["pads"] if pad["racer_lock"] is not None}
    names |= {lock_item_name(plan, lock) for lock in locks} | {name for name in boost_items if name}
    combined = bool((plan.get("racers") or {}).get("combined"))
    tree = boost_tree.of_record(plan.get("capability"))
    names.update(name for lock in locks for name in line_items(tree, racer_name(plan, lock), combined)[:2] if name)
    if (box_spots.MASK_BOOST_FEATURE in plan.get("required_features", ())
            and plan.get("global_checks", {}).get("itemsanity")):
        names.add(MASK_ITEM)
    return names


def letter_bundles(plan, pool):
    """Each track's letter items that gate its CTR Token, as one group, when every
    one of them is in `pool`. Lettersanity with letter items only: () otherwise.
    A letter opens little alone, but a track's letters open its letter checks and
    its Token, which on a `ctr_first` pad can be the most the start has."""
    from .content_plan import letter_requirements
    groups = {names for names in letter_requirements(plan).values()}
    return sorted(group for group in groups
                  if not any(set(group) < set(other) for other in groups)
                  and all(pool.get(name, 0) > 0 for name in group))


def garage_demands(node, pool, base, names_by_code):
    """Whole item multisets that satisfy a garage's exported predicate.

    Precollected copies need no spot. Fixed rewards that are not in the pool
    are reached through the normal opening search, never invented here.
    """
    op = node["op"]
    if op == "always":
        return [()]
    if op == "count":
        name = names_by_code[node["item"]]
        count = max(0, node["count"] - base.get(node["item"], 0))
        return [(name,) * count] if pool.get(name, 0) >= count else []
    if op in ("sum", "distinct"):
        need = max(0, node["count"] - sum(bool(base.get(code, 0)) if op == "distinct" else base.get(code, 0)
                                          for code in node["items"]))
        names = [(names_by_code[code], min(pool.get(names_by_code[code], 0), 1) if op == "distinct"
                  else pool.get(names_by_code[code], 0)) for code in node["items"]
                 if op != "distinct" or not base.get(code, 0)]

        def ways(index, left):
            if left == 0:
                yield ()
            elif index < len(names):
                name, count = names[index]
                for taken in range(min(count, left) + 1):
                    for tail in ways(index + 1, left - taken):
                        yield (name,) * taken + tail

        return list(ways(0, need))
    children = [garage_demands(term, pool, base, names_by_code) for term in node.get("terms", [])]
    if op == "any":
        return [group for child in children for group in child]
    if op == "all":
        out = []
        for choice in itertools.product(*children):
            counts = Counter()
            for group in choice:
                counts |= Counter(group)
            out.append(tuple(name for name, count in sorted(counts.items()) for _ in range(count)))
        return out
    return []


class PlanReach:
    """The checks open with some items held, read from a finished plan. It follows
    create_regions: hub Keys, a pad's stage 1, a later race's stage 2 and first
    race won, boost ranks, letters and the `ctr_first` Trophy win. A fixed item
    counts once its check is open. What it cannot see counts as shut, so it finds no
    more room than the seed has: a stat term, Itemsanity's weapon arm, and the
    Itemsanity and Hit checks, whose rules ask for a weapon or a kart, and the
    sanity pickups behind Tiger Temple's weapon-opened door."""

    #: Codes `_spots` counts, or None to count `checks` one by one.
    spot_codes = None

    def __init__(self, plan, rows, excluded, *lines):
        """`lines` are the starting racer's Boost, slide and Blue Fire items, None
        where there are none (progressive_capability.line_items)."""
        self.plan = plan
        from . import sanity
        from .characters import lock_item_name, racer_name
        from .content_plan import first_race_checks, letter_requirements, merged_race
        from .progressive_capability import line_items
        self.req = {row["id"]: row["predicate"] for row in plan["requirements"]}
        self.pads = {pad["id"]: pad for pad in plan["pads"]}
        self.encounters = {e["id"]: e for e in plan["encounters"]}
        self.code = {row.name: row.item for row in rows}
        # A4-96: a track pad or boss race on Tizi Madness opens only with the
        # Mask on an Itemsanity seed (tizi_madness.MaskGates).
        from . import tizi_madness
        self.mask_gates = tizi_madness.MaskGates(plan)
        self.mask = self.code.get(tizi_madness.MASK_ITEM)
        self.lines = tuple(self.code.get(name) for name in (*lines, None, None)[:3])
        self.base = {row.item: row.start_from_pool + row.start_additional for row in rows}
        self.pool = {row.name: row.remaining for row in rows if row.remaining > 0}
        self.letters = letter_requirements(plan)
        self.pins = {code: self.code[name] for code, name in content_fixed.plan_placements(plan).items()
                     if name in self.code}
        # The checks only N. Oxide's Challenge can pay hold filler, so they are no slot for progression.
        pins = {**content_fixed.plan_placements(plan), **content_fixed.plan_filler_pins(plan)}
        tracks = {t["id"]: t for t in plan["tracks"]}
        packages = {p["id"]: p for p in plan["packages"]}
        capability = plan.get("capability", {})
        tree = boost_tree.of_record(capability)
        entries = {e["id"]: e for e in plan["entries"]}
        goal = content_bosses.goal_location(plan["bosses"]) if plan.get("bosses") else None
        shop = plan.get("wumpa_shop")
        shop_checks = {c["location"]: c for c in plan["checks"] if c["kind"] == content_wumpa.KIND}
        self.occupied_or_shop = set(pins) | set(shop_checks) | {goal}
        gated = hub_gates.KEY in plan
        floors = {code: (content_wumpa.key_floor(shop, hub, shop_checks[code], gated),
                         content_wumpa.GATED.get(hub, "free") if gated else "free")
                  for hub, _n, code, _name in content_wumpa.slots(shop)} if shop else {}
        spare_shop = bool(shop) and shop["progression"] != "excluded"
        by_pad = {}
        for check in plan["checks"]:
            own = {route["own_pad_id"] for route in check["routes"]}
            if len(own) == 1:
                by_pad.setdefault(next(iter(own)), []).append(check)
        self.first = {}
        for pad_id, pad in self.pads.items():
            modes = [gate["mode"] for gate in pad["mode_gates"]]
            if len(modes) > 1:
                self.first[pad_id] = first_race_checks(by_pad.get(pad_id, ()), modes[0])
        merged = {}
        for pad_id, checks in by_pad.items():
            if merged_race(checks):
                codes = {c["kind"]: c["location"] for c in checks}
                merged[codes["ctr"]] = codes["trophy"]
        self.merged = merged

        def rank(check, route):
            track = tracks.get(check["owner"])
            if check["kind"] == content_cups.LEG_KIND:
                return content_cups.route_boost(entries[route["entry_id"]], route["leg_id"], tracks, capability, packages)
            if check["kind"] == content_laps.KIND and tree.ranked:
                package = packages.get(track.get("package_id"))
                need = content_capability.finish_boost(track, capability, package)
                if route["leg_id"] is not None:
                    need = max(need, content_cups.prefix_boost(entries[route["entry_id"]], route["leg_id"], tracks,
                                                               capability, packages))
                return need
            if route["leg_id"] is not None and check["kind"] in ("wumpa", "podium", *sanity.KINDS):
                # A cup leg route of a shared track check: the
                # earlier legs' finish, with the check's own rank on top.
                return max(check.get("boost", 0), content_cups.prefix_boost(entries[route["entry_id"]], route["leg_id"],
                                                                           tracks, capability, packages))
            return check.get("boost", 0)

        def region(route):
            own = route.get("encounter_id") or route["own_pad_id"]
            if own.startswith("garage:"):
                return next(e["id"] for e in plan["encounters"] if e["pad_id"] == own)
            return own

        def later(route):
            gates = self.pads[route["own_pad_id"]]["mode_gates"]
            return bool(gates) and gates[0]["mode"] != route["mode"]

        combined = bool((plan.get("racers") or {}).get("combined"))

        def copies_of(route, rank):
            """((item, copies), ...) a boost rank takes on a route."""
            # A locked pad counts that racer's own copies. The first combined
            # copy is the unlock: a lock never names the starter.
            lock = self.pads[route["own_pad_id"]]["racer_lock"]
            needs, lines = tree.needs(rank), self.lines
            if lock is not None:
                names = line_items(tree, racer_name(plan, lock), combined)
                lines = [own if name is None else self.code.get(name) for own, name in zip(lines, names)]
                needs = (needs[0] + (combined and needs[0] > 0), *needs[1:])
            return tuple((item, need) for item, need in zip(lines, needs) if need)

        def boost_arms(check, route):
            need = rank(check, route)
            if not check.get(box_spots.MASK_BOOST_KEY):
                return ((route, need),)
            arms = [(route, need)] if need else []
            if route["mode"] in box_spots.MASK_MODES:
                mask_route = dict(route, boost_with_mask=True) if self.mask is not None else route
                arms.append((mask_route, box_spots.MASK_BOOST_RANK))
            return arms

        self.checks = []
        # Like Itemsanity's own checks, these need a weapon this conservative
        # opening model does not simulate. Do not budget their spots for free.
        door_codes = sanity.door_codes(plan) if plan.get("global_checks", {}).get("itemsanity") else set()
        repeatable = content_pickups.enabled(plan)
        for check in plan["checks"]:
            code = check["location"]
            if check.get("stats") or check["kind"] in ("itemsanity", "hit") or code in door_codes:
                continue
            spot = code not in pins and code != goal and code not in excluded
            if check["kind"] == content_wumpa.KIND:
                spot = spot and spare_shop
                self.checks.append((code, spot, floors[code], None))
            else:
                self.checks.append((code, spot, None, [(region(route), later(route), route, copies_of(route, need))
                                                       for raw in content_pickups.logic_routes(check, repeatable)
                                                       for route, need in boost_arms(check, raw)]))
        # A search sweeps the same plan thousands of times. What a sweep reads
        # from the plan alone is worked out here once.
        spots = [code for code, spot, _floor, _routes in self.checks if spot]
        if len(set(spots)) == len(spots):
            self.spot_codes = frozenset(spots)
        # A door is (requirements, ((item, copies), ...)): what a pad or a
        # garage encounter asks before anything in it opens.
        doors = {pad_id: self._door(pad) for pad_id, pad in self.pads.items() if pad["entry_id"] is not None}
        for encounter in self.encounters.values():
            doors[encounter["id"]] = (tuple(dict.fromkeys((self.pads[encounter["pad_id"]]["entrance_req"],
                                                           encounter["requirement_id"]))),
                                      self._mask_need(self.mask_gates.region(encounter["entry_id"])))

        def stage_of(pad_id, mode):
            """(stage 2 requirements, checks of which one win opens it)."""
            return (tuple(dict.fromkeys(gate["requirement_id"] for gate in self.pads[pad_id]["mode_gates"]
                                        if gate["mode"] == mode and gate["stage"] == 2)),
                    frozenset(self.first.get(pad_id, ())))

        # Routes are alternatives. Group the codes each route opens under
        # the same conditions, so a shut region costs no per-pickup work.
        # Later races still use only wins in the first pass.
        self.routes_by_door = {}
        self.shop_checks = []
        for code, _spot, floor, routes in self.checks:
            if routes is None:
                self.shop_checks.append((code, floor))
                continue
            letters = tuple((self.code.get(name), 1) for name in self.letters.get(code, ()))
            for own, late, route, spend in routes:
                if own in self.pads and own not in doors:
                    continue  # An empty pad never opens.
                mask = bool(route.get(box_spots.MASK_BOOST_KEY) or self.mask_gates.route(route))
                stage = stage_of(route["own_pad_id"], route["mode"]) if late else None
                groups = self.routes_by_door.setdefault(doors[own], {})
                groups.setdefault((letters + spend + self._mask_need(mask), stage), []).append(code)
        self.shop_groups = {}
        for code, need in self.shop_checks:
            self.shop_groups.setdefault(need, []).append(code)

        def spend(pad_id, need):
            return dict(spend=copies_of(dict(own_pad_id=pad_id), need))

        self.income = [dict(own_pad_id=pad_id, mode=mode, later=later(dict(own_pad_id=pad_id, mode=mode)),
                            **spend(pad_id, content_capability.finish_boost(
                                track, capability, content_wumpa.income_package(plan, track))
                                if tree.ranked else 0))
                       for _entry, pad_id, mode, track in content_wumpa.income_routes(plan)]
        # A plan with no Trophy or CTR income route banks in its cup legs (A3-7).
        self.income += [dict(own_pad_id=pad_id, mode="cup", later=False,
                             **spend(pad_id, content_wumpa.cup_income_need(plan, entry_id, leg_id)),
                             mask=self.mask_gates.route(dict(entry_id=entry_id, leg_id=leg_id)))
                        for entry_id, pad_id, leg_id, _track in content_wumpa.cup_income_routes(plan)]
        # The same routes as (door, item needs, stage), each distinct one once.
        self.income_ways = tuple(dict.fromkeys(
            (doors[route["own_pad_id"]], route["spend"] + self._mask_need(route.get("mask")),
             stage_of(route["own_pad_id"], route["mode"]) if route["later"] else None)
            for route in self.income if route["own_pad_id"] in doors))

    def _met(self, requirement, held):
        return term_met(self.req[requirement], held)

    def _mask_need(self, needed):
        """The Mask as an item need. No seed holds item None, so one without it stays shut."""
        return ((self.mask, 1),) if needed else ()

    def _door(self, pad):
        from .characters import lock_item_name
        needs = self._mask_need(self.mask_gates.region(pad["entry_id"]))
        if pad["racer_lock"] is not None:
            lock = self.code.get(lock_item_name(self.plan, pad["racer_lock"]))
            if lock is not None:
                needs += ((lock, 1),)
        first = (gate["requirement_id"] for gate in pad["mode_gates"][:1])
        return tuple(dict.fromkeys((pad["entrance_req"], *first))), needs

    def _pad_open(self, pad, held):
        requirements, needs = self._door(pad)
        return (all(self._met(requirement, held) for requirement in requirements)
                and all(held.get(item, 0) >= copies for item, copies in needs))

    def _sweep(self, held, fixed=None):
        """The open check codes, with the fixed items on them collected."""
        waiting = dict(self.pins if fixed is None else fixed)
        while True:
            opened = self._open(held)
            gained = [code for code in waiting if code in opened]
            if not gained:
                return opened
            for code in gained:
                item = waiting.pop(code)
                held[item] = held.get(item, 0) + 1

    def _open(self, held):
        # Many doors and stages share a requirement, so read each one once.
        answers = {}

        def met(requirements):
            for requirement in requirements:
                answer = answers.get(requirement)
                if answer is None:
                    answer = answers[requirement] = self._met(requirement, held)
                if not answer:
                    return False
            return True

        def paid(needs):
            for item, copies in needs:
                if held.get(item, 0) < copies:
                    return False
            return True

        def stage_met(stage):
            requirements, won = stage
            return met(requirements) and (not won or not won.isdisjoint(first))

        opened = set()
        waiting = []
        for (requirements, needs), groups in self.routes_by_door.items():
            if not (met(requirements) and paid(needs)):
                continue
            for (needs, stage), codes in groups.items():
                if not paid(needs):
                    continue
                if stage is None:
                    opened.update(codes)
                else:
                    waiting.append((codes, stage))
        first = set(opened)
        for codes, stage in waiting:
            if stage_met(stage):
                opened.update(codes)
        opened -= {code for code, trophy in self.merged.items() if trophy not in opened}
        income = any(met(door[0]) and paid(door[1]) and paid(needs) and (stage is None or stage_met(stage))
                     for door, needs, stage in self.income_ways)
        key = self.code.get("Key")
        if income:
            for (floor, way), codes in self.shop_groups.items():
                if held.get(key, 0) >= floor and met((way,)):
                    opened.update(codes)
        return opened

    def _held(self, held):
        counts = dict(self.base)
        for name in held:
            counts[self.code[name]] = counts.get(self.code[name], 0) + 1
        return counts

    def _spots(self, opened):
        if self.spot_codes is not None:
            return len(self.spot_codes & opened)
        return sum(spot and code in opened for code, spot, _floor, _routes in self.checks)

    def room(self, held):
        """Spots open with the sorted tuple of names `held`."""
        return self._spots(self._sweep(self._held(held)))

    def starting_breadth(self):
        """Like sphere0_breadth, count empty non-shop checks, including excluded ones."""
        return len(self._sweep(self._held(())) - self.occupied_or_shop)

    def tight_first_win(self, pool, need, *, after_opener=True):
        """Does AP's cheapest first win leave only a narrow Crystal opening?

        The ordinary search can spend starting checks on a Key even when
        AP's early pass will use them to open a Crystal Challenge instead.
        """
        from .content_plan import win_kinds
        from .sphere0_guard import FIRST_WIN_MAX_COPIES
        start = self._sweep(self._held(()))
        spots = self._spots(start)
        weapon = bool(self.plan.get("global_checks", {}).get("itemsanity"))
        # Keep the first draw's original Itemsanity test. It determines
        # which starting assistance the player receives.
        if not after_opener and (not weapon or not 2 <= spots < need + 2):
            return False
        if spots >= need + FIRST_WIN_MAX_COPIES + weapon:
            return False
        wins = win_kinds(self.plan)
        if wins.keys() & start:
            return False
        limit = FIRST_WIN_MAX_COPIES if after_opener else 1
        for copies in range(1, min(spots, limit) + 1):
            options = []
            reserved = copies + int(weapon and copies < spots)
            for name, count in sorted(pool.items()):
                if count < copies:
                    continue
                opened = self._sweep(self._held((name,) * copies))
                reached = wins.keys() & opened
                if not reached:
                    continue
                # A race can unlock the very weapon uses and hits that
                # PlanReach omits. A Crystal Challenge cannot.
                if any(wins[code] != "crystal" for code in reached) or self._spots(opened) - reserved >= need:
                    return False
                options.append((self._spots(opened), name))
            if options:
                # AP breaks equal-cost ties by most room, then alphabetically.
                # Preserve the old one-copy Itemsanity guard. For newly
                # covered starts, avoid a redraw if one affordable item can
                # already restore the target after paying for the first win.
                room, chosen = max(options, key=lambda pair: pair[0])
                if room > reserved and not (weapon and copies == 1):
                    for extra, count in pool.items():
                        if count <= (copies if extra == chosen else 0):
                            continue
                        held = tuple(sorted((chosen,) * copies + (extra,)))
                        if self.room(held) - reserved - 1 >= need:
                            return False
                return True
        return False

    def encounter_reached(self, encounter, held):
        """The garage can actually be won, including its check capability."""
        return encounter["completion_location"] in self._sweep(self._held(held))

    def _garage_room(self, encounter, pool, bundles, goals):
        """Share a sweep between the capacity and victory tests for this garage.

        Both bounded searches visit the same inventories. Their probe budgets
        and ordering stay independent. The next garage has a different base.
        """
        memo = {}

        def probe(held):
            items = tuple(sorted(held))
            if items not in memo:
                opened = self._sweep(self._held(items))
                memo[items] = self._spots(opened), encounter["completion_location"] in opened
            return memo[items]

        return key_goal_room(pool, lambda h: probe(h)[0], lambda h: probe(h)[1], bundles, goals)

    def key_slack(self, non_local=()):
        """Best costed opening before each fixed Key, capped by the search target.

        Earlier Keys are granted for the probe, but every other pooled item
        spends a slot before opening checks. In particular, letters, racer
        unlocks and boosts cannot contribute free capacity. This is a bounded
        layout estimate used only for redraws; the best draw still stands.
        """
        from .content_plan import ITEM_BY_CODE
        key = self.code.get("Key")
        saved_base, saved_pins = self.base, self.pins
        gates = gate_names(self.plan, ITEM_BY_CODE, map(ITEM_BY_CODE.get, self.lines[:2]))
        eligible = {name: count for name, count in self.pool.items() if name not in non_local}
        bundles = letter_bundles(self.plan, eligible)
        names = gates | {name for bundle in bundles for name in bundle}
        pool = {name: count for name, count in eligible.items() if name in names and name != "Key"}
        out = None
        try:
            self.pins = {code: item for code, item in saved_pins.items() if item != key}
            for encounter in self.encounters.values():
                if saved_pins.get(encounter["completion_location"]) != key:
                    continue
                self.base = dict(saved_base)
                self.base[key] = 0
                for item, count in way_items(self.req[self.pads[encounter["pad_id"]]["entrance_req"]], self.base).items():
                    self.base[item] = max(count, self.base.get(item, 0))

                goals = garage_demands(self.req[encounter["requirement_id"]], pool, self.base, ITEM_BY_CODE)
                score = self._garage_room(encounter, pool, bundles, goals)
                # The score is a minimum. An unreachable Key already gives
                # the lowest possible value, regardless of later garages.
                if score == -1:
                    return -1
                out = score if out is None else min(out, score)
            return out
        finally:
            self.base, self.pins = saved_base, saved_pins

    def gate_slack(self, opening, non_local=()):
        """Checks to spare at the tightest of the drawn hub gates, or -1 when one
        cannot be paid. The items `opening` holds are paid first; then the cheapest
        gate, or without one the pad or garage that opens most for its items."""
        held, spent = Counter(self._held(opening)), len(opening)
        supply = Counter({self.code[name]: count for name, count in self.pool.items() if name not in non_local})
        supply.subtract(self.code[name] for name in opening)
        gates, out = list(self.plan[hub_gates.KEY].values()), GATE_SLACK
        asks = [self.req[pad["mode_gates"][0]["requirement_id"]] for pad in self.pads.values() if pad["mode_gates"]]
        asks += [self.req[encounter["requirement_id"]] for encounter in self.encounters.values()]
        for _ in range(GATE_STEPS):
            now = Counter(held)
            spots = self._spots(self._sweep(now)) - spent
            closed = [node for node in gates if not term_met(node, now)]
            if not closed:
                return out
            costs = [cost for node in closed if (cost := hub_gates.missing(node, now, supply)) is not None]
            cost = min(costs, key=len, default=None)
            if cost is not None and len(cost) <= spots:
                out = min(out, spots - len(cost))
            else:
                best, cost = 0, None
                for node in asks:
                    if node["op"] not in ("count", "sum", "distinct") or term_met(node, now):
                        continue
                    ask = hub_gates.missing(node, now, supply)
                    if ask is None or not 0 < len(ask) <= spots:
                        continue
                    gain = self._spots(self._sweep(held + Counter(ask))) - spent - len(ask) - spots
                    if gain > best:
                        best, cost = gain, ask
                if cost is None:
                    return -1
            held.update(cost)
            supply.subtract(cost)
            spent += len(cost)
        return -1

    def holds(self, held, name):
        """With `held`, does the slot hold `name`, on a fixed check or in `held`?"""
        counts = self._held(held)
        self._sweep(counts)
        return counts.get(self.code[name], 0) > 0


def way_items(node, held):
    """{item code: copies} that meet a way in, beside `held` for a sum."""
    out = Counter()
    for term in node.get("terms", (node,)):
        if term["op"] == "count":
            out[term["item"]] = max(out[term["item"]], term["count"])
        elif term["op"] == "sum":
            lack = term["count"] - sum(max(held.get(code, 0), out[code]) for code in term["items"])
            if lack > 0:
                out[term["items"][0]] = max(held.get(term["items"][0], 0), out[term["items"][0]]) + lack
    return out


def plan_reach(world, plan):
    """PlanReach of this slot's finished plan, with its exclude_locations and the
    items of the starting racer's first boost rank (`boost_items`)."""
    from .content_plan import LOCATION_BY_CODE
    from .sphere0_guard import starting_lines
    excluded = set(world.options.exclude_locations.value)
    excluded = {code for code, name in LOCATION_BY_CODE.items() if name in excluded}
    lines = starting_lines(world)
    reach = PlanReach(plan, world.ctr_content_items.rows, excluded, *lines)
    reach.boost_items = tuple(name for name in lines[:2] if name)
    return reach


def has_starting_opener(world):
    """The same pool start counts whether chosen by YAML or by start_opener."""
    from .sphere0_guard import starting_lines
    starts = world.options.start_inventory_from_pool.value
    return bool(starts) and any(starts.get(name, 0) for name in starting_lines(world)[:2] if name)


def fit(world, plan):
    """(how the plan's best opening does, what fits), comparing spare spots
    first, then first-win capacity or fixed Key slack, then the slack of drawn hub
    gates. With Keys fixed the opening has to reach the first Key, or it leaves none.
    Neither counts above what fits."""
    from .content_plan import ITEM_BY_CODE
    from .sphere0_guard import BOOTSTRAP_START_CHECKS
    reach = plan_reach(world, plan)
    checks = sum(check["kind"] != content_wumpa.KIND for check in plan["checks"])
    need = min(FIT_ROOM, BOOTSTRAP_START_CHECKS, checks // 4)
    gates = gate_names(plan, ITEM_BY_CODE, reach.boost_items)
    non_local = world.options.non_local_items.value
    pool = {name: count for name, count in reach.pool.items() if name in gates and name not in non_local}
    bundles = letter_bundles(plan, {name: count for name, count in reach.pool.items() if name not in non_local})
    pool.update((name, reach.pool[name]) for bundle in bundles for name in bundle)
    first_key = (lambda held: reach.holds(held, "Key")) if plan.get("fixed_items", {}).get("keys") else None
    names, room = search(pool, reach.room, need, first_key, bundles=bundles)

    def with_gates(found, wanted):
        if plan.get(hub_gates.KEY, hub_gates.USUAL) == hub_gates.USUAL:
            return found, wanted
        return (*found, reach.gate_slack(names, non_local)), (*wanted, GATE_SLACK)

    if first_key is None:
        # Prefer another layout only among otherwise fitting draws. Keep
        # the original as fallback and let AP place the early items.
        tight = room >= need and reach.tight_first_win(pool, need, after_opener=has_starting_opener(world))
        return with_gates((min(room, need), not tight), (need, True))
    room = room if first_key(tuple(sorted(names))) else 0
    # Vanilla garages ask a fixed table: a redraw could not change what they ask.
    slack = None if hub_gates.garage_mode(plan) == "vanilla" else reach.key_slack(non_local)
    return with_gates((min(room, need), KEY_SLACK if slack is None else min(slack, KEY_SLACK)), (need, KEY_SLACK))
