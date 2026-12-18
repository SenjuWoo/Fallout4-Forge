# AGENTS - Fallout 4 Forge

For agents working on this repository (the forge itself). Agents *using* the forge to make a mod start from
`skills/fallout4-forge/SKILL.md`; change it and `README.md` in the same commit as any command or behavior change.

## Sources of truth

- `STATE.md` current truth and next action; `PLAN.md` open rows only (history: `docs/PLAN-ARCHIVE.md`, CHANGELOG,
  git); `QUALITY.md` the last assessment; `DECISIONS.md` settled decisions, do not reopen them.
- `src/f4forge/__init__.py` owns the version; CHANGELOG.md, STATE.md, the skill and `uabs-companion.json` mirror it
  (`f4forge verify --quick` checks them).
- `src/f4forge/knowledge/facts.json`: every game or format fact with tier, source and the command that re-reads it.
- `tools.lock.json` and `workers/F4Forge.Records/packages.lock.json`: the pins. `docs/BUNDLE-ROW.md`: hand-off rows
  for the bundle maintainer; this repository never edits the bundle.
- `lesson-inbox/` (local, never committed): read it before working and take each lesson on its merits: a defect gets
  a failing test and a fix, anything else that holds is applied, the rest is rejected with its reason. Close each
  with `lesson.py done <file> --into "<commit or file>"` (or `--into "rejected: <reason>"`), never by hand.
- Machine detail lives only in the git-ignored `LOCAL.md`; tracked files carry no drive path, user folder or
  account name, and the owner is named only as SenjuWoo (hygiene tests).

## Agent contract

- One JSON object per command on stdout, compact (`--pretty` indents). Exit 0 ok, 1 findings, 2 named failure,
  3 forge bug. `--json` is accepted anywhere and dropped (after `--` it stays a positional value).
- A failure is `{"error", "fix"}` plus `file` (the input that caused it, when known) and `next` (the exact command
  to run next). A usage error is that envelope with exit 2 and nothing on stderr; `next` names the subcommand's own
  entry, e.g. `f4forge capabilities plugin`.
- Listings stay under 8 KB by default and take `--full`: `capabilities` (command index; `capabilities <command>`
  for one command's arguments), `tools status`, `logs`. `--help` and `--version` never start an action.
- Cold start: `f4forge doctor`, `f4forge plan "<request>"`, `f4forge knowledge <topic>` (`f4forge facts <word>`).
- Doctor: toolchain and payload decide the exit (2 when one fails). The game, tools, records worker and `install`
  (installed skill copies by content hash, configured paths that no longer exist) are `degraded` warnings with a fix.
- MCP: register `forge_mcp.py` (standard library; tools plan, capabilities, doctor, run; `python forge_mcp.py
  --check`). The typed server `f4forge mcp` stays as is. Bare checkout: `f4forge.cmd <args>` (isolated Python).

## Where the logic lives

| Area | Module |
|---|---|
| CLI, JSON envelope, tool-failure excerpts | `cli.py`, `util.py`, `home.py` |
| Gate, doctor | `verify.py`, `selftest.py`, `doctor.py` |
| Game, knowledge, tools | `game.py`, `pe.py`, `knowledge.py`, `tools.py` |
| Archives, plugins, records | `ba2.py`, `plugin.py`, `loadorder.py`, `records.py`, `workers/F4Forge.Records/`, `patchplan.py`, `spriggit.py`, `index.py` |
| Papyrus, assets, frameworks | `papyrus.py`, `textures.py`, `bgsm.py`, `nif.py`, `audio.py`, `mcm.py`, `fwbuild.py`, `native.py`, `ck.py` |
| Mods, projects, guards | `modinspect.py`, `vortex.py`, `xedit.py`, `project.py`, `check.py`, `package.py`, `deploy.py`, `guards.py` |
| MCP | `forge_mcp.py` (root), `mcp_server.py` |

## Loop

1. Read STATE.md; run `f4forge verify --quick` (a few seconds).
2. A bug gets a failing test first (`tests/test_*.py`, synthetic fixtures only, never a game file). CLI or MCP
   changes also run `tests/test_agent_contract.py`.
3. Milestone gate: `f4forge verify` (adds the full suite, a worker call, both Papyrus compilers, installed archives,
   index age and a byte-identical source archive). Its `failures` list names check, file and cause; `skipped` or
   `degraded` never count as a pass.
4. Update STATE.md (current truth only) and PLAN.md (open rows only); commit as the operator, no AI attribution.
5. Release: `docs/RELEASE.md`, the one path. It ends with the install on this PC and `f4forge doctor`.

## Boundaries

- Game folder, Data, mod-manager staging, saves and INIs are read-only. Only `deploy` and `ck` write into the game,
  dry run until `--approve`; every other writer refuses a target there (`guards.py`).
- Input files are untrusted: a hostile archive, plugin, mesh or installer is exit 2 or 1, never 3, a hang or a
  write outside the output folder.
- Evidence tiers cap every claim: static, compile, package. Load and gameplay stay NOT RUN.
- Knowledge-only areas get no writer: animation (HKX), interface (SWF); voice and previs need the Creation Kit.
- A fact enters facts.json only with a tier and a source; `unverified` facts are never enforced.
- Other forges are read-only. Whatever you learn about another owner's tool, forge or skill that the next agent
  should not have to rediscover goes to that owner with the bundle's `lesson.py drop <owner>`; a defect is one case.
- Run installs and state-writing commands from an ordinary terminal, not a packaged app's shell.
