#!/usr/bin/env python3
"""CTR solo runtime wrapper (#89).

The native client starts this script with the bundled interpreter to generate
solo seeds and to host a private MultiServer for one solo room. It talks JSON
lines on stdout; everything else (Archipelago logging, prints) goes to stderr
or a log file.

Layout inside a client folder (see RUNTIME.txt for the pinned parts):

    <client>/ctr.apworld            the release world, the only one loaded
    <client>/solo-runtime/          this script, presets, overlay, the core
    <client>/solo/                  rooms, YAMLs, inbox, tracks and ap-home (writable)

Commands:
    list                      rooms, saved YAMLs, inbox YAMLs and presets
    tracks                    installed custom tracks a new seed can include
    describe                  options of the loaded world plus the overlay
    preview-pads --yaml F     preview pad capacity for each player without generating
    preview-pool --yaml F     count selected items and checks in one sample draw
    validate  --yaml F        roll the settings and run the option checks
    generate  --yaml F        generate a room into solo/rooms/<room id>/
    regenerate --room ID      roll a fresh solo room from that room's saved settings
                              (--track ID adds an installed custom track,
                              --guarantee ID gives it an Adventure pad)
    import-yaml   F           validate and keep a copy in solo/yamls/
    import-room   F           install a local room for 1 to 4 CTR players
    generate/validate --players-file F  read [{name, yaml}, ...] in player order
    serve --room ID           host one room on 127.0.0.1 until told to stop

The wrapper never reads the player's global Archipelago install: it points
Archipelago's user folder at solo/ap-home before importing anything and
checks that only the Generic and CTR worlds were loaded. It never opens an
outbound connection and always binds 127.0.0.1.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile

# The runtime folder is read-only to the runtime: never write .pyc files.
sys.dont_write_bytecode = True

GAME = "Crash Team Racing"
PROTOCOL = 1
#: slot_data.SLOT_DATA_SCHEMA of the paired apworld. Every slot of a room
#: must carry it before the room is installed or served.
ROOM_SCHEMA = 20
PORT_FIRST = 38301
PORT_LAST = 38320
HOST = "127.0.0.1"
ROOM_ID_HEX = 16
ALLOWED_GAMES = {"Archipelago", GAME}
#: Every player belongs to the same local user. Imported rooms keep their
#: slot data; the client also suppresses DeathLink during solo sessions.
SOLO_FORCED = {"death_link": "off", "death_link_send": ["follow_death_link"]}
#: The Custom Tracks page: a row is off, in the pool or guaranteed a pad.
PICK_POOL, PICK_OWN_PAD = 1, 2
CORTEX_ID = CORTEX_FOLDER = "cortex-vortex"
CUSTOM_CHAOS_MINIMUM = 3  # Six Trophy checks each. Two tracks leave no room for traps.

# The protocol stream. Everything else printed by Archipelago goes to stderr.
_PROTOCOL_OUT = sys.stdout
_last_phase = None


def emit(event: str, **fields) -> None:
    global _last_phase
    if event == "progress":
        if fields.get("phase") == _last_phase:
            return
        _last_phase = fields.get("phase")
    fields = {"event": event, **fields}
    _PROTOCOL_OUT.write(json.dumps(fields, sort_keys=True) + "\n")
    _PROTOCOL_OUT.flush()


class SoloError(Exception):
    """A refusal the client shows to the player. kind is machine readable."""

    def __init__(self, kind: str, message: str, **detail):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.detail = detail


# ---------------------------------------------------------------------------
# Paths and runtime identity


class Paths:
    def __init__(self, runtime: str, solo: str, apworld: str, core: str):
        self.runtime = os.path.abspath(runtime)
        self.solo = os.path.abspath(solo)
        self.apworld = os.path.abspath(apworld)
        self.core = os.path.abspath(core)
        self.ap_home = os.path.join(self.solo, "ap-home")
        self.rooms = os.path.join(self.solo, "rooms")
        self.yamls = os.path.join(self.solo, "yamls")
        self.inbox = os.path.join(self.solo, "inbox")
        self.tmp = os.path.join(self.solo, "tmp")
        self.tracks = os.path.join(self.solo, "tracks")
        self.presets = os.path.join(self.runtime, "presets")
        self.overlay = os.path.join(self.runtime, "options-overlay.json")
        self.track_folders = False  # see LooseTracks

    def ensure(self) -> None:
        # Parents before children, each checked before anything is created
        # inside it, so a link can never receive a new folder. The solo
        # folder itself must be a real folder in the client folder.
        if os.path.islink(self.solo):
            raise SoloError("runtime", f"The solo folder is a link: {self.solo}")
        os.makedirs(self.solo, exist_ok=True)
        for path in (self.ap_home, os.path.join(self.ap_home, "worlds"), self.rooms, self.yamls, self.inbox,
                     self.tmp, self.tracks):
            self.check_one(path)
            os.makedirs(path, exist_ok=True)
        self.check_inside()

    def check_one(self, path: str) -> None:
        root = os.path.realpath(self.solo)
        if os.path.islink(path) or (os.path.exists(path) and
                                    os.path.commonpath([root, os.path.realpath(path)]) != root):
            raise SoloError("runtime", f"A solo folder leads outside the solo folder: {path}")

    def check_inside(self) -> None:
        """The wrapper deletes and writes in these folders. A link that leads
        elsewhere (for example to a global Archipelago worlds folder) is
        refused before anything is touched."""
        root = os.path.realpath(self.solo)
        for path in (self.ap_home, self.rooms, self.yamls, self.inbox, self.tmp, self.tracks,
                     os.path.join(self.ap_home, "worlds")):
            real = os.path.realpath(path)
            if os.path.islink(path) or os.path.commonpath([root, real]) != root:
                raise SoloError("runtime", f"A solo folder leads outside the solo folder: {path}")

    def room_dir(self, room_id: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{%d}" % ROOM_ID_HEX, room_id or ""):
            raise SoloError("bad_room", f"Not a room id: {room_id!r}")
        path = os.path.join(self.rooms, room_id)
        if os.path.islink(path):
            raise SoloError("bad_room", "That solo room is a link, not a folder.", room_id=room_id)
        return path


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def runtime_manifest(runtime: str) -> dict:
    """RUNTIME.txt lines are `key: value`. Missing file means a dev checkout."""
    result = {}
    path = os.path.join(runtime, "RUNTIME.txt")
    if not os.path.isfile(path):
        return result
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            key, sep, value = line.partition(":")
            if sep and not line.startswith("#"):
                result[key.strip()] = value.strip()
    return result


def check_apworld(paths: Paths, expected: str | None) -> str:
    if not os.path.isfile(paths.apworld):
        raise SoloError("runtime", f"ctr.apworld is missing: {paths.apworld}")
    actual = sha256_file(paths.apworld)
    if expected is None:
        expected = runtime_manifest(paths.runtime).get("ctr.apworld sha256")
    if expected and actual != expected.lower():
        raise SoloError("runtime", "ctr.apworld does not match the solo runtime",
                        expected=expected.lower(), actual=actual)
    return actual


def write_json_atomic(path: str, data) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def read_json(path: str):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------------------
# Archipelago bootstrap


_archipelago_ready = False


def _redirect_stdout() -> None:
    # Archipelago and the world print freely. Keep stdout for the protocol.
    sys.stdout = sys.stderr


def bootstrap_core(paths: Paths, load_worlds: bool) -> None:
    """Import Archipelago from the bundled core with solo/ap-home as its user
    folder. load_worlds also loads the world registry and checks it."""
    global _archipelago_ready
    if not _archipelago_ready:
        # The bundled dependencies, then the core, ahead of anything else.
        site = os.path.join(paths.runtime, "site-packages")
        for folder in (site, paths.core):
            if os.path.isdir(folder) and folder not in sys.path:
                sys.path.insert(0, folder)
        _redirect_stdout()
        # NetUtils compiles _speedups through pyximport when Cython is around,
        # into the user's home. The runtime never compiles: use the pure
        # Python fallback.
        sys.modules["pyximport"] = None
        # Dependencies are bundled by the runtime builder. Disable the core's
        # updater before importing any module that calls it. RequirementsSet
        # additions consult _skip_update and can reset update_ran, so set both.
        import ModuleUpdate
        ModuleUpdate._skip_update = True
        ModuleUpdate.update_ran = True
        import Utils  # noqa: E402  (bundled core)
        if os.path.normcase(os.path.dirname(os.path.abspath(Utils.__file__))) != os.path.normcase(paths.core):
            raise SoloError("runtime", f"Archipelago was imported from {Utils.__file__}, not the solo runtime")
        Utils.local_path.cached_path = paths.core
        Utils.user_path.cached_path = paths.ap_home
        Utils.home_path.cached_path = paths.ap_home
        Utils.cache_path.cached_path = os.path.join(paths.ap_home, "cache")
        # Archipelago reads options.yaml / host.yaml from the working folder
        # first, and its output stage uses the system temp folder. Keep both
        # inside solo/.
        os.chdir(paths.ap_home)
        tempfile.tempdir = paths.tmp
        _archipelago_ready = True
    if load_worlds and "worlds" not in sys.modules:
        _stage_world(paths)
        import worlds  # noqa: F401,E402
        from worlds.AutoWorld import AutoWorldRegister
        loaded = set(AutoWorldRegister.world_types)
        if GAME not in loaded:
            from worlds import failed_world_loads
            raise SoloError("runtime", "Crash Team Racing did not load", failed=sorted(failed_world_loads))
        extra = loaded - ALLOWED_GAMES
        if extra:
            raise SoloError("runtime", "The solo runtime loaded other worlds", worlds=sorted(extra))


def _stage_world(paths: Paths) -> None:
    """ap-home/worlds holds exactly one file: a copy of the client's ctr.apworld.
    Archipelago scans that folder and the core's own worlds folder only."""
    folder = os.path.join(paths.ap_home, "worlds")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, "ctr.apworld")
    for entry in os.listdir(folder):
        full = os.path.join(folder, entry)
        if entry == "ctr.apworld":
            continue
        if os.path.isdir(full):
            shutil.rmtree(full)
        else:
            os.remove(full)
    if not os.path.isfile(target) or sha256_file(target) != sha256_file(paths.apworld):
        shutil.copyfile(paths.apworld, target + ".tmp")
        os.replace(target + ".tmp", target)


def world_class():
    from worlds.AutoWorld import AutoWorldRegister
    return AutoWorldRegister.world_types[GAME]


def world_version() -> str:
    return world_class().world_version.as_simple_string()


def ap_version() -> str:
    import Utils
    return Utils.__version__


# ---------------------------------------------------------------------------
# describe


def _option_kind(option) -> str:
    import Options
    for cls, name in ((Options.NamedRange, "named_range"), (Options.Range, "range"),
                      (Options.Toggle, "toggle"), (Options.TextChoice, "text_choice"),
                      (Options.Choice, "choice"), (Options.OptionSet, "set"),
                      (Options.OptionList, "list"), (Options.OptionCounter, "counter"),
                      (Options.OptionDict, "dict"), (Options.FreeText, "text")):
        if issubclass(option, cls):
            return name
    return "other"


RELIC_COUNTS_DOC = (
    "How many Sapphire, Gold and Platinum Relics the seed has, 0 to 18 each. "
    "Use Checks > Relic Time Checks to choose which times send checks. "
    "Changing these item counts leaves the checks unchanged. "
    "These are the base counts, so a pad or garage requirement can "
    "ask for them. Extra copies, Trophies, Keys, CTR Tokens and Gems are set "
    "in a YAML (Item Pool).")


def _clean_doc(text: str | None) -> str:
    import inspect
    return inspect.cleandoc(text or "").strip()


#: The one part of Item Pool the screen edits (A4-40): the base count of each
#: Relic tier, 0 to the 18 Relic Races of the original game. The rest of Item
#: Pool stays a YAML matter.
RELIC_ROW_MAX = 18


def _relic_tiers():
    from worlds.ctr import content_item_pool
    return content_item_pool.TIERS, content_item_pool.RELIC_DEFAULTS


def _weight_rows(name: str):
    """Number rows for a dict option the screen can edit (A3-22), or None.

    Trap keys, labels and the per-key maximum come from the world's own trap
    registry, never a hard-coded list, so a trap the world adds appears on
    the screen without a change here. Item Pool shows one row per Relic tier
    (A4-40), from the item pool code's own tier list."""
    if name == "item_pool":
        tiers, _ = _relic_tiers()
        return [{"key": tier, "label": f"{tier.title()} Relics"} for tier in tiers], RELIC_ROW_MAX
    if name != "trap_weights":
        return None
    try:
        from worlds.ctr import traps
    except ImportError:
        return None
    return ([{"key": entry.key, "label": entry.name} for entry in traps.TRAP_REGISTRY],
            traps.MAX_TRAP_WEIGHT)


def describe_option(name: str, option) -> dict:
    import Options
    kind = _option_kind(option)
    entry = {"name": name, "display_name": getattr(option, "display_name", name), "kind": kind,
             "doc": _clean_doc(option.__doc__)}
    default = option.default
    if name == "relic_time_checks":
        # Use the existing checklist protocol. Keep the public YAML a boolean mapping.
        entry["kind"] = "set"
        entry["default"] = _canonical(option, default, name=name)
        return entry
    if issubclass(option, Options.Choice):
        names = {}
        for key, value in option.options.items():
            names.setdefault(value, key)  # first spelling wins, aliases later
        entry["choices"] = [{"name": names[v], "value": v} for v in sorted(names)]
        if isinstance(default, int) and default in names:
            entry["default"] = names[default]
        else:
            entry["default"] = default
    elif issubclass(option, Options.Range):
        entry["range_start"] = option.range_start
        entry["range_end"] = option.range_end
        entry["default"] = default
        if issubclass(option, Options.NamedRange):
            entry["special_range_names"] = dict(option.special_range_names)
    elif issubclass(option, Options.Toggle):
        entry["default"] = bool(default)
    else:
        if isinstance(default, (set, frozenset)):
            default = sorted(default)
        try:
            json.dumps(default)
        except TypeError:
            default = repr(default)
        if name == "item_pool":
            # The screen's view of Item Pool is the three Relic counts, so its
            # default is theirs (18, 18, 0), not the option's empty mapping.
            default = dict(_relic_tiers()[1])
            entry["doc"] = RELIC_COUNTS_DOC
        entry["default"] = default
        keys = getattr(option, "valid_keys", None)
        if keys:
            entry["valid_keys"] = sorted(keys)
        rows = _weight_rows(name) if kind == "dict" else None
        if rows is not None:
            entry["weight_rows"], entry["weight_max"] = rows
    return entry


