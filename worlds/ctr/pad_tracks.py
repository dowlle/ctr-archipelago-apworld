"""Tracks on chosen warp pads (`warp_pad_tracks`, issue 477).

The YAML names a physical pad and the track that goes on it. `parse` reads the shape
and the pad names, `resolve` finds the tracks among the seed's own and refuses what
another option already settles. The named tracks count as required entries, and
content_requirements.seat_content seats them before anything else. An empty map
changes nothing and nothing here draws.
"""
from Options import OptionError

from . import arena_content, content_cups, destinations, warp_pad_rules


def _fail(message):
    raise OptionError("CTR warp_pad_tracks: " + message)


def parse(raw):
    """{physical pad: track name as written}."""
    if not isinstance(raw, dict):
        _fail("must be a mapping of pad name to track name.")
    pads, ids = warp_pad_rules._pad_names(), {d.key: d.level_id for d in destinations.DESTINATIONS}
    out = {}
    for name, track in raw.items():
        if not isinstance(name, str) or not isinstance(track, str):
            _fail(f"{name!r}: {track!r} must be a pad name and a track name, both text.")
        key = pads.get(warp_pad_rules._norm(name))
        if key is None:
            warp_pad_rules._unknown_pad(name, _fail)
        if ids[key] in out:
            _fail(f"{key!r} is listed twice.")
        out[ids[key]] = track
    return out


def resolve(wanted, names, candidates, placement, known):
    """{physical pad: track id}. `names` maps the selectors of this seed's tracks and
    arenas to their ids, `candidates` are its tracks, and `known` holds the names of
    tracks a seed could have."""
    from .content_requirements import KEY_BY_PHYSICAL, PHYSICAL_KIND
    tracks, out = {track["id"]: track for track in candidates}, {}
    for physical, name in wanted.items():
        pad, tid = KEY_BY_PHYSICAL[physical], names.get(name)
        if tid not in tracks:
            if tid is not None or name in {*arena_content.ARENAS.values(), *content_cups.GEM_CUPS}:
                _fail(f"{pad!r}: {name!r} is not a track. Only tracks can be put on a pad.")
            if name in known:
                _fail(f"{pad!r}: {name!r} is not in this seed. Add it to the seed's tracks (retail_tracks, "
                      "custom_tracks or cortex_vortex_track), with a race it can run in track_modes.")
            _fail(f"{pad!r}: {name!r} is not a track this seed knows. Use the names retail_tracks and "
                  "required_entries take. For a missing custom track, use Save YAML for a room on the "
                  "Play Solo > Custom Tracks page.")
        other = next((p for p, t in out.items() if t == tid), None)
        if other is not None:
            _fail(f"{name!r} is on two pads, {KEY_BY_PHYSICAL[other]!r} and {pad!r}. A track has one pad.")
        if placement != "shuffle" and PHYSICAL_KIND[physical] != "track":
            _fail(f"{pad!r} cannot hold a track with pad_placement {placement}. Use pad_placement shuffle or a track pad.")
        if placement == "vanilla":
            home = tracks[tid].get("retail_id")
            if home is not None and home != physical:
                _fail(f"{pad!r}: pad_placement vanilla keeps {name!r} on its own pad. Use pad_placement shuffle or "
                      "shuffle_within_kind.")
            if home is None and any(track.get("retail_id") == physical for track in candidates):
                _fail(f"{pad!r}: pad_placement vanilla keeps the pad's own track there. Use another pad_placement or "
                      "leave that track out of retail_tracks.")
        out[physical] = tid
    return out
