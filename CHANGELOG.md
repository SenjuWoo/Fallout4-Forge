# Changelog

## 0.5.2 - 2026-12-29

- Fixed: `records patch` built an override from the record's first version instead of the one that wins in your load order, and so dropped the edits of other mods. It now reads the whole load order for plans with an override, as `records override` does.

## 0.5.1 - 2026-12-23

Codex lists the skill once.

- Fixed: `Install.ps1` copied the skill into both `.codex/skills` and `.agents/skills`. Codex reads both folders and
  listed it twice. With `.agents/skills` present the installer now uses that one and moves the copy an earlier install
  left in `.codex/skills` to the skill backup. Without it, `.codex/skills` still gets the copy.
- Fixed: `doctor` follows the same rule. It no longer reports `degraded` when the second copy is gone, and it names a
  leftover one as `duplicate` with the fix.
- Fixed: updating a skill folder that is a link removes the link only, never the files it points to.
- The skill names a check for exported meshes: `eyeproof model` looks at a model from every side (optional, part of the
  starter bundle).

## 0.5.0 - 2026-12-22

Correct texture colours, no resolution cap, a planner that covers the whole request.

- Fixed: `tex convert` darkened every PNG that carries an sRGB or gamma tag (Photoshop, GIMP and many other tools write
  one): a mid grey of 128 came out as 55, and normal maps were bent the same way. Pixel values now arrive unchanged.
  Convert such textures again.
- Changed: textures up to 16384 px pass (the Direct3D 11 limit); 4096 used to be an error and anything above 2048 a
  warning. `tex inspect` prints the video memory a texture takes (`vram_mb`) instead.
- Changed: BC7 is accepted in every texture role without a warning. A block-compressed texture whose sides do not divide
  by 4 is an error; a size that is not a power of two is a warning.
- Changed: `plan` returns every route a request needs, for example outfit, textures and the Nexus zip, with packaging last.
  It knows far more everyday words (follower, perk, crashing, bikini, pistol, recolor, menu). When nothing matches it
  lists all routes so the next call can name one.
- Fixed: `logs` told you to remove support DLLs such as `msdia140.dll` from the F4SE plugin folder, which breaks the crash
  logger that needs it; they are now listed as `libraries_not_plugins`. Lines that only count zero failures or print a
  setting no longer show up as problems, and repeated messages are counted instead of repeated.
- Fixed: `records new` failed in a new project when `f4forge build` had run before the first record was added. New records
  now start at 800 and use the range below only when a light plugin is full; a rebuilt plugin carries a correct next
  object ID for the Creation Kit.
- Fixed: `Install.ps1` can update an existing install from a desktop AI app's own shell when the forge home is reachable
  from there. It used to stop even though its writes would have landed in the right place; a first install still stops.
- Fixed: `records validate` reported links to the player and to other records the engine creates itself, such as
  hardcoded actor values, as missing. Run `f4forge worker build` once after updating (`Install.ps1` does it).

## 0.4.1 - 2026-12-17

Pin updates: CommonLibF4, DirectXTex, Mutagen and xmake move to their current upstream versions, each rebuilt and
run on the new version. `tools pin` no longer hashes an earlier release's cached copy of an asset.

- CommonLibF4 6d90954c -> 5bf0ee91 (six upstream commits: header fixes for default objects, leveled lists, null
  reads and BSTArray const reverse iterators). `native new` and `native build` rebuild the template with it; the DLL
  exports `F4SEPlugin_Load`, `F4SEPlugin_Preload` and `F4SEPlugin_Version`.
- DirectXTex may2026 -> dec2026 (texconv, texdiag, texassemble; BC4/BC5 decompression handling and hardened DDS and
  pitch parsing upstream). The new hashes match GitHub's published digests.
- Mutagen.Bethesda.Fallout4 0.54.4 -> 0.55.0 in the records worker (Fallout 4 round-trip fixes; Noggog.CSharpExt
  5.0 and Loqui 4.0 come with it). The lock file was regenerated with `dotnet restore --force-evaluate`; the worker
  still targets net10.0, which 0.55.0 supports.
