"""Records path: write guards, plan and index checks, and the worker's patch / merge-leveled / validate verbs.
Synthetic plugins only, written by the worker itself; never a game file."""
from __future__ import annotations

import json
import os
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_f4forge import Base, WorkerTests, _worker_ready, make_full_plugin, make_group, make_plugin, make_record, run_cli, write  # noqa: E402

from f4forge import plugin  # noqa: E402

NEEDS_WORKER = "records worker not built (f4forge worker build)"


class RecordsGuardTests(Base):
    def test_new_and_override_never_write_into_data(self):
        evil = str(self.game / "Data" / "Evil.esp")
        code, out = run_cli("records", "new", "--type", "MISC", "--edid", "X", "--target", evil)
        self.assertEqual(code, 2, out)
        code, out = run_cli("records", "override", "004822:Fallout4.esm", "--target", evil)
        self.assertEqual(code, 2, out)
        self.assertFalse((self.game / "Data" / "Evil.esp").exists())

    def test_new_rejects_editor_ids_a_plugin_cannot_keep(self):
        for bad in ("CaféItem", "Has Space", "猫"):
            code, out = run_cli("records", "new", "--type", "MISC", "--edid", bad, "--target", str(self.tmp / "X.esp"))
            self.assertEqual(code, 2, (bad, out))
            self.assertIn("EditorID", out["error"])

    def test_plan_formkey_accepts_any_extension_case(self):
        from f4forge import patchplan
        plan = {"schema": patchplan.SCHEMA, "operations": [
            {"op": "override", "formkey": "004822:Fallout4.ESM", "set": {"Value": 1}},
            {"op": "override", "formkey": "004822:Fallout4.esm", "add": {"Keywords": ["000800:My.ESP"]}}]}
        self.assertEqual(patchplan.validate(plan), [])

    def test_knowledge_topic_cannot_leave_the_knowledge_folder(self):
        for bad in ("../../../README", "..\\..\\README", "..", "C:README", "/etc/passwd"):
            code, out = run_cli("knowledge", bad)
            self.assertEqual(code, 2, (bad, out))
            self.assertIn("f4forge knowledge", out["fix"])
        code, out = run_cli("knowledge", "leveled-lists")
        self.assertEqual(code, 0, out)

    def test_spriggit_output_never_in_game_or_vortex_staging(self):
        from f4forge import spriggit
        from f4forge.util import ForgeError
        saved = os.environ.get("APPDATA")
        try:
            os.environ["APPDATA"] = str(self.tmp / "roaming")
            staging = self.tmp / "roaming" / "Vortex" / "fallout4" / "mods"
            staging.mkdir(parents=True)
            for out in (self.game / "Data" / "yaml", staging / "SomeMod" / "yaml"):
                with self.assertRaises(ForgeError):
                    spriggit._guard(out)
            spriggit._guard(self.tmp / "project" / "plugin")  # a project folder is fine
        finally:
            if saved is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = saved


