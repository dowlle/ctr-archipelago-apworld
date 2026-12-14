"""Run the publication gate's canonical core check for the packed CTR world.

Run from the clean Archipelago checkout. Use its template generator and
Generate.py so the check exercises the default options a player would get.
"""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def check(report: dict, root: Path) -> int:
    sys.path.insert(0, str(Path.cwd()))
    from worlds.AutoWorld import AutoWorldRegister
    from Options import generate_yaml_templates
    from Utils import get_file_safe_name

    archive = Path.cwd() / "custom_worlds" / "ctr.apworld"
    games = sorted((name, world.__module__) for name, world in AutoWorldRegister.world_types.items()
                   if world.__module__ == "worlds.ctr" or world.__module__.startswith("worlds.ctr."))
    if not archive.is_file() or "Crash Team Racing" not in dict(games):
        raise RuntimeError(f"Crash Team Racing was not registered from {archive}")
    for game, module in games:
        source = Path(sys.modules[module].__file__).resolve()
        if not source.is_relative_to(archive):
            raise RuntimeError(f"{game} loaded from {source} instead of {archive}")

    with tempfile.TemporaryDirectory() as templates:
        generate_yaml_templates(templates, generate_hidden=True)
        for number, (game, module) in enumerate(games, 1):
            folder = root / f"game-{number}"
            players = folder / "players"
            players.mkdir(parents=True)
            output = folder / "output"
            output.mkdir()
            template = Path(templates) / (get_file_safe_name(game) + ".yaml")
            shutil.copyfile(template, players / "Player1.yaml")
            run = subprocess.run(
                [sys.executable, "Generate.py", "--player_files_path", str(players),
                 "--outputpath", str(output), "--seed", str(report["seed"]),
                 "--multi", "1", "--spoiler", "0", "--skip_output"],
                capture_output=True, text=True,
            )
            log = run.stdout + run.stderr
            (folder / "generation.log").write_text(log, encoding="utf-8")
            print(log)
            report["games"].append(dict(game=game, source=sys.modules[module].__file__,
                                        template=template.name, returncode=run.returncode))
            if run.returncode:
                report["status"] = "failed"
                return run.returncode
    report["status"] = "passed"
    return 0


if __name__ == "__main__":
    root = Path.cwd() / "canonical_output"
    root.mkdir(exist_ok=True)
    report = dict(module="ctr", seed=0, mode="canonical-core", games=[], status="error")
    try:
        sys.exit(check(report, root))
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        (root / "canonical-smoke.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
