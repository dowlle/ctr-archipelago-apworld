"""How a room hands out Boost, slide boosts and Blue Fire: the one reading of
the rules for the item pool, the logic, the room data and the tracker.

Every racer has a Boost level (none, Boost, USF), a number of slide boosts and a
Blue Fire stage. A check asks one racer for a rank: 1 Boost, 2 USF, 3 Blue Fire,
4 Blue Fire from every pad. Each rank also asks for as many slide boosts as the
Boost line would have given by then, at most three (provisional until played).

The room's `capability` record carries four optional members (KEYS), each only
when it differs from a room without these settings: three slide boosts for
everybody with Boost, and Blue Fire from every pad as the last copy of the Boost
line. The client reads them the same way (ap_boost_tree.h).
"""
from functools import lru_cache
from typing import NamedTuple

from . import destinations

FEATURE = "boost_tree_v1"
KEYS = ("max_slides", "slides", "blue_fire", "fire_tree")
DEFAULT_SLIDES, MAX_SLIDES = 3, 5
#: Who gets the copies of a line. Blue Fire is never WITH_BOOST: that is 0 there.
SHARED, PER_RACER, WITH_BOOST = 1, 2, 3
#: `progressive_boost_blue_fire`. All pads keeps the value of the old `true`.
ALL_PADS, SUPER_PADS, STAGES = 1, 2, 3
WIRE_FIRE = {SUPER_PADS: 1, STAGES: 2}
BOOST, USF, FIRE, FIRE_PADS = 1, 2, 3, 4
#: Retail tracks with a super turbo pad, measured from the game's files.
RETAIL_SUPER_PADS = frozenset({"Hot Air Skyway", "Cortex Castle", "N. Gin Labs", "Oxide Station", "Turbo Track"})
destinations.require_all(RETAIL_SUPER_PADS)


class BoostTree(NamedTuple):
    boost: int      # 0 off, 1 shared, 2 per racer
    most: int       # slide boosts in one drift
    slides: int     # 0 all of them with Boost, SHARED, PER_RACER, WITH_BOOST
    fire: int       # 0 off, ALL_PADS, SUPER_PADS, STAGES
    fire_tree: int  # 0 in the Boost line, SHARED, PER_RACER

    @property
    def slide_items(self):
        return self.slides in (SHARED, PER_RACER)

    @property
    def ranked(self):
        """Do checks carry boost ranks at all?"""
        return bool(self.boost) or self.slide_items

    @property
    def per_racer(self):
        return PER_RACER in (self.boost, self.slides, self.fire_tree)

    @property
    def stages(self):
        return 2 if self.fire == STAGES else int(bool(self.fire))

    @property
    def top_rank(self):
        return USF + self.stages if self.ranked else 0

    @property
    def bundled(self):
        """Slide boosts that are a copy of the Boost line of their own."""
        return self.most - 1 if self.slides == WITH_BOOST else 0

    @property
    def line(self):
        """Copies of one Boost line."""
        return USF + self.bundled + (0 if self.fire_tree else self.stages) if self.boost else 0

    def needs(self, rank):
        """The (Boost, slide, Blue Fire) copies one racer needs for a rank. The
        Boost line gives Boost with the first slide, the second slide, USF, the
        other slides, Blue Fire."""
        slides, stage = min(rank, 3, self.most), max(0, rank - USF)
        boost = 0
        if self.boost:
            boost = rank if rank < USF else USF + bool(self.bundled)
            if self.bundled and rank >= USF:
                boost = max(boost, slides + 1)
            if stage and not self.fire_tree:
                boost = USF + self.bundled + stage
        return boost, slides if self.slide_items else 0, stage if self.fire_tree else 0

    @property
    def cost(self):
        """Copies by rank, all lines together."""
        return [sum(self.needs(rank)) for rank in range(FIRE_PADS + 1)]

    def wire(self):
        """This tree's members of the `capability` record."""
        return {key: value for key, value in zip(KEYS, (
            self.most if self.most != DEFAULT_SLIDES else 0, self.slides, WIRE_FIRE.get(self.fire, 0),
            self.fire_tree)) if value}


@lru_cache(maxsize=None)
def _tree(boost, most, slides, fire, fire_tree):
    fire = int(fire) if boost else 0
    return BoostTree(int(boost), most, slides, fire, fire_tree if fire else 0)


def of_options(options):
    def value(name, default=0):
        option = getattr(options, name, None)
        return default if option is None else option.value
    return _tree(value("progressive_boost"), value("max_powerslide_boosts", DEFAULT_SLIDES), value("progressive_powerslide"),
                 value("progressive_boost_blue_fire"), value("blue_fire_tree"))


def option_values(record):
    """{option: value} behind a room's `capability` record."""
    record = record or {}
    fire = {wire: value for value, wire in WIRE_FIRE.items()}.get(record.get("blue_fire"), ALL_PADS)
    return dict(progressive_boost=record.get("boost_mode", 0),
                max_powerslide_boosts=record.get("max_slides", DEFAULT_SLIDES),
                progressive_powerslide=record.get("slides", 0),
                progressive_boost_blue_fire=fire if record.get("boost_blue_fire") else 0,
                blue_fire_tree=record.get("fire_tree", 0))


def of_record(record):
    values = option_values(record)
    return _tree(values["progressive_boost"], values["max_powerslide_boosts"], values["progressive_powerslide"],
                 values["progressive_boost_blue_fire"], values["blue_fire_tree"])


def ranked(record):
    return of_record(record).ranked


def super_pads(track, package):
    """Is this track known to have a super turbo pad? Unstated is not known."""
    if track["origin"] == "retail":
        return track["display_name"] in RETAIL_SUPER_PADS
    return (package or {}).get("capabilities", {}).get("super_turbo_pads") is True


def fire_rank(fire, pads):
    """The rank Blue Fire itself has on a track with or without a known super
    pad; 0 when it cannot be reached there. `fire` is the option's value."""
    if not fire or fire == ALL_PADS or pads:
        return FIRE if fire else 0
    return FIRE_PADS if fire == STAGES else 0


def track_fire(record, track, package):
    return fire_rank(of_record(record).fire, super_pads(track, package))


def cheaper(tree, racers):
    """[(setting, copies fewer)] for a seed whose items do not fit."""
    out = []
    if tree.slides == PER_RACER:
        out += [("progressive_powerslide: shared_global", (racers - 1) * tree.most)]
    if tree.slides:
        lines = racers if PER_RACER in (tree.slides, tree.boost * (tree.slides == WITH_BOOST)) else 1
        copies = tree.bundled if tree.slides == WITH_BOOST else tree.most
        out += [("progressive_powerslide: off", lines * copies)]
        if tree.most > 1:
            out += [("max_powerslide_boosts: 1", lines * (tree.most - 1))]
    if tree.fire_tree == PER_RACER:
        out += [("blue_fire_tree: shared_global", (racers - 1) * tree.stages)]
    if tree.fire:
        lines = racers if PER_RACER in (tree.fire_tree, tree.boost * (not tree.fire_tree)) else 1
        out += [("progressive_boost_blue_fire: off", lines * tree.stages)]
    return [(setting, fewer) for setting, fewer in out if fewer]
