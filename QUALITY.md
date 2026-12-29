# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.5.2
Commit: 8b2b9cb142cb
Date: 2026-12-29
Assessor: maintainer pass; 0.5.1 changes the installer, the doctor and one skill line, everything else stands as assessed on 0.5.0 (used the forge as a new agent would, ran the suite and the gate); not an independent reviewer
Verdict: solid
Bar: Wrye Bash, FO4Edit and Spriggit for the record work they wrap; the fleet standard (FLEET.md) for the agent surface

| Dimension | Score | Evidence |
|---|---|---|
| Overrides start from the winning record (0.5.2) | 4 | cmd: a plan with an override asks for the whole load order, as `records override` does. Not checked: the patch in the running game. |
| Works as asked (every requested feature, end to end) | 4 | run: one project with nine kinds from `new` through `build`, `check --compile` and `package` to a validated zip; run: `records new` after `build`, which failed before 0.5.0; run: plain-language and multi-part requests through `plan`; load and gameplay tiers NOT RUN by design |
| Output quality (look, feel, sound, craft against the bar) | 4 | run: `tex convert` returns the source pixel values for PNGs with and without a colour tag (it darkened tagged ones before); run: leveled merge equals the installed Bashed Patch on 167/167 shared lists (0.3.0, merge code unchanged except stale-list removal) |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: python tests/run_tests.py (hostile-input suites test_formats and test_write_paths); run: `logs` on a real F4SE log folder (50 plugins loaded) names real problems and no longer advises removing a crash logger's library; run: wrong commands and a missing file answer with the cause and the next command |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: f4forge verify --quick (version mirrors, tool lock, payload); run: upstream watch shows no pending or unknown row (F4SE source held on its release tag with the reason); the suite takes 18 to 21 s in parallel, 99 s before |
| Install, docs and packaging (a stranger can use it) | 4 | run: the installer dry run under Windows PowerShell 5.1 and the redirect guard tests; run: documented files are tracked and not export-ignored (ReleaseContentsTests); run: the dry run with and without a shared skill folder names one Codex copy (InstallerDryRunTests); 0.5.0 was released, attested and installed |
| Evidence (what was really run or seen, not assumed) | 4 | cmd: f4forge verify lists skipped and degraded checks by name and never counts them as passes; NOT RUN tiers named in STATE.md and PLAN.md |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- FO4Edit Pascal scripts cannot run unattended (PLAN P02), so scripted FO4Edit edits are not available.

## Not checked
- The full local gate on 0.5.1: NOT RUN (quick gate and the covering test classes only; CI runs the full suite).
- In-game load and gameplay of anything the forge writes: NOT RUN (needs the game, which this pass does not launch).
- A third-party FOMOD installer and the MCP server spawned by a desktop client (PLAN P06).

## Next to raise the score
- A watched FO4Edit `-script:` run to find the blocking dialog, then `xedit script` with a test (PLAN P02).
