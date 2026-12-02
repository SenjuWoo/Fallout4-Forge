r"""Write guards shared by every command that writes a plugin or a mod file.

The game's Data folder and Vortex staging are never written by an editing command: Vortex deploys by hardlink, so a
Data file and its staging file are one file and an edit to either changes both (fact vortex.hardlink). Paths are
compared after removing \\?\ / \\.\ prefixes, resolving links and case-folding.
"""
from __future__ import annotations

import os
from pathlib import Path

from .util import ForgeError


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
    from . import vortex
    from .util import ci_child
    if not game_root:
        return []
    return [r for r in (ci_child(game_root, "Data"), vortex.staging_root(game_root)) if r]


def guard_write_target(target, game_root: Path | None) -> None:
    for r in protected_roots(game_root):
        if inside(target, r):
            raise ForgeError(f"{target} is inside {r}; the forge never writes plugins there",
                             "write into a project or the workspace, then deploy or install it")


def safe_relative(rel: str) -> str | None:
    """A Data-relative path that stays inside its root, with forward slashes; None for an absolute path, a drive
    letter, a UNC path or any '..' segment."""
    r = rel.replace("\\", "/")
    if not r or r.startswith("/") or (len(r) > 1 and r[1] == ":"):
        return None
    parts = [p for p in r.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or ":" in p for p in parts):
        return None
    return "/".join(parts)
