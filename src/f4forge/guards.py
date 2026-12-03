r"""Write guards shared by every command that writes a plugin or a mod file.

The game folder (Data included) and Vortex staging are never written by an editing command: Vortex deploys by hardlink, so a
Data file and its staging file are one file and an edit to either changes both (fact vortex.hardlink). Paths are
compared after removing \\?\ / \\.\ prefixes, resolving links and case-folding.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .util import ForgeError

# Windows device names: reserved with any extension ("NUL.esp" opens the device, not a file).
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{d}{i}" for d in ("COM", "LPT") for i in list("0123456789") + [chr(0xB9), chr(0xB2), chr(0xB3)]}


def norm(p) -> str:
    s = str(p)
    for pre in ("\\\\?\\UNC\\", "\\\\?\\", "\\\\.\\"):
        if s.startswith(pre):
            s = ("\\\\" if "UNC" in pre else "") + s[len(pre):]
    return os.path.normcase(os.path.realpath(s))


def inside(path, base) -> bool:
    t, b = norm(path), norm(base).rstrip("\\/")
    return t == b or t.startswith(b + os.sep)


def protected_roots(game_root: Path | None) -> list[Path]:
    """The game folder, its Data (listed too: a Data junction resolves outside the game folder) and Vortex staging."""
    from . import vortex
    from .util import ci_child
    if not game_root:
        return []
    return [r for r in (Path(game_root), ci_child(Path(game_root), "Data"), vortex.staging_root(game_root)) if r]


def detect_game_root() -> Path | None:
    """The game folder find_game would pick (argument-free), or None when there is none."""
    from .game import find_game
    try:
        return find_game()[0]
    except ForgeError:
        return None


def guard_write_target(target, game_root: Path | None) -> None:
    for r in protected_roots(game_root):
        if inside(target, r):
            raise ForgeError(f"{target} is inside {r}; the forge never writes plugins there (only deploy and ck "
                             "write into the game, dry run until --approve)",
                             "write into a project or the workspace (f4forge config --set workspace_root=<folder>), "
                             "then f4forge deploy --approve")


def copy_replace(src, dst) -> None:
    """Copy src over dst through a temp file in dst's folder and a rename. A rename replaces the directory entry,
    so a dst hard-linked from mod-manager staging is never written through. The temp file never outlives a failure."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=dst.name + ".", suffix=".f4forge-tmp", dir=str(dst.parent))
    os.close(fd)
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_replace(dst, data: bytes) -> None:
    """copy_replace for bytes in memory."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=dst.name + ".", suffix=".f4forge-tmp", dir=str(dst.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def unsafe_name(part: str) -> bool:
    """A single path segment Windows cannot hold as written: a device name (any extension), a trailing dot or
    space (silently stripped), a stream colon, a control or wildcard character."""
    if not part or part != part.rstrip(" .") or any(c in part for c in ':*?"<>|') or any(ord(c) < 32 for c in part):
        return True
    return part.split(".", 1)[0].rstrip(" ").upper() in RESERVED_NAMES


def safe_relative(rel: str) -> str | None:
    """A Data-relative path that stays inside its root, with forward slashes; None for an absolute path, a drive
    letter, a UNC path, any '..' segment, or a segment Windows cannot hold (unsafe_name)."""
    r = rel.replace("\\", "/")
    if not r or r.startswith("/") or (len(r) > 1 and r[1] == ":"):
        return None
    parts = [p for p in r.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or unsafe_name(p) for p in parts):
        return None
    return "/".join(parts)
