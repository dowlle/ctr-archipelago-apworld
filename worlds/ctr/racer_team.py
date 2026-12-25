"""Racer teams, and the racers who fill the field when others leave it.

TEAM. `team_mode` limits the playable racers to a themed four, a random
team or the members of `team_racers`. The team is drawn after the
surprises of the Final Challenge are set aside and before everything else. A
teammate is never an ordinary opponent, has no Hit check and is no drawn boss.
A garage whose boss is not drawn keeps its own, teammate or not. Racers of
`custom_racers` outside the team are rivals, as in `rival_only_racers`.

OPENERS. Racers 0 to 7 race from the start. Teammates and surprises leave that
group, and nobody races the racer on their own base, so the game could run out
of opponents. `openers` are the fewest original racers from 8 up who bring every
playable racer seven opponents. An opener with a garage in this seed still waits
for it in logic, and only fills an empty seat.

CLASSES AND STARTING RANKS. A teammate drives the class `team_classes` gives
them; else the starting racer drives `starting_stat_class`; else each racer
their own class. With Progressive Stats on, that class and
`team_starting_stats` set the rank every stat starts on, and a chain has as many
copies as the racer (or, shared, the lowest on the team) needs to reach the top.

ROOM DATA. `racer_team` with FEATURE: {"team": [...], "openers": [...]}, racer
numbers in ascending order, present when at least one list is not empty. Two more
lists follow the order of `team`: `classes`, the entries of `team_classes` while
the stats are the ordinary class stats, and `ranks`, the starting ranks when one
is above the lowest. A room without a team and without original surprises keeps
its wire.
"""
from . import boss_encounters as be
from . import characters, content_bosses, custom_racers, final_challenge
from .progressive_capability import STAT_CHAINS

FEATURE = "racer_team_v1"
LARGE_FEATURE = "racer_team_v2"
KEY = "racer_team"
SIZE = 4
SIZES = (4, 8, 16, 24, 32)
#: Opponents in a full race.
OPPONENTS = 7
OFF, RANDOM, CUSTOM = "off", "random_team", "custom"
THEMES = {
    "bandicoots": ("Crash Bandicoot", "Coco Bandicoot", "Polar", "Pura"),
    "cortex": ("Neo Cortex", "N. Gin", "Tiny Tiger", "Dingodile"),
    "bosses": ("Ripper Roo", "Papu Papu", "Komodo Joe", "Pinstripe"),
    "misfits": ("N. Tropy", "Fake Crash", "Penta Penguin", "Nitros Oxide"),
}
ORIGINALS = frozenset(characters.CHARACTER_ID_TO_NAME)
#: The originals who race from the start in every seed.
FIRST_GROUP = frozenset(range(8))
_NUMBER = characters.ROSTER_CHARACTER_ID
#: Who opens first: the three without a garage, then the garage bosses by garage, then N. Oxide.
_EXTRAS = tuple(_NUMBER[name] for name in ("N. Tropy", "Penta Penguin", "Fake Crash"))
_BOSSES = tuple(row[4] for row in content_bosses.GARAGES)
CLASSES = custom_racers.CLASSES
#: Ranks of a class: top speed, acceleration and turning, 0 VERY LOW to 4 VERY HIGH.
CLASS_RANKS = {"balanced": (1, 1, 2), "acceleration": (2, 3, 1), "speed": (3, 0, 0), "turning": (0, 2, 3)}
RANK_NAMES = ("VERY LOW", "LOW", "MEDIUM", "HIGH", "VERY HIGH")
#: The originals' own classes, by number.
OWN_CLASS = {_NUMBER[name]: CLASSES.index(kind) for kind, names in {
    "balanced": ("Crash Bandicoot", "Neo Cortex", "Komodo Joe", "Fake Crash", "Nitros Oxide"),
    "acceleration": ("Coco Bandicoot", "N. Gin", "Pinstripe"),
    "speed": ("Tiny Tiger", "Dingodile", "Papu Papu", "N. Tropy"),
    "turning": ("Polar", "Pura", "Ripper Roo", "Penta Penguin")}.items() for name in names}
