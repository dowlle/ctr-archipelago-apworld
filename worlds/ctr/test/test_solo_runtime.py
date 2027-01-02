"""Solo runtime wrapper (#89): worlds/ctr/tools/solo/ctr_solo.py.

Builds a client-shaped folder the way the release does (trimmed core from this
checkout, packed ctr.apworld, the solo files) and runs the wrapper as a child
process, like the native client does.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
WORLD = os.path.dirname(HERE)
SOLO = os.path.join(WORLD, "tools", "solo")
PRESETS = os.path.join(WORLD, "solo", "presets")
REPO = os.path.dirname(os.path.dirname(WORLD))
GAME = "Crash Team Racing"

sys.path.insert(0, SOLO)
import trim_core  # noqa: E402
import ctr_solo  # noqa: E402

MANIFEST_FIXTURE = os.path.join(HERE, "fixtures", "package-manifests.json")


def manifest_cases():
    with open(MANIFEST_FIXTURE, encoding="utf-8") as handle:
        fixture = json.load(handle)
    for case in fixture["cases"]:
        manifest = json.loads(json.dumps(fixture["base"]))
        for pointer, value in case.get("set", {}).items():
            current = manifest
            parts = pointer.strip("/").split("/")
            for part in parts[:-1]:
                current = current[int(part)] if isinstance(current, list) else current[part]
            current[int(parts[-1]) if isinstance(current, list) else parts[-1]] = value
        for pointer in case.get("erase", []):
            manifest.pop(pointer.strip("/"))
        manifest["files"].sort(key=lambda entry: (entry["role"], entry["path"]))
        blob = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        yield case, manifest, blob, hashlib.sha256(blob).hexdigest()

_CLIENT: str | None = None


def build_client() -> str:
    """One client folder per test process: <tmp>/client/{ctr.apworld, solo-runtime/}."""
    global _CLIENT
    if _CLIENT:
        return _CLIENT
    root = tempfile.mkdtemp(prefix="ctr-solo-test-")
    client = os.path.join(root, "client")
    runtime = os.path.join(client, "solo-runtime")
    os.makedirs(runtime)
    trim_core.copy(REPO, os.path.join(runtime, "archipelago"))
    for name in ("ctr_solo.py", "options-overlay.json"):
        shutil.copyfile(os.path.join(SOLO, name), os.path.join(runtime, name))
    # This entrypoint exists only in the test fixture, never in ctr.apworld or
    # a release runtime. Production has no command-line port-range bypass.
    with open(os.path.join(runtime, "test_entry.py"), "w", encoding="utf-8") as handle:
        handle.write("import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\n"
                     "import ctr_solo\nsys.exit(ctr_solo.main(allow_test_ports=True))\n")
    shutil.copytree(PRESETS, os.path.join(runtime, "presets"))
    subprocess.run([sys.executable, os.path.join(WORLD, "tools", "build_apworld.py"),
                    os.path.join(client, "ctr.apworld")], check=True, stdout=subprocess.DEVNULL)
    _CLIENT = client
    return client


def env(home: str | None = None) -> dict:
    result = dict(os.environ)
    result["PYTHONDONTWRITEBYTECODE"] = "1"
    result.pop("SKIP_REQUIREMENTS_UPDATE", None)  # exercise the bundled updater bypass
    result.pop("PYTHONPATH", None)
    if home:
        result["HOME"] = home
        result["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
        result["XDG_CACHE_HOME"] = os.path.join(home, ".cache")
    return result


def run(client: str, *args, solo: str | None = None, home: str | None = None, prelude: str | None = None,
        timeout: int = 180) -> tuple[list[dict], int]:
    script = os.path.join(client, "solo-runtime", "test_entry.py")
    base = ["--solo", solo] if solo else []
    # Isolated mode ignores PYTHONDONTWRITEBYTECODE. Prevent the test entry's
    # first import of ctr_solo from writing into the client directory.
    if prelude:
        cmd = [sys.executable, "-I", "-B", "-c",
               prelude + "\nimport runpy, sys\nsys.argv = sys.argv[1:]\n"
               "sys.path.insert(0, __import__('os').path.dirname(sys.argv[0]))\n"
               "runpy.run_path(sys.argv[0], run_name='__main__')", script, *base, *args]
    else:
        cmd = [sys.executable, "-I", "-B", script, *base, *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env(home))
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return events, proc.returncode


def last(events: list[dict]) -> dict:
    assert events, "no protocol output"
    return events[-1]


def free_ports(count: int) -> int:
    """First of `count` consecutive ports that nothing listens on right now."""
    import random
    # Each xdist worker draws from its own band, so two workers never race
    # for the same range between this probe and the child's bind.
    worker = os.environ.get("PYTEST_XDIST_WORKER", "gw0")
    band = int(worker[2:]) if worker[2:].isdigit() else 0
    low = 40000 + (band % 10) * 2000
    for _ in range(200):
        base = random.randint(low, low + 1990)
        socks = []
        try:
            for port in range(base, base + count):
                sock = socket.socket()
                socks.append(sock)
                sock.bind(("127.0.0.1", port))
            return base
        except OSError:
            continue
        finally:
            for sock in socks:
                sock.close()
    raise RuntimeError("no free port range")


def write_yaml(folder: str, name: str, text: str) -> str:
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


class SoloTestCase(unittest.TestCase):
    def setUp(self):
        self.client = build_client()
        self.work = tempfile.mkdtemp(prefix="solo-case-")
        self.solo = os.path.join(self.work, "solo")
        self.home = os.path.join(self.work, "home")
        os.makedirs(self.home)

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def call(self, *args, **kwargs):
        return run(self.client, *args, solo=self.solo, home=self.home, **kwargs)

    def preset(self, name: str) -> str:
        return os.path.join(self.client, "solo-runtime", "presets", name)


class TestPoolPreview(SoloTestCase):
    def test_preview_counts_match_generation_without_creating_a_room(self):
        source = write_yaml(self.work, "one.yaml",
                            "name: One\ngame: Crash Team Racing\nCrash Team Racing:\n  item_box_count: 0\n")
        args = ("--yaml", source, "--seed", "421224", "--set", "item_box_count=3")
        events, code = self.call("preview-pool", *args)
        self.assertEqual(code, 0, events)
        row, = last(events)["players"]
        self.assertTrue(row["ok"], row)
        self.assertGreater(row["items"], 0)
        self.assertGreaterEqual(row["locations"], row["items"] + row["reserved"])
        self.assertFalse(os.path.isdir(os.path.join(self.solo, "rooms")) and
                         os.listdir(os.path.join(self.solo, "rooms")))
        events, code = self.call("generate", *args)
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["locations_total"], row["locations"])

    def test_overflow_is_per_player(self):
        header = "game: Crash Team Racing\nCrash Team Racing:\n  item_box_count: 0\n"
        source = write_yaml(self.work, "two.yaml",
                            "name: One\n" + header + "  progressive_stats: per_character\n"
                            "  podium_rungs: []\n---\nname: Two\n" + header)
        events, code = self.call("preview-pool", "--yaml", source, "--seed", "421224")
        self.assertEqual(code, 0, events)
        over, fits = last(events)["players"]
        self.assertTrue(over["ok"] and fits["ok"], events)
        self.assertGreater(over["items"] + over["reserved"], over["locations"])
        self.assertLess(fits["items"] + fits["reserved"], fits["locations"])

    def test_invalid_team_has_no_made_up_counts(self):
        source = write_yaml(self.work, "impossible.yaml",
                            "name: One\ngame: Crash Team Racing\nCrash Team Racing:\n"
                            "  team_mode: random_team\n  team_size: 32\n")
        events, code = self.call("preview-pool", "--yaml", source, "--seed", "421224")
        self.assertEqual(code, 0, events)
        row, = last(events)["players"]
        self.assertFalse(row["ok"], row)
        self.assertIn("team", row["error"].lower())
        self.assertNotIn("items", row)


class TestBootstrap(SoloTestCase):
    def test_bootstrap_keeps_dependency_updates_disabled(self):
        runtime = os.path.join(self.client, "solo-runtime")
        code = '''
import sys
sys.path.insert(0, sys.argv[1])
import ctr_solo
assert ctr_solo.main(["--solo", sys.argv[2], "describe"]) == 0
import ModuleUpdate
from unittest.mock import patch
ModuleUpdate.requirements_files.add("must-not-install.txt")
ModuleUpdate.requirements_files.update(["also-must-not-install.txt"])
assert ModuleUpdate._skip_update and ModuleUpdate.update_ran
with patch.object(ModuleUpdate, "install_pkg_resources", side_effect=AssertionError("updater ran")):
    ModuleUpdate.update()
'''
        result = subprocess.run([sys.executable, "-I", "-c", code, runtime, self.solo],
                                capture_output=True, text=True, timeout=120, env=env(self.home))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_test_port_override_still_validates_bounds(self):
        for ports in ((1023, 40000), (40001, 40000), (40000, 65536)):
            with self.assertRaises(ctr_solo.SoloError):
                ctr_solo.check_ports(ports, allow_test_ports=True)
        self.assertEqual(ctr_solo.check_ports((40000, 40002), allow_test_ports=True), (40000, 40002))


class TestTrimCore(unittest.TestCase):
    def test_core_has_no_other_worlds(self):
        files = trim_core.plan(REPO)
        worlds = {f.split(os.sep)[1] for f in files if f.startswith("worlds" + os.sep) and f.count(os.sep) > 1}
        self.assertEqual(worlds, {"generic"})
        for needed in ("Generate.py", "Main.py", "MultiServer.py", "Utils.py", "LICENSE",
                       os.path.join("worlds", "__init__.py")):
            self.assertIn(needed, files)
        self.assertNotIn("kvui.py", files)


class TestDescribe(SoloTestCase):
    def test_describe_matches_world_options_and_overlay(self):
        from worlds.ctr.Options import ctrAPOptions
        events, code = self.call("describe")
        self.assertEqual(code, 0, events)
        result = last(events)
        self.assertEqual(result["event"], "result")
        names = [o["name"] for o in result["options"]]
        hidden = {"character_looks", "track_fill", "placed_track_letters"}
        self.assertFalse(hidden & set(names))
        self.assertEqual(set(names), set(ctrAPOptions.type_hints) - hidden)
        overlay = result["overlay"]
        overlay_names = [n for g in overlay["groups"] for n in g["options"]]
        self.assertFalse(set(overlay_names) - set(names), "overlay names an option the world does not have")
        self.assertGreaterEqual(len(overlay_names), 12)
        for rule in overlay["rules"]:
            self.assertIn(rule["option"], names)
        rules = {r["option"]: r for r in overlay["rules"]}
        self.assertEqual(rules["relic_box_preset"]["warn_when"], {"value": "custom"})
        self.assertIn("YAML", rules["relic_box_preset"]["reason"])
        self.assertEqual(rules["relic_box_cycle_behavior"]["visible_when"], {"relic_box_cycling": [True]})
        self.assertEqual([p["id"] for p in result["presets"]],
                         ["quick", "standard", "full_adventure", "relic_mix", "cupsanity",
                          "custom_chaos", "trophy_hunt", "chaos_adventure"])
        self.assertEqual(result["presets"][5]["category"], "Special")
        # Solo forces DeathLink off (SOLO_FORCED), so the options screen has no
        # DeathLink row (ruling of 2026-11-02).
        self.assertNotIn("death_link", overlay_names)
        self.assertNotIn("death_link", [r["option"] for r in overlay["rules"]])
        self.assertEqual(set(result["values"]), set(overlay_names))

    def test_every_world_option_is_on_the_screen_or_left_out_with_a_reason(self):
        """Alpha2: Play Solo offers every option that can be a row. A new world
        option in the Solo schema must be placed in a group or named in
        left_out with its reason."""
        from worlds.ctr.Options import ctrAPOptions
        events, code = self.call("describe")
        self.assertEqual(code, 0, events)
        result = last(events)
        overlay = result["overlay"]
        shown = [n for g in overlay["groups"] for n in g["options"]]
        left_out = overlay["left_out"]
        self.assertEqual(len(shown), len(set(shown)), "an option sits in two groups")
        self.assertFalse(set(shown) & set(left_out), "an option is both shown and left out")
        hidden = {"character_looks", "track_fill", "placed_track_letters"}
        self.assertFalse(hidden & (set(shown) | set(left_out)))
        self.assertEqual(set(shown) | set(left_out), set(ctrAPOptions.type_hints) - hidden,
                         "place every new option in a group or give it a left_out reason")
        for name, reason in left_out.items():
            self.assertTrue(reason.strip(), name)
        facts = {o["name"]: o for o in result["options"]}
        checklists = overlay["checklists"]
        for name in shown:
            if name in checklists:
                self.assertEqual(facts[name]["kind"], "set", name)
            elif "weight_rows" in facts[name]:
                # A dict is a row as one number row per key (A3-22, trap weights).
                self.assertEqual(facts[name]["kind"], "dict", name)
            else:
                self.assertIn(facts[name]["kind"], ("toggle", "choice", "text_choice", "range", "named_range"), name)
        # A set is a row only as a checklist (A2-41), a dict only with weight
        # rows (A3-22); lists and other dictionaries never are.
        for name, entry in facts.items():
            if entry["kind"] in ("set", "list", "dict", "counter", "text", "other") \
                    and name not in checklists and "weight_rows" not in entry:
                self.assertIn(name, left_out, name)
        rule_options = [r["option"] for r in overlay["rules"]]
        self.assertEqual(len(rule_options), len(set(rule_options)), "one rule per option")
        for rule in overlay["rules"]:
            if "label" in rule:
                self.assertLessEqual(len(rule["label"]), 30, "a row name must fit the screen")
            elif rule["option"] in shown:
                self.assertLessEqual(len(facts[rule["option"]]["display_name"]), 30,
                                     "add a short label rule: the row name must fit the screen")
            if "step" in rule:
                self.assertIn(facts[rule["option"]]["kind"], ("range", "named_range"), rule)
                self.assertGreaterEqual(rule["step"], 1)

    def test_every_value_the_screen_can_pick_is_accepted_by_the_option(self):
        from worlds.ctr.Options import ctrAPOptions
        events, code = self.call("describe")
        self.assertEqual(code, 0, events)
        result = last(events)
        hints = ctrAPOptions.type_hints
        steps = {r["option"]: r["step"] for r in result["overlay"]["rules"] if "step" in r}
        facts = {o["name"]: o for o in result["options"]}
        for group in result["overlay"]["groups"]:
            for name in group["options"]:
                entry = facts[name]
                if entry["kind"] == "toggle":
                    values = [True, False]
                elif entry["kind"] in ("choice", "text_choice"):
                    values = [c["name"] for c in entry["choices"]]
                elif entry["kind"] == "set":
                    # Every row alone, none and all, in checklist order.
                    keys = [row[0] for row in result["overlay"]["checklists"][name]]
                    sample = keys if name not in ("start_hints", "start_location_hints") else keys[::max(1, len(keys) // 10)]
                    for value in [[key] for key in sample] + [[], keys]:
                        with self.subTest(option=name, value=value):
                            doc = ctr_solo.apply_overrides({GAME: {}}, None, [name + "=" + json.dumps(value)])
                            self.assertEqual(ctr_solo._canonical(hints[name], doc[GAME][name], keys, name), value)
                    continue
                elif entry["kind"] == "dict":
                    # Every weight row at its ends and at the default (A3-22).
                    keys = [row["key"] for row in entry["weight_rows"]]
                    table = {key: entry["default"][key] for key in keys}
                    for key in keys:
                        for weight in {0, 1, entry["weight_max"], table[key]}:
                            value = dict(table, **{key: weight})
                            with self.subTest(option=name, key=key, weight=weight):
                                self.assertEqual(ctr_solo._canonical(hints[name], value), value)
                                hints[name](value).verify_keys()
                    continue
                else:
                    step = steps.get(name, 1)
                    values = sorted({entry["range_start"], entry["range_end"], entry["default"]} |
                                    set(range(entry["range_start"], entry["range_end"] + 1, step)))
                for value in values:
                    with self.subTest(option=name, value=value):
                        self.assertEqual(ctr_solo._canonical(hints[name], value), value)

    def test_a_standard_seed_takes_options_from_every_group(self):
        events, code = self.call(
            "validate", "--yaml", self.preset("standard.yaml"),
            "--set", "progressive_boost=\"shared_global\"", "--set", "progressive_boost_blue_fire=true",
            "--set", "goal_wumpa=50", "--set", "wumpa_shop_prices=25", "--set", "accessibility=\"minimal\"",
            "--set", "relic_box_preset=\"risky\"", "--set", "relic_box_cycling=true",
            "--set", "relic_box_cycle_behavior=\"simultaneous_shared\"",
            "--set", "cup_tracks=\"off\"", "--set", "boss_cups=1", "--set", "spoiler_items=true",
            "--set", "reserve_top_up=false", "--set", "wumpa_check=\"global\"")
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["event"], "result", events)

    def test_describe_reports_preset_values(self):
        events, code = self.call("describe", "--yaml", self.preset("quick.yaml"))
        self.assertEqual(code, 0, events)
        values = last(events)["values"]
        self.assertEqual(values["warppad_unlock_requirements"], "vanilla")
        self.assertEqual(values["two_stage_density"], "off")
        self.assertEqual(values["racer_locked_pads"], 0)
        self.assertIs(values["shuffle_keys"], True)


CHECKLIST_SETS = ("crystal_arenas", "boss_track_pool", "boss_character_pool", "boss_weapon_pool",
                  "oxide_weapon_pool", "podium_rungs")


#: Boss Garages off, as the option allows it (no Oxide goal, a gem goal).
NO_GARAGES = ["boss_garages=false", "oxide_goal=\"disabled\"", "bosses_required_goal=0", "gems_required_goal=1"]


def guard_refuses(guard: dict, values: dict) -> bool:
    """The overlay guard rule as native evaluates it (AP_SoloGuardActive)."""
    for other, allowed in guard.get("when", {}).items():
        if values[other] not in allowed:
            return False
    entries = values[guard["option"]] if isinstance(values[guard["option"]], list) else []
    if "has" in guard and guard["has"] not in entries:
        return False
    if "at_most_count_of" in guard:
        return values[guard["option"]] > len(values[guard["at_most_count_of"]])
    if "at_least" in guard and len(entries) < guard["at_least"]:
        return True
    return any(key not in entries for key in guard.get("needs_all", []))


class TestChecklists(SoloTestCase):
    """A2-41: the set options are checklists on the options screen, and the
    guards refuse on screen exactly what generation refuses."""

    def describe(self, *args):
        events, code = self.call("describe", *args)
        self.assertEqual(code, 0, events)
        return last(events)

    def test_checklist_rows_are_the_option_keys_in_docstring_order(self):
        from worlds.ctr.Options import ctrAPOptions
        from worlds.ctr import boss_encounters, boss_track_shuffle, destinations
        result = self.describe()
        overlay = result["overlay"]
        facts = {o["name"]: o for o in result["options"]}
        shown = {n: g["id"] for g in overlay["groups"] for n in g["options"]}
        checklists = overlay["checklists"]
        self.assertEqual(set(checklists), set(CHECKLIST_SETS) | {"start_hints", "start_location_hints", "relic_time_checks"})
        groups = {"crystal_arenas": "cups", "podium_rungs": "checks", "relic_time_checks": "checks"}
        for name, rows in checklists.items():
            if name in ("start_hints", "start_location_hints"):
                continue  # registry-backed names have separate coverage below
            with self.subTest(option=name):
                self.assertEqual(shown.get(name), groups.get(name, "bosses"))
                keys = [row[0] for row in rows]
                self.assertEqual(len(keys), len(set(keys)))
                for row in rows:
                    self.assertIn(len(row), (1, 2), row)
                    self.assertLessEqual(len(row[-1]), 18, "a checklist row must fit beside its mark")
                option = ctrAPOptions.type_hints[name]
                if name == "relic_time_checks":
                    self.assertEqual(keys, ["sapphire", "gold", "platinum"])
                    self.assertEqual(set(keys), set(option.default))
                elif option.valid_keys:
                    self.assertEqual(set(keys), set(option.valid_keys))
                self.assertLessEqual(set(facts[name]["default"]), set(keys))
                self.assertLessEqual(len(facts[name]["display_name"]), 30)
        # Rows follow the docstring where it lists the keys, else the source tables.
        for name in ("crystal_arenas", "podium_rungs"):
            doc = ctrAPOptions.type_hints[name].__doc__
            spots = [doc.index(row[0]) for row in checklists[name]]
            self.assertEqual(spots, sorted(spots), name)
        self.assertEqual([r[0] for r in checklists["boss_character_pool"]],
                         list(boss_encounters.OPPONENT_NAMES) + [boss_encounters.OXIDE_NAME])
        self.assertEqual([r[0] for r in checklists["boss_weapon_pool"]], list(boss_encounters.GARAGE_FAMILIES))
        self.assertEqual([r[0] for r in checklists["oxide_weapon_pool"]], list(boss_encounters.FAMILIES))
        # No valid_keys: the boss venues and Cortex Vortex (a custom track is
        # kept from a YAML, not offered as a row).
        self.assertEqual({r[0] for r in checklists["boss_track_pool"]},
                         set(boss_track_shuffle.VENUES) | {destinations.CORTEX_VORTEX})

    def test_guards_name_real_options_and_values(self):
        result = self.describe()
        overlay = result["overlay"]
        facts = {o["name"]: o for o in result["options"]}
        shown = {n for g in overlay["groups"] for n in g["options"]}
        for guard in overlay["guards"]:
            with self.subTest(guard=guard):
                self.assertIn(guard["option"], shown)
                self.assertTrue(guard["reason"].strip())
                self.assertLessEqual(len(guard["reason"]), 56, "the reason must fit the two help lines")
                for other, allowed in guard.get("when", {}).items():
                    self.assertIn(other, shown)
                    fact = facts[other]
                    legal = [True, False] if fact["kind"] == "toggle" else [c["name"] for c in fact["choices"]]
                    self.assertLessEqual(set(allowed), set(legal), other)
                keys = {r[0] for r in overlay["checklists"].get(guard["option"], [])}
                if "at_most_count_of" in guard:
                    self.assertIn(facts[guard["option"]]["kind"], ("range", "named_range"))
                    self.assertIn(guard["at_most_count_of"], overlay["checklists"])
                else:
                    self.assertTrue(keys)
                    self.assertLessEqual(set(guard.get("needs_all", [])) | ({guard["has"]} if "has" in guard else set()),
                                         keys)

    def check_guard_cases(self, cases):
        """Each case: the --set list and whether generation accepts it. The
        guard verdict must agree with the generator on both sides of the line."""
        overlay = self.describe()["overlay"]
        base = self.describe("--yaml", self.preset("standard.yaml"))["values"]
        for settings, accepted in cases:
            with self.subTest(settings=settings):
                values = dict(base)
                for item in settings:
                    key, _, raw = item.partition("=")
                    values[key] = json.loads(raw)
                refused_on_screen = any(guard_refuses(g, values) for g in overlay["guards"])
                self.assertEqual(not refused_on_screen, accepted, "guard verdict")
                args = ["validate", "--yaml", self.preset("standard.yaml")]
                for item in settings:
                    args += ["--set", item]
                events, code = self.call(*args)
                self.assertEqual(code == 0, accepted, events[-3:])
                if not accepted:
                    self.assertEqual(last(events)["kind"], "option", last(events))

    def test_crystal_count_above_the_arenas_is_no_guard_and_generates(self):
        four = json.dumps(["Rocky Road", "Rampage Ruins", "Skull Rock", "Nitro Court"])
        self.check_guard_cases([
            # A count above the arenas listed scales down (A4-83b), so no guard refuses it.
            (["crystal_challenge_count=5", "crystal_arenas=" + four], True),
            (["crystal_challenge_count=4", "crystal_arenas=" + four], True),
            (["crystal_challenge_count=1", "crystal_arenas=[]"], True),
            (["crystal_challenge_count=0", "crystal_arenas=[]"], True),
        ])

    def test_boss_racer_pool_guards_match_generation(self):
        three = ["Crash Bandicoot", "Coco Bandicoot", "Polar"]
        self.check_guard_cases([
            (["boss_opponent_shuffle=true", "boss_character_pool=" + json.dumps(three)], False),
            (["boss_opponent_shuffle=true", "boss_character_pool=" + json.dumps(three + ["Pura"])], True),
            (["boss_opponent_shuffle=true", "oxide_goal=\"any_percent\"",
              "boss_character_pool=" + json.dumps(three + ["Nitros Oxide"])], False),
            (["boss_opponent_shuffle=true", "oxide_goal=\"any_percent\"",
              "boss_character_pool=" + json.dumps(three + ["Pura", "Nitros Oxide"])], True),
            (["boss_opponent_shuffle=true", "oxide_goal=\"disabled\"", "bosses_required_goal=2",
              "boss_character_pool=" + json.dumps(three + ["Nitros Oxide"])], True),
            (["boss_opponent_shuffle=false", "boss_character_pool=[]"], True),
            # Boss Garages off: no boss is drawn, so any pool generates.
            (NO_GARAGES + ["boss_opponent_shuffle=true", "boss_character_pool=[\"Crash Bandicoot\"]"], True),
        ])

    def test_boss_weapon_pool_guards_match_generation(self):
        self.check_guard_cases([
            (["boss_kit_shuffle=true", "boss_attack_assignment=\"mixed_loadouts\"", "boss_weapon_pool=[\"tnt\"]"],
             False),
            (["boss_kit_shuffle=true", "boss_attack_assignment=\"mixed_loadouts\"",
              "boss_weapon_pool=[\"tnt\", \"mask\"]"], True),
            (["boss_kit_shuffle=true", "boss_attack_assignment=\"signature_profiles\"",
              "boss_weapon_pool=[\"tnt\", \"potion\", \"missile\", \"mask\"]"], False),
            (["boss_kit_shuffle=true", "boss_attack_assignment=\"signature_profiles\"",
              "boss_weapon_pool=[\"tnt\", \"potion\", \"bomb\"]"], True),
            (["boss_kit_shuffle=false", "boss_weapon_pool=[]"], True),
            (NO_GARAGES + ["boss_kit_shuffle=true", "boss_weapon_pool=[\"tnt\"]"], True),
            (NO_GARAGES + ["boss_kit_shuffle=true", "boss_attack_assignment=\"signature_profiles\"",
                           "boss_weapon_pool=[\"mask\"]"], True),
        ])

    def test_oxide_weapon_pool_guard_matches_generation(self):
        self.check_guard_cases([
            (["oxide_goal=\"any_percent\"", "oxide_attack_profile=\"all_compatible\"", "oxide_weapon_pool=[]"], False),
            (["oxide_goal=\"any_percent\"", "oxide_attack_profile=\"all_compatible\"",
              "oxide_weapon_pool=[\"super_engine\"]"], True),
            (["oxide_attack_profile=\"retail\"", "oxide_weapon_pool=[]"], True),
        ])

    def test_pools_without_a_screen_guard_are_refused_by_name(self):
        """No screen guard for Boss Track Pool or for the racer pool with
        character_home_track: what fits depends on the custom tracks picked
        after the options screen and on which garages draw a boss cup. The
        world refuses them with an option error naming the option, so the
        screen opens that row."""
        overlay = self.describe()["overlay"]
        base = self.describe("--yaml", self.preset("standard.yaml"))["values"]
        cases = [
            (["boss_track_shuffle=true", "boss_track_pool=[\"Crash Cove\"]"], "boss_track_pool"),
            (["boss_track_shuffle=true", "boss_opponent_shuffle=true", "boss_track_assignment=\"character_home_track\"",
              "boss_track_pool=" + json.dumps(["Crash Cove", "Tiger Temple", "Coco Park", "Mystery Caves", "Polar Pass"]),
              "boss_character_pool=" + json.dumps(["Ripper Roo", "Papu Papu", "Komodo Joe", "Pinstripe"])],
             "boss_character_pool"),
        ]
        for settings, option in cases:
            with self.subTest(option=option):
                values = dict(base)
                for item in settings:
                    key, _, raw = item.partition("=")
                    values[key] = json.loads(raw)
                self.assertFalse(any(guard_refuses(g, values) for g in overlay["guards"]))
                args = ["validate", "--yaml", self.preset("standard.yaml")]
                for item in settings:
                    args += ["--set", item]
                events, code = self.call(*args)
                self.assertNotEqual(code, 0, events[-3:])
                self.assertEqual(last(events)["kind"], "option", last(events))
                self.assertIn(option, last(events)["options"], last(events))

    def test_seven_crystal_challenges_on_seven_arenas_generate_and_round_trip(self):
        import yaml
        from worlds.ctr.Options import ARENA_NAMES
        arenas = [r[0] for r in self.describe()["overlay"]["checklists"]["crystal_arenas"]]
        rungs = ["held_1st", "finish_any"]
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--name", "Solo",
                                 "--stamp-requires", "--preset", "standard",
                                 "--set", "crystal_challenge_count=7", "--set", "crystal_arenas=" + json.dumps(arenas),
                                 "--set", "podium_rungs=" + json.dumps(rungs))
        self.assertEqual(code, 0, events[-3:])
        room = os.path.join(self.solo, "rooms", last(events)["room_id"])
        player = os.path.join(room, "player.yaml")
        with open(player, encoding="utf-8") as handle:
            section = yaml.safe_load(handle)[GAME]
        self.assertEqual(sorted(section["crystal_arenas"]), sorted(ARENA_NAMES))
        self.assertEqual(section["crystal_challenge_count"], 7)
        # The room's YAML shows the same sets on the checklists, in row order.
        values = self.describe("--yaml", player)["values"]
        self.assertEqual(values["crystal_arenas"], arenas)
        self.assertEqual(values["crystal_challenge_count"], 7)
        self.assertEqual(values["podium_rungs"], rungs)

    def test_a_yaml_set_shows_on_the_checklist_and_keeps_entries_without_a_row(self):
        path = write_yaml(self.work, "lists.yaml", f"""name: Lists
