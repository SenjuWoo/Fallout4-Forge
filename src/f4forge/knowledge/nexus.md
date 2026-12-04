# Nexus Mods

- `f4forge nexus mod <id>` and `f4forge nexus find <name>` use the public Nexus GraphQL API (read-only, no key) [fact:xedit.nexus_page]
- Framework pages are in frameworks.json with verified IDs (F4SE 42147, Address Library 47327, MCM 21497, LooksMenu 12631, RobCo 69798, BOS 67528) [fact:frameworks.installed]
- `f4forge nexus page` writes description.bbcode with requirement links, changelog and file description [fact:frameworks.installed]
- The Nexus changelog box (shown by Vortex too) makes every line break a bullet: paste `dist/nexus/changelog-nexus.txt` - one line per change, no wrapped lines, no blank lines, no list markers, group names as a `Fixed: ` prefix [fact:nexus.changelog_format]
- Uploading stays manual (no public upload API) [fact:xedit.nexus_page]
- List every requirement the project's kinds add (f4forge.json requirements) [fact:frameworks.installed]
