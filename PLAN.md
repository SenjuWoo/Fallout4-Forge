# PLAN - Fallout 4 Forge 0.3.0 (quality upgrade)

The open work order. Finished work orders (0.1.0-0.2.0, T01-T46, R, C, S rows, decisions, assumptions, risks) are
in `docs/PLAN-ARCHIVE.md`. Rules that still hold are in `AGENTS.md`.

Goal: every promise the forge makes is true and tested - correct results, hostile input handled, writes confined,
one gate command, reproducible releases with provenance, a lean cold start for an agent.

A row is `complete` only when its Verify passes; Evidence is `cmd:<command> @ <sha> exit=<n>`.

## Tasks (ranked: broken or untrue, then fragile, then slow or wasteful, then untidy)

| ID | Task | Status | Depends on | Verify | Evidence |
|---|---|---|---|---|---|
| U01 | deploy: receipt keyed by the target folder's name, so two folders named `Data` share one and a foreign file is overwritten without `--force`; key by the resolved target path, migrate old receipts | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U02 | deploy: an update replaced the backup of the original, so undeploy restored the wrong bytes; keep the first backup | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U03 | receipts saved late or deleted early (deploy mid-run failure, undeploy/ckpe-uninstall with skipped files, failed git clone in tools sync) | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U04 | ck ckpe-install twice loses the user's originals (second run backs up CKPE's own files) | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U05 | in-place copies write through hardlinks into Vortex staging (ck install/uninstall, deploy restore, xedit --out); one atomic temp+replace helper | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U06 | writers other than deploy/ck could write into the game: `fomod build/test-install --out`, `package --out`, `new --out`, `framework build --out <game root>`; guard covers the game root, all writers call it | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U07 | Papyrus decompile route wrote BA2 entries outside its cache folder (`..\` names) | complete | - | cmd:python -m unittest tests.test_formats | cmd:python -m unittest tests.test_formats @ 08b700a exit=0 (22 tests) |
| U08 | BA2 extract overwrote case-colliding names and wrote NTFS alternate streams; FOMOD validate accepted `..` destinations, `:stream` and reserved device names | complete | - | cmd:python -m unittest tests.test_formats tests.test_write_paths | cmd:python -m unittest tests.test_formats @ 08b700a exit=0 (22 tests); cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U09 | Install.ps1 / Uninstall.ps1 rewrote the user PATH as REG_SZ with `%VAR%` entries expanded; read and write the raw registry value, only on change | complete | - | file:Install.ps1 (parse check + CI install job) | file:Install.ps1 parses, Update-UserPath run against a throwaway registry key @ 08b700a; CI install job on the release commit |
| U10 | deploy `--enable-plugin` corrupted non-ASCII names in plugins.txt, wrote it non-atomically, and undeploy never reverted it | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U11 | `package --archives --fomod` packed `Options/` files into the BA2, leaving a FOMOD with no options, exit 0 | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U12 | corrupt or hostile input: DDS mip count hang, BA2 file-count MemoryError, unbounded zlib inflate (BA2 and plugin records), records past EOF accepted, truncated PEX/NIF/PE/TES4 and bad BGSM/voice values exit 3 | complete | - | cmd:python -m unittest tests.test_formats | cmd:python -m unittest tests.test_formats @ 08b700a exit=0 (22 tests) |
| U13 | user errors reported as forge bugs (exit 3): any missing input path, bad framework plan values, `nexus mod abc`, unparseable FOMOD XML, corrupt receipts, bad material JSON | complete | - | cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_write_paths | cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_f4forge.McpServerTests tests.test_f4forge.DoctorTests tests.test_f4forge.ToolsTests @ 08b700a exit=0 (27 tests); cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U14 | Papyrus: a failed compile reported ok when a stale .pex existed; a relative script path failed with both compilers | complete | - | cmd:python -m unittest tests.test_formats; cmd:f4forge verify | cmd:python -m unittest tests.test_formats @ 08b700a exit=0 (22 tests); cmd:f4forge verify @ 08b700a exit=0 (16 pass, 0 fail, 87 s) |
| U15 | ck: a Creation Kit that failed to start exited 0; README promised receipt/backups/undo for every ck command | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U16 | logs: crash logs counted twice when the crash logger writes into the F4SE folder | complete | - | cmd:python -m unittest tests.test_formats | cmd:python -m unittest tests.test_formats @ 08b700a exit=0 (22 tests) |
| U17 | doctor said the records worker was ok when it was older than its source | complete | - | cmd:python -m unittest tests.test_f4forge.DoctorTests | cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_f4forge.McpServerTests tests.test_f4forge.DoctorTests tests.test_f4forge.ToolsTests @ 08b700a exit=0 (27 tests) |
| U18 | tests leaked the real tools folder and worker path into later tests (isolation; one test copied 1868 real files) | complete | - | cmd:python tests/run_tests.py (time) | cmd:python tests/run_tests.py @ 08b700a exit=0 (220 tests, 1 skipped, 85 s; 0.2.0: 148 tests, 140-148 s) |
| U19 | records worker targets net9.0 (out of support since 2026-11-10); move to net10.0, regenerate the lock, rebuild, rerun worker tests | complete | - | cmd:f4forge worker build; cmd:python -m unittest tests.test_f4forge.WorkerTests tests.test_f4forge.PatchWorkerTests | cmd:f4forge worker status @ 08b700a exit=0 (built, not stale, net10.0, lock 31 packages); cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests) |
| U20a | `records new/override` wrote into Data or staging unguarded; EditorIDs unchecked; FormKeys with an upper-case extension refused | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20b | override of WRLD/QUST copied every child record (222 MB worldspace); CELL, REFR and INFO overrides exited 3 | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20c | merge-leveled: header flags taken from the winner only (63 of 158 lists differed), padding and case counted as changes (identical-to-master lists written), empty origin lists skipped; now a port of Wrye Bash's merger | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20d | validate: light-plugin floor not passed, link record type unchecked, whole load order loaded (16.2 s -> 9.4 s on the target's masters) | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20e | load order and index: plugins.txt with a BOM misread, duplicate names differing in case, a stale index or stale worker used silently, index written non-atomically, `index` exit 0 when the record step failed | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20f | patch plans: `--plugins` dropped the target's masters, `new` matched no type, list edits on non-list fields and null on value types crashed | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20g | knowledge topic names allowed path traversal; Spriggit output unguarded; BashTags files applied before LOOT (Wrye Bash applies them after) | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U20h | `asset_source` re-read the 100 MB asset index per call (100 calls: 49.8 s -> 0.5 s); `records show` had no field view; worker temp folders left behind | complete | - | cmd:python -m unittest tests.test_records; installed checks | cmd:python -m unittest tests.test_records @ 08b700a exit=0 (21 tests); installed: Bashed Patch comparison 167/167, WRLD 00003C override 940 KB |
| U21 | untrue text: fact xedit.cli ("no script switch"), SECURITY.md (network only in tools sync), WORKSPACE_OWNERSHIP ("nothing is built"), STATE evidence table, merge-leveled `tags_from`, AGENTS module table, CHANGELOG "Unreleased" header | complete | - | cmd:f4forge verify --quick | cmd:f4forge verify --quick @ 08b700a exit=0 (10 pass, 0.7 s) |
| U22 | MCP 2026-07-28: tool list lacked ttlMs/cacheScope, results lacked the server identity; tool results now also carry structuredContent | complete | - | cmd:python -m unittest tests.test_f4forge.McpServerTests | cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_f4forge.McpServerTests tests.test_f4forge.DoctorTests tests.test_f4forge.ToolsTests @ 08b700a exit=0 (27 tests) |
| U23 | BA2 name hash wrong for non-ASCII names (3 of 504,355 installed entries); `ba2 pack` crashed on them | complete | - | cmd:f4forge ba2 verify --all-installed | cmd:f4forge ba2 verify --all-installed @ 08b700a exit=0 (643 archives ok); writers refuse non-ASCII names (DECISIONS B26) |
| U24 | no single gate: add `f4forge verify` (every check, `failures` list with check/file/cause, `--quick`) | complete | - | cmd:f4forge verify | cmd:f4forge verify @ 08b700a exit=0 (16 pass, 0 fail, 87 s) |
| U25 | errors: usage errors gain the nearest valid word and the real usage line; the invocation log records the failure message and rolls over at 1 MB | complete | - | cmd:python -m unittest tests.test_f4forge.CliContractTests | cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_f4forge.McpServerTests tests.test_f4forge.DoctorTests tests.test_f4forge.ToolsTests @ 08b700a exit=0 (27 tests) |
| U26 | release: manifest (every file + hash), build receipt and signed provenance beside the zip; CI builds the assets twice; xmake pinned; Python 3.15 in the matrix | complete | - | cmd:python scripts/release.py <dir> twice; CI on the release commit | cmd:python scripts/release.py <dir> twice + cmp @ 08b700a exit=0 (zip 1,270,720 bytes, identical; manifest identical) |
| U27 | small wrong results: relative config paths stored as given, `bump` replaced version-like substrings, MCM modName ".", FOMOD zip bytes differed by OS | complete | - | cmd:python -m unittest tests.test_write_paths | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests) |
| U28 | tools sync: a moved pin left the old folder behind; downloads accepted http and had no size bound; folder removed before its replacement was in place; 7z/rar unpack unchecked | complete | - | cmd:python -m unittest tests.test_write_paths tests.test_f4forge.ToolsTests | cmd:python -m unittest tests.test_write_paths @ 08b700a exit=0 (32 tests); cmd:python -m unittest tests.test_f4forge.CliContractTests tests.test_f4forge.McpServerTests tests.test_f4forge.DoctorTests tests.test_f4forge.ToolsTests @ 08b700a exit=0 (27 tests) |
| U29 | Uninstall `-RemoveHome` deleted live deploy/CKPE receipts; installer skill backups grew on every run | complete | - | file:Uninstall.ps1 | file:Uninstall.ps1 parses, Get-LiveReceipts run @ 08b700a; -RemoveHome flow and backup pruning parse-checked only |
| U30 | memory: BA2 writers held every blob in memory; `package` had an O(n^2) membership test | complete | - | cmd:python -m unittest tests.test_formats (identical bytes) + measured peak | cmd:python -m unittest tests.test_formats @ 08b700a exit=0 (22 tests); pack of 160 MB: peak 160 MB -> 8 MB, output SHA-256 identical |
| U31 | Caprica compile of one script takes ~20 s (official: ~1.5 s); find the split, cache what the forge rebuilds | complete | - | cmd:f4forge papyrus compile --compiler caprica (time) | cmd:f4forge papyrus compile --compiler caprica @ 08b700a exit=0 (1.5 s; the 20 s run did not reproduce, cause not pinned: STATE gaps) |
| U32 | agent load: PLAN.md was 60 KB of finished tables in the mandated read; archive it, keep the open order only | complete | - | file:PLAN.md (bytes) | file:PLAN.md 60,681 -> under 18,000 bytes; history in docs/PLAN-ARCHIVE.md |
| U33 | cold start: traceback, hashlib and subprocess imported on every run; tool probes ran one after another in doctor | complete | - | cmd:python -X importtime -m f4forge --version; doctor time | cmd:python -m f4forge --version 174-205 -> 148-169 ms; doctor 1.0-1.4 s -> 0.52 s (tool probes 0.70 -> 0.19 s) @ 08b700a |
| U34 | untidy: dead code, tests inherited and run twice, check logic duplicated between tests and code | complete | - | cmd:python tests/run_tests.py | cmd:python tests/run_tests.py @ 08b700a exit=0 (220 tests, 1 skipped, 85 s; 0.2.0: 148 tests, 140-148 s) |
| U35 | lesson inbox: Vortex hardlink / own-base merge lesson folded into facts and the leveled-lists topic | complete | - | cmd:f4forge knowledge leveled-lists | cmd:f4forge knowledge leveled-lists @ 08b700a exit=0; lesson closed with lesson.py done |
| U37 | independent review: `ba2 pack`, `audio`, `tex`, `material`, `papyrus`, `mesh`, `native new` wrote into the game with `--out`; exit 3 on malformed material JSON, FOMOD priorities and control characters, MCM values of the wrong type, a damaged project manifest or receipt | complete | - | cmd:python -m unittest tests.test_write_paths.EveryWriterGuardedTests | cmd:python -m unittest tests.test_write_paths @ 578d62f exit=0 (35 tests); cmd:f4forge verify @ 578d62f exit=0 (16 pass, 223 tests, 82 s) |
| U36 | release 0.3.0: version, changelog, docs, skill, gate, push, CI green on the commit, tag, verify asset hashes, install, doctor | complete | U01-U35, U37 | cmd:gh release view v0.3.0; doctor exit 0 | cmd:gh run view 47233501347 @ 09a0e2f exit=0 (CI 13/13 jobs); cmd:gh release view v0.3.0 exit=0 (4 assets); cmd:sha256sum -c Fallout4-Forge-0.3.0-source.zip.sha256 exit=0 (aa93224d7f084a179810d4ebac9103166ea1bd044843df9e9ab8410b9c9e9556); cmd:gh attestation verify <zip> --repo SenjuWoo/Fallout4-Forge exit=0; local rebuild of v0.3.0 (TZ=UTC) byte-identical to the asset and manifest; zip installed into a throwaway home from an unpackaged terminal: install exit=0, selftest exit=0, verify --quick exit=0; live Install.ps1 + f4forge doctor exit=0; Dependabot, code scanning, secret scanning: 0 open |