game: {GAME}
{GAME}:
  crystal_arenas: [Lab Basement, Rocky Road]
  boss_track_pool: [Crash Cove, custom/some-track]
  podium_rungs: []
  boss_weapon_pool:
    tnt: 1
    potion: 0
""")
        result = self.describe("--yaml", path)
        values = result["values"]
        self.assertEqual(values["crystal_arenas"], ["Rocky Road", "Lab Basement"])
        self.assertEqual(values["boss_track_pool"], ["Crash Cove", "custom/some-track"])
        self.assertEqual(values["podium_rungs"], [])
        # OptionSet has no weighting: a mapping is an iterable of literal keys.
        self.assertEqual(values["boss_weapon_pool"], ["tnt", "potion"])
        self.assertNotIn("boss_weapon_pool", result["unresolved"])


class TestTrapWeights(SoloTestCase):
    """A3-22: one number row per trap for trap_weights in Items and Traps,
    from the world's own trap registry, starting at the preset's or the
    imported YAML's weights."""

    def describe(self, *args):
        events, code = self.call("describe", *args)
        self.assertEqual(code, 0, events)
        return last(events)

    def test_one_row_per_registered_trap(self):
        from worlds.ctr import traps
        result = self.describe()
        facts = {o["name"]: o for o in result["options"]}
        entry = facts["trap_weights"]
        self.assertEqual(entry["kind"], "dict")
        self.assertEqual([row["key"] for row in entry["weight_rows"]], list(traps.TRAP_WEIGHT_KEYS))
        self.assertEqual([row["label"] for row in entry["weight_rows"]],
                         [trap.name for trap in traps.TRAP_REGISTRY])
        self.assertEqual(entry["weight_max"], traps.MAX_TRAP_WEIGHT)
        self.assertEqual(entry["default"], traps.DEFAULT_TRAP_WEIGHTS)
        groups = {g["id"]: g for g in result["overlay"]["groups"]}
        items = groups["items"]["options"]
        self.assertEqual(items[items.index("trap_weights") - 1], "trap_fill_percentage")
        self.assertNotIn("trap_weights", result["overlay"]["left_out"])

    def test_defaults_come_from_the_preset(self):
        from worlds.ctr.traps import DEFAULT_TRAP_WEIGHTS
        values = self.describe("--yaml", self.preset("standard.yaml"))["values"]
        self.assertEqual(values["trap_weights"], DEFAULT_TRAP_WEIGHTS)

    def test_an_imported_yaml_starts_at_its_own_weights(self):
        from worlds.ctr.traps import DEFAULT_TRAP_WEIGHTS
        path = write_yaml(self.work, "weights.yaml", f"""name: Weights
game: {GAME}
{GAME}:
  trap_weights:
    icy_road: 9
    upside_down: 4
""")
        values = self.describe("--yaml", path)["values"]
        self.assertEqual(values["trap_weights"], dict(DEFAULT_TRAP_WEIGHTS, icy_road=9, upside_down=4))

    def test_a_value_that_is_no_mapping_falls_back_to_the_default(self):
        from worlds.ctr.traps import DEFAULT_TRAP_WEIGHTS
        path = write_yaml(self.work, "weights.yaml", f"""name: Weights
game: {GAME}
{GAME}:
  trap_weights: 7
""")
        values = self.describe("--yaml", path)["values"]
        self.assertEqual(values["trap_weights"], DEFAULT_TRAP_WEIGHTS)

    def test_unusable_weights_show_the_default_instead_of_breaking(self):
        """A date, NaN, a nested mapping or a word cannot be a row: the row
        keeps the default and the JSON stays valid. Generation still refuses
        the value by name."""
        from worlds.ctr.traps import DEFAULT_TRAP_WEIGHTS
        path = write_yaml(self.work, "weights.yaml", f"""name: Weights
game: {GAME}
{GAME}:
  trap_weights:
    icy_road: 2020-01-01
    low_gravity: .nan
    flatten:
      nested: 1
    forced_usf: not-a-number
    forced_boost: yes
    warpball_ambush: 1.9
    demo_camera: .inf
    mirror_mode: 9
""")
        values = self.describe("--yaml", path)["values"]
        # Unusable entries fall back per row; a valid sibling keeps its value.
        self.assertEqual(values["trap_weights"], dict(DEFAULT_TRAP_WEIGHTS, mirror_mode=9))

    def test_writing_all_weights_round_trips_to_the_preset_seed(self):
        """The screen writes the whole table when a weight changed (a partial
        table would drop weights a YAML set). With nothing changed the table
        equals the preset's effective weights, so the seed is identical: the
        multidata content matches. (Room bytes are not compared: two plain
        runs of one seed already differ in pickle ordering and zip times.)"""
        from worlds.ctr.traps import DEFAULT_TRAP_WEIGHTS
        standard = self.preset("standard.yaml")
        base_args = ("generate", "--yaml", standard, "--name", "Solo", "--seed", "20261106",
                     "--preset", "standard", "--stamp-requires")
        events, code = self.call(*base_args)
        self.assertEqual(code, 0, events[-3:])
        plain = last(events)["room_id"]
        other = tempfile.mkdtemp(prefix="solo-weights-", dir=self.work)
        events, code = run(self.client, *base_args, "--set", "trap_weights=" + json.dumps(DEFAULT_TRAP_WEIGHTS),
                           solo=os.path.join(other, "solo"), home=self.home)
        self.assertEqual(code, 0, events[-3:])
        written = last(events)["room_id"]

        def multidata(room_id, solo):
            folder = os.path.join(solo, "rooms", room_id)
            room_zip = next(n for n in os.listdir(folder) if n.endswith(".zip"))
            return ctr_solo.read_multidata(os.path.join(folder, room_zip))

        self.assertEqual(multidata(plain, self.solo), multidata(written, os.path.join(other, "solo")))

    def test_a_changed_weight_lands_in_the_room_and_describes_back(self):
        import yaml
        from worlds.ctr.traps import DEFAULT_TRAP_WEIGHTS
        table = dict(DEFAULT_TRAP_WEIGHTS, flatten=9, upside_down=1)
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--name", "Solo",
                                 "--seed", "20261107", "--preset", "standard", "--stamp-requires",
                                 "--set", "trap_weights=" + json.dumps(table))
        self.assertEqual(code, 0, events[-3:])
        player = os.path.join(self.solo, "rooms", last(events)["room_id"], "player.yaml")
        with open(player, encoding="utf-8") as handle:
            section = yaml.safe_load(handle)[GAME]
        self.assertEqual(section["trap_weights"], table)
        values = self.describe("--yaml", player)["values"]
        self.assertEqual(values["trap_weights"], table)

    def test_all_zero_weights_are_refused_naming_trap_weights(self):
        """No screen guard for the all-zero table: whether the world refuses
        it depends on the plan having filler to trap at all. Generation
        refuses with an option error naming trap_weights, so the screen
        highlights the row."""
        from worlds.ctr.traps import TRAP_WEIGHT_KEYS
        zero = json.dumps({key: 0 for key in TRAP_WEIGHT_KEYS})
        events, code = self.call("validate", "--yaml", self.preset("quick.yaml"),
                                 "--set", "trap_fill_percentage=100", "--set", "trap_weights=" + zero)
        if code == 0:
            self.skipTest("this combination has no filler to turn into traps")
        self.assertEqual(last(events)["kind"], "option", last(events))
        self.assertIn("trap_weights", last(events)["options"], last(events))


