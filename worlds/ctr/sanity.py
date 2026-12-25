"""Ordinary pickup checks, A4-23. The world owns frozen identities and picks;
native owns collisions. Ordinals are one-based within each LEV model family.

DATAPACKAGE STABILITY: retail uses the approved sparse 35026/35029 blocks;
named tracks get a separate 128-code block at 37200000 + 128 * block_index.
All names register unconditionally. Append only, never rename or reorder.
"""
import copy
import hashlib
import json
import pkgutil
from random import Random

from Options import OptionError

from . import (boost_tree, box_spots, content_item_boxes, content_pickups, country_speedway,
               crate_exclusions, destinations, green_hill_raceway, object_rulings,
               royal_raceway, toasty_terrace, track_fill, track_rulings)
from .item_boxes import BOX_TRACKS
from .cortex_vortex import CORTEX_LEV_SHA256, CORTEX_LEGACY_LEV_SHA256
from .location_class import LocationClass

KINDS = ("weapon_crate", "wumpa_crate", "wumpa_fruit")
SUFFIXES = ("Weapon Crate", "Wumpa Crate", "Wumpa Fruit")
BUDGETS = (80, 16, 32)

# Driven from the grid without boost on the race LEV. The Relic file and
# authored AP boxes use different identities. Keep all other crates unreviewed.
SUNKEN_SPRINT_LEV = "286d6574d87e158d78cc89986f16b8b51e5b94f1b153574ea9358582e32c6ba1"
SUNKEN_CRATES = {"weapon_crate": {1, 17, 18, 19}, "wumpa_crate": {1}}
SUNKEN_RULES_VERSION = 8
DRIVEN_RULES_VERSION = 9
DRIVEN_CRATES = json.loads(pkgutil.get_data(__package__, "data/driven_crates.json"))


def driven_ordinals(pin, kind, record):
    """Individual race-file contacts. A reviewed ordinal never implies its neighbours."""
    if record.get("rules_version", 0) < DRIVEN_RULES_VERSION:
        return ()
    return DRIVEN_CRATES.get(pin, {}).get(kind, ())
NAMED_BASE = 37200000
FEATURES = ("itemboxsanity_v1", "wumpasanity_v1")
EXCLUSIONS_FEATURE = "sanity_exclusions_v2"
# Retail LevelID order, not the datapackage's BOX_TRACKS order.
COUNTS = ((16, 2, 16), (16, 2, 0), (16, 2, 14), (18, 3, 0), (12, 11, 0),
          (16, 2, 9), (13, 2, 0), (24, 4, 0), (20, 6, 0), (22, 3, 0),
          (16, 10, 0), (17, 4, 0), (24, 12, 0), (19, 13, 0), (16, 3, 10),
          (24, 4, 0), (16, 3, 6), (16, 3, 9))
CATALOG = json.loads(pkgutil.get_data(__package__, "data/sanity_needs.json"))
PICKUP_RULING_COUNTS = json.loads(pkgutil.get_data(__package__, "data/pickup_ruling_counts.json"))
REVIEWED_PICKUP_PINS = CATALOG.keys() | PICKUP_RULING_COUNTS.keys()


def code(track, family, number):
    if track["origin"] == "retail":
        index = BOX_TRACKS.index(track["display_name"])
        return (35029000 + 32 * index, 35029600 + 16 * index, 35026300 + 16 * index)[family] + number - 1
    if track["origin"] == "cortex_vortex":
        return (35026100, 35026180, 35026200)[family] + number - 1
    return NAMED_BASE + 128 * track["named_block"] + (0, 80, 96)[family] + number - 1


class SanityLocations(LocationClass):
    key = "sanity"
    display_name = "Weapon crates and Wumpa pickups"
    code_blocks = (35026000, 35029000) + tuple(range(NAMED_BASE, NAMED_BASE + 12000, 1000))

    def all_locations(self):
        tracks = [(dict(origin="retail", display_name=d.region_name, retail_id=d.level_id), COUNTS[d.level_id])
                  for d in destinations.DESTINATIONS if d.kind in (destinations.KIND_RACE, destinations.KIND_TRIAL)]
        tracks += [(dict(origin="cortex_vortex", display_name="Cortex Vortex"), (69, 7, 0))]
        tracks += [(dict(origin="custom", display_name=t.ap_name, named_block=t.block_index), BUDGETS)
                   for t in destinations.NAMED_TRACKS]
        return [(f"{t['display_name']}: {SUFFIXES[f]} {n}", code(t, f, n), t["display_name"])
                for t, counts in tracks for f, count in enumerate(counts) for n in range(1, count + 1)]

    def created_location_names(self, options):
        # Content plans own their per-seed subset, as for cup and lap checks.
        return []


