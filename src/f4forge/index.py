"""Local index of the installed game, stored under the forge home (index/):
assets (every path in the archive name tables plus loose Data files), scripts (.pex names), and records
(EditorID and FormKey of installed plugins, through the worker). Rebuild after installing or removing mods.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .home import home_dir, require_writable
from .util import ForgeError, ci_child, save_json

_ASSETS: dict[str, set] = {}
_ASSET_MAP: dict[str, dict] = {}  # path -> providing archive (or "loose"), loaded once per process


def index_dir() -> Path:
    return home_dir() / "index"


def build_assets(game_root: Path) -> dict:
    from . import ba2
    t = time.time()
    dd = ci_child(game_root, "Data")
    names: dict[str, str] = {}
    errors = []
    for p in sorted(dd.glob("*.ba2")):
        try:
            for e in ba2.Archive(p).entries:
                names.setdefault(ba2.norm(e["name"]), p.name)
        except ForgeError as ex:
            errors.append(f"{p.name}: {ex}")
    loose = 0
    for sub in ("Meshes", "Textures", "Materials", "Scripts", "Sound", "Interface", "Music"):
        d = ci_child(dd, sub)
        if not d:
            continue
        for f in d.rglob("*"):
            if f.is_file():
                names[f.relative_to(dd).as_posix().replace("/", "\\").lower()] = "loose"
                loose += 1
    out = {"built": time.strftime("%Y-%m-%dT%H:%M:%S"), "game_root": str(game_root), "assets": len(names),
           "loose": loose, "errors": errors, "seconds": round(time.time() - t, 1)}
    index_dir().mkdir(parents=True, exist_ok=True)
    with open(index_dir() / "assets.json", "w", encoding="utf-8") as f:
        json.dump({"meta": out, "assets": names}, f)
    _ASSETS.clear()
    _ASSET_MAP.clear()
    return out


def _asset_map() -> dict | None:
    p = index_dir() / "assets.json"
    if not p.is_file():
        return None
    key = str(p)
    if key not in _ASSET_MAP:
        with open(p, encoding="utf-8") as f:
            _ASSET_MAP[key] = json.load(f)["assets"]
    return _ASSET_MAP[key]


def assets(game_root: Path | None = None, required: bool = False) -> set | None:
    p = index_dir() / "assets.json"
    if not p.is_file():
        if required:
            raise ForgeError("no asset index yet", "f4forge index")
        return None
    key = str(p)
    if key not in _ASSETS:
        _ASSETS[key] = set(_asset_map())
    return _ASSETS[key]


def asset_source(path: str) -> str | None:
    m = _asset_map()
    return m.get(path.replace("/", "\\").lower()) if m is not None else None


def build_scripts(game_root: Path) -> dict:
    """Script names (.pex) from archives and loose files, from the asset index."""
    a = assets(game_root, required=True)
    names = sorted({x.rsplit("\\", 1)[-1][:-4] for x in a if x.endswith(".pex")})
    save_json(index_dir() / "scripts.json", {"scripts": names})
    return {"scripts": len(names)}


def build_records(game_root: Path) -> dict:
    """EditorID -> FormKey (winning override) for every active plugin, through the records worker (JSON lines)."""
    from . import records as R
    t = time.time()
    out = index_dir() / "records.jsonl"
    res = R.call({"verb": "index", **R.base_request(game_root, None), "out": str(out)}, timeout=7200)
    return {"records": res.get("records"), "scanned": res.get("scanned"), "plugins": res.get("plugins"),
            "seconds": round(time.time() - t, 1)}


def build(game_root: Path, records: bool = True) -> dict:
    require_writable("index")
    out = {"assets": build_assets(game_root)}
    out["scripts"] = build_scripts(game_root)
    if records:
        try:
            out["records"] = build_records(game_root)
        except ForgeError as e:
            out["records"] = {"skipped": str(e), "fix": e.fix}
    save_json(index_dir() / "index.json", out)
    return out


def find_records(edid: str, limit: int = 50, rtype: str | None = None, exact: bool = False,
                 plugin: str | None = None) -> list[dict]:
    """EditorID search in the record index. exact: whole EditorID; plugin: only records whose winning override is
    in that plugin (the index keeps the winner only)."""
    p = index_dir() / "records.jsonl"
    if not p.is_file():
        raise ForgeError("no record index yet", "f4forge index")
    q = edid.lower()
    t = rtype.upper() if rtype else None
    pl = plugin.lower() if plugin else None
    out = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            r = json.loads(ln)
            e = (r.get("edid") or "").lower()
            if (e == q if exact else q in e) and (t is None or (r.get("type") or "").upper() == t) and \
                    (pl is None or (r.get("winning") or "").lower() == pl):
                out.append(r)
                if len(out) >= limit:
                    break
    return out


def freshness(game_root: Path) -> dict | None:
    """None without an index; else its build facts and what has changed since: plugins.txt edited later, or a
    different number of active plugins than the record index covers."""
    meta_p = index_dir() / "index.json"
    if not meta_p.is_file():
        return None
    from .util import load_json
    meta = load_json(meta_p)
    built = meta_p.stat().st_mtime
    stale = []
    try:
        from .loadorder import load_order
        lo = load_order(game_root)
        ptxt = Path(lo["plugins_txt"]) if lo["plugins_txt"] else None
        if ptxt and ptxt.is_file() and ptxt.stat().st_mtime > built:
            stale.append("plugins.txt changed after the index was built (fix: f4forge index)")
        if (meta.get("records") or {}).get("skipped"):
            stale.append("the record step of the last index build failed; records.jsonl is older than the index "
                         "(fix: f4forge index)")
        n = (meta.get("records") or {}).get("plugins")
        if n is not None and n != lo["active"]:
            stale.append(f"the record index covers {n} plugins, the load order has {lo['active']} (fix: f4forge index)")
    except ForgeError as e:
        stale.append(f"load order unreadable: {e}")
    return {"meta": {"built": (meta.get("assets") or {}).get("built"), "assets": (meta.get("assets") or {}).get("assets"),
                     "records": (meta.get("records") or {}).get("records")}, "stale": stale}