class ToolFailureExcerptTests(Base):
    """Lesson 2026-12-04: a Spriggit failure kept only the last 800 characters (the .NET stack tail), so the YAML
    file and field it named were cut off. The excerpt keeps the cause lines plus head and tail."""

    def _stack(self, first: str) -> str:
        frames = "".join(f"   at Spriggit.Engine.EngineRunner.Step{i}(DotNetToolEntryPoint ctx) in Runner.cs:line {i}\n"
                         for i in range(60))
        return ("Spriggit 0.38 starting\n[18:08:03 INF] Deserializing\n" + first + "\n" + frames +
                "[18:08:05 INF] Exiting with code 1\n")

    def test_spriggit_build_names_the_yaml_file_and_next_command(self):
        from f4forge import spriggit
        from f4forge.util import ForgeError
        bad = self.tmp / "proj" / "plugin" / "Races" / "Steadfast Race.yaml"
        first = (f"[18:08:04 ERR] Noggog.FilePathedException: {bad}: Object reference not set to an instance of an "
                 "object. ---> System.NullReferenceException at Race.FormKey")
        text = self._stack(first)
        self.assertGreater(len(text), 5000)
        yaml_dir = self.tmp / "proj" / "plugin"
        write(yaml_dir / "spriggit-meta.json", "{}")
        with mock.patch.object(spriggit, "exe", return_value=Path("spriggit.exe")), \
                mock.patch.object(spriggit, "default_version", return_value="0.38"), \
                mock.patch.object(spriggit, "run", return_value={"ok": False, "exit": 1, "stdout": text, "stderr": ""}):
            with self.assertRaises(ForgeError) as cm:
                spriggit.build(yaml_dir, self.tmp / "out" / "X.esp")
        e = cm.exception
        self.assertIn(str(bad), str(e))
        self.assertIn("NullReferenceException", str(e))
        self.assertIn("Exiting with code 1", str(e))  # the tail is kept too
        self.assertLess(len(str(e)), 1700)
        self.assertNotIn("Runner.cs:line 30", str(e))  # stack frames are dropped
        self.assertEqual(e.file, str(bad))
        self.assertEqual(e.next, "f4forge plugin build")
        self.assertIn(str(bad), e.fix)
        self.assertEqual(e.envelope()["file"], str(bad))

    def test_short_output_is_kept_whole_and_errors_are_capped(self):
        from f4forge.util import tool_excerpt, yaml_path_in
        self.assertEqual(tool_excerpt("  one line failed  "), "one line failed")
        many = "head\n" + "".join(f"[ERR] problem {i} in a long line of text\n" for i in range(400)) + "tail"
        out = tool_excerpt(many)
        self.assertLessEqual(len(out), 1500)
        self.assertIn("problem 0 ", out)
        self.assertIn("more error lines", out)
        self.assertTrue(out.endswith("tail"))
        self.assertIsNone(yaml_path_in("failed 1/2 steps"))
        self.assertEqual(yaml_path_in("x FilePathedException: /p/a b/R.yaml: boom"), "/p/a b/R.yaml")


class BashTagPrecedenceTests(Base):
    def test_bashtags_txt_wins_over_loot(self):
        """Wrye Bash (bosh ModInfo.reloadBashTags): description, then LOOT, then Data/BashTags/<plugin>.txt."""
        from f4forge import bashtags
        d = self.game / "Data"
        write(d / "Tagged.esp", make_plugin(1.0, 131, 1, 0, ("Fallout4.esm",)))
        write(d / "BashTags" / "Tagged.txt", "Relev,Delev\n")
        loot = write(self.tmp / "masterlist.yaml", "plugins:\n  - name: 'Tagged.esp'\n    tag: [ -Relev, Invent.Add ]\n")
        self.assertEqual(bashtags.tags_for(self.game, ["Tagged.esp"], loot_files=[loot])["tagged.esp"],
                         {"Relev", "Delev", "Invent.Add"})
        write(d / "BashTags" / "Tagged.txt", "-Delev\n")
        self.assertEqual(bashtags.tags_for(self.game, ["Tagged.esp"], loot_files=[loot])["tagged.esp"], {"Invent.Add"})


class LoadOrderEncodingTests(Base):
    def test_bom_and_cp1252_plugins_txt(self):
        from f4forge import loadorder
        write(self.game / "Data" / "Café.esp", make_plugin(1.0, 131, 1, 0, ("Fallout4.esm",)))
        ptxt = self.tmp / "appdata" / "plugins.txt"
        write(ptxt, b"\xef\xbb\xbf*MyMod.esp\n*Caf\xc3\xa9.esp\n")
        rows = loadorder.read_plugins_txt(ptxt)
        self.assertEqual([r["plugin"] for r in rows], ["MyMod.esp", "Café.esp"])
        self.assertTrue(rows[0]["active"])
        write(ptxt, b"*MyMod.esp\r\n*Caf\xe9.esp\r\n")  # cp1252, as older tools wrote it
        self.assertEqual([r["plugin"] for r in loadorder.read_plugins_txt(ptxt)], ["MyMod.esp", "Café.esp"])
        r = loadorder.load_order(self.game, ptxt)
        self.assertIn("Café.esp", [o["plugin"] for o in r["order"]])

    def test_extra_plugin_case_is_not_loaded_twice(self):
        from f4forge import records
        write(self.tmp / "appdata" / "plugins.txt", "*MyMod.esp\n")
        lo = records.base_request(self.game, None, ["mymod.ESP"])["load_order"]
        self.assertEqual([n.lower() for n in lo].count("mymod.esp"), 1, lo)