SANITY_CLASS = SanityLocations()


def reviewed_counts(package):
    """Physical ordinal bounds of the inherited pickup source for this room."""
    if not track_rulings.pickup_limits_enabled() or not track_rulings.inherits(package):
        return None
    source = track_rulings.source(package, REVIEWED_PICKUP_PINS)
    return CATALOG[source]["counts"] if source in CATALOG else PICKUP_RULING_COUNTS.get(source)


def settings(options):
    count, wumpa = int(options.itemboxsanity.value), int(options.wumpasanity.value)
    return dict(itemboxsanity=count, wumpasanity=wumpa, tracks=[], rules_version=4,
                logic_difficulty=int(options.logic_difficulty.value),
                boost_blue_fire=bool(options.progressive_boost.value and options.progressive_boost_blue_fire.value)) if count or wumpa else None


def inventory(track, package=None, record=None):
    inv = _measured_inventory(track, package, record)
    weapons = track_fill.package_weapons(package) if track["origin"] == "custom" else []
    if inv is None or not weapons:
        return inv
    # WF1: filled weapon crates follow the LEV's own as ordinals count + 1 on,
    # each with the rank its fill row carries (OV1 rule 5).
    lev = inv["counts"][0]
    needs = copy.deepcopy(inv.get("needs", {}))
    needs.setdefault(KINDS[0], {}).update(
        {str(lev + i): dict(needs=track_fill.RANK_NAMES[crate["rank"]]) for i, crate in enumerate(weapons, 1)})
    return dict(inv, counts=[lev + len(weapons)] + list(inv["counts"][1:]), needs=needs)


def fill_count(track, package, family):
    """Filled weapon crates of a LEV measured without its own (WF1), else 0."""
    caps = (package or {}).get("capabilities") or {}
    if family or track["origin"] != "custom" or caps.get("weapon_crates") != 0:
        return 0
    return len(track_fill.package_weapons(package))


def fill_needs(track, package, family, number):
    """The fill row's `needs` for a filled weapon crate ordinal, else None."""
    weapons = track_fill.package_weapons(package) if track["origin"] == "custom" else []
    lev = ((package or {}).get("capabilities") or {}).get("weapon_crates", 0)
    if family or not weapons or not lev < number <= lev + len(weapons):
        return None
    return dict(needs=track_fill.RANK_NAMES[weapons[number - lev - 1]["rank"]])


