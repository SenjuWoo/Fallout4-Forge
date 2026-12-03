"""BA2 archives (BTDX): read, list, extract, verify, and write GNRL and DX10.

Header (24 bytes): magic "BTDX", u32 version, 4-char type "GNRL" | "DX10", u32 file count,
u64 name-table offset. Fallout 4 archives use versions 1, 7 and 8 with the same layout
(fact ba2.header, confirmed by the installed sweep).

GNRL record (36 bytes): u32 name hash, char[4] extension, u32 directory hash, u32 flags,
u64 data offset, u32 packed size (0 = stored), u32 unpacked size, u32 0xBAADF00D.
DX10 record: u32 name hash, char[4] ext, u32 dir hash, u8 unknown, u8 chunk count,
u16 chunk-header size (24), u16 height, u16 width, u8 mip count, u8 DXGI format,
u16 flags (low byte 1 = cubemap, high byte = tile mode 8), then per chunk: u64 offset,
u32 packed size, u32 unpacked size, u16 first mip, u16 last mip, u32 0xBAADF00D.
Name table: per file u16 length + bytes (no terminator). Compression: zlib.
"""
from __future__ import annotations

import fnmatch
import os
import re
import struct
import time
import zlib
from pathlib import Path

from . import dds
from .util import KNOWLEDGE_DIR, ForgeError, iter_files, load_json

HEADER = struct.Struct("<4sI4sIQ")
GNRL_REC = struct.Struct("<I4sIIQIII")
DX10_REC = struct.Struct("<I4sIBBHHHBBH")
DX10_CHUNK = struct.Struct("<QIIHHI")
ALIGN = 0xBAADF00D


def read_header(path: Path) -> dict:
    with open(path, "rb") as f:
        raw = f.read(HEADER.size)
    if len(raw) < HEADER.size:
        raise ForgeError(f"{Path(path).name}: shorter than a BA2 header", "the file is truncated or not a BA2")
    magic, version, kind, count, names = HEADER.unpack(raw)
    if magic != b"BTDX":
        raise ForgeError(f"{Path(path).name}: not a BA2 (magic {magic!r})", "only Fallout 4 BTDX archives are read")
    return {"version": version, "type": kind.decode("ascii", "replace"), "files": count, "name_table_offset": names}