class TestRelicCounts(SoloTestCase):
    """Relic Counts edits items. The tier checklist controls checks independently."""

    def describe(self, *args):
        events, code = self.call("describe", *args)
        self.assertEqual(code, 0, events)
        return last(events)

    def test_three_rows_default_18_18_0(self):
        from worlds.ctr import content_item_pool
        result = self.describe()
        entry = {o["name"]: o for o in result["options"]}["item_pool"]
        self.assertEqual(entry["kind"], "dict")
        self.assertEqual([row["key"] for row in entry["weight_rows"]], list(content_item_pool.TIERS))
        self.assertEqual([row["label"] for row in entry["weight_rows"]],
                         ["Sapphire Relics", "Gold Relics", "Platinum Relics"])
        self.assertEqual(entry["weight_max"], 18)
        self.assertEqual(entry["default"], content_item_pool.RELIC_DEFAULTS)
        self.assertIn("Platinum", entry["doc"])
        groups = {g["id"]: g for g in result["overlay"]["groups"]}
        self.assertEqual(groups["items"]["options"][0], "item_pool")
        self.assertNotIn("item_pool", result["overlay"]["left_out"])
        rule = {r["option"]: r for r in result["overlay"]["rules"]}["item_pool"]
        self.assertEqual(rule["label"], "Relic Counts")
        self.assertNotIn("item_pool", result["unresolved"])

    def test_every_preset_starts_at_the_defaults_and_is_unchanged(self):
        from worlds.ctr.content_item_pool import RELIC_DEFAULTS
        for name in ("quick.yaml", "standard.yaml", "full_adventure.yaml", "relic_mix.yaml"):
            values = self.describe("--yaml", self.preset(name))["values"]
            self.assertEqual(values["item_pool"], RELIC_DEFAULTS, name)
            with open(self.preset(name), encoding="utf-8") as handle:
                self.assertNotIn("item_pool", handle.read(), "presets keep their values (A4-24 review is open)")

    def test_trophy_hunt_shows_its_own_relic_counts(self):
        """Trophy Hunt asks for 18 Platinum Relics on top of the default pool, so
        its screen starts there, not at the release defaults."""
        values = self.describe("--yaml", self.preset("trophy_hunt.yaml"))["values"]
        self.assertEqual(values["item_pool"], {"sapphire": 18, "gold": 18, "platinum": 18})

    def test_an_imported_yaml_starts_at_its_own_base_relics(self):
        path = write_yaml(self.work, "pool.yaml", f"""name: Pool
game: {GAME}
{GAME}:
  item_pool:
    base:
      trophies: 10
      relics: {{sapphire: 12, platinum: 5}}
    extra:
      relics: {{platinum: 7}}
""")
        values = self.describe("--yaml", path)["values"]
        self.assertEqual(values["item_pool"], {"sapphire": 12, "gold": 18, "platinum": 5})

    def test_unusable_values_fall_back_to_the_defaults(self):
        from worlds.ctr.content_item_pool import RELIC_DEFAULTS
        for text in ("item_pool: just text", "item_pool: [1, 2]", "item_pool: {base: 3}",
                     "item_pool: {base: {relics: [1]}}", "item_pool: {base: {relics: {platinum: 1.9}}}",
                     "item_pool: {base: {relics: {platinum: yes}}}"):
            path = write_yaml(self.work, "pool.yaml", f"name: Pool\ngame: {GAME}\n{GAME}:\n  {text}\n")
            self.assertEqual(self.describe("--yaml", path)["values"]["item_pool"], RELIC_DEFAULTS, text)

    def test_the_screen_table_merges_into_base_relics_and_keeps_the_rest(self):
        doc = {GAME: {"item_pool": {"base": {"trophies": 10, "relics": {"gold": 3}},
                                    "extra": {"relics": {"platinum": 2}}}}}
        out = ctr_solo.apply_overrides(doc, None, ["item_pool=" + json.dumps(
            {"sapphire": 18, "gold": 18, "platinum": 6})])
        self.assertEqual(out[GAME]["item_pool"], {
            "base": {"trophies": 10, "relics": {"sapphire": 18, "gold": 18, "platinum": 6}},
            "extra": {"relics": {"platinum": 2}}})
        self.assertEqual(doc[GAME]["item_pool"]["base"]["relics"], {"gold": 3}, "the input is not changed")
        fresh = ctr_solo.apply_overrides({GAME: {}}, None, ['item_pool={"platinum": 4}'])
        self.assertEqual(fresh[GAME]["item_pool"], {"base": {"relics": {"platinum": 4}}})

    def test_a_full_item_pool_is_written_as_it_is(self):
        full = {"base": {"relics": {"platinum": 2}}, "extra": {"trophies": 4}}
        out = ctr_solo.apply_overrides({GAME: {"item_pool": {"base": {"keys": 4}}}}, None,
                                       ["item_pool=" + json.dumps(full)])
        self.assertEqual(out[GAME]["item_pool"], full)

    def test_a_pool_that_is_no_mapping_is_refused_by_name(self):
        for bad in ({"item_pool": 3}, {"item_pool": {"base": 3}}, {"item_pool": {"base": {"relics": 3}}}):
            with self.assertRaises(ctr_solo.SoloError) as caught:
                ctr_solo.apply_overrides({GAME: bad}, None, ['item_pool={"platinum": 4}'])
            self.assertEqual(caught.exception.kind, "option", bad)

    def test_platinum_checks_and_items_are_independent(self):
        import yaml
        from worlds.ctr import ctrAPWorld

        def platinum_checks(*extra, seed):
            events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--name", "Solo",
                                     "--seed", seed, "--preset", "standard", "--stamp-requires", *extra)
            self.assertEqual(code, 0, events[-3:])
            folder = os.path.join(self.solo, "rooms", last(events)["room_id"])
            room_zip = next(n for n in os.listdir(folder) if n.endswith(".zip"))
            multidata = ctr_solo.read_multidata(os.path.join(folder, room_zip))
            names = [ctrAPWorld.location_id_to_name.get(code, "") for code in multidata["locations"][1]]
            with open(os.path.join(folder, "player.yaml"), encoding="utf-8") as handle:
                section = yaml.safe_load(handle)[GAME]
            return sum("Platinum Time Trial" in n for n in names), section

        none, section = platinum_checks(seed="20261110")
        self.assertEqual(none, 0)
        self.assertNotIn("item_pool", section)
        table = {"sapphire": 18, "gold": 18, "platinum": 6}
        six, section = platinum_checks("--set", "item_pool=" + json.dumps(table), seed="20261111")
        self.assertEqual(six, 0)
        self.assertEqual(section["item_pool"], {"base": {"relics": table}})
        count, section = platinum_checks("--set", 'relic_time_checks=["sapphire","gold","platinum"]', seed="20261112")
        self.assertGreater(count, 0)
        self.assertNotIn("item_pool", section)
        self.assertEqual(section["relic_time_checks"], dict(sapphire=True, gold=True, platinum=True))
        self.assertEqual(self.describe()["values"]["relic_time_checks"], ["sapphire", "gold"])
        self.assertEqual(self.describe("--yaml", self.preset("trophy_hunt.yaml"))["values"]["relic_time_checks"],
                         ["sapphire", "gold", "platinum"])

    def test_the_oxide_value_without_platinum_is_refused_naming_item_pool(self):
        """The Oxide unlock value does not add Platinum Relics by itself: with
        none in the pool, generation refuses and the screen's row opens."""
        events, code = self.call("validate", "--yaml", self.preset("standard.yaml"),
                                 "--set", "oxide_goal=101_percent",
                                 "--set", "oxide_final_challenge_unlock=platinum_relics")
        self.assertNotEqual(code, 0, events[-2:])
        self.assertEqual(last(events)["kind"], "option", last(events))
        self.assertIn("item_pool", last(events)["options"], last(events))


class TestImportedOptions(SoloTestCase):
    def test_hint_rows_come_from_the_loaded_world(self):
        events, code = self.call("describe")
        self.assertEqual(code, 0, events)
        result = last(events)
        cls = ctr_solo.world_class()
        for name, registry in (("start_hints", cls.item_name_to_id),
                               ("start_location_hints", cls.location_name_to_id)):
            self.assertEqual(result["overlay"]["checklists"][name], [[n] for n in sorted(registry)])
            self.assertNotIn(name, result["overlay"]["left_out"])

    def imported_yaml(self):
        return write_yaml(self.work, "imported.yaml", f"""# Preserve this comment too.
name: {{ImportedPlayer: 1}}
game: {GAME}
description: An imported file
future_metadata:
  date: 2026-11-06
  nested: [one, two]
{GAME}:
  death_link: 'off'
  death_link_send: [follow_death_link]
  goal_wumpa: 150
  crystal_challenge_count: {{1: 1}}
  crystal_arenas: [Rocky Road]
  trap_fill_percentage: {{0: 1, 5: 2}}
  start_hints: [Key]
  start_location_hints: [Crash Cove - Trophy]
  priority_locations: []
  future_option: {{nested: [a, b]}}
""")

    def test_imported_values_and_unsupported_data_survive_edits(self):
        import yaml
        path = self.imported_yaml()
        # Use actual registry names, rather than requiring a seed-specific name.
        doc = ctr_solo.read_player_yaml(path)
        location = next(iter(ctr_solo.world_class().location_name_to_id))
        doc[GAME]["start_location_hints"] = [location]
        ctr_solo.dump_yaml(doc, path)
        events, code = self.call("describe", "--yaml", path)
        self.assertEqual(code, 0, events)
        values = last(events)["values"]
        self.assertEqual(values["goal_wumpa"], 150)
        self.assertEqual(values["start_hints"], ["Key"])
        self.assertEqual(values["start_location_hints"], [location])
        self.assertIn("crystal_challenge_count", last(events)["unresolved"])
        self.assertIn("trap_fill_percentage", last(events)["unresolved"])
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        paths.ensure()
        prepared, tmp = ctr_solo.prepare_yaml(paths, path, None,
                                              ["goal_wumpa=200", 'start_hints=["Trophy"]'], False)
        expected = ctr_solo.read_player_yaml(path)
        expected[GAME].update(goal_wumpa=200, start_hints=["Trophy"])
        self.assertEqual(prepared, expected)
        self.assertEqual(ctr_solo.read_player_yaml(tmp), expected)
        self.assertEqual(ctr_solo.read_player_yaml(path), doc)

    def test_untouched_import_is_byte_identical_and_generates_the_same_seed(self):
        path = self.imported_yaml()
        doc = ctr_solo.read_player_yaml(path)
        doc[GAME]["start_location_hints"] = []
        ctr_solo.dump_yaml(doc, path)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("# A comment the options screen must keep.\n")
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        paths.ensure()
        _, prepared = ctr_solo.prepare_yaml(paths, path, None, [], False)
        with open(path, "rb") as original, open(prepared, "rb") as written:
            self.assertEqual(original.read(), written.read())
        # Both sides use the same solo policy. Compare server-visible seed
        # content, not ZIP timestamps or pickle insertion order.
        def generate_and_read(source, folder):
            events, code = run(self.client, "generate", "--yaml", source, "--seed", "2026110618",
                               solo=folder, home=self.home)
            self.assertEqual(code, 0, events[-3:])
            room = os.path.join(folder, "rooms", last(events)["room_id"])
            archive = next(n for n in os.listdir(room) if n.endswith(".zip"))
            return ctr_solo.read_multidata(os.path.join(room, archive))
        self.assertEqual(generate_and_read(path, os.path.join(self.work, "original")),
                         generate_and_read(prepared, os.path.join(self.work, "untouched")))

    def test_large_hint_selection_uses_a_short_file_argument(self):
        cls = ctr_solo.world_class()
        names = sorted(cls.location_name_to_id)[:-1]
        overrides = os.path.join(self.work, "overrides.json")
        with open(overrides, "w", encoding="utf-8") as handle:
            json.dump(["start_location_hints=" + json.dumps(names)], handle)
        self.assertGreater(os.path.getsize(overrides), 131072)
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"),
                                 "--set-file", overrides, "--seed", "2026110619")
        self.assertEqual(code, 0, events[-3:])
        player = os.path.join(self.solo, "rooms", last(events)["room_id"], "player.yaml")
        self.assertEqual(ctr_solo.read_player_yaml(player)[GAME]["start_location_hints"], names)

    def test_list_form_rolls_defer_guards_but_literal_checklists_do_not(self):
        path = self.imported_yaml()
        doc = ctr_solo.read_player_yaml(path)
        doc[GAME]["crystal_challenge_count"] = [1]
        doc[GAME]["start_location_hints"] = []
        ctr_solo.dump_yaml(doc, path)
        events, code = self.call("describe", "--yaml", path)
        self.assertEqual(code, 0, events)
        result = last(events)
        self.assertIn("crystal_challenge_count", result["unresolved"])
        self.assertNotIn("crystal_arenas", result["unresolved"])
        self.assertNotIn("start_hints", result["unresolved"])
        self.assertEqual(result["values"]["crystal_arenas"], ["Rocky Road"])
        events, code = self.call("validate", "--yaml", path)
        self.assertEqual(code, 0, events[-3:])

    def test_registered_random_choices_keep_their_own_values(self):
        import Options
        cls = ctr_solo.world_class()
        for name, option in cls.options_dataclass.type_hints.items():
            if issubclass(option, Options.Choice):
                for key in option.options:
                    if key.startswith("random"):
                        self.assertFalse(ctr_solo._preview_unresolved(name, option, key), (name, key))
        path = write_yaml(self.work, "random-choices.yaml", f"""name: Choices
game: {GAME}
{GAME}:
  cup_tracks: random_repeats
  starting_character: random_any
  warppad_unlock_requirements: random_without_4_keys
  goal_wumpa: random-range-100-200
""")
        events, code = self.call("describe", "--yaml", path)
        self.assertEqual(code, 0, events)
        result = last(events)
        for name, value in (("cup_tracks", "random_repeats"), ("starting_character", "random_any"),
                            ("warppad_unlock_requirements", "random_without_4_keys")):
            self.assertEqual(result["values"][name], value)
            self.assertNotIn(name, result["unresolved"])
        self.assertIn("goal_wumpa", result["unresolved"])
        # Cup Tracks' documented `random` alias is concrete; Choice's generic
        # `random` expression for Starting Character remains unresolved.
        doc = ctr_solo.read_player_yaml(path)
        doc[GAME].update(cup_tracks="random", starting_character="random")
        ctr_solo.dump_yaml(doc, path)
        events, code = self.call("describe", "--yaml", path)
        self.assertEqual(code, 0, events)
        result = last(events)
        self.assertEqual(result["values"]["cup_tracks"], "random_repeats")
        self.assertNotIn("cup_tracks", result["unresolved"])
        self.assertIn("starting_character", result["unresolved"])


class TestPresets(SoloTestCase):
    def test_regeneration_keeps_settings_and_old_save(self):
        from pathlib import Path
        from unittest.mock import patch
        events, code = self.call("generate", "--yaml", self.preset("quick.yaml"), "--name", "AppieCTR",
                                 "--preset", "quick", "--seed", "20261215")
        self.assertEqual(code, 0, events)
        old = last(events)
        room = Path(self.solo, "rooms", old["room_id"])
        save = (room / old["room_file"]).with_suffix(".apsave")
        save.write_bytes(b"untouched")
        snapshot = {p.name: p.read_bytes() for p in room.iterdir()}
        events, code = self.call("regenerate", "--room", old["room_id"])
        self.assertEqual(code, 0, events)
        fresh = last(events)
        self.assertEqual((fresh["slot"], fresh["preset"]), ("AppieCTR", "quick"))
        self.assertNotEqual(fresh["room_id"], old["room_id"])
        self.assertNotEqual(fresh["seed_name"], old["seed_name"])
        new_room = room.parent / fresh["room_id"]
        self.assertEqual((new_room / "player.yaml").read_bytes(), snapshot["player.yaml"])
        self.assertFalse(list(new_room.glob("*.apsave")))
        self.assertEqual(snapshot, {p.name: p.read_bytes() for p in room.iterdir()})
        meta = json.loads(snapshot["room.json"])
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        for change in ({"origin": "imported"}, {"room_world_version": "0.2.4"},
                       {"slots": meta["slots"] * 2}, {"player_yaml_sha256": "bad"}):
            (room / "room.json").write_text(json.dumps({**meta, **change}), encoding="utf-8")
            with patch.object(ctr_solo, "world_version", return_value=meta["world_version"]):
                with self.assertRaises(ctr_solo.SoloError) as failure:
                    ctr_solo.regenerate(paths, old["room_id"], "", "")
                self.assertEqual(failure.exception.kind, "room")
        (room / "room.json").write_bytes(snapshot["room.json"])
        (room / "player.yaml").rename(room / "gone")
        events, code = self.call("regenerate", "--room", old["room_id"])
        self.assertNotEqual(code, 0, events)
        self.assertIn("no saved", last(events)["message"])
        self.assertEqual(len(list(room.parent.iterdir())), 2)
        self.assertEqual(save.read_bytes(), b"untouched")

    def test_every_preset_generates(self):
        with open(os.path.join(PRESETS, "presets.json"), encoding="utf-8") as handle:
            presets = json.load(handle)["presets"]
        for preset in presets:
            with self.subTest(preset=preset["id"]):
                events, code = self.call("generate", "--yaml", self.preset(preset["file"]), "--name", "Solo",
                                         "--stamp-requires", "--preset", preset["id"])
                if preset["id"] == "custom_chaos":
                    # The positive path needs an installed library. See test_custom_chaos_solo.
                    self.assertNotEqual(code, 0)
                    self.assertIn("Custom Chaos", last(events)["message"])
                    continue
                self.assertEqual(code, 0, events)
                result = last(events)
                self.assertEqual(result["event"], "result", result)
                phases = [e["phase"] for e in events if e["event"] == "progress"]
                self.assertEqual(phases[0], "Starting runtime")
                self.assertIn("Writing room", phases)
                room = os.path.join(self.solo, "rooms", result["room_id"])
                with open(os.path.join(room, result["room_file"]), "rb") as handle:
                    digest = hashlib.sha256(handle.read()).hexdigest()
                self.assertEqual(digest[:16], result["room_id"])
                self.assertEqual(result["slot"], "Solo")
                self.assertEqual(result["origin"], "generated")
                self.assertGreater(result["locations_total"], 0)
                self.assertTrue(os.path.isfile(os.path.join(room, "spoiler.txt")))
                import yaml
                with open(os.path.join(room, "player.yaml"), encoding="utf-8") as handle:
                    doc = yaml.safe_load(handle)
                self.assertEqual(doc["requires"]["game"][GAME], result["world_version"])
        with open(self.preset("full_adventure.yaml"), encoding="utf-8") as handle:
            self.assertIn("accessibility: full", handle.read())

    def test_a_bundled_preset_is_always_stamped(self):
        events, code = self.call("generate", "--yaml", self.preset("quick.yaml"), "--preset", "quick")
        self.assertEqual(code, 0, events)
        import yaml
        room = os.path.join(self.solo, "rooms", last(events)["room_id"])
        with open(os.path.join(room, "player.yaml"), encoding="utf-8") as handle:
            self.assertIn("requires", yaml.safe_load(handle))

    def test_overrides_and_option_error_names_the_option(self):
        events, code = self.call("validate", "--yaml", self.preset("standard.yaml"),
                                 "--set", "oxide_goal=none", "--set", "bosses_required_goal=0",
                                 "--set", "gems_required_goal=0")
        result = last(events)
        if code == 0:
            self.skipTest("the world accepts this combination now")
        self.assertEqual(result["event"], "error")
        self.assertEqual(result["kind"], "option")

    def test_unknown_option_refused(self):
        events, code = self.call("validate", "--yaml", self.preset("standard.yaml"), "--set", "no_such=1")
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "option")