def _canonical(option, raw, order=(), name=None):
    """The value the options screen shows: choice name, bool, int, for a
    set its entries in checklist order (`order`), then any others sorted,
    and for a dict the default table overlaid with the YAML's entries."""
    import Options
    value = option.from_any(raw)
    if name == "relic_time_checks":
        return [tier for tier in _relic_tiers()[0] if value.value.get(tier, option.default[tier])]
    if isinstance(value, Options.Choice):
        return value.current_key
    if isinstance(value, Options.Toggle):
        return bool(value.value)
    if isinstance(value, Options.Range):
        return int(value.value)
    if isinstance(value, Options.OptionSet):
        entries = {str(entry) for entry in value.value}
        return [key for key in order if key in entries] + sorted(entries - set(order))
    if name == "item_pool" and isinstance(value, Options.OptionDict):
        # Item Pool on the screen (A4-40): the base count of each Relic tier,
        # the YAML's own number where it has a whole one, else the default.
        tiers, defaults = _relic_tiers()
        base = (value.value or {}).get("base")
        relics = base.get("relics") if isinstance(base, dict) else None
        relics = relics if isinstance(relics, dict) else {}
        out = {}
        for tier in tiers:
            count = relics.get(tier, defaults[tier])
            ok = type(count) is int or (isinstance(count, float) and count.is_integer())
            out[tier] = int(count) if ok else defaults[tier]
        return out
    if isinstance(value, Options.OptionDict):
        # A dict option (trap weights): the full table, so every row has a
        # number. A key the YAML leaves out keeps the option's default. An
        # entry that is no whole number (a YAML date, NaN, a nested mapping)
        # cannot be a row and is skipped: the row keeps the default, and
        # generating the untouched YAML refuses the value by name.
        merged = dict(option.default) if isinstance(option.default, dict) else {}
        for key, val in (value.value or {}).items():
            if isinstance(val, bool):
                continue
            try:
                # A float that is no whole number (1.9, NaN, .inf) is skipped
                # too, instead of truncating or raising into the fallback of
                # the whole table.
                if isinstance(val, float) and not val.is_integer():
                    continue
                merged[str(key)] = int(val)
            except (TypeError, ValueError, OverflowError):
                continue
        return merged
    return None


def _preview_unresolved(name: str, option, raw) -> bool:
    """Distinguish AP expressions from concrete values named random_*.

    OptionSet mappings are literal iterables of keys, not weighted choices.
    Cup Tracks and Team Mode also have a documented deterministic `random` alias
    which their from_text override handles before the generic Choice random expression.
    """
    import Options
    if isinstance(raw, (dict, list)):
        return bool(option.supports_weighting)
    if not isinstance(raw, str) or not raw.strip().lower().startswith("random"):
        return False
    text = raw.strip().lower()
    if issubclass(option, Options.Choice):
        if text in option.options or (name in ("cup_tracks", "team_mode") and text == "random"):
            return False
    return True


def overlay_values(yaml_path: str | None, overlay: dict) -> dict:
    """Values of the overlay's options in a YAML (or the defaults). A weighted
    or random value cannot be shown on the screen and falls back to the default."""
    hints = world_class().options_dataclass.type_hints
    section = {}
    if yaml_path:
        doc = read_player_yaml(yaml_path)
        section = doc.get(GAME) or {}
        if not isinstance(section, dict):
            section = {}
    from worlds.ctr.legacy_yaml import migrate_box_count
    section = migrate_box_count(dict(section))
    values = {}
    checklists = overlay.get("checklists", {})
    for group in overlay.get("groups", []):
        for name in group.get("options", []):
            option = hints.get(name)
            if option is None:
                continue
            order = [row[0] for row in checklists.get(name, [])]
            raw = section.get(name, option.default)
            if _preview_unresolved(name, option, raw):
                raw = option.default
            try:
                values[name] = _canonical(option, raw, order, name)
            except Exception:
                values[name] = _canonical(option, option.default, order, name)
    return values


def describe(paths: Paths, yaml_path: str | None = None) -> dict:
    cls = world_class()
    options = [describe_option(name, option)
               for name, option in cls.options_dataclass.type_hints.items()
               if name not in ("character_looks", "track_fill", "placed_track_letters")]
    overlay = load_overlay(paths)
    doc = read_player_yaml(yaml_path) if yaml_path else {}
    from worlds.ctr.legacy_yaml import migrate_box_count
    section = migrate_box_count(dict(_section(doc)))
    modified_at_roll = bool(doc.get("linked_options") or doc.get("triggers") or section.get("triggers"))
    unresolved = []
    for group in overlay.get("groups", []):
        for name in group.get("options", []):
            option = cls.options_dataclass.type_hints[name]
            raw = section.get(name, option.default)
            if modified_at_roll or _preview_unresolved(name, option, raw):
                unresolved.append(name)
    return {"game": GAME, "world_version": world_version(), "ap_version": ap_version(),
            "options": options, "overlay": overlay, "presets": list_presets(paths),
            "values": overlay_values(yaml_path, overlay), "unresolved": unresolved}


def load_overlay(paths: Paths) -> dict:
    if not os.path.isfile(paths.overlay):
        return {}
    overlay = read_json(paths.overlay)
    # Hint names come from the loaded world, including its registered custom
    # names. Keep the existing checklist protocol used by the client.
    cls = world_class()
    for name, registry in (("start_hints", cls.item_name_to_id),
                           ("start_location_hints", cls.location_name_to_id)):
        if name in overlay.get("checklists", {}):
            overlay["checklists"][name] = [[key] for key in sorted(registry)]
    return overlay


# ---------------------------------------------------------------------------
# YAML handling


def _load_yaml_documents(path: str) -> list:
    from Utils import parse_yamls
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8-sig")
    except UnicodeDecodeError as error:
        with open(path, "rb") as handle:
            line = handle.read()[:error.start].count(b"\n") + 1
        raise SoloError("yaml", "The YAML is not UTF-8 text.", file=os.path.basename(path), line=line)
    except OSError as error:
        raise SoloError("yaml", f"Could not read the YAML: {error}", file=os.path.basename(path))
    try:
        docs = list(parse_yamls(text))
    except Exception as error:  # yaml.MarkedYAMLError carries the line number
        mark = getattr(error, "problem_mark", None)
        line = mark.line + 1 if mark is not None else None
        raise SoloError("yaml", f"The YAML could not be read: {error}",
                        file=os.path.basename(path), line=line)
    return docs


def _weight(value) -> int:
    """A weight as Archipelago reads it (int of the value); unreadable is 0."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def read_player_yaml(path: str) -> dict:
    """One document, one CTR player. Returns the document."""
    return _single_player_document(_load_yaml_documents(path), path)


def _single_player_document(docs: list, path: str) -> dict:
    if not docs or all(doc is None for doc in docs):
        raise SoloError("yaml", "The YAML is empty.", file=os.path.basename(path))
    if len(docs) > 1:
        raise SoloError("players", "Select a single-player YAML for each player.",
                        file=os.path.basename(path), documents=len(docs))
    return _player_document(docs[0], path)


def _player_document(doc, path: str) -> dict:
    if not isinstance(doc, dict):
        raise SoloError("yaml", "The YAML is not a player settings file.", file=os.path.basename(path))
    game = doc.get("game")
    games = [k for k, v in game.items() if _weight(v) > 0] if isinstance(game, dict) else [game]
    if games != [GAME]:
        raise SoloError("game", f"This YAML is for {', '.join(map(str, games)) or 'no game'}, not {GAME}.",
                        file=os.path.basename(path))
    if not str(doc.get("name") or "").strip():
        raise SoloError("yaml", "The YAML has no player name.", file=os.path.basename(path))
    return doc


def _expand_track_keys(section: dict, path: str):
    """Resolve shorthand only when the world is loaded, never during inbox listing."""
    tracks = section.get("custom_tracks") if isinstance(section, dict) else None
    if isinstance(tracks, str) or (isinstance(tracks, list) and any(isinstance(t, str) for t in tracks)):
        from Options import OptionError
        try:
            expanded = _world_module("Options").CustomTracks.from_any(tracks).value
        except OptionError as exc:
            raise SoloError("yaml", str(exc), file=os.path.basename(path)) from exc
        # Preserve the spelling of existing full descriptors during Solo edits.
        if isinstance(tracks, list):
            expanded = [pin if isinstance(t, str) else t for t, pin in zip(tracks, expanded)]
        section["custom_tracks"] = expanded


def _is_relic_table(value) -> bool:
    """The screen's Item Pool value (A4-40): a flat table of Relic counts.
    A full item_pool (base / extra) is not one and is written as it is."""
    if not isinstance(value, dict) or not value:
        return False
    return set(value) <= set(_relic_tiers()[0])


def _set_relic_counts(section: dict, counts: dict) -> None:
    """Write Relic counts into item_pool.base.relics, keeping every other entry
    of an item_pool the YAML already has."""
    pool = section.get("item_pool")
    pool = {} if pool is None else pool
    base = pool.get("base") if isinstance(pool, dict) else None
    base = {} if base is None else base
    relics = base.get("relics") if isinstance(base, dict) else None
    relics = {} if relics is None else relics
    if not (isinstance(pool, dict) and isinstance(base, dict) and isinstance(relics, dict)):
        raise SoloError("option", "Item Pool must be a mapping with base and relics mappings "
                        "to change the Relic counts.", option="item_pool")
    relics.update(counts)
    base["relics"] = relics
    pool["base"] = base
    section["item_pool"] = pool


def apply_overrides(doc: dict, name: str | None, settings: list[str]) -> dict:
    import copy
    import yaml
    doc = copy.deepcopy(doc)  # unknown keys may contain YAML dates or sets
    if name:
        doc["name"] = name
    section = doc.setdefault(GAME, {})
    if not isinstance(section, dict):
        raise SoloError("yaml", f"The {GAME} section is not a mapping.")
    known = set(world_class().options_dataclass.type_hints)
    for item in settings:
        key, sep, raw = item.partition("=")
        key = key.strip()
        if not sep or key not in known:
            raise SoloError("option", f"Unknown option {key!r}.", option=key)
        parsed = yaml.safe_load(raw)
        if key == "relic_time_checks" and isinstance(parsed, list):
            tiers = _relic_tiers()[0]
            if any(tier not in tiers for tier in parsed):
                raise SoloError("option", "Unknown Relic time tier.", option=key)
            parsed = {tier: tier in parsed for tier in tiers}
        if key == "item_pool" and _is_relic_table(parsed):
            _set_relic_counts(section, parsed)
            continue
        section[key] = parsed
        if key == "item_box_count":
            section.pop("box_locations", None)
    return doc


def stamp_requires(doc: dict) -> dict:
    """Only for YAMLs this client writes (presets). A YAML that already says
    what it requires keeps it, so Archipelago can refuse a mismatch."""
    if "requires" in doc:
        return doc
    doc = dict(doc)
    doc["requires"] = {"version": ap_version(), "game": {GAME: world_version()}}
    return doc


def dump_yaml(doc: dict, path: str) -> None:
    import yaml
    with open(path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(doc, handle, sort_keys=False, allow_unicode=True)


# ---------------------------------------------------------------------------
# Generation


class _StopAfterOptions(Exception):
    pass


_PHASES = {
    "generate_early": "Checking options",
    "create_regions": "Building the world",
    "create_items": "Building the world",
    "set_rules": "Building the world",
    "connect_entrances": "Building the world",
    "generate_basic": "Placing items",
    "pre_fill": "Placing items",
    "post_fill": "Placing items",
    "generate_output": "Writing room",
}


def _option_error(error: Exception) -> SoloError:
    """Map a world or Archipelago exception to a refusal the client can show."""
    import Options
    text = str(error) or error.__class__.__name__
    hints = world_class().options_dataclass.type_hints
    found = []
    for name, option in hints.items():
        spots = [m.start() for pattern in (name, getattr(option, "display_name", name))
                 for m in [re.search(r"\b%s\b" % re.escape(pattern), text)] if m]
        if spots:
            found.append((min(spots), name))
    named = [name for _, name in sorted(found)]  # the option the message names first
    fill = error.__class__.__name__ in ("FillError",)
    if fill:
        return SoloError("fill", "This combination could not be generated. Try again or change options.",
                         detail=text)
    if isinstance(error, (Options.OptionError, ValueError, KeyError, TypeError)) or named:
        return SoloError("option", text, option=named[0] if named else None, options=named)
    return SoloError("generate", text, error=error.__class__.__name__)


def _pool_rows(multiworld):
    """Run CTR's real option roll and ledger, stopping before AP places any items."""
    from Options import OptionError
    from worlds import AutoWorld
    for player in multiworld.player_ids:
        world = multiworld.worlds[player]
        counts = world.ctr_pool_preview = {}
        try:
            AutoWorld.call_single(multiworld, "generate_early", player)
        except OptionError as error:
            # Only a measured shortage can be displayed as a number. The
            # provisional exclusion reserve may still be an upper bound.
            if ("items" not in counts or counts.get("pending_exclusions")
                    or counts["items"] + counts["reserved"] <= counts["locations"]):
                yield dict(ok=False, error=str(error))
                continue
        finally:
            del world.ctr_pool_preview
        if "items" not in counts:
            yield dict(ok=False, error="This world does not provide item counts.")
        else:
            yield dict(ok=True, schema=1, items=counts["items"], locations=counts["locations"],
                       reserved=counts["reserved"])


def _run_generation(player_yaml: str, out_dir: str, seed: int | None, stop_after_options: bool,
                    spoiler: int, skip_output: bool = False, names: list[str] | None = None,
                    pool_rows: list | None = None) -> str | None:
    """Run Generate and Main in process. Returns the room zip path (None for
    skip_output: everything up to and including fill, no room file)."""
    import Generate
    import Main
    from worlds import AutoWorld

    players = os.path.join(out_dir, "players")
    os.makedirs(players, exist_ok=True)
    shutil.copyfile(player_yaml, os.path.join(players, "player.yaml"))
    argv = ["--player_files_path", players, "--outputpath", out_dir, "--spoiler", str(spoiler),
            "--multi", "1", "--weights_file_path", os.path.join(players, "_none.yaml"),
            "--meta_file_path", os.path.join(players, "_none_meta.yaml")]
    if seed is not None:
        argv += ["--seed", str(seed)]
    if skip_output:
        argv += ["--skip_output"]
    args = Generate.mystery_argparse(argv)
    emit("progress", phase="Checking options")
    try:
        erargs, seed_number = Generate.main(args)
    except SystemExit as error:
        raise SoloError("option", f"The settings were refused ({error}).")
    except Exception as error:
        cause = error.__cause__ or error
        raise _option_error(cause)
    # Triggers and weights can still set DeathLink when the YAML is rolled.
    hints = world_class().options_dataclass.type_hints
    for player in range(1, erargs.multi + 1):
        if erargs.game[player] != GAME:
            raise SoloError("game", "All players in a Play Solo room must play Crash Team Racing.")
        if names and erargs.name[player] != names[player - 1]:
            raise SoloError("players", f"The generator changed the entered name for player {player}; "
                            "enter a literal AP name of at most 16 characters.")
        for option, value in SOLO_FORCED.items():
            getattr(erargs, option)[player] = hints[option].from_any(value)

    original_call_all = AutoWorld.call_all
    seen = set()

    def call_all(multiworld, method_name, *args, **kwargs):
        phase = _PHASES.get(method_name)
        if phase and phase not in seen:
            seen.add(phase)
            emit("progress", phase=phase)
        if pool_rows is not None and method_name == "generate_early":
            pool_rows.extend(_pool_rows(multiworld))
            raise _StopAfterOptions()
        result = original_call_all(multiworld, method_name, *args, **kwargs)
        if stop_after_options and method_name == "generate_early":
            raise _StopAfterOptions()
        if method_name == "post_fill":
            emit("progress", phase="Writing room")
        return result

    AutoWorld.call_all = call_all
    Main.AutoWorld.call_all = call_all
    try:
        Main.main(erargs, seed_number)
    except _StopAfterOptions:
        return None
    except SoloError:
        raise
    except Exception as error:
        raise _option_error(error)
    finally:
        AutoWorld.call_all = original_call_all
        Main.AutoWorld.call_all = original_call_all
    if skip_output:
        return None
    rooms = [name for name in os.listdir(out_dir) if name.startswith("AP_") and name.endswith(".zip")]
    if len(rooms) != 1:
        raise SoloError("generate", "Generation finished without exactly one room file.")
    return os.path.join(out_dir, rooms[0])