class Archive:
    """A parsed BA2. Entries carry name, ext and data locations; payload is read lazily."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.size = self.path.stat().st_size
        h = read_header(self.path)
        self.version, self.type, self.count, self.names_at = h["version"], h["type"], h["files"], h["name_table_offset"]
        if self.type not in ("GNRL", "DX10"):
            raise ForgeError(f"{self.path.name}: unknown BA2 type {self.type}", "only GNRL and DX10 are known")
        if self.version not in (1, 7, 8):
            raise ForgeError(f"{self.path.name}: BA2 version {self.version} is not a Fallout 4 layout",
                             "versions 1, 7 and 8 are read (fact ba2.header)")
        self.entries: list[dict] = []
        # The count is untrusted: a table that cannot fit in the file is rejected before anything is allocated.
        min_rec = GNRL_REC.size if self.type == "GNRL" else DX10_REC.size
        if self.count * min_rec > self.size - HEADER.size:
            raise ForgeError(f"{self.path.name}: header claims {self.count} files, but a table that size does not fit in "
                             f"{self.size} bytes", "the archive is damaged or not a Fallout 4 BA2")
        with open(self.path, "rb") as f:
            f.seek(HEADER.size)
            if self.type == "GNRL":
                raw = f.read(GNRL_REC.size * self.count)
                if len(raw) != GNRL_REC.size * self.count:
                    raise ForgeError(f"{self.path.name}: file table truncated", "the archive is damaged")
                for i in range(self.count):
                    nh, ext, dh, flags, off, packed, size, align = GNRL_REC.unpack_from(raw, i * GNRL_REC.size)
                    self.entries.append({"name_hash": nh, "ext": ext.rstrip(b"\0").decode("ascii", "replace"),
                                         "dir_hash": dh, "flags": flags, "offset": off, "packed": packed,
                                         "size": size, "align": align})
            else:
                for _ in range(self.count):
                    raw = f.read(DX10_REC.size)
                    if len(raw) != DX10_REC.size:
                        raise ForgeError(f"{self.path.name}: texture table truncated", "the archive is damaged")
                    nh, ext, dh, unk, nchunks, chsize, height, width, mips, fmt, flags = DX10_REC.unpack(raw)
                    chunks = []
                    for _c in range(nchunks):
                        craw = f.read(DX10_CHUNK.size)
                        if len(craw) != DX10_CHUNK.size:
                            raise ForgeError(f"{self.path.name}: chunk table of texture {len(self.entries)} truncated",
                                             "the archive is damaged")
                        off, packed, size, m0, m1, align = DX10_CHUNK.unpack(craw)
                        chunks.append({"offset": off, "packed": packed, "size": size, "mip_first": m0, "mip_last": m1,
                                       "align": align})
                    self.entries.append({"name_hash": nh, "ext": ext.rstrip(b"\0").decode("ascii", "replace"),
                                         "dir_hash": dh, "unknown": unk, "chunk_header_size": chsize,
                                         "height": height, "width": width, "mips": mips, "format": fmt,
                                         "flags": flags, "chunks": chunks})
            if self.names_at:
                if self.names_at > self.size:
                    raise ForgeError(f"{self.path.name}: name table offset past the end", "the archive is damaged")
                f.seek(self.names_at)
                blob = f.read()
                pos = 0
                for e in self.entries:
                    if pos + 2 > len(blob):
                        raise ForgeError(f"{self.path.name}: name table truncated", "the archive is damaged")
                    n = struct.unpack_from("<H", blob, pos)[0]
                    e["name"] = blob[pos + 2:pos + 2 + n].decode("cp1252", "replace")
                    pos += 2 + n
            else:
                for i, e in enumerate(self.entries):
                    e["name"] = f"{e['name_hash']:08x}.{e['ext']}"

    def summary(self) -> dict:
        out = {"file": str(self.path), "version": self.version, "type": self.type, "files": self.count,
               "bytes": self.size}
        if self.type == "GNRL":
            out["compressed"] = sum(1 for e in self.entries if e["packed"])
        else:
            out["chunks"] = sum(len(e["chunks"]) for e in self.entries)
        return out

    def _read(self, f, off: int, packed: int, size: int, name: str = "") -> bytes:
        where = f"{self.path.name}: {name or 'entry'} at offset {off}"
        n = packed or size
        if off + n > self.size:
            raise ForgeError(f"{where} needs {n} bytes, past the end of the archive ({self.size} bytes)",
                             "the archive is truncated or damaged")
        f.seek(off)
        raw = f.read(n)
        if packed:
            # Bounded inflate: never more than one byte past the declared size, so a zlib bomb costs nothing.
            try:
                data = zlib.decompressobj().decompress(raw, size + 1)
            except zlib.error as e:
                raise ForgeError(f"{where} does not inflate ({e})", "the archive is damaged")
        else:
            data = raw
        if len(data) != size:
            raise ForgeError(f"{where} inflated to {len(data) if len(data) <= size else 'more than ' + str(size)} bytes, "
                             f"expected {size}", "the archive is damaged")
        return data

    def read(self, e: dict, f=None) -> bytes:
        """The file as it is on disk once extracted (DX10 entries get a rebuilt DDS header)."""
        own = f is None
        f = f or open(self.path, "rb")
        try:
            if self.type == "GNRL":
                return self._read(f, e["offset"], e["packed"], e["size"], e.get("name", ""))
            payload = b"".join(self._read(f, c["offset"], c["packed"], c["size"], e.get("name", "")) for c in e["chunks"])
            return dds.build_header(e["width"], e["height"], e["mips"], e["format"], bool(e["flags"] & 1)) + payload
        finally:
            if own:
                f.close()

    def find(self, name: str) -> dict | None:
        low = norm(name)
        return next((e for e in self.entries if norm(e["name"]) == low), None)


def norm(name: str) -> str:
    return name.replace("/", "\\").lower().lstrip("\\")


# Names Windows maps to devices (with any extension), and parts it would silently change or misread.
RESERVED_NAME = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)


def _safe_target(out: Path, name: str) -> Path:
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    for p in parts:
        # ':' would write an NTFS alternate data stream; a trailing dot or space is dropped by Windows.
        if ":" in p or p[-1] in ". " or RESERVED_NAME.match(p):
            raise ForgeError(f"entry name is not a safe Windows path: {name} (part '{p}')",
                             "the archive is unsafe or damaged; the entry cannot be extracted on Windows")
    target = out.joinpath(*parts)
    if out.resolve() not in target.resolve().parents:
        raise ForgeError(f"entry escapes the output folder: {name}", "the archive is unsafe")
    return target


def guard_out(out: Path, game_root: Path | None) -> None:
    if game_root and (out.resolve() == game_root.resolve() or game_root.resolve() in out.resolve().parents):
        raise ForgeError("refusing to extract into the game folder (read-only input)", "choose an --out folder outside the game")


def list_entries(arc: Archive, pattern: str | None = None, limit: int | None = None) -> list[dict]:
    rows = []
    for e in arc.entries:
        if pattern and not fnmatch.fnmatch(e["name"].lower(), pattern.lower()):
            continue
        if arc.type == "GNRL":
            rows.append({"name": e["name"], "size": e["size"], "packed": e["packed"]})
        else:
            rows.append({"name": e["name"], "width": e["width"], "height": e["height"], "mips": e["mips"],
                         "format": dds.format_name(e["format"]), "chunks": len(e["chunks"]),
                         "cubemap": bool(e["flags"] & 1)})
        if limit and len(rows) >= limit:
            break
    return rows


def extract(arc: Archive, out: Path, pattern: str | None = None) -> dict:
    n, total = 0, 0
    # Every target is checked before the first write: Windows folds case, so two names that differ only in case
    # would overwrite each other.
    plan, seen = [], {}
    for e in arc.entries:
        if pattern and not fnmatch.fnmatch(e["name"].lower(), pattern.lower()):
            continue
        target = _safe_target(out, e["name"])
        key = str(target).casefold()
        if key in seen:
            raise ForgeError(f"{arc.path.name}: entries '{seen[key]}' and '{e['name']}' extract to the same file",
                             "the archive is damaged; extract one of them with --filter")
        seen[key] = e["name"]
        plan.append((e, target))
    with open(arc.path, "rb") as f:
        for e, target in plan:
            target.parent.mkdir(parents=True, exist_ok=True)
            data = arc.read(e, f)
            target.write_bytes(data)
            n += 1
            total += len(data)
    return {"archive": str(arc.path), "out": str(out), "files": n, "bytes": total}


def verify(path: Path, sample: str = "middle") -> dict:
    """Parse the whole table and name table, then inflate one sampled entry (and check its size)."""
    t = time.time()
    try:
        arc = Archive(path)
        row = arc.summary()
        if arc.entries:
            idx = {"first": 0, "middle": len(arc.entries) // 2, "last": len(arc.entries) - 1}[sample]
            e = arc.entries[idx]
            data = arc.read(e)
            row["sample"] = {"name": e["name"], "bytes": len(data)}
            if arc.type == "DX10":
                info = dds.parse(data)
                row["sample"]["format"] = info["format_name"]
        row["ok"] = True
    except (ForgeError, OSError, zlib.error, struct.error) as ex:
        row = {"file": str(path), "ok": False, "error": str(ex)}
    row["seconds"] = round(time.time() - t, 3)
    return row


# --- writer -----------------------------------------------------------------------------------

def rules() -> dict:
    return load_json(KNOWLEDGE_DIR / "ba2.json")


def crc32_lower(text: str) -> int:
    """BA2 hash: CRC-32 (reflected 0xEDB88320) with initial value 0 and no final XOR, over the lowercase ASCII
    bytes (fact ba2.hashes). zlib.crc32 pre/post-inverts, so start it at 0xFFFFFFFF and invert the result."""
    return zlib.crc32(text.lower().encode("ascii"), 0xFFFFFFFF) ^ 0xFFFFFFFF


def name_hashes(name: str) -> tuple[int, bytes, int]:
    """(name hash, ext bytes, dir hash) for an archive path. Rule in knowledge/ba2.json (fact ba2.hashes).
    The game's rule for bytes >= 0x80 is not known: the three vanilla entries with such names carry hashes no
    byte encoding reproduces, so a non-ASCII name is refused rather than written with a hash the game may miss."""
    if not name.isascii():
        raise ForgeError(f"{name}: the archive path has non-ASCII characters; the game's hash for them is unknown",
                         "rename the file (and its folders) to ASCII letters, digits and punctuation, then pack again")
    p = norm(name)
    d, _, f = p.rpartition("\\")
    stem, dot, ext = f.rpartition(".")
    if not dot:
        stem, ext = f, ""
    return crc32_lower(stem), ext.encode("ascii", "replace")[:4].ljust(4, b"\0"), crc32_lower(d)


def collect(root: Path, include: list[str] | None = None) -> list[tuple[str, Path]]:
    """(archive name, source path) for every file under root, Data-relative names with backslashes."""
    out = []
    for p in iter_files(root):
        rel = p.relative_to(root).as_posix()
        if include and not any(fnmatch.fnmatch(rel.lower(), pat.lower()) for pat in include):
            continue
        out.append((rel.replace("/", "\\"), p))
    out.sort(key=lambda x: x[0].lower())
    return out


def _src_bytes(src: Path | bytes) -> bytes:
    return src if isinstance(src, bytes) else Path(src).read_bytes()


def _names_table(files: list[tuple[str, Path | bytes]]) -> bytes:
    return b"".join(struct.pack("<H", len(n.encode("cp1252"))) + n.encode("cp1252") for n, _ in files)


def _write_streamed(out: Path, table_size: int, write_blobs, finish) -> None:
    """Write a placeholder table, stream the blobs after it, append the names, then seek back and write the real
    header and table. One file's data is held at a time; the temp file is removed if anything fails."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(b"\0" * table_size)
            write_blobs(f)
            names_at = f.tell()
            finish(f, names_at)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_gnrl(files: list[tuple[str, Path | bytes]], out: Path, version: int = 1, level: int = 6) -> dict:
    if version not in (1, 7, 8):
        raise ForgeError(f"BA2 version {version} is not written", "use 1 (default, every runtime) or 8")
    stored = tuple(rules()["gnrl_stored_extensions"])
    hashes = [name_hashes(name) for name, _ in files]  # every name is checked before the temp file exists
    names = _names_table(files)
    records = []

    def blobs(f):
        for (name, src), (nh, ext, dh) in zip(files, hashes):
            data = _src_bytes(src)
            packed = b""
            if not name.lower().endswith(stored) and data:
                c = zlib.compress(data, level)
                if len(c) < len(data):
                    packed = c
            records.append([nh, ext, dh, 0x00100100, f.tell(), len(packed), len(data), ALIGN])
            f.write(packed or data)

    def finish(f, names_at):
        f.write(names)
        f.seek(0)
        f.write(HEADER.pack(b"BTDX", version, b"GNRL", len(records), names_at))
        for r in records:
            f.write(GNRL_REC.pack(*r))

    _write_streamed(out, HEADER.size + GNRL_REC.size * len(files), blobs, finish)
    return {"archive": str(out), "type": "GNRL", "version": version, "files": len(records),
            "compressed": sum(1 for r in records if r[5]), "bytes": out.stat().st_size}


