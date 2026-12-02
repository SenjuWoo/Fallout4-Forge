r"""Vortex, read only: deployment manifests, staged mods, which mod owns a deployed file, what a mod lost.

Vortex writes `vortex.deployment.json` into each deployment target (Data, and the game root for the dinput/enb
mod types). Each lists the deployed files with the staging folder they came from. With the hardlink activator a
Data file and its staging file are the same file (fact vortex.hardlink), so the forge never edits either in place.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .util import ForgeError, ci_child

MANIFEST = "vortex.deployment.json"


def _manifests(game_root: Path) -> list[Path]:
    out = []
    data = ci_child(game_root, "Data")
    if data and (data / MANIFEST).is_file():
        out.append(data / MANIFEST)
    out += sorted(p for p in game_root.glob("vortex.deployment*.json") if p.is_file())
    return out


def _load(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ForgeError(f"{p.name} does not parse: {e}", "redeploy in Vortex, or check the file")


def staging_root(game_root: Path | None) -> Path | None:
    """Staging folder from the Data manifest, else the default under %APPDATA%."""
    if game_root:
        for m in _manifests(game_root):
            sp = _load(m).get("stagingPath")
            if sp and Path(sp).is_dir():
                return Path(sp)
    if os.environ.get("APPDATA"):
        d = Path(os.environ["APPDATA"]) / "Vortex" / "fallout4" / "mods"
        if d.is_dir():
            return d
    return None


def status(game_root: Path) -> dict:
    rows = []
    for m in _manifests(game_root):
        d = _load(m)
        rows.append({"manifest": str(m), "method": d.get("deploymentMethod"), "files": len(d.get("files", [])),
                     "target": d.get("targetPath") or "", "staging": d.get("stagingPath"),
                     "mods": len({f.get("source") for f in d.get("files", [])}),
                     "deployed_ms": d.get("deploymentTime")})
    st = staging_root(game_root)
    mods = sorted(p.name for p in st.iterdir() if p.is_dir()) if st else []
    return {"vortex": bool(rows), "manifests": rows, "staging": str(st) if st else None, "staged_mods": len(mods),
            "note": ("hardlink deployment: a Data file and its staging file are one file; edit copies only"
                     if any(r["method"] == "hardlink_activator" for r in rows) else None)}


def owners(game_root: Path) -> dict[str, dict]:
    """Deployed relative path (lower case, forward slashes, prefixed by the manifest's target) -> owner row."""
    out = {}
    for m in _manifests(game_root):
        d = _load(m)
        prefix = "" if m.parent.name.lower() == "data" else "<game>/"
        for f in d.get("files", []):
            rel = prefix + f["relPath"].replace("\\", "/")
            out[rel.lower()] = {"path": rel, "mod": f.get("source"), "manifest": m.name}
    return out


def owner(game_root: Path, query: str, like: bool = False, limit: int = 200) -> dict:
    table = owners(game_root)
    q = query.replace("\\", "/").lower().lstrip("/")
    if q.startswith("data/"):
        q = q[5:]
    hits = [v for k, v in table.items() if (q in k if like else k == q)]
    return {"query": query, "matches": hits[:limit], "count": len(hits),
            "hint": None if hits else "not deployed by Vortex (vanilla, Creation Club, or another manager)"}


def find_mod(game_root: Path | None, name: str) -> Path:
    """A staged mod folder by exact name, else a unique case-insensitive substring."""
    st = staging_root(game_root)
    if not st:
        raise ForgeError("no Vortex staging folder found", "pass a folder or archive path instead")
    p = st / name
    if p.is_dir():
        return p
    hits = [d for d in st.iterdir() if d.is_dir() and name.lower() in d.name.lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ForgeError(f"no staged mod matches {name!r}", "f4forge vortex mods --filter <text>")
    raise ForgeError(f"{len(hits)} staged mods match {name!r}: " + "; ".join(h.name for h in hits[:8]),
                     "use a longer part of the name")


def mods(game_root: Path | None, filt: str | None = None, limit: int = 500) -> dict:
    """Staged mods with their top-level plugins and archives (fast: no deep walk)."""
    st = staging_root(game_root)
    if not st:
        raise ForgeError("no Vortex staging folder found", "is Vortex managing Fallout 4 on this PC?")
    deployed = {}
    if game_root:
        for v in owners(game_root).values():
            deployed[v["mod"]] = deployed.get(v["mod"], 0) + 1
    rows = []
    for d in sorted(st.iterdir(), key=lambda x: x.name.lower()):
        if not d.is_dir() or (filt and filt.lower() not in d.name.lower()):
            continue
        top = [p for p in d.iterdir()]
        rows.append({"mod": d.name,
                     "plugins": sorted(p.name for p in top if p.suffix.lower() in (".esp", ".esm", ".esl")),
                     "ba2": sorted(p.name for p in top if p.suffix.lower() == ".ba2"),
                     "folders": sorted(p.name for p in top if p.is_dir())[:12],
                     "deployed_files": deployed.get(d.name, 0)})
    return {"staging": str(st), "count": len(rows), "mods": rows[:limit]}


def lost_files(game_root: Path, mod_dir: Path) -> dict:
    """Files of one staged mod that Vortex deployed from another mod instead (the conflict loser's view)."""
    table = owners(game_root)
    lost, won, absent = {}, 0, 0
    for p in mod_dir.rglob("*"):
        if not p.is_file() or p.name.lower() in ("meta.ini", "__folder_managed_by_vortex"):
            continue
        rel = p.relative_to(mod_dir).as_posix().lower()
        row = table.get(rel)
        if row is None:
            absent += 1
        elif row["mod"] == mod_dir.name:
            won += 1
        else:
            lost.setdefault(row["mod"], []).append(rel)
    return {"deployed_from_this_mod": won, "not_deployed": absent,
            "lost_to": {k: {"files": len(v), "sample": v[:5]} for k, v in sorted(lost.items(), key=lambda kv: -len(kv[1]))}}