## 0.3.2 AI-first contract (2026-12-12)

The upgrade the finished forges shipped on 2026-12-11 (Cyberpunk 0.8.2, Minecraft 1.15.2, Wallpaper 0.7.3, GTA,
MonsterHunter, Video, Risk of Rain 2), adapted to Fallout 4 Forge, which already had JSON output, `capabilities`,
`plan` and a generated MCP server. Baseline measured first: `--json` was a usage error on every command, the full
capabilities listing was 24,888 bytes with no per-command filter, and the only MCP surface was the typed
one-tool-per-command server (44 tools). The generated server stays; what was missing is the fleet-standard lean
surface and the flag agents pass to every forge.

| ID | Task | Status | Depends on | Verify | Evidence |
|---|---|---|---|---|---|
| A01 | `--json` accepted on every command in any position and dropped (output is always JSON); after `--` it stays a positional value | complete | - | cmd:python -m unittest tests.test_f4forge.RoutingTests.test_json_flag_accepted_everywhere tests.test_agent_contract | cmd:python -m unittest tests.test_f4forge.RoutingTests.test_json_flag_accepted_everywhere tests.test_agent_contract @ d247490 exit=0 |
| A02 | root `forge_mcp.py`: stdlib-only stdio bridge, four tools (f4forge_plan, f4forge_capabilities, f4forge_doctor, f4forge_run); the typed `f4forge mcp` server unchanged | complete | - | cmd:python -m unittest tests.test_agent_contract; cmd:python forge_mcp.py --check | cmd:python -m unittest tests.test_agent_contract @ d247490 exit=0 (4 tests); cmd:python forge_mcp.py --check @ d247490 exit=0 (45 commands indexed) |
| A03 | `capabilities <command>` prints only that command's entry; unknown name exits 2 naming it | complete | - | cmd:python -m unittest tests.test_f4forge.RoutingTests.test_capabilities_one_command tests.test_f4forge.RoutingTests.test_capabilities_equals_parser | cmd:python -m unittest tests.test_f4forge.RoutingTests.test_capabilities_one_command tests.test_f4forge.RoutingTests.test_capabilities_equals_parser @ d247490 exit=0; `capabilities records` is 3,191 bytes (full listing 25,033) |
| A04 | version 0.3.2 in every mirror (init, CHANGELOG, STATE, skill, companion), README/AGENTS/skill describe the bridge; full gate | complete | A01-A03 | cmd:f4forge verify | cmd:f4forge verify @ d247490 exit=0 (16 pass, 0 fail, 0 degraded, 82 s; suite 230 tests, 1 skipped); index rebuilt first (556 plugins) |
| A05 | AGENTS.md spells out the 0.3.2 agent contract for repo agents (`--json`/exit codes, `capabilities <command>` cold start, bridge registration and tools, typed server, bare-checkout route, skill/bundle/lesson-inbox sources, agent-contract test, evidence ceiling, release alert check); version 0.3.3 in every mirror, docs only | complete | A04 | cmd:f4forge verify --quick; cmd:python -m unittest tests.test_agent_contract tests.test_f4forge.HygieneTests tests.test_f4forge.SkillTests tests.test_f4forge.BundleRowTests | cmd:f4forge verify --quick @ c41885e exit=0 (10 pass, 0 fail, 0 degraded); cmd:python -m unittest tests.test_agent_contract tests.test_f4forge.HygieneTests tests.test_f4forge.SkillTests tests.test_f4forge.BundleRowTests @ c41885e exit=0 (4 + 6 tests, 1 skipped); CI run 48941588652 13/13 green and CodeQL green on c41885e; Dependabot/code-scanning/secret-scanning 0 open |

