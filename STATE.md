# STATE - Fallout 4 Forge

- Version: 0.3.3. Public repository https://github.com/SenjuWoo/Fallout4-Forge (MIT).
- Releases: v0.3.3 (commit 907efa2, asset Fallout4-Forge-0.3.3-source.zip sha256 e6a4e5070f51b244fcb8ef54c8ae9b3b770f9f7aee6869dfd627645e0a2081e8;
  CI 13/13 green on c41885e and on 907efa2, CodeQL green, Dependabot/code-scanning/secret-scanning 0 open, release
  workflow green, checksum and attestation verified, rebuilt byte-identical, downloaded zip smoked (verify
  --quick, bridge --check, --version exit 0), installed, doctor exit 0). v0.3.2 (commit 160c677, asset Fallout4-Forge-0.3.2-source.zip sha256 29591762fdde276c639b7da16f9b0d4caadb0786a607b3cc60430a3c2c97749c;
  CI 13/13 green on that commit, release workflow green, checksum and attestation verified, rebuilt byte-identical,
  downloaded zip smoked (selftest, verify --quick, bridge --check exit 0), installed, doctor exit 0). v0.3.1 (commit fd1ed87, asset sha256 209c04dca037d37076c53a3fccb57d713774fc9b8f2f6d809e85539ff6170833; CI green, checksum and
  attestation verified, rebuilt byte-identical, installed, doctor exit 0). v0.3.0 (commit 09a0e2f, asset Fallout4-Forge-0.3.0-source.zip sha256
  aa93224d7f084a179810d4ebac9103166ea1bd044843df9e9ab8410b9c9e9556, with manifest, receipt and a build provenance
  attestation). Commits after the tag: release script pins the archive time zone to UTC; evidence in PLAN/STATE.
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

- 2026-12-12 0.3.3 AGENTS.md sync (docs + version mirrors only, no code change): the 0.3.2 agent contract spelled
  out for repo agents - `--json` everywhere and exit codes, the `doctor`/`plan`/`knowledge` cold start and
  `capabilities <command>`, `forge_mcp.py` bridge registration, tools and `--check`, the typed `f4forge mcp`
  server, bare-checkout `f4forge.cmd`; skill, bundle hand-off and lesson-inbox added as sources of truth; the
  agent-contract test and the skipped/degraded rule in the loop; the evidence-tier claim ceiling and
  knowledge-only areas in the boundaries; the release step now requires Dependabot/code-scanning/secret-scanning
  at 0 open and a byte-identical local rebuild. Gate: `f4forge verify --quick` 10 pass, 0 fail, 0 degraded
  (0.5 s); agent-contract 4 tests and hygiene/skill/bundle-row 6 tests pass (1 skipped: bundle validator absent).
