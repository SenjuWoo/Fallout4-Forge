# STATE - Fallout 4 Forge

- Version: 0.3.0. Public repository https://github.com/SenjuWoo/Fallout4-Forge (MIT).
- Releases: RELEASE_LINE
  Previous: v0.2.0 (commit 2921264, asset sha256
  25221de8609cd71320fc432f006521ccbe90189a439d110ed0c694b364f81ce4). Older releases: `gh release list`.
- Phase: PLAN.md (0.3.0 quality upgrade, U01-U36) complete. Earlier work orders: docs/PLAN-ARCHIVE.md.

## NEXT ACTION

None in the plan. Start a session with `f4forge verify --quick` (a few seconds; `failures` must be empty) and this
file; `f4forge game` must read runtime 1.11.240.0. Candidates for the next version are under "Gaps and open items".

## Build / run

- Install or update: `Install.ps1` from an ordinary terminal (not a packaged desktop app's agent shell).
- Loop: `f4forge verify --quick`. Milestone gate: `f4forge verify` (about 2 minutes; needs the game for the
  installed checks, which are skipped by name without it). Suite alone: `python tests/run_tests.py`.
- Worker: `f4forge worker build` (.NET 10 SDK, locked restore). Index: `f4forge index` after the load order changes.
- Release: bump `src/f4forge/__init__.py` and the mirrors, push, wait for CI on that commit, tag `vX.Y.Z`.
- Log: `<HOME>\logs\f4forge.log` (forge home, see LOCAL.md); it records each call's exit code, seconds and error
  and rolls to `f4forge.log.1` at 1 MB.

## Done

- 2026-12-03 0.3.0 quality upgrade (PLAN.md U01-U36): one gate (`verify`), write paths confined and receipts made
  durable, hostile input handled in every reader, records overrides and the leveled merge corrected (167/167 lists
  equal to the installed Bashed Patch), worker on .NET 10, release assets with manifest, receipt and provenance,
  test isolation, agent read load cut.
- 2026-12-01 0.2.0 make/edit/patch any mod; 0.1.4 Caprica fix; 0.1.3 packaged-app redirect repair.
- 2026-11-15 0.1.0-0.1.1 M0-M10: CLI, game discovery, tools, archives, records, Papyrus, assets, frameworks,
  projects, installer, CI, release. Details: docs/PLAN-ARCHIVE.md and CHANGELOG.md.

## Evidence (0.3.0; commands and commits per task in PLAN.md)

| Tier | Result |
|---|---|
EVIDENCE_ROWS
| Load / gameplay | NOT RUN (the forge never claims these) |

## Gaps and open items

- FO4Edit `-script:`: the 4.1.5f executable holds the switch, but a sandbox run did not exit in 240 s. A watched run
  must show which dialog blocks it before `xedit script` can exist.
- `records merge-leveled` into an existing target keeps lists written by an earlier run that are no longer
  contested; write to a fresh target, or delete the old one first.
- `records validate` reports engine-hardcoded FormIDs (below 0x800, absent from Fallout4.esm) as dangling links;
  a fact for the hardcoded range is needed before they can be excluded.
- Load order: whether the engine sorts by the ESM flag alone or also by the .esm/.esl extension is not a recorded
  fact; the forge uses the order `loadorder` reads and never reorders.
- Overrides of WRLD/QUST without children and CELL/REFR/INFO overrides are proven on installed plugins only; no
  synthetic fixture reproduces them, so CI does not cover them.
- Caprica: one 51 s compile was seen under heavy disk load and not reproduced (normal: about 1.5 s); it fails with
  "Import failed!" when the source folder has a sibling with a non-ASCII name.
- Blender stale-output check and the installer's skill-backup pruning and `-RemoveHome` stop are covered by mocks
  or parse checks only.
- commonlibf4 pin is one commit range behind upstream; pins move only through `tools pin` and the native CI job.
- Two folders in the tools root belong to pins that moved before 0.3.0 and are not in the receipt (PyNifly 30.3.0,
  Collective Modding Toolkit 0.6.3); the forge never deletes what it does not own.
- Python 3.10 is past its end of life but still passes CI; `requires-python` stays at 3.10 until it stops passing.
- A third-party FOMOD is not exercised (none on this PC); the MCP server spawned by a desktop client is not
  measured; animation (HKX) and interface (SWF) are knowledge-only; Creation Kit jobs and CKPE deployment are dry
  runs only; in-game load of forge-written archives is NOT RUN.
- Agent shells started by a packaged desktop app redirect %LOCALAPPDATA% writes; `doctor` shows it under
  `home.redirect`. Run state-writing commands from an ordinary terminal.
- Bundle hand-off for the bundle owner: `docs/BUNDLE-ROW.md`.

## Log

- 2026-11-15 0.1.0 and 0.1.1 built, published, verified.
- 2026-11-25 presentation pass (README, images).
- 2026-12-01 0.1.3, 0.1.4, 0.2.0.
- 2026-12-03 0.3.0: audit of every module (65 reproduced defects across write paths, format readers and records),
  fixed in three groups with a test file each, gate and release.
