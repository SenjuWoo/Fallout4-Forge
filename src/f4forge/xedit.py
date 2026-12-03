r"""FO4Edit jobs in a sandbox: quick auto clean (ITM removal, UDR undelete).

FO4Edit edits plugins in its data folder. With Vortex's hardlink deployment a Data plugin and its staging copy are
one file (fact vortex.hardlink), so the forge never lets FO4Edit near either. A sandbox under %TEMP% gets the
target as a COPY and its masters as hardlinks (same volume) or copies; FO4Edit runs with -D:/-P: pointing there,
its own backups go into the sandbox, and the result is copied out to the workspace. The source plugin's hash and
every master's size and time are checked before and after. Switches were read from FO4Edit 4.1.5f itself
(quickautoclean, autoload, autoexit, -D:, -P:, -R:, -B:). It also holds a `script` switch, but a -script run on a
sandbox never exited on its own, so scripted record edits go through `f4forge records patch` (fact xedit.cli).
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from .util import ForgeError, ci_child, run, sha256_file

TOOL_ID = "xedit"


def exe() -> Path:
    from .tools import find_exe, tool_path
    p = find_exe(TOOL_ID)
    if p is None:
        folder = tool_path(TOOL_ID)
        cand = folder / "FO4Edit64.exe" if folder else None
        if cand and cand.is_file():
            return cand
        raise ForgeError("FO4Edit is not installed", "f4forge tools sync --only xedit --approve")
    # The lock's exe is xEdit64.exe; FO4Edit64.exe beside it selects the game by name (installed both ways).
    fo4 = p.parent / "FO4Edit64.exe"
    return fo4 if fo4.is_file() else p


def _resolve(plugin: str, game_root: Path) -> Path:
    p = Path(plugin)
    if p.is_file():
        return p
    data = ci_child(game_root, "Data")
    f = ci_child(data, plugin) if data else None
    if not f:
        raise ForgeError(f"{plugin} is neither a file nor in the game's Data folder", "pass a path or a Data plugin name")
    return f


def _closure(plugin_file: Path, game_root: Path) -> list[Path]:
    """Every master the plugin needs, found in Data (beside the plugin first), in load order."""
    from .plugin import read_header
    data = ci_child(game_root, "Data")
    order, seen, todo = [], set(), [plugin_file]
    while todo:
        f = todo.pop()
        for m in read_header(f)["masters"]:
            if m.lower() in seen:
                continue
            seen.add(m.lower())
            src = ci_child(plugin_file.parent, m) or (ci_child(data, m) if data else None)
            if not src:
                raise ForgeError(f"master {m} of {f.name} is not installed", "install it or clean with the master present")
            order.append(src)
            todo.append(src)
    try:
        from .loadorder import load_order
        rank = {o["plugin"].lower(): i for i, o in enumerate(load_order(game_root)["order"])}
    except ForgeError:
        rank = {}
    return sorted(order, key=lambda p: rank.get(p.name.lower(), 10_000))


def _place(src: Path, dst: Path) -> str:
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def _stat(p: Path) -> tuple:
    st = p.stat()
    return (st.st_size, int(st.st_mtime))


def parse_log(text: str) -> dict:
    """Counts from FO4Edit's quick clean log and the LOOT entry it prints at the end."""
    out = {"itm_removed": 0, "udr_undeleted": 0, "removed": [], "loot": {}}
    for m in re.finditer(r"Removed Records: (\d+)", text):
        out["itm_removed"] += int(m.group(1))
    for m in re.finditer(r"Undeleted Records: (\d+)", text):
        out["udr_undeleted"] += int(m.group(1))
    out["removed"] = [m.group(1) for m in re.finditer(r"^Removing: (.+)$", text, re.M) if not m.group(1).startswith("GRUP")][:50]
    block = text.split("LOOT Masterlist Entries", 1)[1] if "LOOT Masterlist Entries" in text else ""
    for key in ("itm", "udr", "nav"):
        m = re.search(rf"^\s*{key}: (\d+)", block, re.M)
        if m:
            out["loot"][key] = int(m.group(1))
    m = re.search(r"clean:\s*\n\s*- crc: (0x[0-9A-Fa-f]+)", block)
    if m:
        out["loot"]["clean_crc"] = m.group(1).upper().replace("0X", "0x")
    out["finished"] = "Quick Clean mode finished" in text or "Script finished" in text
    return out