ONE_BELOW, CLASS, VERY_LOW = "one_below_class", "class", "very_low"
error = content_bosses.error


# ---------------------------------------------------------------------------
# The team
# ---------------------------------------------------------------------------

def feature(record):
    return LARGE_FEATURE if len(record["team"]) > SIZE else FEATURE


def _label(member):
    """A teammate in an error text: an original's name, a custom racer's key."""
    return member if member in _NUMBER else repr(member)


def _listed(options):
    """Members of `team_racers`, originals by name and custom racers by key."""
    out = []
    for text in options.team_racers.value:
        member = final_challenge._original(text) or text
        if member not in _NUMBER and (not isinstance(member, str) or not custom_racers.KEY.fullmatch(member)):
            error(f"team_racers names {text!r}, which is not an original racer or a custom racer's short name.")
        if member in out:
            error(f"team_racers names {text!r} twice.")
        out.append(member)
    if len(out) not in SIZES:
        error(f"team_mode: custom needs exactly 4, 8, 16, 24 or 32 racers in team_racers, and it lists {len(out)}.")
    return out


def _starter(options, eligible):
    """The racer `starting_character` names, or None for a random starter and
    for a name that is no racer of this seed (resolve_starting_character)."""
    key = options.starting_character.current_key.lower()
    member = characters.OPTION_KEY_TO_CHARACTER.get(key, key)
    return member if member in eligible else None


def _base(options, member):
    if member in _NUMBER:
        return member
    base = {**custom_racers.INDEX.get(member, {}), **final_challenge._changes(options, member)}.get("base")
    return characters.OPTION_KEY_TO_CHARACTER.get(str(base).lower(), base)


def _draw(world, hidden):
    """Keep enough original opponents for the first race, before any Rival items.
    Draw four as before so existing seeds keep their random sequence."""
    o = world.options
    eligible = [name for name, number in _NUMBER.items()
                if number not in hidden and not characters._excluded_racer(world, name)]
    eligible += [key for key in o.custom_racers.value if isinstance(key, str) and key not in o.rival_only_racers.value]
    starter = _starter(o, eligible)
    first = [starter] if starter else []
    others = [member for member in eligible if member != starter]
    size = o.team_size.value
    if size != SIZE:
        # With eight opponents a teammate can take one base off the grid.
        # With exactly seven, every custom teammate's base must either join
        # the team or be a hidden guest. All eligible customs are then needed.
        available = ORIGINALS - set(hidden)
        custom = [member for member in eligible if member not in _NUMBER]
        limit = len(available) - OPPONENTS - 1
        if limit + len(custom) == size - 1:
            required = {_base(o, member) for member in custom}
            required = {name for name in _NUMBER if name in required and _NUMBER[name] in available}
            if starter in _NUMBER:
                required.add(starter)
            if len(required) <= limit + 1 and required.issubset(eligible):
                first = [member for member in eligible if member in required or member in custom]
                others = [member for member in eligible if member not in first]
                return first + world.random.sample(others, size - len(first))
        if limit + len(custom) < size:
            error(f"team_size {size} with {len(custom)} eligible custom racers cannot leave seven opponents "
                  f"per teammate. Use {size - limit} custom racers to allow for shared bases, or choose a smaller team.")
        world.random.shuffle(others)
        team = first
        used = int(starter in _NUMBER)
        for member in others:
            if member in _NUMBER:
                if used >= limit:
                    continue
                used += 1
            team.append(member)
            if len(team) == size:
                break
        if len({_base(o, member) for member in team}) == 1:
            team[-1] = next(m for m in others if m in _NUMBER and m != _base(o, team[0]))
        return team
    while True:
        team = first + world.random.sample(others, SIZE - len(first))
        if len({_base(o, member) for member in team}) > 1:
            return team


