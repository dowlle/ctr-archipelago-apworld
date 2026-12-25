"""Project-reviewed custom track revisions and their ruling sources."""
import json
import pkgutil
from contextvars import ContextVar
from functools import wraps

from . import boost_tree
from .box_spots import lev_pin
from .destinations import canonical_track_key

FEATURE = "carried_track_rulings_v1"
# Rows are [LEV SHA-256, revision, first catalog version], latest reviewed first.
# The initial rows omit the version, which is 1. Keep prior rows in order.
REVIEWS = json.loads(pkgutil.get_data(__package__, "data/track_ruling_revisions.json"))
# Future scoped additions bump this on both sides and cite it as their "since".
# Version 0 is the original markerless lookup, before versioned ruling rows.
BASE_RULING_VERSION = 4
ARABIAN_BOOST_VERSION = 5
DECK_FINISH_VERSION = 6
YOSHI_FINISH_VERSION = 7
NORTH_POLE_CRATE_VERSION = 8
NORTH_POLE_FINISH_VERSION = 9
RULING_VERSION = NORTH_POLE_FINISH_VERSION
# The two exact patch copies can arrive under the shared registry key.
# Keep their pickup measurements independent of the downloadable release.
COCO_PATCH_PINS = {
    "af764b90d10fa952aac4502c89c5f0466dd4afdbaee7c3a65279624dfeb18aa2",  # St. Patrick 55
    "65ab90d0024aae57ac09f23932f7bf46e5b6b4640a4fb5d16a214a36063a15a8",  # 30th Anniversary 169
}
_history = ContextVar("ctr_track_ruling_history", default=None)


def _scoped(history):
    def decorate(function):
        @wraps(function)
        def call(subject, *args, **kwargs):
            token = _history.set(history(subject))
            try:
                return function(subject, *args, **kwargs)
            finally:
                _history.reset(token)
        return call
    return decorate


def enabled(plan):
    features = plan.get("required_features") if isinstance(plan, dict) else None
    return isinstance(features, list) and FEATURE in features


def _recorded(plan):
    """Read the optional room record. Shape and references are validated separately."""
    record = plan.get("track_ruling_sources") if enabled(plan) else None
    if not isinstance(record, dict) or not isinstance(record.get("packages"), list):
        return 0, {}, False
    history = {}
    for row in record["packages"]:
        if (isinstance(row, dict) and isinstance(row.get("package_id"), str)
                and isinstance(row.get("reviews"), list)):
            history[row["package_id"]] = tuple(
                (r["revision"], r["lev_sha256"]) for r in row["reviews"]
                if isinstance(r, dict) and {"revision", "lev_sha256"} <= r.keys())
    return record.get("version", 0), history, record.get("pickup_limits") is True


generation = _scoped(lambda world: True)
validation = _scoped(_recorded)
regions = _scoped(lambda world: _recorded(world.ctr_content_plan))


def reviewed(package, version=None):
    """Ordered project review identities for a track key."""
    version = RULING_VERSION if version is None else version
    key = (package or {}).get("content_id")
    if version >= 4 and key == "coco-park-2025" and lev_pin(package) in COCO_PATCH_PINS:
        return ()
    return tuple((row[1], row[0]) for row in REVIEWS.get(key, ())
                 if (row[2] if len(row) > 2 else 1) <= version)


def _reviews(package):
    history = _history.get()
    if history is not True:
        return history[1].get((package or {}).get("id"), ()) if history else ()
    return reviewed(package)


def revision_ref(package):
    return (package or {}).get("revision"), lev_pin(package)


def inherits(package):
    reviews = _reviews(package)
    return bool(reviews and revision_ref(package) not in reviews)


def source(package, pins):
    """Resolve rows originally keyed by LEV, including the recorded old source."""
    current = revision_ref(package)
    pin = current[1]
    reviews = _reviews(package)
    if not reviews or current in reviews:
        return pin
    return next((old for _, old in reviews if old in pins), None)


def scoped_source(package, refs, *, pins=()):
    """Resolve a revision-and-LEV pair for scoped ranks."""
    current = revision_ref(package)
    reviews = _reviews(package)
    if not reviews or current in reviews or (_history.get() is True and current in refs):
        return current
    return next((ref for ref in reviews if ref in refs or ref[1] in pins), (None, None))


def scope(row):
    """Validate the common optional revision and LEV selectors in a ruling row."""
    if "revision" not in row and "lev_sha256" not in row:
        return ()
    revision, pin = row.get("revision"), row.get("lev_sha256")
    if (not isinstance(revision, str) or not revision or not isinstance(pin, str)
            or len(pin) != 64 or any(c not in "0123456789abcdef" for c in pin)):
        raise ValueError("a scoped track ruling needs both a revision and a lowercase LEV SHA-256")
    return revision, pin


def scoped_version():
    history = _history.get()
    if history is True:
        return RULING_VERSION
    return history[0] if history else 0


def pickup_limits_enabled():
    history = _history.get()
    return history is True or bool(history and history[2])