def _sandbox(target_src: Path, game_root: Path, extra: list[Path] | None = None) -> tuple[Path, dict]:
    masters = _closure(target_src, game_root)
    for e in extra or []:
        for m in _closure(e, game_root) + [e]:
            if m.name.lower() not in {x.name.lower() for x in masters} and m.name.lower() != target_src.name.lower():
                masters.append(m)
    sb = Path(tempfile.mkdtemp(prefix="f4f-xedit-"))
    d = sb / "Data"
    d.mkdir()
    placed = {}
    for m in masters:
        placed[m.name] = _place(m, d / m.name)
    shutil.copy2(target_src, d / target_src.name)  # the target is always a copy, never a link
    from .game import data as game_data
    official = {n.lower() for n in game_data()["official_masters"]["order"]}
    active = [m.name for m in masters if m.name.lower() not in official] + [target_src.name]
    (sb / "plugins.txt").write_text("".join(f"*{n}\r\n" for n in active), encoding="utf-8")
    info = {"sandbox": str(sb), "masters": [m.name for m in masters], "placed": placed,
            "master_stats": {str(m): _stat(m) for m in masters}}
    return sb, info


def _run_xedit(sb: Path, argv_tail: list[str], timeout: int) -> dict:
    x = exe()
    d = sb / "Data"
    argv = [str(x), *argv_tail[:-1], "-autoexit", "-autoload", f"-D:{d}\\", f"-P:{sb / 'plugins.txt'}",
            f"-R:{sb / 'xedit.log'}", f"-B:{sb / 'backup'}\\", argv_tail[-1]]
    t = time.time()
    r = run_tree(argv, timeout=timeout, cwd=sb)
    log = (sb / "xedit.log").read_text(encoding="utf-8", errors="replace") if (sb / "xedit.log").is_file() else ""
    return {"argv": argv, "exit": r.get("exit"), "error": r.get("error"), "seconds": round(time.time() - t, 1), "log": log}


def run_tree(argv: list[str], timeout: int, cwd: Path | None = None) -> dict:
    """Run a program; on timeout stop only the process tree this call started (never other FO4Edit windows)."""
    import subprocess
    try:
        proc = subprocess.Popen([str(a) for a in argv], cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    except OSError as e:
        return {"ok": False, "exit": None, "error": f"cannot run {argv[0]}: {e}"}
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], timeout=60)
        else:
            proc.kill()
        out, err = proc.communicate()
        return {"ok": False, "exit": None, "error": f"timed out after {timeout}s", "stdout": out, "stderr": err}
    return {"ok": proc.returncode == 0, "exit": proc.returncode, "stdout": out, "stderr": err}


def _check_untouched(src: Path, src_hash: str, info: dict) -> list[str]:
    problems = []
    if sha256_file(src) != src_hash:
        problems.append(f"the source plugin {src} changed during the job")
    for m, st in info["master_stats"].items():
        if _stat(Path(m)) != tuple(st):
            problems.append(f"master {m} changed during the job")
    return problems