def chunk_plan(width: int, height: int, mips: int, fmt: int, cube: bool) -> list[tuple[int, int]]:
    """Mip ranges per chunk, from the rule taken from vanilla archives (knowledge/ba2.json, fact ba2.dx10_chunks):
    a mip gets its own chunk while it has at least min_pixels pixels, up to max_chunks - 1 chunks;
    the remaining mips share the last chunk. Cubemaps are one chunk."""
    r = rules()["dx10_chunks"]
    if cube or mips <= 1:
        return [(0, max(0, mips - 1))]
    plan, m = [], 0
    while m < mips:
        w, h = max(1, width >> m), max(1, height >> m)
        if len(plan) < r["max_chunks"] - 1 and w * h >= r["min_pixels"] and m < mips - 1:
            plan.append((m, m))
            m += 1
        else:
            plan.append((m, mips - 1))
            break
    return plan


def _dds_head(src: Path | bytes) -> tuple[bytes, int]:
    """The DDS header bytes (enough for dds.parse) and the file size, without reading the pixel data."""
    if isinstance(src, bytes):
        return src[:148], len(src)
    with open(src, "rb") as f:
        return f.read(148), os.fstat(f.fileno()).st_size


def write_dx10(files: list[tuple[str, Path | bytes]], out: Path, version: int = 1, level: int = 6) -> dict:
    if version not in (1, 7, 8):
        raise ForgeError(f"BA2 version {version} is not written", "use 1 (default) or 8")
    # Pass 1, headers only: the chunk plan of every texture fixes the table size, and every error is raised
    # before the temp file exists.
    plans = []
    for name, src in files:
        head, fsize = _dds_head(src)
        info = dds.parse(head)
        if info["dxgi"] is None:
            raise ForgeError(f"{name}: DDS format {info['format_name']} has no DXGI code", "convert it with f4forge tex convert")
        cube = info["cubemap"]
        faces = 6 if cube else 1
        plan = []
        for m0, m1 in chunk_plan(info["width"], info["height"], info["mips"], info["dxgi"], cube):
            n = sum(dds.mip_size(max(1, info["width"] >> m), max(1, info["height"] >> m), info["dxgi"])
                    for m in range(m0, m1 + 1)) * faces
            plan.append((m0, m1, n))
        body_len = fsize - info["header_size"]
        if sum(n for _, _, n in plan) != body_len:
            raise ForgeError(f"{name}: DDS payload is {body_len} bytes, expected {sum(n for _, _, n in plan)} for its mips",
                             "re-export the texture")
        nh, ext, dh = name_hashes(name)
        rec = [nh, ext, dh, 0, len(plan), DX10_CHUNK.size, info["height"], info["width"], info["mips"],
               info["dxgi"], 0x800 | (1 if cube else 0)]
        plans.append((rec, info["header_size"], plan))
    names = _names_table(files)
    chunks_per: list[list[list]] = []

    def blobs(f):
        for (name, src), (_rec, hsize, plan) in zip(files, plans):
            body = _src_bytes(src)[hsize:]
            pos, chunks = 0, []
            for m0, m1, n in plan:
                raw = body[pos:pos + n]
                pos += n
                c = zlib.compress(raw, level)
                packed = c if len(c) < len(raw) else b""
                chunks.append([f.tell(), len(packed), len(raw), m0, m1, ALIGN])
                f.write(packed or raw)
            chunks_per.append(chunks)

    def finish(f, names_at):
        f.write(names)
        f.seek(0)
        f.write(HEADER.pack(b"BTDX", version, b"DX10", len(plans), names_at))
        for (rec, _h, _p), chunks in zip(plans, chunks_per):
            f.write(DX10_REC.pack(*rec))
            for c in chunks:
                f.write(DX10_CHUNK.pack(*c))

    table = HEADER.size + sum(DX10_REC.size + DX10_CHUNK.size * len(p) for _r, _h, p in plans)
    _write_streamed(out, table, blobs, finish)
    return {"archive": str(out), "type": "DX10", "version": version, "files": len(plans),
            "chunks": sum(len(c) for c in chunks_per), "bytes": out.stat().st_size, "load": "NOT RUN"}


def pack(src: Path, out: Path, kind: str = "auto", version: int = 1, include: list[str] | None = None) -> dict:
    files = collect(src, include)
    if not files:
        raise ForgeError(f"nothing to pack under {src}", "point at a Data-relative folder")
    if kind == "auto":
        kind = "DX10" if all(n.lower().endswith(".dds") for n, _ in files) else "GNRL"
    return write_dx10(files, out, version) if kind.upper() == "DX10" else write_gnrl(files, out, version)
