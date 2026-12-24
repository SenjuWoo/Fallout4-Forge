---
name: fallout4-forge
description: Make, edit, patch, check, package and ship Fallout 4 mods with the f4forge CLI or its MCP server - plugins and records (patch plans, leveled-list merge), existing-mod and Vortex inspection, FO4Edit cleaning, Papyrus, F4SE native plugins, BA2 archives, textures, BGSM materials, NIF meshes, voice files, MCM menus, RobCo Patcher, Base Object Swapper, LooksMenu, BodySlide, FOMOD, Nexus pages, crash logs. Use for any Fallout 4 modding request.
---

# Fallout 4 Forge

Version: 0.5.1

Every command prints JSON (`--json` accepted). Exit 0 ok, 1 findings, 2 named failure (read `fix`, `next`), 3 forge bug.

## Cold start

1. `f4forge doctor` - toolchain, game (runtime, F4SE, Creation Kit tier), payload, tools, records worker.
   `f4forge verify --quick`: the gate.
2. `f4forge plan "<what the user wants>"` - routes, commands in order, knowledge topics, tools, what to avoid, gaps.
3. `f4forge knowledge <topic>` - short rules, each tagged with the fact behind it (`f4forge facts <word>`).
4. `f4forge capabilities` - command index; `capabilities records` - its arguments.

## Make a mod

- `f4forge new "<Name>" --kind plugin --kind papyrus --kind mcm ...` (kinds: `f4forge templates`). Projects go to the workspace.
- Records: `f4forge records find --index --edid <text>`, `records new --type MISC --edid X`, `records override <FormKey>`.
  `records` refreshes the project's plugin/ YAML tree (the source of truth).
- `f4forge build` (plugin, scripts, materials, textures, voice) -> `f4forge check` -> `f4forge package` -> `f4forge validate <zip>`.
- Assets: `tex convert|inspect`, `material show|build`, `nif info|refs`, `mesh import|export`, `audio voice|encode|lip`, `ba2 pack|list`.
- A mesh is judged from every side: `eyeproof model FILE.glb` (starter bundle, when installed) on the exported
  mesh; .blend and .fbx work too, a .nif goes through `mesh import` first.
- Frameworks: `mcm <folder>`, `validate-config <ini|json|xml>`, `native new|build`.
- Look up: `nexus mod <id>`, `nexus find <name>`, `loadorder`, `conflicts`, `logs`, `explain "<error>"`, `game`.

## Edit or patch existing mods

- `f4forge mod inspect <folder|archive|staged mod>` - contents, configs validated, FOMOD steps, files it lost.
- `f4forge vortex owner <Data path>` / `vortex lost <mod>` - who deployed a file; what another mod won.
- `f4forge records patch plan.json --target Patch.esp` - plan schema `f4forge-records-patch/1`: ops `override|new|edit`
  with `set` (field paths = keys of `f4forge plugin export` YAML), `add`/`remove` (keywords, or leveled entries
  `{"Level":1,"Reference":"<FormKey>","Count":1}`); `--check` validates only.
- `f4forge records merge-leveled --target Merged.esp --exclude "Bashed Patch, 0.esp"` - Wrye Bash semantics
  (Relev/Delev from headers, BashTags, Wrye taglist, LOOT; `--relev/--delev <plugin>`, `--mode all`).
- `f4forge xedit dirty`, `xedit clean <plugin> --approve` - FO4Edit quick clean on a sandbox copy.
- `f4forge framework build plan.json` - RobCo Patcher, Base Object Swapper and MCM files from one plan.
- `f4forge fomod build plan.json --source <folder> --out X.zip`, `fomod test-install X.zip --choose <option>`.
- MCP: `forge_mcp.py` at the root (plan, capabilities, doctor, run - register this), or typed `f4forge mcp` (+ `mcp config`).

## Boundaries

- The game folder, Data, Vortex/MO2 staging, saves and INIs are read-only. Vortex hardlinks staging into Data,
  so patches and builds go to a project or the workspace, never either in place.
- Install from an ordinary terminal: a packaged app's shell may redirect %LOCALAPPDATA% (the forge stops).
- Only `f4forge deploy` and `f4forge ck ...` write into the game, dry run until `--approve`; other writers refuse it.
- Never edit Fallout4.esm or DLC masters. Never ship PLAN/STATE/CHANGELOG, f4forge.json or sources outside Scripts/Source.
- Tools come from `tools.lock.json` (`f4forge tools status|sync`); nothing is installed globally.

## Evidence

Report the tier reached: static (check), compile, package; load and gameplay are NOT RUN until tested in game.
Facts: installed / primary / secondary / unverified (never enforced).
Animation (HKX) and interface (SWF) are knowledge-only; voice and previs need the Creation Kit.