TMP_ABANDONED_SECONDS = 600  # well past the client's 120 s generation limit


def clear_tmp(paths: Paths) -> None:
    """A cancelled generation (the client ends the process) leaves its work
    folder behind. Remove work older than any live job can be."""
    now = time.time()
    for entry in os.listdir(paths.tmp):
        full = os.path.join(paths.tmp, entry)
        try:
            if now - os.path.getmtime(full) < TMP_ABANDONED_SECONDS:
                continue
        except OSError:
            continue
        if os.path.isdir(full):
            shutil.rmtree(full, ignore_errors=True)
        else:
            try:
                os.remove(full)
            except OSError:
                pass


def prepare_yaml(paths: Paths, source: str, name: str | None, settings: list[str],
                 stamp: bool, tracks: dict | None = None, original: dict | None = None) -> tuple[dict, str]:
    """Read and override a YAML, add picked custom tracks, write the exact
    input to a temp file."""
    if original is None:
        original = read_player_yaml(source)
    doc = _prepare_document(paths, original, source, name, settings, stamp, tracks)
    fd, tmp = tempfile.mkstemp(prefix="player-", suffix=".yaml", dir=paths.tmp)
    os.close(fd)
    if doc == original:
        # Preserve even comments and spelling when the screen changed nothing.
        shutil.copyfile(source, tmp)
    else:
        dump_yaml(doc, tmp)
    return doc, tmp


def _prepare_document(paths, original, source, name, settings, stamp, tracks):
    doc = apply_overrides(original, name, settings)
    _expand_track_keys(doc[GAME], source)
    for key in ("track_fill", "placed_track_letters"):
        doc[GAME].pop(key, None)
    if _is_custom_chaos(paths, source):
        doc = _apply_custom_chaos(paths, doc, tracks)
    elif tracks:
        doc = apply_tracks(paths, doc, tracks["assets"], tracks["picked"], tracks["guaranteed"], tracks["page"])
    doc[GAME].update(json.loads(json.dumps(SOLO_FORCED)))
    presets = os.path.realpath(paths.presets)
    if stamp or os.path.realpath(source).startswith(presets + os.sep):
        doc = stamp_requires(doc)  # a bundled preset is always this client's own YAML
    return doc


@contextmanager
def prepared_players(paths, source, name, settings, stamp, tracks, players_file, *, preview=False):
    """Prepare the same documents for all callers. Preview stops before writing YAML."""
    import yaml
    rows = []
    if players_file:
        if name:
            raise SoloError("players", "Use the individual player names in the players file.")
        try:
            picks = read_json(players_file)
        except (OSError, ValueError) as error:
            raise SoloError("players", f"Could not read the players file: {error}")
        if not isinstance(picks, list) or not 1 <= len(picks) <= 4:
            raise SoloError("players", "Select one to four CTR players.")
        for pick in picks:
            if (not isinstance(pick, dict) or not isinstance(pick.get("yaml"), str)
                    or not isinstance(pick.get("name"), str) or not pick["name"].strip()):
                raise SoloError("players", "Each player needs a name and a YAML.")
            rows.append((pick["yaml"], read_player_yaml(pick["yaml"]), pick["name"]))
    else:
        docs = _load_yaml_documents(source)
        if len(docs) <= 1:
            original = _single_player_document(docs, source)
            if preview:
                yield [_prepare_document(paths, original, source, name, settings, stamp, tracks)], None, None
                return
            doc, tmp = prepare_yaml(paths, source, name, settings, stamp, tracks, original)
            try:
                yield [doc], tmp, None
            finally:
                os.remove(tmp)
            return
        if not 2 <= len(docs) <= 4 or any(d is None for d in docs) or name:
            raise SoloError("players", "Provide two to four named player documents for a multiworld YAML.")
        for document in docs:
            doc = _player_document(document, source)
            rows.append((source, doc, doc["name"]))
    names = [player for _, _, player in rows]
    if any(not isinstance(n, str) or n.strip() != n or not 1 <= len(n) <= 16 for n in names):
        raise SoloError("players", "Enter a literal AP name of 1 to 16 characters for each player.")
    if len({n.casefold() for n in names}) != len(names):
        raise SoloError("players", "Each player needs a different name.")
    # Each source keeps its own defaults. The track page replaces picks
    # only for players using the edited source. Older clients and CLI
    # players files default to the first player's source.
    docs = []
    for i, (path, doc, player) in enumerate(rows):
        choices = tracks
        if players_file and tracks:
            use_picks = picks[i].get("use_track_picks", path == rows[0][0])
            if not isinstance(use_picks, bool):
                raise SoloError("players", "Invalid track selection in the player settings.")
            if not use_picks:
                # The assets folder lets Custom Chaos build its own library.
                choices = dict(tracks, picked=[], guaranteed=[], page=False)
        docs.append(_prepare_document(paths, doc, path, player, settings, stamp, choices))
    if preview:
        yield docs, None, names
        return
    with tempfile.TemporaryDirectory(prefix="players-", dir=paths.tmp) as work:
        path = os.path.join(work, "players.yaml")
        with open(path, "w", encoding="utf-8") as handle:
            yaml.safe_dump_all(docs, handle, sort_keys=False, allow_unicode=True)
        yield docs, path, names


def _preview_player(doc, preview):
    """Never use the options screen's fallback values for unresolved inputs."""
    section = dict(doc[GAME])
    for field in ("linked_options", "triggers"):
        if doc.get(field) or section.get(field):
            return dict(ok=False, capacity=_world_module("pad_budget").PADS,
                        error=f"Resolve {field} before previewing the pad budget.")
    hints = world_class().options_dataclass.type_hints
    for key in ("cup_count", "crystal_challenge_count", "gems_required_goal", "purple_cup_boss_gauntlet",
                "cortex_vortex_track", "shortcut_knowledge"):
        raw = section.get(key)
        if isinstance(raw, dict) and all(type(w) is int and w >= 0 for w in raw.values()):
            choices = [value for value, weight in raw.items() if weight]
            if len(choices) == 1:
                section[key] = raw = choices[0]
        if _preview_unresolved(key, hints[key], raw):
            return dict(ok=False, capacity=_world_module("pad_budget").PADS,
                        error=f"Resolve {key} to one value before previewing the pad budget.")
    return preview(section)


def preview_pads(paths, args, tracks):
    """Run the loaded world's budget code in an isolated, disposable AP home."""
    import runpy
    from pathlib import Path
    module = Path(__file__).resolve().with_name("pad_preview.py")
    if not module.is_file():
        raise SoloError("runtime", "The Solo runtime is missing pad_preview.py.")
    startup, home = os.getcwd(), paths.ap_home
    with tempfile.TemporaryDirectory(prefix="preview-", dir=paths.tmp) as paths.ap_home:
        try:
            bootstrap_core(paths, load_worlds=True)
            preview = runpy.run_path(str(module))["preview_pad_budget"]
            with prepared_players(paths, args.yaml, args.name, args.set, args.stamp_requires, tracks,
                                  args.players_file, preview=True) as (docs, _, _names):
                return {"players": [_preview_player(doc, preview) for doc in docs]}
        finally:
            os.chdir(startup)
            paths.ap_home = home


def preview_pool(paths, args, tracks):
    """Sample a plan with the same settings, without filling, saving or hosting it."""
    startup, home = os.getcwd(), paths.ap_home
    with tempfile.TemporaryDirectory(prefix="pool-", dir=paths.tmp) as paths.ap_home:
        try:
            bootstrap_core(paths, load_worlds=True)
            with prepared_players(paths, args.yaml, args.name, args.set, args.stamp_requires, tracks,
                                  args.players_file) as (_, tmp, names):
                rows = []
                _run_generation(tmp, paths.ap_home, args.seed, False, 0, skip_output=True,
                                names=names, pool_rows=rows)
                return {"players": rows}
        finally:
            os.chdir(startup)
            paths.ap_home = home


def validate(paths: Paths, source: str, name: str | None, settings: list[str], stamp: bool,
             tracks: dict | None = None, players_file: str | None = None) -> dict:
    with prepared_players(paths, source, name, settings, stamp, tracks, players_file) as (_, tmp, names), \
            tempfile.TemporaryDirectory(prefix="validate-", dir=paths.tmp) as work:
        # The whole generation except writing the room: the world raises some
        # option errors only at fill time (for example the warp pad check in
        # pre_fill), so stopping after generate_early would pass YAMLs that
        # cannot generate.
        _run_generation(tmp, work, None, stop_after_options=False, spoiler=0, skip_output=True, names=names)
    return {"ok": True}


def read_multidata(room_path: str) -> dict:
    import MultiServer
    if room_path.lower().endswith(".zip"):
        with zipfile.ZipFile(room_path) as archive:
            names = [n for n in archive.namelist() if n.endswith(".archipelago")]
            if len(names) != 1:
                raise SoloError("room", "The room file does not contain exactly one .archipelago file.")
            data = archive.read(names[0])
    else:
        with open(room_path, "rb") as handle:
            data = handle.read()
    try:
        return MultiServer.Context.decompress(data)
    except Exception as error:
        raise SoloError("room", f"The room file could not be read: {error}")


def room_facts(multidata: dict) -> dict:
    from NetUtils import SlotType
    slots = multidata.get("slot_info", {})
    players = {sid: info for sid, info in slots.items()
               if getattr(info, "type", SlotType.player) == SlotType.player}
    if not 1 <= len(players) <= 4:
        raise SoloError("players", "Choose a room with one to four CTR players.",
                        slots=len(players))
    facts = []
    for slot_id, info in sorted(slots.items()):
        if info.game != GAME:
            raise SoloError("game", f"This room has a player for {info.game}. All players must play {GAME}.")
        if slot_id not in players:
            if info.type == SlotType.group and set(info.group_members).issubset(players):
                continue  # AP item-link bookkeeping doesn't occupy an Adventure save.
            raise SoloError("players", "This room contains an unsupported slot type.")
        slot_data = multidata.get("slot_data", {}).get(slot_id)
        if not isinstance(slot_data, dict) or not isinstance(slot_data.get("content_plan"), dict):
            raise SoloError("room", "This room was made with v0.2.x. Play it on the v0.2.4 client.")
        options = slot_data.get("ctr_options")
        schema = slot_data.get("schema_version")
        if (type(schema) is not int or not isinstance(options, dict)
                or type(options.get("schema_version")) is not int or options["schema_version"] != schema
                or options.get("content_plan") is not True):
            raise SoloError("room", f"{info.name} has inconsistent CTR room data.")
        if schema in (18, 19):
            raise SoloError("room", f"Play {info.name}'s room on the 0.3.0 client.")
        if schema != ROOM_SCHEMA:
            raise SoloError("room", f"{info.name} uses unsupported CTR room version {schema}.")
        facts.append({"name": info.name, "slot_id": int(slot_id),
                      "locations_total": len(multidata.get("locations", {}).get(slot_id, {}))})
    first = facts[0]
    version = multidata.get("version")
    return {"room_schema": ROOM_SCHEMA, "seed_name": multidata.get("seed_name"), "slot": first["name"], "slot_id": first["slot_id"],
            "locations_total": first["locations_total"], "slots": facts,
            "ap_version": ".".join(map(str, version)) if version else None,
            "room_world_version": _room_world_version(multidata, first["slot_id"])}


def _room_world_version(multidata: dict, slot_id) -> str | None:
    """The CTR world_version the room was generated with (slot_data key)."""
    data = multidata.get("slot_data", {}).get(slot_id)
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            value = item.get("world_version")
            if isinstance(value, str):
                return value
            stack.extend(v for v in item.values() if isinstance(v, dict))
    return None


def _custom_tracks(doc: dict | None) -> list:
    section = (doc or {}).get(GAME)
    custom = section.get("custom_tracks") if isinstance(section, dict) else None
    return custom if isinstance(custom, list) else []


def install_room(paths: Paths, room_file: str, origin: str, apworld_sha: str, player_yaml: str | None,
                 tracks: list, preset: str | None, spoiler: str | None) -> dict:
    multidata = read_multidata(room_file)
    facts = room_facts(multidata)
    digest = sha256_file(room_file)
    room_id = digest[:ROOM_ID_HEX]
    target = paths.room_dir(room_id)
    if os.path.isdir(target):
        raise SoloError("exists", "This room is already in your solo seeds.", room_id=room_id)
    staging = tempfile.mkdtemp(prefix="room-", dir=paths.tmp)
    room_name = os.path.basename(room_file)
    if not room_name.lower().endswith((".zip", ".archipelago")):
        room_name += ".archipelago"
    shutil.copyfile(room_file, os.path.join(staging, room_name))
    if player_yaml:
        shutil.copyfile(player_yaml, os.path.join(staging, "player.yaml"))
    if spoiler:
        shutil.copyfile(spoiler, os.path.join(staging, "spoiler.txt"))
    meta = {"protocol": PROTOCOL, "room_id": room_id, "room_file": room_name, "room_sha256": digest,
            "apworld_sha256": apworld_sha, "ap_core_version": ap_version(),
            "world_version": world_version(), "origin": origin, "preset": preset,
            "custom_tracks": tracks, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            **facts}
    if player_yaml:
        meta["player_yaml_sha256"] = sha256_file(os.path.join(staging, "player.yaml"))
    write_json_atomic(os.path.join(staging, "room.json"), meta)
    os.replace(staging, target)
    return meta


def generate(paths: Paths, source: str, name: str | None, settings: list[str], stamp: bool,
             seed: int | None, preset: str | None, apworld_sha: str, tracks: dict | None = None,
             players_file: str | None = None, *, saved_sha: str | None = None) -> dict:
    with prepared_players(paths, source, name, settings, stamp, tracks, players_file) as (docs, tmp, names), \
            tempfile.TemporaryDirectory(prefix="generate-", dir=paths.tmp) as work:
        if saved_sha is not None:
            if len(docs) != 1 or sha256_file(tmp) != saved_sha:
                raise SoloError("room", "These settings changed. Import the YAML to review them.")
            _check_saved_tracks(paths, tracks["assets"], docs[0])
        room = _run_generation(tmp, work, seed, stop_after_options=False, spoiler=2, names=names)
        spoilers = [os.path.join(work, n) for n in os.listdir(work) if n.endswith("_Spoiler.txt")]
        if not spoilers:
            with zipfile.ZipFile(room) as archive:
                inner = [n for n in archive.namelist() if n.endswith("_Spoiler.txt")]
                if inner:
                    path = os.path.join(work, "spoiler.txt")
                    with open(path, "wb") as handle:
                        handle.write(archive.read(inner[0]))
                    spoilers = [path]
        tracks_used = []
        for doc in docs:
            for track in _custom_tracks(doc):
                if track not in tracks_used:
                    tracks_used.append(track)
        return install_room(paths, room, "generated", apworld_sha, tmp, tracks_used, preset,
                            spoilers[0] if spoilers else None)


