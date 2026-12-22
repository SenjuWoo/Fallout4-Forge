r"""Packaged-app redirect guard (standard library only; also runs as a script from Install.ps1).

A shell started by a packaged (MSIX) desktop app can have its writes under %LOCALAPPDATA% silently redirected to
%LOCALAPPDATA%\Packages\<family>\LocalCache\Local. Inside that app both views merge, so an install looks complete;
every other process sees only the real folder. Measured on Windows 11: GetCurrentPackageFullName can report "no
package" (15700) in such a shell while the redirection is still active, so the API alone is not enough. The guard
uses three signals and any one of them stops the installer:

- packaged:            GetCurrentPackageFullName returns anything but APPMODEL_ERROR_NO_PACKAGE (15700);
- home_in_localcache:  the forge home resolves under %LOCALAPPDATA%\Packages\*\LocalCache;
- write_redirected:    a probe directory made under %LOCALAPPDATA% shows up under Packages\*\LocalCache\Local.

Script use: exit 0 and print nothing when clean; exit 2 with one line on stderr when redirected.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Callable

APPMODEL_NO_PACKAGE = 15700
MESSAGE = ("run this installer from a terminal the Claude desktop app did not start "
           "(this process writes %LOCALAPPDATA% into a packaged app's LocalCache)")


def package_rc() -> int | None:
    """GetCurrentPackageFullName's return code, or None off Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    n = ctypes.c_uint32(0)
    try:
        return int(ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None))
    except (AttributeError, OSError):
        return None


def _localcache_family(path: Path, local_appdata: Path) -> str | None:
    """Package family folder name when path sits under local_appdata\\Packages\\<family>\\LocalCache."""
    try:
        rel = Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(local_appdata)) / "Packages")
    except ValueError:
        return None
    parts = rel.parts
    if len(parts) >= 2 and parts[1].lower() == "localcache":
        return parts[0]
    return None


def probe(local_appdata: Path, mkdir: Callable[[Path], None] | None = None, root: Path | None = None,
          area: str = "Local", rel: str = "") -> str | None:
    """Make and remove a uniquely named folder in root (default local_appdata); return the package family whose
    LocalCache/<area>/<rel> received it, or None when the write stayed where it was asked to go. rel is root's
    path below %LOCALAPPDATA% (area Local) or %APPDATA% (area Roaming); the package folders live under
    %LOCALAPPDATA%."""
    packages = local_appdata / "Packages"
    root = root or local_appdata
    if not root.is_dir() or not packages.is_dir():
        return None
    name = f".f4forge-redirect-probe-{uuid.uuid4().hex[:12]}"
    target = root / name
    (mkdir or (lambda p: p.mkdir()))(target)
    hit = None
    try:
        for fam in packages.iterdir():
            mirror = fam / "LocalCache" / area / rel / name
            if mirror.is_dir():
                hit = fam.name
                # Remove the probe and any now-empty folders the redirected write created above it, up to
                # LocalCache/<area>; a folder that holds anything else stops the walk (rmdir fails).
                stop = fam / "LocalCache" / area
                d = mirror
                while d != stop and stop in d.parents:
                    try:
                        d.rmdir()
                    except OSError:
                        break
                    d = d.parent
                break
    finally:
        try:
            target.rmdir()
        except OSError:
            pass
    return hit


def evaluate(package_rc: int | None, home: Path, local_appdata: Path | None, probe_hit: str | None) -> list[dict]:
    """Pure decision core: the reasons this process must not write the forge home (empty list = clean)."""
    reasons = []
    if package_rc is not None and package_rc != APPMODEL_NO_PACKAGE:
        reasons.append({"kind": "packaged", "detail": f"GetCurrentPackageFullName returned {package_rc}"})
    fam = _localcache_family(home, local_appdata) if local_appdata else None
    if fam:
        reasons.append({"kind": "home_in_localcache", "detail": f"forge home is inside the LocalCache of {fam}"})
    if probe_hit and not fam:
        reasons.append({"kind": "write_redirected", "detail": f"a probe write under %LOCALAPPDATA% landed in {probe_hit}"})
    return reasons


