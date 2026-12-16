"""Exercise the packaged CLI under isolated Python with the native runpy launch shape."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_solo_runtime import build_client, env, SOLO


LAUNCH = """
import runpy, sys
sys.argv = sys.argv[1:]
main = runpy.run_path(sys.argv[0])["main"]
scope = main.__globals__
def forbidden(*args, **kwargs):
    raise AssertionError("preview tried to write or generate")
for key in ("prepare_yaml", "dump_yaml", "install_room", "_run_generation", "clear_tmp"):
    scope[key] = forbidden
original = scope["apply_tracks"]
def apply_visible_tracks(*args, **kwargs):
    doc = original(*args, **kwargs)
    if "override_in_adapter" in doc:
        doc["Crash Team Racing"]["cup_count"] = 19
    return doc
scope["apply_tracks"] = apply_visible_tracks
sys.exit(main())
"""


class TestSoloPadPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.client = Path(cls.temp.name) / "client"
        shutil.copytree(build_client(), cls.client)
        cls.runtime = cls.client / "solo-runtime"
        shutil.copyfile(Path(SOLO) / "pad_preview.py", cls.runtime / "pad_preview.py")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.solo = self.work / "solo"
        self.sentinel = self.solo / "ap-home/worlds/preserve-me"
        self.sentinel.parent.mkdir(parents=True)
        self.sentinel.write_text("unchanged", encoding="utf-8")

    def preview(self, *args, exit_code=0):
        command = [sys.executable, "-I", "-B", "-c", LAUNCH, str(self.runtime / "ctr_solo.py"),
                   "--solo", str(self.solo), "preview-pads", *map(str, args)]
        proc = subprocess.run(command, cwd=self.work, capture_output=True, text=True, timeout=180, env=env())
        self.assertEqual(proc.returncode, exit_code, proc.stderr + proc.stdout)
        result = json.loads(proc.stdout.splitlines()[-1])
        self.assertEqual(self.sentinel.read_text(encoding="utf-8"), "unchanged")
        self.assertEqual([p for p in self.solo.rglob("*") if p.is_file()], [self.sentinel])
        self.assertFalse(list((self.solo / "tmp").iterdir()))
        if exit_code:
            return result
        self.assertEqual(result["event"], "result")
        return result["players"]

    def write(self, name, data):
        path = self.work / name
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    @staticmethod
    def doc(name, **options):
        return dict(name=name, game="Crash Team Racing", **{"Crash Team Racing": options})

    def test_preset_settings_and_track_guarantee(self):
        settings = self.write("settings.json", ["cup_count=27"])
        players = self.preview("--yaml", self.runtime / "presets/quick.yaml", "--preset", "quick",
                               "--set", "cup_count=12", "--set-file", settings, "--seed", 82,
                               "--name", "AppieCTR", "--track", "cortex-vortex",
                               "--guarantee", "cortex-vortex", "--tracks-page")
        self.assertEqual(len(players), 1)
        p = players[0]
        self.assertEqual(p["guaranteed_tracks"]["cortex_vortex"], 1)
        self.assertEqual(p["allocated"], {"cups": 23, "crystals": 3})
        self.assertTrue(p["weighted"])

    def test_players_file_keeps_order_and_adapter_effects(self):
        doc = self.doc("First", custom_tracks=["baby-t-park"], required_entries=["baby-t-park"])
        one = self.write("one.yaml", dict(doc, override_in_adapter=True))
        two = self.write("two.yaml", self.doc("Second", cup_count=4, required_entries=["Rocky Road"]))
        rows = [dict(yaml=str(one), name="AppieCTR"), dict(yaml=str(two), name="AppieCTR2")]
        a, b = self.preview("--players-file", self.write("picks.json", rows))
        self.assertEqual(a["allocated"]["cups"], 19)
        self.assertEqual(a["guaranteed_tracks"]["custom"], 1)
        self.assertEqual(b["guaranteed_arenas"], 1)
        self.assertEqual(b["remaining_track_slots"], 19)

    def test_unresolved_players_and_concrete_weights(self):
        docs = [self.doc("One", cup_count="random-high"),
                self.doc("Two", cup_count={"5": 50, "6": 50}),
                self.doc("Three", crystal_challenge_count=[1, 5]),
                self.doc("Four", cup_count={"6": 50, "2": 0}, starting_character="random")]
        self.write("group.yaml", "\n---\n".join(map(json.dumps, docs)))
        players = self.preview("--yaml", "group.yaml")
        for player in players[:3]:
            self.assertFalse(player["ok"])
            self.assertNotIn("allocated", player)
            self.assertEqual(player["capacity"], 27)
        self.assertEqual(players[3]["allocated"]["cups"], 6)

    def test_links_and_triggers_are_not_rolled(self):
        docs = [dict(self.doc("One"), linked_options=[{"percentage": 30}]),
                dict(self.doc("Two"), triggers=[{"percentage": 100}]),
                self.doc("Three", triggers=[{"percentage": 100}])]
        path = self.write("links.yaml", "\n---\n".join(map(json.dumps, docs)))
        players = self.preview("--yaml", path)
        for p, field in zip(players, ("linked_options", "triggers", "triggers")):
            self.assertFalse(p["ok"])
            self.assertIn(field, p["error"])

    def test_bad_picks_keep_generation_refusal(self):
        error = self.preview("--yaml", self.runtime / "presets/quick.yaml",
                             "--guarantee", "cortex-vortex", exit_code=2)
        self.assertEqual(error["kind"], "track")