class TestCustomTracks(SoloTestCase):
    """The custom-track step (decision 32): installed tracks, picked into a preset."""

    def setUp(self):
        super().setUp()
        self.assets = os.path.join(self.work, "assets")
        self.descriptors = os.path.join(self.solo, "tracks")
        os.makedirs(self.descriptors)

    def install(self, key: str, revision: str, title: str, folder: str | None = None, lev_name: str = "a.LEV",
                write_descriptor: bool = True) -> dict:
        """Made-up LEV and VRM bytes in assets/tracks/<folder>/original and a
        descriptor pinning them. Test data only: the bytes are no track."""
        original = os.path.join(self.assets, "tracks", folder or key, "original")
        os.makedirs(original, exist_ok=True)
        lev, vrm = os.urandom(3000), os.urandom(2000)
        for name, data in ((lev_name.replace("a.", f"a-{revision}."), lev), (f"b-{revision}.vrm", vrm)):
            with open(os.path.join(original, name), "wb") as handle:
                handle.write(data)
        descriptor = dict(
            id=f"package/{key}/{revision}", content_id=key,
            uuid="0f0e0d0c-0b0a-4908-8706-%012x" % int(hashlib.sha256(key.encode()).hexdigest()[:12], 16),
            revision=revision, display_name=title, author="Fixture Author", laps=3,
            capabilities=dict(time_trial=True, arcade=True, relic=True, ctr_tokens=False, wumpa=False),
            relic_targets=dict(sapphire=96000, gold=86400, platinum=76800),
            files=[dict(role="lev", sha256=hashlib.sha256(lev).hexdigest(), bytes=len(lev), format="ctr-lev",
                        format_version=1),
                   dict(role="vrm", sha256=hashlib.sha256(vrm).hexdigest(), bytes=len(vrm), format="ctr-vrm",
                        format_version=1)],
            evidence=[])
        if write_descriptor:
            with open(os.path.join(self.descriptors, f"{key}__{revision}.json"), "w", encoding="utf-8") as handle:
                json.dump(descriptor, handle)
        return descriptor

    def tracks(self) -> list:
        events, code = self.call("tracks", "--assets", self.assets)
        self.assertEqual(code, 0, events)
        return last(events)["tracks"]

    def test_regeneration_checks_original_track_pins(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--assets", self.assets,
                                 "--track", loop["id"], "--name", "AppieCTR", "--seed", "20261215")
        self.assertEqual(code, 0, events)
        args = ("regenerate", "--room", last(events)["room_id"], "--assets", self.assets)
        events, code = self.call(*args)
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["custom_tracks"][0]["files"], loop["files"])
        self.install("fixture-loop", "2.1", "Fixture Loop")
        events, code = self.call(*args)
        self.assertNotEqual(code, 0, events)
        self.assertEqual(last(events)["kind"], "track")

    def test_track_folders_of_a_client_without_packages(self):
        """--track-folders: one folder per track with its files directly inside."""
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        original = os.path.join(self.assets, "tracks", "fixture-loop", "original")
        folder = os.path.join(self.assets, "tracks", "Any Name")
        os.rename(original, folder)
        self.assertEqual(self.tracks(), [])

        def tracks():
            events, code = self.call("--track-folders", "tracks", "--assets", self.assets)
            self.assertEqual(code, 0, events)
            return [t["id"] for t in last(events)["tracks"]]

        self.assertEqual(tracks(), [loop["id"]])
        events, code = self.call("--track-folders", "generate", "--yaml", self.preset("standard.yaml"),
                                 "--assets", self.assets, "--track", loop["id"], "--name", "AppieCTR", "--seed", "20261222")
        self.assertEqual(code, 0, events)
        again = ("--track-folders", "regenerate", "--room", last(events)["room_id"], "--assets", self.assets)
        events, code = self.call(*again)
        self.assertEqual(code, 0, events)
        # A folder the player switched off is not installed.
        open(os.path.join(folder, ".ctr-disabled"), "wb").close()
        self.assertEqual(tracks(), [])
        events, code = self.call(*again)
        self.assertEqual((code, last(events)["kind"]), (2, "track"))
        os.remove(os.path.join(folder, ".ctr-disabled"))
        # Same size, other bytes.
        with open(os.path.join(folder, "b-2.1.vrm"), "r+b") as handle:
            first = handle.read(1)[0]
            handle.seek(0)
            handle.write(bytes([first ^ 0xFF]))
        self.assertEqual(tracks(), [])

    def test_hosted_yaml_names_a_track_the_client_found_on_saphi(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        paths.ensure()
        with self.assertRaisesRegex(ctr_solo.SoloError, "no known public source"):
            ctr_solo.save_room_yaml(paths, self.assets, [loop["id"]], [], "AppieCTR")
        loop["evidence"] = [dict(capability="download", file_hashes=[f["sha256"] for f in loop["files"]],
                                 verifier="projectsaphi", revision=1, level="structural")]
        with open(os.path.join(self.descriptors, "fixture-loop__2.1.json"), "w", encoding="utf-8") as handle:
            json.dump(loop, handle)
        self.assertTrue(ctr_solo.save_room_yaml(paths, self.assets, [loop["id"]], [], "AppieCTR"))

    def test_tizi_madness_is_unavailable_for_new_seeds(self):
        from unittest.mock import patch
        from .. import tizi_madness

        renamed = self.install("training", "1.0", "Shortcut Practice")
        namesake = self.install("namesake", "1.0", "Tizi Madness")
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        with patch.multiple(tizi_madness, LEV_SHA256=renamed["files"][0]["sha256"],
                            VRM_SHA256=renamed["files"][1]["sha256"]):
            self.assertEqual([row["id"] for row in ctr_solo.list_tracks(paths, self.assets)["tracks"]],
                             [namesake["id"]])
            with self.assertRaisesRegex(ctr_solo.SoloError, "no longer available for seeds"):
                ctr_solo.save_room_yaml(paths, self.assets, [renamed["id"]], [], "AppieCTR")
        self.assertTrue(os.path.isfile(os.path.join(self.descriptors, "training__1.0.json")))

    def test_lists_only_tracks_whose_files_are_installed(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        self.install("fixture-hill", "1.0", "Fixture Hill")
        # A descriptor without files, and files that do not match their pins.
        broken = self.install("fixture-gone", "1.0", "Fixture Gone")
        shutil.rmtree(os.path.join(self.assets, "tracks", "fixture-gone"))
        changed = self.install("fixture-changed", "1.0", "Fixture Changed")
        with open(os.path.join(self.assets, "tracks", "fixture-changed", "original", "b-1.0.vrm"), "r+b") as handle:
            # Flip the first byte: writing a fixed byte left the random file
            # unchanged when it already started with that byte (1 in 256).
            first = handle.read(1)[0]
            handle.seek(0)
            handle.write(bytes([first ^ 0xFF]))
        with open(os.path.join(self.descriptors, "junk.json"), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with open(os.path.join(self.descriptors, "foreign.json"), "w", encoding="utf-8") as handle:
            json.dump({"id": "package/x/1"}, handle)
        tracks = self.tracks()
        self.assertEqual([t["display_name"] for t in tracks], ["Fixture Hill", "Fixture Loop"])
        entry = next(t for t in tracks if t["id"] == loop["id"])
        self.assertEqual(entry["track_id"], "custom/fixture-loop/2.1")
        self.assertEqual(entry["modes"], ["trophy", "relic"])
        self.assertNotIn(broken["id"], [t["id"] for t in tracks])
        self.assertNotIn(changed["id"], [t["id"] for t in tracks])

    def split_track(self) -> tuple:
        """A track whose Relic Race is in a second pair (merged mode builds):
        the race descriptor carries the Relic pair as relic_files, as the
        client publishes it, and the Relic pair has a descriptor of its own,
        as an older client or an older room wrote it."""
        relic = self.install("fixture-split", "1.1", "Fixture Split")
        race = self.install("fixture-split", "1.0", "Fixture Split", write_descriptor=False)
        race["capabilities"] = dict(race["capabilities"], relic=True, time_trial=True)
        race.update(relic_files=relic["files"], relic_revision="1.1",
                    relic_targets=dict(sapphire=86400, gold=67200, platinum=62400))
        with open(os.path.join(self.descriptors, "fixture-split__1.0.json"), "w", encoding="utf-8") as handle:
            json.dump(race, handle)
        pairs = os.path.join(self.solo, "pairs")
        os.makedirs(pairs, exist_ok=True)
        with open(os.path.join(pairs, "mode-pairs.json"), "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "relic_only": [
                {"track_key": "fixture-split", "race_revision": "1.0",
                 "files": [{k: f[k] for k in ("role", "sha256", "bytes")} for f in relic["files"]]}]}, handle)
        return race, relic

    def test_a_relic_pair_is_never_a_track_of_its_own(self):
        race, relic = self.split_track()
        # An older room's metadata still lists the Relic pair as a track.
        room = os.path.join(self.solo, "rooms", "00112233445566778899aabbccddeeff")
        os.makedirs(room)
        with open(os.path.join(room, "room.json"), "w", encoding="utf-8") as handle:
            json.dump({"custom_tracks": [relic]}, handle)
        tracks = self.tracks()
        self.assertEqual([t["id"] for t in tracks], [race["id"]])
        self.assertIn("relic", tracks[0]["modes"])
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        with self.assertRaisesRegex(ctr_solo.SoloError, "no longer available for seeds"):
            ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {}}, self.assets, [relic["id"]], [])
        doc = ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {}}, self.assets, [race["id"]], [race["id"]])
        entry, = doc[GAME]["custom_tracks"]
        self.assertEqual(entry["files"], race["files"])
        self.assertEqual(entry["relic_files"], relic["files"])
        self.assertEqual(entry["relic_targets"], race["relic_targets"])
        # Without the client's list the Relic pair is listed as before.
        os.unlink(os.path.join(self.solo, "pairs", "mode-pairs.json"))
        self.assertEqual(sorted(t["id"] for t in self.tracks()), sorted([race["id"], relic["id"]]))

    def test_an_older_yaml_entry_takes_the_relic_pair(self):
        race, relic = self.split_track()
        older = {k: v for k, v in race.items() if k not in ("relic_files", "relic_revision", "relic_targets")}
        older["capabilities"] = dict(race["capabilities"], relic=False)
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        doc = {"name": "P", "game": GAME, GAME: {"custom_tracks": [older]}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [race["id"]], [])
        entry, = result[GAME]["custom_tracks"]
        self.assertEqual(entry["relic_files"], relic["files"])
        self.assertEqual(entry["relic_revision"], "1.1")
        self.assertTrue(entry["capabilities"]["relic"] and entry["capabilities"]["time_trial"])
        self.assertNotIn("relic_files", doc[GAME]["custom_tracks"][0])  # the loaded YAML is not changed
        # An entry that sets its own Relic Race stays as the YAML has it.
        own = dict(older, capabilities=dict(older["capabilities"], relic=True),
                   relic_targets=dict(sapphire=3, gold=2, platinum=1))
        result = ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {"custom_tracks": [own]}},
                                       self.assets, [race["id"]], [])
        self.assertNotIn("relic_files", result[GAME]["custom_tracks"][0])

    def test_a_stale_relic_revision_takes_the_installed_one(self):
        # MR2 review 2, finding 1: an older export named the registry label
        # (1.1-relic) where the installed Relic package says 1.1. A room finds
        # the Relic files by revision and pins, so the installed one is kept.
        race, relic = self.split_track()
        stale = dict(json.loads(json.dumps(race)), relic_revision="1.1-relic")
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        doc = {"name": "P", "game": GAME, GAME: {"custom_tracks": [stale]}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [race["id"]], [])
        entry, = result[GAME]["custom_tracks"]
        self.assertEqual(entry["relic_revision"], "1.1")
        self.assertEqual(entry["relic_files"], relic["files"])
        ctr_solo._world_module("custom_packages").admit_all(result[GAME]["custom_tracks"])
        # Other Relic pins are the player's own choice and stay as written.
        other = dict(json.loads(json.dumps(stale)), relic_files=race["files"][::-1])
        result = ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {"custom_tracks": [other]}},
                                       self.assets, [race["id"]], [])
        self.assertEqual(result[GAME]["custom_tracks"][0]["relic_revision"], "1.1-relic")

    def test_a_relic_pair_another_entry_uses_is_not_carried(self):
        # MR2 review 2, finding 4: a race-only entry and a legacy entry under
        # another key that already lists the Relic pair as its main pair.
        # Carrying the pair would repeat it and admission would refuse the file.
        race, relic = self.split_track()
        older = {k: v for k, v in race.items() if k not in ("relic_files", "relic_revision", "relic_targets")}
        older["capabilities"] = dict(race["capabilities"], relic=False)
        legacy = dict(json.loads(json.dumps(relic)), id="package/fixture-split-old/1.1", content_id="fixture-split-old",
                      uuid="0f0e0d0c-0b0a-4908-8706-00000000beef")
        admit_all = ctr_solo._world_module("custom_packages").admit_all
        admit_all([older, legacy])  # valid as the player wrote it
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        doc = {"name": "P", "game": GAME, GAME: {"custom_tracks": [older, legacy]}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [race["id"]], [])
        entries = result[GAME]["custom_tracks"]
        admit_all(entries)
        mine = [e for e in entries if e["content_id"] == "fixture-split"]
        self.assertEqual(len(mine), 1)
        self.assertNotIn("relic_files", mine[0])
        # A newly picked merged track is written without the pair for the same reason.
        result = ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {"custom_tracks": [legacy]}},
                                       self.assets, [race["id"]], [])
        entries = result[GAME]["custom_tracks"]
        admit_all(entries)
        mine, = [e for e in entries if e["content_id"] == "fixture-split"]
        self.assertNotIn("relic_files", mine)
        self.assertFalse(mine["capabilities"]["relic"])

    def store_package(self, descriptor: dict, version: str) -> str:
        """Moves the descriptor's fixture files from its loose folder into a
        shared store package under `version`, as an install does."""
        source = os.path.join(self.assets, "tracks", descriptor["content_id"], "original")
        files = []
        for pin in descriptor["files"]:
            name = next(n for n in os.listdir(source) if n.lower().endswith("." + pin["role"])
                        and ctr_solo.sha256_file(os.path.join(source, n)) == pin["sha256"])
            files.append((name, pin))
        manifest = {"schema_version": 1, "package_uuid": descriptor["uuid"], "version": version,
                    "title": descriptor["display_name"], "compatibility": {"native_contract": 1, "apworld_contract": 1},
                    "files": sorted(({"role": pin["role"], "path": "original/track." + pin["role"],
                                      "sha256": pin["sha256"], "bytes": pin["bytes"]} for _, pin in files),
                                    key=lambda item: (item["role"], item["path"]))}
        blob = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        folder = os.path.join(self.assets, "tracks", "packages", hashlib.sha256(blob).hexdigest())
        os.makedirs(os.path.join(folder, "original"))
        with open(os.path.join(folder, "manifest.json"), "wb") as handle:
            handle.write(blob)
        for name, pin in files:
            os.replace(os.path.join(source, name), os.path.join(folder, "original", "track." + pin["role"]))
        return folder

    def test_picker_indexes_once_and_rechecks_selected_bytes(self):
        from unittest.mock import patch
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        root = os.path.join(self.assets, "tracks")
        for key in ("track-one", "track-two", "track-three"):
            descriptor = self.install(key, "1.0.0", key)
            folder = self.store_package(descriptor, "1.0.0")
        with patch.object(ctr_solo, "_store_index", wraps=ctr_solo._store_index) as scan:
            self.assertEqual(len(ctr_solo.installed_tracks(paths, self.assets)), 3)
            scan.assert_called_once_with(root)
        index = ctr_solo._store_index(root)
        self.assertEqual(ctr_solo._package_folder(root, descriptor, index), folder)
        with open(os.path.join(folder, "original", "track.lev"), "wb") as target:
            target.write(bytes(3000))
        self.assertIsNone(ctr_solo._package_folder(root, descriptor, index))
        self.assertEqual(len(ctr_solo.installed_tracks(paths, self.assets)), 2)

    def test_a_room_descriptor_takes_the_installed_relic_revision(self):
        # MR2 review 3, finding 1: the Relic pair is installed under 1.1.0
        # and the only race descriptor left is an older room's, naming 1.1.0-relic.
        # A room finds relic_files by exact version, so the picker, a fresh
        # selection and an older YAML entry all get the installed 1.1.0.
        race, relic = self.split_track()
        self.store_package(relic, "1.1.0")
        os.unlink(os.path.join(self.descriptors, "fixture-split__1.0.json"))
        os.unlink(os.path.join(self.descriptors, "fixture-split__1.1.json"))
        stale = dict(json.loads(json.dumps(race)), relic_revision="1.1.0-relic")
        room = os.path.join(self.solo, "rooms", "00112233445566778899aabbccddeeff")
        os.makedirs(room)
        with open(os.path.join(room, "room.json"), "w", encoding="utf-8") as handle:
            json.dump({"custom_tracks": [stale]}, handle)
        tracks = self.tracks()
        self.assertEqual([(t["id"], t["source"]) for t in tracks], [(race["id"], "room")])
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        admit_all = ctr_solo._world_module("custom_packages").admit_all
        fresh = ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {}}, self.assets, [race["id"]], [])
        entry, = fresh[GAME]["custom_tracks"]
        self.assertEqual((entry["relic_revision"], entry["relic_files"]), ("1.1.0", relic["files"]))
        admit_all(fresh[GAME]["custom_tracks"])
        older = {k: v for k, v in race.items() if k not in ("relic_files", "relic_revision", "relic_targets")}
        older["capabilities"] = dict(race["capabilities"], relic=False)
        for listed in (older, stale):
            with self.subTest(listed="race only" if listed is older else "stale label"):
                doc = {"name": "P", "game": GAME, GAME: {"custom_tracks": [json.loads(json.dumps(listed))]}}
                entry, = ctr_solo.apply_tracks(paths, doc, self.assets, [race["id"]], [])[GAME]["custom_tracks"]
                self.assertEqual((entry["relic_revision"], entry["relic_files"]), ("1.1.0", relic["files"]))
        # Not installed in the store, the written revision stays: a room
        # installs the Relic pair under that name.
        shutil.rmtree(os.path.join(self.assets, "tracks", "packages"))
        fresh = ctr_solo.apply_tracks(paths, {"name": "P", "game": GAME, GAME: {}}, self.assets, [race["id"]], [])
        self.assertEqual(fresh[GAME]["custom_tracks"][0]["relic_revision"], "1.1.0-relic")

    def test_conflict_fallback_always_passes_admission(self):
        # MR2 review 3, finding 4: admission compares pairs by hash alone, so a
        # legacy entry declaring another size for the Relic hashes is the same
        # pair; and a stripped Relic pair takes its evidence rows with it.
        race, relic = self.split_track()
        admit_all = ctr_solo._world_module("custom_packages").admit_all
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        legacy = dict(json.loads(json.dumps(relic)), id="package/fixture-split-old/1.1", content_id="fixture-split-old",
                      uuid="0f0e0d0c-0b0a-4908-8706-00000000beef")
        for pin in legacy["files"]:
            pin["bytes"] += 1
        older = {k: v for k, v in race.items() if k not in ("relic_files", "relic_revision", "relic_targets")}
        older["capabilities"] = dict(race["capabilities"], relic=False)
        admit_all([older, legacy])
        for listed in ([older, legacy], [legacy]):
            with self.subTest(entries=len(listed)):
                doc = {"name": "P", "game": GAME, GAME: {"custom_tracks": json.loads(json.dumps(listed))}}
                entries = ctr_solo.apply_tracks(paths, doc, self.assets, [race["id"]], [])[GAME]["custom_tracks"]
                admit_all(entries)
                mine, = [e for e in entries if e["content_id"] == "fixture-split"]
                self.assertNotIn("relic_files", mine)
        # Evidence about the Relic files goes with them; evidence about the race files stays.
        lev, vrm = (f["sha256"] for f in race["files"])
        relic_lev, relic_vrm = (f["sha256"] for f in relic["files"])
        rows = [dict(capability=c, file_hashes=h, verifier="fixture", revision=1, level="structural")
                for c, h in (("arcade", [lev, vrm]), ("relic", [relic_lev, relic_vrm]), ("relic", [lev, relic_vrm]))]
        with open(os.path.join(self.descriptors, "fixture-split__1.0.json"), "w", encoding="utf-8") as handle:
            json.dump(dict(race, evidence=rows), handle)
        doc = {"name": "P", "game": GAME, GAME: {"custom_tracks": [json.loads(json.dumps(legacy))]}}
        entries = ctr_solo.apply_tracks(paths, doc, self.assets, [race["id"]], [])[GAME]["custom_tracks"]
        admit_all(entries)
        mine, = [e for e in entries if e["content_id"] == "fixture-split"]
        self.assertEqual(mine["evidence"], rows[:1])
        self.assertNotIn("relic_files", mine)

    def test_malformed_mode_pairs_never_break_the_track_list(self):
        # MR2 review 2, finding 5: valid hash and size with a list-valued role.
        race, relic = self.split_track()
        good = [{k: f[k] for k in ("role", "sha256", "bytes")} for f in relic["files"]]
        bad = [dict(good[0], role=["lev"]), good[1]]
        rows = [{"files": bad}, {"files": [dict(good[0], bytes=[1]), good[1]]}, {"files": "x"}, "x",
                {"files": [good[0], dict(good[1], role={"a": 1})]}, {"files": good}]
        with open(os.path.join(self.solo, "pairs", "mode-pairs.json"), "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "relic_only": rows}, handle)
        self.assertEqual([t["id"] for t in self.tracks()], [race["id"]])
        with open(os.path.join(self.solo, "pairs", "mode-pairs.json"), "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "relic_only": rows[:-1]}, handle)
        self.assertEqual(sorted(t["id"] for t in self.tracks()), sorted([race["id"], relic["id"]]))

    def test_bad_descriptor_and_room_files_are_skipped(self):
        self.install("fixture-loop", "2.1", "Fixture Loop")
        with open(os.path.join(self.descriptors, "bytes.json"), "wb") as handle:
            handle.write(b"\xff\xfe{")
        with open(os.path.join(self.descriptors, "deep.json"), "w", encoding="utf-8") as handle:
            handle.write("[" * 10000 + "]" * 10000)
        with open(os.path.join(self.descriptors, "big.json"), "w", encoding="utf-8") as handle:
            handle.write(" " * (64 * 1024 + 1) + "{}")
        rooms = os.path.join(self.solo, "rooms")
        os.makedirs(os.path.join(rooms, "0123456789abcdef"))
        with open(os.path.join(rooms, "0123456789abcdef", "room.json"), "w", encoding="utf-8") as handle:
            json.dump({"custom_tracks": {"not": "a list"}}, handle)
        outside = os.path.join(self.work, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "room.json"), "w", encoding="utf-8") as handle:
            json.dump({"custom_tracks": [{"id": "package/x/1"}]}, handle)
        try:
            os.symlink(outside, os.path.join(rooms, "fedcba9876543210"))
        except OSError:
            pass
        self.assertEqual([t["id"] for t in self.tracks()], ["package/fixture-loop/2.1"])

    def yaml_with_content(self, name: str, **edits) -> str:
        """An imported-style YAML that sets its own content (2 cups, 1 Crystal Challenge)."""
        import yaml
        section = dict(cup_count=2, crystal_challenge_count=1, two_stage_density="off",
                       track_modes=dict(default=["trophy", "relic"]), death_link="off", accessibility="full")
        section.update(edits)
        return write_yaml(self.work, name, yaml.safe_dump({"name": "Imported", "game": GAME, GAME: section}))

    def room_section(self, events) -> dict:
        import yaml
        with open(os.path.join(self.solo, "rooms", last(events)["room_id"], "player.yaml"),
                  encoding="utf-8") as handle:
            return yaml.safe_load(handle)[GAME]

    def test_a_yaml_that_lists_the_same_track_keeps_one_entry(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        source = self.yaml_with_content("same.yaml", custom_tracks=[loop], required_entries=["fixture-loop"])
        events, code = self.call("generate", "--yaml", source, "--assets", self.assets, "--track", loop["id"],
                                 "--guarantee", loop["id"], "--seed", "3")
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(section["custom_tracks"], [loop])
        self.assertEqual(section["required_entries"], ["fixture-loop"])

    def test_a_yaml_that_lists_the_track_differently_is_refused(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        stale = json.loads(json.dumps(loop))
        stale["files"][0]["sha256"] = "a1" * 32
        stale.update(id="package/fixture-loop/2.0", revision="2.0")  # an older revision of the same track
        source = self.yaml_with_content("stale.yaml", custom_tracks=[stale], required_entries=["fixture-loop"])
        events, code = self.call("validate", "--yaml", source, "--assets", self.assets, "--track", loop["id"])
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "track")
        self.assertIn("already lists Fixture Loop", last(events)["message"])
        self.assertIn("2.0", last(events)["message"])
        # The same revision with other file pins is a conflict too.
        pinned = json.loads(json.dumps(loop))
        pinned["files"][0]["sha256"] = "a1" * 32
        source = self.yaml_with_content("pinned.yaml", custom_tracks=[pinned])
        events, code = self.call("validate", "--yaml", source, "--assets", self.assets, "--track", loop["id"])
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "track")

    def test_a_yaml_with_its_own_content_keeps_its_counts(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        hill = self.install("fixture-hill", "1.0", "Fixture Hill")
        source = self.yaml_with_content("plan.yaml", required_entries=["Dingo Canyon"])
        events, code = self.call("generate", "--yaml", source, "--assets", self.assets, "--track", loop["id"],
                                 "--track", hill["id"], "--guarantee", hill["id"], "--seed", "5")
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(section["cup_count"], 2)
        self.assertEqual(section["crystal_challenge_count"], 1)
        self.assertEqual(section["two_stage_density"], "off")
        self.assertEqual(section["required_entries"], ["Dingo Canyon", "fixture-hill"])
        self.assertEqual([d["id"] for d in section["custom_tracks"]], [loop["id"], hill["id"]])

    def test_a_yaml_that_sets_no_content_stays_on_the_defaults(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        source = write_yaml(self.work, "plain.yaml", yaml.safe_dump(
            {"name": "Imported", "game": GAME, GAME: dict(oxide_goal="any_percent", death_link="off")}))
        events, code = self.call("generate", "--yaml", source, "--assets", self.assets, "--track", loop["id"],
                                 "--guarantee", loop["id"], "--seed", "4")
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(sorted(section), ["custom_tracks", "death_link", "death_link_send", "oxide_goal",
                                           "required_entries"])

    def test_the_merge_leaves_what_the_new_options_refuse_to_the_world(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        cases = ((dict(custom_tracks=dict(purple_gem_cup="baby_t_park")), "custom_tracks"),
                 (dict(required_entries="not a list"), "required_entries"))
        for section, option in cases:
            with self.subTest(option=option):
                source = write_yaml(self.work, "world.yaml", yaml.safe_dump({"name": "Solo", "game": GAME, GAME: section}))
                events, code = self.call("validate", "--yaml", source, "--assets", self.assets, "--track", loop["id"])
                self.assertNotEqual(code, 0, events)
                self.assertEqual(last(events)["kind"], "option")
                self.assertNotIn("picked tracks", last(events)["message"])
        source = self.yaml_with_content("unknown.yaml", required_entries=["No Such Track"])
        events, code = self.call("validate", "--yaml", source, "--assets", self.assets, "--track", loop["id"])
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "option")
        self.assertIn("required_entries", last(events)["message"])

    def test_removed_options_are_refused_with_one_message(self):
        # Ruled 2026-11-04: a 0.2.x YAML does not work in 0.3.0. It used to be
        # skipped silently here; now it gets the one readable refusal
        # (legacy_yaml.py), with and without a picked track.
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        section = dict(include_battle_arenas=False, include_gem_cups=False, randomize_gem_cup_tracks=True,
                       podium_placement_checks=False, sapphire_relic_count=4, boss_encounter_repeats="allow",
                       requirement_variety="trophy_heavy_legacy", warp_pad_shuffle_categories=["tracks"],
                       content_pool=dict(cups=dict(count=2), tracks=dict(custom=[{"id": "gone"}])),
                       pad_layout=dict(placement="vanilla"), slide_coliseum_races="all")
        source = write_yaml(self.work, "old.yaml", yaml.safe_dump({"name": "Old", "game": GAME, GAME: section}))
        for extra in ([], ["--track", loop["id"]]):
            events, code = self.call("generate", "--yaml", source, "--assets", self.assets, "--seed", "6", *extra)
            self.assertNotEqual(code, 0, events)
            self.assertEqual(last(events)["kind"], "option")
            message = last(events)["message"]
            self.assertIn("from 0.2.x", message)
            self.assertIn("include_battle_arenas", message)
            self.assertIn("0.3.0 release notes", message)

    def test_a_yaml_sets_the_starting_picks(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        hill = self.install("fixture-hill", "1.0", "Fixture Hill")
        self.install("fixture-rock", "1.0", "Fixture Rock")
        source = write_yaml(self.work, "picks.yaml", yaml.safe_dump({"name": "Solo", "game": GAME, GAME: dict(
            custom_tracks=[loop, hill], required_entries=["Fixture Hill"], cortex_vortex_track="own_pad")}))
        events, code = self.call("tracks", "--assets", self.assets, "--yaml", source)
        self.assertEqual(code, 0, events)
        starts = {t["id"]: t["start"] for t in last(events)["tracks"]}
        self.assertEqual(starts, {"cortex-vortex": 2, hill["id"]: 2, loop["id"]: 1, "package/fixture-rock/1.0": 0})

    def test_a_yaml_entry_with_another_author_is_the_same_track(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        listed = dict(loop, author="Someone Else")
        source = write_yaml(self.work, "author.yaml", yaml.safe_dump(
            {"name": "Solo", "game": GAME, GAME: dict(custom_tracks=[listed])}))
        events, code = self.call("tracks", "--assets", self.assets, "--yaml", source)
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["tracks"][0]["start"], 1)
        common = ("generate", "--yaml", source, "--assets", self.assets, "--seed", "4", "--tracks-page")
        events, code = self.call(*common, "--track", loop["id"])
        self.assertEqual(code, 0, events)
        self.assertEqual(self.room_section(events)["custom_tracks"], [listed])
        shutil.rmtree(os.path.join(self.solo, "rooms", last(events)["room_id"]))
        events, code = self.call(*common)  # the page turned it off
        self.assertEqual(code, 0, events)
        self.assertNotIn("custom_tracks", self.room_section(events))

    def test_picking_another_version_than_the_yaml_lists_is_refused(self):
        import yaml
        newer = self.install("fixture-loop", "2.1", "Fixture Loop")
        older = self.install("fixture-loop", "2.0", "Fixture Loop")
        source = write_yaml(self.work, "version.yaml", yaml.safe_dump(
            {"name": "Solo", "game": GAME, GAME: dict(custom_tracks=[older])}))
        events, code = self.call("validate", "--yaml", source, "--assets", self.assets, "--tracks-page",
                                 "--track", newer["id"])
        self.assertNotEqual(code, 0, events)
        self.assertEqual(last(events)["kind"], "track")
        self.assertIn("2.0", last(events)["message"])

    def test_cortex_vortex_is_a_row_once_its_files_are_there(self):
        self.install("fixture-loop", "2.1", "Fixture Loop")
        self.assertNotIn("cortex-vortex", [t["id"] for t in self.tracks()])
        folder = os.path.join(self.assets, "tracks", "cortex-vortex")
        os.makedirs(folder)
        self.assertNotIn("cortex-vortex", [t["id"] for t in self.tracks()])
        for name in ("CVortex Arcade All.lev", "CVortex Arcade All.vrm", "CVortex Relic.lev", "CVortex Relic.vrm"):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(b"x")
        row = self.tracks()[0]
        self.assertEqual((row["id"], row["start"]), ("cortex-vortex", 0))
        for args, want in ((["--track", "cortex-vortex"], "in_pool"),
                           (["--track", "cortex-vortex", "--guarantee", "cortex-vortex"], "own_pad")):
            events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--assets", self.assets,
                                     "--seed", "2", *args)
            self.assertEqual(code, 0, events)
            self.assertEqual(self.room_section(events)["cortex_vortex_track"], want)

    def test_cortex_vortex_with_other_pins_stays_selectable(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        saphi = self.install("cortex-vortex", "1.1.6", "Cortex Vortex")
        folder = os.path.join(self.assets, "tracks", "cortex-vortex")
        for name in ("CVortex Arcade All.lev", "CVortex Arcade All.vrm", "CVortex Relic.lev", "CVortex Relic.vrm"):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(b"x")
        self.assertEqual([t["id"] for t in self.tracks()], ["cortex-vortex", saphi["id"], loop["id"]])
        source = write_yaml(self.work, "both.yaml", yaml.safe_dump({"name": "Solo", "game": GAME, GAME: dict(
            custom_tracks=[saphi, loop], required_entries=["cortex-vortex"])}))
        events, code = self.call("tracks", "--assets", self.assets, "--yaml", source)
        self.assertEqual(code, 0, events)
        self.assertEqual({t["id"]: t["start"] for t in last(events)["tracks"]},
                         {"cortex-vortex": 0, saphi["id"]: 2, loop["id"]: 1})
        events, code = self.call("generate", "--yaml", source, "--assets", self.assets, "--seed", "3",
                                 "--tracks-page", "--track", saphi["id"], "--guarantee", saphi["id"],
                                 "--track", loop["id"])
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(section["custom_tracks"], [saphi, loop])
        self.assertEqual(section["required_entries"], ["cortex-vortex"])
        self.assertEqual(section.get("cortex_vortex_track", "off"), "off")
        events, code = self.call("validate", "--yaml", self.preset("standard.yaml"), "--assets", self.assets,
                                 "--track", "cortex-vortex", "--track", saphi["id"])
        self.assertNotEqual(code, 0, events)
        self.assertEqual((last(events)["kind"], last(events)["track"]), ("track", saphi["id"]))

    def test_exact_cortex_vortex_duplicate_has_one_row(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from .. import cortex_vortex

        alias = "lockbox-adventure-track-11"
        descriptor = self.install(alias, "1.0", "Lockbox Adventure track 11")
        descriptor["files"][0]["sha256"] = cortex_vortex.CORTEX_LEV_SHA256
        descriptor["files"][1]["sha256"] = cortex_vortex.CORTEX_VRM_SHA256
        doc = {GAME: dict(custom_tracks=[descriptor], required_entries=["cortex-vortex"],
                          track_modes={alias: ["trophy"]})}
        paths = SimpleNamespace(tracks=self.work, track_folders=False, presets=PRESETS)
        with patch.object(ctr_solo, "installed_tracks", return_value=[
                {"id": descriptor["id"], "descriptor": descriptor}]), \
                patch.object(ctr_solo, "_cortex_installed", return_value=True), \
                patch.object(ctr_solo, "read_player_yaml", return_value=doc):
            rows = ctr_solo.list_tracks(paths, self.assets, "fixture.yaml")["tracks"]
            self.assertEqual([(row["id"], row["start"]) for row in rows], [("cortex-vortex", 2)])
            result = ctr_solo.apply_tracks(paths, doc, self.assets, ["cortex-vortex"], ["cortex-vortex"], page=True)
        self.assertEqual(result[GAME], {"cortex_vortex_track": "own_pad", "track_modes": {"Cortex Vortex": ["trophy"]}})

    def test_loaded_duplicates_keep_first_pins_and_bundled_cortex(self):
        first = self.install("release-st-patrick-adventure-slot-55", "2.0", "First Coco")
        second = self.install("coco-park-2025", "2.1", "Second Coco")
        cortex = self.install("cortex-vortex", "1.1.6", "Downloaded Cortex")
        self.assertNotEqual(ctr_solo._pins(first), ctr_solo._pins(second))
        section = dict(custom_tracks=[first, second, cortex], cortex_vortex_track="in_pool",
                       required_entries=["Second Coco", "Downloaded Cortex"],
                       track_modes={"Second Coco": ["trophy"], "Downloaded Cortex": ["relic"]})
        doc = {GAME: section}
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        self.assertEqual([ctr_solo._start_pick(section, copy) for copy in (first, second, cortex)], [2, 0, 0])
        result = ctr_solo.apply_tracks(paths, doc, self.assets,
                                       [first["id"], second["id"], "cortex-vortex", cortex["id"]],
                                       [second["id"], cortex["id"]], page=True)
        self.assertEqual(result[GAME], dict(section, cortex_vortex_track="own_pad"))
        self.assertEqual(ctr_solo._pins(result[GAME]["custom_tracks"][0]), ctr_solo._pins(first))
        changed = ctr_solo.apply_tracks(paths, doc, self.assets, [first["id"], "cortex-vortex"], [], page=True)
        self.assertNotIn("required_entries", changed[GAME])

        other = self.install("fixture-other", "2.1", "Second Coco")
        shared_title = dict(section, custom_tracks=[first, other, second], required_entries=["Second Coco"])
        self.assertEqual([ctr_solo._start_pick(shared_title, copy) for copy in (first, other)], [1, 2])

    def test_loaded_duplicate_prefers_the_yaml_pins_at_the_same_revision(self):
        legacy = self.install("release-st-patrick-adventure-slot-55", "2.1", "Legacy Coco")
        canonical = self.install("coco-park-2025", "2.1", "Canonical Coco")
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        listed = [legacy, canonical]
        rows = ctr_solo.installed_tracks(paths, self.assets, listed)
        # PS2: other files under the two keys are two builds; both are listed.
        self.assertEqual(sorted(row["id"] for row in rows if row["id"] in {legacy["id"], canonical["id"]}),
                         sorted([legacy["id"], canonical["id"]]))
        result = ctr_solo.apply_tracks(paths, {GAME: {"custom_tracks": listed}}, self.assets,
                                       [legacy["id"]], [], page=True)
        self.assertEqual(result[GAME]["custom_tracks"][0]["files"], legacy["files"])

    def test_loaded_bundled_on_keeps_the_exact_cortex_copy_for_validation(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from .. import cortex_vortex
        descriptor = self.install("cortex-vortex", "1.1.6", "Downloaded Cortex")
        descriptor["files"][0]["sha256"] = cortex_vortex.CORTEX_LEV_SHA256
        descriptor["files"][1]["sha256"] = cortex_vortex.CORTEX_VRM_SHA256
        section = dict(custom_tracks=[descriptor], cortex_vortex_track="in_pool",
                       track_modes={"cortex-vortex": ["trophy"], descriptor["display_name"]: ["bogus"]})
        with patch.object(ctr_solo, "installed_tracks", return_value=[
                {"id": descriptor["id"], "content_id": descriptor["content_id"], "descriptor": descriptor}]):
            result = ctr_solo.apply_tracks(SimpleNamespace(), {GAME: section}, self.assets,
                                           ["cortex-vortex"], [], page=True)
        self.assertEqual(result[GAME], section)

    def test_corrected_title_keeps_or_removes_yaml_picks(self):
        import yaml
        key = "assembly-lane-n-gage"
        descriptor = self.install(key, "1.0", "Assembly Lane N-Gage")
        old_title = "N-Gage Assembly Lane"
        yaml_entry = dict(descriptor, display_name=old_title)
        source = write_yaml(self.work, "renamed.yaml", yaml.safe_dump({"name": "Solo", "game": GAME, GAME: dict(
            custom_tracks=[yaml_entry], required_entries=[old_title], track_modes={old_title: ["trophy"]})}))
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        rows = ctr_solo.list_tracks(paths, self.assets, source)["tracks"]
        self.assertEqual([(row["id"], row["start"]) for row in rows], [(descriptor["id"], 2)])
        doc = ctr_solo.read_player_yaml(source)
        self.assertEqual(ctr_solo.apply_tracks(paths, doc, self.assets, [descriptor["id"]], [descriptor["id"]],
                                              page=True)[GAME], doc[GAME])
        self.assertEqual(ctr_solo.apply_tracks(paths, doc, self.assets, [], [], page=True)[GAME], {"track_modes": {}})
        broken = {"id": "package/other/1.0", "files": [{"role": None}, {"role": "lev"}]}
        self.assertFalse(ctr_solo._same_package(broken, descriptor))

    def test_historical_room_copy_does_not_replace_active_alias_row(self):
        current = self.install("assembly-lane-n-gage", "2.1", "Assembly Lane N-Gage")
        old = self.install("n-gage-assembly-lane", "2.1", "Old title", write_descriptor=False)
        rooms = os.path.join(self.solo, "rooms", "old-room")
        os.makedirs(rooms)
        room = os.path.join(rooms, "room.json")
        saved = json.dumps({"custom_tracks": [old]})
        with open(room, "w", encoding="utf-8") as handle:
            handle.write(saved)
        # PS2: the old copy's files are installed and differ, so it is a build
        # of its own and stays listed beside the active row, never instead of it.
        self.assertEqual(sorted(track["id"] for track in self.tracks()), sorted([current["id"], old["id"]]))
        with open(room, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), saved)
        # The same files under the old key are one row: the active one.
        same = dict(json.loads(json.dumps(current)), id=old["id"], content_id=old["content_id"], display_name="Old title")
        with open(room, "w", encoding="utf-8") as handle:
            json.dump({"custom_tracks": [same]}, handle)
        shutil.rmtree(os.path.join(self.assets, "tracks", "n-gage-assembly-lane"))
        self.assertEqual([track["id"] for track in self.tracks()], [current["id"]])

    def test_removing_a_custom_copy_preserves_a_retail_title_mode_override(self):
        descriptor = self.install("crash-cove-custom", "1.0", "Crash Cove")
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        doc = {GAME: {"custom_tracks": [descriptor], "track_modes": {"Crash Cove": ["trophy"]}}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [], [], page=True)
        self.assertEqual(result[GAME], {"track_modes": {"Crash Cove": ["trophy"]}})

    def test_guarantee_keeps_the_yaml_alias_when_the_installed_key_is_another_title(self):
        key, alias = "assembly-lane-n-gage", "n-gage-assembly-lane"
        active = self.install(key, "2.1", "Assembly Lane N-Gage")
        saved = dict(active, id=f"package/{alias}/2.1", content_id=alias)
        other = self.install("fixture-conflict", "2.1", key)
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        doc = {GAME: {"custom_tracks": [saved, other]}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [active["id"], other["id"]], [active["id"]],
                                       page=True)[GAME]
        self.assertEqual(result["custom_tracks"], [saved, other])
        self.assertEqual(result["required_entries"], [alias])
        self.assertEqual(ctr_solo._start_pick(result, active), 2)
        self.assertEqual(ctr_solo._start_pick(result, other), 1)

    def test_removing_custom_titles_preserves_default_and_bundled_modes(self):
        named_default = self.install("fixture-default", "2.1", "default")
        named_cortex = self.install("fixture-title", "2.1", "Cortex Vortex")
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        modes = {"default": ["trophy"], "Cortex Vortex": ["relic"]}
        doc = {GAME: {"custom_tracks": [named_default, named_cortex], "cortex_vortex_track": "in_pool",
                      "track_modes": modes}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, ["cortex-vortex"], [], page=True)[GAME]
        self.assertEqual(result, {"cortex_vortex_track": "in_pool", "track_modes": modes})

    def test_exported_track_key_matches_installed_alias_and_keeps_its_guarantee(self):
        key, alias = "assembly-lane-n-gage", "n-gage-assembly-lane"
        active = self.install(key, "2.1", "Assembly Lane N-Gage")
        saved = dict(active, id=f"package/{alias}/2.1", track_key=alias, display_name="Old title")
        del saved["content_id"]
        other = self.install("fixture-conflict", "2.1", key)
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        section = {"custom_tracks": [saved, other], "required_entries": [alias]}
        self.assertEqual(ctr_solo._start_pick(section, active), 2)
        self.assertEqual(ctr_solo._start_pick(section, other), 1)
        doc = {GAME: dict(section, required_entries=[])}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [active["id"], other["id"]], [active["id"]],
                                       page=True)[GAME]
        self.assertEqual(result, section)

    def test_historical_key_reads_the_canonical_original_folder(self):
        alias = "n-gage-assembly-lane"
        descriptor = self.install(alias, "1.0", "Assembly Lane N-Gage")
        root = os.path.join(self.assets, "tracks")
        os.rename(os.path.join(root, alias), os.path.join(root, "assembly-lane-n-gage"))
        self.assertIn(descriptor["id"], [track["id"] for track in self.tracks()])
        original = os.path.join(root, alias, "original")
        os.makedirs(original)
        os.rename(os.path.join(root, "assembly-lane-n-gage", "original", "b-1.0.vrm"),
                  os.path.join(original, "b-1.0.vrm"))
        self.assertNotIn(descriptor["id"], [track["id"] for track in self.tracks()])

    def test_the_page_replaces_the_yaml_picks(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        hill = self.install("fixture-hill", "1.0", "Fixture Hill")
        source = write_yaml(self.work, "picks.yaml", yaml.safe_dump({"name": "Solo", "game": GAME, GAME: dict(
            custom_tracks=[loop, hill], required_entries=["fixture-hill", "Dingo Canyon"],
            cortex_vortex_track="in_pool")}))
        common = ("generate", "--yaml", source, "--assets", self.assets, "--seed", "8")
        # The page was shown and hill was turned off.
        events, code = self.call(*common, "--tracks-page", "--track", loop["id"])
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(section["custom_tracks"], [loop])
        self.assertEqual(section["required_entries"], ["Dingo Canyon"])
        self.assertEqual(section["cortex_vortex_track"], "off")
        shutil.rmtree(os.path.join(self.solo, "rooms", last(events)["room_id"]))
        # Own pad back to In pool on the page.
        events, code = self.call(*common, "--tracks-page", "--track", loop["id"], "--track", hill["id"],
                                 "--track", "cortex-vortex")
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(section["custom_tracks"], [loop, hill])
        self.assertEqual(section["required_entries"], ["Dingo Canyon"])
        self.assertEqual(section["cortex_vortex_track"], "in_pool")
        shutil.rmtree(os.path.join(self.solo, "rooms", last(events)["room_id"]))
        # No page: the YAML generates as it is.
        events, code = self.call(*common)
        self.assertEqual(code, 0, events)
        section = self.room_section(events)
        self.assertEqual(section["custom_tracks"], [loop, hill])
        self.assertEqual(section["cortex_vortex_track"], "in_pool")

    def test_files_may_sit_in_the_revision_folder(self):
        # The client keeps Baby T Park 1.0.2 in tracks/baby-t-park-1.0.2.
        self.install("fixture-loop", "2.1", "Fixture Loop", folder="fixture-loop-2.1", lev_name="track.lev")
        self.assertEqual([t["id"] for t in self.tracks()], ["package/fixture-loop/2.1"])

    def test_shared_store_lists_each_revision_without_room_copies(self):
        first = self.install("fixture-loop", "2.1.0", "Fixture Loop")
        second = self.install("fixture-loop", "2.2.0", "Fixture Loop")
        for descriptor in (first, second):
            source = os.path.join(self.assets, "tracks", "fixture-loop", "original")
            store = os.path.join(self.assets, "tracks", "packages")
            files = []
            for pin in descriptor["files"]:
                name = "track." + pin["role"]
                data = next(data for n in os.listdir(source)
                            if n.lower().endswith("." + pin["role"])
                            for data in [open(os.path.join(source, n), "rb").read()]
                            if hashlib.sha256(data).hexdigest() == pin["sha256"])
                files.append((name, data, pin))
            settings = b'{"laps":3}'
            patch_source = json.dumps({"schema_version": 1, "provider": "xdelta", "patch_sha256": "a" * 64,
                                       "bigfile_index": 57, "source_url": "https://example.org/track"}).encode()
            manifest = {"schema_version": 1, "package_uuid": descriptor["uuid"],
                        "version": descriptor["revision"], "title": descriptor["display_name"],
                        "compatibility": {"native_contract": 1, "apworld_contract": 1}, "files": [
                {"role": pin["role"], "path": "original/" + name, "sha256": pin["sha256"], "bytes": pin["bytes"]}
                for name, _, pin in files] + [{"role": "race_settings", "path": "metadata/race.json",
                                                 "sha256": hashlib.sha256(settings).hexdigest(), "bytes": len(settings)},
                                                {"role": "presentation", "path": "metadata/xdelta-source.json",
                                                 "sha256": hashlib.sha256(patch_source).hexdigest(), "bytes": len(patch_source)}]}
            manifest["files"].sort(key=lambda item: (item["role"], item["path"]))
            blob = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            folder = os.path.join(store, hashlib.sha256(blob).hexdigest())
            os.makedirs(os.path.join(folder, "original"))
            with open(os.path.join(folder, "manifest.json"), "wb") as handle:
                handle.write(blob)
            for name, data, _ in files:
                with open(os.path.join(folder, "original", name), "wb") as handle:
                    handle.write(data)
            os.makedirs(os.path.join(folder, "metadata"))
            with open(os.path.join(folder, "metadata", "race.json"), "wb") as handle:
                handle.write(settings)
            with open(os.path.join(folder, "metadata", "xdelta-source.json"), "wb") as handle:
                handle.write(patch_source)
            if descriptor is second:
                second_settings = os.path.join(folder, "metadata", "race.json")
        shutil.rmtree(os.path.join(self.assets, "tracks", "fixture-loop"))
        self.assertEqual([t["revision"] for t in self.tracks()], ["2.1.0", "2.2.0"])
        events, code = self.call("save-room-yaml", "--assets", self.assets, "--name", "Fixture",
                                 "--track", first["id"], "--guarantee", first["id"])
        self.assertEqual(code, 0, events)
        room_yaml = ctr_solo.read_player_yaml(last(events)["yaml_path"])
        self.assertEqual(room_yaml["name"], "Fixture")
        self.assertEqual(room_yaml[GAME]["required_entries"], ["fixture-loop"])
        entry, = room_yaml[GAME]["custom_tracks"]
        self.assertEqual((entry["track_key"], entry["revision"]), ("fixture-loop", "2.1.0"))
        self.assertNotIn("content_id", entry)
        self.assertEqual(entry["locator"], {"kind": "xdelta", "patch_sha256": "a" * 64,
                                            "bigfile_index": 57, "source_url": "https://example.org/track"})
        for damaged in (b'{"laps":4}', b'bad'):
            with self.subTest(damaged=damaged):
                with open(second_settings, "wb") as handle:
                    handle.write(damaged)
                self.assertEqual([t["revision"] for t in self.tracks()], ["2.1.0"])

    def _store_build(self, descriptor: dict, folder: str, presentation: tuple) -> str:
        """Move the made-up files of `descriptor` from assets/tracks/<folder>
        into a shared store package with one presentation file (its metadata
        path and JSON), as the client's installers write it. The folder."""
        source = os.path.join(self.assets, "tracks", folder, "original")
        files = []
        for pin in descriptor["files"]:
            data = next(data for n in os.listdir(source) if n.lower().endswith("." + pin["role"])
                        for data in [open(os.path.join(source, n), "rb").read()]
                        if hashlib.sha256(data).hexdigest() == pin["sha256"])
            files.append(("track." + pin["role"], data, pin))
        path, meta = presentation
        meta_blob = json.dumps(meta).encode()
        manifest = {"schema_version": 1, "package_uuid": descriptor["uuid"], "version": descriptor["revision"],
                    "title": descriptor["display_name"], "compatibility": {"native_contract": 1, "apworld_contract": 1},
                    "files": [{"role": pin["role"], "path": "original/" + name, "sha256": pin["sha256"], "bytes": pin["bytes"]}
                              for name, _, pin in files]
                    + [{"role": "presentation", "path": path, "sha256": hashlib.sha256(meta_blob).hexdigest(),
                        "bytes": len(meta_blob)}]}
        manifest["files"].sort(key=lambda item: (item["role"], item["path"]))
        blob = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        package = os.path.join(self.assets, "tracks", "packages", hashlib.sha256(blob).hexdigest())
        os.makedirs(os.path.join(package, "original"))
        os.makedirs(os.path.join(package, os.path.dirname(path)), exist_ok=True)
        with open(os.path.join(package, "manifest.json"), "wb") as handle:
            handle.write(blob)
        for name, data, _ in files:
            with open(os.path.join(package, "original", name), "wb") as handle:
                handle.write(data)
        with open(os.path.join(package, path), "wb") as handle:
            handle.write(meta_blob)
        shutil.rmtree(os.path.join(self.assets, "tracks", folder))
        return package

    def test_two_builds_of_one_version_are_both_listed_and_picked_by_build(self):
        """PS2: a Saphi download and an xdelta patch import of one track, same
        track key and version, other files. Play Solo lists both, each row id
        names its build, Save YAML writes the exact files of the build picked,
        and picking both is refused with a plain message."""
        patch_sha = "52a420e582fc44786210ae65817d7105c7d881c2f0b4387cebde2dce86064526"
        saphi = self.install("big-forest", "1.0.0", "Big Forest", folder="bf-saphi", write_descriptor=False)
        patch = self.install("big-forest", "1.0.0", "Big Forest", folder="bf-patch", write_descriptor=False)
        patch["uuid"] = "7e10f11a-90d2-5669-9df7-e3241123e1ec"
        patch["locator"] = {"kind": "xdelta", "patch_sha256": patch_sha, "bigfile_index": 73}
        self._store_build(saphi, "bf-saphi", ("metadata/saphi-source.json", {
            "schema_version": 1, "provider": "projectsaphi", "track_id": 49, "lev_media_id": 454,
            "vrm_media_id": 455, "version": "1.0.0", "author": "A", "author_id": 12}))
        self._store_build(patch, "bf-patch", ("metadata/xdelta-source.json", {
            "schema_version": 1, "provider": "xdelta", "patch_sha256": patch_sha, "bigfile_index": 73,
            "track_key": "big-forest"}))
        tag = lambda d: {f["role"]: f["sha256"] for f in d["files"]}["lev"][:16] + \
            {f["role"]: f["sha256"] for f in d["files"]}["vrm"][:16]
        # As the client writes them: the first build under the plain name,
        # the second under its build name.
        with open(os.path.join(self.descriptors, "big-forest__1.0.0.json"), "w", encoding="utf-8") as handle:
            json.dump(saphi, handle)
        build_name = f"big-forest__1.0.0@{tag(patch)}.json"
        with open(os.path.join(self.descriptors, build_name), "w", encoding="utf-8") as handle:
            json.dump(patch, handle)
        rows = {row["build"]: row for row in self.tracks() if row.get("content_id") == "big-forest"}
        self.assertEqual(set(rows), {tag(saphi), tag(patch)})
        self.assertEqual(rows[tag(saphi)]["id"], f"package/big-forest/1.0.0@{tag(saphi)}")
        self.assertEqual(rows[tag(patch)]["id"], f"package/big-forest/1.0.0@{tag(patch)}")
        self.assertEqual(rows[tag(saphi)]["origin"], {"kind": "saphi"})
        self.assertEqual(rows[tag(patch)]["origin"], {"kind": "patch", "patch_sha256": patch_sha})
        for picked, other in ((patch, saphi), (saphi, patch)):
            with self.subTest(picked=tag(picked)):
                events, code = self.call("save-room-yaml", "--assets", self.assets, "--name", "Builds",
                                         "--track", rows[tag(picked)]["id"])
                self.assertEqual(code, 0, events)
                entry, = ctr_solo.read_player_yaml(last(events)["yaml_path"])[GAME]["custom_tracks"]
                self.assertEqual(entry["files"], picked["files"])
                self.assertNotEqual(entry["files"], other["files"])
                self.assertEqual("locator" in entry, picked is patch)
                if picked is patch:  # the importer records no source_url: none is written
                    self.assertEqual(entry["locator"], {"kind": "xdelta", "patch_sha256": patch_sha, "bigfile_index": 73})
        events, code = self.call("save-room-yaml", "--assets", self.assets, "--track", rows[tag(saphi)]["id"],
                                 "--track", rows[tag(patch)]["id"])
        self.assertEqual(code, 2, events)
        self.assertIn("Pick one copy of Big Forest", last(events)["message"])
        # A YAML that lists one build starts with that build picked, not the other.
        source = write_yaml(self.work, "saphi.yaml", "name: Solo\ngame: " + GAME + "\n" + GAME + ":\n  custom_tracks:\n    - "
                            + json.dumps(saphi) + "\n")
        events, code = self.call("tracks", "--assets", self.assets, "--yaml", source)
        self.assertEqual(code, 0, events)
        starts = {row["build"]: row["start"] for row in last(events)["tracks"] if row.get("content_id") == "big-forest"}
        self.assertEqual(starts, {tag(saphi): ctr_solo.PICK_POOL, tag(patch): 0})
        # On the page the player switches that YAML from the Saphi build to the
        # patch build: the YAML then lists the patch build only.
        paths = ctr_solo.Paths(os.path.join(self.client, "solo-runtime"), self.solo,
                               os.path.join(self.client, "ctr.apworld"), REPO)
        doc = {GAME: {"custom_tracks": [saphi], "required_entries": ["big-forest"]}}
        result = ctr_solo.apply_tracks(paths, doc, self.assets, [rows[tag(patch)]["id"]], [rows[tag(patch)]["id"]],
                                       page=True)
        entry, = result[GAME]["custom_tracks"]
        self.assertEqual(entry["files"], patch["files"])
        self.assertEqual(result[GAME]["required_entries"], ["big-forest"])
        # Without the page (or with the YAML's build still picked) the conflict is still refused.
        with self.assertRaises(ctr_solo.SoloError):
            ctr_solo.apply_tracks(paths, doc, self.assets, [rows[tag(patch)]["id"]], [], page=False)
        # Two builds whose tags collide cannot be told apart: one row stays.
        from unittest.mock import patch as mock_patch
        with mock_patch.object(ctr_solo, "_build_tag", return_value="0" * 32):
            listed = [row for row in ctr_solo.installed_tracks(paths, self.assets) if row["content_id"] == "big-forest"]
        self.assertEqual(len(listed), 1)

    def test_a_newer_cut_of_one_package_is_one_row(self):
        """PS2: two cuts of one package (one uuid and version, other files),
        the older still installed and named by an old room: Play Solo lists
        the newest install only, as the client's store scan folds them."""
        meta = ("metadata/xdelta-source.json", {"schema_version": 1, "provider": "xdelta", "patch_sha256": "b" * 64,
                                                 "bigfile_index": 5, "track_key": "cut-track"})
        old = self.install("cut-track", "1.0.0", "Cut Track", folder="cut-old", write_descriptor=False)
        new = self.install("cut-track", "1.0.0", "Cut Track", folder="cut-new", write_descriptor=False)
        new["uuid"] = old["uuid"]
        old_folder = self._store_build(old, "cut-old", meta)
        self._store_build(new, "cut-new", meta)
        os.utime(os.path.join(old_folder, "manifest.json"), (1_000_000, 1_000_000))
        rooms = os.path.join(self.solo, "rooms", "old-room")
        os.makedirs(rooms)
        with open(os.path.join(rooms, "room.json"), "w", encoding="utf-8") as handle:
            json.dump({"custom_tracks": [old]}, handle)
        with open(os.path.join(self.descriptors, "cut-track__1.0.0.json"), "w", encoding="utf-8") as handle:
            json.dump(new, handle)
        rows = [row for row in self.tracks() if row.get("content_id") == "cut-track"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], new["id"])
        self.assertEqual(rows[0]["build"], {f["role"]: f["sha256"] for f in new["files"]}["lev"][:16]
                         + {f["role"]: f["sha256"] for f in new["files"]}["vrm"][:16])
        paths = ctr_solo.Paths(self.work, self.solo, "", "")
        saved = {GAME: {"custom_tracks": [old]}}
        ctr_solo._check_saved_tracks(paths, self.assets, saved)
        os.rename(old_folder, os.path.join(self.work, "missing-cut"))
        with self.assertRaisesRegex(ctr_solo.SoloError, "Install the saved track"):
            ctr_solo._check_saved_tracks(paths, self.assets, saved)

    def test_one_build_keeps_its_plain_row_id(self):
        """PS2: with one build installed the row id stays the descriptor id;
        the build tag and origin are reported all the same."""
        track = self.install("solo-build", "1.0", "Solo Build")
        row, = [row for row in self.tracks() if row.get("content_id") == "solo-build"]
        self.assertEqual(row["id"], track["id"])
        self.assertEqual(row["origin"], {"kind": "local"})
        self.assertEqual(len(row["build"]), 32)

    def test_room_yaml_refuses_a_track_without_a_public_source(self):
        track = self.install("private-track", "1.0", "Private Track")
        events, code = self.call("save-room-yaml", "--assets", self.assets, "--track", track["id"])
        self.assertEqual(code, 2, events)
        self.assertIn("Private Track has no known public source", last(events)["message"])

    def test_shared_manifest_admission_fixture(self):
        for case, manifest, _, pin in manifest_cases():
            with self.subTest(case=case["name"]):
                self.assertEqual(ctr_solo._manifest_schema_valid(manifest, pin), case["accept"])

    def test_shared_store_accepts_data_paths_and_rejects_unknown_role(self):
        descriptor = self.install("fixture-track", "1.0.0", "Fixture Track")
        fixture = next(manifest for case, manifest, _, _ in manifest_cases() if case["name"] == "original paths")
        for pin in descriptor["files"]:
            source = next(entry for entry in fixture["files"] if entry["role"] == pin["role"])
            pin.update(sha256=source["sha256"], bytes=source["bytes"])
        with open(os.path.join(self.descriptors, "fixture-track__1.0.0.json"), "w", encoding="utf-8") as handle:
            json.dump(descriptor, handle)
        shutil.rmtree(os.path.join(self.assets, "tracks", "fixture-track"))
        store = os.path.join(self.assets, "tracks", "packages")
        for case, manifest, _, _ in manifest_cases():
            if case["name"] not in ("safe data paths", "unknown role"):
                continue
            manifest["package_uuid"] = descriptor["uuid"]
            blob = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            folder = os.path.join(store, hashlib.sha256(blob).hexdigest())
            for entry in manifest["files"]:
                target = os.path.join(folder, entry["path"])
                os.makedirs(os.path.dirname(target), exist_ok=True)
                data = {"lev": b"L" * 3000, "vrm": b"V" * 2000,
                        "race_settings": b"{}", "unknown": b"{}"}[entry["role"]]
                with open(target, "wb") as handle:
                    handle.write(data)
            with open(os.path.join(folder, "manifest.json"), "wb") as handle:
                handle.write(blob)
            with self.subTest(case=case["name"]):
                self.assertEqual(bool(self.tracks()), case["accept"])
            shutil.rmtree(folder)

    def test_time_trial_only_revision_is_visible_but_cannot_be_picked(self):
        track = self.install("fixture-trial", "1.0", "Fixture Trial")
        track["capabilities"].update(arcade=False, relic=False, ctr_tokens=False)
        track.pop("relic_targets")
        with open(os.path.join(self.descriptors, "fixture-trial__1.0.json"), "w", encoding="utf-8") as handle:
            json.dump(track, handle)
        row = self.tracks()[0]
        self.assertEqual(row["modes"], [])
        self.assertEqual(row["race_modes"], ["time_trial"])
        self.assertFalse(row["seed_usable"])
        events, code = self.call("validate", "--yaml", self.preset("quick.yaml"), "--assets", self.assets,
                                 "--track", track["id"])
        self.assertNotEqual(code, 0)
        self.assertIn("Time Trial only", last(events)["message"])

    def test_picked_tracks_go_into_the_options(self):
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        hill = self.install("fixture-hill", "1.0", "Fixture Hill")
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--name", "Solo",
                                 "--preset", "standard", "--assets", self.assets, "--track", loop["id"],
                                 "--track", hill["id"], "--guarantee", hill["id"], "--seed", "7")
        self.assertEqual(code, 0, events)
        result = last(events)
        self.assertEqual([d["id"] for d in result["custom_tracks"]], [loop["id"], hill["id"]])
        section = self.room_section(events)
        self.assertEqual(section["custom_tracks"], [loop, hill])
        self.assertEqual(section["required_entries"], ["fixture-hill"])
        self.assertEqual(section["death_link"], "off")
        self.assertEqual(section["item_box_count"], 3)
        with open(self.preset("standard.yaml"), encoding="utf-8") as preset:
            expected = yaml.safe_load(preset)[GAME]
        self.assertEqual(section, dict(expected, custom_tracks=[loop, hill], required_entries=["fixture-hill"],
                                       death_link_send=["follow_death_link"]))
        self.assertEqual(section["itemboxsanity"], 0)
        self.assertEqual(section["wumpasanity"], "off")
        # Its tracks are listed afterwards even without the descriptor files.
        shutil.rmtree(self.descriptors)
        self.assertEqual(sorted(t["source"] for t in self.tracks()), ["room", "room"])

    def test_every_start_takes_one_and_two_tracks_and_a_guaranteed_pad(self):
        """Probe the presets with standalone pads and two
        imported YAMLs (with and without their own content), seeds 1 and 2."""
        import yaml
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        hill = self.install("fixture-hill", "1.0", "Fixture Hill")
        plain = write_yaml(self.work, "plain.yaml", yaml.safe_dump(
            {"name": "Imported", "game": GAME, GAME: dict(oxide_goal="any_percent", death_link="off",
                                                          itemsanity=True, accessibility="full")}))
        planned = self.yaml_with_content("planned.yaml")
        starts = [self.preset(n) for n in ("quick.yaml", "standard.yaml", "full_adventure.yaml", "trophy_hunt.yaml",
                                           "relic_mix.yaml", "chaos_adventure.yaml")] + [plain, planned]
        picks = (([loop], []), ([loop], [loop]), ([loop, hill], [hill]), ([loop, hill], [loop, hill]))
        for source in starts:
            for picked, guaranteed in picks:
                for seed in ("1", "2"):
                    with self.subTest(start=os.path.basename(source), tracks=len(picked),
                                      guaranteed=len(guaranteed), seed=seed):
                        args = ["generate", "--yaml", source, "--assets", self.assets, "--seed", seed]
                        for d in picked:
                            args += ["--track", d["id"]]
                        for d in guaranteed:
                            args += ["--guarantee", d["id"]]
                        events, code = self.call(*args)
                        self.assertEqual(code, 0, events)

    def test_refusals(self):
        loop = self.install("fixture-loop", "2.1", "Fixture Loop")
        older = self.install("fixture-loop", "2.0", "Fixture Loop")
        events, code = self.call("validate", "--yaml", self.preset("quick.yaml"), "--assets", self.assets,
                                 "--track", loop["id"], "--track", older["id"])
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "track")
        self.assertIn("one version", last(events)["message"])
        events, code = self.call("validate", "--yaml", self.preset("quick.yaml"), "--assets", self.assets,
                                 "--track", "package/not-here/1.0")
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "track")
        events, code = self.call("validate", "--yaml", self.preset("quick.yaml"), "--assets", self.assets,
                                 "--guarantee", loop["id"])
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "track")

    def test_no_track_leaves_the_preset_alone(self):
        import yaml
        events, code = self.call("generate", "--yaml", self.preset("quick.yaml"), "--name", "Solo",
                                 "--assets", self.assets)
        self.assertEqual(code, 0, events)
        with open(os.path.join(self.solo, "rooms", last(events)["room_id"], "player.yaml"),
                  encoding="utf-8") as handle:
            self.assertNotIn("custom_tracks", yaml.safe_load(handle)[GAME])


