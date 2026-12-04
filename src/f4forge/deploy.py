"""Deploy a project's data/ into the game's Data (or a mod-manager mod folder with --to) for testing.

Dry run unless --approve. Writes a receipt under the forge home, keyed by the target folder's full path; backs up
any file it replaces; refuses to overwrite a file its receipt does not own unless --force (which backs it up first).
Files are replaced by rename, so a file a mod manager hard-linked from its staging folder is never changed in staging.
The receipt is saved as the run goes, so a run that stops halfway still owns what it wrote.
plugins.txt is untouched unless --enable-plugin (backed up first; undeploy takes back the line it added).
undeploy removes what deploy wrote and restores the backups; a file changed since deploy is left, with its entry.
"""
from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path

from .guards import copy_replace, norm, write_replace
from .home import home_dir, require_writable
from .util import ForgeError, ci_child, load_json, save_json, sha256_file

SAVE_EVERY_SECONDS = 0.5


def _receipt_path(mid: str, target: Path) -> Path:
    key = hashlib.sha256(norm(target).encode("utf-8")).hexdigest()[:16]
    return home_dir() / "deploy" / f"{mid}-{key}.json"


def _legacy_receipt_path(mid: str, target: Path) -> Path:
    """Older receipts were named after the target folder's name only (every Data folder shared one); they are read
    when their recorded target matches and moved to the new name on the next approved run."""
    tag = "data" if target.name.lower() == "data" else "to-" + "".join(c for c in target.name if c.isalnum())[:30]
    return home_dir() / "deploy" / f"{mid}-{tag}.json"


def _read_receipt(p: Path) -> dict:
    try:
        rec = load_json(p)
    except (OSError, ValueError) as e:
        rec, why = None, str(e)
    else:
        why = "not a deploy receipt"
    if (not isinstance(rec, dict) or not isinstance(rec.get("files"), dict)
            or not all(isinstance(v, dict) for v in rec["files"].values())):
        raise ForgeError(f"deploy receipt {p} cannot be read ({why})",
                         f"restore it from a backup; or delete {p} and run f4forge deploy --force --approve "
                         "(the files it listed then count as not deployed by this project)")
    return rec


def _same_target(rec: dict, target: Path) -> bool:
    return bool(rec.get("target")) and norm(rec["target"]) == norm(target)


def _load_receipt(mid: str, target: Path) -> tuple[Path, dict | None, Path | None]:
    """(receipt path, receipt or None, legacy file to retire on the next save). A receipt counts only when the
    target it recorded is this target."""
    rp = _receipt_path(mid, target)
    if rp.is_file():
        rec = _read_receipt(rp)
        return rp, (rec if _same_target(rec, target) else None), None
    legacy = _legacy_receipt_path(mid, target)
    if legacy.is_file():
        rec = _read_receipt(legacy)
        if _same_target(rec, target):
            return rp, rec, legacy
    return rp, None, None


def _save(rp: Path, rec: dict, legacy: Path | None) -> None:
    save_json(rp, rec)
    if legacy is not None and legacy.is_file():
        legacy.unlink()  # migrated: the new name holds it now


def _unique(p: Path) -> Path:
    if not p.exists():
        return p
    i = 1
    while p.with_name(f"{p.name}.{i}").exists():
        i += 1
    return p.with_name(f"{p.name}.{i}")


def _target(game_root: Path | None, to: str | None) -> Path:
    if to:
        return Path(to)
    if not game_root:
        raise ForgeError("no game folder to deploy into", "pass --game or --to <mod folder>")
    d = ci_child(game_root, "Data")
    if not d:
        raise ForgeError(f"no Data folder in {game_root}", "check the game folder")
    return d