def _default_home(local_appdata: Path | None) -> Path:
    env = os.environ.get("F4FORGE_HOME")
    if env:
        return Path(env)
    if local_appdata:
        return local_appdata / "Fallout4Forge"
    return Path.home() / ".cache" / "fallout4-forge"


def check(home: Path | None = None, run_probe: bool = True) -> dict:
    """Live check for this process. Off Windows (no LOCALAPPDATA) it is always clean."""
    lad = Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else None
    home = home or _default_home(lad)
    hit = None
    if run_probe and lad and _localcache_family(home, lad) is None:
        try:
            hit = probe(lad)
        except OSError:
            hit = None
    reasons = evaluate(package_rc(), home, lad, hit)
    return {"redirected": bool(reasons), "reasons": reasons, "home": str(home)}


def _appdata_roots() -> list[Path]:
    return [Path(os.environ[k]) for k in ("LOCALAPPDATA", "APPDATA") if os.environ.get(k)]


def _inside(path: Path, base: Path) -> bool:
    h, b = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(base))
    return h == b or h.startswith(b.rstrip("\\/") + os.sep)


def probe_home(home: Path, mkdir: Callable[[Path], None] | None = None) -> str | None:
    """Probe at the forge home itself: write next to its nearest existing folder and look for the mirror at the
    same relative path in a package LocalCache. Exact per path: %LOCALAPPDATA%\\Temp, for one, is not redirected
    even where a new top-level %LOCALAPPDATA% folder is (measured 2026-12-01)."""
    lad = Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else None
    if not lad:
        return None
    for key, area in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
        base = Path(os.environ[key]) if os.environ.get(key) else None
        if base and _inside(home, base):
            anchor = Path(os.path.abspath(home))
            while not anchor.is_dir() and _inside(anchor.parent, base) and anchor != anchor.parent:
                anchor = anchor.parent
            if not anchor.is_dir():
                return None
            rel = os.path.relpath(anchor, os.path.abspath(base))
            return probe(lad, mkdir=mkdir, root=anchor, area=area, rel="" if rel == "." else rel)
    return None


def home_check(home: Path) -> dict:
    """Live check for writes into this forge home (used by every forge-home writer)."""
    lad = Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else None
    fam = _localcache_family(home, lad) if lad else None
    try:
        hit = None if fam else probe_home(home)
    except OSError:
        hit = None
    reasons = evaluate(package_rc(), home, lad, hit)
    return {"redirected": bool(reasons), "reasons": reasons, "home": str(home)}


def home_affected(home: Path, roots: list[Path]) -> bool:
    """Only a forge home under %LOCALAPPDATA% or %APPDATA% can be redirected; anywhere else writes land as asked."""
    h = os.path.normcase(os.path.abspath(home))
    for r in roots:
        base = os.path.normcase(os.path.abspath(r))
        if h == base or h.startswith(base.rstrip("\\/") + os.sep):
            return True
    return False


_BLOCK: dict = {}


def home_write_block(home: Path) -> str | None:
    """The one-line reason this process must not write the forge home, or None. Probed once per process and home."""
    key = str(home)
    if key not in _BLOCK:
        _BLOCK[key] = None
        if home_affected(home, _appdata_roots()):
            res = home_check(home)
            if res["redirected"]:
                _BLOCK[key] = (f"this process writes %LOCALAPPDATA% into a packaged app's LocalCache, so forge-home "
                               f"state written here would be invisible to every other program "
                               f"[{'; '.join(r['detail'] for r in res['reasons'])}]")
    return _BLOCK[key]


def main() -> int:
    # Probe where the installer writes. A forge home that already exists can be outside the redirection even when a
    # new top-level %LOCALAPPDATA% folder is not, so an update from an agent's shell works; a first install stops.
    res = home_check(_default_home(Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else None))
    if res["redirected"]:
        print(f"{MESSAGE} [{'; '.join(r['detail'] for r in res['reasons'])}]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