class TestDeathLink(SoloTestCase):
    """DeathLink is off in every solo seed, whatever a YAML says."""

    def slot_options(self, room_id: str) -> dict:
        import pickle
        import zipfile
        import zlib
        room = os.path.join(self.solo, "rooms", room_id)
        name = next(n for n in os.listdir(room) if n.startswith("AP_"))
        with zipfile.ZipFile(os.path.join(room, name)) as archive:
            data = archive.read(next(n for n in archive.namelist() if n.endswith(".archipelago")))
        return pickle.loads(zlib.decompress(data[1:]))["slot_data"][1]["ctr_options"]

    def check(self, body: str, seed: str) -> None:
        import yaml
        source = write_yaml(self.work, "dl.yaml", f"name: Solo\ngame: {GAME}\n" + body)
        events, code = self.call("generate", "--yaml", source, "--seed", seed)
        self.assertEqual(code, 0, events)
        room_id = last(events)["room_id"]
        options = self.slot_options(room_id)
        self.assertEqual(options.get("death_link", 0), 0, options)
        self.assertEqual(options.get("death_link_send", 0), 0, options)
        with open(os.path.join(self.solo, "rooms", room_id, "player.yaml"), encoding="utf-8") as handle:
            section = yaml.safe_load(handle)[GAME]
        self.assertEqual((section["death_link"], section["death_link_send"]), ("off", ["follow_death_link"]))

    def test_an_imported_yaml_cannot_turn_it_on(self):
        for seed, body in enumerate((
                f"{GAME}:\n  death_link: race_loss\n",
                f"{GAME}:\n  death_link: mask_reset\n  death_link_send: [mask_grab, weapon_hit, race_loss]\n",
                f"{GAME}:\n  death_link: \"off\"\n  death_link_send: [race_loss]\n",
                f"{GAME}:\n  death_link: {{race_loss: 1, weapon_hit: 1}}\n",
                # A trigger sets it after the YAML's own value is read.
                f"{GAME}:\n  oxide_goal: any_percent\n  triggers:\n    - option_name: oxide_goal\n"
                f"      option_result: any_percent\n      options:\n        {GAME}:\n"
                "          death_link: race_loss\n          death_link_send: [race_loss]\n"), start=1):
            with self.subTest(body=body):
                self.check(body, str(seed))

    def test_a_set_option_cannot_turn_it_on(self):
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--set", "death_link=race_loss",
                                 "--seed", "9")
        self.assertEqual(code, 0, events)
        self.assertEqual(self.slot_options(last(events)["room_id"]).get("death_link", 0), 0)


