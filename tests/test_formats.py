"""Hostile and corrupt input for the binary format readers and writers. Synthetic fixtures only.

Every damaged file must end as a named failure (exit 2) or a finding row (exit 1): never exit 3, a hang or
unbounded memory.
"""
from __future__ import annotations

import os
import struct
import sys
import tracemalloc
import warnings
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_f4forge import Base, make_dds, make_full_plugin, make_nif, make_pe, make_wav, run_cli, write  # noqa: E402

from f4forge import ba2 as B  # noqa: E402
from f4forge.util import ForgeError  # noqa: E402


def gnrl(entries, count=None, names_bytes=None) -> bytes:
    """A GNRL archive from (name, stored bytes, packed length, unpacked size); names may be str or raw bytes."""
    off = 24 + 36 * len(entries)
    recs, blobs = b"", b""
    for name, blob, packed, size in entries:
        recs += B.GNRL_REC.pack(1, b"txt\0", 2, 0x00100100, off + len(blobs), packed, size, B.ALIGN)
        blobs += blob
    raw_names = [n if isinstance(n, bytes) else n.encode("cp1252") for n, *_ in entries]
    nt = b"".join(struct.pack("<H", len(n)) + n for n in raw_names)
    n = len(entries) if count is None else count
    return B.HEADER.pack(b"BTDX", 1, b"GNRL", n, 24 + len(recs) + len(blobs)) + recs + blobs + nt


def rec(sig: bytes, data: bytes, flags: int = 0, fid: int = 0) -> bytes:
    return struct.pack("<4sIIIIHH", sig, len(data), flags, fid, 0, 131, 0) + data


def sub(sig: bytes, data: bytes) -> bytes:
    return struct.pack("<4sH", sig, len(data)) + data


HEDR = sub(b"HEDR", struct.pack("<fiI", 1.0, 1, 0x800))


