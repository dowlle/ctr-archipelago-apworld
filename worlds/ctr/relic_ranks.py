"""Private Relic trial. Profile 1 retains the original box gate."""
from . import relic_boxes

FEATURE = "relic_ranks_v1"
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
    if relic_boxes.INHERIT in weights[11:14]:
        return False
    return sum(v * max(0, w) for v, w in zip(relic_boxes.VALUES, weights)) <= 0


def bonus(custom, award, difficulty, extreme):
    # No custom edition has matched driving evidence yet.
    return award != "perfect" and (extreme or (difficulty == 0 and award == "platinum")
                                    or (custom and difficulty < 2 and award in ("gold", "platinum")))
