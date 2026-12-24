"""Write paths: deploy/undeploy receipts, CKPE, plugins.txt, write guards, FOMOD/package validation, tools sync.
Synthetic fixtures only (Base points the game, home and My Games at a temp folder)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_f4forge import Base, _Server, make_dds, run_cli, write  # noqa: E402

from f4forge.util import ForgeError  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class WriteBase(Base):
    def project(self, name: str, files: dict | None = None, plugin: str | None = None) -> Path:
        root = self.tmp / name
        (root / "data").mkdir(parents=True, exist_ok=True)
        m = {"schema": 1, "name": name, "id": name, "version": "1.0.0", "kinds": [], "package": {},
             "requirements": [], "version_files": []}
        if plugin:
            m["plugin"] = {"name": plugin}
        (root / "f4forge.json").write_text(json.dumps(m), encoding="utf-8")
        for rel, data in (files or {}).items():
            write(root / "data" / rel, data)
        return root

    @property
    def data(self) -> Path:
        return self.game / "Data"

    @property
    def home(self) -> Path:
        return Path(os.environ["F4FORGE_HOME"])


# --- 1, 2, 3, 5, 7: deploy / undeploy ---------------------------------------------------------------

class DeployReceiptTests(WriteBase):
    def test_1_receipt_is_keyed_by_target_path_not_folder_name(self):
        from f4forge import deploy
        p = self.project("ModE", {"Textures/x.dds": b"OURS"})
        deploy.deploy(p, self.game, approve=True)
        other = self.tmp / "OtherInstall" / "Data"
        write(other / "Textures" / "x.dds", b"SOMEONE-ELSES")
        dry = deploy.deploy(p, self.game, to=str(other))
        self.assertEqual(dry["refused"], ["Textures/x.dds"], "a file in another Data folder is not ours")
        with self.assertRaises(ForgeError):
            deploy.deploy(p, self.game, approve=True, to=str(other))
        self.assertEqual((other / "Textures" / "x.dds").read_bytes(), b"SOMEONE-ELSES")
        # the game-Data receipt is intact: undeploy still removes our file there
        und = deploy.undeploy(p, self.game, approve=True)
        self.assertTrue(und["done"])
        self.assertFalse((self.data / "Textures" / "x.dds").exists())

    def test_1_legacy_receipt_is_migrated_when_its_target_matches(self):
        from f4forge import deploy
        p = self.project("Leg", {"Leg.esp": b"OURS"})
        write(self.data / "Leg.esp", b"OURS")
        legacy = self.home / "deploy" / "Leg-data.json"
        write(legacy, json.dumps({"project": "Leg", "target": str(self.data), "time": "x",
                                  "files": {"Leg.esp": {"sha256": sha(self.data / "Leg.esp")}}}))
        dry = deploy.deploy(p, self.game)
        self.assertEqual(dry["actions"], [{"file": "Leg.esp", "action": "same"}])
        und = deploy.undeploy(p, self.game, approve=True)
        self.assertTrue(und["done"])
        self.assertFalse((self.data / "Leg.esp").exists())
        self.assertFalse(legacy.exists())
        # a legacy receipt for a different target is not used
        write(self.data / "Leg.esp", b"FOREIGN")
        write(legacy, json.dumps({"project": "Leg", "target": str(self.tmp / "elsewhere" / "Data"), "time": "x",
                                  "files": {"Leg.esp": {"sha256": sha(self.data / "Leg.esp")}}}))
        self.assertEqual(deploy.deploy(p, self.game)["refused"], ["Leg.esp"])

    def test_2_update_changed_keeps_the_original_backup(self):
        from f4forge import deploy
        orig = (self.data / "MyMod.esp").read_bytes()
        p = self.project("ModA", {"MyMod.esp": b"OURS-1"})
        deploy.deploy(p, self.game, approve=True, force=True)
        (self.data / "MyMod.esp").write_bytes(b"CHANGED-BY-MANAGER")
        (p / "data" / "MyMod.esp").write_bytes(b"OURS-2")
        r = deploy.deploy(p, self.game, approve=True)
        self.assertEqual(r["actions"][0]["action"], "update-changed")
        deploy.undeploy(p, self.game, approve=True)
        self.assertEqual((self.data / "MyMod.esp").read_bytes(), orig)

    def test_3_mid_run_failure_keeps_a_receipt_for_what_was_written(self):
        from f4forge import deploy
        p = self.project("ModD", {"A.esp": b"A", "Zed": b"file"})
        (self.data / "Zed").mkdir()
        with self.assertRaises((ForgeError, OSError)):
            deploy.deploy(p, self.game, approve=True, force=True)
        self.assertTrue((self.data / "A.esp").is_file())
        self.assertEqual([x.name for x in self.data.iterdir() if "f4forge-tmp" in x.name], [])
        rec = json.loads(deploy._receipt_path("ModD", self.data).read_text(encoding="utf-8"))
        self.assertEqual(list(rec["files"]), ["A.esp"], "only what was written is owned")
        (self.data / "Zed").rmdir()
        self.assertEqual(deploy.deploy(p, self.game)["refused"], [], "its own file is not refused on rerun")

    def test_3_undeploy_keeps_skipped_entries(self):
        from f4forge import deploy
        orig = (self.data / "DLCCoast.esm").read_bytes()
        p = self.project("ModB", {"DLCCoast.esm": b"OURS", "New.esp": b"NEW"})
        deploy.deploy(p, self.game, approve=True, force=True)
        (self.data / "DLCCoast.esm").write_bytes(b"EDITED-LATER")
        r = deploy.undeploy(p, self.game, approve=True)
        self.assertEqual(r["skipped_changed"], ["DLCCoast.esm"])
        self.assertFalse((self.data / "New.esp").exists())
        again = deploy.undeploy(p, self.game)
        self.assertEqual([a["file"] for a in again["actions"]], [], again)
        self.assertEqual(again["skipped_changed"], ["DLCCoast.esm"], "the skipped entry and its backup are kept")
        rec = json.loads(Path(r["receipt_kept"]).read_text(encoding="utf-8"))
        self.assertEqual(Path(rec["files"]["DLCCoast.esm"]["backup"]).read_bytes(), orig)

    def test_5_restore_never_writes_through_a_hard_link(self):
        from f4forge import deploy
        orig = (self.data / "MyMod.esp").read_bytes()
        p = self.project("Lnk", {"MyMod.esp": b"OURS"})
        deploy.deploy(p, self.game, approve=True, force=True)
        staged = write(self.tmp / "staging" / "Some" / "MyMod.esp", b"OURS")
        (self.data / "MyMod.esp").unlink()
        os.link(staged, self.data / "MyMod.esp")  # a manager re-linked an identical file
        deploy.undeploy(p, self.game, approve=True)
        self.assertEqual((self.data / "MyMod.esp").read_bytes(), orig)
        self.assertEqual(staged.read_bytes(), b"OURS", "staging untouched")

    def test_7_plugins_txt_bytes_kept_and_enable_undone(self):
        from f4forge import deploy
        pt = write(self.tmp / "appdata" / "plugins.txt", b"*Caf\xe9.esp\r\n*Other.esp\r\n")
        p = self.project("PtMod", {"PtMod.esp": b"TES4"}, plugin="PtMod.esp")
        r = deploy.deploy(p, self.game, approve=True, enable_plugin=True)
        self.assertTrue(r["plugins_txt"]["changed"])
        self.assertEqual(pt.read_bytes(), b"*Caf\xe9.esp\r\n*Other.esp\r\n*PtMod.esp\r\n")
        deploy.undeploy(p, self.game, approve=True)
        self.assertEqual(pt.read_bytes(), b"*Caf\xe9.esp\r\n*Other.esp\r\n")
        # an inactive line the user had is put back as it was
        pt.write_bytes(b"# h\nPtMod.esp\n*Other.esp\n")
        deploy.deploy(p, self.game, approve=True, enable_plugin=True)
        self.assertIn(b"*PtMod.esp\n", pt.read_bytes())
        deploy.undeploy(p, self.game, approve=True)
        self.assertEqual(pt.read_bytes(), b"# h\nPtMod.esp\n*Other.esp\n")
        # already active: nothing to undo
        pt.write_bytes("*Café.esp\n*PtMod.esp\n".encode("utf-8"))
        deploy.deploy(p, self.game, approve=True, enable_plugin=True)
        deploy.undeploy(p, self.game, approve=True)
        self.assertEqual(pt.read_bytes(), "*Café.esp\n*PtMod.esp\n".encode("utf-8"))


# --- 4, 5, 3, 10: Creation Kit -----------------------------------------------------------------------

class CkTests(WriteBase):
    def setUp(self):
        super().setUp()
        self.staged = self.tmp / "ckpe"
        write(self.staged / "CKPE.dll", b"CKPE-NEW")
        write(self.staged / "ckpe_loader.exe", b"LOADER")
        patcher = mock.patch("f4forge.tools.tool_path", lambda tid, lock=None: self.staged)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_4_second_install_keeps_the_originals(self):
        from f4forge import ck
        write(self.game / "CKPE.dll", b"ORIGINAL-USER-FILE")
        ck.ckpe_install(self.game, True)
        ck.ckpe_install(self.game, True)
        ck.ckpe_uninstall(self.game, True)
        self.assertEqual((self.game / "CKPE.dll").read_bytes(), b"ORIGINAL-USER-FILE")
        self.assertFalse((self.game / "ckpe_loader.exe").exists())

    def test_5_install_never_writes_through_a_hard_link(self):
        from f4forge import ck
        stagefile = write(self.tmp / "staging" / "SomeMod" / "CKPE.dll", b"STAGED")
        os.link(stagefile, self.game / "CKPE.dll")
        ck.ckpe_install(self.game, True)
        self.assertEqual(stagefile.read_bytes(), b"STAGED")
        self.assertEqual((self.game / "CKPE.dll").read_bytes(), b"CKPE-NEW")

    def test_3_uninstall_keeps_skipped_entries(self):
        from f4forge import ck
        ck.ckpe_install(self.game, True)
        (self.game / "CKPE.dll").write_bytes(b"USER-EDIT")
        r = ck.ckpe_uninstall(self.game, True)
        self.assertEqual(r["skipped_changed"], ["CKPE.dll"])
        self.assertFalse((self.game / "ckpe_loader.exe").exists())
        again = ck.ckpe_uninstall(self.game, False)
        self.assertEqual(again["remove"], ["CKPE.dll"])

    def test_10_failed_creation_kit_run_is_exit_1(self):
        code, r = run_cli("ck", "previs", "--plugin", "MyMod.esp", "--approve")
        self.assertEqual(code, 1, r)
        self.assertFalse(r["ok"])


# --- 8, 9, 11, 12, 15: guards, FOMOD, package ---------------------------------------------------------

class GuardTests(WriteBase):
    def test_8_no_writer_reaches_into_the_game(self):
        src = self.tmp / "fsrc"
        write(src / "Data" / "x.esp", b"x")
        plan = write(self.tmp / "plan.json", json.dumps({"schema": "f4forge-fomod-plan/1", "name": "X",
                                                           "required": [{"source": "Data/", "destination": ""}]}))
        code, r = run_cli("fomod", "build", str(plan), "--source", str(src), "--out", str(self.data / "Injected"))
        self.assertEqual(code, 2, r)
        self.assertIn("workspace", r["fix"])
        self.assertFalse((self.data / "Injected").exists())
        code, r = run_cli("fomod", "test-install", str(src), "--out", str(self.data / "Sandbox"))
        self.assertEqual(code, 2, r)
        self.assertFalse((self.data / "Sandbox").exists())
        p = self.project("PkgMod", {"Meshes/a.nif": b"n"})
        code, r = run_cli("package", "--project", str(p), "--out", str(self.data / "dist"))
        self.assertEqual(code, 2, r)
        self.assertFalse((self.data / "dist").exists())
        code, r = run_cli("new", "IntoData", "--kind", "bos", "--out", str(self.data / "NewProj"))
        self.assertEqual(code, 2, r)
        self.assertFalse((self.data / "NewProj").exists())
        fw = write(self.tmp / "fw.json", json.dumps({"schema": "f4forge-framework-plan/1", "bos": {
            "file": "X_SWAP.ini", "forms": [{"orig": "0x1~Fallout4.esm", "swap": ["0x2~Fallout4.esm"]}]}}))
        code, r = run_cli("framework", "build", str(fw), "--out", str(self.game))
        self.assertEqual(code, 2, r)
        self.assertFalse((self.game / "X_SWAP.ini").exists())

    def test_9_options_stay_out_of_the_archives(self):
        q = self.project("OptMod", {"OptMod.esp": b"TES4", "meshes/main.nif": b"n", "Options/A/meshes/x.nif": b"n",
                                    "textures/main.dds": make_dds(4, 4, 1, 71),
                                    "Options/A/textures/x.dds": make_dds(4, 4, 1, 71)}, plugin="OptMod.esp")
        code, r = run_cli("package", "--project", str(q), "--archives", "--fomod")
        self.assertEqual(code, 0, r)
        self.assertEqual(r["archives"]["main"]["files"], 1)
        self.assertEqual(r["archives"]["textures"]["files"], 1)
        with zipfile.ZipFile(r["zip"]) as zf:
            self.assertIn("Options/A/meshes/x.nif", zf.namelist())
            from f4forge import fomod
            self.assertIn("meshes/x.nif", fomod.simulate(zf, ["A"])["files"])

    def test_11_validate_checks_destinations_and_entry_names(self):
        z = self.tmp / "evil.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("fomod/ModuleConfig.xml", '<config><moduleName>E</moduleName><requiredInstallFiles>'
                        '<folder source="Data" destination="..\\..\\Windows"/></requiredInstallFiles></config>')
            zf.writestr("Data/x.esp", b"x")
            zf.writestr("Data/y.esp:hidden", b"x")
            zf.writestr("Data/CON.esp", b"x")
        code, r = run_cli("validate", str(z))
        self.assertEqual(code, 1, r)
        msgs = " ".join(e["message"] for e in r["errors"])
        for needle in ("Windows", "y.esp:hidden", "CON.esp"):
            self.assertIn(needle, msgs)

    def test_12_reserved_names_and_trailing_dots_are_unsafe(self):
        from f4forge.guards import safe_relative
        for bad in ("CON", "Data/NUL.esp", "foo. ", "a/aux", "x/COM1.txt", "lpt9", "a./b", "dir /x"):
            self.assertIsNone(safe_relative(bad), bad)
        for good in ("Textures/console.dds", "CONTROL.esp", "a/b.c", "nul_mod/x.esp"):
            self.assertIsNotNone(safe_relative(good), good)
        z = self.tmp / "nul.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("fomod/ModuleConfig.xml", '<config><moduleName>N</moduleName><requiredInstallFiles>'
                        '<folder source="Data" destination=""/></requiredInstallFiles></config>')
            zf.writestr("Data/NUL", b"x")
            zf.writestr("Data/a.esp", b"x")
        out = self.tmp / "nulout"
        code, r = run_cli("fomod", "test-install", str(z), "--out", str(out))
        self.assertEqual(r["installed_files"], len([p for p in out.rglob("*") if p.is_file()]), r)
        self.assertIn("NUL", r["rejected"])

    def test_15_fomod_zip_is_deterministic_and_atomic(self):
        from f4forge import fomod
        plan = {"schema": "f4forge-fomod-plan/1", "name": "X", "required": [{"source": "Data/", "destination": ""}]}
        src = self.tmp / "fsrc"
        write(src / "Data" / "x.esp", b"x")
        a = self.tmp / "a.zip"
        fomod.build_package(plan, src, a)
        with mock.patch.object(sys, "platform", "linux"):
            b = self.tmp / "b.zip"
            fomod.build_package(plan, src, b)
        self.assertEqual(sha(a), sha(b))
        with zipfile.ZipFile(a) as zf:
            self.assertEqual({i.create_system for i in zf.infolist()}, {0})
        self.assertFalse(list(self.tmp.glob("*.tmp")))


# --- 13, 14, 16, 17: named failures, config, bump, MCM ----------------------------------------------

class NamedFailureTests(WriteBase):
    def assertNamed(self, code, r):
        self.assertEqual(code, 2, r)
        self.assertTrue(r.get("fix"), r)
        self.assertNotIn("internal error", r.get("error", ""))

    def test_13_user_errors_are_exit_2(self):
        for body in ({"schema": "f4forge-framework-plan/1", "robco": [1]},
                     {"schema": "f4forge-framework-plan/1",
                      "mcm": {"modName": "M", "settings": [{"type": "slider", "id": "fX", "default": "abc"}]}}):
            pp = write(self.tmp / "fw.json", json.dumps(body))
            self.assertNamed(*run_cli("framework", "build", str(pp), "--out", str(self.tmp / "fwout")))
        self.assertNamed(*run_cli("nexus", "mod", "abc"))
        zb = self.tmp / "badxml.zip"
        with zipfile.ZipFile(zb, "w") as zf:
            zf.writestr("fomod/ModuleConfig.xml", "<config><oops")
            zf.writestr("Data/a.esp", b"x")
        self.assertNamed(*run_cli("fomod", "test-install", str(zb)))
        self.assertNamed(*run_cli("validate", str(zb), "--simulate"))
        z2 = self.tmp / "clash.zip"
        with zipfile.ZipFile(z2, "w") as zf:
            zf.writestr("fomod/ModuleConfig.xml", '<config><moduleName>C</moduleName><requiredInstallFiles>'
                        '<folder source="Data" destination=""/></requiredInstallFiles></config>')
            zf.writestr("Data/textures", b"file")
            zf.writestr("Data/textures/a.dds", b"dds")
        code, r = run_cli("fomod", "test-install", str(z2))
        self.assertNamed(code, r)
        self.assertIn("textures", r["error"])
        self.assertIn("rename", r["fix"])

    def test_13_corrupt_receipt_and_removed_folder(self):
        from f4forge import deploy
        p = self.project("ModC", {"F4SE/Plugins/mcm.dll": b"OURS"})
        orig = (self.data / "F4SE" / "Plugins" / "mcm.dll").read_bytes()
        deploy.deploy(p, self.game, approve=True, force=True)
        shutil.rmtree(self.data / "F4SE")
        code, r = run_cli("undeploy", "--project", str(p), "--approve")
        self.assertEqual(code, 0, r)
        self.assertEqual((self.data / "F4SE" / "Plugins" / "mcm.dll").read_bytes(), orig)
        q = self.project("PtMod", {"PtMod.esp": b"TES4"})
        for name in ("PtMod-data.json", deploy._receipt_path("PtMod", self.data).name):
            rp = write(self.home / "deploy" / name, "{not json")
            self.assertNamed(*run_cli("deploy", "--project", str(q)))
            self.assertNamed(*run_cli("undeploy", "--project", str(q)))
            rp.unlink()

    def test_13_bad_material_json_is_a_failed_step_not_a_crash(self):
        pm = self.project("MatMod")
        write(pm / "source" / "materials" / "a.json", "{bad")
        code, r = run_cli("build", "--project", str(pm))
        self.assertEqual(code, 1, r)
        step = {s["step"]: s for s in r["steps"]}["materials"]
        self.assertEqual(step["status"], "failed")
        self.assertTrue(step["fix"])

    def test_14_config_stores_absolute_paths(self):
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.tmp)
        code, r = run_cli("config", "--set", "tools_root=" + os.path.join("rel", "tools"))
        self.assertEqual(code, 0, r)
        cfg = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
        self.assertTrue(Path(cfg["tools_root"]).is_absolute(), cfg)
        self.assertEqual(Path(cfg["tools_root"]), (self.tmp / "rel" / "tools").resolve())

    def test_16_bump_leaves_other_versions_alone(self):
        from f4forge.project import bump
        p = self.project("Bumpy")
        write(p / "README.txt", "Mod 1.0.0, needs F4SE 0.7.9 and Address Library 11.0.0 or 1.0.0.5. Now 1.0.0.\n")
        m = json.loads((p / "f4forge.json").read_text(encoding="utf-8"))
        m["version_files"] = [{"file": "README.txt"}]
        (p / "f4forge.json").write_text(json.dumps(m), encoding="utf-8")
        bump(p, "patch")
        self.assertEqual((p / "README.txt").read_text(encoding="utf-8"),
                         "Mod 1.0.1, needs F4SE 0.7.9 and Address Library 11.0.0 or 1.0.0.5. Now 1.0.1.\n")

    def test_17_mcm_mod_name_must_be_a_real_folder_name(self):
        from f4forge import fwbuild
        for name in (".", "..", "a.", "a ", "CON", "nul.x"):
            plan = {"schema": "f4forge-framework-plan/1",
                    "mcm": {"modName": name, "settings": [{"type": "switcher", "id": "bOn", "text": "On"}]}}
            self.assertTrue(fwbuild.validate_plan(plan), name)
        plan["mcm"]["modName"] = "My Mod.v2"
        self.assertEqual(fwbuild.validate_plan(plan), [])


# --- 3, 19 and the read-and-decide items: tools sync, mod inspect --------------------------------------

def _git(*argv, cwd=None):
    return subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git not on PATH")
class ToolsCloneTests(WriteBase):
    def setUp(self):
        super().setUp()
        from f4forge import tools
        self.T = tools
        self.repo = self.tmp / "upstream"
        self.repo.mkdir()
        _git("init", "-q", str(self.repo))
        _git("-C", str(self.repo), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x")
        self.head = _git("-C", str(self.repo), "rev-parse", "HEAD")
        self.root = self.tmp / "toolsroot"

    def lock(self, commit, folder="Demo"):
        return {"tools": [{"id": "demo", "kind": "git_clone", "url": str(self.repo), "folder": folder, "commit": commit}]}

    def test_3_failed_clone_leaves_nothing_unowned(self):
        r1 = self.T.sync(lock=self.lock("0" * 40), root=self.root, approve=True)
        self.assertEqual(len(r1["errors"]), 1)
        self.assertIn("checkout", r1["errors"][0]["error"])
        self.assertNotIn("advice.detachedHead", r1["errors"][0]["error"])
        r2 = self.T.sync(lock=self.lock(self.head), root=self.root, approve=True)
        self.assertEqual(r2["errors"], [])
        self.assertEqual(r2["installed"], ["demo"])

    def test_owned_clone_without_git_never_touches_an_enclosing_repo(self):
        outer = self.tmp / "outer"
        outer.mkdir()
        _git("init", "-q", str(outer))
        write(outer / "keep.txt", "outer file")
        _git("-C", str(outer), "add", "keep.txt")
        _git("-C", str(outer), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "o")
        outer_head = _git("-C", str(outer), "rev-parse", "HEAD")
        root = outer / "tools"
        self.T.sync(lock=self.lock(self.head), root=root, approve=True)
        self.T._rmtree(root / "Demo" / ".git")
        res = self.T.sync(lock=self.lock(self.head), root=root, approve=True)
        self.assertEqual(res["errors"], [], res)
        self.assertEqual(_git("-C", str(outer), "rev-parse", "HEAD"), outer_head)
        self.assertEqual((outer / "keep.txt").read_text(encoding="utf-8"), "outer file")
        self.assertTrue((root / "Demo" / ".git").exists())

    def test_moved_pin_removes_the_superseded_owned_folder(self):
        self.T.sync(lock=self.lock(self.head, "Demo 1.0"), root=self.root, approve=True)
        mine = write(self.root / "Mine 1.0" / "x.txt", "user")
        dry = self.T.sync(lock=self.lock(self.head, "Demo 1.1"), root=self.root, approve=False)
        self.assertEqual(dry["would_remove"], [{"id": "demo", "folder": "Demo 1.0"}])
        self.assertTrue((self.root / "Demo 1.0").is_dir())
        res = self.T.sync(lock=self.lock(self.head, "Demo 1.1"), root=self.root, approve=True)
        self.assertEqual(res["removed"], [{"id": "demo", "folder": "Demo 1.0"}], res)
        self.assertFalse((self.root / "Demo 1.0").exists())
        self.assertTrue((self.root / "Demo 1.1" / ".git").exists())
        self.assertEqual(mine.read_text(encoding="utf-8"), "user")


class ToolsDownloadTests(WriteBase):
    def setUp(self):
        super().setUp()
        from f4forge import tools
        self.T = tools
        self.www = self.tmp / "www"
        write(self.www / "big.bin", b"x" * 4096)
        self.server = _Server(self.www)
        self.addCleanup(self.server.close)

    def test_plain_http_is_refused_unless_local(self):
        with self.assertRaises(ForgeError) as cm:
            self.T.download("http://example.invalid/x.zip", self.tmp / "x.zip")
        self.assertIn("https", cm.exception.fix)
        self.assertEqual(self.T.download(self.server.url("big.bin"), self.tmp / "ok.bin"), 4096)

    def test_size_cap(self):
        with self.assertRaises(ForgeError):
            self.T.download(self.server.url("big.bin"), self.tmp / "cap.bin", max_bytes=1000)
        self.assertFalse((self.tmp / "cap.bin").exists())

    def test_pin_hashes_the_asset_the_new_tag_serves_not_a_cached_one(self):
        # DirectXTex ships texconv.exe under the same name in every release: a copy cached by an earlier pin must
        # not be hashed for the new tag (with GitHub's digest it was refused, without one it was pinned).
        served = write(self.www / "tool.exe", b"new release bytes")
        new = hashlib.sha256(served.read_bytes()).hexdigest()
        for digest in (f"sha256:{new}", None):
            write(self.home / "downloads" / "demo" / "tool.exe", b"old release bytes")
            lock_path = self.tmp / "lock.json"
            lock_path.write_text(json.dumps({"tools": [{
                "id": "demo", "kind": "github_release", "repo": "o/r", "tag": "v2", "folder": "Demo",
                "assets": [{"name": "tool.exe", "sha256": "0" * 64, "extract": False,
                            "url": self.server.url("tool.exe")}]}]}), encoding="utf-8")
            info = {"assets": [{"name": "tool.exe", "digest": digest}]}
            with mock.patch.object(self.T, "github_release_info", return_value=info):
                out = self.T.pin("demo", lock_path=lock_path, approve=True)
            self.assertEqual(out["assets"][0]["sha256"], new, digest)
            self.assertEqual(json.loads(lock_path.read_text(encoding="utf-8"))["tools"][0]["assets"][0]["sha256"],
                             new, digest)


class ModInspectTests(WriteBase):
    def test_zip_total_size_cap(self):
        from f4forge import modinspect
        z = self.tmp / "big.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("a.esp", b"x" * 5000)
        with mock.patch.object(modinspect, "MAX_UNPACKED", 1000):
            with self.assertRaises(ForgeError):
                modinspect.inspect(str(z), None)

    def test_unpacked_tree_drops_links_that_leave_it(self):
        from f4forge import modinspect
        root = self.tmp / "unpacked"
        write(root / "a.esp", b"x")
        outside = write(self.tmp / "secret" / "s.txt", "secret")
        try:
            os.symlink(outside, root / "link.txt")
            link = "link.txt"
        except (OSError, NotImplementedError):
            try:  # a directory junction needs no privilege on Windows
                import _winapi
                _winapi.CreateJunction(str(outside.parent), str(root / "junction"))
                link = "junction"
            except (ImportError, OSError, AttributeError):
                self.skipTest("neither a symlink nor a junction can be made here")
        removed = modinspect._drop_escapes(root)
        self.assertEqual(removed, [link])
        self.assertFalse(os.path.lexists(root / link))
        self.assertTrue(outside.is_file(), "the link's target is never touched")


# --- 6: installer PATH handling (functions taken from the scripts by AST; nothing else runs) --------------

def _ps():
    return shutil.which("powershell") or shutil.which("pwsh")


@unittest.skipUnless(os.name == "nt" and _ps(), "Windows PowerShell")
class InstallerScriptTests(unittest.TestCase):
    def run_fn(self, script: str, body: str) -> subprocess.CompletedProcess:
        ps = (f"$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ROOT / script}', [ref]$null, [ref]$null)\n"
              "$ast.FindAll({ param($a) $a -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true) |"
              " ForEach-Object { . ([scriptblock]::Create($_.Extent.Text)) }\n" + body)
        return subprocess.run([_ps(), "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                              timeout=120)

    def test_6_path_edit_keeps_kind_and_unexpanded_entries(self):
        import winreg
        sub = f"Software\\F4ForgeTest-{os.getpid()}-{int(time.time())}"
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub)
        self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, sub)
        winreg.SetValueEx(k, "Path", 0, winreg.REG_EXPAND_SZ, "%USERPROFILE%\\bin;C:\\x")
        winreg.CloseKey(k)

        def value():
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as kk:
                return winreg.QueryValueEx(kk, "Path")
        r = self.run_fn("Install.ps1", f"Update-UserPath -Add 'C:\\f4 bin' -SubKey '{sub}'")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(value(), ("%USERPROFILE%\\bin;C:\\x;C:\\f4 bin", winreg.REG_EXPAND_SZ))
        r = self.run_fn("Install.ps1", f"if (Update-UserPath -Add 'C:\\f4 bin' -SubKey '{sub}') {{ exit 5 }}")
        self.assertEqual(r.returncode, 0, "no change, no write")
        r = self.run_fn("Uninstall.ps1", f"Update-UserPath -Remove 'C:\\f4 bin' -SubKey '{sub}' | Out-Null")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(value(), ("%USERPROFILE%\\bin;C:\\x", winreg.REG_EXPAND_SZ))
        r = self.run_fn("Uninstall.ps1", f"if (Update-UserPath -Remove 'C:\\absent' -SubKey '{sub}') {{ exit 5 }}")
        self.assertEqual(r.returncode, 0, "absent entry: no write")

    def test_6_skill_backup_moves_the_folder_and_never_follows_a_link(self):
        import _winapi
        tmp = Path(tempfile.mkdtemp(prefix="f4f-skill-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        backup, skill = tmp / "skill-backup", tmp / ".codex" / "skills" / "fallout4-forge"
        write(skill / "SKILL.md", "old")
        write(backup / ".codex-20260101-000000" / "SKILL.md", "stamped")
        r = self.run_fn("Install.ps1", f"Move-SkillToBackup '{skill}' '{backup}'")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertFalse(skill.exists())
        self.assertEqual([p.name for p in backup.iterdir()], [".codex"])
        self.assertEqual((backup / ".codex" / "fallout4-forge" / "SKILL.md").read_text(), "old")
        source = write(tmp / "source" / "SKILL.md", "linked")
        _winapi.CreateJunction(str(source.parent), str(skill))
        r = self.run_fn("Install.ps1", f"Move-SkillToBackup '{skill}' '{backup}'")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertFalse(os.path.lexists(skill))
        self.assertEqual(source.read_text(), "linked")

    def test_6_remove_home_names_live_receipts(self):
        tmp = Path(os.environ.get("TEMP", ".")) / f"f4f-ps-{os.getpid()}"
        write(tmp / "deploy" / "Mod-0123.json", "{}")
        write(tmp / "deploy" / "backups" / "Mod" / "x" / "a.esp", b"x")
        write(tmp / "ckpe-receipt.json", "{}")
        self.addCleanup(shutil.rmtree, tmp, True)
        r = self.run_fn("Uninstall.ps1", f"(Get-LiveReceipts '{tmp}') -join '|'")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(Path(x).name for x in r.stdout.strip().split("|")), ["Mod-0123.json", "ckpe-receipt.json"])

    def test_6_scripts_parse(self):
        for s in ("Install.ps1", "Uninstall.ps1"):
            r = subprocess.run([_ps(), "-NoProfile", "-Command",
                                f"[void][scriptblock]::Create((Get-Content -Raw '{ROOT / s}'))"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class EveryWriterGuardedTests(WriteBase):
    """--out of any command but deploy/ck is refused inside the game; malformed inputs are named, never exit 3."""

    def test_out_inside_the_game_is_refused_by_every_writer(self):
        src = write(self.tmp / "a.txt", "hi")
        data = self.game / "Data"
        before = sorted(p.name for p in data.iterdir()) if data.is_dir() else []
        for argv in (["ba2", "pack", str(src), "--out", str(data / "o.ba2")],
                     ["ba2", "pack", str(src), "--out", str(self.game / "DATA" / ".." / "Data" / "o.ba2")],
                     ["audio", "unfuz", str(src), "--out", str(data / "u")],
                     ["material", "show", str(src), "--out", str(data / "m.json")],
                     ["tex", "convert", str(src), "--out", str(data / "t")],
                     ["native", "new", "X", "--out", str(self.game / "x")]):
            code, out = run_cli(*argv)
            self.assertEqual(code, 2, (argv, out))
            self.assertIn("is inside", out["error"])
        self.assertEqual(sorted(p.name for p in data.iterdir()) if data.is_dir() else [], before)
        self.assertFalse((self.game / "x").exists())

    def test_malformed_inputs_are_named(self):
        bad = write(self.tmp / "m.json", "{not json")
        self.assertEqual(run_cli("material", "build", str(bad), "--out", str(self.tmp / "m.bgsm"))[0], 2)
        write(bad, "[1]")
        self.assertEqual(run_cli("material", "build", str(bad), "--out", str(self.tmp / "m.bgsm"))[0], 2)
        for doc in ("[1]", '"x"', "null", '{"modName": "M", "content": "x"}', '{"modName": "M", "content": [1]}'):
            write(self.tmp / "M" / "config.json", doc)
            code, out = run_cli("mcm", str(self.tmp / "M"))
            self.assertEqual(code, 1, (doc, out))
        for bit in ('"priority": "abc"', '"priority": null', '"destination": "a\\u0001b"'):
            plan = write(self.tmp / "f.json", '{"schema": "f4forge-fomod-plan/1", "name": "x", "required": '
                                              '[{"source": "a.txt", %s}]}' % bit)
            self.assertEqual(run_cli("fomod", "check", str(plan))[0], 1, bit)
            self.assertEqual(run_cli("fomod", "build", str(plan), "--source", str(self.tmp), "--out",
                                     str(self.tmp / "x.zip"))[0], 2, bit)
        write(self.tmp / "p" / "f4forge.json", "[]")
        for argv in (["check"], ["bump", "patch"], ["package"]):
            self.assertEqual(run_cli(*argv, "--project", str(self.tmp / "p"))[0], 2, argv)

    def test_nexus_changelog_is_one_line_per_change(self):
        # Nexus and Vortex bullet every line break: wrapped lines, blank lines, markers and heading lines must go.
        from f4forge.nexus import nexus_changelog, page_kit
        text = ("# Changelog\n\n## 3.4.0 - 2026-12-04\n\nFixed\n  - Animals no longer carry\n    goat hides.\n"
                "  - Delphine walks back to `Riverwood`.\n\n### Added\n- Installer page:\n    - Complete: everything.\n"
                "    - Daily Life only: town life.\n  Each set installs the same file.\n\n## 3.3.0\n- old\n")
        self.assertEqual(nexus_changelog(text, "3.4.0").splitlines(), [
            "Fixed: Animals no longer carry goat hides.",
            "Fixed: Delphine walks back to Riverwood.",
            "Added: Installer page; Complete: everything; Daily Life only: town life. Each set installs the same file."])
        self.assertEqual(nexus_changelog(text, "3.3.0"), "old\n")
        self.assertEqual(nexus_changelog("no versions here", "1.0.0"), "")
        root = self.project("CL")
        write(root / "CHANGELOG.md", text.replace("3.4.0", "1.0.0"))
        r = page_kit(root)
        self.assertIn("changelog-nexus.txt", r["files"])
        out = (root / "dist" / "nexus" / "changelog-nexus.txt").read_text(encoding="utf-8")
        self.assertEqual(len(out.splitlines()), 3)
        self.assertNotIn("\n\n", out)

    def test_receipt_with_wrong_entries_is_named(self):
        from f4forge import deploy
        p = write(self.tmp / "r.json", json.dumps({"files": {"a.txt": 5}}))
        with self.assertRaises(ForgeError):
            deploy._read_receipt(p)


if __name__ == "__main__":
    unittest.main()
