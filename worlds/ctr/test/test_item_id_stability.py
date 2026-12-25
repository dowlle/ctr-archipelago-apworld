"""Explicit-code stability guard for item ids (issue #168).

Each entry in data/items.json carries an explicit code, so its ID is stable
regardless of array order. This fixture additionally pins every item ID shipped
in v0.1.5 and catches an accidental code edit or removal.

This test pins the id every item held as of the v0.1.5 release
(fixtures/item_id_stability_v0_1_5.json) and fails if any of those names now
resolve to a different id. It reads the mapping straight off the registered
world class rather than re-reading the JSON, so it covers the actual mapping
published in the datapackage.

The 0.2.0 name freeze (issue #177) added a SECOND fixture,
fixtures/item_id_stability_v0_2_0.json, pinning every item name registered during
the 0.2.0 cycle -- the spine-1 capability names plus the 93 the freeze itself
minted. It is a separate file rather than an extension of the v0.1.5 one so each
fixture keeps saying honestly which release froze the ids it holds; both are read
below. Ids are never edited in place; the one name-level exception is recorded next.

Entries added AFTER the 0.2.0 freeze are covered by neither fixture and are meant
to pass silently. Any release that spends a datapackage bump adds its own fixture
here the same way.

RENAME EXCEPTIONS. #280 (the 0.2.0 trap rework, ruled 2026-08-19) rewrote 16
trap keys in place. The approved 2026-09-02 datapackage unfreeze then rewrote
`Nitro` to `Nitro Drop` in the v0.2.0 fixture. These are the only in-place
fixture edits either file has taken, because the rework renamed those items while 0.2.0 is still
unpublished. Not one id moved, which is the property these fixtures exist to
protect; a fixture keyed on a name that no longer exists would fail on the rename
rather than on an id change and would stop guarding anything. The old-to-new name
maps are pinned in test_trap_rework.py, so each approved rename remains on the
record in code.
"""
import json
import pkgutil
import pathlib
import unittest

from worlds.AutoWorld import AutoWorldRegister
from worlds.ctr.Items import load_item_table

FIXTURE_DIR = pathlib.Path(__file__).parent / "fixtures"
FIXTURE_PATH = FIXTURE_DIR / "item_id_stability_v0_1_5.json"
#: One entry per release that spent a datapackage bump. Append-only.
FIXTURE_PATHS = (
    FIXTURE_PATH,
    FIXTURE_DIR / "item_id_stability_v0_2_0.json",
    # The 0.3.0 id step: five items and the named-block letters.
    FIXTURE_DIR / "item_id_stability_2026_10_15_minting_030.json",
    # The alpha3 data package (ruled 2026-11-06): seven traps.
    FIXTURE_DIR / "item_id_stability_2026_11_06_alpha3.json",
    # Custom racers: one indexed racer and 64 general places, eight names each.
    FIXTURE_DIR / "item_id_stability_2026_12_22_custom_racers.json",
    # Their Rival items.
    FIXTURE_DIR / "item_id_stability_2026_12_23_rivals.json",
)


def _reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key in item id stability fixture: {key!r}")
        result[key] = value
    return result


