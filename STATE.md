# STATE - Fallout 4 Forge

- Version: 0.4.1 (released). Public repository https://github.com/SenjuWoo/Fallout4-Forge (MIT).
- Latest release: v0.4.1 at ea879b3. Every release and its assets: `gh release list`, CHANGELOG.md.
- Open work: PLAN.md. Release path: docs/RELEASE.md. Agent contract: AGENTS.md.
- After v0.4.1 on main (maintainer docs and a test constant, no release): AGENTS.md gained the learning-loop rule (2026-12-18): lessons are judged on their merits, and what is learned about another owner's work goes to that owner through the bundle's `lesson.py drop`; the stale `FIELD-REPORTS.md`
  ignore rule is gone.
- 2026-12-18: doctor showed the Codex skill copy absent (that provider's skills folder had been emptied); `Install.ps1`
  re-run (243 tests OK), `f4forge doctor` exit 0, every section ok, all six installed skill copies `match`. The installer
  refused to run from an agent shell the desktop app started (AppData redirect probe), as designed; it was run from a
  process started outside the app container.

## Last known good

- v0.4.1 at ea879b3: `f4forge verify` exit 0, failures empty (one degraded check before the install: installed skill
  copies one version behind). CI (all 13 jobs, native build on CommonLibF4 5bf0ee91 and the worker on Mutagen
  0.55.0) and CodeQL green on that commit; Dependabot, code-scanning and secret-scanning 0 open. The release
  workflow published the zip, `.sha256`, manifest and receipt; the downloaded zip matches its `.sha256`,
  `gh attestation verify` passes and a local `scripts/release.py --ref v0.4.1` build is byte-identical.
- Installed from that tree: `START-HERE.bat` (Windows PowerShell 5.1 runs `Install.ps1`) exit 0 with 243 tests OK;
  `f4forge --version` 0.4.1 on PATH; `f4forge doctor` exit 0, every section ok, every installed skill copy `match`.
  Records worker rebuilt from this source; `f4forge index` rebuilt (538 plugins, 467,202 records).
- Upstream watch: no pending or unknown row; F4SE source held on tag v0.7.9 (reason in `upstreams.json`).
- Installed truth read by `f4forge game`: runtime 1.11.240.0, F4SE 0.7.9 matching, Creation Kit 1.11.246.0.
- Load and gameplay tiers: NOT RUN (the forge never claims them).

## Next action

P02 in PLAN.md (a watched FO4Edit `-script:` run, owner) or P03 (source the hardcoded FormID range). A session
starts with this file and `f4forge verify --quick` (`failures` must be empty).

## Commands

- Install or update: `START-HERE.bat` (or `Install.ps1`) from an ordinary terminal, not a packaged app's shell.
- Loop: `f4forge verify --quick`. Gate: `f4forge verify` (2 to 4 minutes on this PC, longer under disk load;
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
  MCP bridge; `docs/PLAN-ARCHIVE.md` finished work orders.