def draw(world, hidden):
    """This seed's team, originals by name and custom racers by key, () without
    one. `hidden` holds the numbers of the original surprises."""
    from .notices import adjusted, note_ignored
    o = world.options
    mode = o.team_mode.current_key
    if mode != CUSTOM and o.team_racers.value:
        note_ignored(world, f"Team Racers (Team Mode {mode})")
    if mode != RANDOM and o.team_size.value != SIZE:
        note_ignored(world, f"Team Size (Team Mode {mode})")
    if mode == OFF:
        return ()
    if mode == RANDOM:
        team = _draw(world, hidden)
    else:
        team = _listed(o) if mode == CUSTOM else list(THEMES[mode])
        surprises = {final_challenge._original(text) or text for text in o.oxide_final_guests.value}
        for member in team:
            for option, racers in (("oxide_final_guests", surprises), ("rival_only_racers", o.rival_only_racers.value)):
                if member in racers:
                    error(f"{_label(member)} is on your team (team_mode: {mode}) and also in {option}. Remove them from "
                          "one of the two.")
            if member == characters.OXIDE and characters.oxide_removed(world):
                error(f"{member} is on your team (team_mode: {mode}), and remove_playable_oxide takes them out of the "
                      "playable racers. Turn that off or choose another team.")
        starter = _starter(o, [*_NUMBER, *o.custom_racers.value, *o.rival_only_racers.value, *team])
        if starter and starter not in team:
            error(f"starting_character names {_label(starter)}, who is not on your team (team_mode: {mode}): "
                  f"{', '.join(map(_label, team))}. Choose one of them, or random_starter.")
    pool = o.boss_character_pool.value
    if be.opponent_on(o) and pool != set(o.boss_character_pool.default):
        left = [member for member in team if member in pool]
        if left:
            adjusted(world, "team_boss_pool", f"Boss Character Pool: left out {', '.join(left)}, because they are on "
                                              "your team.")
    return tuple(team)


def _class_entries(world, team):
    """{teammate: class number} of `team_classes`, as far as it does something."""
    from .notices import note_ignored
    o = world.options
    entries, mode = o.team_classes.value, o.team_mode.current_key
    if not entries:
        return {}
    if not team:
        note_ignored(world, f"Team Classes (Team Mode {mode})")
        return {}
    out = {}
    for text, kind in entries.items():
        member = final_challenge._original(text) or text
        if member not in _NUMBER and (not isinstance(member, str) or not custom_racers.KEY.fullmatch(member)):
            error(f"team_classes names {text!r}, which is not an original racer or a custom racer's short name.")
        if kind not in CLASSES:
            error(f"team_classes gives {text!r} the class {kind!r}. Use one of {', '.join(CLASSES)}.")
        if member in out:
            error(f"team_classes names {text!r} twice.")
        if member not in team and mode != RANDOM:
            error(f"team_classes names {_label(member)}, who is not on your team (team_mode: {mode}): "
                  f"{', '.join(map(_label, team))}.")
        out[member] = CLASSES.index(kind)
    absent = [member for member in out if member not in team]
    if absent:
        note_ignored(world, f"Team Classes ({', '.join(absent)}: not drawn for the team)")
    if characters.effective_stat_config(world)[0] == characters.STAT_SOURCE_EDITABLE:
        note_ignored(world, "Team Classes (Editable Stats on)")
        return {}
    return {member: kind for member, kind in out.items() if member in team}


def install(world, rows, team, hidden):
    """Keep the seed's racers and the team, by number, on the world. `rows` are
    its custom racers, the playable ones being those on the team."""
    keys = {row["key"]: row["index"] for row in rows}
    number = lambda member: _NUMBER.get(member, keys.get(member))
    world.ctr_team = tuple(sorted(map(number, team)))
    world.ctr_class_entries = {number(member): kind for member, kind in _class_entries(world, team).items()}
    custom_racers.install(world, rows, benched_numbers(hidden, world.ctr_team))