def scope_keys(row):
    """Scoped additions carry the catalog version that first enables them."""
    ref = scope(row)
    if not ref:
        return (), set()
    if type(row.get("since")) is not int or not 2 <= row["since"] <= 65535:
        raise ValueError("a scoped track ruling needs its catalog version")
    return (*ref, row["since"]), {"revision", "lev_sha256", "since"}


def ruled_value(package, rulings, *selector):
    """Scoped data wins, with old unscoped rulings as a track-wide default."""
    package = package or {}
    key = (package.get("content_id"), *selector)
    version = scoped_version()
    applicable = [(row, value) for row, value in rulings.items() if row[:-3] == key and row[-1] <= version]
    rows = {row[-3:-1]: value for row, value in sorted(applicable, key=lambda entry: entry[0][-1])}
    refs = rows.keys()
    source_ref = scoped_source(package, refs)
    return rows.get(source_ref, rulings.get(key))


def carried_sources(package):
    """Ruling families inherited by an unreviewed revision."""
    from . import content_capability, content_item_boxes, crate_exclusions, sanity
    from . import green_hill_raceway, royal_raceway

    content = package.get("content_id")
    current = revision_ref(package)
    pin = current[1]
    reviews = _reviews(package)
    if not pin or not reviews:
        return {}
    if current in reviews:
        return {}
    families = {
        "ordinary pickups": sanity.REVIEWED_PICKUP_PINS,
        "AP box pickup ranks": content_item_boxes.PICKUP_RULE_PINS,
        "crate exclusions": crate_exclusions.EXCLUSIONS,
        "finish": content_capability.CARRY_FREE_FINISH_PINS | {royal_raceway.LEV_SHA256, green_hill_raceway.LEV_SHA256},
    }
    result = {}
    for family, pins in families.items():
        selected = source(package, pins)
        previous = next((ref for ref in reviews if ref[1] == selected), None)
        if previous:
            result[family] = previous
    finish_refs = content_capability.finish_ruling_rows(content)
    finish_source = scoped_source(package, finish_refs)
    if finish_source in finish_refs and finish_source != current:
        result["finish"] = finish_source
    latest = reviews[0]
    keys = [row for row in content_capability.LETTER_BOOST_RULINGS if row[0] == content]
    refs = {row[-3:-1] for row in keys if len(row) > 2 and row[-1] <= scoped_version()}
    selected = scoped_source(package, refs)
    if selected in refs and selected != current:
        result["letters"] = selected
    elif any(len(row) == 2 for row in keys):
        result["letters"] = latest
    object_source = sanity.object_rulings.carried_source(package)
    if object_source is not None:
        result["objects"] = object_source
    if "finish" not in result and (content, None, None) in content_capability.USF_FINISH_RULINGS:
        result["finish"] = latest
    if content_capability.exact_versioned_finish(package) is not None:
        result.pop("finish", None)
    return result


def plan_sources(plan):
    """List the inherited sources used by this room's selected check families."""
    boost = boost_tree.ranked(plan.get("capability"))
    sanity = {row["track_id"] for row in plan.get("sanity", {}).get("tracks", ())}
    boxes = plan.get("item_boxes", {})
    excluded = {row["track_id"] for row in boxes.get("crate_exclusions", ())}
    pickup_ranks = set(boxes.get("pickup_rules", ()))
    letters = {check["owner"] for check in plan["checks"] if check["kind"] in ("ctr", "letter")}
    tracks = {track.get("package_id"): track["id"] for track in plan["tracks"] if track["origin"] == "custom"}
    for package in plan["packages"]:
        tid = tracks.get(package["id"])
        used = {
            "AP box pickup ranks": tid in pickup_ranks,
            "crate exclusions": tid in excluded or tid in sanity,
            "ordinary pickups": tid in sanity,
            "objects": tid in sanity,
            "finish": boost,
            "letters": boost and tid in letters,
        }
        for family, (revision, digest) in carried_sources(package).items():
            if used[family]:
                yield package["id"], family, revision, digest


def wire_sources(plan):
    """Save the ordered review identities that produced this room's logic."""
    limited = any(omitted_pickups(plan))
    if not limited and not any(plan_sources(plan)) and not requires_pinned_lookup(plan):
        return None
    record = {"version": room_version(plan), "packages": [
        {"package_id": package["id"], "reviews": [
            {"revision": rev, "lev_sha256": pin} for rev, pin in _reviews(package)]}
        for package in plan["packages"]]}
    if limited:
        record["pickup_limits"] = True
    return record


def _finish_versions(packages, version):
    """Keep earlier version selection stable. Only request the jump rule for
    a matching file or a review the package can inherit. The original Lockbox
    track shares a name with North Pole but has different bytes."""
    from . import content_capability

    for package in packages:
        for row in content_capability.USF_FINISH_RULINGS:
            if len(row) != 4 or row[0] != package["content_id"] or row[3] > version:
                continue
            if row[3] >= NORTH_POLE_FINISH_VERSION:
                current = revision_ref(package)
                reviews = reviewed(package, version)
                if row[1:3] != current and (current in reviews or row[1:3] not in reviews):
                    continue
            yield row[3]


