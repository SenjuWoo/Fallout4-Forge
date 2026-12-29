"""Offline suite. Synthetic fixtures only: no game file and nothing extracted from one."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from f4forge import __version__  # noqa: E402
from f4forge import cli, game, home, knowledge, pe, plugin  # noqa: E402

GAME_NAME = "Fallout 4 (test) !"


# --- synthetic builders ---------------------------------------------------------------

def make_pe(version: str) -> bytes:
    """Minimal PE32+ with one .rsrc section holding RT_VERSION / VS_FIXEDFILEINFO."""
    a, b, c, d = (int(x) for x in version.split("."))
    ms, ls = (a << 16) | b, (c << 16) | d
    vi = b"\0" * 40 + b"\xbd\x04\xef\xfe" + struct.pack("<IIIIII", 0x10000, ms, ls, ms, ls, 0x3F) + b"\0" * 24
    rsrc = bytearray()
    rsrc += struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack("<II", 16, 0x80000000 | 0x18)
    rsrc += struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack("<II", 1, 0x80000000 | 0x30)
    rsrc += struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack("<II", 0x409, 0x48)
    rsrc += struct.pack("<IIII", 0x1000 + 0x58, len(vi), 0, 0)
    rsrc += vi
    raw = bytes(rsrc) + b"\0" * (-len(rsrc) % 0x200)
    dos = bytearray(64)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x22)
    opt = bytearray(240)
    struct.pack_into("<H", opt, 0, 0x20B)
    struct.pack_into("<I", opt, 108, 16)
    struct.pack_into("<II", opt, 112 + 16, 0x1000, len(rsrc))
    sec = struct.pack("<8sIIIIIIHHI", b".rsrc", len(rsrc), 0x1000, len(raw), 0x200, 0, 0, 0, 0, 0x40000040)
    head = bytes(dos) + b"PE\0\0" + coff + bytes(opt) + sec
    return head + b"\0" * (0x200 - len(head)) + raw


def make_plugin(hedr: float = 1.0, form_version: int = 131, records: int = 10, flags: int = 0,
                masters: tuple[str, ...] = ()) -> bytes:
    body = b"HEDR" + struct.pack("<H", 12) + struct.pack("<fiI", hedr, records, 0x800)
    for m in masters:
        name = m.encode("cp1252") + b"\0"
        body += b"MAST" + struct.pack("<H", len(name)) + name + b"DATA" + struct.pack("<H", 8) + b"\0" * 8
    return b"TES4" + struct.pack("<IIIIHH", len(body), flags, 0, 0, form_version, 0) + body


def make_ba2_header(version: int, kind: bytes, count: int) -> bytes:
    return struct.pack("<4sI4sIQ", b"BTDX", version, kind, count, 24)


def write(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def make_game(root: Path, runtime: str = "1.11.240.0", ck: bool = True) -> Path:
    write(root / "Fallout4.exe", make_pe(runtime))
    write(root / "f4se_loader.exe", make_pe("0.0.7.9"))
    write(root / "f4se_1_11_240.dll", make_pe("0.0.7.9"))
    write(root / "src" / "f4se-0.7.9.tar.gz", b"\x1f\x8b")
    d = root / "Data"
    write(d / "Fallout4.esm", make_plugin(1.0, 131, 100, plugin.FLAG_ESM))
    write(d / "DLCCoast.esm", make_plugin(0.95, 131, 50, plugin.FLAG_ESM, ("Fallout4.esm",)))
    write(d / "ccTest-Thing.esl", make_plugin(1.0, 131, 3, plugin.FLAG_ESM | plugin.FLAG_ESL, ("Fallout4.esm",)))
    write(d / "MyMod.esp", make_plugin(1.0, 131, 2, 0, ("Fallout4.esm",)))
    write(d / "F4SE" / "Plugins" / "version-1-11-240-0.bin", b"\0")
    write(d / "F4SE" / "Plugins" / "version-1-10-163-0.bin", b"\0")
    write(d / "F4SE" / "Plugins" / "mcm.dll", make_pe("1.0.0.0"))
    write(d / "Test - Main.ba2", make_ba2_header(8, b"GNRL", 5))
    write(d / "Test - Textures.ba2", make_ba2_header(1, b"DX10", 2))
    write(root / "Fallout4.ccc", "ccTest-Thing.esl\n")
    if ck:
        write(root / "CreationKit.exe", make_pe("1.11.246.0"))
        write(root / "Papyrus Compiler" / "PapyrusCompiler.exe", make_pe("2.8.0.4"))
        write(root / "Tools" / "Archive2" / "Archive2.exe", make_pe("1.1.0.5"))
        write(root / "Tools" / "Audio" / "xwmaencode.exe", make_pe("9.28.1876.0"))
        write(root / "Tools" / "LipGen" / "LipGenerator" / "LipGenerator.exe", make_pe("1.0.0.1"))
        write(d / "Scripts" / "Source" / "Base" / "Base.zip", b"PK\5\6" + b"\0" * 18)
    return root


def run_cli(*argv) -> tuple[int, dict]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(list(argv))
    return code, json.loads(buf.getvalue())


class Base(unittest.TestCase):
    # Every variable a test may set is restored in tearDown. The two real-path variables (REAL_PATHS) used to leak
    # out of PapyrusTests/AssetTests into every later test, which then scaffolded from the real tools folder.
    ENV = ("F4FORGE_HOME", "FALLOUT4_ROOT", "FALLOUT4_MYGAMES", "FALLOUT4_APPDATA", "F4FORGE_TOOLS_ROOT",
           "F4FORGE_WORKER_EXE")

    def setUp(self):
        self._env = {k: os.environ.get(k) for k in self.ENV}
        self.tmp = Path(tempfile.mkdtemp(prefix="f4forge-test-"))
        os.environ["F4FORGE_HOME"] = str(self.tmp / "home")
        os.environ["FALLOUT4_MYGAMES"] = str(self.tmp / "mygames")
        os.environ["FALLOUT4_APPDATA"] = str(self.tmp / "appdata")
        self.game = make_game(self.tmp / GAME_NAME)
        os.environ["FALLOUT4_ROOT"] = str(self.game)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)


# --- repository hygiene helpers (T03) ----------------------------------------------------

CRLF_SUFFIXES = (".bat", ".cmd", ".ps1")
BINARY_SUFFIXES = (".ba2", ".esm", ".esp", ".esl", ".pex", ".dds", ".nif", ".bgsm", ".bgem", ".fuz", ".xwm",
                   ".lip", ".wav", ".png", ".zip", ".7z", ".exe", ".dll", ".gz")


def repo_files(root: Path) -> list[Path]:
    if (root / ".git").exists() and shutil.which("git"):
        cp = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True, check=True)
        names = [n for n in cp.stdout.decode("utf-8").split("\0") if n]
        return [root / n for n in sorted(set(names)) if (root / n).is_file()]
    # No git (an extracted source zip): honour the simple .gitignore entries so generated folders such as
    # the worker's bin/ and obj/ (built by the installer) are not treated as source.
    skip_dirs = {".git", ".venv", "__pycache__", "build", "dist", "bin", "obj", ".f4forge"}
    skip_files = {"LOCAL.md", "FIELD-REPORTS.md"}
    gi = root / ".gitignore"
    if gi.is_file():
        for ln in gi.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#") and "*" not in ln:
                (skip_dirs if ln.endswith("/") else skip_files).add(ln.rstrip("/"))
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.endswith(".egg-info")]
        out += [Path(dirpath) / f for f in filenames if f not in skip_files and not f.endswith((".pyc", ".log"))]
    return sorted(out)


def line_ending_problems(files: list[Path]) -> list[str]:
    problems = []
    for p in files:
        if p.suffix.lower() in BINARY_SUFFIXES:
            continue
        data = p.read_bytes()
        if b"\0" in data:
            continue
        if p.suffix.lower() in CRLF_SUFFIXES:
            if data.count(b"\n") != data.count(b"\r\n"):
                problems.append(f"{p.name}: must be CRLF")
        elif b"\r\n" in data:
            problems.append(f"{p.name}: must be LF")
    return problems


def version_problems(root: Path) -> list[str]:
    from f4forge import verify
    return [f"{p['file']}: {p['cause']}" for p in verify.version_mirror_problems(root)]


MIRROR_FILES = ("src/f4forge/__init__.py", "CHANGELOG.md", "STATE.md", "skills/fallout4-forge/SKILL.md",
                "uabs-companion.json", "pyproject.toml")


# --- T02: CLI contract --------------------------------------------------------------------

class CliContractTests(Base):
    def test_version_constant(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_json_compact_and_pretty(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["facts"]), 0)
        self.assertEqual(buf.getvalue().count("\n"), 1)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["facts", "--pretty"]), 0)
        self.assertGreater(buf.getvalue().count("\n"), 3)
        json.loads(buf.getvalue())
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["--pretty", "facts"])
        self.assertGreater(buf.getvalue().count("\n"), 3)

    def test_named_failure_and_usage_error_are_json_exit_2(self):
        code, out = run_cli("facts", "no-such-fact-zzz")
        self.assertEqual(code, 2)
        self.assertIn("fix", out)
        code, out = run_cli("no-such-command")
        self.assertEqual(code, 2)
        self.assertTrue(out["error"].startswith("usage:"))

    def test_bug_is_exit_3(self):
        orig = knowledge.facts
        knowledge.facts = lambda q=None: 1 / 0
        try:
            code, out = run_cli("facts")
        finally:
            knowledge.facts = orig
        self.assertEqual(code, 3)
        self.assertIn("internal error", out["error"])

    def test_missing_user_file_is_a_named_failure(self):
        for argv in (("papyrus", "pex", "nope.pex"), ("material", "show", "nope.bgsm"), ("nif", "info", "nope.nif")):
            code, out = run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("not found", out["error"])
            self.assertIn("current folder", out["fix"])

    def test_usage_error_suggests_and_shows_usage(self):
        code, out = run_cli("recrods", "find")
        self.assertEqual(code, 2)
        self.assertIn("did you mean 'records'", out["fix"])
        code, out = run_cli("ba2", "lst", "x")
        self.assertIn("did you mean 'list'", out["fix"])
        self.assertIn("f4forge ba2", out["fix"])

    def test_failure_is_logged_with_its_message_and_log_rolls_over(self):
        run_cli("facts", "no-such-fact-anywhere")
        log = Path(os.environ["F4FORGE_HOME"]) / "logs" / "f4forge.log"
        line = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(line["exit"], 2)
        self.assertIn("no fact matching", line["error"])
        log.write_bytes(b"x" * (cli.LOG_MAX_BYTES + 1))
        run_cli("facts")
        self.assertTrue((log.parent / "f4forge.log.1").is_file())
        self.assertEqual(len(log.read_text(encoding="utf-8").splitlines()), 1)

    def test_verify_quick_ends_with_a_failures_list(self):
        code, out = run_cli("verify", "--quick")
        self.assertEqual(code, 0, out["failures"])
        self.assertEqual(out["failures"], [])
        self.assertIn("test suite", [x["check"] for x in out["skipped"]])
        from f4forge import knowledge as K
        orig = K.topic_problems
        K.topic_problems = lambda: [{"file": "src/f4forge/knowledge/x.md", "cause": "planted"}]
        try:
            code, out = run_cli("verify", "--quick")
        finally:
            K.topic_problems = orig
        self.assertEqual(code, 1)
        self.assertEqual(out["failures"], [{"check": "knowledge: topic rules", "file": "src/f4forge/knowledge/x.md", "cause": "planted"}])

    def test_invocation_log_and_home(self):
        run_cli("facts")
        log = Path(os.environ["F4FORGE_HOME"]) / "logs" / "f4forge.log"
        line = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(line["argv"], ["facts"])
        self.assertEqual(line["exit"], 0)

    def test_home_resolution(self):
        self.assertEqual(home.home_dir(), Path(os.environ["F4FORGE_HOME"]))
        os.environ.pop("F4FORGE_HOME")
        try:
            h = home.home_dir()
            self.assertTrue(h.name in ("Fallout4Forge", "fallout4-forge"))
        finally:
            os.environ["F4FORGE_HOME"] = str(self.tmp / "home")

    def test_config_set_unset(self):
        code, out = run_cli("config", "--set", f"workspace_root={self.tmp / 'ws'}", "--set", "tools_root=" + str(self.tmp))
        self.assertEqual(code, 0)
        self.assertEqual(out["values"]["workspace_root"], str(self.tmp / "ws"))
        code, out = run_cli("config", "--unset", "workspace_root")
        self.assertIsNone(out["values"]["workspace_root"])
        code, out = run_cli("config", "--set", "bogus=1")
        self.assertEqual(code, 2)


# --- T03: mirrors, line endings, awkward launcher path ----------------------------------------

class MirrorTests(unittest.TestCase):
    def test_version_mirrors_in_tree(self):
        self.assertEqual(version_problems(ROOT), [])

    def test_version_mirror_mismatch_is_caught(self):
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-mirror-"))
        try:
            for rel in MIRROR_FILES:
                write(tmp / rel, (ROOT / rel).read_bytes())
            self.assertEqual(version_problems(tmp), [])
            for rel in MIRROR_FILES[1:5]:
                p = tmp / rel
                good = p.read_bytes()
                p.write_bytes(good.replace(__version__.encode(), b"9.9.9"))
                self.assertTrue(any(rel in x for x in version_problems(tmp)), rel)
                p.write_bytes(good)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_line_endings_in_tree(self):
        self.assertEqual(line_ending_problems(repo_files(ROOT)), [])

    def test_wrong_line_ending_is_caught(self):
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-eol-"))
        try:
            good_cmd = write(tmp / "x.cmd", b"@echo off\r\nexit /b 0\r\n")
            good_py = write(tmp / "x.py", b"a = 1\nb = 2\n")
            self.assertEqual(line_ending_problems([good_cmd, good_py]), [])
            bad_cmd = write(tmp / "y.cmd", b"@echo off\nexit /b 0\r\n")
            bad_md = write(tmp / "y.md", b"# t\r\nline\r\n")
            self.assertEqual(len(line_ending_problems([bad_cmd, bad_md])), 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(os.name == "nt", "the .cmd launcher runs on Windows")
    def test_launcher_from_awkward_folder(self):
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-launch-"))
        try:
            dest = tmp / "a !b (c)"
            dest.mkdir()
            shutil.copy2(ROOT / "f4forge.cmd", dest / "f4forge.cmd")
            shutil.copytree(ROOT / "src", dest / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
            env = dict(os.environ, F4FORGE_HOME=str(tmp / "home"))
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
            cmd = str(dest / "f4forge.cmd")
            r = subprocess.run([cmd, "--version"], capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(__version__, r.stdout)
            r = subprocess.run([cmd, "facts", "ba2"], capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)["facts"])
            r = subprocess.run([cmd, "facts", "no-such-fact-zzz"], capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 2, "exit code must survive the launcher")
            # The launcher runs Python isolated: a package of the same name in the caller's folder never shadows it.
            shadow = tmp / "caller"
            write(shadow / "f4forge" / "__init__.py", "raise SystemExit(99)\n")
            write(shadow / "f4forge" / "__main__.py", "raise SystemExit(99)\n")
            r = subprocess.run([cmd, "--version"], capture_output=True, text=True, env=env, timeout=120, cwd=shadow)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(__version__, r.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# --- T04: game discovery -------------------------------------------------------------------------

class GameTests(Base):
    def test_pe_version_reader(self):
        p = write(self.tmp / "x.exe", make_pe("1.2.3.4"))
        self.assertEqual(pe.file_version(p), "1.2.3.4")
        self.assertIsNone(pe.file_version(write(self.tmp / "y.exe", b"MZ" + b"\0" * 100)))
        self.assertIsNone(pe.file_version(write(self.tmp / "z.txt", b"hello")))

    def test_report_on_synthetic_tree(self):
        code, r = run_cli("game")
        self.assertEqual(code, 0)
        self.assertEqual(r["found_by"], "FALLOUT4_ROOT")
        self.assertEqual(r["runtime"]["version"], "1.11.240.0")
        self.assertEqual(r["runtime"]["generation"]["id"], "anniversary")
        self.assertEqual(r["f4se"]["version"], "0.7.9")
        self.assertTrue(r["f4se"]["matches_runtime"])
        self.assertEqual(r["f4se"]["source_tarball"]["version"], "0.7.9")
        self.assertTrue(r["address_library"]["for_runtime"])
        ck = r["creation_kit"]
        self.assertEqual(ck["version"], "1.11.246.0")
        self.assertEqual(ck["tier"], "creation-kit")
        for t in ("papyrus_compiler", "archive2", "lipgenerator", "xwmaencode"):
            self.assertTrue(ck["tools"][t]["found"], t)
        self.assertTrue(ck["official_source_zips"]["Base"])
        masters = {m["plugin"]: m for m in r["official_masters"]}
        self.assertEqual(masters["Fallout4.esm"]["hedr_version"], 1.0)
        self.assertEqual(masters["Fallout4.esm"]["form_version"], 131)
        self.assertEqual(masters["DLCCoast.esm"]["hedr_version"], 0.95)
        self.assertFalse(masters["DLCRobot.esm"]["present"])
        self.assertEqual(r["creation_club"]["listed_and_installed"], 1)
        self.assertEqual(r["data_counts"], {"ba2": 2, "esm": 2, "esp": 1, "esl": 1})
        fws = {f["id"]: f["installed"] for f in r["frameworks"]}
        self.assertTrue(fws["f4se"] and fws["mcm"] and fws["address-library"])
        self.assertFalse(fws["robco-patcher"])
        self.assertFalse(r["my_games"]["found"])

    def test_runtime_mismatch_and_no_creation_kit(self):
        g = make_game(self.tmp / "Other Game", runtime="1.10.984.0", ck=False)
        code, r = run_cli("game", "--game", str(g))
        self.assertEqual(r["runtime"]["generation"]["id"], "next-gen")
        self.assertFalse(r["f4se"]["matches_runtime"])
        self.assertFalse(r["address_library"]["for_runtime"])
        self.assertEqual(r["creation_kit"]["tier"], "no-creation-kit")
        self.assertIn("papyrus_compiler", r["creation_kit"]["missing_for_tier"])

    def test_censuses(self):
        code, r = run_cli("game", "--archives", "--plugins")
        self.assertEqual(r["archives"]["by_version_type"], {"v1 DX10": 1, "v8 GNRL": 1})
        self.assertEqual(r["archives"]["errors"], [])
        rows = json.loads(Path(r["archives"]["full_list"]).read_text(encoding="utf-8"))
        self.assertEqual({x["file"]: x["files"] for x in rows}, {"Test - Main.ba2": 5, "Test - Textures.ba2": 2})
        self.assertEqual(r["plugins"]["by_extension_and_hedr"], {"esl 1.0": 1, "esm 0.95": 1, "esm 1.0": 1, "esp 1.0": 1})
        self.assertEqual(r["plugins"]["flags"]["esl_flag"], 1)

    def test_explicit_setting_never_falls_through(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        os.environ["FALLOUT4_ROOT"] = str(empty)
        code, out = run_cli("game")
        self.assertEqual(code, 2)
        self.assertIn("FALLOUT4_ROOT", out["error"])

    def test_config_game_root(self):
        os.environ.pop("FALLOUT4_ROOT")
        home.set_config({"game_root": str(self.game)})
        root, source = game.find_game()
        self.assertEqual(source, "config game_root")
        self.assertEqual(root, self.game)

    def test_steam_library_discovery(self):
        steam = self.tmp / "Steam"
        lib = self.tmp / "Library (2) !"
        vdf = '"libraryfolders"\n{\n  "0"\n  {\n    "path"  "%s"\n  }\n}\n' % str(lib).replace("\\", "\\\\")
        write(steam / "steamapps" / "libraryfolders.vdf", vdf)
        write(lib / "steamapps" / "appmanifest_377160.acf",
              '"AppState"\n{\n  "appid" "377160"\n  "installdir" "%s"\n  "buildid" "42"\n}\n' % GAME_NAME)
        target = make_game(lib / "steamapps" / "common" / GAME_NAME)
        cands = game.steam_candidates([steam])
        self.assertIn(target, [c[0] for c in cands])
        self.assertTrue(cands[0][1].startswith("steam:"))
        self.assertEqual(game.steam_app(lib, "377160")["buildid"], "42")

    def test_vdf_parser(self):
        doc = game.parse_vdf('"a" { "b" "1" "c" { "d" "x\\\\y" } }')
        self.assertEqual(doc, {"a": {"b": "1", "c": {"d": "x\\y"}}})

    def test_plugin_header(self):
        p = write(self.tmp / "t.esp", make_plugin(0.95, 131, 7, plugin.FLAG_ESL, ("Fallout4.esm", "DLCCoast.esm")))
        h = plugin.read_header(p)
        self.assertEqual((h["hedr_version"], h["records"], h["esl"], h["esm"]), (0.95, 7, True, False))
        self.assertEqual(h["masters"], ["Fallout4.esm", "DLCCoast.esm"])


# --- T05: doctor ----------------------------------------------------------------------------------

class DoctorTests(Base):
    def test_sections_and_exit(self):
        code, r = run_cli("doctor")
        for s in ("toolchain", "game", "payload", "tools", "worker"):
            self.assertIn(r[s]["status"], ("ok", "degraded", "fail"), s)
        self.assertEqual(r["toolchain"]["status"], "ok")
        self.assertEqual(r["payload"]["status"], "ok", r["payload"]["problems"])
        self.assertEqual(r["game"]["status"], "ok", r["game"]["problems"])
        self.assertEqual(code, 0)
        self.assertTrue(r["ok"])
        for s in ("tools", "worker"):
            for p in r[s]["problems"]:
                self.assertTrue(p["fix"], s)

    def test_missing_game_is_a_named_warning_not_a_red_forge(self):
        # Fleet rule: doctor separates forge health from what the PC has; a missing game is a warning with a fix.
        empty = self.tmp / "empty"
        empty.mkdir()
        os.environ["FALLOUT4_ROOT"] = str(empty)
        code, r = run_cli("doctor")
        self.assertEqual(code, 0, r)
        self.assertEqual(r["game"]["status"], "degraded")
        self.assertFalse(r["game"]["found"])
        self.assertEqual(r["toolchain"]["status"], "ok")
        self.assertEqual(r["failed_required"], [])
        self.assertTrue(r["game"]["problems"][0]["fix"])

    def test_install_section_reports_skill_drift_by_content_and_stale_paths(self):
        from f4forge import doctor
        saved = {k: os.environ.get(k) for k in ("USERPROFILE", "LOCALAPPDATA")}
        try:
            os.environ["USERPROFILE"], os.environ["LOCALAPPDATA"] = str(self.tmp / "prof"), str(self.tmp / "lad")
            src = ROOT / "skills" / doctor.SKILL
            same = self.tmp / "prof" / ".claude" / "skills" / doctor.SKILL
            shutil.copytree(src, same)
            drift = self.tmp / "prof" / ".grok" / "skills" / doctor.SKILL
            shutil.copytree(src, drift)
            skill_md = drift / "SKILL.md"
            # Same version stamp, different content: drift is found by hash, never by the stamp.
            skill_md.write_bytes(skill_md.read_bytes() + b"\nedited by hand\n")
            (self.tmp / "prof" / ".agents" / "skills").mkdir(parents=True)  # a provider without the copy
            sec = doctor.install({"tools_root": str(self.tmp / "gone"), "workspace_root": None})
            states = {Path(c["home"]).parent.name: c["skill"] for c in sec["skill_copies"]}
            self.assertEqual(states, {".claude": "match", ".grok": "drift", ".agents": "absent"}, sec)
            self.assertEqual(sec["status"], "degraded")
            self.assertEqual(sec["stale_config"], ["tools_root"])
            self.assertTrue(all(p["fix"] for p in sec["problems"]))
            shutil.rmtree(drift)
            shutil.copytree(src, drift)
            shutil.copytree(src, self.tmp / "prof" / ".agents" / "skills" / doctor.SKILL)
            self.assertEqual(doctor.install({})["status"], "ok")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_codex_copy_counts_only_without_the_shared_folder(self):
        # Codex reads ~/.agents/skills and ~/.codex/skills and lists a skill found in both twice.
        from f4forge import doctor
        prof, src = self.tmp / "prof", ROOT / "skills" / doctor.SKILL
        old, shared = prof / ".codex" / "skills", prof / ".agents" / "skills"

        def states():
            sec = doctor.install({})
            return sec["status"], {Path(c["home"]).parent.name: c["skill"] for c in sec["skill_copies"]}
        with mock.patch.dict(os.environ, {"USERPROFILE": str(prof), "LOCALAPPDATA": str(self.tmp / "lad")}):
            shutil.copytree(src, old / doctor.SKILL)
            self.assertEqual(states(), ("ok", {".codex": "match"}))
            shutil.copytree(src, shared / doctor.SKILL)
            self.assertEqual(states(), ("degraded", {".agents": "match", ".codex": "duplicate"}))
            write(old / doctor.SKILL / "SKILL.md", "---\nname: something-else\n---\n")  # not the forge's: left alone
            self.assertEqual(states(), ("ok", {".agents": "match"}))
            shutil.rmtree(old / doctor.SKILL)
            self.assertEqual(states(), ("ok", {".agents": "match"}))

    def test_skill_homes_match_the_installer(self):
        from f4forge import doctor
        text = (ROOT / "Install.ps1").read_text(encoding="utf-8")
        block = text[text.index("$skillHomes = @("):text.index("Where-Object { Test-Path $_ }")]
        found = [(m.group(1), m.group(2)) for m in re.finditer(r"\$env:(\w+) '([^']+)'", block)]
        want = [("LOCALAPPDATA", "hermes\\skills")] + [("USERPROFILE", d + "\\skills") for d in
                                                       (".claude", ".codex", ".agents", ".grok", ".kimi-code", ".kimi")]
        self.assertEqual(found, want)
        for shared in (False, True):
            prof = self.tmp / f"prof-{shared}"
            (prof / (".agents" if shared else ".claude") / "skills").mkdir(parents=True)
            with mock.patch.dict(os.environ, {"USERPROFILE": str(prof)}):
                self.assertEqual(len(doctor.skill_homes()), len(want) - shared)

    def test_optional_gaps_are_degraded(self):
        g = make_game(self.tmp / "NoCK", runtime="1.11.240.0", ck=False)
        code, r = run_cli("doctor", "--game", str(g))
        self.assertEqual(r["game"]["status"], "degraded")
        self.assertEqual(code, 0)

    def test_workspace_root_reported(self):
        ws = self.tmp / "ws"
        write(ws / "WORKSPACE.md", "# ws\n")
        home.set_config({"workspace_root": str(ws)})
        code, r = run_cli("doctor")
        self.assertEqual(r["home"]["workspace_root"], {"path": str(ws), "exists": True, "workspace_md": True})

    def test_worker_older_than_its_source_is_degraded(self):
        from f4forge import doctor, records
        exe = records.worker_exe()
        write(exe, "stub")
        write(exe.parent / "worker.receipt.json", json.dumps({"source_sha256": "built-from-older-source"}))
        w = doctor.worker()
        self.assertEqual(w["status"], "degraded")
        self.assertIn("older than its source", w["problems"][0]["problem"])
        self.assertEqual(w["problems"][0]["fix"][:20], "f4forge worker build"[:20] if w["dotnet"] else "install the .NET SDK")
        write(exe.parent / "worker.receipt.json", json.dumps({"source_sha256": records.source_hash()}))
        self.assertEqual(doctor.worker()["status"], "ok")


# --- T06: knowledge -------------------------------------------------------------------------------

class KnowledgeTests(unittest.TestCase):
    def test_payload_valid(self):
        self.assertEqual(knowledge.payload_problems(), [])

    def test_schema_rejects_missing_tier_or_source(self):
        good = {"id": "x", "claim": "c", "tier": "installed", "source": "s", "checked": "2026-11-15", "how": "h"}
        self.assertEqual(knowledge.validate_facts({"facts": [good]}), [])
        for drop in ("tier", "source"):
            bad = {k: v for k, v in good.items() if k != drop}
            errs = knowledge.validate_facts({"facts": [bad]})
            self.assertTrue(any(f"missing {drop}" in e for e in errs), drop)
        self.assertTrue(knowledge.validate_facts({"facts": [dict(good, tier="rumour")]}))
        self.assertTrue(knowledge.validate_facts({"facts": [dict(good, tier="primary")]}), "primary needs a URL")
        self.assertTrue(knowledge.validate_facts({"facts": [good, good]}), "duplicate id")

    def test_knowledge_lists_topics(self):
        code, out = run_cli("knowledge")
        self.assertEqual(code, 0)
        names = [t["topic"] for t in out["topics"]]
        for t in ("plugin-basics", "papyrus", "archives", "light-plugins", "lessons"):
            self.assertIn(t, names)
        declared = set(knowledge.load("routes.json")["topics"])
        for r in knowledge.load("routes.json")["routes"]:
            self.assertTrue(set(r["knowledge"]) <= declared, r["id"])

    def test_facts_ba2(self):
        code, out = run_cli("facts", "ba2")
        self.assertEqual(code, 0)
        ids = [f["id"] for f in out["facts"]]
        self.assertIn("ba2.versions.installed", ids)
        self.assertIn("ba2.header", ids)
        for f in out["facts"]:
            for k in knowledge.FACT_FIELDS:
                self.assertTrue(f[k], (f["id"], k))

    def test_installed_facts_name_a_command(self):
        for f in knowledge.load("facts.json")["facts"]:
            if f["tier"] == "installed":
                self.assertIn("f4forge ", f["how"], f["id"])


# --- T07: routing -----------------------------------------------------------------------------------

ROUTE_FIXTURES = [
    ("create a new misc item record with an EditorID in my esp", "plugin-record"),
    ("inject my new weapons into the leveled lists", "leveled-list-injection"),
    ("write a papyrus script that runs on an event", "papyrus-script"),
    ("add a quest with dialogue for a new companion", "quest-dialogue"),
    ("make an MCM settings menu for my mod", "mcm-menu"),
    ("patch vanilla records at runtime with RobCo Patcher", "robco-patch"),
    ("swap a base object everywhere with Base Object Swapper", "object-swap"),
    ("write an F4SE plugin DLL with CommonLibF4", "f4se-native"),
    ("retexture the 10mm pistol with a new dds texture", "texture"),
    ("edit a BGSM material file to change the shader", "material"),
    ("import a nif mesh into Blender and export it again", "mesh"),
    ("convert an outfit to CBBE with BodySlide sliders", "bodyslide-outfit"),
    ("save a LooksMenu face preset for my character", "looksmenu-preset"),
    ("add voiced lines with lip sync for an NPC", "audio-voice"),
    ("add a new settlement object to the workshop build menu", "workshop-settlement"),
    ("make a new weapon mod attachment for a receiver", "weapon-omod"),
    ("create a new armor piece using biped slot 54", "armor"),
    ("fix flickering buildings after editing cells, previs is broken", "previs"),
    ("change the HUD swf interface", "interface"),
    ("add a custom animation hkx", "animation"),
    ("change a game setting through an ini tweak file", "ini-tweak"),
    ("the game crashes on load, read the crash log", "crash-triage"),
    ("check which mods conflict with mine and overwrite records", "conflict-check"),
    ("package my mod as a FOMOD zip and publish on Nexus", "package-publish"),
    ("make a compatibility patch for an existing mod I have in vortex", "edit-existing-mod"),
    ("clean the dirty ITM records out of this plugin", "clean-plugin"),
]


class RoutingTests(Base):
    def test_every_route_has_a_fixture(self):
        ids = {r["id"] for r in knowledge.load("routes.json")["routes"]}
        self.assertEqual(ids, {e for _, e in ROUTE_FIXTURES})

    def test_fixtures_map_to_expected_route(self):
        for request, expected in ROUTE_FIXTURES:
            r = knowledge.plan(request)
            self.assertTrue(r["matched"], request)
            self.assertEqual(r["routes"][0]["id"], expected, f"{request!r} -> {[x['id'] for x in r['routes']]}")

    def test_a_request_with_several_parts_gets_every_route(self):
        for request, expected in (
                ("make a follower with a custom outfit and voice lines", {"quest-dialogue", "armor", "audio-voice"}),
                ("replace the 10mm pistol texture and package it for nexus", {"texture", "weapon-omod", "package-publish"}),
                ("give all raiders a keyword without a plugin", {"robco-patch", "plugin-record"}),
                ("make an F4SE plugin that hooks reload", {"f4se-native"})):
            routes = [r["id"] for r in knowledge.plan(request)["routes"]]
            self.assertEqual(set(routes), expected, request)
            if "package-publish" in routes:
                self.assertEqual(routes[-1], "package-publish", "packaging is the last step")

    def test_plan_output_shape(self):
        code, r = run_cli("plan", "write", "a", "papyrus", "script")
        self.assertEqual(code, 0)
        for k in ("routes", "commands", "knowledge", "tools", "avoid", "gaps", "creation_kit_tier"):
            self.assertIn(k, r)
        self.assertEqual(r["creation_kit_tier"], "creation-kit")
        self.assertTrue(all("available" in c for c in r["commands"]))
        code, r = run_cli("plan", "add", "a", "custom", "animation", "hkx")
        self.assertTrue(r["gaps"], "animation is a named gap in 0.1 (D15)")

    def test_unmatched_request(self):
        code, r = run_cli("plan", "qwerty", "zxcv")
        self.assertEqual(code, 0)
        self.assertFalse(r["matched"])

    def test_capabilities_equals_parser(self):
        code, out = run_cli("capabilities")
        self.assertEqual(code, 0)
        names = [c["command"] for c in out["commands"]]
        self.assertEqual(names, list(cli.subcommands(cli.parser())))
        self.assertEqual(len(names), len(set(names)))

    def test_capabilities_one_command(self):
        # The full listing is ~25 KB; an agent that needs one command's options asks for just that entry.
        code, out = run_cli("capabilities", "records")
        self.assertEqual(code, 0)
        self.assertEqual([c["command"] for c in out["commands"]], ["records"])
        self.assertTrue(out["commands"][0]["args"])
        code, out = run_cli("capabilities", "no-such-command-xyz")
        self.assertEqual(code, 2)
        self.assertIn("no-such-command-xyz", out["error"])

    def test_json_flag_accepted_everywhere(self):
        # Output is always JSON; agents pass --json to every forge, so it is accepted and dropped anywhere.
        for argv in (("capabilities", "--json"), ("--json", "capabilities"),
                     ("plan", "make a new weapon mod", "--json")):
            code, out = run_cli(*argv)
            self.assertEqual(code, 0, (argv, out))
        self.assertEqual(cli._without_json_flag(["--json", "doctor", "--json"]), ["doctor"])
        # After --, --json is a positional value (a mod literally named that), not a flag.
        self.assertEqual(cli._without_json_flag(["plan", "--", "--json"]), ["plan", "--", "--json"])

    def test_route_commands_exist(self):
        cmds = set(cli.subcommands(cli.parser()))
        for r in knowledge.load("routes.json")["routes"]:
            for c in r["commands"]:
                parts = c.split()
                self.assertEqual(parts[0], "f4forge", c)
                self.assertIn(parts[1], cmds, f"{r['id']}: {c}")

    def test_routes_reference_known_topics_and_tools(self):
        for r in knowledge.load("routes.json")["routes"]:
            self.assertTrue(r["commands"] and r["knowledge"] and r["avoid"], r["id"])
            for t in r["tools"]:
                self.assertIn(t["when"], ("always", "creation-kit", "no-creation-kit", "optional"), r["id"])


# --- T08: tool lock and sync against a local HTTP fixture ---------------------------------------------

class _Server:
    def __init__(self, folder: Path):
        import functools
        import http.server
        import threading
        outer = self
        self.hits = 0

        class Handler(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                outer.hits += 1
                return super().do_GET()

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                     functools.partial(Handler, directory=str(folder)))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, name):
        return f"http://127.0.0.1:{self.port}/{name}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ToolsTests(Base):
    def setUp(self):
        super().setUp()
        import hashlib
        import zipfile
        from f4forge import tools
        self.T = tools
        self.www = self.tmp / "www"
        self.www.mkdir()
        z = self.www / "faketool-1.0.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("faketool-1.0/faketool.exe", b"MZ fake tool")
            zf.writestr("faketool-1.0/readme.txt", "hi")
        raw = write(self.www / "single.exe", b"MZ single")
        self.server = _Server(self.www)
        sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
        self.lock = {"schema": 1, "tools": [
            {"id": "fake", "kind": "github_release", "role": "test", "repo": "x/y", "tag": "1.0",
             "asset": "faketool-1.0.zip", "asset_sha256": sha(z), "url": self.server.url("faketool-1.0.zip"),
             "folder": "Fake Tool 1.0", "exe": "faketool.exe", "exe_sha256": hashlib.sha256(b"MZ fake tool").hexdigest(),
             "copy_as": {"faketool.exe": "faketool-renamed.exe"}},
            {"id": "single", "kind": "github_release", "role": "test", "repo": "x/y", "tag": "1.0",
             "assets": [{"name": "single.exe", "sha256": sha(raw), "extract": False, "url": self.server.url("single.exe")}],
             "folder": "Single", "exe": "single.exe", "exe_sha256": sha(raw)},
            {"id": "maybe", "kind": "manual", "role": "manual", "detect": ["*/maybe.exe"], "optional": True},
        ]}
        self.root = self.tmp / "tools root !"

    def tearDown(self):
        self.server.close()
        super().tearDown()

    def test_dry_run_changes_nothing(self):
        res = self.T.sync(self.lock, self.root, approve=False)
        self.assertTrue(res["dry_run"])
        self.assertEqual([a["action"] for a in res["actions"]], ["install", "install"])
        self.assertFalse(self.root.exists())
        self.assertEqual(self.server.hits, 0)

    def test_good_hash_installs_and_second_sync_downloads_nothing(self):
        res = self.T.sync(self.lock, self.root, approve=True)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["installed"], ["fake", "single"])
        self.assertTrue((self.root / "Fake Tool 1.0" / "faketool.exe").is_file(), "wrapper folder flattened")
        self.assertTrue((self.root / "Fake Tool 1.0" / "faketool-renamed.exe").is_file())
        rec = json.loads((self.root / "tools.receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(set(rec["tools"]), {"fake", "single"})
        self.assertIn("| fake | github_release | ok |", (self.root / "TOOLS.md").read_text(encoding="utf-8"))
        self.assertTrue(res["required_ok"])
        hits = self.server.hits
        res2 = self.T.sync(self.lock, self.root, approve=True)
        self.assertEqual(res2["downloads"], 0)
        self.assertEqual(self.server.hits, hits, "second sync must not download")
        self.assertEqual({a["action"] for a in res2["actions"]}, {"none"})

    def test_bad_hash_refuses_before_extraction(self):
        self.lock["tools"][0]["asset_sha256"] = "0" * 64
        res = self.T.sync(self.lock, self.root, approve=True, only=["fake"])
        self.assertEqual(len(res["errors"]), 1)
        self.assertIn("not extracted", res["errors"][0]["error"])
        self.assertFalse((self.root / "Fake Tool 1.0").exists())

    def test_unowned_folder_is_never_touched(self):
        mine = write(self.root / "Fake Tool 1.0" / "my file.txt", "user data")
        res = self.T.sync(self.lock, self.root, approve=True, only=["fake"])
        self.assertEqual(len(res["errors"]), 1)
        self.assertIn("does not own", res["errors"][0]["error"])
        self.assertEqual(mine.read_text(encoding="utf-8"), "user data")
        st = self.T.status(self.lock, self.root)
        self.assertEqual({r["id"]: r["status"] for r in st["tools"]}["fake"], "unowned")

    def test_tampered_exe_is_mismatch_and_resync_repairs(self):
        self.T.sync(self.lock, self.root, approve=True)
        (self.root / "Single" / "single.exe").write_bytes(b"tampered")
        st = self.T.status(self.lock, self.root)
        self.assertEqual({r["id"]: r["status"] for r in st["tools"]}["single"], "mismatch")
        self.assertFalse(st["required_ok"])
        res = self.T.sync(self.lock, self.root, approve=True)
        self.assertEqual(res["installed"], ["single"])
        self.assertEqual(res["downloads"], 0, "the cached asset is reused")

    def test_manual_detection(self):
        st = self.T.status(self.lock, self.root)
        self.assertEqual({r["id"]: r["status"] for r in st["tools"]}["maybe"], "manual")
        write(self.root / "Maybe 1" / "maybe.exe", b"x")
        st = self.T.status(self.lock, self.root)
        self.assertEqual({r["id"]: r["status"] for r in st["tools"]}["maybe"], "ok")

    def test_real_lock_is_well_formed(self):
        self.assertEqual(self.T.lock_problems(), [])
        bad = {"tools": [{"id": "a", "kind": "github_release", "folder": "X", "assets": [{"name": "a.zip", "sha256": "no"}]},
                         {"id": "a", "kind": "git_clone", "folder": "x", "commit": "abc"}, {"id": "b", "kind": "ftp"}]}
        got = " | ".join(self.T.lock_problems(bad))
        for want in ("duplicate id a", "duplicate folder x", "a.zip has no SHA-256", "no licence", "not a full SHA", "unknown kind"):
            self.assertIn(want, got)


# --- M3: archives, plugins, load order, worker, Spriggit -------------------------------------------

def make_dds(w: int, h: int, mips: int, code: int, cube: bool = False, seed: int = 1) -> bytes:
    from f4forge import dds as D
    size = D.chain_size(w, h, mips, code, 6 if cube else 1)
    body = bytes((i * seed + i // 7) & 0xFF for i in range(size))
    return D.build_header(w, h, mips, code, cube) + body


def make_record(sig: bytes, fid: int, subs: list[tuple[bytes, bytes]], compress: bool = False) -> bytes:
    import zlib
    data = b"".join(s + struct.pack("<H", len(b)) + b for s, b in subs)
    flags = 0
    if compress:
        data = struct.pack("<I", len(data)) + zlib.compress(data)
        flags |= plugin.FLAG_COMPRESSED
    return sig + struct.pack("<IIIIHH", len(data), flags, fid, 0, 131, 0) + data


def make_group(label: bytes, records: list[bytes]) -> bytes:
    body = b"".join(records)
    return b"GRUP" + struct.pack("<I4siHHI", 24 + len(body), label, 0, 0, 0, 0) + body


def make_full_plugin(path: Path, masters=("Fallout4.esm",), hedr=1.0, flags=0, records=None) -> Path:
    head = make_plugin(hedr, 131, 3, flags, masters)
    records = records if records is not None else [
        make_group(b"MISC", [make_record(b"MISC", 0x01000801, [(b"EDID", b"ItemOne\0")]),
                             make_record(b"MISC", 0x01000802, [(b"EDID", b"ItemTwo\0")], compress=True)]),
        make_group(b"WEAP", [make_record(b"WEAP", 0x00004822, [(b"EDID", b"Override10mm\0")])]),
    ]
    return write(path, head + b"".join(records))


class Ba2Tests(Base):
    def test_gnrl_roundtrip_and_hashes(self):
        from f4forge import ba2
        src = self.tmp / "src"
        write(src / "Meshes" / "Thing.nif", b"nif" * 1000)
        write(src / "Scripts" / "Thing.pex", b"pex data that stays stored" * 10)
        write(src / "Materials" / "A.BGSM", b"m")
        out = self.tmp / "Mod - Main.ba2"
        res = ba2.pack(src, out)
        self.assertEqual((res["type"], res["version"], res["files"]), ("GNRL", 1, 3))
        arc = ba2.Archive(out)
        names = sorted(e["name"] for e in arc.entries)
        self.assertEqual(names, ["Materials\\A.BGSM", "Meshes\\Thing.nif", "Scripts\\Thing.pex"])
        pex = arc.find("scripts/thing.pex")
        self.assertEqual(pex["packed"], 0, "pex is stored like vanilla")
        self.assertGreater(arc.find("Meshes\\Thing.nif")["packed"], 0)
        self.assertEqual(arc.read(arc.find("Meshes\\Thing.nif")), b"nif" * 1000)
        self.assertEqual(ba2.crc32_lower("keys"), 0x95CA9BF0, "vanilla Materials\\Keys.BGSM name hash")
        self.assertEqual(ba2.crc32_lower("materials"), 0x7D1E021B)
        ex = ba2.extract(arc, self.tmp / "x")
        self.assertEqual(ex["files"], 3)
        self.assertEqual((self.tmp / "x" / "Meshes" / "Thing.nif").read_bytes(), b"nif" * 1000)
        res8 = ba2.pack(src, self.tmp / "v8.ba2", version=8)
        self.assertEqual(ba2.Archive(self.tmp / "v8.ba2").version, 8)
        self.assertEqual(ba2.verify(out)["ok"], True)

    def test_dx10_roundtrip_chunks_and_header(self):
        from f4forge import ba2, dds
        src = self.tmp / "tex"
        write(src / "Textures" / "Big_d.dds", make_dds(1024, 1024, 11, 71))
        write(src / "Textures" / "Wide_n.dds", make_dds(1024, 256, 11, 83, seed=3))
        write(src / "Textures" / "Small_s.dds", make_dds(256, 256, 9, 98, seed=5))
        write(src / "Textures" / "Sky_e.dds", make_dds(64, 64, 7, 87, cube=True, seed=7))
        out = self.tmp / "Mod - Textures.ba2"
        res = ba2.pack(src, out)
        self.assertEqual(res["type"], "DX10")
        self.assertEqual(res["load"], "NOT RUN")
        arc = ba2.Archive(out)
        plans = {e["name"].split("\\")[-1]: [(c["mip_first"], c["mip_last"]) for c in e["chunks"]] for e in arc.entries}
        self.assertEqual(plans["Big_d.dds"], [(0, 0), (1, 1), (2, 10)])
        self.assertEqual(plans["Wide_n.dds"], [(0, 0), (1, 10)])
        self.assertEqual(plans["Small_s.dds"], [(0, 8)])
        self.assertEqual(plans["Sky_e.dds"], [(0, 6)])
        for name in plans:
            orig = (src / "Textures" / name).read_bytes()
            got = arc.read(arc.find("Textures\\" + name))
            self.assertEqual(got[dds.header_size(got):], orig[dds.header_size(orig):], name)
            a, b = dds.parse(got), dds.parse(orig)
            self.assertEqual((a["width"], a["height"], a["mips"], a["dxgi"], a["cubemap"]),
                             (b["width"], b["height"], b["mips"], b["dxgi"], b["cubemap"]), name)

    def test_rejects_bad_archives(self):
        from f4forge import ba2
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            ba2.Archive(write(self.tmp / "x.ba2", b"NOPE" + b"\0" * 40))
        with self.assertRaises(ForgeError):
            ba2.Archive(write(self.tmp / "y.ba2", struct.pack("<4sI4sIQ", b"BTDX", 2, b"GNRL", 0, 24)))
        self.assertFalse(ba2.verify(self.tmp / "x.ba2")["ok"])

    def test_extract_refuses_game_folder(self):
        from f4forge import ba2
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            ba2.guard_out(self.game / "Data" / "out", self.game)

    def test_dds_legacy_and_dx10_headers(self):
        from f4forge import dds
        for code in (71, 77, 80, 83, 87, 28, 61, 98, 99, 72):
            d = make_dds(128, 64, 8, code)
            info = dds.parse(d)
            self.assertEqual(info["dxgi"], code, dds.format_name(code))
            self.assertEqual(info["payload_bytes"], info["payload_expected"])


class PluginTests(Base):
    def test_walker_counts_types_formids_edids(self):
        p = make_full_plugin(self.tmp / "My Mod.esp")
        r = plugin.inspect(p, edids=True)
        self.assertEqual(r["records_walked"], 3)
        self.assertEqual(r["groups"], 2)
        self.assertEqual(r["types"], {"MISC": 2, "WEAP": 1})
        self.assertEqual(r["formids"]["new"], 2)
        self.assertEqual(r["formids"]["overrides_by_master"], {"Fallout4.esm": 1})
        self.assertEqual(r["compressed_records"], 1)
        self.assertEqual(r["edid_sample"]["ItemTwo"], "01000802", "compressed record inflated")

    def test_light_range_rules(self):
        ok = plugin.esl_check(make_full_plugin(self.tmp / "ok.esp"))
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["allowed_range"], ["001", "FFF"])
        self.assertIn("LIGHT-ELIGIBLE", [w["code"] for w in ok["warnings"]])
        low = make_full_plugin(self.tmp / "low.esl", masters=("Fallout4.esm",), hedr=0.95, flags=plugin.FLAG_ESL, records=[
            make_group(b"MISC", [make_record(b"MISC", 0x01000010, [(b"EDID", b"Low\0")])])])
        r = plugin.esl_check(low)
        self.assertEqual(r["allowed_range"], ["800", "FFF"], "HEDR 0.95 keeps the 0x800 floor")
        self.assertIn("LIGHT-BELOW-FLOOR", [e["code"] for e in r["errors"]])
        nomaster = make_full_plugin(self.tmp / "nm.esl", masters=(), hedr=1.0, flags=plugin.FLAG_ESL, records=[
            make_group(b"MISC", [make_record(b"MISC", 0x00000010, [(b"EDID", b"X\0")])])])
        self.assertEqual(plugin.esl_check(nomaster)["allowed_range"], ["800", "FFF"], "the 0x001 floor needs a master")
        high = make_full_plugin(self.tmp / "hi.esl", flags=plugin.FLAG_ESL, records=[
            make_group(b"MISC", [make_record(b"MISC", 0x01001000, [(b"EDID", b"Hi\0")])])])
        self.assertIn("LIGHT-ABOVE-MAX", [e["code"] for e in plugin.esl_check(high)["errors"]])

    def test_cli_resolves_data_names(self):
        code, r = run_cli("plugin", "inspect", "Fallout4.esm")
        self.assertEqual(code, 0)
        self.assertEqual(r["hedr_version"], 1.0)


class LoadOrderTests(Base):
    def test_active_order_and_missing_masters(self):
        from f4forge import loadorder
        write(self.game / "Data" / "Needs.esp", make_plugin(1.0, 131, 1, 0, ("Fallout4.esm", "Absent.esm")))
        ptxt = write(self.tmp / "appdata" / "plugins.txt", "# comment\n*MyMod.esp\nInactive.esp\n*Needs.esp\n*Gone.esp\n")
        r = loadorder.load_order(self.game, ptxt)
        self.assertEqual(r["plugins_txt_starred"], 3)
        self.assertEqual(r["active_from_plugins_txt"], 2)
        self.assertEqual([o["plugin"] for o in r["order"]][:3], ["Fallout4.esm", "DLCCoast.esm", "ccTest-Thing.esl"])
        self.assertEqual(r["missing_files"], ["Gone.esp"])
        self.assertEqual(r["missing_masters"], [{"plugin": "Needs.esp", "missing": ["Absent.esm"]}])
        code, out = run_cli("loadorder", "--plugins-txt", str(ptxt))
        self.assertEqual(code, 1)


def _worker_ready() -> bool:
    try:
        from f4forge import records
        return records.status()["built"]
    except Exception:
        return False


def _tool_ready(tid: str) -> bool:
    try:
        from f4forge import tools
        return tools.find_exe(tid) is not None
    except Exception:
        return False


def _real_paths() -> dict:
    env = {}
    try:
        from f4forge import records, tools
        if records.status()["built"]:
            env["F4FORGE_WORKER_EXE"] = str(records.worker_exe())
        env["F4FORGE_TOOLS_ROOT"] = str(tools.tools_root())
    except Exception:
        pass
    return env


REAL_PATHS = _real_paths()


class WorkerTests(Base):
    """Uses the worker and tools of this machine (read from the real forge home before the test home is set)."""

    def setUp(self):
        super().setUp()
        self._saved = {k: os.environ.get(k) for k in REAL_PATHS}
        os.environ.update(REAL_PATHS)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    @unittest.skipUnless(_worker_ready(), "records worker not built (f4forge worker build)")
    def test_worker_new_agrees_with_python_reader(self):
        from f4forge import records
        target = self.tmp / "Agree Test.esp"
        for edid in ("AgreeA", "AgreeB"):
            r = records.call({"verb": "new", "target": str(target), "type": "MISC", "edid": edid, "light": True, "floor": 0x800})
            self.assertTrue(r["ok"], r)
        r = records.call({"verb": "new", "target": str(target), "type": "QUST", "edid": "AgreeQuest", "floor": 0x800})
        self.assertEqual(r["object_id"], "000802")
        info = plugin.inspect(target, edids=True)
        self.assertEqual(info["types"], {"MISC": 2, "QUST": 1})
        self.assertEqual(info["edid_sample"], {"AgreeA": "00000800", "AgreeB": "00000801", "AgreeQuest": "00000802"})
        self.assertTrue(info["light"])
        self.assertTrue(plugin.esl_check(target)["ok"])
        with self.assertRaises(Exception):
            records.call({"verb": "new", "target": str(target), "type": "MISC", "edid": "AgreeA", "floor": 0x800})

    @unittest.skipUnless(_worker_ready() and _tool_ready("spriggit"), "worker or Spriggit missing")
    def test_spriggit_roundtrip_of_worker_plugin(self):
        from f4forge import records, spriggit
        target = self.tmp / "Sprig.esp"
        records.call({"verb": "new", "target": str(target), "type": "MISC", "edid": "SprigItem", "floor": 0x800})
        rt = spriggit.roundtrip(target, self.tmp / "rt")
        self.assertTrue(rt["record_equal"], rt)
        self.assertEqual(plugin.read_header(self.tmp / "rt" / "rebuilt" / "Sprig.esp")["next_object_id"], 0x801)


# --- M4: Papyrus ------------------------------------------------------------------------------------

STUBS = ROOT / "tests" / "fixtures" / "psc-stubs"
SMOKE_PSC = ('ScriptName ForgeSmokeQuest extends Quest\n\nEvent OnQuestInit()\n'
             '    Debug.Trace("smoke " + F4SE.GetVersion() + "." + F4SE.GetVersionMinor())\nEndEvent\n')
BROKEN_PSC = 'ScriptName ForgeBroken extends Quest\n\nEvent OnQuestInit()\n    Debug.Trace("x" +)\nEndEvent\n'


def make_pex(name: str, parent: str, source: str) -> bytes:
    strings = [name, parent, "", "None"]
    w = lambda s: struct.pack("<H", len(s)) + s.encode()  # noqa: E731
    body = struct.pack("<IBBHQ", 0xFA57C0DE, 3, 9, 2, 0) + w(source) + w("user") + w("machine")
    body += struct.pack("<H", len(strings)) + b"".join(w(s) for s in strings)
    body += b"\0"                     # no debug info
    body += struct.pack("<H", 0)      # no user flags
    obj = struct.pack("<HHBIH", 1, 2, 0, 0, 2) + b"\0" * 12
    body += struct.pack("<H", 1) + struct.pack("<HI", 0, len(obj) + 4) + obj
    return body


class PapyrusTests(Base):
    def test_pex_reader(self):
        from f4forge import papyrus
        info = papyrus.parse_pex(make_pex("MyQuestScript", "Quest", "C:\\src\\MyQuestScript.psc"))
        self.assertEqual((info["game"], info["version"], info["source"]), ("Fallout 4", "3.9", "C:\\src\\MyQuestScript.psc"))
        self.assertEqual(info["objects"], [{"name": "MyQuestScript", "parent": "Quest"}])
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            papyrus.parse_pex(b"NOTAPEXFILE!")

    def test_diagnostic_parsers(self):
        from f4forge import papyrus
        off = papyrus.parse_diagnostics("C:\\x\\A.psc(4,21): no viable alternative at input ')'\nNo output generated", "official")
        self.assertEqual(off, [{"file": "C:\\x\\A.psc", "line": 4, "column": 21, "severity": "error",
                                "message": "no viable alternative at input ')'", "compiler": "official"}])
        cap = papyrus.parse_diagnostics("A.psc (4, 22:23): Fatal Error: Unexpected token ')'!", "caprica")
        self.assertEqual((cap[0]["line"], cap[0]["column"], cap[0]["message"]), (4, 22, "Unexpected token ')'!"))

    def test_cache_patches(self):
        from f4forge import papyrus
        d = self.tmp / "cache"
        write(d / "A.psc", " Scriptname A extends ObjectReference\n")
        write(d / "B.psc", "Scriptname B\nstruct Point\n\tstring parent\n\tfloat x\nendstruct\n")
        self.assertEqual(papyrus.patch_cache(d), ["A.psc"])
        self.assertTrue((d / "A.psc").read_text().startswith("Scriptname A"))
        ov = papyrus.caprica_overlay([d])
        self.assertEqual(ov["files"], ["B.psc"])
        self.assertIn("string parent_", Path(ov["path"], "B.psc").read_text())
        self.assertIn("string parent\n", (d / "B.psc").read_text(), "the shared cache keeps the real member name")

    def test_caprica_overlay_drops_var_none_defaults(self):
        # 0.1.4: Caprica rejects "Var x = None" parameter defaults (F4SE ScriptObject furniture events), which the
        # official compiler accepts. The overlay strips the default; other parameters keep theirs.
        from f4forge import papyrus
        d = self.tmp / "f4se"
        write(d / "ScriptObject.psc", "Scriptname ScriptObject Native Hidden\n"
              "Function RegisterForFurnitureEvent(Var filter = None) native\n"
              "Function Other(int count = 0, Var akThing = NONE, Form f = None) native\n")
        later = self.tmp / "installed"
        write(later / "ScriptObject.psc", "Scriptname ScriptObject Native Hidden\n")
        ov = papyrus.caprica_overlay([d, later])
        self.assertEqual(ov["files"], ["ScriptObject.psc"])
        text = Path(ov["path"], "ScriptObject.psc").read_text()
        self.assertIn("RegisterForFurnitureEvent(Var filter) native", text)
        self.assertIn("Other(int count = 0, Var akThing, Form f = None) native", text)
        self.assertIn("Var filter = None", (d / "ScriptObject.psc").read_text(), "the shared cache is untouched")

    def test_caprica_imports_leave_out_the_cache_root(self):
        # 0.1.4: Caprica scans every import folder recursively. The flags folder is the cache root, so listing it
        # pulled every unpatched cache copy (installed/ObjectReference.psc with 'string parent') back in.
        from f4forge import papyrus, tools
        seen = []
        flags = write(self.tmp / "cacheroot" / "F4Forge_Papyrus_Flags.flg", "")
        src = write(self.tmp / "src" / "ForgeSmokeQuest.psc", SMOKE_PSC)
        old_run, old_find = papyrus.run, tools.find_exe
        papyrus.run = lambda argv, **kw: seen.append(argv) or {"ok": True, "stdout": "", "stderr": ""}
        tools.find_exe = lambda tid: Path("Caprica.exe")
        try:
            papyrus.compile_scripts([src], self.tmp / "out", "caprica", [str(STUBS)], None, flags=flags)
        finally:
            papyrus.run, tools.find_exe = old_run, old_find
        argv = seen[0]
        imports = argv[argv.index("-i") + 1].split(";")
        self.assertNotIn(str(flags.parent), imports)
        self.assertEqual(argv[argv.index("-f") + 1], str(flags))

    def _compile(self, compiler):
        from f4forge import papyrus
        src = write(self.tmp / "src" / "ForgeSmokeQuest.psc", SMOKE_PSC)
        bad = write(self.tmp / "bad" / "ForgeBroken.psc", BROKEN_PSC)
        ok = papyrus.compile_scripts([src], self.tmp / "out", compiler, [str(STUBS)], self.game)
        self.assertTrue(ok["ok"], ok["diagnostics"])
        self.assertTrue(ok["scripts"][0]["pex_source"].endswith("ForgeSmokeQuest.psc"))
        self.assertEqual(ok["scripts"][0]["objects"], ["ForgeSmokeQuest"])
        nok = papyrus.compile_scripts([bad], self.tmp / "out2", compiler, [str(STUBS)], self.game)
        self.assertFalse(nok["ok"])
        errs = [d for d in nok["diagnostics"] if d["severity"] == "error"]
        self.assertEqual(len(errs), 1, nok["diagnostics"])
        self.assertEqual(errs[0]["line"], 4, errs)

    @unittest.skipUnless(_tool_ready("caprica"), "Caprica not installed (f4forge tools sync --only caprica --approve)")
    def test_caprica_compiles_against_stubs(self):
        os.environ.update(REAL_PATHS)
        self._compile("caprica")

    def test_official_compiles_against_stubs(self):
        from f4forge import game as G
        from f4forge import papyrus
        os.environ.pop("FALLOUT4_ROOT", None)
        if self._env.get("FALLOUT4_ROOT"):
            os.environ["FALLOUT4_ROOT"] = self._env["FALLOUT4_ROOT"]
        try:
            real = G.find_game()[0]
        except Exception:
            self.skipTest("no installed game")
        if not papyrus.official_compiler(real):
            self.skipTest("Creation Kit compiler not installed")
        self.game = real
        self._compile("official")


# --- M5: textures, materials, meshes, audio ---------------------------------------------------------

def make_png(w: int, h: int, alpha: bool = False) -> bytes:
    import zlib
    ch = 4 if alpha else 3
    raw = b"".join(b"\0" + bytes(((x * 7 + y * 3 + c * 50) & 0xFF) for x in range(w) for c in range(ch)) for y in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def make_nif(textures=("textures\\a_d.dds", "textures\\a_n.dds"), material="Materials\\A.bgsm") -> bytes:
    def ss(s):
        return bytes([len(s) + 1]) + s.encode() + b"\0"

    def sz(s):
        return struct.pack("<I", len(s)) + s.encode()
    types = ["NiNode", "BSShaderTextureSet"]
    node = b"\0" * 20
    tset = struct.pack("<i", len(textures)) + b"".join(sz(t) for t in textures)
    head = b"Gamebryo File Format, Version 20.2.0.7\n" + struct.pack("<IBII", 0x14020007, 1, 12, 2)
    head += struct.pack("<I", 130) + ss("forge") + ss("") + ss("test") + ss("max")
    head += struct.pack("<H", len(types)) + b"".join(sz(t) for t in types)
    head += struct.pack("<HH", 0, 1) + struct.pack("<II", len(node), len(tset))
    head += struct.pack("<II", 1, len(material)) + sz(material) + struct.pack("<I", 0)
    return head + node + tset + struct.pack("<II", 1, 0)


def make_wav(path: Path, rate=44100, channels=1, bits=16, seconds=0.2) -> Path:
    n = int(rate * seconds)
    data = bytes((i * 37) & 0xFF for i in range(n * channels * bits // 8))
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt " + struct.pack(
        "<IHHIIHH", 16, 1, channels, rate, rate * channels * bits // 8, channels * bits // 8, bits)
    return write(path, hdr + b"data" + struct.pack("<I", len(data)) + data)


class AssetTests(Base):
    def test_material_json_roundtrip_both_kinds(self):
        from f4forge import bgsm
        for kind, fields in (("BGSM", bgsm.BGSM), ("BGEM", bgsm.BGEM)):
            doc = {"Type": kind}
            for name, typ, cond in bgsm.BASE + fields:
                if cond is None or cond(doc.get("Version", 2), doc):
                    doc[name] = {"u32": 2 if name == "Version" else 0, "f32": 0.5, "u8": 3, "bool": True,
                                 "str": f"textures\\x\\{name}.dds", "color": [1.0, 0.5, 0.25]}[typ]
            doc["Version"] = 2
            data = bgsm.build(doc)
            back = bgsm.parse(data)
            self.assertEqual(bgsm.build(json.loads(json.dumps(back))), data, kind)
            self.assertTrue(bgsm.textures(back))
        j = bgsm.parse(b'{\r\n "sDiffuseTexture" : "x_d.dds"\r\n}')
        self.assertEqual(j["Type"], "JSON")
        self.assertEqual(bgsm.textures(j), {"sDiffuseTexture": "x_d.dds"})

    def test_texture_roles_and_inspect(self):
        from f4forge import textures
        self.assertEqual(textures.role_for("Gun_d.dds"), "diffuse")
        self.assertEqual(textures.role_for("Face_msn.dds"), "facemask")
        self.assertEqual(textures.role_for("Gun_n.DDS"), "normal")
        good = textures.inspect(write(self.tmp / "Gun_n.dds", make_dds(256, 256, 9, 83)))
        self.assertTrue(good["ok"])
        self.assertEqual(good["warnings"], [])
        odd = textures.inspect(write(self.tmp / "Gun_s.dds", make_dds(256, 256, 3, 71)))
        self.assertEqual(sorted(w["code"] for w in odd["warnings"]), ["TEX-FORMAT", "TEX-MIPS"])

    def test_inspect_accepts_bc7_and_large_textures_up_to_the_engine_limit(self):
        from f4forge import textures
        self.assertEqual(textures.inspect(write(self.tmp / "Face_d.dds", make_dds(8192, 8, 14, 98)))["warnings"], [])
        broken = textures.inspect(write(self.tmp / "Odd_d.dds", make_dds(30, 32, 6, 71)))
        self.assertEqual([e["code"] for e in broken["errors"]], ["TEX-BLOCK-SIZE"])

    @unittest.skipUnless(_tool_ready("directxtex"), "texconv not installed")
    def test_a_png_with_a_colour_tag_keeps_its_pixel_values(self):
        from zlib import crc32
        os.environ.update(REAL_PATHS)
        from f4forge import dds, textures
        plain = make_png(16, 16)
        tag = b"sRGB\0"
        tagged = plain[:33] + struct.pack(">I", 1) + tag + struct.pack(">I", crc32(tag)) + plain[33:]
        pixels = []
        for name, data in (("Plain_n", plain), ("Tagged_n", tagged)):
            r = textures.convert(write(self.tmp / f"{name}.png", data), self.tmp / "out", fmt="B8G8R8A8_UNORM")
            made = Path(r["output"]).read_bytes()
            pixels.append(made[dds.header_size(made):])
        self.assertEqual(pixels[0], pixels[1])

    @unittest.skipUnless(_tool_ready("directxtex"), "texconv not installed")
    def test_png_converts_to_each_preset(self):
        os.environ.update(REAL_PATHS)
        from f4forge import textures
        png = write(self.tmp / "src.png", make_png(64, 64, alpha=True))
        for role in ("diffuse", "normal", "specular", "glow", "generic"):
            r = textures.convert(png, self.tmp / "out", role, name=f"T_{role}.png")
            self.assertEqual(r["inspect"]["format_name"], textures.rules()["roles"][role]["format"], role)
            self.assertEqual(r["inspect"]["mips"], 7, role)

    def test_nif_header_and_refs(self):
        from f4forge import nif
        p = write(self.tmp / "Meshes" / "A.nif", make_nif())
        i = nif.info(p)
        self.assertEqual((i["version"], i["user_version"], i["bs_version"], i["blocks"], i["roots"]), ("20.2.0.7", 12, 130, 2, 1))
        self.assertTrue(i["size_ok"])
        r = nif.check_refs(p, None, {"textures\\a_d.dds", "materials\\a.bgsm"})
        self.assertEqual([m["path"] for m in r["missing"]], ["textures\\a_n.dds"])
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            nif.read(write(self.tmp / "x.nif", b"not a nif at all"))

    def test_fuz_wav_and_voice_path(self):
        from f4forge import audio
        data = audio.fuz_pack(b"LIPDATA", b"RIFFxxxxXWMA")
        self.assertEqual(audio.fuz_unpack(data), (b"LIPDATA", b"RIFFxxxxXWMA"))
        self.assertTrue(audio.wav_check(make_wav(self.tmp / "ok.wav"))["ok"])
        bad = audio.wav_check(make_wav(self.tmp / "st.wav", channels=2, bits=8))
        self.assertEqual(sorted(e["code"] for e in bad["errors"]), ["WAV-BITS", "WAV-CHANNELS"])
        self.assertEqual(audio.voice_path("My Mod.esp", "NPCMBoston", "0100ABCD", 2),
                         "Sound/Voice/My Mod.esp/NPCMBoston/0000ABCD_2.fuz")
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            audio.encode(self.tmp / "ok.wav", self.tmp / "o.xwm", self.game / "nope")


# --- M6: framework configs, data kinds, native, logs, Creation Kit ----------------------------------------

GOOD_MCM = {"modName": "ForgeMod", "displayName": "Forge Mod", "minMcmVersion": 2, "content": [
    {"text": "General", "type": "section"},
    {"id": "bEnabled:Main", "text": "Enabled", "type": "switcher", "valueOptions": {"sourceType": "ModSettingBool"}},
    {"id": "fScale:Main", "text": "Scale", "type": "slider",
     "valueOptions": {"min": 0, "max": 2, "step": 0.1, "sourceType": "ModSettingFloat"}},
    {"text": "Global", "type": "stepper", "valueOptions": {"sourceType": "GlobalValue", "sourceForm": "ForgeMod.esp|800"}},
    {"id": "Toggle", "text": "Toggle hotkey", "type": "hotkey"}]}


def make_mcm(root: Path, doc=None, ini="[Main]\nbEnabled=1\nfScale=1.0\n", keybinds=True) -> Path:
    d = root / "MCM" / "Config" / "ForgeMod"
    write(d / "config.json", json.dumps(doc if doc is not None else GOOD_MCM))
    if ini is not None:
        write(d / "settings.ini", ini)
    if keybinds:
        write(d / "keybinds.json", json.dumps({"modName": "ForgeMod", "keybinds": [
            {"id": "Toggle", "desc": "Toggle", "action": {"type": "CallFunction", "form": "ForgeMod.esp|800", "function": "Toggle"}}]}))
    return d


class FrameworkConfigTests(Base):
    def test_mcm_good_and_six_negatives(self):
        from f4forge import mcm
        good = mcm.validate(make_mcm(self.tmp / "g"))
        self.assertTrue(good["ok"], good["errors"])
        bad_cases = {
            "MCM-JSON": lambda r: write(make_mcm(r) / "config.json", "{ not json"),
            "MCM-INI-KEY": lambda r: make_mcm(r, ini="[Main]\nbEnabled=1\n"),
            "MCM-HOTKEY-KB": lambda r: make_mcm(r, keybinds=False),
            "MCM-SOURCE-FORM": lambda r: make_mcm(r, dict(GOOD_MCM, content=GOOD_MCM["content"][:3] + [
                {"type": "stepper", "valueOptions": {"sourceType": "GlobalValue", "sourceForm": "ForgeMod|xyz"}}])),
            "MCM-ID-FORMAT": lambda r: make_mcm(r, dict(GOOD_MCM, content=[
                {"id": "bEnabled", "type": "switcher", "valueOptions": {"sourceType": "ModSettingBool"}}])),
            "MCM-TOP-MISSING": lambda r: make_mcm(r, {k: v for k, v in GOOD_MCM.items() if k != "modName"}),
        }
        for code, build in bad_cases.items():
            root = self.tmp / code
            build(root)
            r = mcm.validate(root / "MCM" / "Config" / "ForgeMod")
            self.assertFalse(r["ok"], code)
            self.assertIn(code, [e["code"] for e in r["errors"]], code)

    def test_robco_good_and_negatives(self):
        from f4forge import frameworks_cfg as F
        d = self.tmp / "Data" / "F4SE" / "Plugins" / "RobCo_Patcher" / "weapon"
        good = write(d / "good.ini", "//comment\nfilterByWeapons=Fallout4.esm|00004822:attackDamage=33:keywordsToAdd=Fallout4.esm|00092A86\n")
        r = F.robco_validate(good, None, {"fallout4.esm"})
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual((r["folder"], r["patches"]), ("weapon", 1))
        bad = write(d / "bad.ini", "filterByWeapons=Fallout4.esm|ZZZZ:attackDamage=33\nfilterByWeapons=Fallout4.esm|4822:oops\n"
                                   "filterByWeapons=Fallout4.esm|4822:madeUpKey=1\n")
        r = F.robco_validate(bad, None, {"fallout4.esm"})
        self.assertEqual(sorted({e["code"] for e in r["errors"]}), ["ROBCO-FORM", "ROBCO-SEGMENT"])
        self.assertIn("ROBCO-KEY", [w["code"] for w in r["warnings"]])
        self.assertTrue(all(w.get("tier") for w in r["warnings"]))

    def test_bos_author_examples_and_negatives(self):
        from f4forge import frameworks_cfg as F
        good = write(self.tmp / "Data" / "Forge_SWAP.ini",
                     "[Forms]\n;comment\n0x0008e371~Fallout4.esm|0x000140d99~Fallout4.esm\nPen01|PenBlue|NONE|chanceS(50)\n"
                     "CoffeeCup01|CoffeeCupCracked01|posR(10.0,5.0,50.0/100.0),scale(1.0/1.50)\n"
                     "[References]\n0x1234~Fallout4.esm|0x000140d99~Fallout4.esm|scale(1.0/1.50)\n"
                     "[Forms|DiamondCityLocation]\nCoffeeCup01|CoffeeCupCracked01\n[Transforms]\nBowl_05_Silver|rotR(-90,0,0),scale(2.0)\n")
        r = F.bos_validate(good)
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual(r["rules"], 6)
        bad = write(self.tmp / "Data" / "Broken.ini", "[Swaps]\nA|B\n[Forms]\nOnlyOne\nzz~Fallout4.esm|B\nA|B|NONE|chance(150)\n")
        codes = {e["code"] for e in F.bos_validate(bad)["errors"]}
        self.assertEqual(codes, {"BOS-NAME", "BOS-SECTION", "BOS-NO-SECTION", "BOS-FIELDS", "BOS-ID", "BOS-CHANCE"})

    def test_data_kinds(self):
        from f4forge import datakinds as D
        lm = write(self.tmp / "F4EE" / "Presets" / "Me.json", json.dumps(
            {"Gender": 1, "HeadParts": [], "Morphs": {}, "Tints": {}, "Weight": [0.1, 0.2, 0.3]}))
        self.assertTrue(D.validate_any(lm)["ok"])
        self.assertFalse(D.looksmenu_validate(write(self.tmp / "F4EE" / "Presets" / "Bad.json", '{"Gender": 3}'))["ok"])
        bp = write(self.tmp / "SliderPresets" / "P.xml", '<?xml version="1.0"?><SliderPresets><Preset name="A" set="CBBE">'
                   '<SetSlider name="Breasts" size="big" value="50"/></Preset></SliderPresets>')
        self.assertTrue(D.validate_any(bp)["ok"])
        bad = write(self.tmp / "SliderPresets" / "Q.xml", '<SliderPresets><Preset name="A"><SetSlider name="X" size="huge" value="x"/></Preset></SliderPresets>')
        self.assertEqual({e["code"] for e in D.bodyslide_preset_validate(bad)["errors"]}, {"BS-SIZE", "BS-VALUE"})
        sg = write(self.tmp / "SliderGroups" / "G.xml", '<SliderGroups><Group name="CBBE"><Member name="Body"/></Group></SliderGroups>')
        self.assertTrue(D.validate_any(sg)["ok"])
        ini = write(self.tmp / "Tweak.ini", "[Display]\nbFoo=1\niBar=x\n")
        r = D.ini_validate(ini)
        self.assertTrue(r["ok"])
        self.assertEqual([w["code"] for w in r["warnings"]], ["INI-TYPE"])
        rep = D.replacer_report(write(self.tmp / "proj" / "data" / "Textures" / "a_d.dds", b"x").parents[1],
                                {"textures\\a_d.dds"})
        self.assertEqual(rep["replaces_installed"], ["textures\\a_d.dds"])


class NativeLogsCkTests(Base):
    def test_dll_export_check_rejects_plain_pe(self):
        from f4forge import native
        r = native.check_dll(write(self.tmp / "x.dll", make_pe("1.0.0.0")))
        self.assertFalse(r["ok"])
        self.assertEqual(sorted(e["message"] for e in r["errors"]),
                         ["missing export F4SEPlugin_Load", "missing export F4SEPlugin_Version"])

    def test_f4se_log_and_explain(self):
        from f4forge import logs
        log = write(self.tmp / "f4se.log", "F4SE runtime: initialize (version = 0.7.9 010B0F00 X, os = 6.2)\n"
                    "plugin A.dll (00000001 Alpha 00000002) loaded correctly (handle 1)\n"
                    "plugin B.dll (00000000  00000000) no version data 0 (handle 0)\n"
                    "plugin C.dll (00000001 Gamma 00000001) disabled, address library needs to be updated 0 (handle 0)\n")
        r = logs.f4se_log(log)
        self.assertEqual(r["loaded"], 1)
        self.assertEqual([f["explained"][0]["id"] for f in r["failed"]], ["F4SE-NO-VERSION-DATA", "F4SE-ADDRLIB-UPDATE"])
        # A DLL without any F4SE export is another mod's library, not a broken plugin to remove.
        write(self.tmp / "Plugins" / "B.dll", make_pe("14.0.0.0"))
        r = logs.f4se_log(log, self.tmp / "Plugins")
        self.assertEqual((r["libraries_not_plugins"], [f["dll"] for f in r["failed"]]), (["B.dll"], ["C.dll"]))
        code, out = run_cli("explain", "Cannot call GetValue() on a None object, aborting function call")
        self.assertEqual(out["matches"][0]["id"], "PAPYRUS-NONE")
        crash = write(self.tmp / "crash-2026.log", 'Unhandled exception "EXCEPTION_ACCESS_VIOLATION" at 0x7FF6 Fallout4.exe+1234\n'
                      "PROBABLE CALL STACK:\n\t[ 0] 0x7FF6 Fallout4.exe+1234\n\t[ 1] 0x7FF8 BadPlugin.dll+99\n")
        c = logs.crash_summary(crash)
        self.assertEqual((c["exception"], c["stack_modules"]), ("EXCEPTION_ACCESS_VIOLATION", ["Fallout4.exe", "BadPlugin.dll"]))

    def test_problem_lines_skip_counters_settings_and_repeats(self):
        from f4forge import logs
        real = "[I] TrueSleep: build checks failed, the plugin stays inactive"
        self.assertEqual(logs.problem_lines([
            "[I] Summary: 125 installed, 0 failed query, 0 failed install", "Config: warn=800ms crit=2000ms",
            "[info] errors=0 mismatches=0", '[I] Module "Warn To Leave Crash": enabled', real,
            "[warning] Form not found: a.esl|1", "[warning] Form not found: a.esl|2"]),
            [real, "[warning] Form not found: a.esl|1  (and 1 more like it)"])

    def test_ck_dry_run_argv(self):
        from f4forge import ck
        r = ck.run_job("precombine", self.game, "MyMod.esp", approve=False, mode="filtered", scope="ints")
        self.assertTrue(r["dry_run"])
        self.assertEqual([a[1:] for a in r["argv"]], [["-GeneratePreCombined:MyMod.esp", "filtered", "ints"],
                                                      ["-CompressPSG:MyMod.esp"], ["-BuildCDX:MyMod.esp"]])
        self.assertEqual(ck.plan("facegen", self.game, "MyMod.esp")[0][1:], ["-ExportFaceGenData:MyMod.esp", "X64"])
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            ck.plan("previs", self.game, "NotThere.esp")


# --- M7: projects, check, package, deploy ---------------------------------------------------------------------

class ProjectTests(Base):
    def test_scaffold_every_kind_matches_template_and_checks_clean(self):
        from f4forge import check, project
        for kind in project.KINDS:
            out = self.tmp / "projects" / f"Kind {kind}"
            r = project.new_project(f"Kind {kind}", [kind], out, "tester", "test")
            mid = r["id"]
            t = project.templates()[kind]
            for rel in t["files"]:
                self.assertTrue((out / rel.replace("__ID__", mid)).is_file(), f"{kind}: {rel}")
            for p in project.PAPERWORK:
                self.assertTrue((out / p).is_file(), f"{kind}: {p}")
            m = project.load_manifest(out)
            self.assertEqual(m["kinds"], [kind])
            if kind in ("plugin", "papyrus", "mcm", "audio"):
                self.assertTrue(project.plugin_build_path(out, m).is_file(), kind)
                self.assertTrue(plugin.read_header(project.plugin_build_path(out, m))["esl"])
            res = check.check_project(out)
            self.assertEqual(res["errors"], [], f"{kind}: {res['errors']}")
            self.assertEqual(res["evidence"]["load"], "NOT RUN")

    def test_make_id_keeps_acronyms(self):
        from f4forge import project
        self.assertEqual(project.make_id("CI Mod"), "CIMod")
        self.assertEqual(project.make_id("Forge Smoke Test"), "ForgeSmokeTest")
        self.assertEqual(project.make_id("my cool-mod 2"), "MyCoolMod2")
        self.assertEqual(project.make_id("X"), "X")

    def test_template_files_cover_the_template_tree(self):
        from f4forge import project
        from f4forge.util import TEMPLATES_DIR
        for kind, t in project.templates().items():
            on_disk = sorted(p.relative_to(TEMPLATES_DIR / kind).as_posix() for p in (TEMPLATES_DIR / kind).rglob("*")
                             if p.is_file() and p.name != "template.json")
            self.assertEqual(on_disk, sorted(t["files"]), kind)

    def test_package_deterministic_and_validate_rejections(self):
        import zipfile
        from f4forge import package, project
        out = self.tmp / "Pkg"
        project.new_project("Pkg", ["mcm", "looksmenu"], out)
        a = package.build(out)
        self.assertTrue(a["validation"]["ok"], a["validation"]["errors"])
        b = package.build(out)
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertTrue(json.loads(Path(a["receipt"]).read_text(encoding="utf-8"))["inputs"])
        for name, data, code in (("STATE.md", b"x", "ZIP-PAPERWORK"), ("Scripts/Foo.psc", b"ScriptName Foo", "ZIP-PSC"),
                                 ("MCM/Config/X/config.json", b'{"p": "C:\\\\Users\\\\someone\\\\x"}', "PRIVATE-PATH"),
                                 ("../escape.txt", b"x", "ZIP-PATH")):
            z = self.tmp / f"bad-{code}.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("Pkg.esp", b"TES4")
                zf.writestr(name, data)
            v = package.validate(z)
            self.assertFalse(v["ok"], code)
            self.assertIn(code, [e["code"] for e in v["errors"]], code)

    def test_fomod_generate_validate_simulate(self):
        import zipfile
        from f4forge import fomod, package, project
        out = self.tmp / "Fo"
        project.new_project("Fo", ["looksmenu"], out)
        write(out / "data" / "Options" / "Extra" / "Textures" / "x.dds", make_dds(4, 4, 1, 71))
        r = package.build(out, with_fomod=True)
        self.assertTrue(r["validation"]["ok"], r["validation"]["errors"])
        with zipfile.ZipFile(r["zip"]) as zf:
            base = fomod.simulate(zf, [])
            extra = fomod.simulate(zf, ["Extra"])
        self.assertIn("F4SE/Plugins/F4EE/Presets/Fo.json", base["files"])
        self.assertIn("Textures/x.dds", extra["files"])

    def test_deploy_undeploy_in_temp_game(self):
        from f4forge import deploy, project
        out = self.tmp / "Dep"
        project.new_project("Dep", ["looksmenu", "bos"], out)
        dry = deploy.deploy(out, self.game)
        self.assertTrue(dry["dry_run"])
        target = self.game / "Data" / "Dep_SWAP.ini"
        self.assertFalse(target.exists())
        done = deploy.deploy(out, self.game, approve=True)
        self.assertTrue(target.is_file())
        self.assertTrue(Path(done["receipt"]).is_file())
        self.assertTrue(str(Path(done["receipt"]).resolve()).startswith(str(self.tmp.resolve())))
        other = self.tmp / "Other"
        project.new_project("Other", ["looksmenu"], other)
        write(other / "data" / "Dep_SWAP.ini", "[Forms]\n")
        refused = deploy.deploy(other, self.game)
        self.assertEqual(refused["refused"], ["Dep_SWAP.ini"])
        from f4forge.util import ForgeError
        with self.assertRaises(ForgeError):
            deploy.deploy(other, self.game, approve=True)
        und = deploy.undeploy(out, self.game, approve=True)
        self.assertTrue(und["done"])
        self.assertFalse(target.exists())

    def test_bump_keeps_last_good(self):
        from f4forge import package, project
        out = self.tmp / "Bmp"
        project.new_project("Bmp", ["looksmenu"], out)
        package.build(out)
        r = project.bump(out, "minor")
        self.assertEqual((r["old"], r["new"]), ("0.1.0", "0.2.0"))
        self.assertTrue((out / "dist" / "last-good" / "Bmp-0.1.0.zip").is_file())
        self.assertIn("## 0.2.0", (out / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertIn("- Version: 0.2.0", (out / "STATE.md").read_text(encoding="utf-8"))


# --- M8: knowledge topics, skill, hygiene ---------------------------------------------------------------------

class TopicTests(unittest.TestCase):
    def test_topics_exist_cite_verified_facts_and_stay_small(self):
        self.assertEqual(knowledge.topic_problems(), [])

    def test_topic_rules_catch_planted_defects(self):
        from f4forge import util
        with tempfile.TemporaryDirectory() as t:
            shutil.copytree(util.KNOWLEDGE_DIR, Path(t) / "k")
            k, NL = Path(t) / "k", chr(10)
            (k / "archives.md").write_text("# Archives" + NL * 2 + "- a rule with no tag" + NL + "- another [fact:no.such.fact]" + NL,
                                           encoding="utf-8")
            (k / "papyrus.md").unlink()
            orig, knowledge.KNOWLEDGE_DIR = knowledge.KNOWLEDGE_DIR, k
            try:
                causes = " | ".join(f"{x['file']}: {x['cause']}" for x in knowledge.topic_problems())
            finally:
                knowledge.KNOWLEDGE_DIR = orig
        self.assertIn("rule without a fact tag", causes)
        self.assertIn("unknown fact no.such.fact", causes)
        self.assertIn("papyrus.md: topic named in routes.json is not written", causes)

    def test_knowledge_command_prints_a_topic(self):
        code, out = run_cli("knowledge", "archives")
        self.assertEqual(code, 0)
        self.assertEqual(out["facts_missing"], [])
        self.assertIn("ba2.hashes", out["facts_cited"])


class SkillTests(unittest.TestCase):
    def test_skill_small_and_audited(self):
        skill = ROOT / "skills" / "fallout4-forge" / "SKILL.md"
        self.assertLessEqual(skill.stat().st_size, 4352)
        self.assertTrue(skill.read_text(encoding="utf-8").startswith("---\nname: fallout4-forge\n"))
        bundle = os.environ.get("UABS_BUNDLE_ROOT")
        audit = Path(bundle) / "TOOLS" / "audit_skills.py" if bundle else None
        if audit and audit.is_file():
            r = subprocess.run([sys.executable, str(audit), str(ROOT / "skills")], capture_output=True, text=True)
            self.assertIn("RESULT: PASS", r.stdout)

    def test_selftest_passes(self):
        code, out = run_cli("selftest")
        self.assertEqual(code, 0, out["failed"])


class BundleRowTests(unittest.TestCase):
    def _row(self) -> dict:
        text = (ROOT / "docs" / "BUNDLE-ROW.md").read_text(encoding="utf-8")
        return json.loads(re.search(r"```json\n(.*?)\n```", text, re.S).group(1))

    def test_row_matches_the_manifest(self):
        manifest = json.loads((ROOT / "uabs-companion.json").read_text(encoding="utf-8"))
        self.assertEqual(self._row(), manifest["entry"])
        self.assertEqual(manifest["id"], "fallout4-forge")

    def test_row_passes_the_bundle_validator(self):
        bundle = os.environ.get("UABS_BUNDLE_ROOT")
        reg_py = Path(bundle) / "TOOLS" / "companion_registry.py" if bundle else None
        if not reg_py or not reg_py.is_file():
            self.skipTest("bundle not present (set UABS_BUNDLE_ROOT)")
        import importlib.util
        spec = importlib.util.spec_from_file_location("companion_registry", reg_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        data = json.loads(Path(mod.REGISTRY).read_text(encoding="utf-8"))
        data["companions"]["fallout4-forge"] = self._row()
        mod.validate(data)


class HygieneTests(unittest.TestCase):
    """No tracked file carries a drive letter path, a user folder or the operator's account name."""
    PATTERNS = [re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:Users|Program Files|Backup|SteamLibrary)", re.I),
                re.compile(r"[\\/]Users[\\/][A-Za-z0-9._-]+[\\/]", re.I),
                re.compile(r"%USERPROFILE%[\\/][^%\s]*?(Desktop|Downloads)", re.I)]

    def hygiene_problems(self, files: list[Path]) -> list[str]:
        problems = []
        # CI runners have generic account names (runner) that legitimately appear in workflow files.
        user = "" if os.environ.get("GITHUB_ACTIONS") else (os.environ.get("USERNAME") or os.environ.get("USER") or "")
        for p in files:
            if p.suffix.lower() in BINARY_SUFFIXES or p.name in ("packages.lock.json",):
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for rx in self.PATTERNS:
                m = rx.search(text)
                if m:
                    problems.append(f"{p.relative_to(ROOT) if ROOT in p.parents else p.name}: {m.group(0)}")
            if len(user) >= 4 and re.search(r"(?<![A-Za-z])" + re.escape(user) + r"(?![A-Za-z])", text, re.I):
                problems.append(f"{p.name}: contains the account name")
        return problems

    def test_tree_is_clean(self):
        self.assertEqual(self.hygiene_problems(repo_files(ROOT)), [])

    def test_owner_is_named_only_as_senjuwoo(self):
        # Public text names the owner by the GitHub handle only: every link to this repository, the license holder
        # and the package authors.
        bad = []
        for p in repo_files(ROOT):
            if p.suffix.lower() in BINARY_SUFFIXES:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for m in re.finditer(r"github\.com/([A-Za-z0-9-]+)/Fallout4-Forge", text):
                if m.group(1) != "SenjuWoo":
                    bad.append(f"{p.name}: {m.group(0)}")
        self.assertEqual(bad, [])
        self.assertIn("Fallout 4 Forge contributors", (ROOT / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn('authors = [{name = "Fallout 4 Forge contributors"}]', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_planted_path_is_caught(self):
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-hyg-"))
        try:
            bad = write(tmp / "x.md", "see C:\\Users\\someone\\stuff")
            self.assertTrue(self.hygiene_problems([bad]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RedirectGuardTests(unittest.TestCase):
    """0.1.3: an installer started from a packaged (MSIX) app's shell has its %LOCALAPPDATA% writes redirected
    into the package's LocalCache. The guard must notice by API, by path and by effect (a probe write), and the
    installer must stop with one line before it writes anything."""

    def setUp(self):
        from f4forge import redirect
        self.r = redirect
        self.tmp = Path(tempfile.mkdtemp(prefix="f4forge-redir-"))
        self.lad = self.tmp / "Local"
        (self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clean_process_passes(self):
        reasons = self.r.evaluate(package_rc=self.r.APPMODEL_NO_PACKAGE, home=self.lad / "Fallout4Forge",
                                  local_appdata=self.lad, probe_hit=None)
        self.assertEqual(reasons, [])

    def test_packaged_api_is_caught(self):
        reasons = self.r.evaluate(package_rc=122, home=self.lad / "Fallout4Forge", local_appdata=self.lad, probe_hit=None)
        self.assertEqual([x["kind"] for x in reasons], ["packaged"])

    def test_home_under_localcache_is_caught(self):
        home_ = self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local" / "Fallout4Forge"
        reasons = self.r.evaluate(package_rc=self.r.APPMODEL_NO_PACKAGE, home=home_, local_appdata=self.lad, probe_hit=None)
        self.assertEqual([x["kind"] for x in reasons], ["home_in_localcache"])

    def test_probe_sees_redirected_write(self):
        # Simulate file system virtualization: a directory made under LOCALAPPDATA also appears in LocalCache.
        mirror = self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local"

        def virtual_mkdir(p: Path):
            p.mkdir()
            (mirror / p.name).mkdir()
        hit = self.r.probe(self.lad, mkdir=virtual_mkdir)
        self.assertEqual(hit, "Some.App_abc")
        self.assertEqual([p.name for p in self.lad.iterdir()], ["Packages"])  # probe cleans up after itself

    def test_probe_clean_and_missing_root(self):
        self.assertIsNone(self.r.probe(self.lad))
        self.assertIsNone(self.r.probe(self.tmp / "absent"))

    def test_probe_hit_reason_and_message(self):
        reasons = self.r.evaluate(package_rc=self.r.APPMODEL_NO_PACKAGE, home=self.lad / "Fallout4Forge",
                                  local_appdata=self.lad, probe_hit="Some.App_abc")
        self.assertEqual([x["kind"] for x in reasons], ["write_redirected"])
        self.assertIn("run this installer from a terminal the Claude desktop app did not start", self.r.MESSAGE)

    def test_script_exit_codes(self):
        env = dict(os.environ, F4FORGE_HOME=str(self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local" / "F4F"),
                   LOCALAPPDATA=str(self.lad))
        p = subprocess.run([sys.executable, "-I", str(ROOT / "src" / "f4forge" / "redirect.py")], env=env,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertEqual(len(p.stderr.strip().splitlines()), 1)
        self.assertIn("did not start", p.stderr)
        self.assertFalse((self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local" / "F4F").exists())

    @unittest.skipUnless(sys.platform == "win32" and shutil.which("powershell"), "Windows PowerShell installer test")
    def test_installer_stops_before_writing(self):
        home_ = self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local" / "Fallout4Forge"
        env = dict(os.environ, F4FORGE_HOME=str(home_), LOCALAPPDATA=str(self.lad))
        p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "Install.ps1"),
                            "-SkipTests", "-SkipTools", "-NoAgentIntegration", "-NoPath"],
                           env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        lines = [x for x in (p.stdout + p.stderr).splitlines() if x.strip() and not x.startswith("==")]
        self.assertEqual(len(lines), 1, lines)  # one clear line, no PowerShell error record
        self.assertIn("run this installer from a terminal the Claude desktop app did not start", lines[0])
        self.assertFalse(home_.exists())
        self.assertNotIn("== virtual environment", p.stdout)


class ReleaseContentsTests(unittest.TestCase):
    """Every repository file the agent docs, the README or the skill name ships in the release zip, which is
    `git archive` of the tracked files (scripts/release.py): it must exist, be tracked and not be export-ignored."""
    DOCS = ("AGENTS.md", "CLAUDE.md", "README.md", "skills/fallout4-forge/SKILL.md", "docs/RELEASE.md")
    LOCAL_ONLY = {"LOCAL.md", "lesson-inbox", ".venv"}
    DIRS = ("src", "tests", "scripts", "docs", "skills", "workers", ".github")

    def named(self) -> set[str]:
        out = set()
        for d in self.DOCS:
            p = ROOT / d
            if not p.is_file():
                continue
            for m in re.finditer(r"`([^`\s]+)`|^@(\S+)$", p.read_text(encoding="utf-8"), re.M):
                tok = (m.group(1) or m.group(2)).rstrip(".,:;").rstrip("/")
                if any(c in tok for c in "*<>{}|$%") or tok in self.LOCAL_ONLY:
                    continue
                if "/" in tok and tok.split("/")[0] in self.DIRS:
                    out.add(tok)
                elif "/" not in tok and "." in tok and (ROOT / tok).is_file():
                    out.add(tok)
        return out

    def test_documented_files_ship(self):
        names = self.named()
        for must in ("forge_mcp.py", "AGENTS.md", "docs/RELEASE.md", "scripts/release.py"):
            self.assertIn(must, names)
        missing = sorted(n for n in names if not (ROOT / n).exists())
        self.assertEqual(missing, [], "named in the docs but not in the tree")
        if not ((ROOT / ".git").exists() and shutil.which("git")):
            return  # an extracted release zip: what exists here is what shipped
        tracked = set(subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True,
                                     check=True).stdout.decode("utf-8").split("\0"))
        untracked = sorted(n for n in names if n not in tracked and not any(t.startswith(n + "/") for t in tracked))
        self.assertEqual(untracked, [], "named in the docs but not tracked, so not in the release zip")
        attrs = subprocess.run(["git", "-C", str(ROOT), "check-attr", "export-ignore", "--", *sorted(names)],
                               capture_output=True, text=True, check=True).stdout
        self.assertEqual([ln for ln in attrs.splitlines() if ln.endswith(": set")], [])


class InstallerDryRunTests(unittest.TestCase):
    """The documented installer under Windows PowerShell 5.1, as START-HERE.bat runs it, with the PSModulePath a
    pwsh 7 parent would leak cleared for the child (fleet rule). The dry run writes nothing."""

    @unittest.skipUnless(sys.platform == "win32" and shutil.which("powershell"), "Windows PowerShell 5.1 installer test")
    def test_dry_run_under_windows_powershell(self):
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-dry-"))
        try:
            env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
            env["F4FORGE_HOME"] = str(tmp / "home")
            p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "Install.ps1"),
                                "-DryRun"], env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(p.stderr.strip(), "")
            self.assertIn("Dry run: nothing will be changed.", p.stdout)
            venv_line = next(x for x in p.stdout.splitlines() if x.strip().startswith("venv:"))
            self.assertNotIn("NameError", p.stdout)
            self.assertRegex(venv_line, r"from .+python", venv_line)  # the base interpreter resolved, not an error
            self.assertFalse((tmp / "home").exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(sys.platform == "win32" and shutil.which("powershell"), "Windows PowerShell 5.1 installer test")
    def test_dry_run_leaves_codex_to_the_shared_folder(self):
        tmp = Path(tempfile.mkdtemp(prefix="f4forge-dry-"))
        prof = tmp / "prof"
        env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
        env.update(F4FORGE_HOME=str(tmp / "home"), USERPROFILE=str(prof))

        def skills() -> list[str]:
            p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "Install.ps1"),
                                "-DryRun"], env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual((p.returncode, p.stderr.strip()), (0, ""), p.stdout)
            return [x.split("skill:", 1)[1].strip() for x in p.stdout.splitlines() if str(prof) in x and "skill:" in x]
        try:
            old, shared = prof / ".codex" / "skills", prof / ".agents" / "skills"
            shutil.copytree(ROOT / "skills" / "fallout4-forge", old / "fallout4-forge")
            self.assertEqual(skills(), [f"{old}\\fallout4-forge (a previous copy is backed up)"])
            shared.mkdir(parents=True)
            self.assertEqual(skills(), [f"{old}\\fallout4-forge moves to the skill backup (Codex reads .agents\\skills)",
                                        f"{shared}\\fallout4-forge (a previous copy is backed up)"])
            write(old / "fallout4-forge" / "SKILL.md", "---\nname: something-else\n---\n")
            self.assertEqual(skills(), [f"{shared}\\fallout4-forge (a previous copy is backed up)"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RedirectStateTests(Base):
    """0.2.0: forge-home writers stop in a redirected process; the log is skipped; Roaming is probed too."""

    def setUp(self):
        super().setUp()
        from f4forge import redirect
        self.r = redirect
        self._saved = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "APPDATA")}
        self.lad = self.tmp / "Local"
        (self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local").mkdir(parents=True)
        (self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Roaming").mkdir(parents=True)
        self.roam = self.tmp / "Roaming"
        self.roam.mkdir()
        os.environ["LOCALAPPDATA"], os.environ["APPDATA"] = str(self.lad), str(self.roam)
        self._check = redirect.home_check
        redirect._BLOCK.clear()

    def tearDown(self):
        self.r.home_check = self._check
        self.r._BLOCK.clear()
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def _redirected(self):
        self.r.home_check = lambda home=None: {"redirected": True, "home": str(home),
                                                          "reasons": [{"kind": "write_redirected", "detail": "test"}]}

    def test_probe_roaming(self):
        mirror = self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Roaming"

        def virtual_mkdir(p: Path):
            p.mkdir()
            (mirror / p.name).mkdir()
        self.assertEqual(self.r.probe(self.lad, mkdir=virtual_mkdir, root=self.roam, area="Roaming"), "Some.App_abc")
        self.assertEqual(list(self.roam.iterdir()), [])
        self.assertIsNone(self.r.probe(self.lad, root=self.roam, area="Roaming"))

    def test_probe_home_is_exact_per_path(self):
        # A home below an unredirected subfolder (like %LOCALAPPDATA%\\Temp) probes clean; a home whose folder is
        # mirrored in the package LocalCache at the same relative path probes redirected.
        temp_home = self.lad / "Temp" / "case" / "home"
        (self.lad / "Temp" / "case").mkdir(parents=True)
        self.assertIsNone(self.r.probe_home(temp_home))
        mirror = self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local" / "Fallout4Forge"
        mirror.mkdir()
        home_ = self.lad / "Fallout4Forge"
        home_.mkdir()

        def virtual_mkdir(p: Path):
            p.mkdir()
            (mirror / p.name).mkdir()
        self.assertEqual(self.r.probe_home(home_, mkdir=virtual_mkdir), "Some.App_abc")
        self.assertEqual(list(home_.iterdir()), [])
        self.assertIsNone(self.r.probe_home(self.tmp / "outside"))

    def test_probe_cleans_folders_it_caused(self):
        mirror_root = self.lad / "Packages" / "Some.App_abc" / "LocalCache" / "Local"
        home_ = self.lad / "Fallout4Forge"
        home_.mkdir()

        def virtual_mkdir(p: Path):
            p.mkdir()
            (mirror_root / "Fallout4Forge" / p.name).mkdir(parents=True)  # redirection creates the parent too
        self.assertEqual(self.r.probe_home(home_, mkdir=virtual_mkdir), "Some.App_abc")
        self.assertFalse((mirror_root / "Fallout4Forge").exists())
        self.assertTrue(mirror_root.is_dir())

    def test_home_affected(self):
        self.assertTrue(self.r.home_affected(self.lad / "Fallout4Forge", [self.lad, self.roam]))
        self.assertTrue(self.r.home_affected(self.roam / "x", [self.lad, self.roam]))
        self.assertFalse(self.r.home_affected(self.tmp / "elsewhere", [self.lad, self.roam]))
        self.assertFalse(self.r.home_affected(self.tmp / "LocalX", [self.lad]))

    def test_config_set_stops_when_redirected(self):
        os.environ["F4FORGE_HOME"] = str(self.lad / "Fallout4Forge")
        self._redirected()
        code, out = run_cli("config", "--set", "tools_root=" + str(self.tmp))
        self.assertEqual(code, 2, out)
        self.assertIn("writes the forge home", out["error"])
        self.assertIn("did not start", out["fix"])
        self.assertFalse((self.lad / "Fallout4Forge").exists(), "nothing written: no config, no log")

    def test_home_outside_appdata_is_never_blocked(self):
        self._redirected()  # F4FORGE_HOME stays under self.tmp (outside both roots)
        code, out = run_cli("config", "--set", "tools_root=" + str(self.tmp))
        self.assertEqual(code, 0, out)
        self.assertTrue((Path(os.environ["F4FORGE_HOME"]) / "logs" / "f4forge.log").is_file())

    def test_read_only_command_runs_and_skips_log(self):
        os.environ["F4FORGE_HOME"] = str(self.lad / "Fallout4Forge")
        self._redirected()
        code, out = run_cli("facts")
        self.assertEqual(code, 0)
        self.assertFalse((self.lad / "Fallout4Forge").exists())


class ModInspectVortexTests(Base):
    """0.2.0 S02: an existing mod as input (folder, zip, staged Vortex mod) and Vortex ownership, read only."""

    def _staging(self):
        st = self.tmp / "staging"
        a = st / "Mod A"
        make_full_plugin(a / "ModA.esp")
        write(a / "meshes" / "a" / "thing.nif", b"x")
        write(a / "textures" / "a" / "thing_d.dds", b"x")
        write(a / "Scripts" / "ModAQuest.pex", b"x")
        write(a / "Scripts" / "Source" / "User" / "ModAQuest.psc", "ScriptName ModAQuest extends Quest\n")
        make_mcm(a / "MCM" / "Config" / "ModA")
        write(a / "ModA_SWAP.ini", "[Forms]\n0x00012345~ModA.esp|0x00067890~ModA.esp\n")
        b = st / "Mod B"
        write(b / "meshes" / "a" / "thing.nif", b"y")
        files = [{"relPath": "ModA.esp", "source": "Mod A"}, {"relPath": "meshes\\a\\thing.nif", "source": "Mod B"},
                 {"relPath": "textures\\a\\thing_d.dds", "source": "Mod A"}]
        write(self.game / "Data" / "vortex.deployment.json", json.dumps(
            {"deploymentMethod": "hardlink_activator", "stagingPath": str(st), "targetPath": str(self.game / "Data"),
             "files": files}))
        return st

    def test_vortex_status_owner_lost(self):
        self._staging()
        code, st = run_cli("vortex", "status")
        self.assertEqual(code, 0, st)
        self.assertEqual((st["manifests"][0]["method"], st["manifests"][0]["files"], st["staged_mods"]),
                         ("hardlink_activator", 3, 2))
        self.assertIn("hardlink", st["note"])
        code, ow = run_cli("vortex", "owner", "Data\\Meshes\\a\\THING.nif")
        self.assertEqual((code, ow["matches"][0]["mod"]), (0, "Mod B"))
        code, ow = run_cli("vortex", "owner", "nothing/here.nif")
        self.assertEqual((code, ow["count"]), (1, 0))
        code, lost = run_cli("vortex", "lost", "Mod A")
        self.assertEqual(lost["lost_to"]["Mod B"]["files"], 1)
        code, mods = run_cli("vortex", "mods", "--filter", "mod a")
        self.assertEqual([m["mod"] for m in mods["mods"]], ["Mod A"])
        self.assertEqual(mods["mods"][0]["plugins"], ["ModA.esp"])

    def test_mod_inspect_staged_mod(self):
        self._staging()
        code, r = run_cli("mod", "inspect", "Mod A")
        self.assertEqual(code, 0, r)
        self.assertEqual(r["kind"], "vortex")
        self.assertEqual([p["name"] for p in r["plugins"]], ["ModA.esp"])
        self.assertEqual(r["plugins"][0]["missing_masters"], [])
        for cat in ("meshes", "textures", "scripts_pex", "scripts_psc", "mcm", "plugins"):
            self.assertIn(cat, r["categories"])
        self.assertEqual(r["configs"]["checked"], 2, r["configs"])  # the MCM folder and the _SWAP.ini
        self.assertEqual(r["vortex"]["lost_to"]["Mod B"]["files"], 1)

    def test_mod_inspect_folder_wrapper_missing_master_and_fomod_zip(self):
        import zipfile
        src = self.tmp / "dl" / "Wrapped" / "Data"
        make_full_plugin(src / "Needs.esp", masters=("Fallout4.esm", "NotInstalled.esm"))
        write(src.parent / "fomod" / "ModuleConfig.xml",
              "<config><moduleName>Wrapped</moduleName><requiredInstallFiles>"
              "<folder source=\"Data\" destination=\"\"/></requiredInstallFiles>"
              "<installSteps order=\"Explicit\"><installStep name=\"Main\"><optionalFileGroups order=\"Explicit\">"
              "<group name=\"Pick\" type=\"SelectExactlyOne\"><plugins order=\"Explicit\">"
              "<plugin name=\"One\"><description/><typeDescriptor><type name=\"Optional\"/></typeDescriptor></plugin>"
              "</plugins></group></optionalFileGroups></installStep></installSteps></config>")
        code, r = run_cli("mod", "inspect", str(src.parent))
        self.assertEqual(r["data_root"], "Data/")
        self.assertEqual(code, 1, r)
        self.assertEqual(r["plugins"][0]["missing_masters"], ["NotInstalled.esm"])
        self.assertEqual(r["fomod"]["module_name"], "Wrapped")
        self.assertEqual(r["fomod"]["steps"][0]["groups"][0]["options"], ["One"])
        z = self.tmp / "Wrapped.zip"
        with zipfile.ZipFile(z, "w") as zf:
            for p in src.parent.rglob("*"):
                if p.is_file():
                    zf.write(p, p.relative_to(src.parent).as_posix())
        code, rz = run_cli("mod", "inspect", str(z))
        self.assertEqual((rz["kind"], rz["fomod"]["module_name"]), ("zip", "Wrapped"))
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("f4f-inspect-*/Data/Needs.esp")), "temp unpack removed")


class IndexFindTests(Base):
    """0.2.0: records find --index filters by type before the limit (it used to cut first, then filter)."""

    def test_type_filter_before_limit(self):
        rows = [{"edid": f"Kw10mm{i}", "formkey": f"{i:06X}:Fallout4.esm", "type": "KYWD", "winning": "Fallout4.esm"}
                for i in range(60)]
        rows.append({"edid": "Weap10mm", "formkey": "0000FF:Fallout4.esm", "type": "WEAP", "winning": "Fallout4.esm"})
        write(Path(os.environ["F4FORGE_HOME"]) / "index" / "records.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        code, out = run_cli("records", "find", "--index", "--edid", "10mm", "--type", "WEAP", "--limit", "5")
        self.assertEqual((code, out["count"]), (0, 1), out)
        self.assertEqual(out["results"][0]["edid"], "Weap10mm")


class PatchPlanTests(Base):
    """0.2.0 S03: records patch plans are validated before the worker runs; Bash tags are read like Wrye Bash."""

    def test_plan_validation(self):
        from f4forge import patchplan
        good = {"schema": patchplan.SCHEMA, "operations": [
            {"op": "override", "formkey": "004822:Fallout4.esm", "set": {"BaseDamage": 24, "Data.Flags": "A, B"}},
            {"op": "new", "type": "KYWD", "edid": "My_Kw"},
            {"op": "override", "formkey": "18DFED:Fallout4.esm",
             "add": {"Entries": [{"Level": 5, "Reference": "000800:My.esp", "Count": 1}]}},
            {"op": "edit", "edid": "My_Kw", "remove": {"Keywords": ["000801:My.esp"]}}]}
        self.assertEqual(patchplan.validate(good), [])
        self.assertEqual(patchplan.plugins_named(good), ["Fallout4.esm", "My.esp"])
        bad = {"schema": "x", "operations": [{"op": "override", "formkey": "4822:Fallout4"},
                                             {"op": "new", "type": "TOOLONG", "edid": "bad id"},
                                             {"op": "edit"}, {"op": "override", "formkey": "004822:Fallout4.esm",
                                                              "add": {"Keywords": [12]}}, {"op": "drop"}]}
        errs = patchplan.validate(bad)
        self.assertGreaterEqual(len(errs), 6, errs)
        self.assertTrue(any("schema" in e["message"] for e in errs))
        plan_file = write(self.tmp / "bad.json", json.dumps(bad))
        code, out = run_cli("records", "patch", str(plan_file), "--check")
        self.assertEqual((code, out["ok"]), (1, False))

    def test_an_override_plan_reads_the_whole_load_order(self):
        from unittest import mock
        from f4forge import patchplan, records
        asked = []
        plans = {"override": {"op": "override", "formkey": "004822:Fallout4.esm", "set": {"BaseDamage": 24}},
                 "new": {"op": "new", "type": "KYWD", "edid": "X"}}
        for name, op in plans.items():
            plan = write(self.tmp / f"{name}.json", json.dumps({"schema": patchplan.SCHEMA, "operations": [op]}))
            with mock.patch.object(records, "base_request", side_effect=lambda root, plugins: asked.append(plugins) or {}), \
                    mock.patch.object(records, "call", return_value={"ok": True}):
                run_cli("records", "patch", str(plan), "--target", str(self.tmp / "Out.esp"), "--no-validate")
        self.assertEqual(asked[0], None, "the winning record was not looked for")

    def test_patch_target_never_in_data(self):
        from f4forge import patchplan
        plan = write(self.tmp / "p.json", json.dumps({"schema": patchplan.SCHEMA, "operations": [
            {"op": "new", "type": "KYWD", "edid": "X"}]}))
        code, out = run_cli("records", "patch", str(plan), "--target", str(self.game / "Data" / "Evil.esp"))
        self.assertEqual(code, 2, out)
        self.assertIn("never writes plugins there", out["error"])

    def test_bash_tags_header_bashtags_and_loot(self):
        from f4forge import bashtags
        d = self.game / "Data"
        hdr = make_plugin(1.0, 131, 1, 0, ("Fallout4.esm",))
        # rewrite the SNAM description of a synthetic plugin: easiest is a plugin whose header carries one
        write(d / "Tagged.esp", hdr)
        write(d / "BashTags" / "Tagged.txt", "Relev,Delev\n")
        loot = write(self.tmp / "masterlist.yaml",
                     "plugins:\n  - name: 'Tagged.esp'\n    tag: [ -Relev ]\n  - name: 'Other.esp'\n    tag:\n      - Delev\n"
                     "  - name: 'Other2\\.esp'\n    tag: [ Delev ]\n")
        write(d / "Other.esp", hdr)
        tags = bashtags.tags_for(self.game, ["Tagged.esp", "Other.esp", "MyMod.esp"], loot_files=[loot])
        self.assertEqual(tags.get("tagged.esp"), {"Relev", "Delev"})  # Wrye Bash applies the BashTags file after LOOT, so it wins
        self.assertEqual(tags.get("other.esp"), {"Delev"})
        self.assertNotIn("mymod.esp", tags)


class PatchWorkerTests(WorkerTests):
    """records patch and merge-leveled through the real worker, on plugins the worker itself writes."""
    # WorkerTests supplies the setup; its own tests already ran there.
    test_worker_new_agrees_with_python_reader = None
    test_spriggit_roundtrip_of_worker_plugin = None

    def _patch(self, target, ops, lo):
        from f4forge import records
        r = records.call({"verb": "patch", "data_folder": str(self.tmp), "load_order": lo, "target": str(self.tmp / target),
                          "operations": ops})
        self.assertTrue(r["ok"], r)
        return r

    @unittest.skipUnless(_worker_ready(), "records worker not built (f4forge worker build)")
    def test_patch_and_leveled_merge(self):
        from f4forge import records
        base = [{"op": "new", "type": "MISC", "edid": f"Item{c}"} for c in "ABCD"]
        base.append({"op": "new", "type": "LVLI", "edid": "LL_Test",
                     "add": {"Entries": [{"Level": 1, "Reference": f"{0x800 + i:06X}:LLBase.esm", "Count": 1} for i in range(3)]}})
        base.append({"op": "edit", "edid": "ItemA", "set": {"Value": 7, "Weight": 1.5}})
        r = self._patch("LLBase.esm", base, [])
        ll = next(x for x in r["results"] if x["editor_id"] == "LL_Test")["formkey"]
        self.assertTrue(plugin.read_header(self.tmp / "LLBase.esm")["records"] >= 5)
        ref = lambda i: f"{0x800 + i:06X}:LLBase.esm"  # noqa: E731
        self._patch("Add.esp", [{"op": "override", "formkey": ll,
                                 "add": {"Entries": [{"Level": 1, "Reference": ref(3), "Count": 1}]}}], ["LLBase.esm"])
        self._patch("Del.esp", [{"op": "override", "formkey": ll, "remove": {"Entries": [{"Reference": ref(1)}]}}],
                    ["LLBase.esm"])
        lo = ["LLBase.esm", "Add.esp", "Del.esp"]

        def merge(**extra):
            out = self.tmp / "Merged.esp"
            if out.exists():
                out.unlink()
            return records.call({"verb": "merge-leveled", "data_folder": str(self.tmp), "load_order": lo,
                                 "target": str(out), **extra})
        plain = merge()
        self.assertEqual(plain["merged"], 1, plain)
        self.assertEqual(sorted(plain["results"][0]["refs"]), sorted([ref(0), ref(1), ref(2), ref(3)]))  # Del untagged
        tagged = merge(delev=["Del.esp"])
        self.assertEqual(sorted(tagged["results"][0]["refs"]), sorted([ref(0), ref(2), ref(3)]))
        allm = merge(mode="all")
        self.assertEqual(sorted(allm["results"][0]["refs"]), sorted([ref(0), ref(2), ref(3)]))
        v = records.call({"verb": "validate", "data_folder": str(self.tmp), "load_order": lo, "target": str(self.tmp / "Merged.esp")})
        self.assertTrue(v["ok"], v)
        # Relev: a plugin that raises the level of entry 0 (remove + add in one operation) wins that change only
        # when tagged Relev; Add.esp's addition is kept either way.
        self._patch("Rel.esp", [{"op": "override", "formkey": ll, "remove": {"Entries": [{"Reference": ref(0)}]},
                                 "add": {"Entries": [{"Level": 9, "Reference": ref(0), "Count": 1}]}}], ["LLBase.esm"])
        lo[:] = ["LLBase.esm", "Rel.esp", "Add.esp"]
        untagged = merge()  # without Relev the level change is ignored and the winner (Add.esp) is already right
        self.assertEqual((untagged["merged"], untagged["already_consistent"]), (0, 1), untagged)
        relev = merge(relev=["Rel.esp"])
        levels = dict(zip(relev["results"][0]["refs"], relev["results"][0]["levels"]))
        self.assertEqual((levels[ref(0)], ref(3) in levels), (9, True), relev)


class VerifierFixTests(RedirectStateTests):
    """Regressions from the S01-S03 review: doctor and tools pin use the per-home check, bad plan files and
    archives are named failures, \\\\?\\ paths cannot slip past the patch-target guard, FOMOD option folders count."""
    # RedirectStateTests supplies the setup; its own tests already ran there.
    test_probe_roaming = None
    test_probe_home_is_exact_per_path = None
    test_probe_cleans_folders_it_caused = None
    test_home_affected = None
    test_config_set_stops_when_redirected = None
    test_home_outside_appdata_is_never_blocked = None
    test_read_only_command_runs_and_skips_log = None


    def test_doctor_uses_home_check(self):
        os.environ["F4FORGE_HOME"] = str(self.lad / "Fallout4Forge")
        self._redirected()
        code, out = run_cli("doctor")
        self.assertTrue(out["home"]["redirect"]["redirected"])
        self.assertIn("fix", out["home"]["redirect"])

    def test_tools_pin_is_gated(self):
        from f4forge import tools
        from f4forge.util import ForgeError
        os.environ["F4FORGE_HOME"] = str(self.lad / "Fallout4Forge")
        self._redirected()
        lock = tools.load_lock()
        tid = next(t["id"] for t in lock["tools"] if t["kind"] == "github_release")
        with self.assertRaises(ForgeError) as cm:
            tools.pin(tid)
        self.assertIn("tools pin", str(cm.exception))

    def test_check_on_missing_or_broken_plan(self):
        code, out = run_cli("records", "patch", str(self.tmp / "nope.json"), "--check")
        self.assertEqual((code, out["ok"]), (1, False))
        broken = write(self.tmp / "broken.json", "{not json")
        code, out = run_cli("records", "patch", str(broken), "--check")
        self.assertEqual((code, out["ok"]), (1, False))
        self.assertIn("cannot read the plan", out["errors"][0]["message"])

    def test_corrupt_zip_is_a_named_failure(self):
        bad = write(self.tmp / "bad.zip", b"this is not a zip")
        code, out = run_cli("mod", "inspect", str(bad))
        self.assertEqual(code, 2, out)
        self.assertIn("cannot unpack", out["error"])

    def test_guard_sees_through_extended_paths(self):
        from f4forge import patchplan
        plan = write(self.tmp / "p.json", json.dumps({"schema": patchplan.SCHEMA, "operations": [
            {"op": "new", "type": "KYWD", "edid": "X"}]}))
        if os.name == "nt":
            sneaky = "\\\\?\\" + str((self.game / "Data" / "Evil.esp").resolve())
            code, out = run_cli("records", "patch", str(plan), "--target", sneaky)
            self.assertEqual(code, 2, out)
            self.assertIn("never writes plugins there", out["error"])

    def test_fomod_option_folders_are_counted(self):
        src = self.tmp / "FomodTree"
        write(src / "fomod" / "ModuleConfig.xml", "<config><moduleName>T</moduleName></config>")
        write(src / "Core" / "Meshes" / "a.nif", b"x")
        make_full_plugin(src / "Option A" / "Data" / "Opt.esp")
        write(src / "Option B" / "Textures" / "b_d.dds", b"x")
        code, out = run_cli("mod", "inspect", str(src))
        self.assertEqual([p["name"] for p in out["plugins"]], ["Opt.esp"], out["categories"])
        self.assertIn("meshes", out["categories"])
        self.assertIn("textures", out["categories"])


XEDIT_LOG = """[00:05] Background Loader: finished
[Undeleting and Disabling References done]  Processed Records: 22, Undeleted Records: 1, Elapsed Time: 00:00
Removing: dn_HasMaterial_ColorOnyx [KYWD:0024A0D6]
Removing: GRUP Top "KYWD"
[Removing "Identical to Master" records done]  Processed Records: 22, Removed Records: 2, Elapsed Time: 00:00
[Undeleting and Disabling References done]  Processed Records: 20, Undeleted Records: 0, Elapsed Time: 00:00
[Removing "Identical to Master" records done]  Processed Records: 20, Removed Records: 0, Elapsed Time: 00:00

LOOT Masterlist Entries

  - name: 'x.esl'
    dirty:
      - <<: *quickClean
        crc: 0x124D7386
        util: 'FO4Edit'
        itm: 2
        udr: 1
    clean:
      - crc: 0x13DD3C39
        util: 'FO4Edit v4.1.5f'

[00:00] Quick Clean mode finished.
"""


class XEditTests(Base):
    """0.2.0 S04: FO4Edit quick clean runs on a sandbox copy; the log and LOOT's dirty list are read correctly."""

    def test_parse_log(self):
        from f4forge import xedit
        r = xedit.parse_log(XEDIT_LOG)
        self.assertEqual((r["itm_removed"], r["udr_undeleted"], r["finished"]), (2, 1, True))
        self.assertEqual(r["removed"], ["dn_HasMaterial_ColorOnyx [KYWD:0024A0D6]"])
        self.assertEqual(r["loot"], {"itm": 2, "udr": 1, "clean_crc": "0x13DD3C39"})
        self.assertFalse(xedit.parse_log("crashed")["finished"])

    def test_sandbox_copies_target_and_links_masters(self):
        from f4forge import xedit
        d = self.game / "Data"
        make_full_plugin(d / "Dirty.esp", masters=("Fallout4.esm", "DLCCoast.esm"))
        sb, info = xedit._sandbox(d / "Dirty.esp", self.game)
        try:
            self.assertEqual(sorted(info["masters"]), ["DLCCoast.esm", "Fallout4.esm"])
            self.assertEqual(os.stat(sb / "Data" / "Dirty.esp").st_nlink, 1, "the target must be a copy")
            self.assertFalse(os.path.samefile(sb / "Data" / "Dirty.esp", d / "Dirty.esp"))
            for m in ("Fallout4.esm", "DLCCoast.esm"):
                self.assertTrue((sb / "Data" / m).is_file())
            # official masters load implicitly; plugins.txt names only the rest and the target
            self.assertEqual((sb / "plugins.txt").read_text(encoding="utf-8").split(), ["*Dirty.esp"])
        finally:
            shutil.rmtree(sb, ignore_errors=True)

    def test_clean_dry_run_and_dirty_report(self):
        import zlib
        d = self.game / "Data"
        code, plan = run_cli("xedit", "clean", "MyMod.esp")
        self.assertEqual((code, plan["dry_run"], plan["masters"]), (0, True, ["Fallout4.esm"]))
        from f4forge import xedit
        crc = zlib.crc32((d / "MyMod.esp").read_bytes()) & 0xFFFFFFFF
        ml = write(self.tmp / "masterlist.yaml", "plugins:\n"
                   f"  - name: 'MyMod.esp'\n    dirty:\n      - crc: 0x{crc:08X}\n        util: x\n        itm: 3\n        udr: 1\n"
                   "  - name: 'ccTest-Thing.esl'\n    clean:\n      - crc: 0x1\n        util: x\n")
        os.environ["FALLOUT4_APPDATA"] = str(self.tmp / "appdata")
        write(self.tmp / "appdata" / "plugins.txt", "*MyMod.esp\n")
        r = xedit.dirty(self.game, loot_files=[ml])
        self.assertEqual([(x["plugin"], x["itm"], x["udr"]) for x in r["dirty"]], [("MyMod.esp", 3, 1)])


class FrameworkBuildTests(Base):
    """0.2.0 S05: RobCo Patcher, Base Object Swapper and MCM files from one plan, checked by the forge's validators."""

    PLAN = {"schema": "f4forge-framework-plan/1", "mod": "T",
            "robco": [{"folder": "weapon", "file": "T.ini", "comment": "tune",
                       "patches": [{"filterByWeapons": ["Fallout4.esm|4822"], "attackDamage": 25,
                                    "keywordsToAdd": ["Fallout4.esm|3D40B", "Fallout4.esm|3D40C"]}]}],
            "bos": {"file": "T_SWAP.ini", "forms": [{"orig": "0x4822~Fallout4.esm", "swap": ["0x800~T.esp", "0x801~T.esp"],
                                                     "transforms": "NONE", "chance": "chanceR(50)"}],
                    "transforms": [{"orig": "0x1234~Fallout4.esm", "transforms": "scale(1.2)", "chance": "NONE"}],
                    "filtered": [{"section": "Forms", "filter": ["DiamondCityLocation"],
                                  "rules": [{"orig": "0x4822~Fallout4.esm", "swap": "0x800~T.esp"}]}]},
            "mcm": {"modName": "T", "displayName": "T Menu", "pluginRequirements": ["T.esp"], "pages": [
                {"name": "General", "settings": [
                    {"type": "switcher", "id": "bEnabled", "section": "Main", "text": "On", "default": True},
                    {"type": "slider", "id": "fScale", "section": "Main", "text": "Scale", "min": 0, "max": 2,
                     "step": 0.1, "default": 1},
                    {"type": "dropdown", "id": "iMode", "section": "Main", "text": "Mode", "options": ["A", "B"]}]},
                {"name": "Keys", "settings": [{"type": "hotkey", "id": "ToggleKey", "text": "Toggle",
                                               "action": {"type": "CallFunction", "form": "T.esp|800", "function": "Go"}}]}]}}

    def test_build_and_validate(self):
        plan = write(self.tmp / "plan.json", json.dumps(self.PLAN))
        out = self.tmp / "data"
        code, r = run_cli("framework", "build", str(plan), "--out", str(out))
        self.assertEqual(code, 0, r)
        self.assertEqual([x["kind"] for x in r["results"]], ["robco", "bos", "mcm"])
        self.assertTrue(all(x["ok"] and not x["errors"] for x in r["results"]), r["results"])
        ini = (out / "F4SE" / "Plugins" / "RobCo_Patcher" / "weapon" / "T.ini").read_text(encoding="utf-8")
        self.assertIn("filterByWeapons=Fallout4.esm|4822:attackDamage=25:keywordsToAdd=Fallout4.esm|3D40B,Fallout4.esm|3D40C", ini)
        swap = (out / "T_SWAP.ini").read_text(encoding="utf-8")
        self.assertIn("0x4822~Fallout4.esm|0x800~T.esp,0x801~T.esp|NONE|chanceR(50)", swap)
        self.assertIn("[Transforms]\n0x1234~Fallout4.esm|scale(1.2)|NONE", swap)
        self.assertIn("[Forms|DiamondCityLocation]", swap)
        cfg = json.loads((out / "MCM" / "Config" / "T" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual([p["pageDisplayName"] for p in cfg["pages"]], ["General", "Keys"])
        self.assertEqual(cfg["pages"][0]["content"][1]["valueOptions"],
                         {"sourceType": "ModSettingFloat", "min": 0, "max": 2, "step": 0.1})
        self.assertEqual((out / "MCM" / "Config" / "T" / "settings.ini").read_text(encoding="utf-8"),
                         "[Main]\nbEnabled=1\nfScale=1.000000\niMode=0\n")
        kb = json.loads((out / "MCM" / "Config" / "T" / "keybinds.json").read_text(encoding="utf-8"))
        self.assertEqual(kb["keybinds"][0]["id"], "ToggleKey")

    def test_plan_errors_and_data_guard(self):
        from f4forge import fwbuild
        bad = {"schema": "f4forge-framework-plan/1", "robco": [{"folder": "nope", "file": "../x.ini", "patches": []}],
               "bos": {"file": "x.ini", "forms": [{"orig": "a"}]}, "mcm": {"modName": "", "settings": [{"type": "slider"}]}}
        self.assertGreaterEqual(len(fwbuild.validate_plan(bad)), 6, fwbuild.validate_plan(bad))
        plan = write(self.tmp / "plan.json", json.dumps(self.PLAN))
        code, r = run_cli("framework", "build", str(plan), "--out", str(self.game / "Data"))
        self.assertEqual(code, 2, r)
        self.assertIn("never writes", r["error"])


class FomodPlanTests(Base):
    """0.2.0 S06: FOMOD from a plan, and the installer engine (defaults, flags, visibility, conditional installs)."""

    PLAN = {"schema": "f4forge-fomod-plan/1", "name": "T", "version": "1.0",
            "required": [{"source": "Core/", "destination": ""}],
            "steps": [{"name": "S1", "groups": [
                {"name": "G1", "type": "SelectAny", "options": [
                    {"name": "Alpha", "files": [{"source": "Opt/Alpha/", "destination": ""}], "flags": {"a": "On"}},
                    {"name": "Beta", "type": "Recommended", "files": [{"source": "Opt/Beta/", "destination": ""}]}]},
                {"name": "G2", "type": "SelectExactlyOne", "options": [
                    {"name": "Low", "type": "Recommended", "flags": {"q": "low"}},
                    {"name": "High", "flags": {"q": "high"}}]}]},
                {"name": "S2", "visible": {"flags": {"a": "On"}}, "groups": [
                    {"name": "G3", "type": "SelectAll", "options": [
                        {"name": "Gamma", "files": [{"source": "Opt/Gamma/g.txt", "destination": "Docs/g.txt"}]}]}]}],
            "conditional": [{"flags": {"q": "high"}, "files": [{"source": "Opt/HQ/", "destination": "textures"}]},
                            {"operator": "Or", "flags": {"a": "On", "q": "high"}, "files": [{"source": "Opt/Either.ini", "destination": "Either.ini"}]}]}

    def _src(self):
        s = self.tmp / "src"
        make_full_plugin(s / "Core" / "T.esp")
        write(s / "Opt" / "Alpha" / "Meshes" / "a.nif", b"a")
        write(s / "Opt" / "Beta" / "Meshes" / "b.nif", b"b")
        write(s / "Opt" / "Gamma" / "g.txt", "g")
        write(s / "Opt" / "HQ" / "t_d.dds", b"t")
        write(s / "Opt" / "Either.ini", "[A]\nx=1\n")
        return s

    def test_build_and_install_paths(self):
        plan = write(self.tmp / "plan.json", json.dumps(self.PLAN))
        code, r = run_cli("fomod", "build", str(plan), "--source", str(self._src()), "--out", str(self.tmp / "T.zip"))
        self.assertEqual(code, 0, r)
        code, d = run_cli("fomod", "test-install", str(self.tmp / "T.zip"))
        self.assertEqual(code, 0, d)
        self.assertEqual(sorted(d["files"]), ["Meshes/b.nif", "T.esp"])  # defaults: Recommended Beta, Low; S2 hidden
        self.assertEqual(d["decisions"][2], {"step": "S2", "skipped": "not visible"})
        code, d = run_cli("fomod", "test-install", str(self.tmp / "T.zip"), "--choose", "alpha", "--choose", "High")
        self.assertEqual(sorted(d["files"]), ["Docs/g.txt", "Either.ini", "Meshes/a.nif", "T.esp", "textures/t_d.dds"])
        self.assertEqual(d["flags"], {"a": "On", "q": "high"})
        self.assertEqual([p["name"] for p in d["inspect"]["plugins"]], ["T.esp"])
        # the package validates as a mod zip, and a folder build is the same tree
        code, v = run_cli("validate", str(self.tmp / "T.zip"))
        self.assertTrue(v["fomod"])
        code, r = run_cli("fomod", "build", str(plan), "--source", str(self._src()), "--out", str(self.tmp / "Tdir"))
        self.assertEqual(code, 0, r)
        self.assertTrue((self.tmp / "Tdir" / "fomod" / "ModuleConfig.xml").is_file())

    def test_plan_errors_and_missing_sources(self):
        from f4forge import fomod
        bad = {"schema": "f4forge-fomod-plan/1", "steps": [{"name": "S", "groups": [{"name": "G", "type": "Pick", "options": []}]}],
               "conditional": [{"flags": {}}]}
        self.assertGreaterEqual(len(fomod.validate_plan(bad)), 4, fomod.validate_plan(bad))
        plan = dict(self.PLAN, required=[{"source": "NotThere/", "destination": ""}])
        p = write(self.tmp / "plan.json", json.dumps(plan))
        code, r = run_cli("fomod", "build", str(p), "--source", str(self._src()), "--out", str(self.tmp / "X.zip"))
        self.assertEqual(code, 2, r)
        self.assertIn("NotThere", r["error"])

    def test_engine_on_hand_written_config(self):
        # Shapes common in published installers: nested dependencies, a fileDependency (unknowable here: unmet),
        # a NotUsable option that a selection cannot force, and SelectAtMostOne with nothing picked.
        from f4forge import fomod
        from f4forge.modinspect import _FolderZip
        root = self.tmp / "hand"
        write(root / "fomod" / "ModuleConfig.xml", """<config><moduleName>H</moduleName>
<installSteps order="Explicit"><installStep name="One"><optionalFileGroups order="Explicit">
 <group name="Pick" type="SelectAtMostOne"><plugins order="Explicit">
  <plugin name="Bad"><description/><files><file source="bad.txt" destination="bad.txt"/></files>
   <typeDescriptor><type name="NotUsable"/></typeDescriptor></plugin>
  <plugin name="Good"><description/><conditionFlags><flag name="g">1</flag></conditionFlags>
   <typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
 </plugins></group></optionalFileGroups></installStep></installSteps>
<conditionalFileInstalls><patterns>
 <pattern><dependencies operator="And"><flagDependency flag="g" value="1"/>
   <dependencies operator="Or"><fileDependency file="Missing.esp" state="Active"/><flagDependency flag="g" value="1"/></dependencies>
  </dependencies><files><file source="good.txt" destination="good.txt"/></files></pattern>
 <pattern><dependencies><fileDependency file="Missing.esp" state="Active"/></dependencies>
  <files><file source="bad.txt" destination="never.txt"/></files></pattern>
</patterns></conditionalFileInstalls></config>""")
        write(root / "bad.txt", "x")
        write(root / "good.txt", "y")
        none = fomod.install(_FolderZip(root), [])
        self.assertEqual(none["files"], {})
        picked = fomod.install(_FolderZip(root), ["Bad", "Good"])
        self.assertEqual(sorted(picked["files"]), ["good.txt"])


class McpServerTests(Base):
    """0.2.0 S07: MCP over stdio, tools generated from the parser, 2025 handshake and 2026 stateless requests."""

    def test_tools_from_parser(self):
        from f4forge import cli as C
        from f4forge import mcp_server as M
        ts = M.tools()
        names = {t["name"] for t in ts}
        cmds = set(M._commands(C.parser())) - M.SKIP
        self.assertEqual(names, {"f4forge_" + c.replace("-", "_") for c in cmds})
        by = {t["name"]: t for t in ts}
        self.assertTrue(by["f4forge_doctor"]["annotations"]["readOnlyHint"])
        self.assertTrue(by["f4forge_deploy"]["annotations"]["destructiveHint"])
        self.assertFalse(by["f4forge_records"]["annotations"]["destructiveHint"])
        rec = by["f4forge_records"]["inputSchema"]
        self.assertIn("merge-leveled", rec["properties"]["action"]["enum"])
        self.assertEqual(rec["properties"]["exclude"]["type"], "array")
        self.assertEqual(rec["required"], ["action"])
        self.assertEqual(len(M.tools("compact")), 2)

    def test_argv_mapping(self):
        from f4forge import mcp_server as M
        argv = M.argv_for("records", {"action": "merge-leveled", "target": "X.esp", "exclude": ["Bashed Patch, 0.esp", "Y.esp"],
                                      "no_validate": True, "limit": 5})
        self.assertEqual(argv[0], "records")
        self.assertEqual(argv[argv.index("--") + 1:], ["merge-leveled"])
        self.assertEqual(argv.count("--exclude"), 2)
        self.assertIn("--no-validate", argv)
        self.assertEqual(argv[argv.index("--limit") + 1], "5")
        with self.assertRaises(ValueError):
            M.argv_for("records", {"action": "find", "bogus": 1})

    def test_protocol_in_process(self):
        from f4forge import mcp_server as M
        srv = M.Server()
        init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2024-11-05", "capabilities": {}}})
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")
        newest = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}})
        self.assertEqual(newest["result"]["protocolVersion"], M.LEGACY_VERSIONS[0])
        self.assertIsNone(srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}}
        disc = srv.handle({"jsonrpc": "2.0", "id": 3, "method": "server/discover", "params": meta})
        self.assertIn("2026-07-28", disc["result"]["supportedVersions"])
        lst = srv.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": meta})
        self.assertEqual(lst["result"]["resultType"], "complete")
        bad = srv.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/list",
                          "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "1900-01-01"}}})
        self.assertEqual(bad["error"]["code"], -32022)
        self.assertEqual(srv.handle({"jsonrpc": "2.0", "id": 6, "method": "nope"})["error"]["code"], -32601)
        unk = srv.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "f4forge_x", "arguments": {}}})
        self.assertEqual(unk["error"]["code"], -32602)
        badargs = srv.handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                              "params": {"name": "f4forge_facts", "arguments": {"nope": 1}}})
        self.assertTrue(badargs["result"]["isError"])

    def test_capabilities_tools_pass_command_and_full(self):
        # 0.4.0: plain capabilities is the index; both MCP surfaces reach one command's entry and the full listing.
        import importlib.util
        from f4forge import mcp_server as M
        srv = M.Server()
        call = lambda a: srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",  # noqa: E731
                                     "params": {"name": "f4forge_capabilities", "arguments": a}})["result"]
        one = call({"command": "records"})["structuredContent"]
        self.assertEqual([c["command"] for c in one["commands"]], ["records"])
        full = call({"full": True})["structuredContent"]
        self.assertTrue(all("args" in c for c in full["commands"]))
        spec = importlib.util.spec_from_file_location("forge_mcp_bridge", ROOT / "forge_mcp.py")
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        res = bridge.tool_capabilities({"full": True})
        self.assertTrue(res["ok"], res)
        self.assertTrue(all("args" in c for c in res["data"]["commands"]))

    def test_stdio_subprocess_call(self):
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "f4forge_facts", "arguments": {"query": "ba2"}}},
                 "not json"]
        text = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines) + "\n"
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        p = subprocess.run([sys.executable, "-m", "f4forge", "mcp"], input=text, capture_output=True, text=True,
                           encoding="utf-8", env=env, timeout=300)
        out = [json.loads(ln) for ln in p.stdout.splitlines() if ln.strip()]
        self.assertEqual([o.get("id") for o in out], [1, 2, None], p.stderr)
        call = out[1]["result"]
        self.assertFalse(call["isError"])
        self.assertIn("facts", json.loads(call["content"][0]["text"]))
        self.assertEqual(out[2]["error"]["code"], -32700)


