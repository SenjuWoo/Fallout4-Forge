# Changelog

Unreleased (documentation only, no version change): README rewritten with a cover image, terminal shots from
real runs against an installed game (`docs/presentation/`), the tour verified end to end, installer and
uninstaller switches and the real exit-code meanings; icon in `docs/icon.svg`.

## 0.2.0 - 2026-12-01

Make, edit and patch any mod.

- `mod inspect` reads any existing mod - a folder, a zip/7z/rar, or a staged Vortex mod by name - and reports its
  plugins (masters, records, missing masters), BA2 archives, assets by kind, scripts, F4SE DLLs, framework configs
  run through the validators, FOMOD steps (option folders included), and the files another mod deployed instead.
- `vortex status|mods|owner|lost` reads Vortex's deployment manifests (read only).
- `records patch <plan>` applies a plan of overrides, new records and edits: set fields by the names Spriggit YAML
  uses, add or remove keywords and leveled-list entries; validated before and after. `records merge-leveled`
  writes one record per contested leveled list with Wrye Bash semantics; on the author's load order it matched an
  existing Bashed Patch on 156 of 158 shared lists.
- `xedit clean` runs FO4Edit's quick auto clean on a sandbox copy (masters hardlinked, target copied, source and
  masters checked unchanged) and writes the cleaned plugin to the workspace; `xedit dirty` lists active plugins the
  LOOT masterlist calls dirty, by CRC.
- `framework build` writes RobCo Patcher INIs, Base Object Swapper `_SWAP.ini` files and MCM menus from one plan.
- `fomod check|build|test-install`: FOMOD installers from a plan and an installer engine (steps, group types,
  flags, visibility, conditional installs) that installs into a sandbox and inspects the result.
- `mcp`: an MCP server over stdio for every command (2024-11-05 to 2025-11-25 handshake and the 2026-07-28
  stateless protocol), `mcp config` prints client entries.
- Forge-home writers probe the home itself and stop with one line in a process whose writes would be redirected
  into a packaged app's cache; the invocation log is skipped there.
- Fixes: `records find --index --type` filtered after the limit; a restricted `--plugins` list now pulls in the
  masters of the plugins it names.
- Records worker 0.2.0 (verbs `patch`, `merge-leveled`).

## 0.1.4 - 2026-12-01

- Caprica compiles against the full source cache again. Caprica scans import folders recursively, and the
  cache root (passed for the flags file) pulled every unpatched cache copy past the Caprica overlay; it is no
  longer passed to Caprica (it takes the flags file by full path). The overlay also drops `Var x = None`
  parameter defaults, which Caprica rejects (F4SE's ScriptObject furniture events). The official compiler
  route is unchanged.

## 0.1.3 - 2026-12-01

- Installer guard for packaged-app shells: a shell started by a packaged (MSIX) desktop app can have every
  `%LOCALAPPDATA%` write redirected into that app's LocalCache, so an install looks complete only inside that
  app. `Install.ps1` now stops with one line before writing anything when the process is packaged, when the
  forge home sits in a package LocalCache, or when a probe write lands there (the package API alone can report
  "no package" while redirection is active). `-AllowRedirected` overrides. The check lives in
  `src/f4forge/redirect.py` and `f4forge doctor` reports it under `home.redirect`.

## 0.1.2 - 2026-12-01

- Tool pins: PyNifly V30.3.0 -> V30.4.0 (vanilla static round trip through headless Blender 5.3 unchanged: 8
  blocks, references resolved) and Collective Modding Toolkit 0.6.3 -> 0.6.4; asset and executable SHA-256
  re-pinned against GitHub's digests.

## 0.1.1 - 2026-11-15

- Tests in an extracted source zip ignore generated folders (the records worker's bin/ and obj/, built by the
  installer), so the suite passes after a release install.
- Project ids keep acronyms ("CI Mod" -> "CIMod"), so file names match on case-sensitive file systems.
- A test checks that every command a route suggests exists.

## 0.1.0 - 2026-11-15

First release.

- CLI `f4forge` with JSON on every command, exit codes 0/1/2/3, `--pretty`, an invocation log, `capabilities`
  generated from the parser, and `selftest`.
- Game discovery (Steam, registry, GOG): runtime and generation from the PE version resource, F4SE and Address
  Library match, official masters, Creation Club, Creation Kit tier, frameworks, mod managers, My Games.
- `doctor` in five sections; knowledge base of tiered facts, 28 topics, 21 frameworks with verified Nexus IDs,
  24 routes and `plan`.
- Pinned tool set in `tools.lock.json` (xEdit, Spriggit, Champollion, Caprica, DirectXTex, PyNifly, NifSkope,
  LOOT, CMT, CLASSIC, CKPE, CommonLibF4 and its template, F4SE source) with SHA-256 verification and a receipt.
- BA2 reader and writer (GNRL and DX10, versions 1/7/8) matching vanilla hashing and chunk layout, cross-checked
  with Archive2.
- Plugin walker, light-plugin rule from xEdit, load order, a Mutagen records worker (find, show, override, new,
  conflicts, validate, overlap, index) and Spriggit YAML export/build.
- Papyrus source cache (official or decompiled), PEX reader, compile with the official compiler or Caprica
  behind one diagnostics format, decompile.
- Textures (texconv presets by role), BGSM/BGEM byte-exact JSON round trip, NIF header and reference checks,
  Blender import/export through PyNifly, FUZ/XWM/LIP voice files.
- MCM, RobCo Patcher, Base Object Swapper, LooksMenu, BodySlide and INI validators; native F4SE plugin
  scaffold/build/export check; log and crash triage; Creation Kit precombine/previs/facegen wrappers and CKPE
  deployment, all dry run until approved.
- Projects with 12 kinds, `build`, `check` with evidence tiers, deterministic `package` with optional BA2 and
  FOMOD, `validate`, `deploy`/`undeploy` with receipts, `bump`, `index`, `conflicts`, Nexus lookups and page kit.
- Windows installer and uninstaller, agent skill `fallout4-forge`, companion manifest for the AI starter bundle.