def _measured_inventory(track, package=None, record=None):
    if track["origin"] == "retail":
        return CATALOG.get("retail:" + str(track["retail_id"]))
    if track["origin"] == "cortex_vortex":
        # Unversioned persisted rooms retain their historical asset identity.
        if record is not None and record.get("rules_version", 0) < 2:
            return CATALOG.get("cortex_vortex")
        # A room from before CV1 named the all-in-one bundled build. Its crates
        # are the 1.1.5 crates at the same places and in the same order, so its
        # own catalog row (the same needs) keeps it restoring and admitting.
        persisted = next((row.get("lev_sha256") for row in (record or {}).get("tracks", ())
                          if type(row) is dict and row.get("track_id") == track.get("id")), None)
        return CATALOG.get(CORTEX_LEGACY_LEV_SHA256 if persisted == CORTEX_LEGACY_LEV_SHA256 else CORTEX_LEV_SHA256)
    if "named_block" in track:
        pin = box_spots.lev_pin(package)
        source = track_rulings.source(package, REVIEWED_PICKUP_PINS)
        if not track_rulings.inherits(package) and pin in CATALOG:
            return CATALOG[pin]
        caps = (package or {}).get("capabilities", {})
        if caps.get("weapon_crates") == 0 and track_fill.package_weapons(package):
            # WF1b: a LEV measured without weapon crates whose frozen fill adds
            # them has Weapon Crate checks even when the descriptor leaves its
            # fruit counts out (the client's YAML export does). An unstated
            # fruit family counts as none: fewer checks, never a wrong one.
            caps = dict(caps, fruit_crates=caps.get("fruit_crates", 0), loose_fruit=caps.get("loose_fruit", 0))
        if all(k in caps for k in ("weapon_crates", "fruit_crates", "loose_fruit")):
            counts = [caps[k] for k in ("weapon_crates", "fruit_crates", "loose_fruit")]
            if source in CATALOG:
                return dict(lev_sha256=pin, counts=counts, needs=CATALOG[source]["needs"])
            if source == royal_raceway.LEV_SHA256:
                # Crates are Boost 0 from the Royal rules version; loose fruit, if any, keeps the generic term.
                return dict(lev_sha256=pin, counts=counts,
                            needs={kind: ({str(n): dict(since=royal_raceway.RULES_VERSION) for n in range(1, count + 1)}
                                          if kind in ("weapon_crate", "wumpa_crate")
                                          else {str(n): dict(needs="usf", reviewed=False) for n in range(1, min(count, budget) + 1)})
                                   for kind, count, budget in zip(KINDS, counts, BUDGETS)})
            if source == green_hill_raceway.LEV_SHA256:
                # Crates are Boost 0 from the Green Hill rules version; loose fruit, if any, keeps the generic term.
                return dict(lev_sha256=pin, counts=counts,
                            needs={kind: ({str(n): dict(since=green_hill_raceway.RULES_VERSION) for n in range(1, count + 1)}
                                          if kind in ("weapon_crate", "wumpa_crate")
                                          else {str(n): dict(needs="usf", reviewed=False) for n in range(1, min(count, budget) + 1)})
                                   for kind, count, budget in zip(KINDS, counts, BUDGETS)})
            if source in (country_speedway.LEV_SHA256, toasty_terrace.LEV_SHA256):
                since = toasty_terrace.RULES_VERSION if source == toasty_terrace.LEV_SHA256 else 3
                return dict(lev_sha256=pin, counts=counts,
                            needs={kind: {str(n): dict(since=since) for n in range(1, count + 1)}
                                   for kind, count in zip(KINDS, counts)})
            return dict(lev_sha256=pin, counts=counts,
                        needs={kind: {str(n): dict(needs="usf", reviewed=False) for n in range(1, min(count, budget) + 1)}
                               for kind, count, budget in zip(KINDS, counts, BUDGETS)})
    return None


def object_needs(inv, kind, ordinal, record):
    """New catalog corrections apply only to rooms carrying that rules version.

    A persisted room keeps its original picks and capability terms on restore.
    """
    fields = inv.get("needs", {}).get(kind, {}).get(str(ordinal), {})
    return fields if fields.get("since", 0) <= record.get("rules_version", 0) else {}


def _ruling_settings(record, capability, track, package):
    """What object_rulings reads: the room's own settings, with Blue Fire as the
    rank it has on this track (boost_tree.track_fire)."""
    settings = record if "logic_difficulty" in record else capability
    if not (settings or {}).get("boost_blue_fire"):
        return settings
    return dict(settings, boost_blue_fire=boost_tree.track_fire(dict(capability or {}, boost_blue_fire=True), track, package))


def eligible(track, family, record, item_boxes, package, capability=None, *, legacy_rulings=False):
    inv = inventory(track, package, record)
    if inv is None:
        return []  # No measured revision, no invented objects.
    reviewed = reviewed_counts(package)
    count = min(inv["counts"][family], BUDGETS[family])
    filled = fill_count(track, package, family)
    prefix = reviewed[family] if reviewed is not None and not filled else count
    driven = driven_ordinals(inv["lev_sha256"], KINDS[family], record)
    out = [n for n in range(1, count + 1) if n <= prefix or n in driven]
    # Older rooms selected their picks using the original exclusion catalog.
    version = record.get("exclusion_version", 1)
    excluded = crate_exclusions.ordinals(inv["lev_sha256"], KINDS[family], version,
                                         package if track["origin"] == "custom" else None)
    if filled:
        # Inherited exclusions name the LEV's own crates, never filled ones.
        excluded = {n for n in excluded if n <= inv["counts"][family] - filled}
    if family == 0:
        # Seat the AP boxes first, only on a standalone fallback pad. Authored
        # spot tracks hide no weapon crates. Match the runtime's eligible spread.
        if track["origin"] == "custom" and item_boxes and track["id"] in content_item_boxes.spot_sets(item_boxes):
            # WF1: an AP box standing on a filled weapon crate hides it.
            excluded.update(content_item_boxes.seated_crates(track, item_boxes, package))
        elif track["origin"] == "custom" and item_boxes and track["id"] not in content_item_boxes.spot_sets(item_boxes):
            carried = {c["ordinal"] for c in content_item_boxes.carried_crates(item_boxes, track["id"])}
            if version == 1 and record["itemboxsanity"] and carried - excluded:
                raise OptionError("CTR sanity: fallback exclusions require the updated sanity catalog")
            # Version 1 preserves the historical pool. New plans derive
            # physical seats from the exclusions the runtime will load.
            slots = len(content_item_boxes.track_boxes(track, item_boxes, package))
            if slots:
                limit = content_item_boxes.seat_limit(package)
                legacy = version == 1 and limit == content_item_boxes.crate_count(package)
                raw_count = inv["counts"][0] if legacy else limit
                seat_excluded = excluded if legacy else carried
                all_crates = [n for n in range(1, raw_count + 1) if n not in seat_excluded]
                excluded.update(all_crates[i] for i in content_item_boxes.seat_indices(len(all_crates), slots))
    out = [n for n in out if n not in excluded]
    tier = record["shortcut_knowledge"]
    ruling_settings = _ruling_settings(record, capability, track, package)
    # A filled crate takes its rank from its fill row only: an inherited
    # ruling names the LEV's own objects by ordinal (WF1).
    return [n for n in out if object_needs(inv, KINDS[family], n, record).get("shortcut", 0) <= tier
            and (fill_needs(track, package, family, n) is not None
                 or object_rulings.rank(track, package, KINDS[family], n, ruling_settings,
                                        legacy=legacy_rulings) is not None)]