class Ba2FormatTests(Base):
    def test_header_count_and_short_tables_are_named_failures(self):
        # defects 7 and 8: a count of 0xFFFFFFFF allocated without bound; a short DX10 chunk read was unchecked
        p = write(self.tmp / "count.ba2", B.HEADER.pack(b"BTDX", 1, b"GNRL", 0xFFFFFFFF, 0))
        code, out = run_cli("ba2", "list", str(p))
        self.assertEqual(code, 2, out)
        self.assertIn("4294967295", out["error"])
        dx = B.HEADER.pack(b"BTDX", 1, b"DX10", 1, 0) + B.DX10_REC.pack(1, b"dds\0", 2, 0, 3, 24, 4, 4, 1, 71, 0x800)
        p = write(self.tmp / "dx.ba2", dx + b"\0" * 30)
        code, out = run_cli("ba2", "list", str(p))
        self.assertEqual(code, 2, out)
        self.assertIn("chunk table", out["error"])
        # one bad archive in a sweep is one row; the good one still reports
        good = self.tmp / "good.ba2"
        B.write_gnrl([("a.txt", b"hello")], good)
        code, out = run_cli("ba2", "verify", str(good), str(self.tmp / "count.ba2"))
        self.assertEqual(code, 1, out)
        self.assertEqual((out["archives"], out["ok"], out["errors"]), (2, 1, 1))

    def test_zlib_errors_bombs_and_offsets(self):
        # defect 9: zlib.error escaped (exit 3) and inflation was unbounded
        p = write(self.tmp / "badz.ba2", gnrl([("a.txt", b"garbage!", 8, 10)]))
        code, out = run_cli("ba2", "extract", str(p), "--out", str(self.tmp / "x1"))
        self.assertEqual(code, 2, out)
        self.assertIn("does not inflate", out["error"])
        bomb = zlib.compress(b"\0" * (64 << 20), 9)
        arc = B.Archive(write(self.tmp / "bomb.ba2", gnrl([("a.txt", bomb, len(bomb), 10)])))
        tracemalloc.start()
        try:
            with self.assertRaises(ForgeError):
                arc.read(arc.entries[0])
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 8 << 20, "the bomb was inflated past its declared size")
        # a data offset past the end of the file
        data = bytearray(gnrl([("a.txt", b"hello", 0, 5)]))
        struct.pack_into("<Q", data, 24 + 16, 1 << 40)
        arc = B.Archive(write(self.tmp / "off.ba2", bytes(data)))
        with self.assertRaises(ForgeError):
            arc.read(arc.entries[0])
        # material verify: a corrupt entry is a failed row (exit 1), not a crash
        off = 24 + 36
        mat = B.HEADER.pack(b"BTDX", 1, b"GNRL", 1, off + 8) + B.GNRL_REC.pack(1, b"bgsm", 2, 0, off, 8, 10, B.ALIGN)
        p = write(self.tmp / "mat.ba2", mat + b"garbage!" + struct.pack("<H", 6) + b"a.bgsm")
        code, out = run_cli("material", "verify", str(p))
        self.assertEqual(code, 1, out)
        self.assertEqual(out["failed"], 1)

    def test_extract_refuses_unsafe_and_colliding_names(self):
        # defect 5: case-only duplicates overwrote each other; ':' wrote an NTFS alternate data stream
        cases = {"dup": [("a.txt", b"first", 0, 5), ("A.TXT", b"secnd", 0, 5)],
                 "ads": [("a.txt:hidden", b"payload", 0, 7)],
                 "dev": [("textures\\nul.txt", b"x", 0, 1)],
                 "com": [("COM1\\a.txt", b"x", 0, 1)],
                 "dot": [("meshes\\a.nif.", b"x", 0, 1)],
                 "space": [("meshes \\a.nif", b"x", 0, 1)]}
        for label, entries in cases.items():
            p = write(self.tmp / f"{label}.ba2", gnrl(entries))
            out_dir = self.tmp / f"out_{label}"
            code, out = run_cli("ba2", "extract", str(p), "--out", str(out_dir))
            self.assertEqual(code, 2, (label, out))
            self.assertFalse(out_dir.exists() and any(out_dir.rglob("*")), f"{label}: something was written")
        # ordinary names still extract, including folders whose names merely start like a device
        p = write(self.tmp / "ok.ba2", gnrl([("console\\auxiliary.txt", b"x", 0, 1), ("a.b\\c", b"y", 0, 1)]))
        code, out = run_cli("ba2", "extract", str(p), "--out", str(self.tmp / "ok"))
        self.assertEqual((code, out["files"]), (0, 2), out)

    def test_non_ascii_names_are_refused_by_the_writer_and_still_read(self):
        # defect 6: the vanilla rule for bytes >= 0x80 is unknown; pack of a non-cp1252 name exited 3
        with self.assertRaises(ForgeError) as cm:
            B.name_hashes("sound\\voice\\x.esm\\v\\María_F.fuz")
        self.assertIn("rename", cm.exception.fix)
        src = self.tmp / "pk"
        write(src / "textures" / "テスト.txt", b"x")
        code, out = run_cli("ba2", "pack", str(src), "--out", str(self.tmp / "pk.ba2"))
        self.assertEqual(code, 2, out)
        self.assertEqual(list(self.tmp.glob("pk.ba2*")), [], "no archive and no .tmp left behind")
        # an archive that already holds such a name lists and verifies
        p = write(self.tmp / "v.ba2", gnrl([(b"sound\\Mar\xeda_F.fuz", b"abc", 0, 3)]))
        code, out = run_cli("ba2", "list", str(p))
        self.assertEqual((code, out["entries"][0]["name"]), (0, "sound\\María_F.fuz"), out)
        code, out = run_cli("ba2", "verify", str(p))
        self.assertEqual((code, out["ok"]), (0, 1), out)

    def test_writers_stream_and_clean_up(self):
        # defect 19: every blob was held in memory; the .tmp stayed behind on failure
        src = self.tmp / "big"
        for i in range(6):
            write(src / "sound" / f"f{i}.xwm", os.urandom(2 << 20))  # stored extension: written as-is
        tracemalloc.start()
        try:
            B.pack(src, self.tmp / "big.ba2")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 6 << 20, f"pack held {peak >> 20} MB for a 12 MB input")
        # the stored layout, built from the format description: header, records, blobs in order, names
        files = sorted((p.relative_to(src).as_posix().replace("/", "\\"), p.read_bytes()) for p in (src / "sound").iterdir())
        off = 24 + 36 * len(files)
        want, blobs = b"", b""
        for name, data in files:
            nh, ext, dh = B.name_hashes(name)
            want += B.GNRL_REC.pack(nh, ext, dh, 0x00100100, off + len(blobs), 0, len(data), B.ALIGN)
            blobs += data
        names = b"".join(struct.pack("<H", len(n)) + n.encode() for n, _ in files)
        want = B.HEADER.pack(b"BTDX", 1, b"GNRL", len(files), off + len(blobs)) + want + blobs + names
        self.assertEqual((self.tmp / "big.ba2").read_bytes(), want)
        # DX10: the archive rebuilds the same DDS files
        tex = self.tmp / "tex"
        dds_files = {"textures\\a_d.dds": make_dds(1024, 512, 11, 71), "textures\\c.dds": make_dds(32, 32, 6, 87, cube=True)}
        for n, d in dds_files.items():
            write(tex / n, d)
        B.pack(tex, self.tmp / "t.ba2")
        arc = B.Archive(self.tmp / "t.ba2")
        self.assertEqual({e["name"]: arc.read(e) for e in arc.entries}, dds_files)
        # a source that vanishes mid-write: the error surfaces and no .tmp is left
        out = self.tmp / "gone.ba2"
        with self.assertRaises(OSError):
            B.write_gnrl([("a.txt", b"x"), ("b.txt", self.tmp / "missing.txt")], out)
        self.assertEqual(list(self.tmp.glob("gone.ba2*")), [])
        # a DDS whose payload does not match its mips fails before the temp file exists
        with self.assertRaises(ForgeError):
            B.write_dx10([("textures\\bad.dds", make_dds(64, 64, 7, 71)[:-8])], out)
        self.assertEqual(list(self.tmp.glob("gone.ba2*")), [])


