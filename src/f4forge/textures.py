"""Textures: inspect DDS files against the role rules, convert images through texconv with role presets."""
from __future__ import annotations

from pathlib import Path

from . import dds
from .util import KNOWLEDGE_DIR, ForgeError, load_json, run, tool_excerpt, tool_output


def rules() -> dict:
    return load_json(KNOWLEDGE_DIR / "textures.json")


def role_for(name: str) -> str:
    stem = Path(name).stem.lower()
    best, blen = "generic", 0
    for role, r in rules()["roles"].items():
        for suf in r["suffixes"]:
            if stem.endswith(suf) and len(suf) > blen:
                best, blen = role, len(suf)
    return best


def inspect(path: Path, role: str | None = None) -> dict:
    path = Path(path)
    r = rules()
    role = role or role_for(path.name)
    if role not in r["roles"]:
        raise ForgeError(f"unknown texture role {role}", "roles: " + ", ".join(r["roles"]))
    try:
        info = dds.parse(path.read_bytes())
    except ForgeError as e:
        raise ForgeError(f"{path.name}: {e}", e.fix)
    rr = r["roles"][role]
    errors, warnings = [], []
    w, h = info["width"], info["height"]
    compressed = info["format_name"].startswith("BC")
    if compressed and (w % 4 or h % 4):
        errors.append({"code": "TEX-BLOCK-SIZE", "message": f"{w}x{h}: a block-compressed texture needs sides that divide by 4",
                       "fix": "resize the source image"})
    elif (w & (w - 1) or h & (h - 1)) and rr["mips"]:
        warnings.append({"code": "TEX-NOT-POW2", "message": f"{w}x{h} is not a power of two; every vanilla world texture is",
                         "fix": "resize to powers of two unless it is an interface image"})
    full = max(w, h).bit_length()
    allowed_single = any(k in str(path).lower() for k in r["single_mip_allowed"])
    if rr["mips"] and info["mips"] != full and not (info["mips"] == 1 and allowed_single):
        warnings.append({"code": "TEX-MIPS", "message": f"{info['mips']} mips, a full chain is {full}",
                         "fix": "f4forge tex convert (generates mips)"})
    if max(w, h) > r["max_dimension"]:
        errors.append({"code": "TEX-TOO-BIG", "message": f"{max(w, h)} px exceeds {r['max_dimension']}", "fix": "split it or lower the resolution: Direct3D 11 cannot create it"})
    expected = [rr["format"]] + [rr[k] for k in ("format_alpha", "format_noalpha") if k in rr] + r["also_good"]
    if info["format_name"] not in expected:
        warnings.append({"code": "TEX-FORMAT", "message": f"{info['format_name']} for a {role} texture; vanilla uses "
                         f"{' or '.join(expected)}", "fix": f"f4forge tex convert --role {role}"})
    if info.get("payload_expected") is not None and info["payload_bytes"] < info["payload_expected"]:
        errors.append({"code": "TEX-TRUNCATED", "message": f"payload {info['payload_bytes']} < {info['payload_expected']} bytes",
                       "fix": "re-export the texture"})
    return {"file": str(path), "role": role, **{k: info[k] for k in ("width", "height", "mips", "format_name", "cubemap")},
            "vram_mb": round(info["payload_bytes"] / 1048576, 2),
            "ok": not errors, "errors": errors, "warnings": warnings, "fact": r["fact"]}


def texconv() -> Path:
    from .tools import tool_path
    d = tool_path("directxtex")
    if not d or not (d / "texconv.exe").is_file():
        raise ForgeError("texconv is not installed", "f4forge tools sync --only directxtex --approve")
    return d / "texconv.exe"


def convert(src: Path, out_dir: Path, role: str | None = None, alpha: bool = False, fmt: str | None = None,
            name: str | None = None) -> dict:
    r = rules()
    role = role or role_for(name or src.name)
    if role not in r["roles"]:
        raise ForgeError(f"unknown texture role {role}", "roles: " + ", ".join(r["roles"]))
    rr = r["roles"][role]
    fmt = fmt or (rr.get("format_alpha") if alpha and "format_alpha" in rr else rr["format"])
    out_dir.mkdir(parents=True, exist_ok=True)
    # --ignore-srgb: with an sRGB or gAMA tag in the PNG (Photoshop, GIMP and many exporters write one) texconv would
    # linearise the pixels for a UNORM target: colours come out far too dark and normal maps tilt.
    argv = [str(texconv()), "-nologo", "-y", "-f", fmt, "-m", "0" if rr["mips"] else "1", "--ignore-srgb", "-o", str(out_dir)]
    argv.append(str(src))
    res = run(argv, timeout=600)
    produced = out_dir / (Path(src).stem + ".dds")
    if not res["ok"] or not produced.is_file():
        raise ForgeError("texconv failed: " + tool_excerpt(tool_output(res), limit=800, edge=200),
                         "check the input image (the error lines above name what texconv rejected)", file=str(src))
    final = produced
    if name and Path(name).stem != produced.stem:
        final = out_dir / (Path(name).stem + ".dds")
        produced.replace(final)
    return {"input": str(src), "output": str(final), "role": role, "format": fmt, "inspect": inspect(final, role)}
