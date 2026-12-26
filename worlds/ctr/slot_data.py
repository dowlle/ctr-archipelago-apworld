"""slot_data assembly for the CTR world (split out of __init__.py, issue #309).

Every seed is a content plan (one generator). The wire is the plan's
(content_plan.wire), plus the two additive envelope flags and the exported
logic. One generator row 12 deleted the original generator's blocks.
"""

import logging
from typing import Dict

from . import character_looks, wumpa_family


#: The global slot_data schema this apworld emits. Schema 20 is the only one
#: on the 0.4.0 line (fresh 0.4.0 rooms only).
#: Track fill is the `track_fill_v1` required feature, not a schema step.
SLOT_DATA_SCHEMA = 20


def win_logic_block(world) -> Dict[str, object]:
    """The `win_logic` key with a row for every addressed location (A3-37b).

    When another world wrapped a rule, the win-only block of before A3-37b is
    sent instead, and nothing when that one is wrapped too (the SlotLock
    fallback, Contract 7m "Invalid or missing block")."""
    from .win_logic import ForeignRuleError, wire_block
    log = logging.getLogger(__name__)
    try:
        return {"win_logic": wire_block(world)}
    except ForeignRuleError as error:
        log.debug("%s: win_logic sent without non-win rows, pads keep their"
                  " open look for those checks: %s", world.player_name, error)
    try:
        return {"win_logic": wire_block(world, include_hints=False)}
    except ForeignRuleError as error:
        log.debug(
            "%s: win_logic omitted, race-loss DeathLink sends on every loss: %s",
            world.player_name, error)
        return {}


def fill_slot_data(world) -> Dict[str, object]:
    from . import content_plan
    wire = content_plan.wire(world)
    wire["ctr_options"]["reserve_top_up"] = wumpa_family.reserve_top_up_enabled(world)
    # True exactly when a reveal item is in the pool.
    wire["ctr_options"]["spoiler_items"] = bool({"warp_pad_preview", "ap_box_colours"}
                                                & set(world.ctr_content_plan.get("item_packs", ())))
    # Character looks (JL2): present only when the YAML allows a look.
    wire["ctr_options"].update(character_looks.envelope(world))
    wire.update(win_logic_block(world))
    return wire
