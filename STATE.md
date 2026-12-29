# STATE - Fallout 4 Forge

Latest change, 0.5.2 (2026-12-29): see the top of `CHANGELOG.md`; evidence in `QUALITY.md`. The open rows of the audit of that day are in the bundle's `PLAN.md` (T01).

- Version: 0.5.2. Public repository https://github.com/SenjuWoo/Fallout4-Forge (MIT); the latest release is the
  newest `v` tag (`gh release list`).
- Open work: PLAN.md. Release path: docs/RELEASE.md. Agent contract: AGENTS.md.
- This checkout is the live install (DECISIONS D2): a change here is live at once; the installed skill copies and the
  records worker follow with `Install.ps1`.

## Last known good (0.5.2, 2026-12-29)

- `v0.5.2` on 2839854: CI 52636494437, CodeQL 52636493295, release run 52637323924 green, 0 alerts; zip sha256
  `ff5eb9f4…` attested and rebuilt byte-identical; installed, `doctor` exit 0.
- 0.5.0 full gate (067854a, 2026-12-22): `f4forge verify` without failures.
- Proven by running: one project with nine kinds from `new` to a validated zip; `tex convert` keeps the pixel values of
  tagged PNGs; the records worker built from this source, `records validate` with engine-created records; `logs` on a
  real F4SE log folder.
- Texture facts come from a census of the texture archives in one modded Data folder (62,172 textures in 103 mod
  archives, plus the vanilla ones).
- Installed truth read by `f4forge game`: runtime 1.11.240.0, F4SE 0.7.9 matching, Creation Kit 1.11.246.0.
- Load and gameplay tiers: NOT RUN (the forge never claims them).

## Next action

P02 in PLAN.md (a watched FO4Edit `-script:` run, owner). A session starts with this file and `f4forge verify --quick` (`failures` must be empty).

## Commands

- Install or update: `START-HERE.bat` (or `Install.ps1`) from an ordinary terminal, not a packaged app's shell.
- Loop: `f4forge verify --quick`. Gate: `f4forge verify` (about 1 minute on this PC, longer under disk load;
  installed checks are skipped by name without the game). Suite alone: `python tests/run_tests.py`.
- Worker: `f4forge worker build` (.NET 10 SDK, locked restore). Index: `f4forge index` after the load order changes.
- Log: `<HOME>\logs\f4forge.log` (forge home, see LOCAL.md): each call's exit code, seconds and error; rolls to
  `f4forge.log.1` at 1 MB.

## Open limits

- Caprica fails with "Import failed!" when the source folder has a sibling with a non-ASCII name; one 51 s compile
  was seen under heavy disk load (normal: about 1.5 s).
- Blender stale-output check and the installer's skill-backup pruning and `-RemoveHome` stop are covered by mocks
  or parse checks only.
- Pins move through `tools pin` (release assets) or a lock edit plus `tools sync` (clones), proven by the native and
  worker CI jobs; `upstreams.json` records each upstream and every deliberate hold (F4SE source stays on v0.7.9).
- Python 3.10 is past its end of life but still passes CI; `requires-python` stays at 3.10 until it stops passing.
- Animation (HKX) and interface (SWF) are knowledge-only; Creation Kit jobs and CKPE deployment are dry runs only.
- Agent shells started by a packaged desktop app redirect %LOCALAPPDATA% writes; `doctor` shows it under
  `home.redirect`.
- Bundle hand-off for the bundle owner: `docs/BUNDLE-ROW.md`.

## Dead ends

- Writing BA2 entries with non-ASCII names: no hash rule reproduces the installed ones, so writers refuse them.
- FO4Edit `-script:` in an unattended sandbox: never exited in 240 s (PLAN P02 needs a watched run).

## Map

- `src/f4forge/` CLI and modules (AGENTS.md has the table); `workers/F4Forge.Records/` the .NET records worker;
  `tests/` the offline suite (synthetic fixtures); `scripts/release.py` the release builder; `forge_mcp.py` the
  MCP bridge.
