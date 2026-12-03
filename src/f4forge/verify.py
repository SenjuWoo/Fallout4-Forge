"""One command that runs every check and ends with a `failures` list (check, file, one-line cause).

`f4forge verify --quick` is the iteration gate (a few seconds, no game needed beyond doctor): doctor sections,
knowledge payload and topic rules, version mirrors and the tool lock (in a checkout), the records worker's
freshness, and the offline self-test. Plain `f4forge verify` adds the slow and installed-truth checks: the offline
test suite (in a checkout), a records worker call against Fallout4.esm, a Papyrus compile with each available
compiler, a sample of installed BA2 archives, the index age against the load order, and a byte-for-byte repeat of
the source archive (in a git checkout). A check that cannot run here is listed under `skipped` with its reason;
it is never counted as passed.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from . import __version__
from .util import ForgeError, run

REPO_ROOT = Path(__file__).resolve().parents[2]
MIRRORS = ("CHANGELOG.md", "STATE.md", "skills/fallout4-forge/SKILL.md", "uabs-companion.json", "pyproject.toml")
FULL_ONLY = ("test suite", "worker: find in Fallout4.esm", "papyrus compile", "installed archives", "index age",
             "source archive repeat")


class Skip(Exception):
    """Raised by a check that cannot run on this machine; the reason is reported, not counted as a pass."""


def is_checkout(root: Path = REPO_ROOT) -> bool:
    return (root / "pyproject.toml").is_file() and (root / "tests" / "run_tests.py").is_file()


def version_mirror_problems(root: Path = REPO_ROOT) -> list[dict]:
    """`src/f4forge/__init__.py` owns the version; every mirror must repeat it."""
    def text(rel):
        return (root / rel).read_text(encoding="utf-8")

    v = re.search(r'__version__\s*=\s*"([^"]+)"', text("src/f4forge/__init__.py")).group(1)
    found = {
        "CHANGELOG.md": (re.search(r"^## (\S+)", text("CHANGELOG.md"), re.M) or [None, None])[1],
        "STATE.md": (re.search(r"^- Version:\s*(\d+\.\d+\.\d+)", text("STATE.md"), re.M) or [None, None])[1],
        "skills/fallout4-forge/SKILL.md": (re.search(r"^Version:\s*(\S+)", text("skills/fallout4-forge/SKILL.md"), re.M)
                                           or [None, None])[1],
        "uabs-companion.json": json.loads(text("uabs-companion.json")).get("version"),
    }
    out = [{"file": name, "cause": f"version {got!r}, expected {v}"} for name, got in found.items() if got != v]
    if "f4forge.__version__" not in text("pyproject.toml"):
        out.append({"file": "pyproject.toml", "cause": "version not read from f4forge.__version__"})
    return out


def _doctor(game: str | None) -> list[tuple]:
    from . import doctor
    report, _ = doctor.run(game)
    rows = []
    for name in doctor.SECTIONS:
        sec = report[name]
        probs = [f"{p['problem']} (fix: {p['fix']})" for p in sec["problems"]]
        status = "fail" if sec["status"] == "fail" else ("degraded" if sec["status"] == "degraded" else "pass")
        rows.append((f"doctor: {name}", status, sec.get("root") or sec.get("path") or sec.get("tools_root") or "", probs))
    if report["home"]["redirect"]["redirected"]:
        rows.append(("doctor: home", "fail", report["home"]["path"],
                     ["forge-home writes are redirected into a packaged app's cache (fix: " + report["home"]["redirect"]["fix"] + ")"]))
    return rows


def run_all(quick: bool = False, game: str | None = None) -> dict:
    t0 = time.time()
    checks, failures, skipped, degraded = [], [], [], []

    def record(name, status, seconds, file="", causes=(), detail=None):
        row = {"check": name, "status": status, "s": round(seconds, 2)}
        if detail is not None:
            row["detail"] = detail
        checks.append(row)
        for c in causes:
            entry = {"check": name, "file": str(file), "cause": " ".join(str(c).split())[:300]}
            if status == "fail":
                failures.append(entry)
            elif status == "degraded":
                degraded.append(entry)

    def check(name, fn, file=""):
        """fn returns a detail, a list of {"file", "cause"} failures, or ("degraded", list); Skip means it cannot
        run here."""
        t = time.time()
        try:
            r = fn()
        except Skip as e:
            checks.append({"check": name, "status": "skip", "s": round(time.time() - t, 2)})
            skipped.append({"check": name, "why": str(e)})
            return
        except ForgeError as e:
            record(name, "fail", time.time() - t, file, [f"{e} (fix: {e.fix})"])
            return
        except Exception as e:  # a crashing check is a failure with its cause, never a crash of verify
            record(name, "fail", time.time() - t, file, [f"{type(e).__name__}: {e}"])
            return
        status, sink = "fail", failures
        if isinstance(r, tuple) and r and r[0] == "degraded":  # installed state that needs a refresh, not a defect
            status, sink, r = "degraded", degraded, r[1]
        if isinstance(r, list) and r and all(isinstance(x, dict) and "cause" in x for x in r):
            row = {"check": name, "status": status, "s": round(time.time() - t, 2)}
            checks.append(row)
            sink.extend({"check": name, "file": str(x.get("file", file)), "cause": " ".join(str(x["cause"]).split())[:300]}
                            for x in r)
            return
        record(name, "pass", time.time() - t, detail=r if r not in ([], None) else None)

    t = time.time()
    try:
        for name, status, file, probs in _doctor(game):
            record(name, status, 0, file, probs)
    except Exception as e:
        record("doctor", "fail", time.time() - t, "", [f"{type(e).__name__}: {e}"])
    checks[0]["s"] = round(time.time() - t, 2)

    from . import knowledge
    check("knowledge: data files", lambda: [{"file": "src/f4forge/knowledge/" + p.split(":")[0].split(" ")[0], "cause": p}
                                            for p in knowledge.payload_problems()])
    check("knowledge: topic rules", knowledge.topic_problems)
    checkout = is_checkout()
    if checkout:
        check("version mirrors", version_mirror_problems)

        def lock():
            from . import tools as T
            return [{"file": "tools.lock.json", "cause": p} for p in T.lock_problems()]
        check("tool lock", lock)
    else:
        for n in ("version mirrors", "tool lock"):
            skipped.append({"check": n, "why": "not a source checkout"})

    def selftest():
        from .selftest import run as st
        r = st()
        return [{"file": "", "cause": f"{c['check']}: {c.get('error')}"} for c in r["checks"] if not c["ok"]] or \
            {"checks": len(r["checks"])}
    check("selftest", selftest)

    if quick:
        skipped += [{"check": n, "why": "skipped by --quick"} for n in FULL_ONLY]
    else:
        _full(check, game, checkout)

    return {"ok": not failures, "version": __version__, "mode": "quick" if quick else "full",
            "counts": {**{s: sum(1 for c in checks if c["status"] == s) for s in ("pass", "degraded", "fail")},
                       "skip": len(skipped)},
            "failures": failures, "degraded": degraded, "skipped": skipped, "checks": checks,
            "seconds": round(time.time() - t0, 1)}


def _full(check, game: str | None, checkout: bool) -> None:
    from .cli import _game_or_none
    game_root = _game_or_none(game)

    def suite():
        if not checkout:
            raise Skip("not a source checkout")
        r = run([sys.executable, str(REPO_ROOT / "tests" / "run_tests.py")], timeout=3600, cwd=REPO_ROOT)
        text = (r.get("stderr") or "") + (r.get("stdout") or "")
        bad = [{"file": "tests/test_f4forge.py", "cause": f"{m.group(1)} {m.group(2)}"}
               for m in re.finditer(r"^(FAIL|ERROR): (\S+ \(\S+\))", text, re.M)]
        if not r["ok"] and not bad:
            bad = [{"file": "tests/run_tests.py", "cause": (r.get("error") or text[-300:] or "the suite failed")}]
        m = re.search(r"Ran (\d+) tests? in ([\d.]+)s", text)
        return bad or {"tests": int(m.group(1)) if m else None, "skipped": int((re.search(r"skipped=(\d+)", text) or [0, 0])[1])}
    check("test suite", suite)

    def worker():
        from . import records as R
        if not game_root:
            raise Skip("no game found")
        if not R.status()["built"]:
            raise Skip("records worker not built (f4forge worker build)")
        r = R.call({"verb": "find", **R.base_request(game_root, ["Fallout4.esm"]), "edid": "10mm", "type": "WEAP",
                    "exact": False, "limit": 1, "name": None, "plugin": None})
        if not r.get("count"):
            return [{"file": str(R.worker_exe()), "cause": "find --type WEAP --edid 10mm returned nothing from Fallout4.esm"}]
        return {"found": r["results"][0].get("formkey") if r.get("results") else None}
    check("worker: find in Fallout4.esm", worker)

    def compile_smoke():
        from . import papyrus as PY
        if not PY.load_manifest():
            raise Skip("no Papyrus source cache (f4forge papyrus sources build)")
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-verify-"))
        try:
            src = tmp / "F4ForgeVerifyQuest.psc"
            src.write_text("ScriptName F4ForgeVerifyQuest extends Quest\n\nEvent OnInit()\n\tDebug.Trace(\"verify\")\nEndEvent\n",
                           encoding="utf-8", newline="\r\n")
            bad, ran = [], []
            for compiler in PY.available_compilers(game_root):
                r = PY.compile_scripts([src], tmp / compiler, compiler, PY.import_dirs(None), game_root)
                ran.append(compiler)
                if not r["ok"]:
                    d = (r.get("diagnostics") or [{}])[0]
                    bad.append({"file": compiler, "cause": d.get("message") or r.get("error") or "compile failed"})
            if not ran:
                raise Skip("no Papyrus compiler available")
            return bad or {"compilers": ran}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    check("papyrus compile", compile_smoke)

    def archives():
        from . import ba2
        from .util import ci_child
        if not game_root:
            raise Skip("no game found")
        files = sorted(ci_child(game_root, "Data").glob("*.ba2"))
        # the first archive of each (version, type) pair: every reader path, a fraction of the time
        seen, bad = {}, []
        for p in files:
            try:
                h = ba2.read_header(p)
            except ForgeError as e:
                bad.append({"file": p.name, "cause": str(e)})
                continue
            seen.setdefault((h["version"], h["type"]), p)
        for p in seen.values():
            r = ba2.verify(p, "middle")
            if not r["ok"]:
                bad.append({"file": p.name, "cause": r.get("error") or "verify failed"})
        return bad or {"headers": len(files), "inflated": len(seen)}
    check("installed archives", archives)

    def index_age():
        from . import index
        if not game_root:
            raise Skip("no game found")
        st = index.freshness(game_root)
        if st is None:
            raise Skip("no index built (f4forge index)")
        return ("degraded", [{"file": str(index.index_dir()), "cause": c} for c in st["stale"]]) if st["stale"] else st["meta"]
    check("index age", index_age)

    def archive_repeat():
        if not (checkout and (REPO_ROOT / ".git").exists() and shutil.which("git")):
            raise Skip("not a git checkout")
        import hashlib
        import subprocess
        hs = []
        for _ in range(2):
            cp = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", "--format=zip", "--prefix=Fallout4-Forge/", "HEAD"],
                                capture_output=True, timeout=600)
            if cp.returncode:
                return [{"file": ".git", "cause": cp.stderr.decode("utf-8", "replace")[-200:]}]
            hs.append(hashlib.sha256(cp.stdout).hexdigest())
        if hs[0] != hs[1]:
            return [{"file": ".git", "cause": "git archive of HEAD gave different bytes twice"}]
        return {"sha256": hs[0], "bytes": len(cp.stdout)}
    check("source archive repeat", archive_repeat)