def deploy(root: Path, game_root: Path | None, approve: bool = False, force: bool = False, to: str | None = None,
           enable_plugin: bool = False) -> dict:
    from .package import payload_files
    from .project import load_manifest
    m = load_manifest(root)
    target = _target(game_root, to)
    rp, old, legacy = _load_receipt(m["id"], target)
    old_files = old["files"] if old else {}
    actions, refused = [], []
    for rel, src in payload_files(root):
        dst = target / rel
        info = old_files.get(rel)
        if dst.exists():
            if info is not None and info.get("sha256") and sha256_file(dst) == info["sha256"]:
                act = "update" if info["sha256"] != sha256_file(src) else "same"
            elif info is not None:
                act = "update-changed"  # ours, but changed since: keep a copy of the changed file too
            elif force:
                act = "overwrite-backup"
            else:
                refused.append(rel)
                continue
        else:
            act = "create"
        actions.append({"file": rel, "action": act})
    out = {"project": m["id"], "target": str(target), "dry_run": not approve, "actions": actions, "refused": refused,
           "refused_reason": "exists and this project did not deploy it (use --force to back it up and replace)" if refused else None}
    if enable_plugin and m.get("plugin"):
        out["enable_plugin"] = m["plugin"]["name"]
    if not approve:
        out["hint"] = "rerun with --approve to copy (a mod manager's next deployment may revert direct Data changes)"
        return out
    require_writable("deploy --approve")
    if refused and not force:
        raise ForgeError(f"{len(refused)} file(s) exist that this project did not deploy", "review them, or pass --force")
    backup = home_dir() / "deploy" / "backups" / m["id"] / time.strftime("%Y%m%d-%H%M%S")
    rec = {**(old or {}), "project": m["id"], "target": str(target), "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "files": dict(old_files)}
    last_save = 0.0
    try:
        for a in actions:
            rel = a["file"]
            if a["action"] == "same":
                continue
            src = root / "data" / rel
            dst = target / rel
            # An entry joins the receipt only once it holds a backup or a hash: an empty one would claim a file
            # this run never wrote.
            entry = dict(rec["files"].get(rel, {}))
            if dst.exists() and a["action"] in ("overwrite-backup", "update-changed"):
                # The first backup is the file as it was before this project touched it; undeploy restores that one.
                # Later copies of a changed file are kept beside it, never over it.
                first = a["action"] == "overwrite-backup" and not entry.get("backup")
                b = _unique(backup / rel if first else backup / "changed" / rel)
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, b)
                if first:
                    entry["backup"] = str(b)
                else:
                    entry["changed_backups"] = entry.get("changed_backups", []) + [str(b)]
                rec["files"][rel] = entry
                _save(rp, rec, legacy)
                last_save = time.monotonic()
            copy_replace(src, dst)  # rename: never writes through a hard link
            entry["sha256"] = sha256_file(dst)
            rec["files"][rel] = entry
            if time.monotonic() - last_save >= SAVE_EVERY_SECONDS:
                _save(rp, rec, legacy)
                last_save = time.monotonic()
        if enable_plugin and m.get("plugin"):
            pt = _enable_plugin(m["plugin"]["name"])
            out["plugins_txt"] = pt
            if pt["changed"]:
                rec["plugins_txt"] = pt
    finally:
        # Whatever stopped the loop, the receipt names every file written so far.
        if rec["files"] or rec.get("plugins_txt"):
            _save(rp, rec, legacy)
    out["receipt"] = str(rp)
    return out


# --- plugins.txt: edited as bytes, so its encoding and line endings stay as they are ---------------------------

def _plugins_txt() -> Path:
    from .game import my_games
    p = my_games().get("plugins_txt")
    if not p:
        raise ForgeError("plugins.txt not found", "enable the plugin in your mod manager")
    return Path(p)


def _encoding(data: bytes) -> str:
    for enc in ("utf-8", "cp1252"):
        try:
            data.decode(enc)
            return enc
        except UnicodeDecodeError:
            pass
    return "latin-1"


def _line_text(line: bytes, enc: str) -> str:
    return line.rstrip(b"\r\n").decode(enc, "replace").strip()


