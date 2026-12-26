"""The Final Challenge's field, format, tracks, weapons and surprise racers.

N. Oxide's second race is a duel, a duo or a chaos race of five
(`oxide_final_rivals`), as one race or as two in a row (`oxide_final_format`),
on the tracks and with the weapons the YAML asks for. `oxide_challenge_track`
moves his first race, which stays one race against the racer of his garage.

ROOM DATA. `bosses.final`, with FEATURE, exists only when the older data cannot
say what the room asks for (`needed`); every other room keeps its wire. A chaos
race on Cortex Vortex or Oxide Station with nothing else changed stays
`bosses.final_chaos`.

  * `legs`: one or two track ids. The first is the track of encounter
    `encounter/garage:4/1`. The second has no encounter: it makes no check and
    is no logic route, but its finish rank counts in the Final Challenge's rule.
  * `rivals`: racer numbers, the lead first.
  * `surprise`: the last of them, who race nowhere else.
  * `kits`: one weapon schedule per rival with weapons of his own, on N. Oxide's
    13 retail segment starts. The lead's is null when he keeps the room's own.

SURPRISES. A racer in `oxide_final_guests` is taken out before the first draw:
no starter, no items, no lock, no garage, no Hit check. An original leaves the
roster (`hidden`), a custom one gets a `custom_racers` row marked `surprise`.
The encounter keeps the racer of N. Oxide's garage as its opponent, also when a
surprise takes his place.
"""
import re

from . import boss_encounters as be
from . import boss_track_shuffle, characters, content_bosses, custom_racers, destinations
from .Options import final_chaos

FEATURE = "final_challenge_v1"
KEY = "final"
KEYS = ("legs", "rivals", "surprise", "kits")
DUEL, DUO, CHAOS = "duel", "duo", "chaos"
#: Rivals on the grid.
SEATS = {DUEL: 1, DUO: 2, CHAOS: 5}
#: Rivals with weapons of their own. A chaos field shares one set.
KITS = {DUEL: 1, DUO: 2, CHAOS: 1}
DEFAULT_KIT, MIXED_KIT, OXIDE_KIT = "default", "mixed", "n_oxide"
RANDOM_TRACK = "random_track"
#: The two races with no list of tracks, in an order the seed draws.
CUP_TRACKS = (content_bosses.OXIDE_STATION, destinations.CORTEX_VORTEX)
ENCOUNTER = content_bosses.encounter_id(content_bosses.OXIDE_GARAGE, 1)
ENTRY = content_bosses.entry_id(content_bosses.OXIDE_GARAGE, 1)
FIXED_KITS = {**be.SIGNATURES, OXIDE_KIT: be.OXIDE_RETAIL}
error = content_bosses.error


# ---------------------------------------------------------------------------
# Surprise racers
# ---------------------------------------------------------------------------

def _original(text):
    """The original racer behind a YAML name or option value, or None."""
    key = characters._option_key(text.strip()) if isinstance(text, str) else ""
    return characters.OXIDE if key == "n_oxide" else characters.OPTION_KEY_TO_CHARACTER.get(key)


def _listed(options):
    option = getattr(options, "oxide_final_guests", None)
    return option.value if option is not None else ()


def custom_guests(options):
    """The custom racers of `oxide_final_guests`, by key, in YAML order."""
    return [text for text in _listed(options) if _original(text) is None]


def hidden(plan):
    """The numbers of the originals only the Final Challenge seats."""
    return frozenset(n for n in surprises(plan) if n < custom_racers.FIRST_NUMBER)


def surprises(plan):
    """The racer numbers only the Final Challenge seats."""
    return ((plan.get("bosses") or {}).get(KEY) or {}).get("surprise", ())


def field(options):
    """`duel`, `duo` or `chaos`. The old chaos tracks choose it whatever
    `oxide_final_rivals` says."""
    return CHAOS if final_chaos(options.oxide_final_track) else options.oxide_final_rivals.current_key


