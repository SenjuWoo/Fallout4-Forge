# AGENTS - Fallout 4 Forge

Instructions for agents working on this repository (the forge itself, not mods made with it).

## Sources of truth

- `STATE.md` - version, what is done, open items, next action. `PLAN.md` - the open work order only (tasks,
  verifies, evidence). Finished work orders live in `docs/PLAN-ARCHIVE.md`; read it only for history.
- `DECISIONS.md` - settled decisions (D1-D15) and build notes (B*); do not reopen them.
- `src/f4forge/__init__.py` owns the version; CHANGELOG.md, STATE.md, the skill and `uabs-companion.json` mirror it
  (`f4forge verify --quick` and the tests check).
- `src/f4forge/knowledge/facts.json` - every game, format or framework fact with tier, source and the command that re-reads it.
- `tools.lock.json` - pinned tools with SHA-256 (release assets) or commits (clones);
  `workers/F4Forge.Records/packages.lock.json` - the worker's NuGet pins.
- Machine detail lives only in the git-ignored `LOCAL.md`; tracked files carry no drive letters or user paths (hygiene test).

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
| MCP server (generated from the parser), lean bridge | `mcp_server.py`, `forge_mcp.py` (root) |
| Release of the forge | `scripts/release.py`, `.github/workflows/` |

## Loop

1. Read STATE.md; run `f4forge verify --quick` (doctor, knowledge, mirrors, lock, selftest; a few seconds).
2. Change code. A bug gets a failing test first (`tests/test_*.py`, synthetic fixtures only - never a game file);
   iterate against that test class and `verify --quick`.
3. Milestone gate: `f4forge verify` (adds the full suite, a worker call, both Papyrus compilers, installed archives,
   index age, a byte-identical source archive). Its `failures` list names check, file and cause. Record counts and
   hashes, not pasted output.
4. Update PLAN.md evidence and STATE.md; commit with the operator's identity, no AI attribution line.
5. Release: bump `__version__` and the mirrors, push, wait for CI on that commit, tag `vX.Y.Z`; the release workflow
   builds the zip, SHA-256, manifest, receipt and provenance. Then download the asset, compare hashes, install, doctor.

## Boundaries

- The game folder, Data, mod-manager staging, saves and INIs are read-only. Only `deploy` and `ck` write into the
  game, dry run until `--approve`; every other writer refuses a target inside the game or Vortex staging (`guards.py`).
- Input files are untrusted: a corrupt or hostile archive, plugin, mesh or installer is a named failure (exit 2) or a
  finding (exit 1), never a crash (exit 3), a hang or a write outside the output folder.
- A new fact enters facts.json only with a tier and a source; `unverified` facts are never enforced.
- Other forges are read-only; a defect found in one is filed with the bundle's `field_report.py`.
- Forge-home writes stop in a shell whose `%LOCALAPPDATA%` is redirected (a packaged desktop app); run installs and
  state-writing commands from an ordinary terminal.