class TextureTests(Base):
    def test_mip_count_and_role_are_checked(self):
        # defects 2 and 15: mips 0xFFFFFFFF hung tex inspect; an unknown role raised KeyError
        from f4forge import dds
        data = bytearray(make_dds(4, 4, 1, 71))
        struct.pack_into("<I", data, 28, 0xFFFFFFFF)
        p = write(self.tmp / "hang.dds", bytes(data))
        code, out = run_cli("tex", "inspect", str(p))
        self.assertEqual(code, 2, out)
        self.assertIn("hang.dds", out["error"])
        code, out = run_cli("tex", "inspect", str(write(self.tmp / "ok_d.dds", make_dds(4, 4, 3, 71))), "--role", "bogus")
        self.assertEqual(code, 2, out)
        self.assertIn("diffuse", out["fix"])
        # a full chain is still accepted, and a DX10 texture array counts every slice
        self.assertEqual(dds.parse(make_dds(1000, 600, 10, 71))["mips"], 10)
        arr = bytearray(make_dds(8, 8, 1, 98))
        struct.pack_into("<I", arr, 140, 3)  # DDS_HEADER_DXT10.arraySize
        self.assertEqual(dds.parse(bytes(arr))["payload_expected"], 3 * dds.mip_size(8, 8, 98))