def _roles(options, name, key, custom):
    """Every role before the final the YAML gives a racer itself. A default pool
    or a random draw is none: he just leaves it."""
    roles = []
    if options.starting_character.current_key.lower() == key:
        roles.append("starting_character")
    if custom:
        roles += [o for o in ("custom_racers", "rival_only_racers") if key in getattr(options, o).value]
    own = {name, f"Progressive {name}", custom_racers.RIVAL_NAME.format(name)}
    roles += [o for o in ("start_inventory", "start_inventory_from_pool")
              if any(item in own or item.endswith(f"({name})") for item in getattr(options, o).value)]
    pool = options.boss_character_pool.value
    if be.opponent_on(options):
        if (key if custom else name) in pool and name != be.OXIDE_NAME \
                and pool - {be.OXIDE_NAME} != set(be.OPPONENT_NAMES):
            roles.append("boss_character_pool")
    elif name in be.GARAGE_BOSS.values():
        roles.append("garage boss (turn on boss_opponent_shuffle to free the garage)")
    return roles


def reserve(world, record):
    """Check `oxide_final_guests` before anything is drawn, and return the
    numbers of its original racers."""
    o = world.options
    listed = _listed(o)
    if not listed:
        return frozenset()
    if record is None or record["oxide_goal"] == content_bosses.GOAL_DISABLED:
        error("oxide_final_guests needs the Final Challenge, and this seed has none. Turn on boss_garages and choose "
              "another oxide_goal than disabled, or empty oxide_final_guests.")
    kind, seen = field(o), []
    if len(listed) > SEATS[kind]:
        error(f"oxide_final_guests lists {len(listed)} racers, and oxide_final_rivals: {kind} has room for "
              f"{SEATS[kind]}. Remove racers or choose a larger field.")
    for text in listed:
        original = _original(text)
        key = characters._option_key(original) if original else text
        if not original and (not isinstance(text, str) or not custom_racers.KEY.fullmatch(text)):
            error(f"oxide_final_guests names {text!r}, which is not an original racer or a custom racer's short name.")
        if key in seen:
            error(f"oxide_final_guests names {text!r} twice.")
        seen.append(key)
        facts = {} if original else {**custom_racers.INDEX.get(key, {}), **_changes(o, key)}
        name = original or str(facts.get("name", key))
        roles = _roles(o, name, key, original is None)
        if roles:
            error(f"oxide_final_guests keeps {name if original else repr(key)} for the Final Challenge, but this YAML "
                  f"also uses them here: {'; '.join(roles)}. Remove them there or from oxide_final_guests.")
        if original == be.OXIDE_NAME and not be.oxide_in_pool(o):
            error("oxide_final_guests names Nitros Oxide, but he races in his own garage. Turn on "
                  "boss_opponent_shuffle and add Nitros Oxide to boss_character_pool, so another racer takes the "
                  "garage.")
    return frozenset(characters.ROSTER_CHARACTER_ID[name] for name in map(_original, listed) if name)


def _changes(options, key):
    changes = options.custom_racer_overrides.value.get(key, {})
    return changes if isinstance(changes, dict) else {}


# ---------------------------------------------------------------------------
# Tracks
# ---------------------------------------------------------------------------

def _fold(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower().replace("'", "").replace(".", "")).strip("_")


def carries(name, points, raced):
    """Can a race of N. Oxide's garage stand on this venue? The rule of the
    garage venues, for all four garages, because a partner brings any of their
    weapon sets: `points` {custom venue: restart points}, `raced` the custom
    tracks on a pad or in a cup."""
    if name.startswith("custom/"):
        return name in raced and all(boss_track_shuffle.schedule_fits(row[0], points.get(name))
                                     for row in boss_track_shuffle.GARAGES)
    return name == destinations.CORTEX_VORTEX or all(
        boss_track_shuffle.inherited_attack_certified(row[0], name) for row in boss_track_shuffle.GARAGES)