class IndexTests(Base):
    def _rows(self):
        return [{"edid": "Weap10mm", "formkey": "0000FF:Fallout4.esm", "type": "WEAP", "winning": "Fallout4.esm"},
                {"edid": "Weap10mmSilenced", "formkey": "000100:Fallout4.esm", "type": "WEAP", "winning": "MyMod.esp"}]

    def test_find_index_exact_plugin_and_stale(self):
        home = Path(os.environ["F4FORGE_HOME"])
        write(home / "index" / "records.jsonl", "".join(json.dumps(r) + "\n" for r in self._rows()))
        write(home / "index" / "index.json", json.dumps({"assets": {"built": "x"}, "records": {"records": 2, "plugins": 99}}))
        write(self.tmp / "appdata" / "plugins.txt", "*MyMod.esp\n")
        code, out = run_cli("records", "find", "--index", "--edid", "weap10mm", "--exact")
        self.assertEqual((code, [r["edid"] for r in out["results"]]), (0, ["Weap10mm"]), out)
        code, out = run_cli("records", "find", "--index", "--edid", "10mm", "--plugin", "mymod.esp")
        self.assertEqual([r["edid"] for r in out["results"]], ["Weap10mmSilenced"], out)
        self.assertTrue(any("99 plugins" in s for s in out["stale"]), out)
        self.assertIn("f4forge index", out["fix"])

    def test_index_exits_1_when_records_step_fails(self):
        os.environ["F4FORGE_WORKER_EXE"] = str(self.tmp / "no-worker.exe")
        code, out = run_cli("index")
        self.assertEqual(code, 1, out)
        self.assertIn("record index step failed", out["error"])

    def test_asset_source_reads_the_index_once(self):
        from f4forge import index
        write(Path(os.environ["F4FORGE_HOME"]) / "index" / "assets.json",
              json.dumps({"meta": {}, "assets": {"meshes\\a.nif": "A - Main.ba2"}}))
        index._ASSET_MAP.clear()
        index._ASSETS.clear()
        with mock.patch.object(index.json, "load", wraps=json.load) as load:
            self.assertEqual(index.asset_source("Meshes/A.nif"), "A - Main.ba2")
            for _ in range(5):
                index.asset_source("meshes\\b.nif")
            self.assertEqual(index.assets(), {"meshes\\a.nif"})
            self.assertEqual(load.call_count, 1)


class StaleWorkerTests(Base):
    def test_stale_worker_is_refused(self):
        from f4forge import records
        from f4forge.util import ForgeError
        os.environ.pop("F4FORGE_WORKER_EXE", None)
        d = records.worker_dir()
        write(d / (records.WORKER + (".exe" if sys.platform == "win32" else "")), b"MZ")
        write(d / "worker.receipt.json", json.dumps({"source_sha256": "0" * 64}))
        self.assertTrue(records.status()["stale"])
        with self.assertRaises(ForgeError) as cm:
            records.call({"verb": "version"})
        self.assertEqual(cm.exception.fix, "f4forge worker build")