- 2026-12-12 0.3.2 AI-first contract (PLAN.md A01-A04): `--json` accepted on every command (dropped, except after
  `--` where it is a positional value); root `forge_mcp.py` lean MCP bridge (plan, capabilities, doctor, run) as the
  surface to register, typed `f4forge mcp` server unchanged; `capabilities <command>` prints one entry (~3 KB)
  instead of the full ~25 KB listing; shared cross-forge agent-contract test in the suite. Gate: `f4forge verify`
  16 pass, 0 fail, 0 degraded (82 s; 230 tests, 1 skipped); index rebuilt for the current load order (556 plugins,
  467,614 records). CI 13/13 green on f1abc28, CodeQL success, Dependabot/code-scanning/secret-scanning 0 open;
  installed (skill synced to the provider folders, doctor exit 0). Tagged v0.3.2 at 160c677; release asset sha256
  29591762fdde276c639b7da16f9b0d4caadb0786a607b3cc60430a3c2c97749c, verified (see Releases).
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
| Gate | `f4forge verify`: 16 checks pass, 0 fail, 0 degraded, about 90 s; `verify --quick`: 10 pass, under 1 s |
| Offline tests | 223 tests (1 skipped on this PC), about 85 s; 0.2.0 had 148 in 140-148 s |
| Installed truth | runtime 1.11.240.0, F4SE 0.7.9 matching, Creation Kit 1.11.246.0 |
| Archives | 643/643 installed archives verify; 967,744 entry names: none rejected by the new name rules |
| Materials | 26081 binary materials byte-identical; 46 JSON-text read |
| Plugins | 555 plugins: 120,065 compressed records inflate to their declared size |
| Records | worker (.NET 10) find in Fallout4.esm; index 467,602 records / 759,643 assets; leveled merge equals the installed Bashed Patch on 167/167 shared lists |
| Papyrus | official compiler and Caprica compile the smoke script (relative and absolute paths) |
| Release build | `scripts/release.py` twice: identical zip and manifest |
| Independent review | a verifier pass with about 190 hostile-input probes; its findings are PLAN.md U37 |
| CI | 13/13 jobs green on 09a0e2f (tests on ubuntu + windows for Python 3.10, 3.13, 3.14, 3.15; templates, worker, papyrus, native, install) |
| Release | asset downloaded, SHA-256 and attestation verified, rebuilt locally byte-identical, installed into a throwaway home (selftest and verify --quick exit 0); live install + doctor exit 0 |
| Alerts | Dependabot 0, code scanning 0, secret scanning 0 open (2026-12-03) |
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
- Python 3.10 is past its end of life but still passes CI; `requires-python` stays at 3.10 until it stops passing.
- A third-party FOMOD is not exercised (none on this PC); the MCP server spawned by a desktop client is not
  measured; animation (HKX) and interface (SWF) are knowledge-only; Creation Kit jobs and CKPE deployment are dry
  runs only; in-game load of forge-written archives is NOT RUN.
- Agent shells started by a packaged desktop app redirect %LOCALAPPDATA% writes; `doctor` shows it under
  `home.redirect`. Run state-writing commands from an ordinary terminal.
- Bundle hand-off for the bundle owner: `docs/BUNDLE-ROW.md`.

## Log

- 2026-12-12 0.3.3 released: tag v0.3.3 at 907efa2; assets downloaded, SHA-256
  (e6a4e5070f51b244fcb8ef54c8ae9b3b770f9f7aee6869dfd627645e0a2081e8) and attestation verified, local rebuild
  byte-identical (cmp clean), shipped zip smoked (verify --quick, bridge --check, --version 0.3.3 exit 0),
  installed from the checkout (skill synced into the AI tools found), doctor exit 0.
- 2026-12-12 0.3.3: AGENTS.md synced with the 0.3.2 agent contract; version bump only (docs), no code change.
  CI 13/13 green on c41885e (run 48941588652) and CodeQL green; Dependabot/code-scanning/secret-scanning 0 open;
  this evidence commit carries the tag.
- 2026-12-12 0.3.2 released: tag v0.3.2 at 160c677; assets downloaded, SHA-256 and attestation verified, local
  rebuild byte-identical, shipped zip smoked from a throwaway home (exit 0 on selftest, verify --quick, bridge).
- 2026-12-12 0.3.2: AI-first contract (fleet shape from the finished forges): `--json` everywhere, `forge_mcp.py`
  bridge, `capabilities <command>`, agent-contract test; full gate green, index rebuilt. Pushed, not tagged.
- 2026-12-04 0.3.1: `nexus page` writes `changelog-nexus.txt`, one line per change (Nexus and Vortex bullet every
  line break; fact nexus.changelog_format).
- 2026-11-15 0.1.0 and 0.1.1 built, published, verified.
- 2026-11-25 presentation pass (README, images).
- 2026-12-01 0.1.3, 0.1.4, 0.2.0.
- 2026-12-03 0.3.0: audit of every module (65 reproduced defects across write paths, format readers and records),
  fixed in three groups with a test file each, gate and release.
