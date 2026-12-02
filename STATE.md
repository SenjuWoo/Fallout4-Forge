# STATE - Fallout 4 Forge

- Version: 0.2.0 (released, last good). Public repository https://github.com/SenjuWoo/Fallout4-Forge (MIT).
- Releases: v0.2.0 (commit 2921264, asset Fallout4-Forge-0.2.0-source.zip sha256
  25221de8609cd71320fc432f006521ccbe90189a439d110ed0c694b364f81ce4), v0.1.4 (commit 30ac32c, asset Fallout4-Forge-0.1.4-source.zip sha256
  4d25cfd267e6b2fbbf5abb54617f5009b1e3173fe49200fb8b4d079e37ac9947), v0.1.3 (commit 866b0f7, asset Fallout4-Forge-0.1.3-source.zip sha256
  73a64c743f94dd262827dda3fab6a6af078c4349b5d2a269b62fc042bd9db5e9), v0.1.0 (commit 8d9bbfa, asset sha256 73234a3c...) and v0.1.1 (commit 8454a6d, asset
  Fallout4-Forge-0.1.1-source.zip sha256 39b31e5264c0a0a0cb98860b34b297e665ca6bd3d7bc58566d82e6fc4a3a3994).
- Phase: PLAN.md complete (T01-T46). Installed and wired on this PC; `f4forge doctor` exit 0.

## NEXT ACTION

None in the plan. Open items below are for later versions or for other owners. A new session starts with
`f4forge doctor`, `f4forge game` (runtime must read 1.11.240.0) and this file.

## Build / run

- Install or update: `Install.ps1` from an ordinary terminal; gate: `python tests/run_tests.py`, `f4forge selftest`,
  `f4forge doctor`. Log: `<HOME>\logs\f4forge.log` (forge home, see LOCAL.md).

## Done

- 2026-12-01 0.2.0 make/edit/patch any mod (PLAN.md S01-S08): redirect-safe forge-home writes; mod inspect and
  vortex (sweep over all 482 staged mods, 0 crashes); records patch plans and Wrye-style merge-leveled (156/158
  lists equal to the owner's Bashed Patch); FO4Edit quick clean in a sandbox (ITM counts equal LOOT's on 3
  plugins); framework build (RobCo, BOS, MCM); FOMOD plans, build and test-install; MCP server (2025 handshake and
  2026-07-28 stateless protocol).

- 2026-12-01 0.1.4 Caprica fix (PLAN.md C01-C03): Caprica no longer gets the cache root as an import (its
  recursive scan pulled unpatched copies past the overlay), and the overlay drops 'Var x = None' defaults.
  Caprica now compiles Quest and ObjectReference smoke scripts against the full cache (5 of 5 runs).

- 2026-12-01 0.1.3 packaged-app redirect repair (PLAN.md R01-R07, DECISIONS B20): the forge home written from a
  packaged desktop app's agent shell lived only in that app's LocalCache. Reinstalled from an unpackaged process,
  papyrus cache and index rebuilt, irreplaceable items restored (13 receipt-verified downloads, 4 reports, the
  Champollion sample, the old log), redirected copy proven unneeded (renamed: doctor and compile still 0), then
  moved out and deleted. Install.ps1 now stops with one line before writing when it runs redirected.

- 2026-11-15 Planning (PLAN.md, LOCAL.md, WORKSPACE_OWNERSHIP.md).
- 2026-11-15 M0-M1: CLI contract, game discovery, doctor, knowledge, routing.
- 2026-11-15 M2: tool lock and sync (35 entries, SHA-256 pins, receipt), workspace seeded.
- 2026-11-15 M3: BA2 read/write (vanilla hash and chunk rules, Archive2 cross-check), plugin walker, light rule,
  load order, .NET records worker (Mutagen 0.54.4), Spriggit YAML tree.
- 2026-11-15 M4: Papyrus source cache, PEX reader, official compiler and Caprica behind one diagnostics format.
- 2026-11-15 M5: textures, BGSM/BGEM byte-exact, NIF + Blender/PyNifly, FUZ/XWM/LIP voice.
- 2026-11-15 M6: MCM, RobCo Patcher, Base Object Swapper, LooksMenu/BodySlide/INI validators, native F4SE
  (CommonLibF4 build), logs, Creation Kit wrappers.