class PluginFormatTests(Base):
    def test_records_and_groups_past_eof(self):
        # defect 3: a record running past the end was walked as if whole
        body = rec(b"MISC", b"\0" * 10)
        body = body[:4] + struct.pack("<I", 100000) + body[8:]
        grup = b"GRUP" + struct.pack("<I", 24 + len(body)) + b"MISC" + b"\0" * 12
        p = write(self.tmp / "trunc.esp", rec(b"TES4", HEDR) + grup + body)
        code, out = run_cli("plugin", "inspect", str(p))
        self.assertEqual(code, 2, out)
        self.assertIn("past the end", out["error"])
        g = write(self.tmp / "grup.esp", rec(b"TES4", HEDR) + b"GRUP" + struct.pack("<I", 5000) + b"MISC" + b"\0" * 12)
        self.assertEqual(run_cli("plugin", "inspect", str(g))[0], 2)

    def test_compressed_record_inflate_is_bounded(self):
        bomb = zlib.compress(b"\0" * (32 << 20), 9)
        data = struct.pack("<I", 10) + bomb
        p = write(self.tmp / "bomb.esp", rec(b"TES4", HEDR) + rec(b"MISC", data, 0x00040000, 0x800))
        tracemalloc.start()
        try:
            code, out = run_cli("plugin", "inspect", str(p), "--edids")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(code, 2, out)
        self.assertLess(peak, 8 << 20)
        # the ordinary compressed record of the shared fixture still reads
        code, out = run_cli("plugin", "inspect", str(make_full_plugin(self.tmp / "full.esp")), "--edids")
        self.assertEqual((code, out["edids"]), (0, 3), out)

    def test_tes4_ending_in_xxxx_is_one_error_row(self):
        # defect 13: a cut XXXX subrecord raised struct.error and killed the whole game report
        bad = rec(b"TES4", HEDR + b"XXXX\x04\x00")
        p = write(self.tmp / "xxxx.esp", bad)
        code, out = run_cli("plugin", "inspect", str(p))
        self.assertEqual(code, 2, out)
        self.assertIn("XXXX", out["error"])
        write(self.game / "Data" / "bad.esp", bad)
        code, out = run_cli("game", "--plugins")
        self.assertIn(code, (0, 1), out)
        self.assertIn("bad.esp", out["plugins"]["unreadable"])
        # a header longer than the 64 KiB read_header looks at is not damage
        from f4forge import plugin
        big = HEDR + sub(b"SNAM", b"x" * 65520) + b"XXXX\x04\x00\x10\x00\x01\x00"
        self.assertEqual(plugin.read_header(write(self.tmp / "big.esp", rec(b"TES4", big + b"DATA\0\0")))["records"], 1)


class LogTests(Base):
    def test_crash_folder_listed_twice_is_searched_once(self):
        # defect 4: the crash logger pointing at My Games/F4SE counted every log twice
        mg = Path(os.environ["FALLOUT4_MYGAMES"])
        write(mg / "F4SE" / "crash-1.log", 'Unhandled exception "EXCEPTION_ACCESS_VIOLATION" at 0x7FF6 Fallout4.exe+0\n')
        cfg = str(mg / "F4SE").replace("\\", "\\\\") + "\\\\"
        write(self.game / "Data" / "F4SE" / "Plugins" / "AddictolCrashLogger.toml", f'sCrashLogDirectory = "{cfg}"\n')
        code, out = run_cli("logs")
        self.assertEqual(out["crash_logs"]["found"], 1, out["crash_logs"])
        self.assertEqual(len(out["crash_logs"]["searched"]), 1)