def _enable_plugin(name: str) -> dict:
    p = _plugins_txt()
    data = p.read_bytes()
    enc = _encoding(data)
    lines = data.splitlines(keepends=True)
    want = "*" + name
    if any(_line_text(ln, enc).lower() == want.lower() for ln in lines):
        return {"file": str(p), "changed": False}
    try:
        new = want.encode(enc)
    except UnicodeEncodeError:
        raise ForgeError(f"{name} cannot be written into plugins.txt ({enc})", "enable the plugin in your mod manager")
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    b = _unique(home_dir() / "deploy" / "backups" / f"plugins.txt.{time.strftime('%Y%m%d-%H%M%S')}")
    b.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, b)
    previous, added_eol = None, False
    for i, ln in enumerate(lines):
        if _line_text(ln, enc).lower() == name.lower():  # listed but inactive: activate it where it stands
            previous = _line_text(ln, enc)
            lines[i] = new + ln[len(ln.rstrip(b"\r\n")):]
            break
    else:
        if lines and not lines[-1].endswith((b"\n", b"\r")):
            lines[-1] += eol
            added_eol = True
        lines.append(new + eol)
    write_replace(p, b"".join(lines))
    return {"file": str(p), "changed": True, "backup": str(b), "line": want, "previous": previous,
            "added_eol": added_eol}


def _disable_plugin(info: dict) -> dict:
    """Take back what _enable_plugin did: drop the line it appended, or put the inactive line back."""
    p = Path(info["file"])
    if not p.is_file():
        return {"file": str(p), "changed": False, "reason": "plugins.txt is gone"}
    data = p.read_bytes()
    enc = _encoding(data)
    lines = data.splitlines(keepends=True)
    for i, ln in enumerate(lines):
        if _line_text(ln, enc).lower() == info["line"].lower():
            if info.get("previous"):
                lines[i] = info["previous"].encode(enc, "replace") + ln[len(ln.rstrip(b"\r\n")):]
            else:
                del lines[i]
                if info.get("added_eol") and i == len(lines) and lines:
                    lines[-1] = lines[-1].rstrip(b"\r\n")
            write_replace(p, b"".join(lines))
            return {"file": str(p), "changed": True, "reverted": info["line"]}
    return {"file": str(p), "changed": False, "reason": f"{info['line']} is no longer in plugins.txt"}


def undeploy(root: Path, game_root: Path | None, approve: bool = False, to: str | None = None) -> dict:
    from .project import load_manifest
    m = load_manifest(root)
    target = _target(game_root, to)
    rp, rec, legacy = _load_receipt(m["id"], target)
    if rec is None:
        raise ForgeError("nothing deployed by this project here (no receipt)", "nothing to undo")
    plan, skipped = [], []
    for rel, info in rec["files"].items():
        dst = target / rel
        if dst.is_file() and info.get("sha256") and sha256_file(dst) != info["sha256"]:
            skipped.append(rel)  # changed after deploy: leave it, and keep its entry and backup
            continue
        plan.append({"file": rel, "action": "restore" if info.get("backup") else "remove"})
    out = {"project": m["id"], "target": str(target), "dry_run": not approve, "actions": plan, "skipped_changed": skipped}
    if rec.get("plugins_txt"):
        out["plugins_txt"] = {"revert": rec["plugins_txt"]["line"]}
    if not approve:
        return out
    require_writable("undeploy --approve")
    files = rec["files"]
    try:
        for a in plan:
            dst = target / a["file"]
            info = files[a["file"]]
            if a["action"] == "restore":
                b = Path(info["backup"])
                if not b.is_file():
                    raise ForgeError(f"the backup of {a['file']} is missing ({b})",
                                     f"put the original back by hand (Steam: verify the game files), then delete {rp}")
                copy_replace(b, dst)  # creates a removed parent folder; never writes through a hard link
            elif dst.is_file():
                dst.unlink()
            del files[a["file"]]
        if rec.get("plugins_txt"):
            out["plugins_txt"] = _disable_plugin(rec["plugins_txt"])
            del rec["plugins_txt"]
    finally:
        if files or rec.get("plugins_txt"):
            _save(rp, rec, legacy)
        else:
            rp.unlink(missing_ok=True)
            if legacy is not None:
                legacy.unlink(missing_ok=True)
    if files:
        out["receipt_kept"] = str(rp)
        out["hint"] = ("files changed since deploy were left with their receipt entry and backup; put them back by hand "
                       "or redeploy, then run undeploy again")
    out["done"] = True
    return out
