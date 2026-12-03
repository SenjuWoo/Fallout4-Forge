# PLAN - Fallout 4 Forge 0.3.0 (quality upgrade)

The open work order. Finished work orders (0.1.0-0.2.0, T01-T46, R, C, S rows, decisions, assumptions, risks) are
in `docs/PLAN-ARCHIVE.md`. Rules that still hold are in `AGENTS.md`.

Goal: every promise the forge makes is true and tested - correct results, hostile input handled, writes confined,
one gate command, reproducible releases with provenance, a lean cold start for an agent.

A row is `complete` only when its Verify passes; Evidence is `cmd:<command> @ <sha> exit=<n>`.

## Tasks (ranked: broken or untrue, then fragile, then slow or wasteful, then untidy)

| ID | Task | Status | Depends on | Verify | Evidence |
|---|---|---|---|---|---|
| U01 | deploy: receipt keyed by the target folder's name, so two folders named `Data` share one and a foreign file is overwritten without `--force`; key by the resolved target path, migrate old receipts | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U02 | deploy: an update replaced the backup of the original, so undeploy restored the wrong bytes; keep the first backup | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U03 | receipts saved late or deleted early (deploy mid-run failure, undeploy/ckpe-uninstall with skipped files, failed git clone in tools sync) | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U04 | ck ckpe-install twice loses the user's originals (second run backs up CKPE's own files) | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U05 | in-place copies write through hardlinks into Vortex staging (ck install/uninstall, deploy restore, xedit --out); one atomic temp+replace helper | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U06 | writers other than deploy/ck could write into the game: `fomod build/test-install --out`, `package --out`, `new --out`, `framework build --out <game root>`; guard covers the game root, all writers call it | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U07 | Papyrus decompile route wrote BA2 entries outside its cache folder (`..\` names) | pending | - | cmd:python -m unittest tests.test_formats | - |
| U08 | BA2 extract overwrote case-colliding names and wrote NTFS alternate streams; FOMOD validate accepted `..` destinations, `:stream` and reserved device names | pending | - | cmd:python -m unittest tests.test_formats tests.test_write_paths | - |
| U09 | Install.ps1 / Uninstall.ps1 rewrote the user PATH as REG_SZ with `%VAR%` entries expanded; read and write the raw registry value, only on change | pending | - | file:Install.ps1 (parse check + CI install job) | - |
| U10 | deploy `--enable-plugin` corrupted non-ASCII names in plugins.txt, wrote it non-atomically, and undeploy never reverted it | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U11 | `package --archives --fomod` packed `Options/` files into the BA2, leaving a FOMOD with no options, exit 0 | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U12 | corrupt or hostile input: DDS mip count hang, BA2 file-count MemoryError, unbounded zlib inflate (BA2 and plugin records), records past EOF accepted, truncated PEX/NIF/PE/TES4 and bad BGSM/voice values exit 3 | pending | - | cmd:python -m unittest tests.test_formats | - |
| U13 | user errors reported as forge bugs (exit 3): any missing input path, bad framework plan values, `nexus mod abc`, unparseable FOMOD XML, corrupt receipts, bad material JSON | pending | - | cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_write_paths | - |
| U14 | Papyrus: a failed compile reported ok when a stale .pex existed; a relative script path failed with both compilers | pending | - | cmd:python -m unittest tests.test_formats; cmd:f4forge verify | - |
| U15 | ck: a Creation Kit that failed to start exited 0; README promised receipt/backups/undo for every ck command | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U16 | logs: crash logs counted twice when the crash logger writes into the F4SE folder | pending | - | cmd:python -m unittest tests.test_formats | - |
| U17 | doctor said the records worker was ok when it was older than its source | pending | - | cmd:python -m unittest tests.test_f4forge.DoctorTests | - |
| U18 | tests leaked the real tools folder and worker path into later tests (isolation; one test copied 1868 real files) | pending | - | cmd:python tests/run_tests.py (time) | - |
| U19 | records worker targets net9.0 (out of support since 2026-11-10); move to net10.0, regenerate the lock, rebuild, rerun worker tests | pending | - | cmd:f4forge worker build; cmd:python -m unittest tests.test_f4forge.WorkerTests tests.test_f4forge.PatchWorkerTests | - |
| U20 | records path defects (audit pending: FormKey handling, patch plans, leveled merge, load order, index staleness) | pending | - | cmd:python -m unittest tests.test_records | - |
| U21 | untrue text: fact xedit.cli ("no script switch"), SECURITY.md (network only in tools sync), WORKSPACE_OWNERSHIP ("nothing is built"), STATE evidence table, merge-leveled `tags_from`, AGENTS module table, CHANGELOG "Unreleased" header | pending | - | cmd:f4forge verify --quick | - |
| U22 | MCP 2026-07-28: tool list lacked ttlMs/cacheScope, results lacked the server identity; tool results now also carry structuredContent | pending | - | cmd:python -m unittest tests.test_f4forge.McpServerTests | - |
| U23 | BA2 name hash wrong for non-ASCII names (3 of 504,355 installed entries); `ba2 pack` crashed on them | pending | - | cmd:f4forge ba2 verify --all-installed | - |
| U24 | no single gate: add `f4forge verify` (every check, `failures` list with check/file/cause, `--quick`) | pending | - | cmd:f4forge verify | - |
| U25 | errors: usage errors gain the nearest valid word and the real usage line; the invocation log records the failure message and rolls over at 1 MB | pending | - | cmd:python -m unittest tests.test_f4forge.CliContractTests | - |
| U26 | release: manifest (every file + hash), build receipt and signed provenance beside the zip; CI builds the assets twice; xmake pinned; Python 3.15 in the matrix | pending | - | cmd:python scripts/release.py <dir> twice; CI on the release commit | - |
| U27 | small wrong results: relative config paths stored as given, `bump` replaced version-like substrings, MCM modName ".", FOMOD zip bytes differed by OS | pending | - | cmd:python -m unittest tests.test_write_paths | - |
| U28 | tools sync: a moved pin left the old folder behind; downloads accepted http and had no size bound; folder removed before its replacement was in place; 7z/rar unpack unchecked | pending | - | cmd:python -m unittest tests.test_write_paths tests.test_f4forge.ToolsTests | - |
| U29 | Uninstall `-RemoveHome` deleted live deploy/CKPE receipts; installer skill backups grew on every run | pending | - | file:Uninstall.ps1 | - |
| U30 | memory: BA2 writers held every blob in memory; `package` had an O(n^2) membership test | pending | - | cmd:python -m unittest tests.test_formats (identical bytes) + measured peak | - |
| U31 | Caprica compile of one script takes ~20 s (official: ~1.5 s); find the split, cache what the forge rebuilds | pending | - | cmd:f4forge papyrus compile --compiler caprica (time) | - |
| U32 | agent load: PLAN.md was 60 KB of finished tables in the mandated read; archive it, keep the open order only | pending | - | file:PLAN.md (bytes) | - |
| U33 | cold start: traceback, hashlib and subprocess imported on every run; tool probes ran one after another in doctor | pending | - | cmd:python -X importtime -m f4forge --version; doctor time | - |
| U34 | untidy: dead code, tests inherited and run twice, check logic duplicated between tests and code | pending | - | cmd:python tests/run_tests.py | - |
| U35 | lesson inbox: Vortex hardlink / own-base merge lesson folded into facts and the leveled-lists topic | pending | - | cmd:f4forge knowledge leveled-lists | - |
| U36 | release 0.3.0: version, changelog, docs, skill, gate, push, CI green on the commit, tag, verify asset hashes, install, doctor | pending | U01-U35 | cmd:gh release view v0.3.0; doctor exit 0 | - |

## Decisions

Findings with file:line and the command output that proved each are recorded below as they are closed.

## Open after this plan

- FO4Edit `-script:`: the 4.1.5f executable holds the switch, but a sandbox run never exited (240 s). Needs a watched
  run to see which dialog blocks it before `xedit script` can exist.
- In-game load and gameplay tiers: NOT RUN by the forge (by design).