class RecordsWorkerTests(WorkerTests):
    """Worker verbs on plugins the worker writes into the test folder."""
    test_worker_new_agrees_with_python_reader = None
    test_spriggit_roundtrip_of_worker_plugin = None

    def call(self, verb, **req):
        from f4forge import records
        return records.call({"verb": verb, "data_folder": str(self.tmp), **req})

    def patch(self, target, ops, lo, **extra):
        r = self.call("patch", load_order=lo, target=str(self.tmp / target), operations=ops, **extra)
        self.assertTrue(r["ok"], r)
        return r

    def base(self, extra_ops=()):
        ops = [{"op": "new", "type": "MISC", "edid": f"Item{c}"} for c in "ABCDEFG"]
        ops.append({"op": "new", "type": "LVLI", "edid": "LL_Test",
                    "add": {"Entries": [{"Level": 1, "Reference": self.ref(i), "Count": 1} for i in range(3)]}})
        ops.append({"op": "new", "type": "LVLI", "edid": "LL_Empty"})
        ops.append({"op": "new", "type": "KYWD", "edid": "Kw_Test"})
        ops += list(extra_ops)
        r = self.patch("LLBase.esm", ops, [])
        return {x["editor_id"]: x["formkey"] for x in r["results"]}

    @staticmethod
    def ref(i):
        return f"{0x800 + i:06X}:LLBase.esm"

    def merge(self, lo, **extra):
        out = self.tmp / "Merged.esp"
        if out.exists():
            out.unlink()
        r = self.call("merge-leveled", load_order=lo, target=str(out), **extra)
        self.assertEqual(r["contested"], r["merged"] + r["already_consistent"] + r["skipped_over_255_entries"], r)
        return r

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_merge_relev_reasserts_and_header_merges(self):
        fk = self.base()
        ll = fk["LL_Test"]
        # Del (Delev) drops ref 1; Rel (Relev, not a master of Del) still lists it, adds ref 3 and sets two flags;
        # Add (untagged) adds ref 4 and keeps the origin's flags. Wrye Bash: ref 1 comes back through Rel, the flags
        # stay as Rel set them (an untagged plugin ORs flags in, it never clears one).
        self.patch("Del.esp", [{"op": "override", "formkey": ll, "remove": {"Entries": [{"Reference": self.ref(1)}]}}], ["LLBase.esm"])
        self.patch("Rel.esp", [{"op": "override", "formkey": ll, "set": {"Flags": "CalculateFromAllLevelsLessThanOrEqualPlayer, CalculateForEachItemInCount"},
                                "add": {"Entries": [{"Level": 1, "Reference": self.ref(3), "Count": 1}]}}], ["LLBase.esm"])
        self.patch("Add.esp", [{"op": "override", "formkey": ll, "add": {"Entries": [{"Level": 2, "Reference": self.ref(4), "Count": 1}]}}], ["LLBase.esm"])
        r = self.merge(["LLBase.esm", "Del.esp", "Rel.esp", "Add.esp"], delev=["del.esp"], relev=["rel.esp"])
        self.assertEqual(r["merged"], 1, r)
        res = r["results"][0]
        self.assertEqual(sorted(res["refs"]), sorted(self.ref(i) for i in (0, 1, 2, 3, 4)), res)
        self.assertIn("Flags", res["header_changed"], res)
        shown = self.call("show", load_order=["LLBase.esm", "Merged.esp"], formkey=ll)
        self.assertIn("CalculateForEachItemInCount", shown["fields"]["Flags"], shown["fields"])

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_merge_fills_lists_empty_in_the_origin(self):
        fk = self.base()
        empty = fk["LL_Empty"]
        for name, i in (("Inj1.esp", 4), ("Inj2.esp", 5)):
            self.patch(name, [{"op": "override", "formkey": empty, "add": {"Entries": [{"Level": 1, "Reference": self.ref(i), "Count": 1}]}}], ["LLBase.esm"])
        r = self.merge(["LLBase.esm", "Inj1.esp", "Inj2.esp"])
        self.assertEqual(r["merged"], 1, r)
        self.assertEqual(sorted(r["results"][0]["refs"]), [self.ref(4), self.ref(5)])
        v = self.call("validate", load_order=["LLBase.esm", "Inj1.esp", "Inj2.esp"], target=str(self.tmp / "Merged.esp"))
        self.assertTrue(v["ok"], v)

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_merge_into_a_reused_target_drops_lists_no_longer_contested(self):
        # 0.3.3 kept every list an earlier run wrote; a list that is no longer contested must leave the target.
        from f4forge.spriggit import record_index
        fk = self.base()
        ll, empty = fk["LL_Test"], fk["LL_Empty"]
        entry = lambda i: {"Entries": [{"Level": 1, "Reference": self.ref(i), "Count": 1}]}  # noqa: E731
        for name, i in (("A1.esp", 4), ("A2.esp", 5)):
            self.patch(name, [{"op": "override", "formkey": ll, "add": entry(i)},
                              {"op": "override", "formkey": empty, "add": entry(i)}], ["LLBase.esm"])
        self.patch("A3.esp", [{"op": "override", "formkey": ll, "add": entry(6)}], ["LLBase.esm"])
        out = self.tmp / "Reused.esp"
        # A hand-added record of another type in the target is never touched.
        self.patch("Reused.esp", [{"op": "override", "formkey": fk["ItemA"], "set": {"Value": 7}}], ["LLBase.esm"])
        r = self.call("merge-leveled", load_order=["LLBase.esm", "A1.esp", "A2.esp", "A3.esp"], target=str(out))
        self.assertEqual((r["merged"], r["removed_stale"]), (2, 0), r)
        ids = lambda: {k[2:]: v[0] for k, v in record_index(out).items()}  # noqa: E731
        self.assertEqual({ids()[x.split(":")[0]] for x in (ll, empty)}, {"LVLI"})
        # A2 leaves the load order: LL_Empty now has one override (not contested), LL_Test still has two.
        r = self.call("merge-leveled", load_order=["LLBase.esm", "A1.esp", "A3.esp"], target=str(out))
        self.assertEqual((r["merged"], r["removed_stale"], r["removed"]), (1, 1, [empty]), r)
        now = ids()
        self.assertIn(ll.split(":")[0], now)
        self.assertNotIn(empty.split(":")[0], now)
        self.assertEqual(now[fk["ItemA"].split(":")[0]], "MISC")

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_merge_names_lists_over_255_entries(self):
        fk = self.base()
        ll = fk["LL_Test"]
        many = lambda start: [{"Level": 1, "Reference": f"{0x900 + i:06X}:LLBase.esm", "Count": 1} for i in range(start, start + 130)]  # noqa: E731
        self.patch("Big1.esp", [{"op": "override", "formkey": ll, "add": {"Entries": many(0)}}], ["LLBase.esm"])
        self.patch("Big2.esp", [{"op": "override", "formkey": ll, "add": {"Entries": many(200)}}], ["LLBase.esm"])
        r = self.merge(["LLBase.esm", "Big1.esp", "Big2.esp"])
        self.assertEqual(r["skipped_over_255_entries"], 1, r)
        self.assertEqual(r["over_255"][0]["editor_id"], "LL_Test", r)

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_patch_op_errors_are_named(self):
        from f4forge.util import ForgeError
        fk = self.base()
        # new with an EditorID that belongs to a record of another type
        with self.assertRaises(ForgeError) as cm:
            self.patch("LLBase.esm", [{"op": "new", "type": "MISC", "edid": "Kw_Test"}], [])
        self.assertIn("KYWD", str(cm.exception))
        # remove on a field that is not a list
        with self.assertRaises(ForgeError) as cm:
            self.patch("LLBase.esm", [{"op": "edit", "edid": "ItemA", "remove": {"Value": ["000800:LLBase.esm"]}}], [])
        self.assertIn("not a list", str(cm.exception))
        # null on a plain number
        with self.assertRaises(ForgeError) as cm:
            self.patch("LLBase.esm", [{"op": "edit", "edid": "ItemA", "set": {"Value": None}}], [])
        self.assertIn("cannot be null", str(cm.exception))
        self.assertIn("ItemA", fk)

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_validate_reports_links_of_the_wrong_type(self):
        fk = self.base()
        self.patch("Kw.esp", [{"op": "override", "formkey": fk["ItemA"], "add": {"Keywords": [fk["ItemB"], fk["Kw_Test"]]}}], ["LLBase.esm"])
        v = self.call("validate", load_order=["LLBase.esm"], target=str(self.tmp / "Kw.esp"))
        self.assertFalse(v["ok"], v)
        self.assertEqual(v["wrong_type_links"], 1, v)
        self.assertTrue(any(e["code"] == "WRONG-TYPE" and fk["ItemB"] in e["message"] for e in v["errors"]), v)

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_validate_knows_the_records_the_engine_creates(self):
        # The player reference and hardcoded actor values are in no plugin; only 0002BB is really missing.
        make_full_plugin(self.tmp / "Fallout4.esm", masters=(), records=[make_group(b"KYWD", [make_record(b"KYWD", 0x800, [(b"EDID", b"StandIn\0")])])])
        links = [(b"LNAM", struct.pack("<I", fid)) for fid in (0x14, 0x2BC, 0x2BB)]
        make_full_plugin(self.tmp / "Links.esp", records=[make_group(b"FLST", [make_record(b"FLST", 0x01000800, [(b"EDID", b"Links\0"), *links])])])
        v = self.call("validate", load_order=["Fallout4.esm"], target=str(self.tmp / "Links.esp"))
        self.assertEqual([e["message"].split()[-1] for e in v["errors"]], ["0002BB:Fallout4.esm"], v)

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_first_record_of_a_plugin_rebuilt_from_yaml(self):
        # `f4forge build` before the first record: the header lists a master nothing uses and no next object ID.
        from f4forge import records
        target = make_full_plugin(self.tmp / "Fresh.esp", flags=0x200, records=[])
        data = bytearray(target.read_bytes())
        data[38:42] = b"\0\0\0\0"
        target.write_bytes(data)
        r = records.call({"verb": "new", "target": str(target), "type": "MISC", "edid": "First", "floor": 1})
        self.assertEqual(r["object_id"], "000800", r)

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_duplicate_load_order_entry_is_refused(self):
        from f4forge.util import ForgeError
        self.base()
        with self.assertRaises(ForgeError) as cm:
            self.call("conflicts", load_order=["LLBase.esm", "llbase.ESM"], plugin="LLBase.esm")
        self.assertIn("twice", str(cm.exception))

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_find_reports_the_winner_and_show_returns_fields(self):
        fk = self.base()
        self.patch("Ren.esp", [{"op": "override", "formkey": fk["ItemA"], "set": {"EditorID": "ItemARenamed", "Value": 9}}], ["LLBase.esm"])
        r = self.call("find", load_order=["LLBase.esm", "Ren.esp"], edid="ItemA", exact=True)
        self.assertEqual(r["results"][0]["editor_id"], "ItemARenamed", r)
        s = self.call("show", load_order=["LLBase.esm", "Ren.esp"], formkey=fk["ItemA"])
        self.assertEqual((s["fields"]["EditorID"], s["fields"]["Value"]), ("ItemARenamed", 9), s["fields"])

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_stale_write_folders_are_cleaned(self):
        self.base()
        old = self.tmp / ".f4forge-write-deadbeef"
        old.mkdir()
        t = time.time() - 7200
        os.utime(old, (t, t))
        self.patch("Clean.esp", [{"op": "new", "type": "MISC", "edid": "CleanItem"}], [])
        self.assertFalse(old.exists())