class TestItemIdStability(unittest.TestCase):
    def test_registered_ids_come_from_explicit_item_codes(self) -> None:
        table = load_item_table()
        explicit = {item["name"]: item["code"] for item in table}
        world_type = AutoWorldRegister.world_types["Crash Team Racing"]

        self.assertEqual(len(explicit), len(table), "CTR item names must be unique")
        self.assertEqual(
            len(set(explicit.values())), len(table),
            "CTR item codes must be unique",
        )
        # Approved September 12 custom letters use a separate sparse block;
        # literal formula intentionally does not import the registry helper.
        custom = {f"Letter {letter} (Custom Track {slot})":
                  35021000 + (slot - 1) * 3 + li
                  for slot in range(1, 133)
                  for li, letter in enumerate(("C", "T", "R"))}
        self.assertEqual(len(custom), 396)
        self.assertFalse(set(custom).intersection(explicit))
        self.assertFalse(set(custom.values()).intersection(explicit.values()))
        # The 2026-09-13 Cortex Vortex pad-track letters: approved codes right
        # after the positional table, kept out of it (closed 0..199 range).
        vortex = {"Letter C (Cortex Vortex)": 35010200,
                  "Letter T (Cortex Vortex)": 35010201,
                  "Letter R (Cortex Vortex)": 35010202}
        self.assertFalse(set(vortex.values()).intersection(explicit.values()))
        self.assertFalse(set(vortex.values()).intersection(custom.values()))
        # The 0.3.0 id step: five items after the Cortex Vortex letters, also
        # outside the positional table, and three letters per named block.
        minted = {"Reserve Top-Up": 35010203, "Warp Pad Preview": 35010204,
                  "AP Box Colours": 35010205, "Clocked Out": 35010206,
                  "Reverse Camera": 35010207}
        # The alpha3 data package (ruled 2026-11-06): seven traps.
        minted.update({"Always Jumping": 35010208, "No Drifting": 35010209,
                       "Rival Surge": 35010210, "Mud Season": 35010211,
                       "Limp Mode": 35010212, "Stuck Steering": 35010213,
                       "Wumpa Leak": 35010214})
        # The first character look (JL2, 2026-11-24).
        minted.update({"Joe Mama": 35010215})
        minted.update({"Progressive Time Crates": 35010216})
        # The combined racer items of the 16 originals, in roster order.
        minted.update({f"Progressive {racer}": 35010217 + slot for slot, racer in enumerate((
            "Crash Bandicoot", "Coco Bandicoot", "Polar", "Pura", "Neo Cortex", "N. Tropy", "Ripper Roo", "Papu Papu",
            "Komodo Joe", "Pinstripe", "Dingodile", "Tiny Tiger", "N. Gin", "Fake Crash", "Nitros Oxide", "Penta Penguin"))})
        # Slide boosts and Blue Fire: a shared item, then one per original.
        for name, code in (("Progressive Powerslide", 35010233), ("Progressive Blue Fire", 35010250)):
            minted.update({name: code, **{f"{name} ({racer.removeprefix('Progressive ')})": code + 1 + number - 35010217
                                          for racer, number in list(minted.items()) if 35010217 <= number <= 35010232}})
        minted["AP Pickup Colours"] = 35010267
        minted.update({"Classic GTA": 35010268, "Wrong Kart Game": 35010269, "Tilt Panic": 35010270})
        minted.update({f"Skin: Custom Skin {n + 1}": 35195000 + n for n in range(64)})
        named_doc = json.loads(pkgutil.get_data(
            "worlds.ctr", "data/named_tracks.json").decode("utf-8"))
        named = {f"Letter {letter} ({row['ap_name']})": 35100000 + 5 * row["block_index"] + li
                 for row in named_doc["tracks"]
                 for li, letter in enumerate(("C", "T", "R"))}
        self.assertEqual(len(named), 89 * 3)
        origin_letters = {f"Letter {letter} ({row['ap_name']})": 38500000 + 36 * row["block_index"] + glyph
                          for row in named_doc["tracks"] for letter, glyph in (("K", 10), ("N", 13))}
        self.assertEqual(len(origin_letters), 89 * 2)
        # Custom racers: 16 codes per block from 35150000, nine of them named.
        racers = {pattern.format(name): 35150000 + 16 * block + offset
                  for block, name in ((0, "Emperor Velo XVII"),
                                      *((2500 + n, f"Custom Racer {n + 1}") for n in range(64)))
                  for offset, pattern in enumerate((
                      "{}", "Progressive {}", "Progressive Boost ({})", "Progressive Powerslide ({})",
                      "Progressive Blue Fire ({})", "Progressive Top Speed ({})", "Progressive Acceleration ({})",
                      "Progressive Turning ({})", "Rival: {}"))}
        self.assertEqual(len(racers), 65 * 9)
        self.assertEqual(world_type.item_name_to_id,
                         {**explicit, **custom, **vortex, **minted, **named, **origin_letters, **racers})

    def test_existing_items_keep_their_frozen_id(self) -> None:
        frozen: dict = {}
        for path in FIXTURE_PATHS:
            batch = json.loads(
                path.read_text(encoding="utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
            )
            overlap = set(batch) & set(frozen)
            self.assertEqual(
                overlap, set(),
                f"{path.name} re-pins name(s) an earlier fixture already owns: "
                f"{sorted(overlap)[:5]}. Each fixture owns its own release's "
                "names; ids are never edited in place (names moved once, per the "
                "RENAME EXCEPTION above).",
            )
            frozen.update(batch)
        world_type = AutoWorldRegister.world_types["Crash Team Racing"]
        current = world_type.item_name_to_id

        for name, frozen_id in frozen.items():
            with self.subTest(item=name):
                self.assertIn(
                    name, current,
                    f"{name!r} is gone from data/items.json. If it was "
                    "genuinely retired, its explicit id must stay reserved.",
                )
                self.assertEqual(
                    current[name], frozen_id,
                    f"{name!r} moved from id {frozen_id} to {current[name]}. "
                    "Item ids are explicit codes in data/items.json, so this "
                    "means an existing code changed. If this "
                    "move is genuinely intentional (a frozen manifest sign-off "
                    "that deliberately renumbers), update this fixture in the "
                    "same commit and say so in the PR description.",
                )