def regeneration_problem(room: str, meta: dict) -> str:
    if meta.get("origin") != "generated":
        return "Imported room. Start from the original YAML."
    if len(room_players(meta)) != 1:
        return "Only single-player rooms can reuse settings."
    source = os.path.join(room, "player.yaml")
    if os.path.islink(source) or not os.path.isfile(source):
        return "This room has no saved player YAML."
    return ""


def regenerate(paths: Paths, room_id: str, apworld_sha: str, assets: str) -> dict:
    """Keep the original archive, settings and server save intact, including on failure."""
    room = paths.room_dir(room_id)
    meta = _small_json(os.path.join(room, "room.json"), ROOM_META_MAX_BYTES, paths.rooms)
    if not isinstance(meta, dict) or meta.get("room_id") != room_id:
        raise SoloError("room", "This room's metadata is missing or damaged.")
    problem = regeneration_problem(room, meta)
    if problem:
        raise SoloError("room", problem)
    if (meta.get("room_world_version") or meta.get("world_version")) != world_version():
        raise SoloError("room", "This room uses a different world version. Start from a compatible YAML.")
    room_file_path(room, meta)
    source = os.path.join(room, "player.yaml")
    # Older installs saved the effective YAML but did not record its hash.
    saved_sha = sha256_file(source)
    if meta.get("player_yaml_sha256", saved_sha) != saved_sha:
        raise SoloError("room", "The saved settings have changed. Import the edited YAML as a new seed.")
    tracks = {"assets": assets, "picked": [], "guaranteed": [], "page": False}
    return generate(paths, source, None, [], False, None, meta.get("preset"), apworld_sha, tracks, saved_sha=saved_sha)


def _check_saved_tracks(paths: Paths, assets: str, doc: dict) -> None:
    listed = _custom_tracks(doc)
    if listed:
        if any(not isinstance(track, dict) for track in listed):
            raise SoloError("track", "This room contains an invalid custom track.")
        candidates = [row["descriptor"] for row in _installed_cuts(paths, assets, listed)]
        root = os.path.join(assets, "tracks")
        index = _store_index(root)
        loose = _loose_tracks(paths, assets)
        for track in listed:
            if not any(_same_package(track, candidate) for candidate in candidates):
                raise SoloError("track", f"Install the saved track first: {track.get('display_name', 'unknown')}")
            if ("relic_files" in track and not (loose and loose.has(track["relic_files"]))
                    and track.get("relic_revision") not in _installed_versions_by_pins(root, track["relic_files"], index)):
                raise SoloError("track", f"Install the Relic files for {track['display_name']} first.")
    if _cortex_pick(_section(doc)) and not _cortex_installed(assets, _loose_tracks(paths, assets)):
        raise SoloError("track", "Restore the bundled Cortex Vortex files first.")


def import_room(paths: Paths, source: str, apworld_sha: str) -> dict:
    if not os.path.isfile(source):
        raise SoloError("room", f"No such file: {source}")
    return install_room(paths, source, "imported", apworld_sha, None, [], None, None)


def import_yaml(paths: Paths, source: str) -> dict:
    doc = read_player_yaml(source)
    validate(paths, source, None, [], stamp=False)
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.splitext(os.path.basename(source))[0]).strip() or "player"
    target = os.path.join(paths.yamls, base + ".yaml")
    index = 2
    while os.path.exists(target):
        if sha256_file(target) == sha256_file(source):
            return {"file": os.path.basename(target), "name": doc.get("name"), "duplicate": True}
        target = os.path.join(paths.yamls, f"{base}-{index}.yaml")
        index += 1
    shutil.copyfile(source, target + ".tmp")
    os.replace(target + ".tmp", target)
    return {"file": os.path.basename(target), "name": doc.get("name"), "duplicate": False}


# ---------------------------------------------------------------------------
# list (no world import: fast)


def list_presets(paths: Paths) -> list:
    result = []
    if not os.path.isdir(paths.presets):
        return result
    order = []
    index = os.path.join(paths.presets, "presets.json")
    if os.path.isfile(index):
        order = read_json(index).get("presets", [])
    for entry in order:
        file = os.path.join(paths.presets, entry["file"])
        if os.path.isfile(file):
            result.append({**entry, "path": file})
    return result


def _yaml_entries(folder: str, source: str) -> list:
    result = []
    if not os.path.isdir(folder):
        return result
    for name in sorted(os.listdir(folder), key=str.lower):
        if not name.lower().endswith((".yaml", ".yml")):
            continue
        path = os.path.join(folder, name)
        entry = {"file": name, "path": path, "source": source}
        try:
            doc = read_player_yaml(path)
            entry["name"] = str(doc.get("name"))
        except SoloError as error:
            entry["error"] = error.message
        result.append(entry)
    return result


def room_players(meta: dict) -> list:
    """Older installed rooms stored only the first (and only) player's fields."""
    if "slots" in meta:
        return meta["slots"]
    return [{"name": meta["slot"], "slot_id": meta["slot_id"], "locations_total": meta["locations_total"]}]


def add_room_progress(room: str, meta: dict) -> None:
    from NetUtils import ClientStatus

    players = room_players(meta)
    name = meta.get("room_file", "")
    progress = None
    try:
        if isinstance(name, str) and name and os.path.basename(name) == name:
            save = os.path.join(room, os.path.splitext(name)[0] + ".apsave")
            progress = _read_save(save) if os.path.isfile(save) else {}
    except Exception:
        pass  # An unreadable save has unknown progress.
    for slot in players:
        key = (0, slot["slot_id"])
        slot["checks_done"] = (len(progress.get("location_checks", {}).get(key, ()))
                               if isinstance(progress, dict) else None)
        slot["goal"] = (progress.get("client_game_state", {}).get(key) == ClientStatus.CLIENT_GOAL
                        if isinstance(progress, dict) else None)
    meta["slots"] = players
    meta["checks_done"] = players[0]["checks_done"]
    meta["done"] = all(p["goal"] for p in players) if isinstance(progress, dict) else None


def list_all(paths: Paths) -> dict:
    rooms = []
    for room_id in sorted(os.listdir(paths.rooms)) if os.path.isdir(paths.rooms) else []:
        folder = os.path.join(paths.rooms, room_id)
        meta_path = os.path.join(folder, "room.json")
        if not os.path.isfile(meta_path):
            continue
        try:
            meta = read_json(meta_path)
            add_room_progress(folder, meta)
            meta["regeneration_problem"] = regeneration_problem(folder, meta)
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            continue
        meta["running"] = room_running(folder)
        rooms.append(meta)
    rooms.sort(key=lambda m: m.get("created", ""), reverse=True)
    return {"rooms": rooms, "yamls": _yaml_entries(paths.yamls, "saved"),
            "inbox": _yaml_entries(paths.inbox, "inbox"), "presets": list_presets(paths),
            "inbox_path": paths.inbox}


# ---------------------------------------------------------------------------
# custom tracks (decision 32): installed tracks a preset can include

#: Descriptor files: solo/tracks/<content_id>__<revision>.json. The client
#: writes one for every content-plan package it has verified on disk; a player
#: may drop one in too (for example a descriptor exported from AP-Pie).
DESCRIPTOR_MAX_BYTES = 64 * 1024
TRACK_FILE_SUFFIX = {"lev": ".lev", "vrm": ".vrm"}
PACKAGE_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
# Keep these schema-1 limits in step with native_custom_package.cpp. The
# accepted/rejected cases in test/fixtures/package-manifests.json exercise both.
PACKAGE_ROLE_LIMITS = {"lev": 16*1024*1024, "vrm": 4*1024*1024,
                       "navigation": 16*1024*1024, "ap_boxes": 4*1024*1024,
                       "ctr_letters": 1024*1024, "relic_targets": 1024*1024,
                       "presentation": 4*1024*1024, "race_settings": 4096, "sca": 1024*1024}


def _world_module(name: str):
    """A module of the loaded CTR world (worlds.ctr.<name>)."""
    import importlib
    module = sys.modules[world_class().__module__]
    return importlib.import_module(f"{module.__package__ or module.__name__}.{name}")


#: A room.json is small (room facts and at most 132 descriptors).
ROOM_META_MAX_BYTES = 4 * 1024 * 1024


def _small_json(path: str, limit: int, inside: str, unique_keys: bool = False):
    """A plain JSON file inside `inside`, at most `limit` bytes, or None. The
    files are player-writable: a link, a huge file or bad bytes is skipped."""
    try:
        if (os.path.islink(path) or os.path.islink(os.path.dirname(path)) or not os.path.isfile(path)
                or os.path.commonpath([os.path.realpath(inside), os.path.realpath(path)]) != os.path.realpath(inside)):
            return None
        # Read at most limit + 1 bytes through a descriptor opened without
        # following a link, so a file swapped or grown after the checks
        # above is still refused.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            return None
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON key")
                result[key] = value
            return result
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique if unique_keys else None)
    except (OSError, ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return None


def _descriptor_sources(paths: Paths) -> list:
    """(descriptor, source) pairs, unchecked: the world's own packages, the
    descriptor files in solo/tracks, and the tracks of the solo rooms. The
    client's embedded adapter (ap_solo_track_visibility.hpp) filters this
    list as pairs, so its shape stays."""
    found = [(d, "built-in") for d in _world_module("content_plan").PACKAGES]
    if os.path.isdir(paths.tracks):
        for name in sorted(os.listdir(paths.tracks)):
            if name.lower().endswith(".json"):
                descriptor = _small_json(os.path.join(paths.tracks, name), DESCRIPTOR_MAX_BYTES, paths.tracks)
                if descriptor is not None:
                    found.append((descriptor, "file"))
    if os.path.isdir(paths.rooms):
        for room_id in sorted(os.listdir(paths.rooms)):
            meta = _small_json(os.path.join(paths.rooms, room_id, "room.json"), ROOM_META_MAX_BYTES, paths.rooms)
            tracks = meta.get("custom_tracks") if isinstance(meta, dict) else None
            for descriptor in tracks if isinstance(tracks, list) else []:
                found.append((descriptor, "room"))
    return found


def _build_tag(descriptor: dict) -> str:
    """The client's build tag of a descriptor's pins (AP_SoloBuildTag): the
    first 16 hex digits of the LEV SHA-256 and then of the VRM SHA-256. Two
    installs of one track key and version with other files differ in it."""
    by_role = {pin["role"]: pin["sha256"] for pin in descriptor["files"]}
    return by_role["lev"][:16] + by_role["vrm"][:16]


def _package_folder(tracks_root: str, descriptor: dict, index=None) -> str | None:
    """The installed package of a descriptor's exact pins and version,
    preferring the one with the descriptor's own package uuid, so the source
    of a copy is read from its own package when byte-identical packages from
    two sources are installed."""
    wanted = {(pin["role"], pin["sha256"], pin["bytes"]) for pin in descriptor["files"]}
    first = None
    for folder, manifest in _store_packages(tracks_root, wanted, descriptor["revision"], index):
        if manifest.get("package_uuid") == descriptor.get("uuid"):
            return folder
        first = first or folder
    return first


def _build_origin(folder: str | None, descriptor: dict) -> dict:
    """Where an installed build came from, as its package recorded it: a
    Project Saphi download (directly or through a room's Install missing), an
    xdelta patch import with the patch's SHA-256, or local files. Without a
    package an xdelta locator in the descriptor still names the patch. The
    client shows it beside the title when two builds share a track key and
    version (PS2); nothing is paired or preferred by it."""
    manifest = _small_json(os.path.join(folder, "manifest.json"), DESCRIPTOR_MAX_BYTES, folder) if folder else None
    for file in manifest.get("files", []) if isinstance(manifest, dict) else []:
        if not isinstance(file, dict) or file.get("role") != "presentation" or not isinstance(file.get("path"), str):
            continue
        source = _small_json(os.path.join(folder, file["path"]), 4096, folder)
        if not isinstance(source, dict) or source.get("schema_version") != 1:
            continue
        provider = source.get("provider")
        if file["path"] == "metadata/saphi-source.json" and provider == "projectsaphi":
            return {"kind": "saphi"}
        if file["path"] == "metadata/seed-source.json" and provider == "ctr-seed":
            return {"kind": "saphi"}
        if file["path"] == "metadata/xdelta-source.json" and provider == "xdelta":
            sha = source.get("patch_sha256")
            return {"kind": "patch", "patch_sha256": sha if isinstance(sha, str) else ""}
    locator = descriptor.get("locator")
    if isinstance(locator, dict) and locator.get("kind") == "xdelta":
        sha = locator.get("patch_sha256")
        return {"kind": "patch", "patch_sha256": sha if isinstance(sha, str) else ""}
    return {"kind": "local"}


class LooseTracks:
    """The library of a client without a package store (--track-folders): every
    folder in assets/tracks holds one track's files, under any names, and a
    `.ctr-disabled` file switches the folder off. Files are listed once and
    hashed only when a pin asks for their size."""

    def __init__(self, tracks_root: str):
        self.files, self.hashes = {}, {}
        try:
            folders = sorted(os.scandir(tracks_root), key=lambda entry: entry.name)
        except OSError:
            return
        for folder in folders:
            try:
                if (not folder.is_dir(follow_symlinks=False)
                        or os.path.lexists(os.path.join(folder.path, ".ctr-disabled"))):
                    continue
                for file in sorted(os.scandir(folder.path), key=lambda entry: entry.name):
                    suffix = os.path.splitext(file.name)[1].lower()
                    if suffix in TRACK_FILE_SUFFIX.values() and file.is_file(follow_symlinks=False):
                        self.files.setdefault((suffix, file.stat().st_size), []).append(file.path)
            except OSError:  # gone or unreadable meanwhile
                continue

    def has(self, pins) -> bool:
        return isinstance(pins, list) and bool(pins) and all(self._has_one(pin) for pin in pins)

    def _has_one(self, pin) -> bool:
        if not isinstance(pin, dict) or pin.get("role") not in TRACK_FILE_SUFFIX or type(pin.get("bytes")) is not int:
            return False
        for path in self.files.get((TRACK_FILE_SUFFIX[pin["role"]], pin["bytes"]), ()):
            try:
                if path not in self.hashes:
                    self.hashes[path] = sha256_file(path)
            except OSError:
                continue
            if self.hashes[path] == pin.get("sha256"):
                return True
        return False


def _loose_tracks(paths: Paths, assets: str) -> LooseTracks | None:
    return LooseTracks(os.path.join(assets, "tracks")) if paths.track_folders else None


def _downloadable(entry: dict) -> bool:
    """The client found these exact files on Project Saphi and wrote it down."""
    pins = {pin["sha256"] for pin in entry["files"]}
    return any(row["verifier"] == "projectsaphi" and row["capability"] == "download" and set(row["file_hashes"]) == pins
               for row in entry.get("evidence", ()))


def _pinned_file(folders: list, pin: dict) -> str | None:
    """A file in one of the folders with the pin's suffix, size and SHA-256,
    whatever its name (the client's own rule, LocateContentFiles)."""
    suffix = TRACK_FILE_SUFFIX[pin["role"]]
    for folder in folders:
        try:
            names = sorted(os.listdir(folder))
        except OSError:  # missing or gone meanwhile
            continue
        for name in names:
            full = os.path.join(folder, name)
            try:
                if (name.lower().endswith(suffix) and os.path.isfile(full)
                        and os.path.getsize(full) == pin["bytes"] and sha256_file(full) == pin["sha256"]):
                    return full
            except OSError:  # gone or unreadable meanwhile: not this file
                continue
    return None


def _manifest_schema_valid(manifest: object, pin: str) -> bool:
    """Mirror CustomPackage_ParseManifest's schema-1 admission and pin rule."""
    def fields(value, names):
        return isinstance(value, dict) and value.keys() == names

    def text(value, limit):
        return isinstance(value, str) and 0 < len(value.encode("utf-8")) <= limit and all(
            ord(c) >= 32 and ord(c) != 127 for c in value)

    def integer(value, limit):
        return type(value) is int and 1 <= value <= limit

    try:
        if not fields(manifest, {"schema_version", "package_uuid", "version", "title", "files", "compatibility"}):
            return False
        if not integer(manifest["schema_version"], 65535) or manifest["schema_version"] != 1:
            return False
        uuid, version, title = manifest["package_uuid"], manifest["version"], manifest["title"]
        if not text(uuid, 36) or not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", uuid) or uuid == "00000000-0000-0000-0000-000000000000":
            return False
        if not text(version, 64) or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?", version):
            return False
        # SemVer numeric prerelease identifiers cannot have leading zeroes.
        prerelease = version.split("+", 1)[0].partition("-")[2]
        if any(not part or (part.isascii() and part.isdigit() and len(part) > 1 and part[0] == "0")
               for part in prerelease.split(".")) if prerelease else False:
            return False
        if "+" in version and any(not part for part in version.split("+", 1)[1].split(".")):
            return False
        if (not text(title, 640) or len(title) > 160 or unicodedata.normalize("NFC", title) != title or
                any(unicodedata.category(c).startswith("C") for c in title) or title[0].isspace() or title[-1].isspace()):
            return False
        compatibility = manifest["compatibility"]
        if not fields(compatibility, {"native_contract", "apworld_contract"}) or any(
                not integer(compatibility[k], 65535) or compatibility[k] != 1 for k in compatibility):
            return False
        files = manifest["files"]
        if not isinstance(files, list) or not 2 <= len(files) <= 32:
            return False
        roles, paths = set(), set()
        for entry in files:
            if not fields(entry, {"role", "path", "sha256", "bytes"}):
                return False
            role, path, sha, size = (entry[k] for k in ("role", "path", "sha256", "bytes"))
            if not text(role, 23) or role not in PACKAGE_ROLE_LIMITS or role in roles or not integer(size, PACKAGE_ROLE_LIMITS[role]):
                return False
            if not text(path, 240) or path.lower() == "manifest.json" or path.lower().startswith("manifest.json/"):
                return False
            parts = path.split("/")
            if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}", part) or part.endswith(".") or
                   part.split(".")[0].lower() in PACKAGE_RESERVED_NAMES for part in parts):
                return False
            folded = path.lower()
            if any(folded == other or folded.startswith(other + "/") or other.startswith(folded + "/") for other in paths):
                return False
            if not text(sha, 64) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                return False
            roles.add(role)
            paths.add(folded)
        if not {"lev", "vrm"} <= roles:
            return False
        canonical = dict(manifest)
        canonical["files"] = sorted(files, key=lambda f: (f["role"], f["path"]))
        digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"),
                                           ensure_ascii=False).encode("utf-8")).hexdigest()
        return digest == pin
    except (KeyError, TypeError, ValueError, UnicodeError):
        return False