class RecordsCliWorkerTests(WorkerTests):
    """records patch through the CLI on a synthetic game whose Data plugins the worker wrote."""
    test_worker_new_agrees_with_python_reader = None
    test_spriggit_roundtrip_of_worker_plugin = None

    def setUp(self):
        super().setUp()
        from f4forge import records
        d = self.game / "Data"
        for name, edid in (("A.esm", "AItem"), ("B.esm", "BItem")):
            (d / name).unlink(missing_ok=True)
            r = records.call({"verb": "patch", "data_folder": str(d), "load_order": [], "target": str(d / name),
                              "operations": [{"op": "new", "type": "MISC", "edid": edid}]})
            self.assertTrue(r["ok"], r)
        write(self.tmp / "appdata" / "plugins.txt", "*A.esm\n*B.esm\n")

    def plan(self, ops):
        from f4forge import patchplan
        return write(self.tmp / "plan.json", json.dumps({"schema": patchplan.SCHEMA, "operations": ops}))

    @unittest.skipUnless(_worker_ready(), NEEDS_WORKER)
    def test_patch_keeps_target_masters_with_plugins_and_validates_with_floor(self):
        from f4forge import records
        target = self.tmp / "out" / "T.esp"
        # A light HEDR 1.0 target with a master may use object IDs from 001 (xEdit's hardcoded range rule).
        # They come last, once 800-FFF is full.
        r = records.call({"verb": "override", "data_folder": str(self.game / "Data"), "load_order": ["A.esm"],
                          "formkey": "000800:A.esm", "target": str(target), "light": True})
        self.assertTrue(r["ok"], r)
        r = records.call({"verb": "new", "target": str(target), "type": "MISC", "edid": "FirstId", "floor": 1})
        self.assertEqual(r["object_id"], "000800", r)
        full = [make_record(b"MISC", 0x01000000 | i, [(b"EDID", b"Fill%03X\0" % i)]) for i in range(0x800, 0x1000)]
        make_full_plugin(target, masters=("A.esm",), flags=0x200,
                         records=[make_group(b"MISC", [make_record(b"MISC", 0x800, [(b"EDID", b"ItemA\0")]), *full])])
        r = records.call({"verb": "new", "target": str(target), "type": "MISC", "edid": "LowId", "floor": 1})
        self.assertEqual(r["object_id"], "000001", r)
        self.assertEqual(plugin.read_header(target)["masters"], ["A.esm"])
        code, out = run_cli("records", "patch", str(self.plan([{"op": "override", "formkey": "000800:B.esm", "set": {"Value": 3}}])),
                            "--target", str(target), "--plugins", "B.esm")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["validate"]["ok"], out)
        self.assertEqual(sorted(plugin.read_header(target)["masters"]), ["A.esm", "B.esm"])


del WorkerTests  # imported for subclassing; its own tests run in test_f4forge

if __name__ == "__main__":
    unittest.main()