def start_racers(world):
    """The class and starting ranks of the team, once the starting racer is known.
    Returns the record's `classes` and `ranks`, None where there is nothing to say."""
    o, team, entries = world.options, world.ctr_team, world.ctr_class_entries
    starter = characters.racer_ids(world.ctr_custom_racers)[world.ctr_starting_character] if team else None
    world.ctr_team_classes = {n: entries.get(n, _default_class(n, starter, o.starting_stat_class.value,
                                                               world.ctr_custom_racers)) for n in team}
    source = characters.effective_stat_config(world)[0]
    classes = ([entries.get(n) for n in team] if entries and source == characters.STAT_SOURCE_VANILLA else None)
    ranks = ([_ranks(kind, o.team_starting_stats.current_key) for kind in world.ctr_team_classes.values()]
             if source == characters.STAT_SOURCE_PROGRESSIVE else [])
    ranks = ranks if any(map(any, ranks)) else None
    world.ctr_start_ranks = start_ranks({"custom_racers": world.ctr_custom_racers, KEY: record(team, (), classes, ranks)
                                         or {}})
    return classes, ranks


def _default_class(number, starter, stat_class, rows):
    """A teammate's class without an entry in `team_classes`."""
    if number == starter and stat_class:
        return stat_class - 1
    return OWN_CLASS[number] if number in ORIGINALS else CLASSES.index(rows[number - custom_racers.FIRST_NUMBER]["class"])


def _ranks(kind, mode):
    less = {CLASS: 0, ONE_BELOW: 1, VERY_LOW: 4}[mode]
    return [max(0, rank - less) for rank in CLASS_RANKS[CLASSES[kind]]]


def pool_note(world):
    """Why `boss_character_pool` is short, for its errors."""
    team = getattr(world, "ctr_team", ())
    if not team:
        return ""
    names = content_bosses._names_by_number(world.ctr_custom_racers)
    return f" The racers on your team are left out: {', '.join(names[number] for number in team)}."


# ---------------------------------------------------------------------------
# Reading a plan
# ---------------------------------------------------------------------------

def members(plan):
    return tuple(plan.get(KEY, {}).get("team", ()))


def openers(plan):
    return tuple(plan.get(KEY, {}).get("openers", ()))


def start_ranks(plan):
    """{teammate's item name: {stat chain: starting rank}}, {} without starting ranks."""
    return {characters.racer_name(plan, number): dict(zip(STAT_CHAINS, row))
            for number, row in zip(members(plan), plan.get(KEY, {}).get("ranks", ()))}


def benched_numbers(hidden, team):
    """`benched` before the plan exists."""
    return frozenset(hidden) | (ORIGINALS - set(team) if team else frozenset())


def benched(plan):
    """The numbers of the originals nobody can play: the surprises, and with a
    team everybody outside it."""
    return benched_numbers(final_challenge.hidden(plan), members(plan))


def spared(plan):
    """The numbers without a Hit check, next to the custom surprises: the
    original surprises and the team."""
    return final_challenge.hidden(plan) | set(members(plan))


# ---------------------------------------------------------------------------
# Openers
# ---------------------------------------------------------------------------

def _seated(entries):
    """The racers who hold a garage."""
    return {entry["opponent"]["character_id"] for entry in entries if entry["kind"] in content_bosses.KINDS}


def _opening(team, hidden, customs, seated):
    """(how many openers, the groups they come from in order). A group is taken
    whole before the next one; who comes from the last one is a random choice."""
    outside = set(team) | set(hidden)
    first = FIRST_GROUP - outside
    extras = ORIGINALS - FIRST_GROUP - outside
    bases = (set(team) & ORIGINALS if team else ORIGINALS - outside) | {row["base"] for row in custom_racers.playable(customs)}
    # Eight racers are enough for everybody. Seven are when nobody playable is
    # based on one of them.
    count = OPPONENTS - len(first)
    if first & bases or len(extras - bases) < count:
        count += 1
    else:
        extras -= bases
    waiting = lambda numbers, held: [n for n in numbers if n in extras and (n in seated) == held]
    groups = [waiting(_EXTRAS, held) for held in (False, True)]
    groups += [[number] for held in (False, True) for number in waiting(_BOSSES, held)]
    return max(0, count), groups + [waiting((content_bosses.OXIDE_ID,), held) for held in (False, True)]


