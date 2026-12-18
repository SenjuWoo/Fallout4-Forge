# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.4.1
Commit: ea879b3
Date: 2026-12-17
Assessor: claude-opus-5-5, owner update pass: moved four pins, rebuilt and ran each on this PC, ran the gate; not an independent reviewer
Verdict: solid
Bar: Wrye Bash, FO4Edit and Spriggit for the record work they wrap; the fleet standard (FLEET.md) for the agent surface

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd: f4forge verify on 0.4.1 exit 0 (suite, worker find in Fallout4.esm, official and Caprica compiles, installed archive headers, index age, byte-identical source archive); run: f4forge native build of a new plugin on CommonLibF4 5bf0ee91 with xmake 3.1.3 (x64, three exports); run: the Mutagen 0.55.0 worker indexes 538 plugins (467,202 records); load and gameplay tiers NOT RUN by design |
| Output quality (look, feel, sound, craft against the bar) | 4 | run: leveled merge equals the installed Bashed Patch on 167/167 shared lists (0.3.0, merge code unchanged except stale-list removal); run: a reused merge target now drops a list that is no longer contested (tests.test_records) |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: python tests/run_tests.py (hostile-input suites test_formats and test_write_paths); run: a 5 KB faked Spriggit stack keeps the failing YAML path, file and next command (ToolFailureExcerptTests); run: tools pin hashes the new tag's asset when an earlier tag's copy of the same name is cached (ToolsDownloadTests) |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: f4forge verify --quick (version mirrors, tool lock, payload); run: upstream watch scan of upstreams.json shows no pending or unknown row (F4SE source held on its release tag with the reason); AGENTS.md 4.9 KB with every claim under a test |
| Install, docs and packaging (a stranger can use it) | 4 | run: Install.ps1 under Windows PowerShell 5.1 with PSModulePath cleared, as START-HERE.bat runs it, then f4forge doctor; run: the installer dry run test; run: documented files are tracked and not export-ignored (ReleaseContentsTests); seen: v0.4.1 release assets match their `.sha256`, the attestation verifies and a local rebuild is byte-identical; run: START-HERE.bat install of 0.4.1, doctor exit 0 with every skill copy `match` |
| Evidence (what was really run or seen, not assumed) | 4 | cmd: f4forge verify lists skipped and degraded checks by name and never counts them as passes; NOT RUN tiers named in STATE.md and PLAN.md |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- FO4Edit Pascal scripts cannot run unattended (PLAN P02), so scripted FO4Edit edits are not available.
- The gate is slow: 2 to 4 minutes here, most of it the suite and a Papyrus compile that took about 56 s under disk
  load in this pass (about 1.5 s on a quiet disk). Running the suite alongside the other checks did not help: the
  compile slowed further and the wall time did not drop.
- `records validate` still reports engine-hardcoded FormIDs below 0x800 as dangling (PLAN P03).

## Not checked
- In-game load and gameplay of anything the forge writes: NOT RUN (needs the game, which this pass does not launch).
- A third-party FOMOD installer and the MCP server spawned by a desktop client (PLAN P06).

## Next to raise the score
- A watched FO4Edit `-script:` run to find the blocking dialog, then `xedit script` with a test (PLAN P02).