class TestRefusals(SoloTestCase):
    def check(self, text: str, kind: str, **expect):
        path = write_yaml(self.work, "in.yaml", text)
        events, code = self.call("validate", "--yaml", path)
        self.assertNotEqual(code, 0, events)
        result = last(events)
        self.assertEqual(result["event"], "error")
        self.assertEqual(result["kind"], kind, result)
        for key, value in expect.items():
            self.assertEqual(result.get(key), value, result)
        return result

    def test_other_game(self):
        self.check("name: A\ngame: A Link to the Past\nA Link to the Past: {}\n", "game")

    def test_duplicate_player_names(self):
        self.check("name: A\ngame: Crash Team Racing\n---\nname: a\ngame: Crash Team Racing\n", "players")

    def test_an_empty_extra_document(self):
        self.check("name: A\ngame: Crash Team Racing\n---\n", "players")

    def test_weighted_game_with_zero_weight_for_another(self):
        path = write_yaml(self.work, "in.yaml",
                          "name: A\ngame:\n  Crash Team Racing: 1\n  Other Game: '0'\nCrash Team Racing: {}\n")
        events, code = self.call("validate", "--yaml", path)
        self.assertEqual(code, 0, events)

    def test_broken_syntax_has_a_line(self):
        result = self.check("name: A\ngame: Crash Team Racing\nCrash Team Racing:\n  oxide_goal: [\n", "yaml")
        self.assertIsNotNone(result.get("line"))

    def test_requires_mismatch(self):
        result = self.check("name: A\ngame: Crash Team Racing\nrequires:\n  version: 0.6.7\n  game:\n"
                            "    Crash Team Racing: 99.0.0\nCrash Team Racing: {}\n", "option")
        self.assertIn("99.0.0", result["message"])

    def test_apworld_hash_mismatch(self):
        events, code = self.call("--apworld-sha256", "0" * 64, "describe")
        self.assertNotEqual(code, 0)
        self.assertEqual(last(events)["kind"], "runtime")

    def test_import_room_rejects_non_room(self):
        path = write_yaml(self.work, "AP_fake.zip", "not a zip")
        events, code = self.call("import-room", path)
        self.assertNotEqual(code, 0)
        self.assertIn(last(events)["kind"], ("room", "internal"))


