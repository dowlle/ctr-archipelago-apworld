"""Custom Chaos from an Expanded-style folder library through a filled room."""
from pathlib import Path
import copy
import hashlib
import json
import tempfile
import unittest

from ..tools.solo import ctr_solo as solo
from .test_custom_packages import UNKNOWN
from .test_custom_racers import room


class CustomChaos(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.paths = solo.Paths(Path(__file__).resolve().parents[1] / "solo", self.root / "solo",
                                self.root / "ctr.apworld", self.root / "core")
        self.paths.ensure()
        self.paths.track_folders = True
        self.assets = self.root / "assets"
        self.preset = str(Path(self.paths.presets) / "custom_chaos.yaml")

    def add(self, n, revision="1.0", trophy=True, letters=False, split=False):
        # Pin the fixture bytes through the real loose-folder scanner.
        key = f"fixture-{n}"
        row = copy.deepcopy(UNKNOWN)
        row.update(id=f"package/{key}/{revision}", content_id=key, revision=revision,
                   uuid=f"0f0e0d0c-0b0a-4908-8706-{n:012d}", display_name=f"Fixture {n}")
        row["capabilities"].update(arcade=trophy, ctr_tokens=letters)
        folder = self.assets / "tracks" / f"{key}-{revision}"
        folder.mkdir(parents=True)
        if split:
            row.update(relic_files=copy.deepcopy(row["files"]), relic_revision="2.1")
        for pin in row["files"]:
            payload = (row["id"] + pin["role"]).encode() * 200
            (folder / ("race." + pin["role"])).write_bytes(payload)
            pin.update(sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload))
        (Path(self.paths.tracks) / f"{key}-{revision}.json").write_text(json.dumps(row))
        return row["id"]

    def listing(self):
        return solo.list_tracks(self.paths, str(self.assets), self.preset)

    def options(self, picks=None, guaranteed=()):
        return dict(assets=str(self.assets), picked=picks or [], guaranteed=list(guaranteed), page=picks is not None)

    def prepare(self, picks=None, guaranteed=(), settings=()):
        return solo._prepare_document(self.paths, solo.read_player_yaml(self.preset), self.preset,
                                      "Test", list(settings), False, self.options(picks, guaranteed))[solo.GAME]

    def test_requirements_before_generation(self):
        self.assertEqual(self.listing()["custom_chaos"], {"minimum": 3, "available": 0})
        with self.assertRaisesRegex(solo.SoloError, "3 custom Trophy tracks.*0 available"):
            self.prepare()
        first = self.add(1)
        self.add(1, "1.1")
        second = self.add(2)
        unsupported = self.add(3, trophy=False)
        self.add(4)
        (self.assets / "tracks/fixture-4-1.0/.ctr-disabled").touch()
        self.add(5)
        (self.assets / "tracks/fixture-5-1.0/race.lev").unlink()
        page = self.listing()
        self.assertEqual(page["custom_chaos"], {"minimum": 3, "available": 2})
        self.assertEqual(len(page["tracks"]), 4)
        self.assertEqual(sum(r["start"] for r in page["tracks"]), 2)
        row = next(r for r in page["tracks"] if r["id"] == unsupported)
        self.assertFalse(row["seed_usable"])
        self.assertIn("AI paths", row["mode_reason"])
        with self.assertRaisesRegex(solo.SoloError, "2 available"):
            self.prepare()
        with self.assertRaisesRegex(solo.SoloError, "AI paths"):
            self.prepare([first, second, unsupported])

    def test_fill_with_and_without_optional_racers(self):
        for n in range(3):
            self.add(n)
        for racer in (False, True):
            section = self.prepare(settings=['custom_racers=["velo"]'] if racer else [])
            self.assertEqual(len(section["custom_tracks"]), 3)
            for seed in range(4):
                world = room(section, seed=seed)
                self.assertTrue(world.can_beat_game())
                plan = world.worlds[1].fill_slot_data()["content_plan"]
                self.assertEqual(len(plan["checks"]), 18)
                self.assertEqual({track["origin"] for track in plan["tracks"]}, {"custom"})
                self.assertEqual(bool(plan.get("custom_racers")), racer)

    def test_mixed_players_keep_tracks_for_their_own_source(self):
        a, b, c, d = [self.add(i) for i in range(4)]
        quick = str(Path(self.paths.presets, "quick.yaml"))
        trophy = str(Path(self.paths.presets, "trophy_hunt.yaml"))
        imported = str(self.root / "imported.yaml")
        solo.dump_yaml({"game": solo.GAME, "name": "Source", solo.GAME: self.prepare([a, b, c], [c])}, imported)
        path = self.root / "players.json"

        def prepare(sources, tracks, owner=None):
            picks = [{"name": f"Racer{i}", "yaml": source} for i, source in enumerate(sources)]
            if owner is not None:
                for pick in picks:
                    pick["use_track_picks"] = pick["yaml"] == owner
            path.write_text(json.dumps(picks))
            args = self.paths, None, None, [], False, tracks, str(path)
            with solo.prepared_players(*args, preview=True) as (preview, _, _):
                with solo.prepared_players(*args) as (docs, tmp, names):
                    self.assertEqual(preview, docs)
                    self.assertEqual(solo._load_yaml_documents(tmp), docs)
                    self.assertEqual(names, [p["name"] for p in picks])
                    return [doc[solo.GAME] for doc in docs]

        for first, choices in ((quick, []), (trophy, [solo.CORTEX_ID])):
            primary, chaos = prepare([first, self.preset], self.options(choices))
            self.assertEqual(len(chaos["custom_tracks"]), 4)
            self.assertEqual(chaos["cortex_vortex_track"], "off")
            self.assertFalse(primary.get("custom_tracks"))
        _, second, saved = prepare([quick, trophy, imported], self.options([]))
        self.assertEqual(second["cortex_vortex_track"], "in_pool")
        self.assertEqual([x["id"] for x in saved["custom_tracks"]], [a, b, c])
        self.assertEqual(saved["required_entries"], ["fixture-2"])
        for sources in ([self.preset, trophy], [trophy, self.preset]):
            docs = prepare(sources, self.options([a, b, d], [d]), self.preset)
            chaos = docs[sources.index(self.preset)]
            self.assertEqual([x["id"] for x in chaos["custom_tracks"]], [a, b, d])
            self.assertEqual(chaos["required_entries"], ["fixture-3"])
            self.assertEqual(docs[sources.index(trophy)]["cortex_vortex_track"], "in_pool")
            self.assertFalse(docs[sources.index(trophy)].get("custom_tracks"))
        with self.assertRaisesRegex(solo.SoloError, "3 custom Trophy tracks"):
            prepare([quick, self.preset], self.options([]), self.preset)

    def test_picks_preview_export_and_saved_yaml(self):
        a = self.add(1, letters=True)
        b = self.add(2, split=True)
        c = self.add(3)
        d = self.add(4)
        self.assertEqual(len(self.prepare()["custom_tracks"]), 4)
        for picks in ([], [a, b]):
            with self.assertRaisesRegex(solo.SoloError, "3 custom Trophy tracks"):
                self.prepare(picks)
        args = (self.paths, self.preset, "Test", [], False, self.options([a, b, d], [d]), None)
        with solo.prepared_players(*args, preview=True) as (preview, _, _):
            self.assertEqual(preview[0][solo.GAME]["required_entries"], ["fixture-4"])
        with solo.prepared_players(*args) as (docs, tmp, _):
            self.assertEqual(docs, preview)
            exported = solo.read_player_yaml(tmp)
            self.assertEqual(exported, docs[0])
            self.assertEqual([x["id"] for x in exported[solo.GAME]["custom_tracks"]], [a, b, d])
            self.assertNotIn("relic_files", exported[solo.GAME]["custom_tracks"][1])
            self.assertTrue(room(exported[solo.GAME]).can_beat_game())
        saved = self.root / "custom_chaos.yaml"
        solo.dump_yaml(exported, str(saved))
        self.assertNotIn("custom_chaos", solo.list_tracks(self.paths, str(self.assets), str(saved)))
        self.assertEqual(solo._prepare_document(self.paths, exported, str(saved), None, [], False, self.options()),
                         exported)
        (self.assets / "tracks/fixture-3-1.0/race.vrm").unlink()
        with self.assertRaisesRegex(solo.SoloError, "unavailable"):
            self.prepare([a, b, c])