def clean(plugin: str, game_root: Path, out: Path | None = None, keep: bool = False, timeout: int = 1800,
          approve: bool = False) -> dict:
    src = _resolve(plugin, game_root)
    from .home import config_value
    ws = config_value("workspace_root")
    dest = out or (Path(ws) / "_cleaned" / src.name if ws else None)
    plan = {"plugin": str(src), "output": str(dest) if dest else None, "dry_run": not approve,
            "writes": "a copy in the workspace; the source plugin, Data and Vortex staging are never written"}
    if not approve:
        plan["masters"] = [m.name for m in _closure(src, game_root)]
        plan["hint"] = "rerun with --approve to run FO4Edit's quick auto clean on a sandbox copy"
        return plan
    if dest is None:
        raise ForgeError("no output path", "pass --out <file> or set workspace_root (f4forge config --set workspace_root=...)")
    from .guards import copy_replace, guard_write_target, norm
    guard_write_target(dest, game_root)
    if norm(dest) == norm(src):
        raise ForgeError("--out is the source plugin itself", "write the cleaned copy somewhere else")
    src_hash = sha256_file(src)
    sb, info = _sandbox(src, game_root)
    try:
        r = _run_xedit(sb, ["-quickautoclean", src.name], timeout)
        parsed = parse_log(r["log"])
        cleaned = sb / "Data" / src.name
        changed = sha256_file(cleaned) != src_hash
        problems = _check_untouched(src, src_hash, info)
        result = {**plan, "dry_run": False, "masters": info["masters"], "placed": info["placed"],
                  "exit": r["exit"], "seconds": r["seconds"], **parsed, "changed": changed, "problems": problems}
        if r.get("error"):
            result["error"] = r["error"]
        if parsed["finished"] and not problems:
            copy_replace(cleaned, dest)  # an existing --out may be hard-linked: replace it, never write through it
            result["written"] = str(dest)
            result["sha256"] = sha256_file(dest)
        result["ok"] = parsed["finished"] and not problems
        if result.get("written"):
            (dest.parent / (dest.name + ".xedit.log")).write_text(r["log"], encoding="utf-8")
        if keep:
            result["sandbox"] = str(sb)
        return result
    finally:
        if not keep:
            shutil.rmtree(sb, ignore_errors=True)


def dirty(game_root: Path, loot_files: list[Path] | None = None) -> dict:
    """Active plugins the LOOT masterlist calls dirty, matched by CRC32 of the installed file, with the ITM/UDR/
    navmesh counts LOOT recorded. A plugin whose CRC is listed as clean is reported clean."""
    import zlib

    import yaml

    from .bashtags import _loot_files
    from .loadorder import load_order
    data = ci_child(game_root, "Data")
    active = {o["plugin"].lower(): o["plugin"] for o in load_order(game_root)["order"]}
    rows, files = [], _loot_files(loot_files)
    entries = {}
    for f in files:
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        for row in doc.get("plugins") or []:
            n = row.get("name") if isinstance(row, dict) else None
            if isinstance(n, str) and n.lower() in active and (row.get("dirty") or row.get("clean")):
                e = entries.setdefault(n.lower(), {"dirty": [], "clean": []})
                e["dirty"] += row.get("dirty") or []
                e["clean"] += row.get("clean") or []
    clean_n = 0
    for low, e in sorted(entries.items()):
        f = ci_child(data, active[low]) if data else None
        if not f:
            continue
        crc = zlib.crc32(f.read_bytes()) & 0xFFFFFFFF
        hit = next((d for d in e["dirty"] if int(d.get("crc", -1)) == crc), None)
        if hit:
            rows.append({"plugin": active[low], "crc": f"0x{crc:08X}", "itm": hit.get("itm", 0), "udr": hit.get("udr", 0),
                         "nav": hit.get("nav", 0), "fix": f"f4forge xedit clean \"{active[low]}\" --approve"
                         if not hit.get("nav") else "deleted navmeshes need a manual fix in FO4Edit; see the mod page"})
        elif any(int(c.get("crc", -1)) == crc for c in e["clean"]):
            clean_n += 1
    return {"sources": [str(f) for f in files], "dirty": rows, "dirty_count": len(rows), "verified_clean": clean_n,
            "note": "only plugins LOOT has a CRC for are judged; a plugin LOOT does not know may still be dirty"}
