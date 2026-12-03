r"""Bash tags (Relev, Delev, ...) per plugin, the way Wrye Bash reads them: the plugin header description
(`{{BASH:Relev,Delev}}`), Wrye Bash's bundled taglist, the LOOT masterlist and userlist (Vortex keeps both under
%APPDATA%\Vortex\fallout4), then Data/BashTags/<plugin>.txt, which wins. A `-Tag` entry removes a tag. Regex plugin names
in the masterlists are skipped. Tags set inside Wrye Bash's own settings are not readable here.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .util import ForgeError, ci_child, ci_path

HEADER_TAGS = re.compile(r"\{\{\s*BASH\s*:\s*([^}]*)\}\}", re.I)


def _loot_files(extra: list[Path] | None = None) -> list[Path]:
    out = list(extra or [])
    if os.environ.get("APPDATA"):
        v = Path(os.environ["APPDATA"]) / "Vortex" / "fallout4"
        out += [v / "masterlist" / "masterlist.yaml", v / "userlist.yaml"]
    if os.environ.get("LOCALAPPDATA"):
        lo = Path(os.environ["LOCALAPPDATA"]) / "LOOT" / "games" / "Fallout4"
        out += [lo / "masterlist.yaml", lo / "userlist.yaml"]
    return [p for p in out if p.is_file()]


def _apply(tags: dict, name: str, items) -> None:
    cur = tags.setdefault(name.lower(), set())
    for it in items or []:
        t = it.get("name") if isinstance(it, dict) else it
        if not isinstance(t, str):
            continue
        t = t.strip()
        if t.startswith("-"):
            cur.discard(t[1:].strip())
        elif t:
            cur.add(t)


def from_loot(files: list[Path]) -> list[tuple[str, list]]:
    """(plugin name, raw tag items) in file order, so a later `-Tag` can remove an earlier source's tag."""
    import yaml
    rows: list[tuple[str, list]] = []
    for f in files:
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        for row in doc.get("plugins") or []:
            name = row.get("name") if isinstance(row, dict) else None
            if not isinstance(name, str) or any(c in name for c in "\\[]()*+?^$|"):
                continue  # regex entries: not resolved here
            if row.get("tag"):
                rows.append((name, list(row["tag"])))
    return rows


def tags_for(game_root: Path, plugins: list[str], loot_files: list[Path] | None = None) -> dict[str, set[str]]:
    """plugin name (lower case) -> set of Bash tags, header first, then LOOT files in order."""
    from .plugin import read_header
    data = ci_child(game_root, "Data")
    out: dict[str, set[str]] = {}
    for n in plugins:
        f = ci_child(data, n) if data else None
        if not f:
            continue
        try:
            desc = read_header(f).get("description") or ""
        except (ForgeError, OSError):
            continue
        for m in HEADER_TAGS.finditer(desc):
            _apply(out, n, [x for x in re.split(r"[,;]", m.group(1))])
    # Precedence as Wrye Bash applies it (bosh ModInfo.reloadBashTags): description, then LOOT (Wrye Bash's bundled
    # taglist, masterlist, userlist), then Data/BashTags/<plugin>.txt, which wins over both.
    wrye = ci_path(game_root, "Mopy/taglists/Fallout4/taglist.yaml")
    loot = from_loot(([wrye] if wrye else []) + _loot_files(loot_files))
    want = {p.lower() for p in plugins}
    for name, items in loot:
        if name.lower() in want:
            _apply(out, name, items)
    btdir = ci_child(data, "BashTags") if data else None
    for n in plugins:
        f = ci_child(btdir, Path(n).stem + ".txt") if btdir else None
        if f:
            try:
                _apply(out, n, re.split(r"[,\n]", f.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass
    return {k: v for k, v in out.items() if v}
