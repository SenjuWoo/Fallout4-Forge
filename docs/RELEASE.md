# Release

The one release path for Fallout 4 Forge. Each step names what must be true before the next one starts.

1. **Version.** Bump `__version__` in `src/f4forge/__init__.py` (patch for fixes, minor when behaviour or the CLI
   contract changes). Update its mirrors by hand: the top `## X.Y.Z - YYYY-MM-DD` entry of `CHANGELOG.md` (the
   release workflow publishes that entry as the notes), the `- Version:` line of `STATE.md`, the `Version:` line of
   `skills/fallout4-forge/SKILL.md` and `version` in `uabs-companion.json`. Never by a repo-wide string replace.
2. **Gate.** `f4forge verify` on the final tree: `failures` empty. Any edit after a pass runs it again.
3. **Push and CI.** Push `main`. Wait for the CI workflow on that exact commit to go green, and for CodeQL
   (default setup) on it; Dependabot, code-scanning and secret-scanning alerts at 0 open.
4. **Tag.** Tag `vX.Y.Z` on that commit and push the tag. `.github/workflows/release.yml` refuses a tag that does
   not match `__version__` and the CHANGELOG, or whose commit has no green CI run; it builds the zip twice
   (identical bytes), the `.sha256`, the manifest and the receipt with `scripts/release.py`, attests the zip and
   publishes the release. Never move a published tag and never replace a published asset: a mistake gets a new
   patch version.
5. **Check the asset.** Download it, compare the SHA-256, run `gh attestation verify <zip> --repo
   SenjuWoo/Fallout4-Forge`, rebuild locally with `python scripts/release.py <dir> --ref vX.Y.Z` and confirm the
   bytes are identical.
6. **Install on this PC.** From an ordinary terminal, as documented: `START-HERE.bat` (Windows PowerShell 5.1 runs
   `Install.ps1`; from a PowerShell 7 parent, clear `PSModulePath` for the child). Then `f4forge doctor`: exit 0,
   the `install` section shows every installed skill copy as `match` (content hash against the source) and no
   stale configured path. The release is done here, not at the tag.
