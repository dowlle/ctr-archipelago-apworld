# CTR world CI

`.github/workflows/ctr-world.yml` runs `pytest worlds/ctr`, packs `ctr.apworld` and fuzzes the packed file. The fuzz arms are defined once, in `ctr-world-matrix.yml`. `.github/scripts/ctr_fuzz_tiers.py` picks how many of them a run gets.

## Canonical default

The `canonical-default` arm runs this repository's `check_ctr_default.py` from the clean Archipelago checkout. It requires the registered CTR world to come from `custom_worlds/ctr.apworld`, writes Archipelago's generated default template as the only player and runs `Generate.py` with seed 0 and `--skip_output`. Failures retain the report in `canonical_output`, along with the player YAML and generation log when available.

When updating the publication gate, compare both checks using the same AP version and packed world. Set `PYTHONHASHSEED=0` for the comparison so set-valued defaults have the same ordering. Compare the generated YAML, archive source, generation exit status and `canonical-smoke.json`. Both checks must reject an unpacked world shadowing the archive.

## Fuzz tiers

| Tier | Arms | When |
|---|---|---|
| none | no fuzz; pytest and pack still run | a draft pull request, and a pull request that changes only safe paths |
| pr | the 19 arms in `PR_ARMS` | every other pull request, every push to `main`, and every push to `dev/**` |
| full | every arm in `ctr-world-matrix.yml` | pushes to `release/**` and `ci/**`, the nightly run, manual runs (including the run before a tag), and pull requests with the `full-fuzz` label |

A draft gets its fuzz arms when it is marked ready for review. A `full-fuzz` label on a draft still selects the full tier. A newer push to a pull request or to `main` cancels the older run. The fuzz job runs at most 12 arms at once, because the account's 20 hosted runners are shared with native CI. Full release verification can run locally or on GitHub Actions.

Safe paths are `worlds/ctr/tools/solo/` (and the previous `worlds/ctr/solo/` path for renames), `worlds/ctr/docs/`, `worlds/ctr/test/`, any `.md` file, and the version files `worlds/ctr/version.py`, `worlds/ctr/archipelago.json` and `worlds/ctr/datapackage_manifest.json`. A pull request is classified on its whole file list, so one generation file anywhere in it selects the pr tier. A push is never tier none.

The pr tier covers each generation family at least once:

| Family | Arms |
|---|---|
| item box count | `box-count-0`, `box-count-1`, `box-count-15`, `box-count-50` (Tracker) on a synthetic 50-spot archive |
| default | `canonical-default`, `default`, `no-restrictive-starts` |
| content plan | `content-plan-vanilla`, `content-plan-full`, `content-plan-132` |
| cups | `gem-cups-7-random`, `gem-cups-2-random-gauntlet` |
| bosses | `content-plan-bosses` |
| pads | `pads-all-ut` (every pad overlay at once, through Universal Tracker), `pads-pool-large` (fourfold counted pool and high token/relic weights) |
| Universal Tracker | `check-ut` |
| determinism | `check-determinism`, `check-static-output` |
| track fill | `track-fill` runs 100 cases in the pr tier and 500 in the full tier. Both use `track-fill-meta.yaml` and `ctr_track_fill_hook.py`. |

The classifier's own tests fail if a family loses its last arm. A change that only matters to an arm outside the pr tier (for example one pads overlay or a gem-cups meta) should get the `full-fuzz` label.

## The full-fuzz label

Add `full-fuzz` to a pull request, then push or re-run the CTR world workflow (Re-run all jobs): the classify job reads the labels live, so that run and every later push use the full tier until the label is removed. Adding or removing a label does not start a run by itself, so it never cancels or replaces running checks.

## What starts a run

The workflow runs only for changes under `worlds/ctr/`, `.github/fuzz/`, `.github/scripts/`, its own file, `ci-requirements.txt` (pytest installs it), or an `.md` file. Other files start no CTR world run, as before. The fuzz arms install the pinned Archipelago release and the packed `ctr.apworld`, so other files never reach a fuzz arm; Archipelago core files in this repository do reach the pytest job, so after an upstream sync of core files, run the workflow by hand.

## Nightly and before a tag

- The schedule (03:17 UTC, on `main`) only dispatches a full run on `main`. GitHub runs schedules from the default branch.
- A failed nightly run opens one issue titled "Nightly CTR fuzz failure", with the failing arms and, for each failed generation, its run number, YAML file and error line (the pinned fuzzer draws a random Archipelago seed and does not log it); later failures add a comment to that issue while it is open. The failing YAMLs are in the run's `fuzz-failure-<arm>` artifacts.
- Before tagging, run pytest, pack the exact apworld commit once, and pass every full-tier arm in `ctr-world-matrix.yml` using the inputs, run counts, hooks and acceptance checks in `ctr-world.yml`. Use Linux for the determinism arm. Keep the Git commit and tree IDs, packed SHA-256, input revisions and per-arm verdicts with the release receipt. Each arm starts from that archive. The box-count arms derive their fixtures from it as specified in the workflow.
- For local release preparation, give that same archive to the native assembler and verify the assembled pair as described in the native release checklist. If using the optional hosted `release-prepare` workflow, supply the matching full-tier GitHub Actions run ID as `apworld_run_id`.

## Required check

`ctr-world summary` passes only when every job its tier needs passed. Use this summary for branch protection rules that require a check from this workflow. The pr and none tiers skip individual arms.
