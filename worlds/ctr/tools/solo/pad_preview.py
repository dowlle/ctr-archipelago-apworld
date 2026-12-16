"""Offline pad budget for an already resolved CTR options section.

Call preview_pad_budget(values) in a process with the selected CTR world loaded.
Both sides are JSON objects. Only pad capacity is previewed. Mode eligibility,
cup leg availability and the actual track draw remain generation decisions.
"""
from types import SimpleNamespace

from Options import OptionError
from worlds.ctr import arena_content, content_plan, notices, pad_budget, tizi_madness
from worlds.ctr.Options import ctrAPOptions


def _options(values):
    if not isinstance(values, dict):
        raise OptionError("Pass the Crash Team Racing options as an object.")
    parsed = {}
    for key in ("cup_count", "crystal_challenge_count", "crystal_arenas", "required_entries",
                "cortex_vortex_track", "retail_tracks", "custom_tracks", "track_modes",
                "gems_required_goal", "purple_cup_boss_gauntlet", "shortcut_knowledge"):
        cls = ctrAPOptions.type_hints[key]
        value = values.get(key, cls.default)
        if ((isinstance(value, str) and value.strip().lower().startswith("random"))
                or (isinstance(value, dict) and key != "track_modes" and value != {})):
            raise OptionError(f"Resolve {key} to one value before previewing the pad budget.")
        try:
            option = cls.from_any(value)
            if key in ("retail_tracks", "crystal_arenas"):
                option.verify_keys()
            if key == "required_entries" and not all(isinstance(s, str) for s in option.value):
                raise OptionError("Expected track or arena names.")
        except Exception as exc:  # AP Range and Choice can raise plain Exception on bad input.
            raise OptionError(f"{key}: {exc}") from exc
        parsed[key] = option
    return SimpleNamespace(**parsed)


def _reservations(world):
    """Use the generator's selector and duplicate handling on private option copies."""
    opts = world.options
    content_plan.drop_duplicate_tracks(world)
    content_plan.swap_in_bundled_cortex(world)
    content_plan.prune_transfers_for_excluded_tracks(world, tizi_madness.exclude_from_seed(world))
    packages = content_plan.resolve_packages(opts.custom_tracks.value)
    tracks = [dict(id=f"retail:{i}", display_name=content_plan.RETAIL[i], origin="retail")
              for i in content_plan.retail_selection(opts)]
    if opts.cortex_vortex_track.value:
        tracks.append(content_plan.cortex_track(standalone=True))
    tracks.extend(dict(id=content_plan.package_track_id(p), display_name=p["display_name"],
                       package_id=p["id"], origin="custom") for p in packages)
    pool, count = content_plan.crystal_settings(opts)
    pad_budget.cap_crystals(world, len(pool))
    transfers = getattr(world, "ctr_transferred_track_selectors", {})
    arenas = [dict(id=f"arena:{i}", display_name=arena_content.ARENAS[i]) for i in pool
              if count or arena_content.ARENAS[i] not in transfers]
    required = set(content_plan.required_ids(opts, tracks, arenas, {p["id"]: p for p in packages},
                                             transfers.items()))
    reserved = {kind: sum(t["id"] in required and t["origin"] == kind for t in tracks)
                for kind in ("retail", "custom", "cortex_vortex")}
    return reserved, sum(a["id"] in required for a in arenas), len(tracks)


def preview_pad_budget(values):
    """Return a versioned budget or an actionable error, without drawing a seed.

    guaranteed_arenas is included in allocated.crystals. remaining_track_slots
    is capacity, and may exceed the number of optional tracks in a small pool.
    """
    result = dict(schema=1, capacity=pad_budget.PADS)
    try:
        opts = _options(values)
        world = SimpleNamespace(options=opts)
        result["requested"] = dict(cups=opts.cup_count.value, crystals=opts.crystal_challenge_count.value)
        reserved, arenas, pool_size = _reservations(world)
        result.update(guaranteed_tracks=reserved, guaranteed_arenas=arenas)
        tracks = sum(reserved.values())
        cups, crystals = pad_budget.resolve(world, tracks, arenas)
        if arenas > crystals:
            raise OptionError("More guaranteed arenas than Crystal Challenges. Increase crystal_challenge_count "
                              "or remove an arena from required_entries.")
    except OptionError as exc:
        return dict(result, ok=False, error=str(exc))
    return dict(result, ok=True, allocated=dict(cups=cups, crystals=crystals),
                remaining_track_slots=pad_budget.PADS - tracks - cups - crystals,
                optional_track_pool=pool_size - tracks, weighted=hasattr(world, "ctr_pad_budget"),
                adjustments=notices.summary_lines(world))