def add_tracks_probe(record, tracks, *args):
    """The rows `add_tracks` would give `record` for `tracks`, leaving `record`
    untouched (A6-48 compares two venue lists before choosing one)."""
    probe = copy.deepcopy(record)
    add_tracks(probe, tracks, *args)
    return probe["tracks"]


def add_tracks(record, tracks, packages, item_boxes, seed, player, tier, standalone=(), capability=None):
    if record is None:
        return
    # Carry selection settings only for a raced, enabled family with a project
    # ruling. Unrelated tracks and disabled Wumpasanity preserve their wire.
    enabled = {kind for kind, on in zip(KINDS, (record["itemboxsanity"], record["wumpasanity"] & 1,
                                               record["wumpasanity"] & 2)) if on}
    ruled = any(object_rulings.applies_to(packages.get(t.get("package_id")), enabled)
                for t in tracks if t["origin"] == "custom")
    if not ruled:
        record.pop("logic_difficulty", None)
        record.pop("boost_blue_fire", None)
    version = max((fields.get("since", 0) for t in tracks
               for kind, needs in (inventory(t, packages.get(t.get("package_id")), record) or {}).get("needs", {}).items()
               if kind in enabled for fields in needs.values()), default=0)
    if version:
        record["rules_version"] = version
    else:
        record.pop("rules_version", None)
    for track in tracks:
        inv = inventory(track, packages.get(track.get("package_id")), record)
        source = track_rulings.source(packages.get(track.get("package_id")), crate_exclusions.EXCLUSIONS)
        if inv and any(c.get("sanity_since", 1) == crate_exclusions.SANITY_VERSION
                       and c.get("family", KINDS[0]) in enabled
                       for c in crate_exclusions.EXCLUSIONS.get(source if track["origin"] == "custom"
                                                                else inv["lev_sha256"], ())):
            record["exclusion_version"] = crate_exclusions.SANITY_VERSION
            break
    record["shortcut_knowledge"] = tier
    seen = set()
    for track in tracks:
        if track["id"] in seen:
            continue
        seen.add(track["id"])
        package = packages.get(track.get("package_id"))
        inv = inventory(track, package, record)
        if inv is None:
            continue
        row = dict(track_id=track["id"], lev_sha256=inv["lev_sha256"], counts=inv["counts"][:])
        # Select the version before drawing from the expanded pool. The floor
        # can change with Boost on, and inherited pools can grow even with it off.
        review = DRIVEN_CRATES.get(row["lev_sha256"])
        if review and (boost_tree.ranked(capability) or reviewed_counts(package) is not None):
            if any(review.get(kind) for kind in enabled):
                record["rules_version"] = DRIVEN_RULES_VERSION
        for f, kind in enumerate(KINDS):
            numbers = eligible(track, f, record, item_boxes if track["id"] in standalone else None, package, capability)
            if f == 0:
                key = f"{seed}:{player}:itemboxsanity:{track['id']}".encode()
                rng = Random(int.from_bytes(hashlib.sha256(key).digest(), "big"))
                numbers = sorted(rng.sample(numbers, min(len(numbers), record["itemboxsanity"])))
            elif not record["wumpasanity"] & f:
                numbers = []
            row[kind] = numbers
        if (boost_tree.ranked(capability) and row["lev_sha256"] == SUNKEN_SPRINT_LEV
                and any(ordinals.intersection(row[kind]) for kind, ordinals in SUNKEN_CRATES.items())):
            record["rules_version"] = max(record.get("rules_version", 0), SUNKEN_RULES_VERSION)
        record["tracks"].append(row)