class TestIsolation(SoloTestCase):
    def snapshot(self, folder: str) -> dict:
        result = {}
        for root, _, files in os.walk(folder):
            for name in files:
                full = os.path.join(root, name)
                result[os.path.relpath(full, folder)] = os.path.getmtime(full)
        return result

    def test_only_generic_and_ctr_load_and_nothing_outside_solo_is_written(self):
        # A global Archipelago home with another world and a stray world in ap-home.
        global_worlds = os.path.join(self.home, ".local", "share", "Archipelago", "worlds")
        os.makedirs(global_worlds)
        shutil.copyfile(os.path.join(self.client, "ctr.apworld"), os.path.join(global_worlds, "ctr.apworld"))
        with open(os.path.join(global_worlds, "broken.apworld"), "wb") as handle:
            handle.write(b"PK\x05\x06" + b"\0" * 18)
        stray = os.path.join(self.solo, "ap-home", "worlds")
        os.makedirs(stray)
        with open(os.path.join(stray, "other.apworld"), "wb") as handle:
            handle.write(b"junk")
        before_client = self.snapshot(self.client)
        before_home = self.snapshot(self.home)
        guard = ("import socket\n"
                 "_c = socket.socket.connect\n"
                 "def _guard(self, address):\n"
                 "    if isinstance(address, tuple) and address[0] not in ('127.0.0.1', 'localhost', '::1'):\n"
                 "        raise AssertionError('outbound connection to %r' % (address,))\n"
                 "    return _c(self, address)\n"
                 "socket.socket.connect = _guard\n"
                 "socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(AssertionError('outbound'))\n")
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), prelude=guard)
        self.assertEqual(code, 0, events)
        self.assertEqual(os.listdir(stray), ["ctr.apworld"])
        self.assertEqual(self.snapshot(self.client), before_client)
        self.assertEqual(self.snapshot(self.home), before_home)


class TestServerPort(unittest.IsolatedAsyncioTestCase):
    ports = (38301, 38320)

    def setUp(self):
        from unittest.mock import AsyncMock, Mock, patch
        self.start = AsyncMock()
        self.sock = Mock()
        self.sock.getsockname.return_value = ("127.0.0.1", 55001)
        self.probe = self.enterContext(patch.object(ctr_solo, "port_answers", return_value=False))
        self.listen = self.enterContext(patch.object(ctr_solo, "_listen_socket"))
        self.listen.side_effect = lambda port: self.sock if port == 0 else None

    async def test_windows_uses_same_socket_after_full_range(self):
        server, port, dynamic = await ctr_solo._start_local_server(self.ports, self.start, windows=True)
        self.assertEqual((server, port, dynamic), (self.start.return_value, 55001, True))
        self.assertEqual([c.args[0] for c in self.listen.call_args_list], [*range(38301, 38321), 0])
        self.assertEqual(self.probe.call_count, 20)
        self.start.assert_awaited_once_with(sock=self.sock)
        self.sock.close.assert_not_called()

    async def test_first_free_fixed_port_wins(self):
        self.probe.side_effect = [True, False]
        self.listen.side_effect = None
        self.listen.return_value = self.sock
        self.sock.getsockname.return_value = ("127.0.0.1", 38302)
        _, port, dynamic = await ctr_solo._start_local_server(self.ports, self.start, windows=True)
        self.assertEqual((port, dynamic), (38302, False))
        self.listen.assert_called_once_with(38302)

    async def test_linux_and_explicit_test_ranges_stay_fixed(self):
        for ports, windows in [(self.ports, False), ((42001, 42002), True)]:
            with self.assertRaises(ctr_solo.SoloError):
                await ctr_solo._start_local_server(ports, self.start, windows=windows)
        self.start.assert_not_awaited()

    async def test_bad_socket_or_failed_server_releases_port(self):
        for address in [("0.0.0.0", 55001), ("127.0.0.1", 49151), ("127.0.0.1", 65536)]:
            self.sock.getsockname.return_value = address
            with self.assertRaises(ctr_solo.SoloError):
                await ctr_solo._start_local_server(self.ports, self.start, windows=True)
        self.start.assert_not_awaited()
        self.sock.getsockname.return_value = ("127.0.0.1", 49152)
        self.start.side_effect = OSError("listener closed")
        with self.assertRaises(ctr_solo.SoloError):
            await ctr_solo._start_local_server(self.ports, self.start, windows=True)
        self.assertEqual(self.sock.close.call_count, 4)


