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


def probe(local_appdata: Path, mkdir: Callable[[Path], None] | None = None) -> str | None:
    """Make and remove a uniquely named folder under local_appdata; return the package family whose LocalCache
    received it, or None when the write stayed where it was asked to go."""
    packages = local_appdata / "Packages"
    if not local_appdata.is_dir() or not packages.is_dir():
        return None
    name = f".f4forge-redirect-probe-{uuid.uuid4().hex[:12]}"
    target = local_appdata / name
    (mkdir or (lambda p: p.mkdir()))(target)
    hit = None
    try:
        for fam in packages.iterdir():
            mirror = fam / "LocalCache" / "Local" / name
            if mirror.is_dir():
                hit = fam.name
                try:
                    mirror.rmdir()
                except OSError:
                    pass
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


def main() -> int:
    res = check()
    if res["redirected"]:
        print(f"{MESSAGE} [{'; '.join(r['detail'] for r in res['reasons'])}]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
