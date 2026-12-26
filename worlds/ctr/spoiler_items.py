"""Spoiler Items: reward previews held back behind two items (issue #459).

WHAT IT IS. With `spoiler_items` on, native hides two presentations until the
slot receives the item that restores it:

  * `Warp Pad Preview` (35010204): the floating reward previews above warp
    pads. Created once whenever the option is on.
  * `AP Box Colours` (35010205): the scouted-item colours of AP item boxes.
    Created once only when the seed has coloured AP boxes, that is
    `box_locations` and `color_boxes_by_item` are both on. A seed with no
    coloured boxes has no box colour to find (design answer 3, option A,
    2026-10-13).

Both are `useful` and gate presentation only. No location, pad, race, box or
goal rule reads either item, so they change no reachability and Universal
Tracker's logic graph is the same with or without them.

SUPPLY. Like Tizi Helper and Turbo Grant they add no location, so each copy
spends one slot that would otherwise hold filler. The content plan budgets them
as `item_packs` ledger rows: a tight seed sheds filler and the surface items
first, and refuses with a message naming them when they still do not fit (the
design forbids silently omitting an enabled reveal item).

WIRE. `ctr_options.spoiler_items` is emitted on content plans (schema 18). Native
reads it: absent means off. The reveal state itself comes from ReceivedItems,
rebuilt on every connect.

SEPARATE REVEAL SETTINGS. `reveal_pad_rewards` and `reveal_box_colors` say for
pads and boxes on their own whether they show `always`, `after_unlock` (the item
above) or `never`. `reveal` folds the older options in. A combination those can
say is written as before; the others carry the plan's `reveal` record.

PICKUPS. `reveal_pickups` says the same for crates, Wumpa Fruit and CTR letters
that are checks, with its own item `AP Pickup Colours` (35010267). No older option
touches it. The plan's `reveal_pickups` holds it unless it is `never` or the seed
has no such check.

OFF IS GENERATION-NEUTRAL: with the options at their defaults this creates nothing
and takes no random draw.
"""
from Options import OptionError

#: The reveal items, minted in minted_items_030 (frozen names and codes).
WARP_PAD_PREVIEW_ITEM = "Warp Pad Preview"
WARP_PAD_PREVIEW_CODE = 35010204
AP_BOX_COLOURS_ITEM = "AP Box Colours"
AP_BOX_COLOURS_CODE = 35010205
AP_PICKUP_COLOURS_ITEM = "AP Pickup Colours"
AP_PICKUP_COLOURS_CODE = 35010267

ITEM_CODES = {WARP_PAD_PREVIEW_ITEM: WARP_PAD_PREVIEW_CODE,
              AP_BOX_COLOURS_ITEM: AP_BOX_COLOURS_CODE,
              AP_PICKUP_COLOURS_ITEM: AP_PICKUP_COLOURS_CODE}


#: The plan's `reveal` record and the feature it declares.
KEY = "reveal"
FEATURE = "reveal_v1"
ALWAYS, AFTER_UNLOCK, NEVER = VALUES = ("always", "after_unlock", "never")


#: The plan key of `reveal_pickups` and the feature it declares.
PICKUPS_KEY = "reveal_pickups"
PICKUPS_FEATURE = "reveal_pickups_v1"
PICKUP_KINDS = ("weapon_crate", "wumpa_crate", "wumpa_fruit", "letter")


def reveal(options):
    """(pads, boxes): when warp pads show their prizes and AP boxes their
    colours. An old option beside a new one left at `always` counts alone; two
    that contradict each other are refused. Without box checks boxes are `never`."""
    pads, boxes = options.reveal_pad_rewards.current_key, options.reveal_box_colors.current_key
    if options.spoiler_items.value:
        for name, value in (("reveal_pad_rewards", pads), ("reveal_box_colors", boxes)):
            if value == NEVER:
                raise OptionError(f"CTR: spoiler_items: true and {name}: never contradict each other. "
                                  "Set spoiler_items to false, or change " + name + ".")
        pads, boxes = AFTER_UNLOCK, AFTER_UNLOCK if boxes == ALWAYS else boxes
    if not options.color_boxes_by_item.value:
        if options.reveal_box_colors.current_key == AFTER_UNLOCK:
            raise OptionError("CTR: color_boxes_by_item: false and reveal_box_colors: after_unlock contradict "
                              "each other. Set color_boxes_by_item to true, or change reveal_box_colors.")
        boxes = NEVER
    return pads, boxes if options.box_locations.value else NEVER


def record(options):
    """The plan's `reveal` record, or None when `spoiler_items` and
    `color_boxes_by_item` can say the same."""
    pads, boxes = reveal(options)
    own = pads == NEVER or bool(options.box_locations.value) and boxes != NEVER and boxes != pads
    return dict(pads=pads, boxes=boxes) if own else None