class TestServe(SoloTestCase):
    def test_goal_releases_to_unloaded_player_after_restart(self):
        import asyncio
        import websockets
        with open(self.preset("quick.yaml"), encoding="utf-8") as handle:
            import yaml
            template = yaml.safe_load(handle)
        source = os.path.join(self.work, "two.yaml")
        with open(source, "w", encoding="utf-8") as handle:
            yaml.safe_dump_all([dict(template, name=n) for n in ("Dingodile", "Nash")], handle)
        events, code = self.call("generate", "--yaml", source, "--seed", "1234")
        self.assertEqual(code, 0, events)
        room = last(events)
        base = free_ports(2)

        async def finish(ready, expect_delivery):
            async with websockets.connect(f"ws://127.0.0.1:{ready['port']}") as ws:
                await ws.recv()
                await ws.send(json.dumps([{"cmd": "Connect", "game": GAME, "name": ready["slot"],
                                           "password": "", "uuid": "test", "items_handling": 7, "tags": [],
                                           "version": {"major": 0, "minor": 6, "build": 7, "class": "Version"},
                                           "slot_data": False}]))
                connected = delivered = False
                while not (connected and (delivered or not expect_delivery)):
                    for msg in json.loads(await asyncio.wait_for(ws.recv(), 10)):
                        connected |= msg["cmd"] == "Connected"
                        if msg["cmd"] == "ReceivedItems":
                            delivered |= any(item["player"] == 1 for item in msg["items"])
                await ws.send(json.dumps([{"cmd": "StatusUpdate", "status": 30}]))
                while True:
                    if any(m.get("type") == "Goal" for m in json.loads(await asyncio.wait_for(ws.recv(), 10))):
                        return

        for index, name in enumerate(("Dingodile", "Nash")):
            proc, ready = self.start(room["room_id"], base, base + 1, player=name)
            try:
                self.assertEqual(ready["event"], "ready", ready)
                asyncio.run(finish(ready, expect_delivery=bool(index)))
                proc.kill()
                proc.wait(10)
            finally:
                if proc.poll() is None:
                    proc.kill()
            listed = last(self.call("list")[0])["rooms"][0]
            self.assertEqual([s["goal"] for s in listed["slots"]], [True, bool(index)])
            self.assertEqual(listed["done"], bool(index))
            self.assertEqual(listed["slots"][index]["checks_done"], listed["slots"][index]["locations_total"])

    def test_named_self_multiworld(self):
        names = ["Coco", "Polar", "Pura", "Crash"]
        path = os.path.join(self.work, "players.json")
        ctr_solo.write_json_atomic(path, [{"name": n, "yaml": self.preset("quick.yaml")} for n in names])
        events, code = self.call("generate", "--players-file", path, "--seed", "1234")
        self.assertEqual(code, 0, events)
        room = last(events)
        self.assertEqual([s["name"] for s in room["slots"]], names)
        self.assertEqual([s["slot_id"] for s in room["slots"]], [1, 2, 3, 4])
        source = os.path.join(self.solo, "rooms", room["room_id"], room["room_file"])
        events, code = run(self.client, "import-room", source, solo=os.path.join(self.work, "other"), home=self.home)
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["slots"], room["slots"])
        base = free_ports(2)
        proc, ready = self.start(room["room_id"], base, base + 1, player="Polar")
        try:
            self.assertEqual((ready["slot"], ready["slot_id"], ready["player_count"]), ("Polar", 2, 4))
            self.assertEqual(ready["slots"], room["slots"])
            self.check_location(ready)
            proc.stdin.write("/exit\n")
            proc.stdin.flush()
            self.assertEqual(proc.wait(15), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
        listed = last(self.call("list")[0])["rooms"][0]
        self.assertEqual([p["checks_done"] for p in listed["slots"]], [0, 1, 0, 0])
        self.assertFalse(listed["done"])

    def test_older_room_has_one_selectable_player(self):
        room = self.generate_room()
        path = os.path.join(self.solo, "rooms", room["room_id"], "room.json")
        meta = ctr_solo.read_json(path)
        del meta["slots"]
        ctr_solo.write_json_atomic(path, meta)
        listed = last(self.call("list")[0])["rooms"][0]
        self.assertEqual(listed["slots"], [{"name": "Solo", "slot_id": 1,
                         "locations_total": room["locations_total"], "goal": False, "checks_done": 0}])
        events, code = self.call("serve", "--room", room["room_id"], "--player", "Missing")
        self.assertEqual((code, last(events)["kind"]), (2, "player"))
        for field in ("slot", "slot_id", "locations_total"):
            changed = dict(meta)
            del changed[field]
            ctr_solo.write_json_atomic(path, changed)
            events, code = self.call("serve", "--room", room["room_id"], "--player", "Missing")
            self.assertEqual((code, last(events)["kind"]), (2, "room"))

    def generate_room(self) -> dict:
        events, code = self.call("generate", "--yaml", self.preset("standard.yaml"), "--name", "Solo")
        self.assertEqual(code, 0, events)
        return last(events)

    def start(self, room_id: str, first: int, last_port: int,
              password: str | None = None, player: str | None = None) -> tuple[subprocess.Popen, dict]:
        script = os.path.join(self.client, "solo-runtime", "test_entry.py")
        extra = ["--password", password] if password else []
        if player:
            extra += ["--player", player]
        proc = subprocess.Popen([sys.executable, "-I", script, "--solo", self.solo, "serve", "--room", room_id,
                                 "--game-pid", str(os.getpid()), "--port-first", str(first),
                                 "--port-last", str(last_port)] + extra,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, env=env(self.home))
        line = []
        reader = threading.Thread(target=lambda: line.append(proc.stdout.readline()), daemon=True)
        reader.start()
        reader.join(60)
        if not line:
            proc.kill()
            self.fail("the server did not answer within 60 seconds")
        return proc, json.loads(line[0])

    def try_connect(self, ready: dict, password: str) -> str:
        """The first reply command to a Connect with this password."""
        import asyncio
        import websockets

        async def go():
            async with websockets.connect(f"ws://127.0.0.1:{ready['port']}") as ws:
                json.loads(await ws.recv())
                await ws.send(json.dumps([{"cmd": "Connect", "game": GAME, "name": ready["slot"],
                                           "password": password, "uuid": "test",
                                           "version": {"major": 0, "minor": 6, "build": 7, "class": "Version"},
                                           "items_handling": 7, "tags": [], "slot_data": False}]))
                return json.loads(await ws.recv())[0]["cmd"]

        return asyncio.run(go())

    def check_location(self, ready: dict) -> int:
        import asyncio
        import websockets

        async def go():
            async with websockets.connect(f"ws://127.0.0.1:{ready['port']}") as ws:
                info = json.loads(await ws.recv())[0]
                self.assertEqual(info["seed_name"], ready["seed_name"])
                await ws.send(json.dumps([{"cmd": "Connect", "game": GAME, "name": ready["slot"],
                                           "password": ready["password"], "uuid": "test",
                                           "version": {"major": 0, "minor": 6, "build": 7, "class": "Version"},
                                           "items_handling": 7, "tags": [], "slot_data": False}]))
                connected = [m for m in json.loads(await ws.recv()) if m["cmd"] == "Connected"][0]
                location = connected["missing_locations"][0]
                await ws.send(json.dumps([{"cmd": "LocationChecks", "locations": [location]}]))
                for _ in range(10):
                    msgs = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    if any(m["cmd"] == "RoomUpdate" and location in m.get("checked_locations", []) for m in msgs):
                        return location
                self.fail("check was not confirmed")

        return asyncio.run(go())

    def read_save(self, room: dict) -> dict:
        from Utils import restricted_loads
        folder = os.path.join(self.solo, "rooms", room["room_id"])
        path = os.path.join(folder, os.path.splitext(room["room_file"])[0] + ".apsave")
        with open(path, "rb") as handle:
            return restricted_loads(zlib.decompress(handle.read()))

    def test_check_survives_a_killed_server_and_occupied_port_is_skipped(self):
        room = self.generate_room()
        base = free_ports(3)
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", base))
        blocker.listen(1)
        try:
            proc, ready = self.start(room["room_id"], base, base + 2)
            try:
                self.assertEqual(ready["event"], "ready", ready)
                self.assertEqual(ready["port"], base + 1)
                lock = os.path.join(self.solo, "rooms", room["room_id"], "session.lock")
                self.assertTrue(os.path.isfile(lock))
                location = self.check_location(ready)
                # The check must already be on disk: kill without a chance to save.
                proc.kill()
                proc.wait(10)
            finally:
                if proc.poll() is None:
                    proc.kill()
        finally:
            blocker.close()
        save = self.read_save(room)
        self.assertIn(location, save["location_checks"][(0, 1)])
        # A stale lock (dead PID) does not block the next start; a live one does.
        proc, ready = self.start(room["room_id"], base, base + 2)
        try:
            self.assertEqual(ready["event"], "ready", ready)
            events, code = self.call("serve", "--room", room["room_id"])
            self.assertEqual(last(events)["kind"], "running")
            listing = last(self.call("list")[0])
            self.assertEqual(listing["rooms"][0]["checks_done"], 1)
            self.assertTrue(listing["rooms"][0]["running"])
            proc.stdin.write("/save\n/exit\n")
            proc.stdin.flush()
            tail = [json.loads(line) for line in proc.stdout.read().splitlines() if line.strip()]
            self.assertEqual(tail[-1], {"event": "stopped", "reason": "exit"})
            self.assertEqual(proc.wait(10), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertTrue(os.path.isfile(os.path.join(self.solo, "rooms", room["room_id"],
                                                    os.path.splitext(room["room_file"])[0] + ".apsave.bak")))
        self.assertFalse(os.path.exists(os.path.join(self.solo, "rooms", room["room_id"], "session.lock")))

    def test_password_is_required_even_after_a_save(self):
        room = self.generate_room()
        base = free_ports(3)
        for _ in range(2):  # the second start loads the save written by the first
            proc, ready = self.start(room["room_id"], base, base + 2, "test-room-password")
            try:
                self.assertEqual(ready["event"], "ready", ready)
                self.assertEqual(ready["password"], "test-room-password")
                self.assertEqual(self.try_connect(ready, ""), "ConnectionRefused")
                self.assertEqual(self.try_connect(ready, "wrong"), "ConnectionRefused")
                self.assertEqual(self.try_connect(ready, ready["password"]), "Connected")
                proc.stdin.write("/exit\n")
                proc.stdin.flush()
                self.assertEqual(proc.wait(15), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_default_has_no_password_even_after_a_passworded_save(self):
        room = self.generate_room()
        base = free_ports(3)
        # A password from an earlier session must not silently come back.
        for password in ("old-room-password", None, None):
            proc, ready = self.start(room["room_id"], base, base + 2, password)
            try:
                self.assertEqual(ready["event"], "ready", ready)
                self.assertEqual(ready["password"], password or "")
                self.assertEqual(self.try_connect(ready, password or ""), "Connected")
                proc.stdin.write("/exit\n")
                proc.stdin.flush()
                self.assertEqual(proc.wait(15), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_damaged_save_is_restored_from_the_backup_or_refused(self):
        room = self.generate_room()
        base = free_ports(3)
        folder = os.path.join(self.solo, "rooms", room["room_id"])
        save = os.path.join(folder, os.path.splitext(room["room_file"])[0] + ".apsave")
        proc, ready = self.start(room["room_id"], base, base + 2)
        try:
            self.check_location(ready)
            proc.stdin.write("/exit\n")
            proc.stdin.flush()
            proc.wait(15)
        finally:
            if proc.poll() is None:
                proc.kill()
        # Second start makes the .bak from the good save; then damage the save.
        proc, ready = self.start(room["room_id"], base, base + 2)
        proc.stdin.write("/exit\n")
        proc.stdin.flush()
        proc.wait(15)
        with open(save, "wb") as handle:
            handle.write(b"not a save")
        proc, ready = self.start(room["room_id"], base, base + 2)
        try:
            self.assertEqual(ready["event"], "ready", ready)
            proc.stdin.write("/exit\n")
            proc.stdin.flush()
            proc.wait(15)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertEqual(len(self.read_save(room)["location_checks"][(0, 1)]), 1)
        self.assertTrue(any(n.startswith(os.path.basename(save) + ".damaged-") for n in os.listdir(folder)))
        # Both damaged: refused, nothing overwritten.
        for path in (save, save + ".bak"):
            with open(path, "wb") as handle:
                handle.write(b"broken")
        events, code = self.call("serve", "--room", room["room_id"], "--port-first", str(base),
                                 "--port-last", str(base + 2))
        self.assertEqual(last(events)["kind"], "save")

    def test_one_server_per_room_and_production_port_range(self):
        room = self.generate_room()
        base = free_ports(3)
        proc, ready = self.start(room["room_id"], base, base + 2)
        try:
            self.assertEqual(ready["event"], "ready", ready)
            events, code = self.call("serve", "--room", room["room_id"], "--port-first", str(base),
                                     "--port-last", str(base + 2))
            self.assertEqual(last(events)["kind"], "running")
        finally:
            proc.kill()
            proc.wait(10)
        script = os.path.join(self.client, "solo-runtime", "ctr_solo.py")
        no_hook = env(self.home)
        no_hook["CTR_SOLO_TEST_PORTS"] = "1"  # legacy environment hook must have no effect
        out = subprocess.run([sys.executable, "-I", script, "--solo", self.solo, "serve", "--room", room["room_id"],
                              "--port-first", "39000", "--port-last", "39000"],
                             capture_output=True, text=True, timeout=120, env=no_hook)
        self.assertEqual(json.loads(out.stdout.splitlines()[-1])["kind"], "ports")

    def test_simultaneous_starts_serve_once(self):
        room = self.generate_room()
        base = free_ports(6)
        script = os.path.join(self.client, "solo-runtime", "test_entry.py")
        procs = [subprocess.Popen([sys.executable, "-I", script, "--solo", self.solo, "serve", "--room",
                                   room["room_id"], "--port-first", str(base), "--port-last", str(base + 5)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, env=env(self.home)) for _ in range(4)]
        try:
            firsts = [json.loads(p.stdout.readline()) for p in procs]
            kinds = sorted(e.get("kind", e["event"]) for e in firsts)
            self.assertEqual(kinds, ["ready", "running", "running", "running"], firsts)
        finally:
            for p in procs:
                p.kill()
                p.wait(10)

    def test_a_failed_save_is_retried(self):
        if os.name == "nt" or os.geteuid() == 0:
            self.skipTest("needs a POSIX folder the test can make read-only")
        room = self.generate_room()
        base = free_ports(3)
        folder = os.path.join(self.solo, "rooms", room["room_id"])
        proc, ready = self.start(room["room_id"], base, base + 2)
        try:
            os.chmod(folder, 0o555)  # the check's save fails
            location = self.check_location(ready)
            os.chmod(folder, 0o755)  # storage recovers; the saver retries
            deadline = time.time() + 15
            while time.time() < deadline:
                try:
                    if location in self.read_save(room)["location_checks"].get((0, 1), ()):
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            proc.kill()  # no exit save: the retry alone must have written it
            proc.wait(10)
        finally:
            os.chmod(folder, 0o755)
            if proc.poll() is None:
                proc.kill()
        self.assertIn(location, self.read_save(room)["location_checks"][(0, 1)])

    def test_room_json_cannot_point_outside_the_room(self):
        room = self.generate_room()
        meta_path = os.path.join(self.solo, "rooms", room["room_id"], "room.json")
        with open(meta_path, encoding="utf-8") as handle:
            meta = json.load(handle)
        meta["room_file"] = "../../" + meta["room_file"]
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump(meta, handle)
        base = free_ports(3)
        events, code = self.call("serve", "--room", room["room_id"], "--port-first", str(base),
                                 "--port-last", str(base + 2))
        self.assertEqual(last(events)["kind"], "room")

    def test_closed_stdin_stops_the_server(self):
        room = self.generate_room()
        base = free_ports(3)
        proc, ready = self.start(room["room_id"], base, base + 2)
        try:
            self.assertEqual(ready["event"], "ready", ready)
            proc.stdin.close()
            self.assertEqual(proc.wait(15), 0)
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_import_room_and_duplicate(self):
        room = self.generate_room()
        source = os.path.join(self.solo, "rooms", room["room_id"], room["room_file"])
        copy = os.path.join(self.work, room["room_file"])
        shutil.copyfile(source, copy)
        other = os.path.join(self.work, "solo2")
        events, code = run(self.client, "import-room", copy, solo=other, home=self.home)
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["origin"], "imported")
        self.assertEqual(last(events)["room_id"], room["room_id"])
        events, code = run(self.client, "import-room", copy, solo=other, home=self.home)
        self.assertEqual(last(events)["kind"], "exists")


class TestRoomFacts(unittest.TestCase):
    def test_room_facts_revalidate_archive(self):
        from unittest.mock import patch
        from NetUtils import NetworkSlot, SlotType
        wire = {"content_plan": {}, "schema_version": 20, "ctr_options": {"schema_version": 20, "content_plan": True}}
        data = {"slot_info": {i: NetworkSlot(f"CTR{i}", GAME, SlotType.player) for i in (1, 2)},
                "slot_data": {1: wire, 2: json.loads(json.dumps(wire))}, "seed_name": "same"}
        meta = ctr_solo.room_facts(data)
        with patch.object(ctr_solo, "room_file_path", return_value="sample"), patch.object(ctr_solo, "read_multidata", return_value=data):
            verify = ctr_solo.verify_room_players
            self.assertEqual(verify(".", meta), meta["slots"])
            for change in (dict(room_schema=19), dict(slots=meta["slots"][:1]), dict(seed_name="other")):
                with self.assertRaises(ctr_solo.SoloError):
                    verify(".", dict(meta, **change))
            second = data["slot_data"][2]
            for outer, inner, reason in ((18, 18, "0.3.0"), (19, 19, "0.3.0"), (20, 19, "inconsistent"),
                                         (21, 21, "unsupported"), (20, 20.0, "inconsistent")):
                second["schema_version"], second["ctr_options"]["schema_version"] = outer, inner
                with self.assertRaisesRegex(ctr_solo.SoloError, reason):
                    verify(".", meta)

    def test_player_limit_and_item_link_groups(self):
        from NetUtils import NetworkSlot, SlotType
        slots = {i: NetworkSlot(f"CTR{i}", GAME, SlotType.player) for i in range(1, 5)}
        data = {"slot_info": slots, "slot_data": {i: {"content_plan": {}, "schema_version": 20,
                "ctr_options": {"schema_version": 20, "content_plan": True}} for i in slots}}
        slots[5] = NetworkSlot("Linked racers", GAME, SlotType.group, (1, 2))
        self.assertEqual(len(ctr_solo.room_facts(data)["slots"]), 4)
        slots[5] = NetworkSlot("Too many", GAME, SlotType.player)
        with self.assertRaises(ctr_solo.SoloError) as raised:
            ctr_solo.room_facts(data)
        self.assertEqual(raised.exception.kind, "players")
        del slots[5]
        slots[2] = NetworkSlot("Other game", "Other", SlotType.player)
        with self.assertRaises(ctr_solo.SoloError) as raised:
            ctr_solo.room_facts(data)
        self.assertEqual(raised.exception.kind, "game")


class TestImportRoom(SoloTestCase):
    def test_a_room_without_a_content_plan_is_refused(self):
        import pickle
        import zipfile
        import zlib
        events, code = self.call("generate", "--yaml", self.preset("quick.yaml"), "--seed", "1")
        self.assertEqual(code, 0, events)
        room = os.path.join(self.solo, "rooms", last(events)["room_id"])
        name = next(n for n in os.listdir(room) if n.startswith("AP_"))
        with zipfile.ZipFile(os.path.join(room, name)) as archive:
            inner = next(n for n in archive.namelist() if n.endswith(".archipelago"))
            data = archive.read(inner)
        multidata = pickle.loads(zlib.decompress(data[1:]))
        del multidata["slot_data"][1]["content_plan"]
        old = os.path.join(self.work, "old.archipelago")
        with open(old, "wb") as handle:
            handle.write(data[:1] + zlib.compress(pickle.dumps(multidata)))
        events, code = self.call("import-room", old)
        self.assertNotEqual(code, 0, events)
        self.assertEqual(last(events)["message"], "This room was made with v0.2.x. Play it on the v0.2.4 client.")


class TestLinks(SoloTestCase):
    def test_a_linked_solo_folder_is_refused(self):
        outside = os.path.join(self.work, "outside-solo")
        os.makedirs(outside)
        os.symlink(outside, self.solo)
        events, code = self.call("describe")
        self.assertEqual(last(events)["kind"], "runtime")
        self.assertEqual(os.listdir(outside), [])

    def test_a_linked_ap_home_gets_nothing_created(self):
        outside = os.path.join(self.work, "outside-home")
        os.makedirs(outside)
        os.makedirs(self.solo)
        os.symlink(outside, os.path.join(self.solo, "ap-home"))
        events, code = self.call("describe")
        self.assertEqual(last(events)["kind"], "runtime")
        self.assertEqual(os.listdir(outside), [])

    def test_a_linked_worlds_folder_is_refused(self):
        outside = os.path.join(self.work, "global-worlds")
        os.makedirs(outside)
        keep = os.path.join(outside, "other.apworld")
        with open(keep, "wb") as handle:
            handle.write(b"someone else's world")
        os.makedirs(os.path.join(self.solo, "ap-home"))
        os.symlink(outside, os.path.join(self.solo, "ap-home", "worlds"))
        events, code = self.call("describe")
        self.assertEqual(last(events)["kind"], "runtime")
        self.assertTrue(os.path.isfile(keep))


class TestTmp(SoloTestCase):
    def test_a_new_job_clears_a_cancelled_generation(self):
        stale = os.path.join(self.solo, "tmp", "generate-stale")
        fresh = os.path.join(self.solo, "tmp", "generate-running")
        os.makedirs(stale)
        os.makedirs(fresh)
        with open(os.path.join(stale, "AP_x.zip"), "wb") as handle:
            handle.write(b"half")
        old = time.time() - 3600
        os.utime(stale, (old, old))
        events, code = self.call("validate", "--yaml", self.preset("standard.yaml"))
        self.assertEqual(code, 0, events)
        # Abandoned work goes; work young enough to belong to a live job stays.
        self.assertEqual(os.listdir(os.path.join(self.solo, "tmp")), ["generate-running"])
        self.assertEqual(os.listdir(os.path.join(self.solo, "rooms")), [])


class TestImportYaml(SoloTestCase):
    def test_short_keys_list_without_world_and_save_both_pairs(self):
        import yaml
        inbox = os.path.join(self.solo, "inbox")
        os.makedirs(inbox)
        path = write_yaml(inbox, "picks.yaml", yaml.safe_dump({
            "game": GAME, "name": "AppieCTR", GAME: {
                "custom_tracks": ["country-speedway"], "required_entries": ["country-speedway"],
                **ctr_solo.SOLO_FORCED}}))
        events, code = self.call("list")
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["inbox"][0]["name"], "AppieCTR")
        events, code = self.call("generate", "--yaml", path, "--seed", "391")
        self.assertEqual(code, 0, events)
        rooms = os.path.join(self.solo, "rooms")
        room, = os.listdir(rooms)
        with open(os.path.join(rooms, room, "player.yaml"), encoding="utf-8") as handle:
            section = yaml.safe_load(handle)[GAME]
        self.assertEqual(section["required_entries"], ["country-speedway"])
        track, = section["custom_tracks"]
        self.assertEqual((track["revision"], track["relic_revision"]), ("1.3.0", "1.3.1"))
        self.assertEqual(len(track["files"] + track["relic_files"]), 4)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(yaml.safe_load(handle)[GAME]["custom_tracks"], ["country-speedway"])

    def test_import_and_inbox_listing(self):
        os.makedirs(os.path.join(self.solo, "inbox"))
        shutil.copyfile(self.preset("quick.yaml"), os.path.join(self.solo, "inbox", "mine.yaml"))
        write_yaml(os.path.join(self.solo, "inbox"), "bad.yaml", "name: A\ngame: Other\n")
        listing = last(self.call("list")[0])
        inbox = {e["file"]: e for e in listing["inbox"]}
        self.assertEqual(inbox["mine.yaml"]["name"], "Player")
        self.assertIn("error", inbox["bad.yaml"])
        events, code = self.call("import-yaml", os.path.join(self.solo, "inbox", "mine.yaml"))
        self.assertEqual(code, 0, events)
        self.assertEqual(last(events)["file"], "mine.yaml")
        events, code = self.call("import-yaml", os.path.join(self.solo, "inbox", "mine.yaml"))
        self.assertTrue(last(events)["duplicate"])


if __name__ == "__main__":
    unittest.main()
