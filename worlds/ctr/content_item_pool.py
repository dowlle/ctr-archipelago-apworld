"""Exact item supply for the content-plan generator.

Content determines capacity only. It never chooses, trims or precollects the
selected items. The immutable ledger is shared by generation and wire restore.
Main.py grants all starts and replaces pool copies after the filler draw.
The ledger accounts for selected copies ahead of that pass.
"""
from collections import Counter
from dataclasses import dataclass
from typing import Mapping

from Options import OptionError

from .Items import SURFACE_ITEM_NAMES, load_item_table
from .progressive_capability import COMBINED_CODES, TREE_CODES

COLOURS = ("red", "green", "blue", "yellow", "purple")
TIERS = ("sapphire", "gold", "platinum")
FAMILIES = ("trophies", "relics", "tokens", "gems", "keys")
ITEMS = {**{item["name"]: item["code"] for item in load_item_table()}, **COMBINED_CODES, **TREE_CODES}
COUNTED_NAMES = ("Trophy", *(f"{x.title()} Relic" for x in TIERS),
                 *(f"{x.title()} CTR Token" for x in COLOURS),
                 *(f"{x.title()} Gem" for x in COLOURS), "Key")
#: Base Relic item counts. Timed checks are selected by relic_time_checks.
RELIC_DEFAULTS = {"sapphire": 18, "gold": 18, "platinum": 0}
#: The five surface items, in code order. A plan creates them together and
#: drops them together (`resolve`).
SURFACE_NAMES = tuple(sorted(SURFACE_ITEM_NAMES, key=ITEMS.__getitem__))
MAX_COUNT = 2147483647


def fail(message):
    raise OptionError("CTR item_pool: " + message)


def exact_count(value, path):
    if type(value) is not int or not 0 <= value <= MAX_COUNT:
        fail(f"{path} must be an exact nonnegative integer, at most {MAX_COUNT}.")
    return value


def fields(value, allowed, path):
    if not isinstance(value, dict):
        fail(f"{path} must be a mapping.")
    unknown = set(value) - set(allowed)
    if unknown:
        fail(f"unknown field in {path}: {sorted(unknown, key=str)!r}.")
    return value


def normalize(raw):
    """Return independent base/extra maps; defaults retain retail quantities."""
    fields(raw, ("base", "extra"), "item_pool")
    base, extra = {}, {}
    for side, output in (("base", base), ("extra", extra)):
        config = fields(raw.get(side, {}), FAMILIES, side)
        for family, name, default in (("trophies", "Trophy", 16), ("keys", "Key", 4)):
            output[name] = exact_count(config.get(family, default if side == "base" else 0),
                                       f"{side}.{family}")
        for family, parts, suffix, defaults in (("relics", TIERS, "Relic", RELIC_DEFAULTS),
                                                 ("tokens", COLOURS, "CTR Token", dict.fromkeys(COLOURS, 4))):
            nested = fields(config.get(family, {}), parts, f"{side}.{family}")
            for part in parts:
                output[f"{part.title()} {suffix}"] = exact_count(
                    nested.get(part, defaults[part] if side == "base" else 0), f"{side}.{family}.{part}")
        if side == "base":
            gems = config.get("gems", list(COLOURS))
            if isinstance(gems, dict):
                fields(gems, COLOURS, "base.gems")
                for colour, count in gems.items():
                    if type(count) is not int or count not in (0, 1):
                        fail(f"base.gems.{colour} must be an exact integer, 0 or 1.")
                gems = [colour for colour in COLOURS if gems.get(colour, 0) == 1]
            if (not isinstance(gems, list) or any(type(x) is not str or x not in COLOURS for x in gems)
                    or len(set(gems)) != len(gems)):
                fail("base.gems must be a list of distinct red/green/blue/yellow/purple colours.")
            output.update({f"{x.title()} Gem": int(x in gems) for x in COLOURS})
        else:
            gems = fields(config.get("gems", {}), COLOURS, "extra.gems")
            output.update({f"{x.title()} Gem": exact_count(gems.get(x, 0), f"extra.gems.{x}")
                           for x in COLOURS})
    if base["Key"] != 4:
        fail("base.keys must be 4; all four hub Keys remain mandatory.")
    return base, extra


def relic_totals(raw):
    """{tier: base + extra copies} for recognizing the original room format."""
    base, extra = normalize(raw)
    return {tier: base[f"{tier.title()} Relic"] + extra[f"{tier.title()} Relic"] for tier in TIERS}


