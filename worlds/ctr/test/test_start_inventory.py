"""Exercise AP's real starting-inventory phases with synthetic YAML."""
import json
import zipfile
import zlib
from collections import Counter

import pytest
import yaml

from Generate import main as roll_room, mystery_argparse
from Main import main as generate_room
from Utils import output_path, restricted_loads
from settings import get_settings
from worlds.v6 import V6World

from .. import ctrAPWorld, content_item_pool, content_plan
from ..content_fixed import GEM_CHECK
from ..win_logic import WinLogicExportError


@pytest.fixture
def generate(tmp_path, monkeypatch):
    players = tmp_path / "players"
    players.mkdir()
    destination = tmp_path / "output"
    monkeypatch.setattr(output_path, "cached_path", str(destination), raising=False)
    monkeypatch.setattr(get_settings().generator, "panic_method", "swap")
    games = [(ctrAPWorld.game, "AppieCTR"), (V6World.game, "AppieCTR2")]
    before = Counter()
    prepare_pool_depletion = content_item_pool.prepare_pool_depletion

    def observe_pool(world):
        before.update(Counter(item.name for item in world.ctr_created_items))
        prepare_pool_depletion(world)

    monkeypatch.setattr(content_item_pool, "prepare_pool_depletion", observe_pool)

    def run(**options):
        ctr_options = dict(
            accessibility="full", shuffle_gems=False, progressive_boost="off",
            character_unlocks=False, wumpa_bundles=False, reserve_top_up=False,
        )
        ctr_options.update(options)
        for player, (game, name) in enumerate(games, 1):
            slot = ctr_options if player == 1 else {"accessibility": "full"}
            (players / f"{player}.yaml").write_text(yaml.safe_dump({"name": name, "game": game, game: slot}))
        args, seed = roll_room(mystery_argparse([
            "--player_files_path", str(players), "--outputpath", str(destination),
            "--weights_file_path", "weights.yaml", "--meta_file_path", "meta.yaml",
            "--multi", "2", "--seed", "7", "--spoiler", "2",
        ]))
        args.race = False
        mw = generate_room(args, seed)
        with zipfile.ZipFile(destination / f"AP_{mw.seed_name}.zip") as archive:
            data = restricted_loads(zlib.decompress(archive.read(f"AP_{mw.seed_name}.archipelago")[1:]))
            spoiler = archive.read(f"AP_{mw.seed_name}_Spoiler.txt").decode()
        return mw, data, spoiler, before.copy()

    return run


def assert_starts(mw, data, expected):
    world = mw.worlds[1]
    names = {code: name for name, code in world.item_name_to_id.items()}
    assert Counter(map(names.__getitem__, data["precollected_items"][1])) == expected
    assert Counter(item.name for item in mw.precollected_items[1]) == expected
    assert mw.can_beat_game() and mw.fulfills_accessibility()
    wire = json.loads(json.dumps(data["slot_data"][1]))
    assert content_plan.validate(wire["content_plan"], restoring=True)
    return wire


def test_from_pool_trap_shortfall_and_fixed_gem_in_mixed_room(generate, caplog):
    mw, data, spoiler, before = generate(
        trap_fill_percentage=1, trap_weights=dict.fromkeys(ctrAPWorld.options_dataclass.type_hints[
            "trap_weights"].default, 0) | {"nitro": 1, "icy_road": 1},
        start_inventory_from_pool={"Nitro Drop": 2, "Red Gem": 1},
    )
    wire = assert_starts(mw, data, {"Nitro Drop": 2, "Red Gem": 1})
    after = Counter(item.name for item in mw.worlds[1].ctr_created_items)
    assert before["Nitro Drop"] == before["Red Gem"] == 1
    assert before - after == {"Nitro Drop": 1, "Red Gem": 1}
    assert after - before == {"Wumpa Fruit": 2}
    assert before.total() == after.total()
    assert len(data["locations"][1]) == wire["content_plan"]["items"]["coded_checks"]
    gem_check = mw.get_location("Red Gem Cup: Gem", 1)
    assert not gem_check.locked and gem_check.item.name != "Red Gem"
    assert mw.get_location("Green Gem Cup: Gem", 1).item.name == "Green Gem"
    assert "don't exist: {'Nitro Drop': 1}" in caplog.text
    requested = mw.worlds[1].ctr_content_original_starts
    assert requested == {"Nitro Drop": 2, "Red Gem": 1}
    assert f"Original from-pool starts: {requested!r}" in spoiler
    assert wire["win_logic"]["start"] == {str(wire_id("Red Gem")): 1}
    assert GEM_CHECK == gem_check.address


def wire_id(name):
    return ctrAPWorld.item_name_to_id[name]


@pytest.mark.parametrize(("extra", "from_pool", "shortage"), [
    ({"Wumpa Fruit": 3}, {}, {}),
    ({}, {"Nitro Drop": 2}, {"Nitro Drop": 2}),
    ({}, {"Trophy": 2}, {}),
    ({}, {"Key": 5}, {"Key": 1}),
    ({"Fake Crash": 1}, {"Progressive Boost": 2}, {"Progressive Boost": 2}),
    ({}, {"Red Gem": 1, "Wumpa Fruit": 1}, {}),
])
def test_start_cases(generate, caplog, extra, from_pool, shortage):
    mw, data, _, before = generate(
        trap_fill_percentage=0, start_inventory=extra, start_inventory_from_pool=from_pool,
    )
    wire = assert_starts(mw, data, Counter(extra) + Counter(from_pool))
    after = Counter(item.name for item in mw.worlds[1].ctr_created_items)
    matches = Counter(from_pool) - Counter(shortage)
    expected_pool = before - matches
    if matches:
        expected_pool["Wumpa Fruit"] += matches.total()
    assert after == expected_pool
    warnings = [message for message in caplog.messages if "tried to remove items" in message]
    assert warnings == ([f"AppieCTR tried to remove items from their pool that don't exist: {shortage}"]
                        if shortage else [])
    for name in set(extra) | set(from_pool):
        code = wire_id(name)
        row = next((row for row in wire["content_plan"]["items"]["rows"] if row["item"] == code), None)
        if row:
            assert row["start_from_pool"] == matches[name]
            assert row["receipt_cap"] == row["base"] + row["extra"] + extra.get(name, 0) + shortage.get(name, 0)


def test_unknown_start_is_rejected_by_ap(generate):
    with pytest.raises(Exception, match="is not a valid item name"):
        generate(start_inventory={"Unknown CTR item": 1})


@pytest.mark.parametrize("count", [512, 513])
def test_distinct_progression_starts_respect_native_limit(generate, count):
    letters = [name for name in ctrAPWorld.item_name_to_id if name.startswith("Letter ")]
    starts = dict.fromkeys(letters[:count - 1], 1) | {"Red Gem": 1}
    if count == 513:
        with pytest.raises(WinLogicExportError, match="AppieCTR: starting inventory has 513.*supports 512"):
            generate(start_inventory=starts)
        return

    mw, data, _, _ = generate(start_inventory=starts)
    wire = assert_starts(mw, data, starts)
    assert len(wire["win_logic"]["start"]) == count
