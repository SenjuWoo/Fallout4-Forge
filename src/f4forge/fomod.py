"""Basic FOMOD: fomod/info.xml and fomod/ModuleConfig.xml with a required group (the main files) and an optional
group (one folder per option under Options/<Name>/), generation, validation and an install simulation.
Schema: the FOMOD ModuleConfig format (fomod-docs.readthedocs.io; ModuleConfig.xsd 5.0).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape


def generate(manifest: dict, entries: list[str]) -> dict[str, bytes]:
    name = escape(manifest["name"])
    info = (f'<?xml version="1.0" encoding="UTF-8"?>\n<fomod>\n  <Name>{name}</Name>\n  <Author>{escape(manifest.get("author") or "")}</Author>\n'
            f'  <Version>{escape(manifest["version"])}</Version>\n  <Description>{escape(manifest.get("description") or "")}</Description>\n'
            f'  <Groups>\n    <element>Fallout 4</element>\n  </Groups>\n</fomod>\n')
    options = sorted({e.split("/")[1] for e in entries if e.lower().startswith("options/") and e.count("/") >= 2})
    opt_xml = ""
    if options:
        plugins = "".join(
            f'\n            <plugin name="{escape(o)}">\n              <description>{escape(o)}</description>\n'
            f'              <files><folder source="Options/{escape(o)}" destination="" priority="0"/></files>\n'
            f'              <typeDescriptor><type name="Optional"/></typeDescriptor>\n            </plugin>' for o in options)
        opt_xml = (f'\n  <installSteps order="Explicit">\n    <installStep name="Options">\n      <optionalFileGroups order="Explicit">\n'
                   f'        <group name="Optional files" type="SelectAny">\n          <plugins order="Explicit">{plugins}\n'
                   f'          </plugins>\n        </group>\n      </optionalFileGroups>\n    </installStep>\n  </installSteps>')
    module = (f'<?xml version="1.0" encoding="UTF-8"?>\n<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
              f'xsi:noNamespaceSchemaLocation="http://qconsulting.ca/fo3/ModConfig5.0.xsd">\n  <moduleName>{name}</moduleName>\n'
              f'  <requiredInstallFiles>\n    <folder source="Data" destination=""/>\n  </requiredInstallFiles>{opt_xml}\n</config>\n')
    return {"fomod/info.xml": info.encode("utf-8"), "fomod/ModuleConfig.xml": module.encode("utf-8")}


def _parse(data: bytes):
    return ET.fromstring(data.lstrip(b"\xef\xbb\xbf"))


def validate_xml(zf) -> list[dict]:
    errs = []
    names = {n.lower(): n for n in zf.namelist()}
    mc = names.get("fomod/moduleconfig.xml")
    if not mc:
        return [{"code": "FOMOD-NO-CONFIG", "message": "fomod/ folder without ModuleConfig.xml", "fix": "add ModuleConfig.xml"}]
    try:
        root = _parse(zf.read(mc))
    except ET.ParseError as e:
        return [{"code": "FOMOD-XML", "message": f"ModuleConfig.xml does not parse: {e}", "fix": "fix the XML"}]
    if root.tag != "config":
        errs.append({"code": "FOMOD-ROOT", "message": f"root <{root.tag}> must be <config>", "fix": ""})
    if root.find("moduleName") is None:
        errs.append({"code": "FOMOD-NAME", "message": "<moduleName> missing", "fix": ""})
    from .guards import safe_relative
    for el in root.iter():
        if el.tag in ("file", "folder"):
            for attr in ("source", "destination"):
                v = (el.get(attr) or "").replace("\\", "/").strip("/")
                if v and safe_relative(v) is None:
                    errs.append({"code": "FOMOD-PATH", "message": f"{el.tag} {attr} {el.get(attr)!r} leaves the Data folder "
                                 "or is not a valid Windows name", "fix": "use a Data-relative path"})
    sources = [el.get("source") for el in root.iter() if el.tag in ("file", "folder") and el.get("source")]
    for s in sources:
        key = s.replace("\\", "/").lower().rstrip("/")
        if not any(n == key or n.startswith(key + "/") for n in names):
            errs.append({"code": "FOMOD-SOURCE", "message": f"source {s} is not in the archive", "fix": "fix the path"})
    for g in root.iter("group"):
        if g.get("type") not in ("SelectAny", "SelectAll", "SelectExactlyOne", "SelectAtMostOne", "SelectAtLeastOne"):
            errs.append({"code": "FOMOD-GROUP", "message": f"group {g.get('name')} has type {g.get('type')}", "fix": ""})
    if "fomod/info.xml" in names:
        try:
            _parse(zf.read(names["fomod/info.xml"]))
        except ET.ParseError as e:
            errs.append({"code": "FOMOD-INFO", "message": f"info.xml does not parse: {e}", "fix": "fix the XML"})
    return errs


SAFE_NAME = re.compile(r"[^A-Za-z0-9 _.-]")


# --- 0.2.0: FOMOD from a plan, and an installer engine (steps, groups, flags, conditional installs) ----------

PLAN_SCHEMA = "f4forge-fomod-plan/1"
GROUP_TYPES = ("SelectExactlyOne", "SelectAtMostOne", "SelectAtLeastOne", "SelectAll", "SelectAny")
OPTION_TYPES = ("Required", "Optional", "Recommended", "NotUsable", "CouldBeUsable")


def _files_xml(files: list[dict], indent: str) -> str:
    out = []
    for f in files:
        tag = "folder" if f.get("folder", str(f.get("source", "")).endswith("/")) else "file"
        src = escape(str(f["source"]).rstrip("/").replace("/", "\\"), {'"': "&quot;"})
        dst = escape(str(f.get("destination", "")).replace("/", "\\"), {'"': "&quot;"})
        out.append(f'{indent}<{tag} source="{src}" destination="{dst}" priority="{int(f.get("priority", 0))}"/>')
    return "\n".join(out)


def _dep_xml(dep: dict, indent: str) -> str:
    """{"operator": "And"|"Or", "flags": {"Name": "On"}} -> <dependencies> with flagDependency children."""
    flags = "\n".join(f'{indent}  <flagDependency flag="{escape(k, {chr(34): "&quot;"})}" value="{escape(str(v), {chr(34): "&quot;"})}"/>'
                      for k, v in (dep.get("flags") or {}).items())
    return f'{indent}<dependencies operator="{dep.get("operator", "And")}">\n{flags}\n{indent}</dependencies>'


def _shape_errors(plan: dict) -> list[str]:
    """Type checks for every value from_plan reads, so a malformed plan is a list of problems, not a crash."""
    errs = []
    # Values that reach the XML as written: text without control characters (XML 1.0 forbids them), whole-number
    # priorities, And/Or operators. Walked without recursion; a plan nested past any real installer is refused.
    stack = [(plan, 0)]
    while stack and len(errs) < 20:
        v, depth = stack.pop()
        if depth > 32:
            return ["the plan is nested deeper than any installer (32 levels)"]
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "priority" and (isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= 2 ** 31 - 1):
                    errs.append(f"priority {x!r} must be a whole number from 0")
                if k == "operator" and x not in (None, "And", "Or"):
                    errs.append(f"operator {x!r} must be And or Or")
                stack.append((k, depth + 1))
                stack.append((x, depth + 1))
        elif isinstance(v, list):
            stack.extend((x, depth + 1) for x in v)
        elif isinstance(v, str) and any(ord(ch) < 32 and ch not in "\t\n\r" for ch in v):
            errs.append(f"text {v[:40]!r} holds a control character")
    if errs:
        return errs

    def is_list_of_dicts(v):
        return v is None or (isinstance(v, list) and all(isinstance(x, dict) for x in v))

    def files(where, v):
        if not is_list_of_dicts(v):
            errs.append(f"{where}: files must be a list of objects")
            return
        for f in v or []:
            for k in ("source", "destination"):
                if k in f and f[k] is not None and not isinstance(f[k], str):
                    errs.append(f"{where}: {k} must be text")

    def flags(where, v):
        if v is not None and not (isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, (str, int, float, bool))
                                                              for k, x in v.items())):
            errs.append(f"{where}: flags must be an object of name: value")
    for k in ("name", "author", "version", "description", "image"):
        v = plan.get(k)
        allowed = (str, int, float) if k == "version" else (str,)
        if v is not None and not isinstance(v, allowed):
            errs.append(f"{k} must be text")
    files("required", plan.get("required"))
    if not is_list_of_dicts(plan.get("steps")):
        return errs + ["steps must be a list of objects"]
    for si, step in enumerate(plan.get("steps") or [], 1):
        if not isinstance(step.get("name", ""), str):
            errs.append(f"step {si}: name must be text")
        if step.get("visible") is not None and not isinstance(step["visible"], dict):
            errs.append(f"step {si}: visible must be an object")
        elif step.get("visible"):
            flags(f"step {si} visible", step["visible"].get("flags"))
        if not is_list_of_dicts(step.get("groups")):
            errs.append(f"step {si}: groups must be a list of objects")
            continue
        for gi, g in enumerate(step.get("groups") or [], 1):
            if not isinstance(g.get("name", ""), str):
                errs.append(f"step {si} group {gi}: name must be text")
            if not is_list_of_dicts(g.get("options")):
                errs.append(f"step {si} group {gi}: options must be a list of objects")
                continue
            for o in g.get("options") or []:
                if not isinstance(o.get("name", ""), str) or not isinstance(o.get("description", ""), str):
                    errs.append(f"step {si} group {gi}: option name and description must be text")
                files(f"option {o.get('name')}", o.get("files"))
                flags(f"option {o.get('name')}", o.get("flags"))
    if not is_list_of_dicts(plan.get("conditional")):
        return errs + ["conditional must be a list of objects"]
    for ci, c in enumerate(plan.get("conditional") or [], 1):
        files(f"conditional {ci}", c.get("files"))
        flags(f"conditional {ci}", c.get("flags"))
        if c.get("operator") not in (None, "And", "Or"):
            errs.append(f"conditional {ci}: operator must be And or Or")
    return errs


def validate_plan(plan: dict) -> list[str]:
    errs = []
    if not isinstance(plan, dict) or plan.get("schema") != PLAN_SCHEMA:
        return [f"schema must be {PLAN_SCHEMA!r}"]
    shape = _shape_errors(plan)
    if shape:
        return shape
    if not plan.get("name"):
        errs.append("name is required")
    from .guards import safe_relative

    def files_ok(where, files):
        for f in files or []:
            if not isinstance(f, dict) or not f.get("source"):
                errs.append(f"{where}: a file entry has no source")
            elif f.get("destination") and safe_relative(f["destination"]) is None:
                errs.append(f"{where}: destination {f['destination']!r} leaves the Data folder")
    files_ok("required", plan.get("required"))
    for si, step in enumerate(plan.get("steps") or [], 1):
        if not step.get("name"):
            errs.append(f"step {si}: no name")
        if not step.get("groups"):
            errs.append(f"step {si}: no groups")
        for gi, g in enumerate(step.get("groups") or [], 1):
            if not g.get("name"):
                errs.append(f"step {si} group {gi}: no name")
            if g.get("type") not in GROUP_TYPES:
                errs.append(f"step {si} group {gi}: type must be one of {', '.join(GROUP_TYPES)}")
            if not g.get("options"):
                errs.append(f"step {si} group {gi}: no options")
            for o in g.get("options") or []:
                if not o.get("name"):
                    errs.append(f"step {si} group {gi}: an option has no name")
                if o.get("type", "Optional") not in OPTION_TYPES:
                    errs.append(f"option {o.get('name')}: type must be one of {', '.join(OPTION_TYPES)}")
                files_ok(f"option {o.get('name')}", o.get("files"))
    for ci, c in enumerate(plan.get("conditional") or [], 1):
        if not (c.get("flags") and c.get("files")):
            errs.append(f"conditional {ci}: needs flags and files")
        files_ok(f"conditional {ci}", c.get("files"))
    if not (plan.get("required") or plan.get("steps")):
        errs.append("the plan installs nothing (required or steps)")
    return errs


def from_plan(plan: dict) -> dict[str, bytes]:
    """fomod/info.xml and fomod/ModuleConfig.xml (ModuleConfig 5.0) for a plan."""
    errs = validate_plan(plan)
    if errs:
        from .util import ForgeError
        raise ForgeError(f"the FOMOD plan has {len(errs)} problem(s): " + "; ".join(errs[:5]), "fix the plan")
    q = {'"': "&quot;"}
    info = (f'<?xml version="1.0" encoding="UTF-8"?>\n<fomod>\n  <Name>{escape(plan["name"])}</Name>\n'
            f'  <Author>{escape(plan.get("author", ""))}</Author>\n  <Version>{escape(str(plan.get("version", "")))}</Version>\n'
            f'  <Description>{escape(plan.get("description", ""))}</Description>\n'
            f'  <Groups>\n    <element>Fallout 4</element>\n  </Groups>\n</fomod>\n')
    parts = [f'<?xml version="1.0" encoding="UTF-8"?>\n<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
             f'xsi:noNamespaceSchemaLocation="http://qconsulting.ca/fo3/ModConfig5.0.xsd">\n  <moduleName>{escape(plan["name"])}</moduleName>']
    if plan.get("image"):
        parts.append(f'  <moduleImage path="{escape(plan["image"].replace("/", chr(92)), q)}"/>')
    if plan.get("required"):
        parts.append("  <requiredInstallFiles>\n" + _files_xml(plan["required"], "    ") + "\n  </requiredInstallFiles>")
    if plan.get("steps"):
        steps = []
        for step in plan["steps"]:
            vis = ""
            if step.get("visible"):
                vis = "\n      <visible>\n" + _dep_xml(step["visible"], "        ") + "\n      </visible>"
            groups = []
            for g in step["groups"]:
                opts = []
                for o in g["options"]:
                    img = f'\n                <image path="{escape(o["image"].replace("/", chr(92)), q)}"/>' if o.get("image") else ""
                    files = ("\n                <files>\n" + _files_xml(o["files"], "                  ") + "\n                </files>") if o.get("files") else ""
                    flags = ("\n                <conditionFlags>\n" + "\n".join(
                        f'                  <flag name="{escape(k, q)}">{escape(str(v))}</flag>' for k, v in o["flags"].items())
                        + "\n                </conditionFlags>") if o.get("flags") else ""
                    opts.append(f'              <plugin name="{escape(o["name"], q)}">\n'
                                f'                <description>{escape(o.get("description", o["name"]))}</description>{img}{files}{flags}\n'
                                f'                <typeDescriptor><type name="{o.get("type", "Optional")}"/></typeDescriptor>\n'
                                f'              </plugin>')
                groups.append(f'          <group name="{escape(g["name"], q)}" type="{g["type"]}">\n'
                              f'            <plugins order="Explicit">\n' + "\n".join(opts) + "\n            </plugins>\n          </group>")
            steps.append(f'    <installStep name="{escape(step["name"], q)}">{vis}\n      <optionalFileGroups order="Explicit">\n'
                         + "\n".join(groups) + "\n      </optionalFileGroups>\n    </installStep>")
        parts.append('  <installSteps order="Explicit">\n' + "\n".join(steps) + "\n  </installSteps>")
    if plan.get("conditional"):
        pats = []
        for c in plan["conditional"]:
            pats.append("      <pattern>\n" + _dep_xml({"operator": c.get("operator", "And"), "flags": c["flags"]}, "        ")
                        + "\n        <files>\n" + _files_xml(c["files"], "          ") + "\n        </files>\n      </pattern>")
        parts.append("  <conditionalFileInstalls>\n    <patterns>\n" + "\n".join(pats) + "\n    </patterns>\n  </conditionalFileInstalls>")
    parts.append("</config>\n")
    return {"fomod/info.xml": info.encode("utf-8"), "fomod/ModuleConfig.xml": "\n".join(parts).encode("utf-8")}


def _deps_met(dep_el, flags: dict) -> bool:
    if dep_el is None:
        return True
    op = (dep_el.get("operator") or "And").lower()
    results = []
    for ch in dep_el:
        if ch.tag == "flagDependency":
            results.append(flags.get(ch.get("flag")) == (ch.get("value") or ""))
        elif ch.tag == "dependencies":
            results.append(_deps_met(ch, flags))
        else:
            results.append(False)  # file/game/version dependencies: not knowable here, treated as unmet
    if not results:
        return True
    return all(results) if op == "and" else any(results)


def install(view, selections: list[str] | None = None) -> dict:
    """Run a FOMOD installer over a zip-like view (namelist/read). selections name options to pick (case-insensitive);
    a group without a picked option takes its Required/Recommended options, and a SelectExactlyOne group its first.
    Returns the file map destination -> source in install order (later entries win) and the decisions taken."""
    names = {n.replace("\\", "/").lower(): n for n in view.namelist() if not n.endswith("/")}
    mc = names.get("fomod/moduleconfig.xml")
    if not mc:
        from .util import ForgeError
        raise ForgeError("no fomod/ModuleConfig.xml", "this mod has no FOMOD installer")
    try:
        root = _parse(view.read(mc))
    except ET.ParseError as e:
        from .util import ForgeError
        raise ForgeError(f"fomod/ModuleConfig.xml does not parse: {e}",
                         "fix the XML (f4forge validate <zip> lists the FOMOD problems without installing)")
    picked = {c.lower() for c in (selections or [])}
    from .guards import safe_relative
    rejected: list[str] = []
    files: dict[str, tuple[str, str]] = {}
    flags: dict[str, str] = {}
    decisions = []

    def place(el):
        src = (el.get("source") or "").replace("\\", "/").strip("/")
        raw_dst = (el.get("destination") or "").replace("\\", "/").rstrip("/")
        if raw_dst and safe_relative(raw_dst) is None:
            rejected.append(raw_dst)
            return
        dst = raw_dst
        # keyed case-insensitively (a later install replaces an earlier one), shown with the archive's own case;
        # a destination or archive name that would leave the Data folder (absolute, drive, '..') is rejected
        def put(shown, real):
            safe = safe_relative(shown)
            if safe is None or safe_relative(real) is None:
                rejected.append(shown)
                return
            files.pop(safe.lower(), None)
            files[safe.lower()] = (safe, real)
        if el.tag == "file":
            real = names.get(src.lower())
            if real:
                put(dst or real.replace("\\", "/").rsplit("/", 1)[-1], real)
        elif el.tag == "folder":
            pre = src.lower() + "/" if src else ""
            for low, real in names.items():
                if low.startswith(pre) and not low.startswith("fomod/"):
                    put(((dst + "/") if dst else "") + real.replace("\\", "/")[len(pre):], real)

    req = root.find("requiredInstallFiles")
    for el in (req if req is not None else []):
        place(el)
    steps = root.find("installSteps")
    for step in (steps if steps is not None else []):
        vis = step.find("visible")
        if vis is not None and not _deps_met(vis.find("dependencies") if vis.find("dependencies") is not None else vis, flags):
            decisions.append({"step": step.get("name"), "skipped": "not visible"})
            continue
        for g in step.iter("group"):
            opts = list(g.iter("plugin"))
            gtype = g.get("type")

            def otype(p):
                t = p.find("typeDescriptor/type")
                return t.get("name") if t is not None else "Optional"
            chosen = [p for p in opts if p.get("name", "").lower() in picked and otype(p) != "NotUsable"]
            if gtype == "SelectAll":
                chosen = opts
            if not chosen:
                chosen = [p for p in opts if otype(p) in ("Required", "Recommended")]
                if not chosen and gtype in ("SelectExactlyOne", "SelectAtLeastOne") and opts:
                    chosen = [opts[0]]
            if gtype in ("SelectExactlyOne", "SelectAtMostOne"):
                chosen = chosen[:1]
            chosen += [p for p in opts if otype(p) == "Required" and p not in chosen]
            decisions.append({"step": step.get("name"), "group": g.get("name"), "type": gtype,
                              "chosen": [p.get("name") for p in chosen]})
            for p in chosen:
                for el in (p.find("files") if p.find("files") is not None else []):
                    place(el)
                for fl in (p.find("conditionFlags") if p.find("conditionFlags") is not None else []):
                    flags[fl.get("name")] = (fl.text or "")
    cfi = root.find("conditionalFileInstalls/patterns")
    for pat in (cfi if cfi is not None else []):
        if _deps_met(pat.find("dependencies"), flags):
            for el in (pat.find("files") if pat.find("files") is not None else []):
                place(el)
            decisions.append({"conditional": True, "flags": {d.get("flag"): d.get("value") for d in pat.iter("flagDependency")}})
    return {"files": {shown: real for shown, real in files.values()}, "flags": flags, "decisions": decisions,
            "rejected": sorted(set(rejected))}


def simulate(zf, choices: list[str] | None = None) -> dict:
    """The 0.1 API, now backed by the installer engine."""
    r = install(zf, choices)
    return {"files": sorted(r["files"]), "count": len(r["files"]), "flags": r["flags"], "decisions": r["decisions"],
            "rejected": r["rejected"]}


def build_package(plan: dict, source: Path, out: Path, game_root: Path | None = None) -> dict:
    """The source folder plus fomod/ from the plan, as a deterministic zip (out ends in .zip) or a folder."""
    import shutil
    import zipfile

    from .guards import detect_game_root, guard_write_target
    guard_write_target(out, game_root or detect_game_root())
    gen = from_plan(plan)
    files = sorted((p for p in source.rglob("*") if p.is_file() and not p.relative_to(source).as_posix().lower().startswith("fomod/")),
                   key=lambda p: p.relative_to(source).as_posix().lower())
    missing = []
    names = {p.relative_to(source).as_posix().lower() for p in files}
    for el in ET.fromstring(gen["fomod/ModuleConfig.xml"]).iter():
        if el.tag in ("file", "folder") and el.get("source"):
            key = el.get("source").replace("\\", "/").lower().rstrip("/")
            if not any(n == key or n.startswith(key + "/") for n in names):
                missing.append(el.get("source"))
    if missing:
        from .util import ForgeError
        raise ForgeError(f"{len(missing)} plan source(s) not in {source}: {', '.join(sorted(set(missing))[:5])}",
                         "fix the plan paths or the source folder layout")
    if out.suffix.lower() == ".zip":
        from .package import _zip
        _zip(list(gen.items()) + [(p.relative_to(source).as_posix(), p.read_bytes()) for p in files], out)
        with zipfile.ZipFile(out) as zf:
            errs = validate_xml(zf)
    else:
        if out.exists() and any(out.iterdir()):
            from .util import ForgeError
            raise ForgeError(f"{out} is not empty", "pick an empty folder or a .zip path")
        for p in files:
            dst = out / p.relative_to(source)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
        for name, data in gen.items():
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_bytes(data)
        from .modinspect import _FolderZip
        errs = validate_xml(_FolderZip(out))
    return {"out": str(out), "files": len(files) + len(gen), "ok": not errs, "errors": errs}


def test_install(target: Path, selections: list[str] | None, out: Path | None, game_root: Path | None) -> dict:
    """Install a FOMOD (zip or folder) with the given selections into a sandbox Data folder, then inspect the result
    the way f4forge mod inspect does. The sandbox is a temporary folder unless out is given."""
    import shutil
    import tempfile
    import zipfile
    from .modinspect import _FolderZip, inspect_folder
    from .util import ForgeError
    tmp = None
    if target.is_dir():
        view = _FolderZip(target)
        read = lambda n: (target / n).read_bytes()  # noqa: E731
    elif target.suffix.lower() == ".zip":
        try:
            zf = zipfile.ZipFile(target)
        except zipfile.BadZipFile as e:
            raise ForgeError(f"cannot open {target.name}: {e}", "check the archive")
        view, read = zf, zf.read
    else:
        raise ForgeError(f"{target.name}: pass a FOMOD folder or .zip", "unpack .7z/.rar first, or use f4forge mod inspect")
    if out:
        from .guards import detect_game_root, guard_write_target
        guard_write_target(out, game_root or detect_game_root())
    r = install(view, selections)
    # A file and a folder with the same name cannot both exist on disk; say which, before writing anything.
    low = {d.lower() for d in r["files"]}
    clash = sorted(d for d in r["files"] if any("/".join(d.lower().split("/")[:i]) in low for i in range(1, d.count("/") + 1)))
    if clash:
        parent = next(a for a in sorted(low) if clash[0].lower().startswith(a + "/"))
        raise ForgeError(f"the FOMOD installs both a file and a folder named {parent} (e.g. {clash[0]})",
                         "rename the file or the folder in the archive, then test-install again")
    dest = out or Path(tempfile.mkdtemp(prefix="f4f-fomod-"))
    tmp = None if out else dest
    try:
        if out and out.exists() and any(out.iterdir()):
            raise ForgeError(f"{out} is not empty", "pick an empty folder")
        from .guards import inside
        written = []
        for dst, src in r["files"].items():
            p = dest / dst
            if not inside(p, dest):  # belt and braces after safe_relative
                r["rejected"].append(dst)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(read(src))
            written.append(dst)
        report = inspect_folder(dest, game_root, source_kind="fomod-install") if written else None
        return {"source": str(target), "selections": selections or [], "installed_files": len(written),
                "files": sorted(written)[:200], "flags": r["flags"], "decisions": r["decisions"],
                "rejected": r["rejected"],
                "sandbox": str(dest) if out else None,
                "inspect": {k: report[k] for k in ("categories", "plugins", "archives", "issues", "ok")} if report else None,
                "ok": bool(written) and (report or {}).get("ok", False) and not r["rejected"]}
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