def draw_openers(world, team, hidden, customs, entries):
    count, groups = _opening(team, hidden, customs, _seated(entries))
    if sum(map(len, groups)) < count:
        error("The team leaves fewer than seven starting opponents for at least one racer. "
              "Use fewer original teammates, add custom teammates in their place or remove surprise finalists.")
    out = []
    for group in groups:
        left = count - len(out)
        out += group if len(group) <= left else world.random.sample(group, left)
    return sorted(out)


def record(team, extra, classes=None, ranks=None):
    """The plan's `racer_team`, None when there is nothing to say."""
    if not team and not extra:
        return None
    return dict(team=list(team), openers=list(extra), **({"classes": classes} if classes else {}),
                **({"ranks": ranks} if ranks else {}))


def check(plan, customs, racers):
    """Refuse a `racer_team` the draw cannot produce, or a missing one."""
    team, extra = members(plan), openers(plan)
    if KEY in plan and not team and not extra:
        error("racer_team holds neither a team nor openers")
    for numbers in (team, extra):
        if list(numbers) != sorted(set(numbers)):
            error("the racers of racer_team must be different and in ascending order")
    hidden = final_challenge.hidden(plan)
    if team:
        if len(team) not in SIZES or [n for n in team if n >= custom_racers.FIRST_NUMBER] != [
                row["index"] for row in custom_racers.playable(customs)]:
            error("a team has 4, 8, 16, 24 or 32 racers, and its custom racers are exactly the playable ones of the room")
        if hidden & set(team):
            error("a surprise of the Final Challenge is on the team")
        if racers and racers["remove_playable_oxide"] and content_bosses.OXIDE_ID in team:
            error("Nitros Oxide is on the team and removed from the playable racers")
        bosses = plan.get("bosses") or {}
        entries = {entry["id"]: entry for entry in plan["entries"]}
        for enc in plan["encounters"]:
            drawn = bosses.get("oxide_in_pool" if enc["pad_id"] == f"garage:{content_bosses.OXIDE_GARAGE}"
                               else "opponent_shuffle")
            if drawn and entries[enc["entry_id"]]["opponent"]["character_id"] in team:
                error("a teammate was drawn as a garage boss")
    classes, ranks = (plan.get(KEY, {}).get(key) for key in ("classes", "ranks"))
    progressive = plan.get("capability", {}).get("stats_mode")
    if (classes is not None or ranks is not None) and not team:
        error("racer_team has classes or starting ranks without a team")
    if classes is not None and (progressive or len(classes) != len(team) or not any(kind is not None for kind in classes)):
        error("racer_team.classes needs one entry per teammate, at least one class and no Progressive Stats")
    if ranks is not None and (not progressive or len(ranks) != len(team) or _mode_of(ranks) is None):
        error("racer_team.ranks needs the starting ranks for each teammate with Progressive Stats")
    count, groups = _opening(team, hidden, customs, _seated(plan["entries"]))
    left = set(extra)
    for group in groups:
        want = min(len(group), count)
        if len(left & set(group)) != want:
            break
        left -= set(group)
        count -= want
    if left or count:
        error("racer_team.openers are not the racers this room needs from the start")


def _mode_of(ranks):
    """The `team_starting_stats` that gives these ranks, None when none does."""
    return next((mode for mode in (CLASS, ONE_BELOW)
                 if all(list(row) in [_ranks(kind, mode) for kind in range(len(CLASSES))] for row in ranks)), None)


def check_envelope(plan, co):
    if "classes" in plan.get(KEY, {}) and "stat_source" in co:
        error("racer_team.classes only counts with the ordinary class stats")