class PapyrusFormatTests(Base):
    def test_short_pex_is_a_named_failure(self):
        # defect 10: header strings were read outside the guarded block
        p = write(self.tmp / "t.pex", struct.pack("<IBBH", 0xFA57C0DE, 3, 9, 2) + b"\0\0")
        code, out = run_cli("papyrus", "pex", str(p))
        self.assertEqual(code, 2, out)

    def _fake_tools(self, run_result, seen=None):
        from f4forge import papyrus, tools
        old = papyrus.run, tools.find_exe

        def fake_run(argv, **kw):
            if seen is not None:
                seen.append((argv, kw))
            return dict(run_result)
        papyrus.run, tools.find_exe = fake_run, (lambda tid: Path("Caprica.exe"))
        self.addCleanup(lambda: setattr(papyrus, "run", old[0]) or setattr(tools, "find_exe", old[1]))
        return papyrus

    def test_failed_compile_with_a_stale_pex_is_not_ok(self):
        # defect 14: compiler exit 1 + one warning + an old .pex in the output folder reported ok
        papyrus = self._fake_tools({"ok": False, "exit": 1, "stdout": "Foo.psc (3,1): Warning W4001: unused variable",
                                    "stderr": ""})
        src = write(self.tmp / "s" / "Foo.psc", "ScriptName Foo\n")
        out = self.tmp / "o"
        write(out / "Foo.pex", b"old")
        r = papyrus.compile_scripts([src], out, "caprica", imports=[])
        self.assertFalse(r["ok"])
        self.assertEqual(r["errors"], 1, r["diagnostics"])
        self.assertIsNone(r["scripts"][0]["pex"], "the stale .pex was taken as this run's output")

    def test_relative_paths_reach_the_compiler_absolute(self):
        # defect 22: the compiler runs in the output folder, so relative targets/imports pointed nowhere
        seen = []
        papyrus = self._fake_tools({"ok": True, "exit": 0, "stdout": "", "stderr": ""}, seen)
        work = self.tmp / "work"
        write(work / "F4ForgeVerifyQuest.psc", "ScriptName F4ForgeVerifyQuest extends Quest\n")
        write(work / "imp" / "Quest.psc", "ScriptName Quest\n")
        flags = write(work / "flags" / "F4Forge_Papyrus_Flags.flg", "")
        cwd = os.getcwd()
        os.chdir(work)
        try:
            papyrus.compile_scripts([Path("F4ForgeVerifyQuest.psc")], Path("out_c"), "caprica", ["imp"],
                                    flags=Path("flags/F4Forge_Papyrus_Flags.flg"))
        finally:
            os.chdir(cwd)
        argv, kw = seen[0]
        self.assertEqual(argv[-1], str(work / "F4ForgeVerifyQuest.psc"))
        self.assertEqual(argv[argv.index("-o") + 1], str(work / "out_c"))
        self.assertEqual(argv[argv.index("-f") + 1], str(flags))
        self.assertIn(str(work / "imp"), argv[argv.index("-i") + 1].split(";"))
        self.assertTrue(all(Path(x).is_absolute() for x in argv[argv.index("-i") + 1].split(";")))

    def test_decompile_cache_keeps_entries_inside(self):
        # defect 1: a Misc archive entry named ..\..\..\escaped.pex was written outside the cache
        papyrus = self._fake_tools({"ok": True, "exit": 0, "stdout": "", "stderr": ""})
        data = self.game / "Data"
        write(data / "Fallout4 - Misc.ba2", gnrl([("..\\..\\..\\escaped.pex", b"PEX!", 0, 4)]))
        papyrus._decompile_game(self.game, papyrus.cache_dir() / "decompiled", None)
        pexdir = (papyrus.cache_dir() / "pex").resolve()
        hits = list(self.tmp.rglob("escaped.pex"))
        self.assertEqual(len(hits), 1)
        self.assertIn(pexdir, hits[0].resolve().parents)

    def test_caprica_overlay_renames_struct_members_only(self):
        from f4forge import papyrus
        d = self.tmp / "src"
        write(d / "Thing.psc", "Scriptname Thing\nObjectReference parent\nStruct Point\n  ObjectReference parent\n"
                               "EndStruct\nObjectReference Function Get()\n  return parent\nEndFunction\n")
        ov = papyrus.caprica_overlay([d])
        text = Path(ov["path"], "Thing.psc").read_text()
        self.assertIn("Struct Point\n  ObjectReference parent_\nEndStruct", text)
        self.assertTrue(text.startswith("Scriptname Thing\nObjectReference parent\n"), text)