def _installed_versions_by_pins(tracks_root: str, files, index=None) -> set:
    """Every version under which a verified package in the shared store
    carries these LEV and VRM pins (native InstalledVersionsByPins). A room
    finds relic_files by revision and pins in the store only."""
    if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
        return set()
    try:
        wanted = {(f.get("role"), f.get("sha256"), f.get("bytes")) for f in files}
    except TypeError:  # an unhashable value: no installed package carries it
        return set()
    return {manifest["version"] for _, manifest in _store_packages(tracks_root, wanted, index=index)}


def _with_installed_relic_revision(tracks_root: str, descriptor: dict, index=None) -> dict:
    """A merged descriptor names in relic_revision a version its Relic pair is
    installed under, as the client's writers do (AP_SoloChooseRelicRevision):
    the written one if the pair is installed under it, else the first
    installed one in order. A descriptor recovered from an older room's
    room.json can carry a label the installed Relic files do not, and a room
    built from it would download the pair again. When the pair is not
    installed the written revision stays: a room installs it under that name."""
    revision = descriptor.get("relic_revision")
    if "relic_files" not in descriptor:
        return descriptor
    installed = _installed_versions_by_pins(tracks_root, descriptor["relic_files"], index)
    if not installed or revision in installed:
        return descriptor
    admit = _world_module("custom_packages").admit
    for version in sorted(installed):
        try:
            return admit(dict(json.loads(json.dumps(descriptor)), relic_revision=version))
        except Exception:  # not a revision admission takes: try the next one
            continue
    return descriptor


def _store_index(tracks_root: str) -> dict:
    """Short-lived shortlist only. Always revalidate a candidate before use."""
    index = {}
    store = os.path.join(tracks_root, "packages")
    try:
        names = sorted(os.listdir(store))
    except OSError:
        return index
    for name in names[:1024]:
        if len(name) != 64 or any(c not in "0123456789abcdef" for c in name):
            continue
        folder = os.path.join(store, name)
        if os.path.islink(folder):
            continue
        manifest = _small_json(os.path.join(folder, "manifest.json"), DESCRIPTOR_MAX_BYTES, store, unique_keys=True)
        if not _manifest_schema_valid(manifest, name):
            continue
        for entry in manifest["files"]:
            key = (entry["role"], entry["sha256"], entry["bytes"])
            index.setdefault(key, []).append(name)
    return index


def _store_packages(tracks_root: str, wanted: set, version: str | None = None, index=None):
    """Find exact installed pins in the original deterministic folder order."""
    if not wanted:
        return
    store = os.path.join(tracks_root, "packages")
    if index is None:
        index = _store_index(tracks_root)
    for name in min((index.get(pin, ()) for pin in wanted), key=len):
        folder = os.path.join(store, name)
        if os.path.islink(folder):
            continue
        manifest = _small_json(os.path.join(folder, "manifest.json"), DESCRIPTOR_MAX_BYTES, store, unique_keys=True)
        if not isinstance(manifest, dict) or (version is not None and manifest.get("version") != version):
            continue
        if not _manifest_schema_valid(manifest, name):
            continue
        files = manifest.get("files")
        pinned = {(f.get("role"), f.get("sha256"), f.get("bytes")): f.get("path")
                  for f in files if isinstance(f, dict) and isinstance(f.get("role"), str)
                  and isinstance(f.get("sha256"), str) and type(f.get("bytes")) is int}
        if not wanted <= pinned.keys():
            continue
        try:
            for entry in files:
                if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not isinstance(entry.get("sha256"), str) or type(entry.get("bytes")) is not int:
                    raise ValueError("invalid manifest file")
                path = entry["path"]
                parts = path.split("/")
                if len(path) > 240 or path.lower() == "manifest.json" or path.lower().startswith("manifest.json/") or any(
                        not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}", part) or part.endswith(".") or
                        part.split(".")[0].lower() in PACKAGE_RESERVED_NAMES for part in parts):
                    raise ValueError("unsafe manifest path")
                current = folder
                for part in parts:
                    current = os.path.join(current, part)
                    if os.path.islink(current):
                        raise ValueError("linked manifest path")
                if not os.path.isfile(current) or os.path.getsize(current) != entry["bytes"] or sha256_file(current) != entry["sha256"]:
                    raise ValueError("manifest file mismatch")
        except (OSError, ValueError):
            continue
        yield folder, manifest


def _relic_only_pins(paths: Paths) -> set:
    """Pins of every known Relic pair of a split track (merged mode builds),
    from solo/pairs/mode-pairs.json, which the client writes from the
    registry's mode_pairs and its built-in table. Such a pair is carried by
    its race pair as relic_files and is never a track's main pair, also not
    from an older room's metadata. A missing or unreadable file lists none."""
    folder = os.path.join(paths.solo, "pairs")
    data = _small_json(os.path.join(folder, "mode-pairs.json"), DESCRIPTOR_MAX_BYTES, folder)
    rows = data.get("relic_only") if isinstance(data, dict) and data.get("schema_version") == 1 else None
    found = set()
    for row in rows if isinstance(rows, list) else []:
        files = row.get("files") if isinstance(row, dict) else None
        if not isinstance(files, list) or len(files) != 2 or not all(isinstance(f, dict) for f in files):
            continue
        pins = [(f.get("role"), f.get("sha256"), f.get("bytes")) for f in files]
        # Only plain values reach the set: a malformed row is skipped, it never
        # breaks the track list.
        if (all(type(role) is str and type(sha) is str and type(size) is int for role, sha, size in pins)
                and sorted(role for role, _, _ in pins) == ["lev", "vrm"]):
            found.add(tuple(sorted(pins)))
    return found


def _installed_cuts(paths: Paths, assets: str, listed) -> list:
    """Keep every verified cut for exact pin checks, even those hidden by the picker."""
    admit = _world_module("custom_packages").admit
    plan = _world_module("content_plan")
    origins = _world_module("track_origins")
    destinations = _world_module("destinations")
    tizi_madness = _world_module("tizi_madness")
    tracks_root = os.path.join(assets, "tracks")
    preferred = {key: group[0] for key, group in _yaml_track_groups(listed).items()}
    sources = _descriptor_sources(paths)
    if preferred:
        def priority(entry):
            raw = entry[0]
            key = _track_key(raw) if isinstance(raw, dict) else None
            saved = preferred.get(destinations.canonical_track_key(key)) if isinstance(key, str) else None
            return not (saved and saved.get("revision") == raw.get("revision") and _pins(saved) == _pins(raw))
        sources.sort(key=priority)
    seen, result = set(), []
    relic_only = _relic_only_pins(paths)
    loose = _loose_tracks(paths, assets)
    index = None
    for raw, source in sources:
        try:
            descriptor = admit(json.loads(json.dumps(raw)))
        except Exception:
            continue
        if tizi_madness.is_seed_excluded(descriptor):
            continue
        if tuple(_pins(descriptor)) in relic_only:
            continue
        key, revision = descriptor["content_id"], descriptor["revision"]
        # PS2: one row per build. Two installs of one track key and version
        # with other files (a Saphi download beside a patch import) are both
        # listed; the same files from another source are one row.
        identity = (destinations.canonical_track_key(key), revision, tuple(_pins(descriptor)))
        if identity in seen:
            continue
        folders = [os.path.join(tracks_root, folder, "original")
                   for candidate in destinations.equivalent_track_keys(key) for folder in (candidate, f"{candidate}-{revision}")]
        if index is None:
            index = _store_index(tracks_root)
        shared = _package_folder(tracks_root, descriptor, index)
        if shared is None and not (loose and loose.has(descriptor["files"])) and not any(all(_pinned_file([folder], pin) for pin in descriptor["files"])
                                      for folder in folders):
            continue
        seen.add(identity)
        descriptor = _with_installed_relic_revision(tracks_root, descriptor, index)
        effective = plan.apply_track_fill(descriptor)
        placed = destinations.named_track(key) and origins.uses_placed_letters(effective)
        modes = plan.supported_modes("custom", effective, placed)
        missing = []
        if "relic" not in modes and effective["capabilities"]["time_trial"]:
            missing.append("Relic Race needs verified crates, targets and a start for this edition.")
        if "ctr" not in modes and "trophy" in modes:
            missing.append("CTR Challenge needs verified letters for this edition.")
        row = {"id": descriptor["id"], "track_id": f"custom/{key}/{revision}", "content_id": key,
               "revision": revision, "display_name": descriptor["display_name"],
               "author": descriptor["author"], "laps": descriptor["laps"],
               "modes": modes, "race_modes": modes + (["time_trial"] if effective["capabilities"]["time_trial"] else []),
               "time_trial": effective["capabilities"]["time_trial"], "seed_usable": bool(modes),
               "source": source, "build": _build_tag(descriptor), "origin": _build_origin(shared, descriptor),
               "descriptor": descriptor, "mode_reason": " ".join(missing), "_folder": shared}
        result.append(row)
    return result


def installed_tracks(paths: Paths, assets: str, listed=()) -> list:
    """Build the picker rows from admitted store and legacy installs."""
    result = _installed_cuts(paths, assets, listed)
    # Cuts of one package (one package uuid and version, other files) are one
    # track, as the client's store scan folds them (A3-29): the newest
    # installed package stays, also when an older room still names the older
    # cut. That room still finds its own files by pins.
    def installed_at(row):
        try:
            return os.path.getmtime(os.path.join(row["_folder"], "manifest.json")) if row["_folder"] else -1.0
        except OSError:
            return -1.0
    newest = {}
    for row in result:
        cut = (row["descriptor"]["uuid"], row["revision"])
        if cut not in newest or (installed_at(row), row["build"]) > (installed_at(newest[cut]), newest[cut]["build"]):
            newest[cut] = row
    folded = [row for row in result if newest[(row["descriptor"]["uuid"], row["revision"])] is not row]
    for row in folded:
        _note(f"{row['display_name']} {row['revision']}: left out, a newer cut of the same package is installed")
    folded_ids = {id(row) for row in folded}
    result = [row for row in result if id(row) not in folded_ids]
    for row in result:
        del row["_folder"]
    # A pick names one build: rows that share a descriptor id get the build
    # tag in their row id (the client's AP_SoloBuildRowId).
    ids = [t["id"] for t in result]
    for row in result:
        if ids.count(row["id"]) > 1:
            row["id"] = f"{row['id']}@{row['build']}"
    # Two builds whose tags collide (a shared LEV and VRMs alike in 64 bits)
    # cannot be told apart by a pick: the first stays, the other is named.
    unique, taken = [], set()
    for row in result:
        if row["id"] in taken:
            _note(f"{row['display_name']} {row['revision']}: left out, another installed build has the same build tag")
            continue
        taken.add(row["id"])
        unique.append(row)
    unique.sort(key=lambda t: (t["display_name"].lower(), t["revision"], t["id"]))
    return unique


#: The bundled Cortex Vortex files: the main pair and the relic pair (CV1).
CORTEX_FILES = ("cvortex arcade all.lev", "cvortex arcade all.vrm", "cvortex relic.lev", "cvortex relic.vrm")


CORTEX_PINS = (("lev", "LEV", 2484904), ("vrm", "VRM", 458808), ("lev", "RELIC_LEV", 2494240), ("vrm", "RELIC_VRM", 458808))


def _cortex_installed(assets: str, loose: LooseTracks | None = None) -> bool:
    """The client's Cortex Vortex: both bundled pairs in assets/tracks/cortex-vortex.
    An older client folder with only the all-in-one pair is not offered."""
    if loose is not None:
        cortex = _world_module("cortex_vortex")
        return loose.has([dict(role=role, sha256=getattr(cortex, f"CORTEX_{pin}_SHA256"), bytes=size)
                          for role, pin, size in CORTEX_PINS])
    try:
        names = {name.lower() for name in os.listdir(os.path.join(assets, "tracks", CORTEX_FOLDER))}
    except OSError:
        return False
    return all(name in names for name in CORTEX_FILES)