class ReviewFix2Tests(Base):
    """Regressions from the S04-S07 review: FOMOD traversal, xedit --out guard and own-tree timeout, MCP framing,
    argv injection, 0 values, nargs options, FOMOD plan fields, framework file names."""

    def test_fomod_traversal_is_rejected(self):
        import zipfile
        z = self.tmp / "evil.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("fomod/ModuleConfig.xml", """<config><moduleName>E</moduleName><requiredInstallFiles>
<file source="a.txt" destination="..\\\\..\\\\ESCAPED.txt"/><file source="a.txt" destination="C:\\\\ESCAPED_ABS.txt"/>
<file source="a.txt" destination="ok/a.txt"/><folder source="" destination=""/></requiredInstallFiles></config>""")
            zf.writestr("a.txt", "x")
            zf.writestr("../../ZIPSLIP.txt", "x")
        out = self.tmp / "o1" / "o2" / "out"
        code, r = run_cli("fomod", "test-install", str(z), "--out", str(out))
        self.assertEqual(code, 1, r)
        self.assertFalse(r["ok"])
        self.assertTrue(r["rejected"])
        self.assertIn("ok/a.txt", r["files"])
        self.assertFalse(any(".." in f or ":" in f for f in r["files"]), r["files"])
        self.assertFalse((self.tmp / "o1" / "ESCAPED.txt").exists())
        self.assertFalse((self.tmp / "o1" / "ZIPSLIP.txt").exists())
        from f4forge import guards
        for bad in ("../x", "C:/x", "\\\\server\\x", "/x", "a/../../x", ""):
            self.assertIsNone(guards.safe_relative(bad), bad)
        self.assertEqual(guards.safe_relative("Meshes\\\\a.nif"), "Meshes/a.nif")

    def test_xedit_out_guard(self):
        from f4forge import xedit
        from f4forge.util import ForgeError
        d = self.game / "Data"
        for out in (d / "Clean.esp", d / "MyMod.esp"):
            with self.assertRaises(ForgeError):
                xedit.clean("MyMod.esp", self.game, out=out, approve=True)
        src = make_full_plugin(self.tmp / "loose" / "Loose.esp")
        with self.assertRaises(ForgeError) as cm:
            xedit.clean(str(src), self.game, out=src, approve=True)
        self.assertIn("source plugin itself", str(cm.exception))

    def test_run_tree_timeout_stops_only_its_child(self):
        from f4forge import xedit
        t0 = __import__("time").time()
        r = xedit.run_tree([sys.executable, "-c", "import time; time.sleep(60)"], timeout=2)
        self.assertIn("timed out", r["error"])
        self.assertLess(__import__("time").time() - t0, 40)

    def test_mcp_framing_and_argv(self):
        import io as _io
        from f4forge import cli as C
        from f4forge import mcp_server as M
        out = _io.StringIO()
        M.serve(stdin=_io.StringIO('5\nnull\n"x"\n{"jsonrpc":"2.0","id":9,"method":"ping"}\n'), stdout=out)
        msgs = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([m.get("error", {}).get("code") for m in msgs[:3]], [-32600, -32600, -32600])
        self.assertEqual(msgs[3]["id"], 9)
        argv = M.argv_for("xedit", {"action": "clean", "plugin": "--approve"})
        ns = C.parser().parse_args(argv)
        self.assertFalse(ns.approve)
        self.assertEqual(ns.plugin, "--approve")
        self.assertEqual(C.parser().parse_args(M.argv_for("xedit", {"action": "clean", "plugin": "X", "timeout": 0})).timeout, 0)
        self.assertEqual(C.parser().parse_args(M.argv_for("validate", {"zip": "a.zip", "simulate": ["A", "B"]})).simulate, ["A", "B"])
        schema = next(t for t in M.tools() if t["name"] == "f4forge_validate")["inputSchema"]
        self.assertEqual(schema["properties"]["simulate"]["type"], "array")

    def test_fomod_plan_requires_names_and_sources(self):
        from f4forge import fomod
        plan = {"schema": fomod.PLAN_SCHEMA, "name": "T", "required": [{"destination": "x"}],
                "steps": [{"groups": [{"type": "SelectAny", "options": [{"name": "O", "files": [{"source": "a", "destination": "../x"}]}]}]},
                          {"name": "S2"}]}
        errs = fomod.validate_plan(plan)
        joined = " ".join(errs)
        for want in ("required: a file entry has no source", "step 1: no name", "step 1 group 1: no name",
                     "leaves the Data folder", "step 2: no groups"):
            self.assertIn(want, joined)

    def test_framework_names_cannot_escape(self):
        from f4forge import fwbuild
        plan = {"schema": fwbuild.SCHEMA, "bos": {"file": "C:evil_SWAP.ini", "forms": [{"orig": "a", "swap": "b"}]},
                "mcm": {"modName": "..", "settings": [{"type": "switcher", "id": "bX"}]},
                "robco": [{"folder": "weapon", "file": "..ini", "patches": [{"a": 1}]}]}
        errs = fwbuild.validate_plan(plan)
        self.assertTrue(any("bos" in e for e in errs) and any("mcm" in e for e in errs) and any("robco" in e for e in errs), errs)


class ReviewFix3Tests(Base):
    """Second review round: absolute/UNC FOMOD destinations are rejected (not re-rooted); malformed plans are
    reported, never crash; MCP params that are not objects are invalid params."""

    def test_absolute_and_unc_destinations_rejected(self):
        import zipfile
        z = self.tmp / "abs.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("fomod/ModuleConfig.xml", "<config><moduleName>A</moduleName><requiredInstallFiles>"
                        "<file source=\"a.esp\" destination=\"/abs/evil.esp\"/><file source=\"a.esp\" destination=\"\\evil.esp\"/>"
                        "<file source=\"a.esp\" destination=\"\\\\server\\share\\evil.esp\"/>"
                        "<file source=\"a.esp\" destination=\"good.esp\"/></requiredInstallFiles></config>")
            zf.writestr("a.esp", "x")
        code, r = run_cli("fomod", "test-install", str(z))
        self.assertFalse(r["ok"])
        self.assertEqual(r["files"], ["good.esp"])
        self.assertEqual(len(r["rejected"]), 3, r["rejected"])

    def test_malformed_plans_are_reported(self):
        from f4forge import fomod
        base = {"schema": fomod.PLAN_SCHEMA, "name": "T", "required": [{"source": "a"}]}
        cases = [dict(base, steps=[None]), dict(base, steps=[{"name": "S", "groups": [5]}]),
                 dict(base, required=5), dict(base, conditional="x"),
                 dict(base, conditional=[{"flags": "x", "files": [{"source": "a"}]}]),
                 dict(base, steps=[{"name": "S", "groups": [{"name": "G", "type": "SelectAny",
                                                              "options": [{"name": 7, "flags": "on"}]}]}]),
                 dict(base, required=[{"source": "a", "destination": 3}]), dict(base, author=5)]
        for plan in cases:
            errs = fomod.validate_plan(plan)
            self.assertTrue(errs, plan)
            p = write(self.tmp / "p.json", json.dumps(plan))
            code, out = run_cli("fomod", "check", str(p))
            self.assertEqual(code, 1, out)

    def test_mcp_non_object_params(self):
        from f4forge import mcp_server as M
        srv = M.Server()
        self.assertEqual(srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": 5})["error"]["code"], -32602)
        r = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "f4forge_facts", "arguments": [1]}})
        self.assertEqual(r["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