- 2026-11-15 M7: projects (12 kinds), build, check with evidence tiers, deterministic package (+BA2, FOMOD),
  deploy/undeploy, bump, index, conflicts, Nexus lookups and page kit.
- 2026-11-15 M8: 28 knowledge topics with fact tags, skill, selftest, README, AGENTS, CHANGELOG, hygiene test.
- 2026-11-15 M9: installer/uninstaller, companion manifest, machine wiring, live install, end-to-end smoke test.
- 2026-11-15 M10: CI (11 jobs green), release workflow, Dependabot, publish, releases v0.1.0 and v0.1.1, hand-off.

## Evidence (details per task in PLAN.md)

| Tier | Result |
|---|---|
| Offline tests | 87 tests, green locally and in CI on ubuntu + windows for Python 3.10, 3.13, 3.14 |
| CI on 8454a6d | 11/11 check runs success (tests x6, templates, worker, papyrus, native, install) |
| Installed truth | runtime 1.11.240.0, F4SE 0.7.9 matching, Address Library present, Creation Kit 1.11.246.0 |
| Archives | 643/643 parse; Materials and TexturesPatch repacks identical; Archive2 agrees |
| Materials | 26081 binary materials byte-identical; 46 JSON-text read |
| Records | worker find over 552 plugins in 3 s; 467355 EditorIDs indexed; Spriggit round trips record-equal |
| Papyrus | official compiler and Caprica compile; planted errors give one structured diagnostic each |
| Native | CommonLibF4 template builds locally and in CI; exports F4SEPlugin_Load/Preload/Version |
| End-to-end | "Forge Smoke Test" in the workspace: static PASS, compile PASS, package and validate PASS |
| Release | v0.1.1 asset downloaded, SHA-256 matched, extracted, installed with a temp home, launcher 0.1.1, suite OK |
| Alerts | Dependabot 0 open, secret scanning 0 open, code scanning (CodeQL default setup) 0 open (2026-11-25) |
| Load / gameplay | NOT RUN (no game session in this build) |

## Gaps and open items

- 0.2.0: a third-party FOMOD is not exercised (none on this PC; Vortex deletes installers after use); the MCP server
  spawned by a desktop client is not measured (no provider config was changed; docs/BUNDLE-ROW.md has the profile
  row for the bundle owner); FO4Edit scripts are not runnable (4.1.5f has no command-line script switch).

- Agent shells started by a packaged desktop app still redirect %LOCALAPPDATA% writes: any `f4forge` run there
  writes its log into the package LocalCache. `f4forge doctor` shows it under `home.redirect`; run the forge from
  an ordinary terminal (or the desktop app's Terminal panel), or set F4FORGE_HOME outside %LOCALAPPDATA%.
- In-game load of forge-written DX10 archives and of the smoke-test mod: NOT RUN.
- Creation Kit precombine/previs/facegen runs and CKPE deployment: dry runs only, NOT RUN by design.
- Animation (HKX) and interface (SWF): knowledge-only in 0.1 (D15).
- No-Creation-Kit tier: a 50-script Champollion sample matched the official sources; compiling against a full
  decompiled import set is not run.
- Bundle hand-off open for the bundle owner: registry row and `ai-tooling-stack` row in `docs/BUNDLE-ROW.md`;
  the bundle's `--roots` flag does not reach self-registration (field report filed in the bundle).
- Cyberpunk Forge launcher loses exit codes inside an `if` block (field report filed in that forge).

## Log


- 2026-11-15 plan written; Creation Kit installed by the owner; plan revised for the Creation Kit tier.
- 2026-11-15 M0-M9 built and committed; owner asked for the whole plan in one run (DECISIONS B9).
- 2026-11-15 published; v0.1.0 released, v0.1.1 released and verified (DECISIONS B19).
- 2026-11-25 presentation pass (docs only, no version change): README rewritten, `docs/icon.svg`, cover and
  terminal shots in `docs/presentation/` from real runs (game, doctor, plan, records find, new -> records new
  -> build -> check --compile -> package -> deploy dry run, all exit 0). Suite 87 tests green.
- 2026-12-01 0.1.3: packaged-app redirect repair and installer guard.
- 2026-12-01 0.1.4: Caprica compiles against the full cache again.
- 2026-12-01 0.2.0: make, edit and patch any mod (S01-S08).