class NifFormatTests(Base):
    def _nif(self, types, type_idx, blocks, strings=()):
        s = struct.pack("<IBIII", 0x14020007, 1, 12, len(type_idx), 130) + b"\0" * 3 + b"\0"
        s += struct.pack("<H", len(types)) + b"".join(struct.pack("<I", len(t)) + t for t in types)
        s += b"".join(struct.pack("<H", i) for i in type_idx) + b"".join(struct.pack("<I", len(b)) for b in blocks)
        s += struct.pack("<II", len(strings), 0) + b"".join(struct.pack("<I", len(x)) + x for x in strings)
        s += struct.pack("<I", 0) + b"".join(blocks) + struct.pack("<I", 0)
        return b"Gamebryo File Format, Version 20.2.0.7\n" + s

    def test_damaged_nifs_are_named_failures(self):
        # defect 11: truncated header, type index past the table, texture strings that are absent
        head = b"Gamebryo File Format, Version 20.2.0.7\n" + struct.pack("<IBIII", 0x14020007, 1, 12, 1, 130)
        for label, data, verb in (("trunc", head, "info"), ("idx", self._nif([b"NiNode"], [5], [b""]), "info"),
                                  ("ts", self._nif([b"BSShaderTextureSet"], [0], [struct.pack("<i", 10)]), "refs")):
            p = write(self.tmp / f"{label}.nif", data)
            code, out = run_cli("nif", verb, str(p), *(["--no-index"] if verb == "refs" else []))
            self.assertEqual(code, 2, (label, out))
            self.assertIn(f"{label}.nif", out["error"])
        code, out = run_cli("nif", "refs", str(write(self.tmp / "ok.nif", make_nif())), "--no-index")
        self.assertEqual(out["textures"], ["textures\\a_d.dds", "textures\\a_n.dds"])

    def test_effect_shader_textures_are_read(self):
        def sz(s):
            return struct.pack("<I", len(s)) + s
        eff = struct.pack("<iIi", -1, 0, -1) + struct.pack("<II", 0, 0) + struct.pack("<4f", 0, 0, 1, 1)
        eff += sz(b"textures\\fx\\fire.dds") + bytes(4) + struct.pack("<10f", *[0.0] * 10)
        eff += sz(b"textures\\fx\\grad.dds") + sz(b"") + sz(b"textures\\fx\\n.dds") + sz(b"") + struct.pack("<f", 1.0)
        p = write(self.tmp / "fx.nif", self._nif([b"BSEffectShaderProperty"], [0], [eff]))
        code, out = run_cli("nif", "refs", str(p), "--no-index")
        self.assertEqual(out["textures"], ["textures\\fx\\fire.dds", "textures\\fx\\grad.dds", "textures\\fx\\n.dds"])

    def test_stale_blender_output_is_not_success(self):
        from f4forge import nif
        out = write(self.tmp / "m.nif", b"old")
        old = nif.run, nif.blender_exe, nif.pynifly_dir
        nif.run = lambda argv, **kw: {"ok": True, "stdout": 'F4FORGE_RESULT {"ok": true}\n', "stderr": ""}
        nif.blender_exe, nif.pynifly_dir = (lambda: "blender"), (lambda: self.tmp)
        try:
            with self.assertRaises(ForgeError):
                nif.blender_run("export", self.tmp / "a.blend", out)
        finally:
            nif.run, nif.blender_exe, nif.pynifly_dir = old