- xmake 3.1.3 is the version the native build is recorded with (CI already set up 3.1.3).
- `tools pin` downloads every asset fresh: the download cache is keyed by asset name, so a DirectXTex
  `texconv.exe` cached by an earlier pin was hashed for the new tag (refused when GitHub publishes a digest, pinned
  silently when it does not).
- `upstreams.json` records the rest: the F4SE source stays on tag v0.7.9 (the installed F4SE; master's one newer
  commit changes runtime code only), DirectXTex is read by hand because its month-name tags do not compare as
  versions, Mutagen is watched through its GitHub releases, CMT's repository is archived with 0.6.4 as its final
  release, and CKPE's rolling tag still serves the pinned asset.

## 0.4.0 - 2026-12-15

Tool failures keep their cause, a reused leveled-merge target drops stale lists, and the agent contract meets the
fleet standard (bounded listings, a `next` command on every usage error, doctor that separates the PC from the forge).

- Spriggit, xmake, texconv, the audio tools and the worker build report the cause of a failure instead of the last
  characters of a stack: every error, exception and YAML line plus the head and tail of the output. A failed
  `plugin build` puts the YAML file Spriggit names in the error's `file` field and its fix, and names the next
  command (lesson 2026-12-04: a race YAML with an empty FormKey showed only .NET stack frames).
- `records merge-leveled` into an existing target removes the overrides of the merged types that this run did not
  write (lists no longer contested, already consistent, or over 255 entries), reported as `removed_stale` and
  `removed`. Records the target defines itself and records of other types are kept.
- Usage errors: an unknown argument of a subcommand is reported by that subcommand (its own usage line), and every
  usage error carries `next`, e.g. `f4forge capabilities plugin`, instead of pointing at the full listing. Exit 2,
  one JSON envelope, nothing on stderr.
- `f4forge capabilities` is now a command index (about 6 KB); `capabilities <command>` gives one command's arguments
  and `--full` the whole ~25 KB listing. `tools status` and `logs` stay under 8 KB by default and take `--full`.
  The MCP capabilities tools pass `command` and `full` through.
- `f4forge doctor`: a missing or unreadable game is a named warning (`degraded`), not a failed forge; toolchain and
  payload decide the exit. A new `install` section compares every installed skill copy with the source by content
  hash and names configured paths that no longer exist.
- Launchers run Python isolated (`-I`), so a folder in the caller's current directory cannot shadow the package;
  `Install.ps1` builds the venv from the base interpreter. CI runs the installer and its dry run under Windows
  PowerShell 5.1 as `START-HERE.bat` does; the suite runs the dry run too.
- `CLAUDE.md` loads `AGENTS.md`; `AGENTS.md` is the agent contract's one home; `docs/RELEASE.md` is the one release
  path; `QUALITY.md` added; finished PLAN rows moved to `docs/PLAN-ARCHIVE.md`. Tests assert that every file the
  docs name ships in the release zip and that the owner is named only as SenjuWoo. The unused `.cbmignore` is gone.

## 0.3.3 - 2026-12-12

Agent instructions synced with the 0.3.2 contract. No code or behavior change.

- `AGENTS.md` now spells out the agent contract the 0.3.2 update shipped: `--json` accepted on every command
  (after `--` it stays a positional value), exit codes 0/1/2/3, `capabilities <command>` for one command instead
  of the full listing, the `doctor`/`plan`/`knowledge` cold start, the `forge_mcp.py` bridge tools and its
  `--check` self-test, the unchanged typed `f4forge mcp` server, and the bare-checkout `f4forge.cmd` route. It
  also names the skill, bundle hand-off and lesson-inbox sources of truth, puts the shared agent-contract test
  in the loop, adds the evidence-tier claim ceiling, and requires the Dependabot/code-scanning/secret-scanning
  check before a release is called done.

## 0.3.2 - 2026-12-12

AI-first contract, the same shape the other finished forges shipped: every command takes `--json`, `capabilities`
and `plan` everywhere, and a lean opt-in MCP bridge.

- `--json` is accepted on every command, in any position (output was always JSON; the flag is dropped, except
  after `--` where it stays a positional value). Agents that pass `--json` to every forge no longer get a usage
  error here.