## Decisions

Findings came from three audits (write paths, format readers, records); each was reproduced by a script before it
was fixed and is now a test in `tests/test_write_paths.py`, `tests/test_formats.py` or `tests/test_records.py`
(the tests fail on the 0.2.0 code: 30 of 32, 22 of 22, 8 of 8 worker tests). Where the fix lives:

- U01-U03, U10 `src/f4forge/deploy.py` (`_receipt_path`, `_load_receipt`, `deploy`, `undeploy`, `_enable_plugin`).
- U04, U15 `src/f4forge/ck.py` (`ckpe_install`, `ckpe_uninstall`, `run_job`).
- U05, U06, U08 `src/f4forge/guards.py` (`copy_replace`, `protected_roots`, `safe_relative`); callers in `fomod.py`,
  `package.py`, `project.py`, `xedit.py`, `cli.py` (`cmd_records`, `cmd_framework`).
- U07, U14 `src/f4forge/papyrus.py` (`_decompile_game`, `compile_scripts`, `parse_pex`).
- U08, U12, U23, U30 `src/f4forge/ba2.py` (`_safe_target`, `extract`, `Archive._read`, `name_hashes`, `write_gnrl`,
  `write_dx10`); U12 also `dds.py` (`parse`), `plugin.py` (`Walker.records`), `nif.py` (`_R`), `pe.py`, `bgsm.py`,
  `audio.py`.