class NativeFormatTests(Base):
    def _dll(self, name_at_eof: bool = True) -> bytes:
        opt = bytearray(240)
        struct.pack_into("<H", opt, 0, 0x20B)
        struct.pack_into("<I", opt, 108, 16)
        struct.pack_into("<II", opt, 112, 0x1000, 0x40)
        coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x2022)
        sec = struct.pack("<8sIIIIIIHHI", b".edata", 0x100, 0x1000, 0x40, 0x200, 0, 0, 0, 0, 0)
        dos = bytearray(64)
        dos[:2] = b"MZ"
        struct.pack_into("<I", dos, 0x3C, 64)
        head = (bytes(dos) + b"PE\0\0" + coff + bytes(opt) + sec).ljust(0x200, b"\0")
        ed = bytearray(40)
        struct.pack_into("<I", ed, 24, 1)
        struct.pack_into("<I", ed, 32, 0x1028)
        return head + bytes(ed) + struct.pack("<I", 0x102C) + b"F4SEPlugin_Load\0"

    def test_pe_failures_are_named(self):
        # defect 12: PEError was a ValueError (exit 3), and a name ending near EOF was "truncated"
        code, out = run_cli("native", "check", str(write(self.tmp / "README.md", "# not a dll\n" * 20)))
        self.assertEqual(code, 2, out)
        self.assertIn("README.md", out["error"])
        self.assertTrue(out["fix"])
        code, out = run_cli("native", "check", str(write(self.tmp / "tiny.dll", self._dll())))
        self.assertEqual(code, 1, out)
        self.assertEqual(out["exports"], ["F4SEPlugin_Load"])
        # an RVA in a section's zero-filled virtual tail has no bytes in the file
        from f4forge import pe
        with pe.PE(write(self.tmp / "v.dll", make_pe("1.2.3.4"))) as f:
            name, vsize, va, rsize, rptr = f.sections[0]
            f.sections[0] = (name, rsize + 0x1000, va, rsize, rptr)
            with self.assertRaises(pe.PEError):
                f.rva_to_off(va + rsize + 4)
        self.assertEqual(pe.file_version(self.tmp / "v.dll"), "1.2.3.4")

    def test_ansi_pattern_has_no_nested_set(self):
        # defect 20: chr(27) + "[[0-9;]*m" is a nested set to the re module (FutureWarning)
        import re

        from f4forge import native
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            re.compile(native.ANSI_COLOR.pattern + "x")
        self.assertEqual(native.ANSI_COLOR.sub("", "\x1b[31mred\x1b[0m"), "red")


class MaterialAudioTests(Base):
    def _doc(self):
        from f4forge import bgsm
        doc = {"Type": "BGSM", "Version": 2}
        dflt = {"u32": 0, "f32": 0.0, "u8": 0, "bool": False, "str": "", "color": [0, 0, 0]}
        for name, typ, cond in bgsm.BASE + bgsm.BGSM:
            if cond is None or cond(doc["Version"], doc):
                doc.setdefault(name, dflt[typ])
        return doc

    def test_bad_material_values_name_the_field(self):
        # defect 16: a non-Latin-1 path and a string Alpha crashed material build
        import json
        for field, value in (("DiffuseTexture", "textures\\caf€.dds"), ("Alpha", "half"), ("TwoSided", None)):
            doc = self._doc()
            doc[field] = value
            src = write(self.tmp / f"{field}.json", json.dumps(doc))
            code, out = run_cli("material", "build", str(src), "--out", str(self.tmp / f"{field}.bgsm"))
            self.assertEqual(code, 2, (field, out))
            self.assertIn(field, out["error"])

    def test_voice_info_and_fuz_version(self):
        # defects 17 and 18
        from f4forge import audio
        wav = make_wav(self.tmp / "v.wav")
        code, out = run_cli("audio", "voice", str(wav), "--text", "hi", "--plugin", "a.esp", "--voice-type", "v",
                            "--info", "XYZ", "--out", str(self.tmp / "vdata"))
        self.assertEqual(code, 2, out)
        self.assertIn("--info", out["fix"])
        with self.assertRaises(ForgeError):
            audio.fuz_unpack(b"FUZE" + struct.pack("<II", 99, 2) + b"LPRIFFxxxx")
        fuz = write(self.tmp / "a.fuz", audio.fuz_pack(b"LP", b"RIFF\x04\0\0\0XWMA"))
        code, out = run_cli("audio", "unfuz", str(fuz), "--out", str(self.tmp / "u"))
        self.assertEqual((code, out["lip_bytes"], out["xwm_bytes"]), (0, 2, 12), out)