class _Tracks:
    """The tracks the two races of N. Oxide's garage may use, by YAML name."""

    def __init__(self, world, customs, points, raced):
        """`customs` is [(venue, its YAML names)] of the YAML's custom tracks."""
        from .content_plan import cortex_track, track_names
        o = world.options
        self.rng, self.points, self.raced = world.random, points, raced
        vortex = track_names(cortex_track(), None)
        own = [(name, (name,)) for name in boss_track_shuffle.VENUES] + [(destinations.CORTEX_VORTEX, vortex)]
        self.names, self.exact = {}, {}
        for venue, names in own + customs:
            for name in names:
                self.exact.setdefault(name, venue)
                self.names.setdefault(_fold(name), venue)
        self.pool = [t for t in boss_track_shuffle.venue_pool(o) if carries(t, points, raced)]
        self.pool += [venue for venue, names in own[-1:] + customs
                      if carries(venue, points, raced) and content_bosses.in_track_pool(o, *names)]

    def find(self, option, text):
        venue = self.exact.get(text) or self.names.get(_fold(text))
        if venue is None:
            error(f"{option} names {text!r}, which is not an original race track, Cortex Vortex or a track in "
                  "custom_tracks.")
        if carries(venue, self.points, self.raced):
            return venue
        if venue not in self.raced:
            error(f"{option} names {text!r}, but this seed races that track on no warp pad and in no cup. Add it to "
                  "required_entries or choose another track.")
        error(f"{option} names {text!r}, but that track can't hold a boss race: it needs computer racers and enough "
              "checkpoints. Choose another track.")

    def draw(self, option, used=()):
        left = [venue for venue in self.pool if venue not in used]
        if not left:
            error(f"{option}: random_track has no track left. Allow more tracks in retail_tracks and boss_track_pool.")
        return self.rng.choice(left)

    def pick(self, option, texts):
        """The venues of one option's tracks, all different, the named ones first."""
        out = [None if _fold(text) == RANDOM_TRACK else self.find(option, text) for text in texts]
        for n, venue in enumerate(out):
            if venue is not None and venue in out[:n]:
                error(f"{option} names {texts[n]!r} twice. The two races need different tracks.")
        for n, venue in enumerate(out):
            if venue is None:
                out[n] = self.draw(option, out)
        return out


def _draw_tracks(world, tracks, kind):
    """(the first challenge's venue, [the final's venues])."""
    o = world.options
    first = tracks.pick("oxide_challenge_track", [o.oxide_challenge_track.current_key])[0]
    if o.oxide_final_format.current_key == "single_race":
        if o.oxide_final_cup_tracks.value:
            from .notices import note_ignored
            note_ignored(world, "Oxide Final Cup Tracks (Oxide Final Format single_race)")
        if final_chaos(o.oxide_final_track):
            from .Options import final_on_cortex
            return first, [destinations.CORTEX_VORTEX if final_on_cortex(o.oxide_final_track)
                           else content_bosses.OXIDE_STATION]
        return first, tracks.pick("oxide_final_track", [o.oxide_final_track.current_key])
    listed = list(o.oxide_final_cup_tracks.value)
    if not listed:
        return first, world.random.sample(CUP_TRACKS, 2)
    if len(listed) != 2:
        error(f"oxide_final_cup_tracks lists {len(listed)} track{'s' if len(listed) > 1 else ''}. List two different "
              "tracks, or none.")
    return first, tracks.pick("oxide_final_cup_tracks", listed)


# ---------------------------------------------------------------------------
# Weapons
# ---------------------------------------------------------------------------