- `forge_mcp.py` at the checkout root: a standard-library-only stdio MCP bridge with four tools (`f4forge_plan`,
  `f4forge_capabilities`, `f4forge_doctor`, `f4forge_run`) - the surface to register by default. The typed
  one-tool-per-command server (`f4forge mcp`) is unchanged.
- `f4forge capabilities <command>` prints only that command's entry instead of the full
  ~25 KB listing; an unknown name is exit 2 naming it.
- `tests/test_agent_contract.py`: the shared cross-forge contract test (version, `--json`, unknown command, MCP
  bridge handshake) runs in this suite.

## 0.3.1 - 2026-12-04

- `nexus page` also writes `changelog-nexus.txt`: the current version's changes in the shape the Nexus changelog box
  needs. Nexus and Vortex turn every line break into a bullet, so each change is one line - wrapped lines and
  sub-bullets are folded in, blank lines and list markers are dropped, and group names (Fixed, Added) become a
  prefix instead of a bullet of their own.
- The release script builds the archive in UTC, so a release zip can be rebuilt byte for byte in any time zone.

## 0.3.0 - 2026-12-03

Quality release: every promise checked against the code, hostile input handled, writes confined.

- `f4forge verify` is the one gate: doctor, knowledge, version mirrors, tool lock, selftest, the full suite, a
  worker call, both Papyrus compilers, installed archives, index age and a byte-identical source archive, ending in
  a `failures` list that names check, file and cause. `verify --quick` runs in a few seconds.
- Writes: deploy receipts are keyed by the target path (two folders named `Data` no longer share one); the first
  backup of an original is kept; receipts are saved as a run proceeds and kept while anything is left to undo;
  `ck ckpe-install` twice keeps the first originals; in-place copies replace a file instead of writing through a
  hardlink into mod-manager staging; `--enable-plugin` keeps the encoding of plugins.txt, writes it atomically and
  `undeploy` removes the line it added.
- Guards: every command's `--out` and every plugin target is refused inside the game folder, Data or staging;
  only `deploy` and `ck` write there. BA2 extract and FOMOD installs refuse `..`, alternate streams, device
  names and names that differ only in case. The Papyrus decompile route no longer writes outside its cache.
- Corrupt input is a named failure, not a hang or a crash: DDS mip counts, BA2 file counts and inflate sizes,
  plugin records past the end of the file, truncated PEX, NIF, PE and TES4 headers, bad BGSM and voice values.
- Records: overriding a WRLD or QUST copies the record without its children (222 MB -> under 1 MB for a
  worldspace); CELL, REFR and INFO overrides work; `merge-leveled` is a port of Wrye Bash's merger and equals an
  installed Bashed Patch on 167 of 167 shared lists (entries, header fields and flags); `validate` reports links of
  the wrong record type and honours the light-plugin floor; plugins.txt with a BOM is read; a stale index or a
  stale worker is named instead of used; `records show` adds the record's fields.
- The records worker targets .NET 10 (.NET 9 left support in November 2026).
- Errors: a missing input file is exit 2 with the path; usage errors suggest the nearest command and print the
  usage line; the invocation log records the failure message and rolls over at 1 MB.
- Papyrus: a failed compile no longer reports success when an older .pex exists; relative script paths compile.
- Installer: the user PATH keeps its registry type and unexpanded `%VAR%` entries; one skill backup per provider;
  `Uninstall.ps1 -RemoveHome` stops when live receipts exist (`-Force` continues).
- `tools sync`: a moved pin removes the folder it replaces, downloads must be https and are size-bound, a failed
  clone is cleaned up, and a reinstall swaps folders instead of deleting first.
- `package --archives --fomod` keeps option files out of the BA2. BA2 writers stream (peak memory 160 MB -> 8 MB
  for a 160 MB input) and refuse non-ASCII names. NIF checks resolve authoring paths (`C:\...\Data\materials\x`)
  and read effect-shader textures.
- MCP: stateless results carry the server identity; the tool list carries `ttlMs` and `cacheScope`; tool results
  also carry `structuredContent`.
- Faster: the test suite no longer copies real tool folders; doctor probes tools side by side; `asset_source`
  loads the asset index once.
- Releases ship a manifest, a build receipt and signed build provenance beside the zip and its SHA-256.
- Removed: `sum_ok` from `audio` output (it compared a value with itself).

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
