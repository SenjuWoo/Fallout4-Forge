"""Framework configs from one plan: RobCo Patcher INIs, Base Object Swapper *_SWAP.ini, an MCM menu.

    {"schema": "f4forge-framework-plan/1", "mod": "MyMod",
     "robco": [{"folder": "weapon", "file": "MyMod.ini",
                "patches": [{"filterByWeapons": ["Fallout4.esm|4822"], "attackDamage": 25}]}],
     "bos": {"file": "MyMod_SWAP.ini",
             "forms": [{"orig": "0x4822~Fallout4.esm", "swap": ["0x800~MyMod.esp"], "transforms": "NONE", "chance": "NONE"}],
             "references": [], "transforms": [], "filtered": [{"section": "Forms", "filter": ["DiamondCityLocation"], "rules": []}]},
     "mcm": {"modName": "MyMod", "displayName": "My Mod", "pluginRequirements": ["MyMod.esp"],
             "pages": [{"name": "General", "settings": [
                 {"type": "switcher", "id": "bEnabled", "section": "Main", "text": "Enabled", "default": true},
                 {"type": "slider", "id": "fScale", "section": "Main", "text": "Scale", "min": 0, "max": 2, "step": 0.1, "default": 1},
                 {"type": "dropdown", "id": "iMode", "section": "Main", "text": "Mode", "options": ["A", "B"], "default": 0},
                 {"type": "hotkey", "id": "ToggleKey", "text": "Toggle", "action": {"type": "CallFunction", "form": "MyMod.esp|800", "function": "Toggle"}}]}]}}

Output goes into a Data-relative folder (a project's data/). Every file is checked by the forge's own validators
(fact robco.syntax, bos.syntax, mcm.schema) before the command reports success.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .util import KNOWLEDGE_DIR, ForgeError, load_json

SCHEMA = "f4forge-framework-plan/1"
SOURCE_BY_PREFIX = {"b": "ModSettingBool", "i": "ModSettingInt", "f": "ModSettingFloat", "s": "ModSettingString"}
SOURCE_BY_TYPE = {"switcher": "ModSettingBool", "hiddenSwitcher": "ModSettingBool", "slider": "ModSettingFloat",
                  "stepper": "ModSettingInt", "dropdown": "ModSettingInt", "textinput": "ModSettingString",
                  "textinputFloat": "ModSettingFloat"}


def _val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return ",".join(_val(x) for x in v)
    return str(v)


def robco_text(entry: dict) -> str:
    lines = [f"// {entry['comment']}"] if entry.get("comment") else []
    for patch in entry.get("patches") or []:
        lines.append(":".join(f"{k}={_val(v)}" for k, v in patch.items()))
    return "\n".join(lines) + "\n"


def bos_text(bos: dict) -> str:
    def rule(r: dict, kind: str) -> str:
        if kind == "transforms":
            return "|".join([r["orig"], r.get("transforms", "NONE"), str(r.get("chance", "NONE"))])
        swap = r.get("swap")
        swap = ",".join(swap) if isinstance(swap, list) else str(swap)
        return "|".join([r["orig"], swap, r.get("transforms", "NONE"), str(r.get("chance", "NONE"))])
    out = []
    for kind, section in (("forms", "Forms"), ("references", "References"), ("transforms", "Transforms")):
        rows = bos.get(kind) or []
        if rows:
            out.append(f"[{section}]")
            out += [rule(r, kind) for r in rows]
            out.append("")
    for f in bos.get("filtered") or []:
        out.append(f"[{f['section']}|{','.join(f['filter'])}]")
        kind = "transforms" if f["section"] == "Transforms" else "forms"
        out += [rule(r, kind) for r in f.get("rules") or []]
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def _source(s: dict) -> str:
    if s.get("sourceType"):
        return s["sourceType"]
    p = str(s.get("id", ""))[:1]
    if p in SOURCE_BY_PREFIX and len(str(s["id"])) > 1 and str(s["id"])[1:2].isupper():
        return SOURCE_BY_PREFIX[p]
    return SOURCE_BY_TYPE.get(s["type"], "ModSettingInt")


def _ini_value(v, source: str) -> str:
    if source == "ModSettingBool":
        return "1" if v in (True, 1, "1", "true", "True") else "0"
    if source == "ModSettingFloat":
        return f"{float(v or 0):.6f}"
    if source == "ModSettingInt":
        return str(int(v or 0))
    return str(v if v is not None else "")


def mcm_files(mcm: dict) -> dict[str, str]:
    """config.json, settings.ini and (when hotkeys exist) keybinds.json for MCM/Config/<modName>/."""
    ini: dict[str, list[str]] = {}
    keybinds = []
    pages = []
    for page in mcm.get("pages") or [{"name": "", "settings": mcm.get("settings") or []}]:
        content = []
        for s in page.get("settings") or []:
            t = s["type"]
            c = {"type": t}
            if s.get("text") is not None:
                c["text"] = s["text"]
            if s.get("help"):
                c["help"] = s["help"]
            if t == "hotkey":
                c["id"] = s["id"]
                keybinds.append({"id": s["id"], "desc": s.get("text", s["id"]), "action": s["action"]})
            elif t in SOURCE_BY_TYPE:
                src = _source(s)
                section = s.get("section", "Main")
                if src.startswith("ModSetting"):
                    c["id"] = f"{s['id']}:{section}"
                    ini.setdefault(section, []).append(f"{s['id']}={_ini_value(s.get('default'), src)}")
                vo = {"sourceType": src}
                for k in ("min", "max", "step", "options", "sourceForm", "propertyName"):
                    if k in s:
                        vo[k] = s[k]
                c["valueOptions"] = vo
            elif t == "button" and s.get("action"):
                c["action"] = s["action"]
            content.append(c)
        pages.append({"pageDisplayName": page.get("name") or mcm.get("displayName"), "content": content})
    doc = {"modName": mcm["modName"], "displayName": mcm.get("displayName", mcm["modName"]),
           "minMcmVersion": mcm.get("minMcmVersion", 1.1)}
    if mcm.get("pluginRequirements"):
        doc["pluginRequirements"] = mcm["pluginRequirements"]
    if len(pages) == 1:
        doc["content"] = pages[0]["content"]
    else:
        doc["pages"] = pages
    files = {"config.json": json.dumps(doc, indent=2, ensure_ascii=False) + "\n"}
    if ini:
        files["settings.ini"] = "".join(f"[{sec}]\n" + "\n".join(rows) + "\n\n" for sec, rows in ini.items()).rstrip("\n") + "\n"
    if keybinds:
        files["keybinds.json"] = json.dumps({"modName": mcm["modName"], "keybinds": keybinds}, indent=2) + "\n"
    return files


def _shape_errors(plan: dict) -> list[str]:
    """Type checks for every value validate_plan and build read, so a malformed plan is a list of problems."""
    def dicts(v):
        return v is None or (isinstance(v, list) and all(isinstance(x, dict) for x in v))
    errs = []
    if not dicts(plan.get("robco")):
        errs.append("robco must be a list of objects")
    else:
        errs += [f"robco #{i}: patches must be a list of objects" for i, e in enumerate(plan.get("robco") or [], 1)
                 if not dicts(e.get("patches"))]
    bos = plan.get("bos")
    if bos is not None and not isinstance(bos, dict):
        errs.append("bos must be an object")
    elif bos:
        errs += [f"bos {k} must be a list of objects" for k in ("forms", "references", "transforms", "filtered")
                 if not dicts(bos.get(k))]
        errs += ["bos filtered: section must be text, filter a list, rules a list of objects"
                 for f in (bos.get("filtered") or []) if isinstance(f, dict)
                 and not (isinstance(f.get("section"), str) and isinstance(f.get("filter"), list) and dicts(f.get("rules")))]
    mcm = plan.get("mcm")
    if mcm is not None and not isinstance(mcm, dict):
        errs.append("mcm must be an object")
    elif mcm:
        if not dicts(mcm.get("pages")) or not dicts(mcm.get("settings")):
            errs.append("mcm: pages and settings must be lists of objects")
        else:
            errs += ["mcm: page settings must be a list of objects" for p in mcm.get("pages") or [] if not dicts(p.get("settings"))]
    return errs


def validate_plan(plan: dict) -> list[str]:
    errs = []
    if not isinstance(plan, dict) or plan.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA!r}"]
    from .guards import unsafe_name
    shape = _shape_errors(plan)
    if shape:
        return shape
    robco_folders = load_json(KNOWLEDGE_DIR / "robco.json")["folders"]
    for i, e in enumerate(plan.get("robco") or [], 1):
        if unsafe_name(str(e.get("file", ""))):
            errs.append(f"robco #{i}: file {e.get('file')!r} is not a valid Windows file name")
        if e.get("folder") not in robco_folders:
            errs.append(f"robco #{i}: folder must be one of {', '.join(robco_folders)}")
        if not re.fullmatch(r"[^\\/:*?\"<>|]+\.ini", str(e.get("file", ""))) or ".." in str(e.get("file", "")):
            errs.append(f"robco #{i}: file must be a plain *.ini name")
        if not e.get("patches"):
            errs.append(f"robco #{i}: patches is empty")
    bos = plan.get("bos")
    if bos:
        if (not str(bos.get("file", "")).lower().endswith("_swap.ini") or any(c in bos["file"] for c in "/\\:")
                or ".." in bos["file"] or unsafe_name(bos["file"])):
            errs.append("bos: file must be a plain <Name>_SWAP.ini name")
        for kind in ("forms", "references", "transforms"):
            for j, r in enumerate(bos.get(kind) or [], 1):
                if not r.get("orig") or (kind != "transforms" and not r.get("swap")):
                    errs.append(f"bos {kind} #{j}: needs orig{'' if kind == 'transforms' else ' and swap'}")
    mcm = plan.get("mcm")
    if mcm:
        mod_name = str(mcm.get("modName", ""))
        if not re.fullmatch(r"[A-Za-z0-9_ .-]+", mod_name) or ".." in mod_name or unsafe_name(mod_name):
            errs.append("mcm: modName is required (letters, digits, space, _ . -; not a device name, not ending in a dot "
                        "or space)")
        for p in mcm.get("pages") or [{"settings": mcm.get("settings") or []}]:
            for s in p.get("settings") or []:
                if not s.get("type"):
                    errs.append("mcm: a setting has no type")
                elif s["type"] in SOURCE_BY_TYPE and not s.get("id") and not s.get("sourceForm"):
                    errs.append(f"mcm: {s['type']} '{s.get('text', '')}' needs an id")
                elif s["type"] in SOURCE_BY_TYPE and s.get("default") is not None:
                    try:
                        _ini_value(s["default"], _source(s))
                    except (TypeError, ValueError):
                        errs.append(f"mcm: {s.get('id')} default {s['default']!r} is not a {_source(s)} value")
                elif s["type"] == "hotkey" and not (s.get("id") and s.get("action")):
                    errs.append("mcm: a hotkey needs id and action")
    if not (plan.get("robco") or bos or mcm):
        errs.append("the plan builds nothing (robco, bos or mcm)")
    return errs


def build(plan: dict, out_root: Path, load_order: set[str] | None = None) -> dict:
    from . import frameworks_cfg, mcm as mcm_mod
    errs = validate_plan(plan)
    if errs:
        raise ForgeError(f"the framework plan has {len(errs)} problem(s): " + "; ".join(errs[:5]), "fix the plan")
    written, results = [], []
    for e in plan.get("robco") or []:
        p = out_root / "F4SE" / "Plugins" / "RobCo_Patcher" / e["folder"] / e["file"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(robco_text(e), encoding="utf-8", newline="\n")
        written.append(p)
        r = frameworks_cfg.robco_validate(p, e["folder"], load_order)
        results.append({"kind": "robco", "file": str(p), "ok": r["ok"], "patches": r["patches"],
                        "errors": r["errors"], "warnings": r["warnings"][:10]})
    if plan.get("bos"):
        p = out_root / plan["bos"]["file"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(bos_text(plan["bos"]), encoding="utf-8", newline="\n")
        written.append(p)
        r = frameworks_cfg.bos_validate(p)
        results.append({"kind": "bos", "file": str(p), "ok": r["ok"], "rules": r["rules"], "errors": r["errors"],
                        "warnings": r["warnings"][:10]})
    if plan.get("mcm"):
        d = out_root / "MCM" / "Config" / plan["mcm"]["modName"]
        d.mkdir(parents=True, exist_ok=True)
        for name, text in mcm_files(plan["mcm"]).items():
            (d / name).write_text(text, encoding="utf-8", newline="\n")
            written.append(d / name)
        r = mcm_mod.validate(d, load_order)
        results.append({"kind": "mcm", "file": str(d), "ok": r["ok"], "controls": r.get("controls"),
                        "errors": r["errors"], "warnings": r["warnings"][:10]})
    return {"out": str(out_root), "written": [str(p) for p in written], "results": results,
            "ok": all(r["ok"] for r in results)}