@dataclass(frozen=True)
class ItemRow:
    name: str
    item: int
    base: int
    extra: int
    start_from_pool: int
    start_additional: int
    locked_selected: int
    remaining: int
    receipt_cap: int
    requirement_ceiling: int

    def wire(self):
        return {key: value for key, value in vars(self).items() if key != "name"}


@dataclass(frozen=True)
class ItemPlan:
    rows: tuple[ItemRow, ...]
    coded_checks: int
    locked_checks: int
    filler_count: int
    trap_count: int

    def wire(self):
        return dict(rows=[row.wire() for row in self.rows], coded_checks=self.coded_checks,
                    locked_checks=self.locked_checks, filler_count=self.filler_count,
                    trap_count=self.trap_count)

    def selected_names(self):
        return [row.name for row in self.rows for _ in range(row.remaining)]


def resolve(raw, coded_checks, *, starts=None, additional=None, locked=None,
            locked_checks=0, trap_percentage=0, selected_packs=None, pack_codes=None,
            surface=(), filler_reserve=0, plain_reserve=0, registered=None, preview=None, reserved_checks=0,
            automatic_start=()):
    """Resolve B+E-S-Q and capacity, without changing caller options or RNG.

    `locked` describes selected copies already placed by their owner, and
    `locked_checks` the checks those and any other fixed item sit on (content_fixed).
    Future framework plando must not be entered here: it consumes its copies later.
    `selected_packs` supplies exact registered identities from the existing
    capability/racer/weapon/letter controls; it never changes counted families.
    Filler includes traps; trap_count is the portion replaced with traps.
    `plain_reserve` filler slots are never traps: the pinned Wumpa Fruit copies of
    content_fixed.filler_pins, so the traps are drawn from the other slots.
    `pack_codes` names the codes of pack identities outside data/items.json
    (the named-block and generic custom letter items, #133 PR 3b).

    `surface` names the items created together and dropped together (the five
    surface items). They stay in only while `filler_reserve` filler slots are
    left, the ones the excluded checks need. There is no filler to give up
    first: filler is what remains once every selected copy has a check, so the
    order of the Rulebook (filler, then the surface items, then the refusal)
    holds by construction, and a refusal never counts a dropped surface item.
    """
    base, extra = normalize(raw)
    codes = dict(ITEMS)
    codes.update(pack_codes or {})
    starts = starts or {}
    additional = additional or {}
    for name, count in (selected_packs or {}).items():
        if name not in codes or name in base:
            fail(f"selected pack identity {name!r} is unknown or overlaps a counted family.")
        base[name] = exact_count(count, f"selected pack {name}")
        extra[name] = 0
    for label, values in (("starts", starts), ("additional", additional),
                          ("locked", locked or {})):
        if not isinstance(values, Mapping):
            fail(f"{label} must be a mapping.")
        valid = base.keys() | set(surface) if label == "locked" else registered or codes
        for name, count in values.items():
            if name not in valid:
                fail(f"{label} refers to unknown identity {name!r}.")
            exact_count(count, f"{label}.{name}")
    for label, value in (("coded_checks", coded_checks), ("locked_checks", locked_checks)):
        exact_count(value, label)
    if coded_checks > 16384 or locked_checks > coded_checks:
        fail("coded check capacity must be at most 16384 and cover every locked check.")
    exact_count(trap_percentage, "trap_percentage")
    if trap_percentage > 100:
        fail("trap_percentage must be at most 100.")
    if sum((locked or {}).values()) > locked_checks:
        fail("locked selected copies exceed realized locked checks.")
    if surface:
        taken = sum(max(0, base[name] + extra[name] - starts.get(name, 0)) for name in base)
        taken += sum(not starts.get(name, 0) for name in surface) - sum((locked or {}).values())
        if coded_checks - locked_checks - taken >= filler_reserve:
            base.update(dict.fromkeys(surface, 1))
            extra.update(dict.fromkeys(surface, 0))
    rows = []
    for name in sorted(base, key=codes.__getitem__):
        b, e = base[name], extra[name]
        requested = starts.get(name, 0)
        s = min(b + e, requested)
        # A shortfall is still granted by AP. The existing receipt cap and
        # opening predicates account for those copies as additional supply.
        a = additional.get(name, 0) + requested - s
        q = (locked or {}).get(name, 0)
        remaining = b + e - s - q
        if remaining < 0:
            fail(f"{name}: base {b} + extras {e} cannot supply {s} from-pool starts "
                 f"and {q} locked selected copies. Your settings were not changed.")
        if a > 10000:
            fail(f"{name}: additional starts including the from-pool shortfall exceed "
                 "the client limit of 10000.")
        if b + e + a > MAX_COUNT:
            fail(f"{name}: total receipt count exceeds {MAX_COUNT}.")
        rows.append(ItemRow(name, codes[name], b, e, s, a, q, remaining, b + e + a, b))
    demand = sum(row.remaining for row in rows)
    free = coded_checks - locked_checks
    if preview is not None:
        # Report the actual ledger after starts and optional surface drops,
        # even when the requested items exceed the available checks.
        preview.update(items=demand + locked_checks, locations=coded_checks)
    if demand > free:
        usable = free - reserved_checks
        held = f" - fixed filler reserve {reserved_checks}" if reserved_checks else ""
        fail(f"{demand} selected copies for {usable} free checks. "
             f"Base {sum(r.base for r in rows)} + extras {sum(r.extra for r in rows)} "
             f"- from-pool starts {sum(r.start_from_pool for r in rows)} "
             f"- locked selected copies {sum(r.locked_selected for r in rows)} = {demand}. "
             f"Coded checks {coded_checks} - locked placements {locked_checks}{held} = {usable}. "
             f"Short by {demand - usable} checks. Reduce selected counts/extras, choose explicit "
             "starts, or add content/checks. Your settings were not changed.")
    filler = free - demand
    replaced = sum(row.start_from_pool - automatic_start.count(row.name) for row in rows)
    return ItemPlan(tuple(rows), coded_checks, locked_checks, filler,
                    (max(0, filler - plain_reserve - replaced) * trap_percentage) // 100)


# Framework phases after item creation (#133 PR 4f): plando_items and
# item_links on content plans, per the Final phase ownership contract of the
# 2026-09-22 accounting design. The wire ledger above stays the immutable
# creation plan: plando and item links run later, in the framework, so they
# never change its rows. These checks keep the framework from inventing or
# dropping a selected copy around them.

def ledger_names(world):
    return {row.name for row in world.ctr_content_items.rows}


def filler_family(world):
    """Names this seed creates as filler or traps: the only items an explicit
    (`from_pool: false`) plando block may add, and the only ones removed to
    make room for it. Plain filler first, then traps."""
    from . import wumpa_family
    return tuple(wumpa_family.filler_weights(world)), tuple(sorted(world.item_name_groups["Traps"]))


def player_label(world):
    return world.multiworld.get_player_name(world.player)


class FromPoolPlandoName(str):
    """AP passes this name to create_item only if it cannot take a pool copy."""


class LinkReplacementName(str):
    """An explicit item link replacement requested through AP's item factory."""


def check_item_links(world):
    """Generation-time refusal: a link group's replacement item for this
    player must not be a selected (ledger) item. Each member would receive
    extra copies outside the item ledger, above its receipt cap."""
    names = ledger_names(world)
    for group in getattr(world.multiworld, "groups", {}).values():
        if world.player not in group["players"]:
            continue
        replacement = group.get("replacement_items", {}).get(world.player)
        if replacement in names:
            fail(f"item link {group['name']!r} of {player_label(world)} names {replacement!r} as its "
                 "replacement_item. That item is in this content plan's item ledger, and every linked copy "
                 "can bring a replacement copy outside it. Use a filler item or leave replacement_item empty. "
                 "Your settings were not changed.")
        if replacement is not None:
            group["replacement_items"][world.player] = LinkReplacementName(replacement)


def _block_names(world, block):
    return [name for name in block.items if name in world.item_name_to_id]


def preview_pool_depletion(world, pending):
    """Let AP expand plando's all-copies counts against the post-start pool."""
    world.ctr_start_replacements = []
    if not pending:
        return
    pending = pending.copy()
    for index, item in enumerate(world.ctr_created_items):
        if item.name != "Wumpa Fruit" and pending.get(item.name, 0):
            filler = world.create_item("Wumpa Fruit")
            world.ctr_created_items[index] = filler
            world.ctr_start_replacements.append((filler, item))
            pending[item.name] -= 1


def stage_start_items(world):
    """Restore the real copies after plando parsing so AP can take them."""
    replacements = {id(filler): item for filler, item in world.ctr_start_replacements}
    if replacements:
        for pool in (world.ctr_created_items, world.multiworld.itempool):
            for index, item in enumerate(pool):
                replacement = replacements.get(id(item))
                if replacement is not None:
                    pool[index] = replacement
    world.ctr_start_replacements.clear()


def prepare_pool_depletion(world):
    """Track which CTR copies bundled AP will replace before links and plando."""
    pending = dict(world.options.start_inventory_from_pool.value)
    if not pending:
        return
    kept = []
    removed = 0
    for item in world.ctr_created_items:
        if pending.get(item.name, 0):
            pending[item.name] -= 1
            removed += 1
        else:
            kept.append(item)
    world.ctr_created_items = kept
    world.ctr_pending_start_filler = removed


def check_planned_blocks(world):
    """Track AP's actual from-pool choices and validate explicit additions."""
    blocks = getattr(world.multiworld, "plando_item_blocks", {}).get(world.player, ())
    if not blocks:
        return
    plain, traps = filler_family(world)
    for block in blocks:
        if block.from_pool:
            block.items = [FromPoolPlandoName(name) for name in block.items]
        else:
            extra = sorted(set(_block_names(world, block)) - set(plain) - set(traps))
            if extra:
                fail(f"plando_items of {player_label(world)} adds {', '.join(extra)} with from_pool: false. "
                     "On a content plan an explicit plando block may only add filler or traps, because "
                     "every other item is counted in the item ledger. Use from_pool: true. "
                     "Your settings were not changed.")


def settle_after_plando(world):
    """pre_fill, after item links and plando.

    Every created copy is still in the pool or on a location (plando from the
    pool, or an item link's receipt event). A copy of this player on a real
    location that this world did not create is an explicit plando addition:
    it occupies a check that one of this world's items was counted for, so
    one of this world's own filler items leaves the pool for each. Returns
    the accounting for the spoiler."""
    mw, player = world.multiworld, world.player
    if getattr(world, "ctr_pending_start_filler", 0):
        fail(f"{player_label(world)} did not receive the expected filler replacements for from-pool starts.")
    missing_plando = getattr(world, "ctr_missing_plando", {})
    if missing_plando:
        missing = ", ".join(f"{count} × {name!r}" for name, count in sorted(missing_plando.items()))
        fail(f"plando_items of {player_label(world)} could not take {missing} from the pool. "
             "Lower the plando count or check which copies were taken by starting inventory and item links.")
    created = world.ctr_created_items
    created_ids = {id(item) for item in created}
    # AP may create more replacement candidates than a link needs. Only
    # candidates present in the pool or placed on a location count as supply.
    created_ids.update(id(item) for item in (getattr(world, "ctr_link_replacements", None) or ()))
    pool_ids = {id(item) for item in mw.itempool}
    # Fixed items sit on their own checks from the start; they are not created
    # pool copies and no plando placed them (content_fixed).
    fixed = {id(item) for item in getattr(world, "ctr_fixed_items", ())}
    placed, added = [], []
    for location in mw.get_filled_locations():
        item = location.item
        if item.player != player or id(item) in fixed:
            continue
        if id(item) in created_ids:
            placed.append(location)
        elif location.address is not None:
            added.append(location)
    on_location = {id(location.item) for location in placed}
    lost = [item.name for item in created if id(item) not in pool_ids and id(item) not in on_location]
    if lost:
        fail(f"{len(lost)} selected or filler copies of {player_label(world)} left the item pool without "
             f"a location ({', '.join(sorted(set(lost)))}). Nothing may remove them before the fill.")
    linked = [location for location in placed if location.address is None and location.player in mw.groups]
    link_counts = Counter(location.item.name for location in linked)
    names = ledger_names(world)
    invented = sorted({location.item.name for location in added if location.item.name in names})
    if invented:
        fail(f"plando placed a new copy of {', '.join(invented)} for {player_label(world)}. That item is in "
             "the item ledger and was not taken from the pool.")
    plain, traps = filler_family(world)
    removed = []
    for family in (plain, traps):
        for item in reversed(mw.itempool):
            if len(removed) == len(added):
                break
            if item.player == player and item.name in family and id(item) in created_ids:
                removed.append(item)
    # By identity: Item equality is name and player, so list.remove could
    # take an equal copy instead of the one counted here.
    gone = {id(item) for item in removed}
    mw.itempool[:] = [item for item in mw.itempool if id(item) not in gone]
    if len(removed) < len(added):
        fail(f"{len(added)} explicit plando items of {player_label(world)} need as many filler items to "
             f"make room, but only {len(removed)} filler or trap items are left in the pool. Removing a "
             "selected item instead is not allowed. Use from_pool: true or fewer explicit items.")
    world.ctr_plando_removed = removed
    plando = [location for location in placed if location.address is not None]
    return dict(from_pool=Counter(location.item.name for location in plando),
                added=Counter(location.item.name for location in added),
                removed=Counter(item.name for item in removed),
                linked=link_counts)