def _spread(rows):
    """Rows of a garage's five segments over N. Oxide's 13, in order, each kept."""
    return [rows[n * len(rows) // be.OXIDE_SEGMENTS] for n in range(be.OXIDE_SEGMENTS)]


def _schedule(rows, intensity):
    """A weapon set's rows on N. Oxide's segment starts at the room's intensity."""
    return [[cp, throw, weapon, path, be.scale_cooldown(cooldown, intensity), juice]
            for cp, (weapon, throw, path, cooldown, juice) in zip(be.OXIDE_CHECKPOINTS, _spread(rows))]


def families(schedule):
    return frozenset(be.family_of(row[2]) for row in schedule) - {None}


def _own_kit(opponents, intensity):
    """The room's own Final Challenge weapons: the drawn profile, or retail."""
    drawn = opponents[content_bosses.OXIDE_GARAGE][1] if opponents else None
    return drawn or _schedule(be.OXIDE_RETAIL, intensity)


def _draw_kits(world, kind, opponents, partner):
    """The `kits` list. `partner` is the garage of a duo's second racer, None
    when he is a surprise. A set a default leads to is drawn again until the two
    use different weapon families; two choices of the host that cannot are refused."""
    o, rng = world.options, world.random
    asked = [str(name).lower() for name in o.oxide_final_kits.value]
    if len(asked) > KITS[kind]:
        error(f"oxide_final_kits lists {len(asked)} weapon sets, and oxide_final_rivals: {kind} takes at most "
              f"{KITS[kind]}.")
    unknown = [name for name in asked if name not in o.oxide_final_kits.valid_keys]
    if unknown:
        error(f"oxide_final_kits names {unknown[0]!r}. Use {', '.join(o.oxide_final_kits.valid_keys)}.")
    asked += [DEFAULT_KIT] * (KITS[kind] - len(asked))
    allowed, intensity = be.allowed_families(o), be._intensity(o)
    fixed = {name: _schedule(rows, intensity) for name, rows in FIXED_KITS.items()}

    def mixed(other=None):
        if len(allowed) < be.MIX_MIN:
            error(f"oxide_final_kits: a mixed weapon set needs at least {be.MIX_MIN} weapon types, but "
                  "boss_weapon_pool leaves " + (", ".join(allowed) or "none") + ".")
        for _ in range(1000):
            kit = _schedule(be._mixed_rows(rng, allowed, be.OXIDE_SEGMENTS, be.MIX_MIN, be.MIX_MAX), intensity)
            if other is None or families(kit) != families(other):
                return kit
        error("oxide_final_kits: boss_weapon_pool leaves too few weapon types for two different weapon sets. Allow "
              "more weapons.")

    def replacement(other):
        """A drawn original set, else a mixed one, unlike `other`."""
        names = [name for name in be.allowed_signatures(o) if families(fixed[name]) != families(other)]
        return fixed[rng.choice(names)] if names else mixed(other)

    if kind != DUO:
        return [None if asked[0] == DEFAULT_KIT else fixed.get(asked[0]) or mixed()]
    lead, second = asked
    if lead in fixed and second in fixed and families(fixed[lead]) == families(fixed[second]):
        error(f"oxide_final_kits: {lead} and {second} use the same weapon types. The two bosses need different ones.")
    if lead == MIXED_KIT:
        first = mixed(fixed.get(second))
    elif lead == DEFAULT_KIT:
        own = _own_kit(opponents, intensity)
        first = replacement(fixed[second]) if second in fixed and families(own) == families(fixed[second]) else None
    else:
        first = fixed[lead]
    other = first or _own_kit(opponents, intensity)
    if second == MIXED_KIT:
        return [first, mixed(other)]
    if second in fixed:
        return [first, fixed[second]]
    drawn = opponents[partner][1] if opponents and partner is not None else None
    if drawn:
        kit = [[cp, *row[1:]] for cp, row in zip(be.OXIDE_CHECKPOINTS, _spread(drawn))]
        if families(kit) != families(other):
            return [first, kit]
    return [first, replacement(other)]


# ---------------------------------------------------------------------------
# The draw
# ---------------------------------------------------------------------------

def _seated(opponents):
    """(the racer of N. Oxide's garage, the four garage racers), by number."""
    if opponents:
        return opponents[content_bosses.OXIDE_GARAGE][0], [opponents[g][0] for g in range(4)]
    return content_bosses.OXIDE_ID, [row[4] for row in content_bosses.GARAGES]


def draw(world, record, opponents, customs, points, raced):
    """(the first challenge's venue, the Final Challenge's venues), and `final`
    in the record when the room needs it. Runs after every other boss draw and
    draws nothing for default options."""
    o = world.options
    if record["oxide_goal"] == content_bosses.GOAL_DISABLED:
        return content_bosses.OXIDE_STATION, [destinations.CORTEX_VORTEX]
    kind = field(o)
    first, venues = _draw_tracks(world, _Tracks(world, customs, points, raced), kind)
    guests = []
    keys = {row["key"]: row["index"] for row in world.ctr_custom_racers}
    for text in _listed(o):
        original = _original(text)
        guests.append(characters.ROSTER_CHARACTER_ID[original] if original else keys[text])
    lead, garages = _seated(opponents)
    partner = None
    seats = [lead] + (garages if kind == CHAOS else [])
    if kind == DUO and not guests:
        partner = world.random.randrange(4)
        seats.append(garages[partner])
    rivals = seats[:SEATS[kind] - len(guests)] + guests
    final = dict(legs=[content_bosses.track_id_of(venue) for venue in venues], rivals=rivals, surprise=guests,
                 kits=_draw_kits(world, kind, opponents, partner))
    if needed(final, first):
        record.pop(content_bosses.CHAOS_KEY, None)
        record[KEY] = final
    return first, venues


def needed(final, first):
    """Can only `bosses.final` say this? Not a duel or a chaos race on Cortex
    Vortex or Oxide Station, after a first challenge on Oxide Station, without
    surprises and with the room's own weapons."""
    plain = [content_bosses.track_id_of(name) for name in CUP_TRACKS]
    return (first != content_bosses.OXIDE_STATION or len(final["legs"]) > 1 or final["legs"][0] not in plain
            or len(final["rivals"]) == SEATS[DUO] or bool(final["surprise"]) or final["kits"] != [None])


# ---------------------------------------------------------------------------
# A finished plan
# ---------------------------------------------------------------------------

def check(record, first, venues, opponents, points, raced, customs, intensity):
    """Refuse a `bosses.final` the draw cannot produce. `first` and `venues` are
    the venues the plan's encounters and legs name."""
    marked = [row["index"] for row in customs if custom_racers.surprise(row)]
    final = record.get(KEY)
    if final is None:
        if marked:
            error("a surprise racer without bosses.final")
        return
    legs, rivals, surprise, kits = (final[key] for key in KEYS)
    if not 1 <= len(legs) <= 2 or len(set(legs)) != len(legs):
        error("bosses.final.legs must be one track or two different ones")
    for venue in (first, *venues):
        if not carries(venue, points, raced):
            error(f"{venue} cannot hold a race of N. Oxide's garage")
    if not needed(final, first):
        error("bosses.final on a Final Challenge the older room data can say")
    if len(rivals) not in SEATS.values() or len(set(rivals)) != len(rivals) \
            or not all(type(n) is int and 0 <= n < custom_racers.FIRST_NUMBER + len(customs) for n in rivals):
        error("bosses.final.rivals must be one, two or five different racers of the room")
    ordinary = rivals[:len(rivals) - len(surprise)]
    if len(surprise) > len(rivals) or rivals[len(ordinary):] != surprise:
        error("bosses.final.surprise must be the last of the rivals, in their order")
    lead, garages = _seated(opponents)
    if set(surprise) & {lead, *garages}:
        error("a surprise racer of the Final Challenge holds a boss garage")
    if marked != [n for n in surprise if n >= custom_racers.FIRST_NUMBER]:
        error("the surprises of custom_racers and bosses.final differ")
    if len(rivals) == SEATS[DUO] and len(ordinary) == 2:
        fits = ordinary[0] == lead and ordinary[1] in garages
    else:
        fits = ordinary == [lead, *garages][:len(ordinary)]
    if not fits:
        error("bosses.final.rivals are not the racers of the boss garages")
    if len(kits) != (2 if len(rivals) == SEATS[DUO] else 1) or None in kits[1:]:
        error("bosses.final.kits must hold one weapon set, or two for two rivals, and only the first may be null")
    retail = _schedule(be.OXIDE_RETAIL, intensity)
    for kit in kits:
        if kit is None or kit == retail:
            continue
        content_bosses._check_schedule(kit, be.OXIDE_CHECKPOINTS, intensity, True, "the Final Challenge")
        if not 1 <= len(families(kit)) <= be.MIX_MAX:
            error("a Final Challenge weapon set uses one to four weapon families")
    if len(kits) == 2 and families(kits[0] or _own_kit(opponents, intensity)) == families(kits[1]):
        error("the two weapon sets of the Final Challenge use the same weapon families")


def second_leg(plan):
    """The track id of the second race, or None."""
    legs = ((plan.get("bosses") or {}).get(KEY) or {}).get("legs", ())
    return legs[1] if len(legs) > 1 else None


def seats_lead(record):
    """Does the racer of N. Oxide's garage race in the Final Challenge himself?
    With `surprise` filling every seat he does not."""
    final = (record or {}).get(KEY)
    return final is None or len(final["surprise"]) < len(final["rivals"])


def restore_options(options, plan, first, venues):
    """Universal Tracker: the Final Challenge options from the plan."""
    record = plan["bosses"]
    final = record.get(KEY)
    chaos = bool(record.get(content_bosses.CHAOS_KEY))
    size = len(final["rivals"]) if final else SEATS[CHAOS if chaos else DUEL]
    options.oxide_final_rivals.value = list(SEATS.values()).index(size)
    options.oxide_final_format.value = int(len(venues) > 1)
    options.oxide_challenge_track.value = 0 if first == content_bosses.OXIDE_STATION else first
    options.oxide_final_cup_tracks.value = list(venues) if len(venues) > 1 else []
    plain = {destinations.CORTEX_VORTEX: 0, content_bosses.OXIDE_STATION: 1}
    track = options.oxide_final_track
    track.value = plain.get(venues[0], venues[0]) if not chaos else (
        track.option_vortex_chaos if venues[0] == destinations.CORTEX_VORTEX else track.option_vanilla_chaos)
    customs = plan.get("custom_racers", ())
    options.oxide_final_guests.value = [
        characters.CHARACTER_ID_TO_NAME[n] if n < custom_racers.FIRST_NUMBER
        else customs[n - custom_racers.FIRST_NUMBER]["key"] for n in (final["surprise"] if final else ())]
    options.oxide_final_kits.value = []


def spoiler_lines(plan):
    """The whole Final Challenge, surprises named, () without `bosses.final`."""
    final = (plan.get("bosses") or {}).get(KEY)
    if final is None:
        return ()
    from .content_plan import room_title
    names = content_bosses._names_by_number(plan.get("custom_racers", ()))
    tracks = {t["id"]: t for t in plan["tracks"]}
    titles = [room_title(tracks[leg]) for leg in final["legs"]]
    kind = next(kind for kind, seats in SEATS.items() if seats == len(final["rivals"]))
    rivals = [names[n] + (" (surprise)" if n in final["surprise"] else "") for n in final["rivals"]]
    lines = [f"Final Challenge: {kind}, " + (f"two races, {titles[0]} then {titles[1]}" if len(titles) > 1
                                           else titles[0]) + ", against " + ", ".join(rivals)]
    for n, kit in enumerate(final["kits"]):
        if kit is not None:
            who = names[final["rivals"][n]] if kind != CHAOS else "every rival"
            lines.append(f"Final Challenge weapons of {who}: {be.kit_label(kit)}")
    return tuple(lines)