def routes(tracks, entries, pads, encounters):
    from . import content_race_routes
    out = {t["id"]: [] for t in tracks}
    pad_of = {p["entry_id"]: p["id"] for p in pads if p["entry_id"] is not None}
    for e in entries:
        if e["kind"] == "track" and e["id"] in pad_of:
            out[e["track_id"]].extend(content_race_routes._route(e["id"], m, pad_of[e["id"]], "pickup")
                                       for m in e["modes"] if m in ("trophy", "ctr"))
    for track, entry, mode, pad, leg, encounter in content_race_routes.race_uses(entries, pads, encounters):
        out[track].append(content_race_routes._route(entry, mode, pad, "pickup", leg, encounter))
    return out


def checks(record, tracks, entries, pads, encounters, capability, packages=None, *, legacy_rulings=False):
    if record is None:
        return []
    by_id = {t["id"]: t for t in tracks}
    uses = routes(tracks, entries, pads, encounters)
    out = []
    for row in record["tracks"]:
        t = by_id[row["track_id"]]
        package = (packages or {}).get(t.get("package_id"))
        source = track_rulings.source(package, REVIEWED_PICKUP_PINS) if package else row["lev_sha256"]
        need = inventory(t, record=record) if t["origin"] != "custom" else CATALOG.get(source)
        inherited = track_rulings.inherits(package)
        for f, kind in enumerate(KINDS):
            for n in row[kind]:
                c = dict(location=code(t, f, n), owner=t["id"], kind=kind,
                         display_name=f"{t.get('room_title', t['display_name'])}: {SUFFIXES[f]} {n}", routes=uses[t["id"]])
                fields = (fill_needs(t, package, f, n)
                          or (dict(needs="usf") if need is None or (inherited and n > need["counts"][f])
                              else object_needs(need, kind, n, record)))
                filled_crate = fill_needs(t, package, f, n) is not None
                if filled_crate:
                    pass  # WF1: the fill row's rank; LEV rulings below name other objects.
                elif n in driven_ordinals(row["lev_sha256"], kind, record):
                    fields = dict(needs="none")
                elif (row["lev_sha256"] == SUNKEN_SPRINT_LEV
                      and record.get("rules_version", 0) >= SUNKEN_RULES_VERSION
                      and n in SUNKEN_CRATES.get(kind, ())):
                    fields = dict(needs="none")
                elif source == country_speedway.LEV_SHA256 and record.get("rules_version", 0) >= 3:
                    fields = dict(needs="usf" if country_speedway.rank(kind, n) else "none")
                if (not filled_crate and source == toasty_terrace.LEV_SHA256
                        and record.get("rules_version", 0) >= toasty_terrace.RULES_VERSION):
                    fields = dict(needs="none")
                if (not filled_crate and source == royal_raceway.LEV_SHA256 and kind in ("weapon_crate", "wumpa_crate")
                        and record.get("rules_version", 0) >= royal_raceway.RULES_VERSION):
                    fields = dict(needs="none")
                if (not filled_crate and source == green_hill_raceway.LEV_SHA256 and kind in ("weapon_crate", "wumpa_crate")
                        and record.get("rules_version", 0) >= green_hill_raceway.RULES_VERSION):
                    fields = dict(needs="none")
                if boost_tree.ranked(capability) and fields.get("needs", "none") != "none":
                    c["boost"] = 2 if fields.get("needs") == "usf" else 1
                saved_ruling = "logic_difficulty" in record
                rank = 0 if fill_needs(t, package, f, n) else object_rulings.rank(
                    t, package, kind, n, _ruling_settings(record, capability, t, package), legacy=legacy_rulings and saved_ruling)
                if rank and boost_tree.ranked(capability):
                    c["boost"] = max(c.get("boost", 0), rank)
                if capability and capability.get("stats_mode") and fields.get("shortcut") == 2:
                    c["stats"] = True
                out.append(c)
    return out


