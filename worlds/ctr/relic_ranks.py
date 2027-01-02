"""Version 1 gated times on stats. Version 2 keeps only Perfect's stat gate."""
from . import relic_boxes

FEATURE = "relic_ranks_v1"
TIMED_BOOST_FEATURE = "relic_ranks_v2"
CURRENT = 2


def uses_stats(version, kind):
    return kind == "perfect" or (version == 1 and kind == "relic")


def feature(version):
    return FEATURE if version == 1 else TIMED_BOOST_FEATURE


PROFILES = {"sapphire": 2, "gold": 3, "platinum": 4, "perfect": 5}
MINIMA = {1: (1, 1, 1), 2: (1, 1, 0), 3: (2, 2, 1), 4: (3, 3, 2), 5: (1, 1, 2)}


def profile(check):
    if check["kind"] in ("relic", "perfect"):
        return PROFILES[check["routes"][0]["award"]]
    return 1


def boost(custom, award, difficulty):
    if award == "sapphire":
        return int(custom) + int(difficulty < 2)
    if award == "gold" and not custom and difficulty > 0:
        return 1
    return 2


def adverse(weights):
    fixed = sum(v * w for v, w in zip(relic_boxes.VALUES, weights) if w > 0)
    # The client adds at most 100 weight points from the track's 1s–3s
    # crates. Exclude timed progression only if even the best layout
    # (all crates at the longest inherited freeze) cannot average a gain.
    best = max((v for v in (1, 2, 3) if weights[10 + v] == relic_boxes.INHERIT), default=0)
    return fixed + 100 * best <= 0


def bonus(custom, award, difficulty, extreme):
    # No custom edition has matched driving evidence yet.
    return award != "perfect" and (extreme or (difficulty == 0 and award == "platinum")
                                    or (custom and difficulty < 2 and award in ("gold", "platinum")))