def _is_custom_chaos(paths, source):
    # Saved rooms and imported YAMLs must keep their pins, even under the same filename.
    return bool(source and os.path.realpath(source) == os.path.realpath(os.path.join(paths.presets, "custom_chaos.yaml")))


def _chaos_library(paths, assets):
    """Share one eligibility rule across the picker, previews, export and generation."""
    canonical = _world_module("destinations").canonical_track_key
    limit = _world_module("custom_packages").MAX_PACKAGES
    tracks = installed_tracks(paths, assets)
    seen = set()
    available = 0
    for row in tracks:
        descriptor = row["descriptor"]
        row["start"] = 0
        if "trophy" not in row["modes"]:
            row["seed_usable"] = False
            row["mode_reason"] = "Custom Chaos needs a Trophy race with AI paths and eight kart starts."
            continue
        # This preset offers Trophy and optional CTR races. A separate Relic
        # build must never become an install requirement for the saved room.
        if "relic_files" in descriptor:
            row["descriptor"] = _without_relic_pair(descriptor)
        row["modes"] = [mode for mode in row["modes"] if mode in ("trophy", "ctr")]
        row["mode_reason"] = "" if "ctr" in row["modes"] else "Trophy only. CTR Challenge needs verified letters."
        identities = {("key", canonical(descriptor["content_id"])), ("uuid", descriptor["uuid"]),
                      ("pair", tuple(_pins(descriptor)))}
        if seen.isdisjoint(identities):
            seen.update(identities)
            available += 1
            if available <= limit:
                row["start"] = PICK_POOL
    return tracks, {"minimum": CUSTOM_CHAOS_MINIMUM, "available": available}


def _apply_custom_chaos(paths, doc, tracks):
    if not tracks:
        raise SoloError("track", "Open Track Library to select custom tracks for Custom Chaos.")
    rows, counts = _chaos_library(paths, tracks["assets"])
    by_id = {row["id"]: row for row in rows}
    picked = tracks["picked"]
    if not tracks["page"] and not picked:
        picked = [row["id"] for row in rows if row["start"]]
    for key in picked:
        row = by_id.get(key)
        if not row:
            raise SoloError("track", "A selected track is unavailable. Reopen Track Library and check its files.", track=key)
        if not row["seed_usable"]:
            raise SoloError("track", f"{row['display_name']}: {row['mode_reason']}", track=key)
    if len(set(picked)) < CUSTOM_CHAOS_MINIMUM:
        raise SoloError("track", f"Custom Chaos needs {CUSTOM_CHAOS_MINIMUM} custom Trophy tracks. "
                        f"{len(set(picked))} picked, {counts['available']} available. "
                        "Select or install tracks with AI and eight kart starts in Track Library.", **counts)
    if len(picked) > _world_module("custom_packages").MAX_PACKAGES:
        raise SoloError("track", "Too many tracks. Remove some picks in Track Library.")
    return _apply_installed_tracks(doc, picked, tracks["guaranteed"], True, by_id)


def list_tracks(paths: Paths, assets: str, yaml_path: str | None = None) -> dict:
    """The Custom Tracks page. With a YAML each row starts as that YAML has it
    (`custom_tracks`, `required_entries`, `cortex_vortex_track`)."""
    if _is_custom_chaos(paths, yaml_path):
        tracks, counts = _chaos_library(paths, assets)
        rows = [{k: v for k, v in t.items() if k != "descriptor"} for t in tracks]
        return {"tracks": rows, "tracks_path": paths.tracks, "custom_chaos": counts}
    section = _section(read_player_yaml(yaml_path)) if yaml_path else {}
    _expand_track_keys(section, yaml_path)
    listed = _custom_tracks({GAME: section})
    tracks = installed_tracks(paths, assets, listed)
    rows = [{**{k: v for k, v in t.items() if k != "descriptor"}, "start": _start_pick(section, t["descriptor"])}
            for t in tracks]
    cortex = _cortex_pick(section)
    if cortex or _cortex_installed(assets, _loose_tracks(paths, assets)):
        # Collapse byte-identical copies. Different pins remain selectable so
        # a YAML asking for a patched copy keeps the files it pins.
        bundled_copy = _world_module("cortex_vortex").bundled_copy
        ids = {t["id"] for t in tracks if bundled_copy(t["descriptor"])}
        copies = [row for row in rows if row["id"] in ids]
        rows = [row for row in rows if row["id"] not in ids]
        cortex = max([cortex] + [row["start"] for row in copies])
        if _cortex_pick(section):
            group = _yaml_track_groups(listed).get(CORTEX_ID, ())
            if group and _yaml_group_is_guaranteed(section, group[0], listed, group):
                cortex = PICK_OWN_PAD
        rows.insert(0, {"id": CORTEX_ID, "display_name": "Cortex Vortex", "revision": "", "author": "",
                        "modes": ["trophy", "ctr", "relic"], "race_modes": ["trophy", "ctr", "relic", "time_trial"],
                        "time_trial": True, "seed_usable": True, "source": "built-in", "start": cortex})
    return {"tracks": rows, "tracks_path": paths.tracks}


def _section(doc: dict | None) -> dict:
    section = (doc or {}).get(GAME)
    return section if isinstance(section, dict) else {}


def _pins(descriptor: dict) -> list:
    files = descriptor.get("files")
    return sorted(((pin.get("role"), pin.get("sha256"), pin.get("bytes")) for pin in files if isinstance(pin, dict)),
                  key=lambda pin: str(pin[0])) if isinstance(files, list) else []


def _track_key(descriptor: dict):
    return descriptor.get("track_key", descriptor.get("content_id"))


def _yaml_track_groups(listed):
    """Group YAML entries in their original order, by the generator's track identity."""
    canonical = _world_module("destinations").canonical_track_key
    groups = {}
    for descriptor in listed:
        key = _track_key(descriptor) if isinstance(descriptor, dict) else None
        if isinstance(key, str):
            groups.setdefault(canonical(key), []).append(descriptor)
    return groups


def _same_package(listed, descriptor: dict) -> bool:
    """Match a YAML entry to this installed revision of the track by exact file pins."""
    if not isinstance(listed, dict):
        return False
    key = _track_key(listed)
    same_key = (listed.get("id") == descriptor["id"]
                or (listed.get("revision") == descriptor["revision"]
                    and isinstance(key, str)
                    and key in _world_module("destinations").equivalent_track_keys(descriptor["content_id"])))
    return same_key and _pins(listed) == _pins(descriptor)


def _literal_selectors(descriptors) -> set:
    return {name for d in descriptors if isinstance(d, dict)
            for name in (_track_key(d), d.get("display_name")) if isinstance(name, str)}


def _pick_names(descriptor: dict, existing: list, reserved=()) -> set:
    """All selectors for this installed package, including its title in the loaded YAML."""
    if not existing:
        existing = [descriptor]
    names = set()
    plan = _world_module("content_plan")
    for listed in existing:
        current = dict(descriptor)
        key, title = _track_key(listed), listed.get("display_name")
        if isinstance(key, str):
            current["content_id"] = key
        if isinstance(title, str):
            current["display_name"] = title
        names.update(plan.track_names(current, current, reserved))
    return names


def _yaml_pick_names(descriptor: dict, listed: list, existing: list) -> set:
    """Resolve a selector against the loaded YAML, where literal names win in list order."""
    groups = _yaml_track_groups(listed)
    if all(len(group) == 1 for group in groups.values()):
        owners = {name: d for d in listed for name in _literal_selectors([d])}
        return {name for name in _pick_names(descriptor, existing, owners)
                if name not in owners or owners[name] in existing}
    canonical = _world_module("destinations").canonical_track_key
    key = _track_key(descriptor)
    if not isinstance(key, str):
        return set()
    key = canonical(key)
    retained = dict(sorted(((owner, group[0]) for owner, group in groups.items()
                            if isinstance(group[0].get("display_name"), str)),
                           key=lambda entry: str(entry[1].get("id", ""))))
    literal = {name: owner for owner, row in retained.items() for name in _literal_selectors([row])}
    owners = dict(literal)
    for owner, row in retained.items():
        for name in _pick_names(row, [row], literal):
            owners.setdefault(name, owner)
    dropped = {}
    for owner, group in groups.items():
        copies = [row for row in group[1:] if isinstance(row.get("display_name"), str)]
        if copies and owner in retained:
            for name in _pick_names(retained[owner], copies, literal):
                if name not in owners:
                    dropped.setdefault(name, set()).add(owner)
    return {name for name in _pick_names(descriptor, existing, literal)
            if (owners[name] == key if name in owners else dropped.get(name, {key}) == {key})}


def _start_pick(section: dict, descriptor: dict) -> int:
    """How a YAML already has a custom track: 0 off, PICK_POOL or PICK_OWN_PAD."""
    listed = _custom_tracks({GAME: section})
    key = _world_module("destinations").canonical_track_key(descriptor["content_id"])
    group = _yaml_track_groups(listed).get(key, ())
    if not group or not _same_package(group[0], descriptor) or (key == CORTEX_ID and _cortex_pick(section)):
        return 0
    return PICK_OWN_PAD if _yaml_group_is_guaranteed(section, descriptor, listed, group) else PICK_POOL


def _yaml_group_is_guaranteed(section, descriptor, listed, group):
    required = section.get("required_entries")
    return isinstance(required, list) and bool(_yaml_pick_names(descriptor, listed, group) & set(map(str, required)))


def _cortex_pick(section: dict) -> int:
    value = section.get("cortex_vortex_track")
    return {"in_pool": PICK_POOL, "own_pad": PICK_OWN_PAD}.get(value, 0) if isinstance(value, str) else 0


def apply_tracks(paths: Paths, doc: dict, assets: str, picked: list[str], guaranteed: list[str],
                 page: bool = False) -> dict:
    """Put the picked installed tracks into `custom_tracks`, the guaranteed ones
    into `required_entries`, and the Cortex Vortex pick into `cortex_vortex_track`.
    `page` says the Custom Tracks page was shown: the picks then replace what the
    YAML said about the tracks on that page. Without it the YAML keeps what it has."""
    if not picked and not guaranteed and not page:
        return doc
    by_id = {t["id"]: t for t in installed_tracks(paths, assets, _custom_tracks(doc))}
    return _apply_installed_tracks(doc, picked, guaranteed, page, by_id)


def _apply_installed_tracks(doc, picked, guaranteed, page, by_id):
    if set(guaranteed) - set(picked):
        raise SoloError("track", "A guaranteed track must also be picked.")
    listed = _custom_tracks(doc)
    packages = [p for p in picked if p != CORTEX_ID]
    missing = [p for p in packages if p not in by_id]
    if missing:
        raise SoloError("track", f"This track is no longer available for seeds: {missing[0]}", track=missing[0])
    canonical_key = _world_module("destinations").canonical_track_key
    groups = _yaml_track_groups(listed)
    keep_bundled = CORTEX_ID in picked and bool(_cortex_pick(_section(doc)))
    winner_ids = {}
    for track_id in packages:
        descriptor = by_id[track_id]["descriptor"]
        key = canonical_key(descriptor["content_id"])
        group = groups.get(key, ())
        if len(group) > 1 and _same_package(group[0], descriptor):
            winner_ids.setdefault(key, track_id)
    if keep_bundled:
        winner_ids[CORTEX_ID] = CORTEX_ID
    replaced = {track_id: winner_ids[key] for track_id in packages
                if (key := canonical_key(by_id[track_id]["content_id"])) in winner_ids and winner_ids[key] != track_id}
    packages = [track_id for track_id in packages if track_id not in replaced]
    guaranteed = list(dict.fromkeys(replaced.get(track_id, track_id) for track_id in guaranteed))
    unusable = next((p for p in packages if not by_id[p]["seed_usable"]), None)
    if unusable:
        raise SoloError("track", f"{by_id[unusable]['display_name']} supports Time Trial only and cannot use an Adventure pad.", track=unusable)
    keys = [canonical_key(by_id[p]["content_id"]) for p in packages]
    if CORTEX_ID in keys and CORTEX_ID in picked:
        raise SoloError("track", "Pick one Cortex Vortex: the one that comes with CTR AP is already picked.",
                        track=packages[keys.index(CORTEX_ID)])
    twice = next((p for p, key in zip(packages, keys) if keys.count(key) > 1), None)
    if twice:
        same = [p for p, key in zip(packages, keys) if key == keys[packages.index(twice)]]
        if len({by_id[p]["revision"] for p in same}) == 1:
            raise SoloError("track", f"Pick one copy of {by_id[twice]['display_name']}: two installs of version "
                            f"{by_id[twice]['revision']} are picked.", track=twice)
        raise SoloError("track", f"Pick one version of {by_id[twice]['display_name']}.", track=twice)
    import copy
    doc = copy.deepcopy(doc)
    section = doc.setdefault(GAME, {})
    start = _cortex_pick(section)
    cortex = PICK_OWN_PAD if CORTEX_ID in guaranteed else PICK_POOL if CORTEX_ID in picked else 0
    if cortex != start and (page or cortex):
        section["cortex_vortex_track"] = {0: "off", PICK_POOL: "in_pool", PICK_OWN_PAD: "own_pad"}[cortex]
    custom = section.get("custom_tracks", [])
    required = section.get("required_entries", [])
    if custom == {}:
        custom = []
    if not isinstance(custom, list) or not isinstance(required, list):
        return doc  # the world refuses these with its own message
    if page and keep_bundled and cortex == PICK_POOL and (group := groups.get(CORTEX_ID)):
        names = _yaml_pick_names(group[0], custom, group)
        required[:] = [name for name in required if name not in names]
    # A YAML that already lists a picked track must list exactly the installed
    # one: another version or other file pins is a conflict, refused rather
    # than guessed at (round 2 decision 5). The same package is not added
    # twice, and a guarantee the YAML already has is not repeated.
    shown_off = [entry["descriptor"] for entry in by_id.values() if entry["id"] not in picked] if page else []
    for track_id in packages:
        descriptor = by_id[track_id]["descriptor"]
        key = canonical_key(descriptor["content_id"])
        group = groups.get(key, ())
        if group and not _same_package(group[0], descriptor):
            # PS2: the page showed the YAML's own installed build of this same
            # version switched off and this build picked: the page replaces
            # it, below. Another version stays a conflict (round 2 decision 5).
            if all(listed.get("revision") == descriptor["revision"]
                   and any(_same_package(listed, off) for off in shown_off) for listed in group):
                continue
            other = group[0]
            raise SoloError("track", f"This YAML already lists {by_id[track_id]['display_name']} "
                            f"(version {other.get('revision', '?')}) differently from the installed version "
                            f"{by_id[track_id]['revision']}. Remove it from the YAML or leave the track off.",
                            track=track_id)
    if page:  # a row the page showed leaves the YAML as the player set it
        bundled_copy = _world_module("cortex_vortex").bundled_copy
        plan = _world_module("content_plan")
        reserved_modes = {"default", *plan.RETAIL.values()}
        if cortex:
            reserved_modes.add(plan.destinations.CORTEX_VORTEX)
        modes = section.get("track_modes")
        picked_descriptors = [by_id[track_id]["descriptor"] for track_id in packages]
        for entry in by_id.values():
            descriptor = entry["descriptor"]
            existing = [d for d in custom if _same_package(d, descriptor)]
            key = canonical_key(descriptor["content_id"])
            group = groups.get(key, ())
            # Keep the loaded copies available for the generator to transfer
            # any unshared selectors. A picker selection uses the first pins.
            if keep_bundled and key == CORTEX_ID:
                continue
            if key in winner_ids and key != CORTEX_ID:
                if entry["id"] != winner_ids[key]:
                    continue
                existing = group
            reserved = _literal_selectors(d for d in (*custom, *picked_descriptors)
                                          if d not in existing and not _same_package(d, descriptor))
            names = _pick_names(descriptor, existing, reserved) - reserved
            required_names = _yaml_pick_names(descriptor, custom, existing) if existing else names
            if entry["id"] not in picked:
                custom[:] = [d for d in custom if not _same_package(d, descriptor)]
                if existing and isinstance(modes, dict):
                    mode_names = names - reserved_modes
                    if cortex and bundled_copy(descriptor):
                        plan.move_bundled_cortex_modes(modes, mode_names)
                    else:
                        for name in mode_names:
                            modes.pop(name, None)
            if existing and entry["id"] not in guaranteed:
                required[:] = [name for name in required if name not in required_names]
    for track_id in packages:
        descriptor = by_id[track_id]["descriptor"]
        same = [d for d in custom if _same_package(d, descriptor)]
        if not same:
            if "relic_files" in descriptor and _relic_pair_taken(custom, descriptor["relic_files"]):
                # Another entry of this YAML already uses the Relic pair: the
                # track is written as before, so the file keeps passing admission.
                _note(f"{descriptor['display_name']}: Relic Race file not added, "
                      "another track entry of this YAML already uses it")
                descriptor = _without_relic_pair(descriptor)
            custom.append(descriptor)
        for listed_entry in same:
            _carry_relic_pair(listed_entry, descriptor, [d for d in custom if d is not listed_entry])
    for track_id in guaranteed:
        if track_id == CORTEX_ID:
            continue
        descriptor = by_id[track_id]["descriptor"]
        existing = [d for d in custom if _same_package(d, descriptor)]
        key = canonical_key(descriptor["content_id"])
        if key in winner_ids:
            existing = groups[key]
        names = _yaml_pick_names(descriptor, custom, existing)
        if not names.intersection(required):
            # The saved descriptor keeps its exact revision and file pins.
            # Prefer a selector it actually owns in the assembled YAML.
            key = _track_key(existing[0])
            if not names:
                raise SoloError("track", f"{descriptor['display_name']} needs a distinct name or key for its guaranteed pad.",
                                track=track_id)
            required.append(key if key in names else min(names))
    if custom:
        section["custom_tracks"] = custom
    else:
        section.pop("custom_tracks", None)
    if required:
        section["required_entries"] = required
    else:
        section.pop("required_entries", None)
    return doc


