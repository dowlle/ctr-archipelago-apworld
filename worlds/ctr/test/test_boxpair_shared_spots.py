"""A check routed through two physical LEVs uses only common authored spots."""
import copy

import pytest

from .. import box_spots, content_item_boxes


RACE = "a" * 64
RELIC = "b" * 64
OTHER = "c" * 64
TRACK = {"id": "custom/nina-s-nightmare/1", "origin": "custom", "named_block": 90}


def package(relic=RELIC):
    return {"content_id": "nina-s-nightmare", "files": [{"role": "lev", "sha256": RACE}],
            "relic_files": [{"role": "lev", "sha256": relic}]}


def catalog(monkeypatch):
    entry = copy.deepcopy(box_spots.CUSTOM_FILES["nina-s-nightmare"])
    entry["doc"]["track"]["lev_sha256"] = [RACE, RELIC]
    for spot in entry["doc"]["spots"]:
        spot.pop("lev_sha256", None)
    entry["doc"]["spots"][3]["lev_sha256"] = [RACE]
    monkeypatch.setitem(box_spots.CUSTOM_FILES, "nina-s-nightmare", entry)
    return entry


def test_shared_pick_filters_the_relic_exclusion_and_keeps_race_only(monkeypatch):
    catalog(monkeypatch)
    race = box_spots.spot_set(TRACK, package(), 2, 731, 1, count=50)
    shared = box_spots.spot_set(TRACK, package(), 2, 731, 1, count=50, shared_relic=True)
    assert 4 in race["picked"]
    assert 4 not in shared["picked"]
    assert shared["pool"] == race["pool"] - 1
    assert shared["picked"] == sorted(shared["picked"])
    box_spots.check_spot_set(TRACK, package(), 2, shared, count=50, shared_relic=True)
    with pytest.raises(box_spots.SpotFileError):
        box_spots.check_spot_set(TRACK, package(), 2, race, count=50, shared_relic=True)
    # A saved room's old pick still validates against its original race file.
    box_spots.check_spot_set(TRACK, package(), 2, race, count=50)


def test_unreviewed_relic_pin_has_no_shared_authored_checks(monkeypatch):
    catalog(monkeypatch)
    shared = box_spots.spot_set(TRACK, package(OTHER), 2, 731, 1, shared_relic=True)
    assert shared["pool"] == 0 and shared["picked"] == []
    assert box_spots.spot_set(TRACK, package(OTHER), 2, 731, 1)["pool"] > 0


def test_single_build_pick_stays_stable(monkeypatch):
    catalog(monkeypatch)
    direct = {"content_id": "nina-s-nightmare", "files": [{"role": "lev", "sha256": RACE}]}
    assert box_spots.spot_set(TRACK, direct, 2, 731, 1) == box_spots.spot_set(
        TRACK, direct, 2, 731, 1, shared_relic=True)


def test_disjoint_revisions_create_no_shared_checks_but_race_only_keeps_them(monkeypatch):
    entry = catalog(monkeypatch)
    for spot in entry["doc"]["spots"]:
        spot["lev_sha256"] = [RACE] if spot["number"] % 2 else [RELIC]
    # The physical builds have supported spots, but no common numbered spot.
    shared = box_spots.spot_set(TRACK, package(), 2, 731, 1, shared_relic=True)
    assert shared["pool"] == 0 and shared["picked"] == []
    assert box_spots.spot_set(TRACK, package(), 2, 731, 1)["pool"] > 0
    tracks = [dict(TRACK, package_id="pair", modes=["trophy"])]
    record = {"shortcut_knowledge": 2}
    content_item_boxes.add_spot_sets(record, tracks, {"pair": package()}, 731, 1)
    assert record["spot_sets"][0]["pool"] > 0


def test_pin_specific_rule_must_admit_both_and_uses_stricter_rank(monkeypatch):
    entry = catalog(monkeypatch)
    spot = entry["doc"]["spots"][0]
    spot["rule_of"] = "weapon_crate:1"
    monkeypatch.setattr(box_spots, "rule_rank", lambda s, p, blue, difficulty:
                        None if box_spots.lev_pin(p) == RELIC else 1)
    assert 1 not in box_spots.shared_eligible(entry, 2, True, 2, package())
    monkeypatch.setattr(box_spots, "rule_rank", lambda s, p, blue, difficulty:
                        2 if box_spots.lev_pin(p) == RELIC else 1)
    assert 1 in box_spots.shared_eligible(entry, 2, True, 2, package())
    track = dict(TRACK, modes=["trophy", "relic"])
    record = {"spot_sets": [dict(track_id=TRACK["id"], picked=[1], pool=1,
                                 file_sha256=entry["sha256"], lev_sha256=RACE)]}
    capability = {"boost_mode": 1, "boost_blue_fire": True, "logic_difficulty": 2}
    assert content_item_boxes.box_terms(track, 1, capability, package(), record)[0] == 2
