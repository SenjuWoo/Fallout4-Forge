# PLAN - Fallout 4 Forge

Open rows only. A row leaves when it is done (CHANGELOG and git keep the record); finished work orders are in
`docs/PLAN-ARCHIVE.md`. A row is done only when its Verify passes.

| ID | Task | Status | Owner | Verify |
|---|---|---|---|---|
| P01 | Release 0.4.0 by `docs/RELEASE.md`: push, CI and CodeQL green on the commit, alerts 0, tag, check the asset, install on this PC, doctor | pending | release stage | `gh release view v0.4.0`; `f4forge doctor` exit 0 with `install` all `match` |
| P02 | FO4Edit `-script:`: the 4.1.5f executable holds the switch, but a sandbox run never exited (240 s). A watched run must show which dialog blocks it before `xedit script` can exist | pending | owner (watched GUI run) | a sandbox `-script:` run exits by itself; then a test for `xedit script` |
| P03 | `records validate` reports engine-hardcoded FormIDs (below 0x800, absent from Fallout4.esm) as dangling; source a fact for the hardcoded range, then exclude them | pending | forge | fact in facts.json with tier and source; a test with a synthetic link below 0x800 |
| P04 | Load order: whether the engine sorts by the ESM flag alone or also by the .esm/.esl extension is not a recorded fact (the forge never reorders) | pending | forge | fact in facts.json with tier and source |
| P05 | Synthetic fixtures for overrides of WRLD/QUST without children and CELL/REFR/INFO overrides (proven on installed plugins only, so CI does not cover them) | pending | forge | `python -m unittest tests.test_records` on the CI worker job covers them |
| P06 | Tiers the forge cannot run: a third-party FOMOD (none on this PC), the MCP server spawned by a desktop client, in-game load of forge-written archives | pending | owner | evidence recorded in STATE.md; until then NOT RUN |