def _note(text: str) -> None:
    """A line for the client's solo log (stderr); stdout is the protocol."""
    print(f"[solo] {text}", file=sys.stderr)


def _relic_pins(files) -> tuple:
    return tuple(_pins({"files": files})) if isinstance(files, list) else ()


def _pair_hashes(files) -> tuple:
    """The LEV and VRM hashes of a pin pair, as admit_all compares pairs: by
    hash alone, whatever size an entry declares."""
    if not isinstance(files, list):
        return ()
    by_role = {f.get("role"): f.get("sha256") for f in files if isinstance(f, dict) and type(f.get("role")) is str}
    return (by_role.get("lev"), by_role.get("vrm")) if len(files) == 2 else ()


def _relic_pair_taken(entries, relic_files) -> bool:
    """True when an entry already uses this Relic pair, as its main pair or as
    its own relic_files. admit_all refuses a pair listed twice, comparing the
    hashes only, so a differing declared size is the same pair here too."""
    hashes = _pair_hashes(relic_files)
    return bool(hashes) and any(
        isinstance(d, dict) and hashes in (_pair_hashes(d.get("files")), _pair_hashes(d.get("relic_files")))
        for d in entries)


def _without_relic_pair(descriptor: dict) -> dict:
    """The descriptor as it was written before merged mode builds. Evidence
    rows that name a hash of the removed Relic pair go too: admission takes
    only rows about the entry's own pinned files."""
    plain = {k: json.loads(json.dumps(v)) for k, v in descriptor.items()
             if k not in ("relic_files", "relic_revision", "relic_targets")}
    if isinstance(plain.get("capabilities"), dict):
        plain["capabilities"]["relic"] = False
    kept = {f.get("sha256") for f in plain.get("files", ()) if isinstance(f, dict)}
    if isinstance(plain.get("evidence"), list):
        plain["evidence"] = [row for row in plain["evidence"]
                             if not (isinstance(row, dict) and isinstance(row.get("file_hashes"), list)
                                     and any(type(h) is not str or h not in kept for h in row["file_hashes"]))]
    return plain


def _carry_relic_pair(listed: dict, descriptor: dict, others=()) -> None:
    """A YAML entry written before its track was merged (same race pins, no
    Relic Race of its own) takes the installed entry's Relic pair, so the
    picked track keeps every mode. An entry that already sets a Relic Race or
    its own relic_files stays as the YAML has it, except that an entry naming
    the same Relic pins takes the installed relic_revision: a room finds the
    Relic files by revision and pins, and an older export could carry a label
    the installed files do not. When another entry already uses the Relic
    pair, nothing is carried: admit_all would refuse the repeated pair."""
    relic = descriptor.get("relic_files")
    if relic is None:
        return
    if "relic_files" in listed:
        revision = descriptor.get("relic_revision")
        if (isinstance(revision, str) and _relic_pins(listed["relic_files"]) == _relic_pins(relic)
                and listed.get("relic_revision") != revision):
            listed["relic_revision"] = revision
        return
    capabilities = listed.get("capabilities")
    if "relic_targets" in listed or not isinstance(capabilities, dict) or capabilities.get("relic"):
        return
    if _relic_pair_taken(others, relic):
        _note(f"{descriptor['display_name']}: Relic Race file not added to the loaded entry, "
              "another track entry of this YAML already uses it")
        return
    for key in ("relic_files", "relic_revision", "relic_targets"):
        if key in descriptor:
            listed[key] = json.loads(json.dumps(descriptor[key]))
    capabilities["relic"] = True
    capabilities["time_trial"] = True


def save_room_yaml(paths: Paths, assets: str, picked: list[str], guaranteed: list[str], name: str) -> dict:
    """Write a player YAML with the current track choices and room defaults."""
    if not picked:
        raise SoloError("track", "Pick at least one custom track first.")
    doc = apply_tracks(paths, {"name": name or "Player", "game": GAME, GAME: {}},
                       assets, picked, guaranteed)
    section = doc[GAME]
    known_packages = _world_module("content_plan").PACKAGES
    tracks_root = os.path.join(assets, "tracks")
    index = _store_index(tracks_root)
    for entry in section.get("custom_tracks", []):
        folder = _package_folder(tracks_root, entry, index)  # the entry's own package first (PS2)
        manifest = _small_json(os.path.join(folder, "manifest.json"), DESCRIPTOR_MAX_BYTES, folder) if folder else None
        files = manifest.get("files", []) if isinstance(manifest, dict) else []
        public = any(_same_package(entry, package) for package in known_packages) or _downloadable(entry)
        for file in files:
            if file["role"] != "presentation":
                continue
            source = _small_json(os.path.join(folder, file["path"]), 4096, folder)
            if not isinstance(source, dict) or source.get("schema_version") != 1:
                continue
            provider = source.get("provider")
            if file["path"] == "metadata/saphi-source.json" and provider == "projectsaphi":
                ids = [source.get(key) for key in ("track_id", "lev_media_id", "vrm_media_id")]
                public |= source.get("version") == entry["revision"] and all(type(i) is int and i > 0 for i in ids)
            elif file["path"] == "metadata/seed-source.json" and provider == "ctr-seed":
                track_id = source.get("saphi_track_id")
                public |= type(track_id) is int and 0 < track_id <= 100000000
            elif file["path"] == "metadata/xdelta-source.json" and provider == "xdelta":
                locator = dict(kind="xdelta", patch_sha256=source.get("patch_sha256"),
                               bigfile_index=source.get("bigfile_index"))
                # The client's importer records no source_url (LRG2Pancho has
                # none): a missing one is left out, not written as null, which
                # admission refuses and which made the track "no known public
                # source" (PS2).
                if source.get("source_url") is not None:
                    locator["source_url"] = source.get("source_url")
                try:
                    _world_module("custom_packages").admit(dict(entry, locator=locator))
                except ValueError:
                    continue
                entry["locator"] = locator
                public = True
        if not public:
            raise SoloError("track", f"{entry['display_name']} has no known public source.")
        entry["track_key"] = entry.pop("content_id")
    fd, path = tempfile.mkstemp(prefix="room-tracks-", suffix=".yaml", dir=paths.yamls)
    os.close(fd)
    try:
        dump_yaml(doc, path)
    except Exception:
        os.unlink(path)
        raise
    return {"yaml_path": path}


# ---------------------------------------------------------------------------
# serve


def pid_alive(pid: int) -> bool:
    """False only when the process is known to be gone. A process we may not
    query (access denied) counts as alive."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: exists, not ours to query
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RoomLock:
    """One server per room: an OS file lock on rooms/<id>/serve.lock, held for
    the whole session and released by the OS when the process ends, so a
    crashed server never leaves a stale lock. session.lock beside it only
    tells the client which port the live server uses."""

    def __init__(self, room: str):
        self.path = os.path.join(room, "serve.lock")
        self.handle = None

    def try_acquire(self) -> bool:
        handle = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.handle = handle
        return True

    def release(self) -> None:
        if self.handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        self.handle.close()
        self.handle = None


def room_running(room: str) -> bool:
    """True while a server holds the room lock (probe and let go at once)."""
    if not os.path.isfile(os.path.join(room, "serve.lock")):
        return False
    probe = RoomLock(room)
    if probe.try_acquire():
        probe.release()
        return False
    return True


def live_lock(room: str) -> dict | None:
    """The running server's session facts, or None when no server runs."""
    if not room_running(room):
        return None
    try:
        return read_json(os.path.join(room, "session.lock"))
    except (OSError, ValueError):
        return {"pid": None, "port": None}  # starting: not written yet


def _listen_socket(port: int):
    """The server's own listening socket. Windows: exclusive use, so no other
    program can bind the port while we hold it. POSIX: SO_REUSEADDR, so a
    port in TIME_WAIT from our last session is usable (a port with a live
    listener never is)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
        sock.listen(16)
        sock.setblocking(False)
        return sock
    except OSError:
        sock.close()
        return None


def port_answers(port: int) -> bool:
    """Something already answering on the port is never ours to reuse."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(0.2)
    try:
        return probe.connect_ex((HOST, port)) == 0
    finally:
        probe.close()


_SAVE_LOCK = threading.Lock()


def _atomic_save(ctx) -> bool:
    """Write the save to a unique temp file, fsync, then replace. Serialized:
    the saver thread and the check handler both call it. A failed save
    leaves the save dirty, so the saver thread retries until one succeeds;
    the client's check journal also resends checks on the next connect."""
    import pickle
    import zlib
    with _SAVE_LOCK:
        tmp = None
        try:
            encoded = zlib.compress(pickle.dumps(ctx.get_save()))
            folder = os.path.dirname(os.path.abspath(ctx.save_filename))
            fd, tmp = tempfile.mkstemp(prefix=".apsave-", suffix=".tmp", dir=folder)
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, ctx.save_filename)
            tmp = None
        except Exception as error:
            ctx.logger.exception(error)
            ctx.save_dirty = True
            return False
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        ctx.save_dirty = False
        return True


SAVE_RETRY_SECONDS = 2.0


def _start_saver(ctx) -> None:
    """Replaces MultiServer's saver thread, which clears save_dirty even
    after a failed save. This one clears it only on success (_atomic_save)."""
    def loop():
        while not ctx.exit_event.is_set():
            time.sleep(SAVE_RETRY_SECONDS)
            if ctx.save_dirty:
                _atomic_save(ctx)
    threading.Thread(target=loop, daemon=True).start()


def _read_save(path: str):
    import zlib
    from Utils import restricted_loads
    with open(path, "rb") as handle:
        return restricted_loads(zlib.decompress(handle.read()))


def _save_matches_room(path: str, ctx) -> bool:
    """The save loads and passes the checks MultiServer's set_save makes
    (same players, not newer than the server), with the keys it reads."""
    try:
        data = _read_save(path)
    except Exception:
        return False
    needed = ("version", "connect_names", "received_items", "location_checks", "hints_used", "hints",
              "name_aliases", "client_game_state", "client_connection_timers", "client_activity_timers",
              "random_state")
    option_keys = ("hint_cost", "location_check_points", "server_password", "password", "release_mode",
                   "remaining_mode", "collect_mode", "item_cheat", "compatibility")
    if not (isinstance(data, dict) and all(key in data for key in needed)):
        return False
    options = data.get("game_options")
    if options is not None and not (isinstance(options, dict) and all(k in options for k in option_keys)):
        return False
    return data["connect_names"] == ctx.connect_names and data["version"] <= ctx.save_version


def prepare_save(save_file: str, ctx) -> str:
    """Before a start: keep a good save as .bak; restore a good .bak over a
    damaged or foreign save; refuse when there is no good one."""
    bak = save_file + ".bak"
    if not os.path.isfile(save_file):
        if os.path.isfile(bak) and _save_matches_room(bak, ctx):
            shutil.copyfile(bak, save_file)
            return "restored"
        return "new"
    if _save_matches_room(save_file, ctx):
        return "ok"  # .bak is refreshed once the save has been applied (load_save)
    damaged = save_file + ".damaged-" + time.strftime("%Y%m%d%H%M%S")
    os.replace(save_file, damaged)
    if os.path.isfile(bak) and _save_matches_room(bak, ctx):
        shutil.copyfile(bak, save_file)
        return "restored"
    raise SoloError("save", "The save of this solo seed is damaged and has no good backup.",
                    damaged=os.path.basename(damaged))


def load_save(ctx, save_file: str) -> None:
    """MultiServer's init_save logs a save it cannot apply and starts a new
    game, which the next check would then write over. Here a save that
    cannot be applied stops the start instead, and only a save that applied
    becomes the new .bak."""
    ctx.save_filename = save_file
    ctx.saving = True
    if os.path.isfile(save_file):
        try:
            ctx.set_save(_read_save(save_file))
        except Exception as error:
            raise SoloError("save", f"The save of this solo seed could not be loaded: {error}")
        bak = save_file + ".bak"
        shutil.copyfile(save_file, bak + ".tmp")
        os.replace(bak + ".tmp", bak)
    _start_saver(ctx)