def check_targets(plan):
    """Refuse a Hit check nobody on the team can earn: all teammates on the target's
    base, and the target in no garage."""
    team = members(plan)
    rows = plan.get("custom_racers", ())
    base = lambda number: number if number in ORIGINALS else rows[number - custom_racers.FIRST_NUMBER]["base"]
    if len({base(number) for number in team}) != 1:
        return
    targets = {custom_racers.racer_hit_code(n, rows): n for n in range(custom_racers.FIRST_NUMBER + len(rows))}
    for item in plan["checks"]:
        if item["kind"] == "hit" and base(targets[item["location"]]) == base(team[0]) \
                and not any(route.get("encounter_id") for route in item["routes"]):
            error(f"nobody on your team can hit {item['display_name'].removeprefix('Hit ')}: all teammates are based on the "
                  "same racer, and two racers with one base never race each other. Put another racer on the team, or "
                  "turn hit_character off.")


# ---------------------------------------------------------------------------
# Tracker and spoiler
# ---------------------------------------------------------------------------

def restore(world, plan, co):
    """Universal Tracker: the room's team as a custom one, with its classes and
    starting ranks. With Progressive Stats the ranks tell the classes; a team that
    starts on VERY LOW does not say them, and they change nothing there."""
    options, rows, team = world.options, plan.get("custom_racers", ()), members(plan)
    options.team_mode.value = options.team_mode.options[CUSTOM if team else OFF]
    options.team_size.value = len(team) or SIZE
    key = lambda n: (characters.CHARACTER_ID_TO_NAME[n] if n in ORIGINALS
                     else rows[n - custom_racers.FIRST_NUMBER]["key"])
    options.team_racers.value = [key(n) for n in team]
    row = plan.get(KEY, {})
    ranks, progressive = row.get("ranks"), plan.get("capability", {}).get("stats_mode")
    mode = _mode_of(ranks) if ranks else VERY_LOW if team and progressive else ONE_BELOW
    default = {n: _default_class(n, co["starting_character"], co.get("starting_stat_class", 0), rows) for n in team}
    entries = {}
    if ranks:
        by_ranks = {tuple(_ranks(kind, mode)): kind for kind in range(len(CLASSES))}
        entries = {n: kind for n, kind in zip(team, (by_ranks[tuple(own)] for own in ranks)) if kind != default[n]}
    elif "classes" in row:
        entries = {n: kind for n, kind in zip(team, row["classes"]) if kind is not None}
    options.team_starting_stats.value = options.team_starting_stats.options[mode]
    options.team_classes.value = {key(n): CLASSES[kind] for n, kind in entries.items()}
    world.ctr_team, world.ctr_class_entries, world.ctr_team_classes = team, entries, {**default, **entries}
    world.ctr_start_ranks = start_ranks(plan)


def spoiler_lines(plan, starter, classes):
    """`starter` is the starting racer's number, `classes` the class numbers by racer."""
    names = content_bosses._names_by_number(plan.get("custom_racers", ()))
    lines = []
    if members(plan):
        lines.append("Team: " + ", ".join(names[n] + (" (start)" if n == starter else "") for n in members(plan)))
        row, progressive = plan[KEY], plan.get("capability", {}).get("stats_mode")
        if progressive or "classes" in row or (plan.get("racers") or {}).get("combined"):
            for n, ranks in zip(members(plan), row.get("ranks", [(0, 0, 0)] * len(members(plan)))):
                stats = "".join(f", {stat} {RANK_NAMES[rank]}" for stat, rank in
                                zip(("Top Speed", "Acceleration", "Turning"), ranks)) if progressive else ""
                lines.append(f"  {names[n]}: {CLASSES[classes[n]]} class" + (f", starts on{stats[1:]}" if stats else ""))
    if openers(plan):
        lines.append("Racing from the start: " + ", ".join(names[n] for n in openers(plan)))
    return lines
