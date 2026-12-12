# AGENTS - Fallout 4 Forge

Instructions for agents working on this repository (the forge itself, not mods made with it). Agents *using* the
forge to make a mod start from `skills/fallout4-forge/SKILL.md` and the command table in `README.md`; update both
in the same commit as any command or behavior change.

## Sources of truth

- `STATE.md` - version, what is done, open items, next action. `PLAN.md` - the open work order only (tasks,
  verifies, evidence). Finished work orders live in `docs/PLAN-ARCHIVE.md`; read it only for history.
- `DECISIONS.md` - settled decisions (D1-D15) and build notes (B*); do not reopen them.
- `src/f4forge/__init__.py` owns the version; CHANGELOG.md, STATE.md, the skill and `uabs-companion.json` mirror it
  (`pyproject.toml` reads it dynamically; `f4forge verify --quick` and the tests check the wiring).
- `src/f4forge/knowledge/facts.json` - every game, format or framework fact with tier, source and the command that re-reads it.
- `skills/fallout4-forge/SKILL.md` - the mod-facing agent skill: cold start, commands, boundaries, evidence. The
  installer copies it into the AI tools it finds; keep it in step with the CLI whenever commands, behavior or
  boundaries change.
- `tools.lock.json` - pinned tools with SHA-256 (release assets) or commits (clones);
  `workers/F4Forge.Records/packages.lock.json` - the worker's NuGet pins.
- `uabs-companion.json` and `docs/BUNDLE-ROW.md` - bundle registration and the hand-off rows for the bundle
  maintainer; this repository never edits the bundle (D14).
- `lesson-inbox/` (local only, kept out of commits) - pending owner lessons. Read them before working here; close
  each with `lesson.py done` (folded in, with a test where it needs one, or rejected with the reason). Never by hand.
- Machine detail lives only in the git-ignored `LOCAL.md`; tracked files carry no drive letters or user paths (hygiene test).

## Agent contract (driving the forge)

- One JSON object per command; exit 0 ok, 1 findings, 2 named failure (read `fix`), 3 forge bug. `--pretty` indents.
  `--json` is accepted on every command, in any position, and dropped - output is always JSON. After `--` it is a
  positional value and stays.
- Cold start for a task: `f4forge doctor`, `f4forge plan "<request>"`, `f4forge knowledge <topic>` (`f4forge facts
  <word>` for the fact behind a rule). For one command's arguments, `f4forge capabilities <command>` (about 3 KB);
  fetch the full `capabilities` listing (about 25 KB) only when you need every command. An unknown name exits 2.
- MCP bridge - register this by default: `forge_mcp.py` at the root, standard library only, started explicitly by
  the host (`python forge_mcp.py --check` self-checks without one). Tools: `f4forge_plan`, `f4forge_capabilities`
  (compact command index; `command=<name>` for that command's `--help`, `full=true` for the whole listing),
  `f4forge_doctor`, `f4forge_run` (an argv list, never a shell string). It prefers the checkout `.venv` interpreter,
  else the current one with `src` on `PYTHONPATH`.
- Typed server, unchanged: `f4forge mcp` (one tool per command, `--surface compact` for `run` + `capabilities`),
  `f4forge mcp config` for client entries, `f4forge mcp tools` for the tool list.
- Bare checkout, no install: `f4forge.cmd <args>` runs the forge from this folder (the `.venv` python when present,
  else `python -m f4forge` with `src` on `PYTHONPATH`).

## Where the logic lives

| Area | Module |
|---|---|
| CLI, JSON contract, exit codes, invocation log | `cli.py`, `util.py`, `home.py` |
| Gate: every check, `failures` list, quick mode | `verify.py`, `selftest.py`, `doctor.py` |
| Game discovery | `game.py`, `pe.py` |
| Knowledge, routing | `knowledge.py`, `knowledge/*.json`, `knowledge/*.md` |
| Tools | `tools.py`, `tools.lock.json` |
| Archives, plugins, load order | `ba2.py`, `dds.py`, `plugin.py`, `loadorder.py` |
| Records (.NET worker), patch plans, leveled merge, YAML tree | `records.py`, `workers/F4Forge.Records/`, `patchplan.py`, `bashtags.py`, `spriggit.py`, `index.py` |
| Papyrus | `papyrus.py` (+ `tests/fixtures/psc-stubs`) |
| Assets | `textures.py`, `bgsm.py`, `nif.py`, `blender_nif.py`, `audio.py` |
| Framework configs, builders, data kinds | `mcm.py`, `frameworks_cfg.py`, `fwbuild.py`, `datakinds.py` |
| Existing mods, Vortex, FO4Edit | `modinspect.py`, `vortex.py`, `xedit.py` |
| Native, logs, Creation Kit | `native.py`, `logs.py`, `ck.py` |
| Projects, check, release of a mod | `project.py`, `templates/`, `check.py`, `package.py`, `fomod.py`, `deploy.py`, `nexus.py` |
| Write guards, packaged-app redirect | `guards.py`, `redirect.py` |
| MCP: lean bridge (default surface), typed server (generated from the parser) | `forge_mcp.py` (root), `mcp_server.py` |
| Release of the forge | `scripts/release.py`, `.github/workflows/` |

## Loop

1. Read STATE.md; run `f4forge verify --quick` (doctor, knowledge, mirrors, lock, selftest; a few seconds; bare
   checkout: `f4forge.cmd verify --quick`).
2. Change code. A bug gets a failing test first (`tests/test_*.py`, synthetic fixtures only - never a game file);
   iterate against that test class and `verify --quick`. CLI or MCP surface changes also run
   `tests/test_agent_contract.py` (version, `--json`, unknown command, bridge handshake).
3. Milestone gate: `f4forge verify` (adds the full suite, a worker call, both Papyrus compilers, installed archives,
   index age, a byte-identical source archive). Its `failures` list names check, file and cause; a `skipped` or
   `degraded` check is reported with its reason and never counts as a pass. Record counts and hashes, not pasted
   output.
4. Update PLAN.md evidence and STATE.md; commit with the operator's identity, no AI attribution line.
5. Release: bump `__version__` and the mirrors, push, wait for CI green on that commit and Dependabot,
   code-scanning and secret-scanning at 0 open, then tag `vX.Y.Z` (the release workflow refuses a tag whose commit
   has no green CI run); it builds the zip, SHA-256, manifest, receipt and signed provenance. Then download the
   asset, compare hashes and the attestation, rebuild locally to confirm byte-identical bytes, install, doctor.

## Boundaries

- The game folder, Data, mod-manager staging, saves and INIs are read-only. Only `deploy` and `ck` write into the
  game, dry run until `--approve`; every other writer refuses a target inside the game or Vortex staging (`guards.py`).
- Input files are untrusted: a corrupt or hostile archive, plugin, mesh or installer is a named failure (exit 2) or a
  finding (exit 1), never a crash (exit 3), a hang or a write outside the output folder.
- Evidence tiers are the claim ceiling: static (`check`), compile (`check --compile`), package. Load and gameplay
  stay `NOT RUN` until tested in game; no forge output proves them.
- Knowledge-only areas have no writer to invent: animation (HKX) and interface (SWF); voice generation and
  precombine/previs need the Creation Kit tier (D15).
- A new fact enters facts.json only with a tier and a source; `unverified` facts are never enforced.
- Other forges are read-only; a defect found in one is filed with the bundle's `field_report.py`.
- Forge-home writes stop in a shell whose `%LOCALAPPDATA%` is redirected (a packaged desktop app); run installs and
  state-writing commands from an ordinary terminal.