def room_version(plan):
    """Use a newer catalog only when the room has the rules it added: finish
    rows with Boost rules on, object rows with pickup checks on."""
    from . import object_rulings

    if RULING_VERSION not in (DECK_FINISH_VERSION, YOSHI_FINISH_VERSION, NORTH_POLE_CRATE_VERSION,
                              NORTH_POLE_FINISH_VERSION):
        return RULING_VERSION
    added = []
    if boost_tree.ranked(plan.get("capability")):
        added.extend(_finish_versions(plan["packages"], RULING_VERSION))
    for package in plan["packages"] if plan.get("sanity") else ():
        # Only rows this package's own revision or review history can select.
        keys = {package["content_id"], canonical_track_key(package["content_id"])}
        refs = {revision_ref(package), *reviewed(package)}
        added += [row[-1] for row in object_rulings.RULINGS
                  if len(row) > 3 and row[0] in keys and row[-3:-1] in refs and row[-1] <= RULING_VERSION]
    return max(added, default=BASE_RULING_VERSION)


def requires_pinned_lookup(plan):
    """An exact lookup can differ even when no inherited family supplies a row."""
    from . import content_capability, object_rulings

    boost = boost_tree.ranked(plan.get("capability"))
    if not (plan.get("item_boxes") or plan.get("sanity") or boost):
        return False
    contents = {package["content_id"] for package in plan["packages"]}
    if not contents:
        return False
    roads = contents | {canonical_track_key(key) for key in contents}
    families = [(contents, content_capability.LETTER_BOOST_RULINGS, 2)]
    if plan.get("sanity"):
        families.append((roads, object_rulings.RULINGS, 3))
    if boost and any(_finish_versions(plan["packages"], scoped_version())):
        return True
    for keys, rulings, base_size in families:
        if any(len(key) > base_size and key[0] in keys and key[-1] <= scoped_version() for key in rulings):
            return True
    pins_by_key = {key: {row[0] for row in rows} for key, rows in REVIEWS.items()}
    for package in plan["packages"]:
        pin = lev_pin(package)
        if inherits(package) and any(key != package["content_id"] and pin in pins for key, pins in pins_by_key.items()):
            return True
    return False


@validation
def spoiler_sources(plan):
    return list(plan_sources(plan))


def omitted_pickups(plan, *, enabled_only=True):
    """Added ordinals awaiting review, optionally restricted to enabled checks."""
    from . import content_item_boxes, sanity

    if not pickup_limits_enabled():
        return
    packages = {pkg["id"]: pkg for pkg in plan["packages"]}
    record = plan.get("sanity", {})
    counts_by_track = {row["track_id"]: row["counts"] for row in record.get("tracks", ())}
    boxes = plan.get("item_boxes", {})
    entries = {pad["entry_id"] for pad in plan["pads"]}
    spots = content_item_boxes.spot_sets(boxes)
    fallback = {e["track_id"] for e in plan["entries"] if boxes and e["kind"] == "track"
                and e["id"] in entries and e["track_id"] not in spots}
    for track in plan["tracks"]:
        package = packages.get(track.get("package_id"))
        reviewed = sanity.reviewed_counts(package)
        if reviewed is None:
            continue
        tid = track["id"]
        counts = counts_by_track.get(tid, (0, 0, 0))
        wumpa = record.get("wumpasanity", 0)
        weapon = (content_item_boxes.crate_count(package) or 0) if tid in fallback else 0
        active = (max(weapon, counts[0] if record.get("itemboxsanity") else 0),
                  counts[1] if wumpa & 1 else 0, counts[2] if wumpa & 2 else 0)
        if not enabled_only:
            caps = package["capabilities"]
            active = (caps.get("weapon_crates", 0), caps.get("fruit_crates", 0), caps.get("loose_fruit", 0))
        for name, previous, current in zip(sanity.SUFFIXES, reviewed, active):
            if current <= previous:
                continue
            # Keep the inherited seat limit on the wire. For the player-facing
            # warning, split the gaps around individually reviewed pickups.
            first = previous + 1
            if not enabled_only:
                kind = sanity.KINDS[sanity.SUFFIXES.index(name)]
                for n in sanity.DRIVEN_CRATES.get(lev_pin(package), {}).get(kind, ()):
                    if first <= n <= current:
                        if first < n:
                            yield package["id"], name, first, n - 1
                        first = n + 1
            if first <= current:
                yield package["id"], name, first, current


def valid_sources(plan, packages):
    """Every pinned identity belongs to this track's review history."""
    record = plan.get("track_ruling_sources")
    if enabled(plan) != bool(record):
        return False
    if not record:
        return True
    if not 1 <= record["version"] <= RULING_VERSION:
        return False
    if "pickup_limits" in record and (record["pickup_limits"] is not True or not any(omitted_pickups(plan))):
        return False
    records = record["packages"]
    ids = [row["package_id"] for row in records]
    if ids != sorted(packages):
        return False
    for row in records:
        package = packages[row["package_id"]]
        known = reviewed(package, record["version"])
        refs = tuple((r["revision"], r["lev_sha256"]) for r in row["reviews"])
        if refs != known:
            return False
    return True