def room_file_path(room: str, meta: dict) -> str:
    """room.json names the room file. It must be a plain file in the room
    folder with the recorded SHA-256, so an edited room.json cannot point the
    server (and its save) somewhere else."""
    name = meta.get("room_file")
    if not isinstance(name, str) or not name or os.path.basename(name) != name or name in (".", ".."):
        raise SoloError("room", "room.json does not name a room file in its folder.")
    path = os.path.join(room, name)
    if os.path.islink(path) or not os.path.isfile(path):
        raise SoloError("room", "The room file is missing.")
    if meta.get("room_sha256") and sha256_file(path) != meta["room_sha256"]:
        raise SoloError("room", "The room file does not match room.json.")
    return path


async def _start_local_server(ports, start, *, windows):
    """Keep the loopback socket bound from port selection through WebSocket startup."""
    first, last = ports
    fallback = windows and ports == (PORT_FIRST, PORT_LAST)
    candidates = list(range(first, last + 1))
    if fallback:
        # Windows can refuse the entire preferred range without a visible listener.
        candidates.append(0)
    for candidate in candidates:
        if candidate and port_answers(candidate):
            continue
        sock = _listen_socket(candidate)
        if sock is None:
            continue
        try:
            host, actual = sock.getsockname()
            allowed = actual == candidate if candidate else 49152 <= actual <= 65535
            if host != HOST or not allowed:
                sock.close()
                continue
            server = await start(sock=sock)
        except OSError:
            sock.close()
            continue
        except BaseException:
            sock.close()
            raise
        return server, actual, candidate == 0
    if fallback:
        raise SoloError("ports", "Play Solo could not open a local server, even on a Windows-assigned port.")
    raise SoloError("ports", f"No free port between {first} and {last}.")


def check_ports(ports: tuple[int, int], *, allow_test_ports: bool = False) -> tuple[int, int]:
    """Keep the production range fixed; tests inject an explicit Python argument."""
    first, last = ports
    if (first, last) != (PORT_FIRST, PORT_LAST) and not allow_test_ports:
        raise SoloError("ports", f"The solo port range is {PORT_FIRST} to {PORT_LAST}.")
    if not (1024 <= first <= last <= 65535):
        raise SoloError("ports", "Invalid port range.")
    return first, last


def verify_room_players(room: str, meta: dict) -> list:
    # Check every player in the actual archive before acquiring a save lock.
    facts = room_facts(read_multidata(room_file_path(room, meta)))
    # The original single-player metadata predates the slots array. Validate
    # its complete player record, just as we do for the current format.
    if "slots" not in meta and not {"slot", "slot_id", "locations_total"} <= meta.keys():
        raise SoloError("room", "The installed CTR room is missing player metadata.")
    if (type(meta.get("room_schema")) is not int or meta["room_schema"] != ROOM_SCHEMA
            or facts["seed_name"] != meta.get("seed_name") or facts["slots"] != room_players(meta)):
        raise SoloError("room", "The installed CTR room metadata does not match the room file.")
    return facts["slots"]


def serve(paths: Paths, room_id: str, game_pid: int | None, ports: tuple[int, int],
          password: str | None, *, player: str | None = None, allow_test_ports: bool = False) -> int:
    ports = check_ports(ports, allow_test_ports=allow_test_ports)
    room = paths.room_dir(room_id)
    meta_path = os.path.join(room, "room.json")
    if not os.path.isfile(meta_path):
        raise SoloError("bad_room", "That solo room does not exist.", room_id=room_id)
    meta = read_json(meta_path)
    players = verify_room_players(room, meta)
    selected = player if player is not None else players[0]["name"]
    slot = next((row for row in players if row["name"] == selected), None)
    if slot is None:
        raise SoloError("player", "The selected player does not belong to this room.")
    lock = RoomLock(room)
    if not lock.try_acquire():
        info = live_lock(room) or {}
        raise SoloError("running", "This room already has a running server.",
                        port=info.get("port"), pid=info.get("pid"))
    try:
        return _serve_locked(paths, room, room_id, meta, game_pid, ports, password, slot)
    finally:
        try:
            os.remove(os.path.join(room, "session.lock"))
        except OSError:
            pass
        lock.release()


def _serve_locked(paths: Paths, room: str, room_id: str, meta: dict, game_pid: int | None,
                  ports: tuple[int, int], password: str | None, slot: dict) -> int:
    import asyncio
    import functools
    import logging
    import MultiServer
    import websockets

    room_file = room_file_path(room, meta)
    save_file = os.path.splitext(room_file)[0] + ".apsave"
    password = password or None

    log = logging.getLogger()
    log.setLevel(logging.INFO)
    handler = logging.FileHandler(os.path.join(room, "server.log"), encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)

    ctx = MultiServer.Context(HOST, 0, None, password, location_check_points=1, hint_cost=10,
                              item_cheat=False, release_mode="auto", collect_mode="auto",
                              countdown_mode="auto", remaining_mode="goal", auto_shutdown=0,
                              compatibility=2, log_network=False)
    ctx.load(room_file, True)
    ctx._save = lambda exit_save=False: _atomic_save(ctx)  # noqa: E731
    save_state = prepare_save(save_file, ctx)
    log.info("solo serve: room %s, save %s", room_id, save_state)
    load_save(ctx, save_file)
    if len(room_players(meta)) > 1:
        ctx.release_mode = "auto"
        ctx.collect_mode = "auto"
        ctx.remaining_mode = "goal"
        # MultiServer marks the goal after auto-release has written its check
        # batches. Persist the final status before the next slot can start.
        from NetUtils import ClientStatus
        original_status = ctx.on_client_status_change

        def update_status(team, player):
            original_status(team, player)
            if ctx.client_game_state[team, player] == ClientStatus.CLIENT_GOAL:
                _atomic_save(ctx)

        ctx.on_client_status_change = update_status
    # The room's embedded server options and a loaded save both set the
    # passwords. Use only an explicitly requested session password; by
    # default the loopback-only solo server has no password or admin password.
    ctx.password = password
    ctx.server_password = None
    # Save on every check batch, so a crash cannot lose a check.
    original_checks = MultiServer.register_location_checks
    batches = 0
    max_register_ms = max_save_ms = 0.0

    def register_location_checks(c, team, slot, locations, *args, **kwargs):
        nonlocal batches, max_register_ms, max_save_ms
        start = time.perf_counter()
        result = original_checks(c, team, slot, locations, *args, **kwargs)
        registered = time.perf_counter()
        _atomic_save(c)
        max_save_ms = max(max_save_ms, (time.perf_counter() - registered) * 1000)
        max_register_ms = max(max_register_ms, (registered - start) * 1000)
        batches += 1
        return result

    MultiServer.register_location_checks = register_location_checks
    if ctx.seed_name != meta.get("seed_name"):
        raise SoloError("room", "The room file does not match room.json.")

    async def run() -> int:
        start = functools.partial(websockets.serve, functools.partial(MultiServer.server, ctx=ctx),
                                  extensions=[MultiServer.server_per_message_deflate_factory])
        server, port, dynamic = await _start_local_server(ports, start, windows=os.name == "nt")
        ctx.port = port
        ctx.server = server
        write_json_atomic(os.path.join(room, "session.lock"),
                          {"pid": os.getpid(), "port": port, "seed_name": ctx.seed_name,
                           "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        emit("ready", port=port, port_source="windows" if dynamic else "fixed",
             password=password or "", seed_name=ctx.seed_name,
             slot=slot["name"], slot_id=slot["slot_id"], player_count=len(room_players(meta)),
             slots=room_players(meta), room_id=room_id)
        loop = asyncio.get_running_loop()
        lines: asyncio.Queue = asyncio.Queue()

        def read_stdin():
            for line in sys.stdin:
                loop.call_soon_threadsafe(lines.put_nowait, line.rstrip("\r\n"))
            loop.call_soon_threadsafe(lines.put_nowait, None)  # EOF: the client is gone

        threading.Thread(target=read_stdin, daemon=True).start()

        async def watchdog():
            while game_pid:
                await asyncio.sleep(1.0)
                if not pid_alive(game_pid):
                    lines.put_nowait(None)
                    return

        watch = asyncio.create_task(watchdog())
        reason = "exit"
        while not ctx.exit_event.is_set():
            try:
                line = await asyncio.wait_for(lines.get(), 0.5)
            except asyncio.TimeoutError:
                continue
            if line is None:
                reason = "client_gone"
                break
            if line.strip() == "/save":
                emit("saved", ok=_atomic_save(ctx))
                continue
            if line.strip() == "/exit":
                break
            if line.strip():
                ctx.commandprocessor(line)
        watch.cancel()
        _atomic_save(ctx)
        ctx.exit_event.set()
        server.close()
        await server.wait_closed()
        log.info("CTR check batches=%d max_register_ms=%.3f max_save_ms=%.3f",
                 batches, max_register_ms, max_save_ms)
        emit("stopped", reason=reason)
        return 0

    return asyncio.run(run())


# ---------------------------------------------------------------------------
# Entry point


def build_parser() -> argparse.ArgumentParser:
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description="CTR solo runtime wrapper")
    parser.add_argument("--runtime", default=here, help="solo-runtime folder")
    parser.add_argument("--solo", default=None, help="writable solo folder (default <client>/solo)")
    parser.add_argument("--apworld", default=None, help="ctr.apworld (default <client>/ctr.apworld)")
    parser.add_argument("--core", default=None, help="Archipelago core (default <runtime>/archipelago)")
    parser.add_argument("--track-folders", action="store_true",
                        help="the client keeps each track in its own folder in assets/tracks")
    parser.add_argument("--apworld-sha256", default=None, help="expected ctr.apworld SHA-256")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    cmd = sub.add_parser("regenerate")
    cmd.add_argument("--room", required=True)
    cmd.add_argument("--assets", default=None)
    cmd = sub.add_parser("tracks")
    cmd.add_argument("--assets", default=None, help="the client's assets folder (default <client>/assets)")
    cmd.add_argument("--yaml", default=None, help="start each track as this YAML has it")
    cmd = sub.add_parser("save-room-yaml")
    cmd.add_argument("--assets", default=None)
    cmd.add_argument("--name", default=None)
    cmd.add_argument("--track", action="append", default=[])
    cmd.add_argument("--guarantee", action="append", default=[])
    cmd = sub.add_parser("describe")
    cmd.add_argument("--yaml", default=None, help="report the overlay options' values in this YAML")
    for name in ("validate", "generate", "preview-pads", "preview-pool"):
        cmd = sub.add_parser(name)
        inputs = cmd.add_mutually_exclusive_group(required=True)
        inputs.add_argument("--yaml")
        inputs.add_argument("--players-file", help="JSON array of one to four named player YAML selections")
        cmd.add_argument("--name", default=None)
        cmd.add_argument("--set", action="append", default=[], metavar="OPTION=VALUE")
        cmd.add_argument("--set-file", default=None, help="JSON list of OPTION=VALUE overrides")
        cmd.add_argument("--stamp-requires", action="store_true",
                         help="add requires: for a YAML this client wrote (presets, options screen)")
        cmd.add_argument("--assets", default=None, help="the client's assets folder (default <client>/assets)")
        cmd.add_argument("--track", action="append", default=[], metavar="PACKAGE_ID",
                         help="include this installed custom track (repeatable)")
        cmd.add_argument("--guarantee", action="append", default=[], metavar="PACKAGE_ID",
                         help="give this picked track an Adventure pad (repeatable)")
        cmd.add_argument("--tracks-page", action="store_true",
                         help="the Custom Tracks page was shown: the picks replace the YAML's own")
        if name in ("generate", "preview-pads", "preview-pool"):
            cmd.add_argument("--seed", type=int, default=None)
            cmd.add_argument("--preset", default=None)
    cmd = sub.add_parser("import-yaml")
    cmd.add_argument("file")
    cmd = sub.add_parser("import-room")
    cmd.add_argument("file")
    cmd = sub.add_parser("serve")
    cmd.add_argument("--room", required=True)
    cmd.add_argument("--player", help="AP player name assigned to the loaded Adventure save")
    cmd.add_argument("--game-pid", type=int, default=None)
    cmd.add_argument("--port-first", type=int, default=PORT_FIRST)
    cmd.add_argument("--port-last", type=int, default=PORT_LAST)
    cmd.add_argument("--password", default=None)
    return parser


def main(argv: list[str] | None = None, *, allow_test_ports: bool = False) -> int:
    args = build_parser().parse_args(argv)
    runtime = os.path.abspath(args.runtime)
    client = os.path.dirname(runtime)
    paths = Paths(runtime, args.solo or os.path.join(client, "solo"),
                  args.apworld or os.path.join(client, "ctr.apworld"),
                  args.core or os.path.join(runtime, "archipelago"))
    paths.track_folders = args.track_folders
    try:
        paths.ensure()
        if args.command == "list":
            bootstrap_core(paths, load_worlds=False)
            emit("result", **list_all(paths))
            return 0
        apworld_sha = check_apworld(paths, args.apworld_sha256)
        if args.command == "serve":
            bootstrap_core(paths, load_worlds=True)
            return serve(paths, args.room, args.game_pid, (args.port_first, args.port_last), args.password,
                         player=args.player, allow_test_ports=allow_test_ports)
        emit("progress", phase="Starting runtime")
        if args.command in ("validate", "generate", "regenerate", "import-yaml", "import-room"):
            clear_tmp(paths)
        if args.command not in ("preview-pads", "preview-pool"):
            bootstrap_core(paths, load_worlds=True)
        assets = os.path.abspath(getattr(args, "assets", None) or os.path.join(client, "assets"))
        setup = args.command in ("validate", "generate", "preview-pads", "preview-pool")
        if setup and args.set_file:
            settings = read_json(args.set_file)
            if not isinstance(settings, list) or not all(isinstance(s, str) for s in settings):
                raise SoloError("option", "The options file must contain a list of overrides.")
            args.set.extend(settings)
        tracks = ({"assets": assets, "picked": args.track, "guaranteed": args.guarantee,
                   "page": args.tracks_page}
                  if setup else None)
        if args.command in ("preview-pads", "preview-pool"):
            if args.yaml:
                args.yaml = os.path.abspath(args.yaml)
            if args.players_file:
                args.players_file = os.path.abspath(args.players_file)
            preview = preview_pool if args.command == "preview-pool" else preview_pads
            emit("result", **preview(paths, args, tracks))
        elif args.command == "describe":
            emit("result", **describe(paths, args.yaml))
        elif args.command == "tracks":
            emit("result", **list_tracks(paths, assets, args.yaml))
        elif args.command == "save-room-yaml":
            emit("result", **save_room_yaml(paths, assets, args.track, args.guarantee, args.name))
        elif args.command == "validate":
            emit("result", **validate(paths, args.yaml, args.name, args.set, args.stamp_requires, tracks,
                                      args.players_file))
        elif args.command == "generate":
            emit("result", **generate(paths, args.yaml, args.name, args.set, args.stamp_requires,
                                      args.seed, args.preset, apworld_sha, tracks, args.players_file))
        elif args.command == "regenerate":
            emit("result", **regenerate(paths, args.room, apworld_sha, assets))
        elif args.command == "import-yaml":
            emit("result", **import_yaml(paths, args.file))
        elif args.command == "import-room":
            emit("result", **import_room(paths, args.file, apworld_sha))
        return 0
    except SoloError as error:
        emit("error", kind=error.kind, message=error.message, **error.detail)
        return 2
    except Exception as error:  # last resort: the client shows "Solo runtime is damaged"
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("error", kind="internal", message=f"{error.__class__.__name__}: {error}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
