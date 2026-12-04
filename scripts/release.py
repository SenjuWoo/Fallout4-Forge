"""Build the release assets of one commit: python scripts/release.py <outdir> [--ref HEAD]

Everything comes from tracked files of that commit (`git archive`), so an untracked private file cannot ship.
The source zip is built twice and must be byte-identical. Next to it:

- <zip>.sha256            sha256sum format
- <name>-manifest.json    every file in the zip with size and SHA-256, the pin files, the version (deterministic:
                          the same commit always gives the same bytes)
- <name>-receipt.json     how this build ran: commit, tree, git and Python versions, the workflow run when there
                          is one, and the hashes of the three assets above (not deterministic by nature)

The release workflow runs this script and then attests the zip (build provenance); a maintainer can run the same
command locally and compare hashes with the published release. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN_FILES = ("tools.lock.json", "workers/F4Forge.Records/packages.lock.json", "pyproject.toml")


def git(*args: str) -> bytes:
    # git archive writes the commit time into the zip in the local time zone; UTC makes the bytes the same on
    # every machine (the release runner is UTC), so anyone can rebuild a release asset and compare.
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True,
                          env={**os.environ, "TZ": "UTC"}).stdout


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def version_at(ref: str) -> str:
    text = git("show", f"{ref}:src/f4forge/__init__.py").decode("utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def build(outdir: Path, ref: str = "HEAD") -> dict:
    commit = git("rev-parse", ref).decode().strip()
    tree = git("rev-parse", f"{commit}^{{tree}}").decode().strip()
    version = version_at(commit)
    name = f"Fallout4-Forge-{version}"
    prefix = name + "/"
    a = git("archive", "--format=zip", f"--prefix={prefix}", commit)
    b = git("archive", "--format=zip", f"--prefix={prefix}", commit)
    if a != b:
        raise SystemExit("git archive gave different bytes twice; the release is not reproducible")
    files = []
    with zipfile.ZipFile(io.BytesIO(a)) as zf:
        for info in sorted(zf.infolist(), key=lambda i: i.filename):
            if info.is_dir():
                continue
            files.append({"path": info.filename[len(prefix):], "bytes": info.file_size, "sha256": sha256(zf.read(info))})
    by_path = {f["path"]: f for f in files}
    manifest = {"schema": "f4forge-release-manifest/1", "name": "Fallout 4 Forge", "version": version, "commit": commit,
                "tree": tree, "archive": f"{name}-source.zip", "archive_prefix": prefix, "files_count": len(files),
                "bytes": sum(f["bytes"] for f in files),
                "pins": {p: by_path[p]["sha256"] for p in PIN_FILES if p in by_path},
                "bundled_binaries": [], "files": files}
    outdir.mkdir(parents=True, exist_ok=True)
    zip_path = outdir / f"{name}-source.zip"
    zip_path.write_bytes(a)
    sums = outdir / f"{zip_path.name}.sha256"
    sums.write_text(f"{sha256(a)}  {zip_path.name}\n", encoding="utf-8", newline="\n")
    man_path = outdir / f"{name}-manifest.json"
    man_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    man_path.write_bytes(man_bytes)
    env = os.environ
    receipt = {"schema": "f4forge-build-receipt/1", "version": version, "commit": commit, "tree": tree,
               "built_from": "git archive of tracked files, built twice, identical bytes",
               "git": git("--version").decode().strip(), "python": platform.python_version(),
               "os": platform.platform(),
               "workflow": {k: env[v] for k, v in (("repository", "GITHUB_REPOSITORY"), ("run_id", "GITHUB_RUN_ID"),
                                                   ("run_attempt", "GITHUB_RUN_ATTEMPT"), ("ref", "GITHUB_REF"),
                                                   ("workflow", "GITHUB_WORKFLOW"), ("runner_image", "ImageOS"),
                                                   ("runner_image_version", "ImageVersion")) if env.get(v)} or None,
               "ci_run_checked": env.get("F4FORGE_CI_RUN") or None,
               "assets": {zip_path.name: sha256(a), sums.name: sha256(sums.read_bytes()), man_path.name: sha256(man_bytes)}}
    rec_path = outdir / f"{name}-receipt.json"
    rec_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"version": version, "commit": commit, "zip": zip_path.name, "sha256": sha256(a), "bytes": len(a),
            "files": len(files), "manifest": man_path.name, "manifest_sha256": sha256(man_bytes), "receipt": rec_path.name,
            "sha256_file": sums.name}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("outdir")
    ap.add_argument("--ref", default="HEAD")
    args = ap.parse_args()
    print(json.dumps(build(Path(args.outdir), args.ref)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
