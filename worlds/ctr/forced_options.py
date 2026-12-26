"""Option interactions the content plan still resolves (issue #178 convention).

RAISE when a combination has no reading the player would recognise as their
own seed; NOTE it in the slot's one summary (notices.adjusted) when an old
spelling is translated. One generator row 12 deleted the original generator's entries;
the plan owns its own refusals (content_plan.generate). What stays:

- `resolve_death_link_off_when_send_conditions_set`: no one-way DeathLink
  (ruling 2026-09-30).
- `raise_if_starting_as_removed_oxide`: Remove Playable Oxide with Starting
  Character Nitros Oxide (#426).
- `raise_if_combined_items_impossible`: Progressive Characters without the two
  settings it combines.
- `raise_if_slides_without_boost`: Progressive Powerslide `with_boost` without
  Progressive Boost.
- `warn_racer_locked_pads_boolean_normalized`: the Alpha 6 `true` spelling of
  Racer-Locked Warp Pads (ruling 2026-08-29).
"""
from Options import OptionError

from . import boost_tree, characters


def _who(world):
    return f"player {world.player} ({world.multiworld.player_name[world.player]})"


def resolve_death_link_off_when_send_conditions_set(world):
    """No one-way DeathLink (ruling of 2026-09-30): when the resolved
    `death_link_send` bitmask is non-zero while `death_link` is off, the
    effective `death_link` becomes mask_reset (the mildest receive effect), so
    a player who sends deaths also takes them. Receive-only (DeathLink on,
    send nothing) stays allowed.

    Mutates the option's stored value, so the slot_data emit reads the resolved value and needs no second rule.
    Only an explicit `death_link_send` list can trigger it: the default
    (follow_death_link) resolves to 0 while death_link is off. Re-entry is a
    no-op (the condition is false once death_link is on), so a second
    generate_early pass warns nothing. Universal Tracker re-generation
    does not call this; it restores nothing from either key."""
    o = world.options
    if o.death_link.value == 0 \
            and o.death_link_send.send_mask(o.death_link.value) != 0:
        o.death_link.value = o.death_link.option_mask_reset
        from .notices import adjusted
        adjusted(world, "death_link_send_turns_death_link_on",
                 "DeathLink: turned on as mask_reset, because DeathLink Send lists a trigger and a slot that "
                 "sends deaths also takes them.")


def raise_if_starting_as_removed_oxide(world):
    """Remove Playable Oxide (#426) with Starting Character set to Nitros
    Oxide. The option takes Oxide out of the racers you can play, and the other
    option seats you as him: the two ask for opposite things, and there is no
    reading of the seed that honours both. Picking a different starter for the
    player would quietly change a choice they typed by name, so refuse with a
    message that names both options (#178 RAISE convention).

    Only while Character Unlocks is on: with it off the option does nothing,
    so starting as Oxide is an ordinary seed."""
    if not characters.oxide_removed(world):
        return
    if world.options.starting_character.current_key != "nitros_oxide":
        return
    raise OptionError(
        f"CTR: 'remove_playable_oxide' is on for {_who(world)}, but "
        f"'starting_character' is 'nitros_oxide'. Oxide cannot be removed from "
        f"the playable racers and also be the racer you start as. Turn "
        f"remove_playable_oxide off, or pick another starting_character "
        f"(random_starter and random_any never pick Oxide with it on).")


def raise_if_combined_items_impossible(world):
    """A combined item is a racer's unlock item and Progressive Boost items in
    one, so both have to exist."""
    o = world.options
    if o.progressive_characters.value and not (characters.unlocks_enabled(world) and o.progressive_boost.value == 2):
        raise OptionError(
            f"CTR: 'progressive_characters' is on for {_who(world)}. It needs 'character_unlocks' on and "
            f"'progressive_boost' set to per_character. Set both, or turn progressive_characters off.")


def raise_if_slides_without_boost(world):
    """Slide boosts in the Boost line need that line."""
    o = world.options
    if o.progressive_powerslide.value == boost_tree.WITH_BOOST and not o.progressive_boost.value:
        raise OptionError(
            f"CTR: 'progressive_powerslide' is with_boost for {_who(world)}, but 'progressive_boost' is off. Set "
            f"progressive_boost to shared_global or per_character, or choose another progressive_powerslide.")


def warn_racer_locked_pads_boolean_normalized(world):
    """`racer_locked_pads` was a toggle up to and including Alpha 6 and is now
    a maximum lock COUNT. A YAML that still says `true` cannot be read as a
    number without changing what it asked for: `bool` is an `int` subclass, so
    it would land on 1 -- a single lock, where Alpha 6 gave a quarter of the
    eligible pads. The 2026-08-29 ruling forbids that silent reinterpretation,
    so `true` keeps its Alpha 6 meaning and says so in the slot's summary.
    Not a downgrade: nothing is lost, the old spelling is simply translated."""
    if not characters.legacy_boolean_request(world):
        return
    if not characters.unlocks_enabled(world):
        return  # no unlock item exists, so the request is inert and nothing was translated
    from .notices import adjusted
    adjusted(world, "warn_racer_locked_pads_boolean_normalized",
             "Racer-Locked Warp Pads: 'true' is read the Alpha 6 way, as a quarter of the eligible pads "
             "(1 to 6). Write a number instead, where 0 turns racer locks off.")
