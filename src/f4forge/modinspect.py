"""Inspect any existing mod, read only: a loose folder, a zip/7z/rar archive, or a staged Vortex mod by name.

One report: what the mod ships (plugins with masters and record counts, BA2 archives, loose assets by kind,
scripts, native F4SE plugins), whether its framework configs validate (MCM, RobCo Patcher, Base Object Swapper,
LooksMenu, BodySlide), its FOMOD installer, and for a staged Vortex mod which files it lost to other mods.
Archives other than zip are unpacked into a temporary folder (never next to the source) and removed afterwards.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

from .util import ForgeError

PLUGIN_EXT = (".esp", ".esm", ".esl")
# Data-relative top folder (or extension) -> category. Order matters: the first match wins.
CATEGORIES = [
    ("f4se_plugins", lambda r, e: r.startswith("f4se/plugins/") and e == ".dll"),
    ("f4se_config", lambda r, e: r.startswith("f4se/")),
    ("mcm", lambda r, e: r.startswith("mcm/")),
    ("scripts_pex", lambda r, e: e == ".pex"),
    ("scripts_psc", lambda r, e: e == ".psc"),
    ("meshes", lambda r, e: r.startswith("meshes/")),
    ("textures", lambda r, e: r.startswith("textures/")),
    ("materials", lambda r, e: r.startswith("materials/") or e in (".bgsm", ".bgem")),
    ("voice", lambda r, e: r.startswith("sound/voice/")),
    ("sound", lambda r, e: r.startswith(("sound/", "music/"))),
    ("interface", lambda r, e: r.startswith("interface/") or e == ".swf"),
    ("strings", lambda r, e: r.startswith("strings/")),
    ("bodyslide", lambda r, e: r.startswith("tools/bodyslide/")),
    ("animation", lambda r, e: e == ".hkx" or r.startswith(("aaf/", "animationtextdata/"))),
    ("vis_precombined", lambda r, e: r.startswith(("vis/", "meshes/precombined/"))),
    ("fomod", lambda r, e: r.startswith("fomod/")),
    ("ini", lambda r, e: e == ".ini"),
    ("docs", lambda r, e: e in (".txt", ".md", ".pdf", ".html", ".url") and "/" not in r),
]


MARKERS = ("meshes/", "textures/", "materials/", "scripts/", "sound/", "music/", "interface/", "f4se/", "mcm/",
           "strings/", "tools/", "vis/", "aaf/", "data/")


def _option_relative(rel: str) -> str:
    """In a FOMOD source tree (Core/Meshes/x.nif, Option A/Data/x.esp) drop the option folders in front of the
    Data-relative part, so the file is counted by what it is."""
    parts = rel.split("/")
    for i in range(len(parts)):
        tail = "/".join(parts[i:])
        low = tail.lower()
        if low.startswith("data/"):
            return tail[5:]
        if low.startswith(MARKERS) or (i == len(parts) - 1 and Path(low).suffix in PLUGIN_EXT + (".ba2",)):
            return tail
    return rel


def _category(rel: str) -> str:
    r = rel.lower()
    e = Path(r).suffix
    if e in PLUGIN_EXT and "/" not in r:
        return "plugins"
    if e == ".ba2" and "/" not in r:
        return "ba2"
    for name, test in CATEGORIES:
        if test(r, e):
            return name
    return "other"


def _data_root(root: Path) -> tuple[Path, str | None]:
    """A mod folder may wrap its Data files in Data/ or one extra folder; find where plugins/meshes start."""
    markers = {"meshes", "textures", "scripts", "materials", "f4se", "mcm", "sound", "interface"}

    def looks(d: Path) -> bool:
        return any(p.suffix.lower() in PLUGIN_EXT or p.suffix.lower() == ".ba2" or p.name.lower() in markers
                   for p in d.iterdir())
    if looks(root):
        return root, None
    subs = [p for p in root.iterdir() if p.is_dir()]
    for s in subs:
        if s.name.lower() == "data" and looks(s):
            return s, "Data/"
    if len(subs) == 1 and looks(subs[0]):
        return subs[0], subs[0].name + "/"
    return root, None


def _plugin_row(p: Path, load_order: set[str] | None) -> dict:
    from . import plugin
    try:
        info = plugin.inspect(p)
    except Exception as e:  # a damaged or foreign file is a finding, not a crash
        return {"name": p.name, "error": str(e)[:200]}
    row = {"name": p.name, "esm": info["flags"]["esm"], "esl": info["flags"]["esl"], "light": info["light"],
           "masters": info["masters"], "records": info["records_walked"], "new": info["formids"]["new"],
           "overrides": info["formids"]["overrides"], "top_types": dict(list(info["types"].items())[:8])}
    if load_order is not None:
        row["missing_masters"] = [m for m in info["masters"] if m.lower() not in load_order]
    return row


def _ba2_row(p: Path) -> dict:
    from . import ba2
    try:
        arc = ba2.Archive(p)
    except Exception as e:
        return {"name": p.name, "error": str(e)[:200]}
    tops = Counter(e["name"].replace("\\", "/").split("/", 1)[0].lower() for e in arc.entries)
    return {"name": p.name, "version": arc.version, "type": arc.type, "files": arc.count, "bytes": arc.size,
            "top_folders": dict(tops.most_common(8))}


def _configs(data: Path, load_order: set[str] | None) -> dict:
    from . import datakinds, frameworks_cfg, mcm
    out = {"checked": 0, "failed": 0, "results": []}

    def add(kind, rel, res):
        out["checked"] += 1
        ok = bool(res.get("ok"))
        out["failed"] += not ok
        if not ok or len(out["results"]) < 40:
            out["results"].append({"kind": kind, "file": rel, "ok": ok,
                                   "errors": (res.get("errors") or [])[:5]})
    mcm_root = next((p for p in data.iterdir() if p.name.lower() == "mcm" and p.is_dir()), None)
    if mcm_root:
        cfg = next((p for p in mcm_root.iterdir() if p.name.lower() == "config" and p.is_dir()), None)
        for d in (sorted(x for x in cfg.iterdir() if x.is_dir()) if cfg else []):
            add("mcm", f"MCM/Config/{d.name}", mcm.validate(d, load_order))
    for p in data.rglob("*.ini"):
        rel = p.relative_to(data).as_posix()
        low = rel.lower()
        if "robco_patcher/" in low:
            add("robco", rel, frameworks_cfg.robco_validate(p, None, load_order))
        elif low.endswith("_swap.ini") and "/" not in low:
            add("bos", rel, frameworks_cfg.bos_validate(p))
    for p in data.rglob("*"):
        low = p.relative_to(data).as_posix().lower()
        if low.startswith("f4se/plugins/f4ee/presets/") and p.suffix.lower() == ".json":
            add("looksmenu", low, datakinds.validate_any(p))
        elif low.startswith("tools/bodyslide/") and p.suffix.lower() == ".xml" and ("sliderpresets" in low or "slidergroups" in low):
            add("bodyslide", low, datakinds.validate_any(p))
    return out


class _FolderZip:
    """The zipfile surface fomod.validate_xml/simulate need, over a folder."""

    def __init__(self, root: Path):
        self.root = root
        self._names = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]

    def namelist(self):
        return self._names

    def read(self, name):
        return (self.root / name).read_bytes()


def _fomod(view) -> dict | None:
    from . import fomod
    names = {n.lower(): n for n in view.namelist()}
    if "fomod/moduleconfig.xml" not in names:
        return None
    import xml.etree.ElementTree as ET
    errs = fomod.validate_xml(view)
    row = {"present": True, "errors": errs}
    try:
        root = fomod._parse(view.read(names["fomod/moduleconfig.xml"]))
        row["module_name"] = (root.findtext("moduleName") or "").strip()
        steps = root.findall(".//installStep")
        row["steps"] = [{"name": s.get("name"), "groups": [{"name": g.get("name"), "type": g.get("type"),
                                                             "options": [p.get("name") for p in g.iter("plugin")]}
                                                            for g in s.iter("group")]} for s in steps][:20]
        row["conditional_installs"] = len(root.findall(".//conditionalFileInstalls/patterns/pattern"))
    except (ET.ParseError, KeyError):
        pass
    return row


def _walk(data: Path, load_order: set[str] | None, view_root: Path) -> dict:
    fomod_tree = any(p.name.lower() == "fomod" and p.is_dir() for p in view_root.iterdir())
    cats, sizes = Counter(), Counter()
    plugins, archives, dlls, psc_only = [], [], [], []
    pex = set()
    psc = {}
    total = 0
    for p in view_root.rglob("*"):
        if not p.is_file():
            continue
        total += 1
        try:
            rel = p.relative_to(data).as_posix()
        except ValueError:
            rel = "../" + p.relative_to(view_root).as_posix()
        c = _category(rel)
        if fomod_tree and c == "other":
            c = _category(_option_relative(rel))
        cats[c] += 1
        sizes[c] += p.stat().st_size
        if c == "plugins":
            plugins.append(_plugin_row(p, load_order))
        elif c == "ba2":
            archives.append(_ba2_row(p))
        elif c == "f4se_plugins":
            dlls.append(rel)
        elif c == "scripts_pex":
            pex.add(p.stem.lower())
        elif c == "scripts_psc":
            psc[p.stem.lower()] = rel
    psc_only = sorted(v for k, v in psc.items() if k not in pex)
    issues = []
    for row in plugins:
        if row.get("missing_masters"):
            issues.append({"code": "MISSING-MASTER", "message": f"{row['name']} needs {', '.join(row['missing_masters'])}",
                           "fix": "install the master or drop the plugin"})
        if row.get("error"):
            issues.append({"code": "PLUGIN-READ", "message": f"{row['name']}: {row['error']}", "fix": ""})
    for a in archives:
        if a.get("error"):
            issues.append({"code": "BA2-READ", "message": f"{a['name']}: {a['error']}", "fix": ""})
    if psc_only and not pex and not archives:
        issues.append({"code": "PSC-WITHOUT-PEX", "message": f"{len(psc_only)} script sources without a compiled .pex",
                       "fix": "the game runs .pex only; compile with f4forge papyrus compile"})
    return {"files": total, "categories": dict(cats.most_common()), "bytes_by_category": dict(sizes.most_common()),
            "plugins": plugins, "archives": archives, "f4se_dlls": dlls[:40],
            "scripts": {"pex": len(pex), "psc": len(psc), "psc_without_pex": psc_only[:20]}, "issues": issues}


def _load_order(game_root: Path | None) -> set[str] | None:
    if not game_root:
        return None
    try:
        from .loadorder import load_order
        lo = load_order(game_root)
        return {o["plugin"].lower() for o in lo["order"]}
    except ForgeError:
        return None


def inspect_folder(root: Path, game_root: Path | None, source_kind: str = "folder") -> dict:
    lo = _load_order(game_root)
    data, wrapper = _data_root(root)
    out = {"source": str(root), "kind": source_kind, "data_root": wrapper or "", "game_load_order": lo is not None}
    out.update(_walk(data, lo, root))
    out["configs"] = _configs(data, lo)
    out["fomod"] = _fomod(_FolderZip(root))
    out["issues"] += [{"code": "CONFIG-INVALID", "message": f"{r['kind']} {r['file']}: {'; '.join(str(e.get('message', e)) for e in r['errors'][:2])}",
                       "fix": "f4forge validate-config " + r["file"]} for r in out["configs"]["results"] if not r["ok"]][:20]
    if out["fomod"] and out["fomod"]["errors"]:
        out["issues"].append({"code": "FOMOD", "message": f"{len(out['fomod']['errors'])} FOMOD problem(s)", "fix": "see fomod.errors"})
    out["ok"] = not any(i["code"] in ("MISSING-MASTER", "PLUGIN-READ", "BA2-READ", "FOMOD") for i in out["issues"])
    return out


MAX_UNPACKED = 64 << 30  # total uncompressed size of a zip mod; far above any real mod, far below a zip bomb


def _drop_escapes(root: Path) -> list[str]:
    """Remove every link in an unpacked tree that points outside it (7-Zip and bsdtar can restore symlinks and
    junctions); the walk never follows one. Returns the removed entries, root-relative."""
    from .tools import _inside
    removed = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in list(dirnames) + filenames:
            p = Path(dirpath) / name
            if not _inside(root, p):
                try:
                    if p.is_symlink() or os.path.isfile(p):
                        p.unlink()
                    else:
                        os.rmdir(p)  # a junction: removes the link, never its target
                except OSError:
                    continue
                removed.append(p.relative_to(root).as_posix())
                if name in dirnames:
                    dirnames.remove(name)
    return sorted(removed)


def _unpack(archive: Path, dest: Path) -> str:
    from .tools import bsdtar, seven_zip
    from .util import run
    exe = seven_zip()
    if exe:
        r = run([exe, "x", "-y", f"-o{dest}", str(archive)], timeout=3600)
        if r["ok"]:
            return "7z"
    tar = bsdtar()
    if tar:
        r = run([tar, "-xf", str(archive), "-C", str(dest)], timeout=3600)
        if r["ok"]:
            return "bsdtar"
    raise ForgeError(f"could not unpack {archive.name}", "install 7-Zip (7z on PATH) or use Windows 10+ tar")


def inspect(target: str, game_root: Path | None) -> dict:
    """Entry point: a folder, an archive, or a staged Vortex mod name."""
    p = Path(target)
    if p.is_dir():
        out = inspect_folder(p, game_root)
    elif p.is_file() and p.suffix.lower() in (".zip", ".7z", ".rar"):
        tmp = Path(tempfile.mkdtemp(prefix="f4f-inspect-"))
        try:
            if p.suffix.lower() == ".zip":
                try:
                    with zipfile.ZipFile(p) as zf:
                        total = sum(i.file_size for i in zf.infolist())
                        if total > MAX_UNPACKED:
                            raise ForgeError(f"{p.name} unpacks to {total} bytes, more than the {MAX_UNPACKED} the forge "
                                             "unpacks for an inspection", "unpack it yourself and run f4forge mod inspect <folder>")
                        zf.extractall(tmp)
                except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as e:
                    raise ForgeError(f"cannot unpack {p.name}: {e}", "check the archive (damaged, encrypted or an "
                                     "unsupported compression); 7-Zip may open what zipfile cannot")
                how, dropped = "zipfile", []
            else:
                how = _unpack(p, tmp)
                dropped = _drop_escapes(tmp)
            out = inspect_folder(tmp, game_root, source_kind=p.suffix.lower().lstrip("."))
            out["source"], out["unpacked_with"] = str(p), how
            if dropped:
                out["issues"].append({"code": "ARCHIVE-LINK", "message": f"{len(dropped)} link(s) pointing outside the "
                                      f"archive were removed before inspection: {', '.join(dropped[:5])}",
                                      "fix": "do not install this archive as is"})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    elif p.is_file():
        raise ForgeError(f"{p.name} is not a folder or a .zip/.7z/.rar archive", "pass a mod folder or archive")
    else:
        from . import vortex
        mod = vortex.find_mod(game_root, target)
        out = inspect_folder(mod, game_root, source_kind="vortex")
        if game_root:
            out["vortex"] = {"mod": mod.name, **vortex.lost_files(game_root, mod)}
    return out