def door_codes(plan):
    """The selected Tiger Temple pickups behind its weapon-opened door."""
    track = next((t for t in plan["tracks"] if t["id"] == "retail:4"), None)
    if track is None:
        return set()
    needs = CATALOG["retail:4"]["needs"]
    return {code(track, f, n) for row in plan.get("sanity", {}).get("tracks", ())
            if row["track_id"] == "retail:4" for f, kind in enumerate(KINDS) for n in row[kind]
            if needs.get(kind, {}).get(str(n), {}).get("door")}


def validate(record, plan):
    if record is None:
        return
    def require(ok, why):
        if not ok:
            raise OptionError("CTR sanity: " + why)
    base = {"itemboxsanity", "wumpasanity", "shortcut_knowledge", "tracks"}
    context = {"logic_difficulty", "boost_blue_fire"}
    require(type(record) is dict and set(record) - {"exclusion_version", "rules_version"} in (base, base | context),
            "record shape")
    if "exclusion_version" in record:
        require(type(record["exclusion_version"]) is int and record["exclusion_version"] == crate_exclusions.SANITY_VERSION,
                "exclusion version")
    if "rules_version" in record:
        require(type(record["rules_version"]) is int and 1 <= record["rules_version"] <= DRIVEN_RULES_VERSION, "rules version")
    if "logic_difficulty" in record:
        require(type(record["logic_difficulty"]) is int and record["logic_difficulty"] in (0, 1, 2), "logic difficulty")
        require(type(record["boost_blue_fire"]) is bool, "Blue Fire setting")
        cap = plan.get("capability", {})
        require(not cap or all(record[k] == cap[k] for k in context), "object settings mismatch")
        require(not record["boost_blue_fire"] or cap.get("boost_mode"), "Blue Fire needs boost")
    require(type(record["itemboxsanity"]) is int and 0 <= record["itemboxsanity"] <= 50, "crate count")
    require(type(record["wumpasanity"]) is int and 0 <= record["wumpasanity"] <= 3, "Wumpasanity mode")
    require(record["itemboxsanity"] or record["wumpasanity"], "empty feature")
    require(type(record["shortcut_knowledge"]) is int and 0 <= record["shortcut_knowledge"] <= 2, "shortcut tier")
    require(not plan.get("capability") or record["shortcut_knowledge"] == plan["capability"]["shortcut_knowledge"], "shortcut tier mismatch")
    packages = {p["id"]: p for p in plan["packages"]}
    by_id = {t["id"]: t for t in plan["tracks"]}
    uses = routes(plan["tracks"], plan["entries"], plan["pads"], plan["encounters"])
    expected = {t["id"] for t in plan["tracks"]
                if any((content_pickups.repeatable(r) or not content_pickups.enabled(plan))
                       and not (content_pickups.final_enabled(plan) and r["encounter_id"] == content_pickups.FINAL)
                       for r in uses[t["id"]])
                and inventory(t, packages.get(t.get("package_id")), record) is not None}
    require(type(record["tracks"]) is list and len(record["tracks"]) == len(expected), "track count")
    seen = set()
    for row in record["tracks"]:
        require(type(row) is dict and set(row) == {"track_id", "lev_sha256", "counts", *KINDS}, "track shape")
        tid = row["track_id"]
        require(tid in expected and tid not in seen, "unknown or duplicate track")
        seen.add(tid)
        t, package = by_id[tid], packages.get(by_id[tid].get("package_id"))
        inv = inventory(t, package, record)
        require(row["lev_sha256"] == inv["lev_sha256"] and row["counts"] == inv["counts"], "revision or counts mismatch")
        for f, kind in enumerate(KINDS):
            numbers = row[kind]
            standalone = any(e["kind"] == "track" and e.get("track_id") == tid and e["id"] in
                             {p["entry_id"] for p in plan["pads"]} for e in plan["entries"])
            pool = eligible(t, f, record, plan.get("item_boxes") if standalone else None, package,
                            plan.get("capability"), legacy_rulings="logic_difficulty" in record)
            require(type(numbers) is list and all(type(n) is int for n in numbers) and numbers == sorted(set(numbers)), "ordinal shape")
            count = min(len(pool), record["itemboxsanity"]) if f == 0 else len(pool) if record["wumpasanity"] & f else 0
            require(len(numbers) == count and set(numbers) <= set(pool), "ordinal pick mismatch")