- U09, U29 `Install.ps1`, `Uninstall.ps1` (`Update-UserPath`, `Get-LiveReceipts`).
- U11, U27 `src/f4forge/package.py`, `project.py` (`bump`), `home.py` (`set_config`), `fwbuild.py`.
- U13, U25 `src/f4forge/cli.py` (`main`, `ForgeParser.error`, `_log`). U16 `logs.py` (`crash_dirs`).
- U17 `doctor.py` (`worker`). U18, U34 `tests/test_f4forge.py` (`Base.ENV`). U19 `workers/F4Forge.Records/*.csproj`.
- U20a-h `workers/F4Forge.Records/Program.cs` (`AddOverride`, `KeepOnly`, `MergeLeveled`, `Validate`,
  `CreateRecord`, `EditList`, `SetPath`), `records.py`, `patchplan.py`, `bashtags.py`, `loadorder.py`, `index.py`,
  `knowledge.py`, `spriggit.py`.
- U22 `mcp_server.py`. U24 `verify.py`. U26 `scripts/release.py`, `.github/workflows/`. U28 `tools.py`
  (`_install_clone`, sync). U33 `cli.py`, `util.py`, `tools.py` (`status`).

Choices made on the way are DECISIONS.md B22-B27. Departures from the first wording of a row:
- U03 the deploy receipt is saved after every backup and at least every 0.5 s, not after every file (a save per
  file is quadratic on large deploys); only a hard kill inside that window can leave created files unrecorded.
- U20c Relev plugins copy every header field and the flags, untagged plugins OR their flags in - Wrye Bash's
  rule, which is what the installed Bashed Patch shows.
- U23 no rule reproduces the three non-ASCII hashes, so writers refuse such names instead of guessing.
- U31 not fixed: the slow run did not reproduce.

## Open after this plan

- FO4Edit `-script:`: the 4.1.5f executable holds the switch, but a sandbox run never exited (240 s). Needs a watched
  run to see which dialog blocks it before `xedit script` can exist.
- In-game load and gameplay tiers: NOT RUN by the forge (by design).
- The rest: STATE.md, "Gaps and open items".
