"""Drop one racer lock when a racer's unlock fits nowhere at the start (ruling
2026-12-26, after 0.4.0-alpha1).

A check with a route on a pad that a racer locks refuses that racer's unlock
(content_plan.add_racer_unlock_placement_rules). Once the start is bootstrapped
(sphere0_guard.bootstrap_start), every open check can be such a check: on seed
499443912 all 14 are shared checks that Roo's Tubes, locked to Coco, is a route
of. AP's fill places backwards, so it can be left with that unlock and no check to
put it on. One pad then loses its lock.

This only measures what is open. The fill is not simulated (ruling 2026-10-17). A
pad with a manual warp_pad_rules entry keeps its lock. Takes no random draw.

The plan is the seed: slot data, the spoiler and the tracker read it after the
fill. So the change edits the plan, validates it and rebuilds the slot's access
rules from it, and nothing is patched on the side.
"""
import logging

from . import content_plan, logic_terms, sphere0_guard, win_logic


def relieve(world) -> None:
    """Runs in pre_fill, after bootstrap_start."""
    if not world.ctr_racer_locks or not _rules_untouched(world):
        return
    names = _stranded(world)
    pad = _best_lock(world, names) if names else None
    if pad is None:
        return
    racer = world.ctr_racer_locks[pad["id"]]
    _drop_lock(world, pad)
    # The slot's one summary (notices) was printed before the fill began.
    logging.getLogger(__name__).info(
        "CTR (%s): no check open at the start could hold %s, so one warp pad no longer needs that racer.",
        world.multiworld.player_name[world.player], racer)


def _rules_untouched(world):
    """Are the slot's rules still the ones set_rules left? Another world may wrap
    a CTR rule afterwards, and a rebuild would drop its part."""
    snapshot = getattr(world, win_logic._SNAPSHOT_ATTR, {})
    spots = [*world.multiworld.get_entrances(world.player), *world.multiworld.get_locations(world.player)]
    return all(id(spot) in snapshot and spot.access_rule is snapshot[id(spot)][1] for spot in spots)


def _state(world):
    return sphere0_guard._collect(world, sphere0_guard._base_state(world), [])


def _stranded(world):
    """Racers with a locked pad whose unlock no open check accepts, sorted."""
    names = set(world.ctr_racer_locks.values()) - set(world.options.non_local_items.value)
    if not names:
        return []
    state = _state(world)
    spots = sphere0_guard._room(world, state)
    items = {}
    for item in world.multiworld.itempool:
        if item.name in names and item.location is None and sphere0_guard._own_item(world, item):
            items.setdefault(item.name, item)
    return sorted(name for name, item in items.items() if spots and not state.has(name, world.player)
                  and not any(spot.can_fill(state, item, False) for spot in spots))


def _best_lock(world, names):
    """The pad whose lock keeps a stranded racer out: the fewest stranded racers
    once it goes, then the most open checks, then pad order. None when no single
    lock helps."""
    plan, entrances = world.ctr_content_plan, world.multiworld.get_entrance
    req = {row["id"]: row["predicate"] for row in plan["requirements"]}
    best = None
    for pad in plan["pads"]:
        if world.ctr_racer_locks.get(pad["id"]) not in names or f"manual:{content_plan.pad_physical(pad)}" in req:
            continue
        rows = [pad["entrance_req"]] + [gate["requirement_id"] for gate in pad["mode_gates"] if gate["stage"] == 1][:1]
        entrance = entrances(pad["id"], world.player)
        kept = entrance.access_rule, world.ctr_racer_locks
        # The pad as it would be, while its effect is measured.
        entrance.access_rule = logic_terms.all_of(*(content_plan.predicate_term(world, req[row]) for row in rows)).compile()
        world.ctr_racer_locks = {other: name for other, name in kept[1].items() if other != pad["id"]}
        try:
            left, opened = len(_stranded(world)), len(sphere0_guard._open_empty(world, _state(world)))
        finally:
            entrance.access_rule, world.ctr_racer_locks = kept
        if left < len(names) and (best is None or (-left, opened) > best[0]):
            best = (-left, opened), pad
    return best and best[1]


def _drop_lock(world, pad):
    """Write the change into the plan and rebuild the rules from it."""
    plan = world.ctr_content_plan
    pad["racer_lock"] = None
    world.ctr_racer_locks = content_plan.plan_racer_locks(plan)
    # The apworld and the client both require exactly min(requested, eligible) locks.
    plan["racers"]["requested_locks"] = len(world.ctr_racer_locks)
    world.ctr_racer_lock_counts = {"requested": len(world.ctr_racer_locks),
                                   "eligible": len(content_plan.lock_eligible(plan))}
    content_plan.validate(plan)
    rebuild_rules(world)


def rebuild_rules(world):
    """Build the slot's rules again from its plan and put them on the regions and
    locations that hold its items. The new spots are thrown away. A rule that asks
    for one of them (a pad's first race) still has to work, so they take the real
    regions as parents."""
    mw, player = world.multiworld, world.player
    regions, goal, draw = mw.regions, mw.completion_condition[player], world.random.getstate()
    mw.regions = type(regions)(mw.players)
    try:
        content_plan.create_regions(world)
        content_plan.set_access_rules(world)
        built = mw.regions
    finally:
        mw.regions, mw.completion_condition[player] = regions, goal
        world.random.setstate(draw)
    for name, spot in built.location_cache[player].items():
        spot.parent_region = regions.region_cache[player][spot.parent_region.name]
        _move_rule(spot, regions.location_cache[player][name])
    for name, entrance in built.entrance_cache[player].items():
        _move_rule(entrance, regions.entrance_cache[player][name])
    mw.state.stale[player] = True
    win_logic.snapshot_rules(world)


def _move_rule(source, target):
    target.access_rule = source.access_rule
    for name in (logic_terms._TERM_ATTR, logic_terms._RULE_ATTR):
        setattr(target, name, getattr(source, name, None))
