"""f4forge command line. Every command prints JSON on stdout (compact; --pretty indents).

Exit codes: 0 ok, 1 findings, 2 named failure, 3 forge bug. Each run is logged as one JSON line
in <forge home>/logs/f4forge.log.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import __version__
from .util import ForgeError, emit

EXIT_CODES = {"0": "ok", "1": "findings", "2": "named failure", "3": "forge bug"}


class ForgeParser(argparse.ArgumentParser):
    """Usage errors become a named failure in JSON instead of argparse's text and exit: one envelope on stdout
    (error, fix, next), nothing on stderr, exit 2."""

    def parse_args(self, args=None, namespace=None):
        # argparse reports a subcommand's unknown arguments from the root parser, whose usage line only lists the
        # commands; report them from the subcommand that was given, so the hint names its own usage and entry.
        ns, extras = self.parse_known_args(args, namespace)
        if extras:
            sub = subcommands(self).get(getattr(ns, "cmd", None) or "")
            (sub or self).error("unrecognized arguments: " + " ".join(extras))
        return ns

    def error(self, message):
        # Name what was wrong, suggest the nearest valid word, and show the real usage line of this (sub)command.
        import difflib
        import re
        hint = ""
        command = self.prog.split()[1] if len(self.prog.split()) > 1 else None
        # Python 3.15 puts its own "maybe you meant" between the word and the list; accept both wordings.
        m = re.search(r"invalid choice: '([^']*)'.*?\(choose from (.*)\)", message)
        if m:
            near = difflib.get_close_matches(m.group(1), re.findall(r"[\w-]+", m.group(2)), n=1)
            if near:
                hint = f"did you mean '{near[0]}'? "
                if command is None:
                    command = near[0]
        usage = " ".join(self.format_usage().split()).removeprefix("usage: ")
        if " " not in self.prog:  # the root parser's usage line only repeats the command list
            usage = "f4forge <command> [arguments] [--pretty]"
        nxt = f"f4forge capabilities {command}" if command else "f4forge capabilities"
        where = f"this command's arguments: {nxt}" if command else f"the command index: {nxt}"
        raise ForgeError(f"usage: {message}", f"{hint}usage: {usage} ({where})", next=nxt)


# --- commands --------------------------------------------------------------------

def cmd_doctor(args):
    from .doctor import run
    return run(args.game)


def cmd_capabilities(args):
    return capabilities(args.command, args.full), 0


LISTING_CEILING = 8192  # bytes: a default listing an agent reads whole stays under this; --full shows everything


def capabilities(command: str | None = None, full: bool = False) -> dict:
    """Generated from the parser, never a hand-kept list. By default a command index (name and summary, under
    8 KB); with a command name, that command's arguments; with full, every argument of every command (~25 KB)."""
    p = parser()
    cmds = []
    for name, sub in subcommands(p).items():
        if command is not None and name != command:
            continue
        if command is None and not full:
            cmds.append({"command": name, "help": sub.description or ""})
            continue
        opts = []
        for a in sub._actions:
            if a.dest in ("help", "pretty", "game"):
                continue
            opts.append({"name": a.option_strings[0] if a.option_strings else a.dest,
                         "required": bool(a.required) or not a.option_strings,
                         "choices": list(a.choices) if a.choices else None, "help": a.help or ""})
        cmds.append({"command": name, "help": sub.description or "", "args": opts})
    if command is not None and not cmds:
        import difflib
        near = difflib.get_close_matches(command, list(subcommands(p)), n=1)
        raise ForgeError(f"unknown command {command!r}", "f4forge capabilities (the command index) or one name, e.g. records",
                         next=f"f4forge capabilities {near[0]}" if near else "f4forge capabilities")
    out = {"forge": "Fallout 4 Forge", "version": __version__, "commands": cmds,
           "global": ["--game <folder>", "--pretty", "--json (accepted; output is always JSON)"], "exit_codes": EXIT_CODES}
    if command is None and not full:
        out["next"] = "f4forge capabilities <command> for one command's arguments; --full for every command's"
    return out


def subcommands(p: argparse.ArgumentParser) -> dict:
    for action in p._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def cmd_plan(args):
    from .knowledge import plan
    tier = None
    try:
        from .game import creation_kit, find_game
        tier = creation_kit(find_game(args.game)[0])["tier"]
    except ForgeError:
        tier = None
    return plan(" ".join(args.request), set(subcommands(parser())), tier), 0


def cmd_knowledge(args):
    from .knowledge import topic, topics
    if args.topic:
        return topic(args.topic), 0
    t = topics()
    return {"topics": t, "written": sum(1 for x in t if x["available"]), "hint": "f4forge knowledge <topic>"}, 0


def cmd_facts(args):
    from .knowledge import facts
    return facts(" ".join(args.query) if args.query else None), 0


def _home_report(name: str, rows) -> str:
    """Write a full report under <forge home>/reports; in a redirected process say where it was not written."""
    from . import redirect
    from .home import home_dir
    from .util import save_json
    full = home_dir() / "reports" / name
    why = redirect.home_write_block(home_dir())
    if why:
        return f"not written ({why})"
    save_json(full, rows)
    return str(full)


def cmd_game(args):
    from .game import report
    out = report(args.game, archives=args.archives, plugins=args.plugins)
    if args.archives:
        out["archives"]["full_list"] = _home_report("archives.json", out["archives"].pop("files"))
    return out, 0


def cmd_ba2(args):
    from pathlib import Path

    from . import ba2
    if args.action == "verify":
        targets = [Path(t) for t in args.targets]
        if args.all_installed:
            from .game import find_game
            from .util import ci_child
            root = find_game(args.game)[0]
            targets += sorted(ci_child(root, "Data").glob("*.ba2"))
        if not targets:
            raise ForgeError("ba2 verify needs archives or --all-installed", "f4forge ba2 verify --all-installed")
        rows = [ba2.verify(p, args.sample) for p in targets]
        bad = [r for r in rows if not r["ok"]]
        full = _home_report("ba2-verify.json", rows)
        by = {}
        for r in rows:
            if r["ok"]:
                k = f"v{r['version']} {r['type']}"
                by[k] = by.get(k, 0) + 1
        return {"archives": len(rows), "ok": len(rows) - len(bad), "errors": len(bad),
                "by_version_type": dict(sorted(by.items())), "first_errors": bad[:5], "full_result": str(full)}, \
            (0 if not bad else 1)
    if not args.targets:
        raise ForgeError(f"ba2 {args.action} needs a path", "f4forge ba2 --help")
    if args.action == "pack":
        if not args.out:
            raise ForgeError("ba2 pack needs --out <archive.ba2>", "f4forge ba2 pack <folder> --out <Mod - Main.ba2>")
        return ba2.pack(Path(args.targets[0]), Path(args.out), args.type, args.ba2_version, args.filter and [args.filter]), 0
    arc = ba2.Archive(Path(args.targets[0]))
    if args.action == "list":
        rows = ba2.list_entries(arc, args.filter, args.limit)
        return {**arc.summary(), "shown": len(rows), "entries": rows}, 0
    if not args.out:
        raise ForgeError("ba2 extract needs --out <folder>", "f4forge ba2 extract <archive> --out <folder>")
    out = Path(args.out)
    ba2.guard_out(out, _game_root_or_none(args))
    return ba2.extract(arc, out, args.filter), 0


def _resolve_plugin(name: str, args) -> "Path":
    """A plugin path, or a bare plugin name looked up in the installed game's Data."""
    from pathlib import Path
    p = Path(name)
    if p.is_file():
        return p
    from .game import find_game
    from .util import ci_path
    root = find_game(args.game)[0]
    hit = ci_path(root, "Data/" + name)
    if not hit:
        raise ForgeError(f"plugin not found: {name}", "pass a path, or a file name present in the game's Data")
    return hit


def cmd_plugin(args):
    from pathlib import Path

    from . import plugin as P
    if args.action == "inspect":
        return P.inspect(_resolve_plugin(args.target, args), args.edids, args.limit), 0
    if args.action == "esl-check":
        r = P.esl_check(_resolve_plugin(args.target, args))
        return r, (0 if r["ok"] else 1)
    from . import spriggit as S
    if args.action == "export":
        return S.export(_resolve_plugin(args.target, args), Path(args.out) if args.out else None, args.project), 0
    r = S.build(Path(args.target) if args.target else None, Path(args.out) if args.out else None, args.project)
    return r, (0 if r.get("ok", True) else 1)


def cmd_loadorder(args):
    from pathlib import Path

    from .game import find_game
    from .loadorder import load_order
    r = load_order(find_game(args.game)[0], Path(args.plugins_txt) if args.plugins_txt else None)
    if not args.full:
        r["order"] = r["order"][: args.limit]
    return r, (1 if r["missing_masters"] or r["missing_files"] else 0)


def _game_or_none(arg):
    from .game import find_game
    try:
        return find_game(arg)[0]
    except ForgeError:
        return None


def cmd_mod(args):
    from . import modinspect
    r = modinspect.inspect(args.target, _game_or_none(args.game))
    return r, (0 if r["ok"] else 1)


def cmd_vortex(args):
    from . import vortex
    game_root = _game_or_none(args.game)
    if args.action == "status":
        if not game_root:
            raise ForgeError("no Fallout 4 install found", "pass --game")
        return vortex.status(game_root), 0
    if args.action == "mods":
        return vortex.mods(game_root, args.filter, args.limit), 0
    if not args.what:
        raise ForgeError(f"vortex {args.action} needs an argument", f"f4forge vortex {args.action} <path or mod name>")
    if not game_root:
        raise ForgeError("no Fallout 4 install found", "pass --game")
    if args.action == "owner":
        r = vortex.owner(game_root, args.what, like=args.like, limit=args.limit)
        return r, (0 if r["count"] else 1)
    mod = vortex.find_mod(game_root, args.what)
    return {"mod": mod.name, **vortex.lost_files(game_root, mod)}, 0


def cmd_framework(args):
    from pathlib import Path

    from . import fwbuild
    from .util import load_json
    try:
        plan = load_json(Path(args.plan))
    except (OSError, ValueError) as e:
        raise ForgeError(f"cannot read the plan {args.plan}: {e}", "a framework plan is a JSON file")
    if args.action == "check":
        errs = fwbuild.validate_plan(plan)
        return {"plan": args.plan, "ok": not errs, "errors": errs, "schema": fwbuild.SCHEMA}, (0 if not errs else 1)
    if args.out:
        out = Path(args.out)
    else:
        from .project import find_project
        out = find_project(args.project) / "data"
    game_root = _game_or_none(args.game)
    lo = None
    if game_root:
        _guard_patch_target(out / "_", game_root)
        try:
            from .loadorder import load_order
            lo = {o["plugin"].lower() for o in load_order(game_root)["order"]}
            # Shape errors are build()'s to report; a plan that is not an object must not crash here.
            mcm = plan.get("mcm") if isinstance(plan, dict) else None
            reqs = mcm.get("pluginRequirements") if isinstance(mcm, dict) else None
            lo |= {x.lower() for x in reqs if isinstance(x, str)} if isinstance(reqs, list) else set()
        except ForgeError:
            lo = None
    r = fwbuild.build(plan, out, lo)
    return r, (0 if r["ok"] else 1)


def cmd_fomod(args):
    from pathlib import Path

    from . import fomod
    from .util import load_json
    if args.action == "test-install":
        r = fomod.test_install(Path(args.target), args.choose, Path(args.out) if args.out else None, _game_or_none(args.game))
        return r, (0 if r["ok"] else 1)
    try:
        plan = load_json(Path(args.target))
    except (OSError, ValueError, RecursionError) as e:
        raise ForgeError(f"cannot read the plan {args.target}: {e or type(e).__name__}", "a FOMOD plan is a JSON file")
    if args.action == "check":
        errs = fomod.validate_plan(plan)
        return {"plan": args.target, "ok": not errs, "errors": errs, "schema": fomod.PLAN_SCHEMA}, (0 if not errs else 1)
    if not (args.source and args.out):
        raise ForgeError("fomod build needs --source and --out", "f4forge fomod build plan.json --source <folder> --out X.zip")
    r = fomod.build_package(plan, Path(args.source), Path(args.out), _game_or_none(args.game))
    return r, (0 if r["ok"] else 1)


def cmd_mcp(args):
    from . import mcp_server
    if args.action == "config":
        return mcp_server.config_snippets(), 0
    if args.action == "tools":
        ts = mcp_server.tools(args.surface)
        return {"surface": args.surface, "count": len(ts), "tools": [{"name": x["name"], "annotations": x["annotations"]} for x in ts]}, 0
    # serve: the protocol owns stdout until stdin closes; no JSON result line and no invocation log after it
    raise SystemExit(mcp_server.serve(args.surface))


def cmd_xedit(args):
    from pathlib import Path

    from . import xedit
    from .game import find_game
    game_root = find_game(args.game)[0]
    if args.action == "dirty":
        r = xedit.dirty(game_root)
        return r, 0
    if not args.plugin:
        raise ForgeError("xedit clean needs a plugin", "f4forge xedit clean MyMod.esp --approve")
    r = xedit.clean(args.plugin, game_root, Path(args.out) if args.out else None, args.keep, args.timeout, args.approve)
    return r, (0 if r.get("ok", True) else 1)


def cmd_worker(args):
    from . import records as R
    if args.action == "build":
        return R.build(), 0
    st = R.status()
    return st, (0 if st["built"] and not st["stale"] else 1)


def _project_plugin_target(args):
    """--target, else the current project's build plugin (records then refresh the project's YAML tree)."""
    from pathlib import Path
    if args.target:
        return Path(args.target), None
    from .project import find_project, load_manifest, plugin_build_path
    root = find_project(getattr(args, "project", None))
    return plugin_build_path(root, load_manifest(root)), root


def _guard_out(args):
    """Every command's --out is checked in one place: only deploy, undeploy and ck write into the game folder,
    Data or mod-manager staging. Handlers with other write arguments (--target) call the guard themselves."""
    out = getattr(args, "out", None)
    if not out or args.fn in (cmd_deploy, cmd_undeploy, cmd_ck):
        return
    from .guards import guard_write_target
    guard_write_target(out, _game_or_none(getattr(args, "game", None)))


def _guard_patch_target(target, game_root):
    """Patch targets live in a project or workspace, never in the game's Data folder or Vortex staging (guards.py)."""
    from .guards import guard_write_target
    guard_write_target(target, game_root)


def _records_patch(args, game_root, plugins):
    from pathlib import Path

    from . import patchplan
    from . import records as R
    if not args.formkey:
        raise ForgeError("records patch needs a plan file", "f4forge records patch plan.json --target MyPatch.esp")
    plan_path = Path(args.formkey)
    if args.check:
        from .util import load_json
        try:
            errs = patchplan.validate(load_json(plan_path))
        except (OSError, ValueError) as e:
            errs = [{"operation": 0, "message": f"cannot read the plan: {e}", "fix": "a plan is a JSON file"}]
        return {"plan": str(plan_path), "ok": not errs, "errors": errs, "schema": patchplan.SCHEMA}, (0 if not errs else 1)
    plan = patchplan.load(plan_path)
    if args.target:
        target = Path(args.target)
    elif plan.get("target"):
        target = Path(plan["target"]) if Path(plan["target"]).is_absolute() else plan_path.parent / plan["target"]
    else:
        target, _ = _project_plugin_target(args)
    _guard_patch_target(target, game_root)
    if plugins is None and not any(op.get("op") == "override" for op in plan["operations"]):
        # New records need only the plugins they name. An override copies the winning record, and
        # which one wins only the whole load order knows.
        plugins = [n for n in patchplan.plugins_named(plan) if n.lower() != target.name.lower()]
    if plugins and target.is_file():
        # An existing target keeps its masters; the worker needs all of them in the load order (--plugins too).
        from .plugin import read_header
        plugins = plugins + [m for m in read_header(target)["masters"] if m.lower() not in {x.lower() for x in plugins}]
    plugins = plugins or None
    req = {"verb": "patch", **R.base_request(game_root, plugins), "target": str(target),
           "operations": plan["operations"], "light": bool(plan.get("light") or args.light)}
    r = R.call(req)
    if r.get("ok") and not args.no_validate:
        v = R.call(R.validate_request(game_root, target))
        r["validate"] = {k: v.get(k) for k in ("ok", "records", "dangling_links", "wrong_type_links", "errors")}
        r["ok"] = bool(v.get("ok"))
    return r, (0 if r.get("ok") else 1)


def _records_merge_leveled(args, game_root, plugins):
    from pathlib import Path

    from . import records as R
    if not args.target:
        raise ForgeError("records merge-leveled needs --target", "f4forge records merge-leveled --target LeveledMerge.esp")
    target = Path(args.target)
    _guard_patch_target(target, game_root)
    base = R.base_request(game_root, plugins)
    from .bashtags import tags_for
    tags = tags_for(game_root, base["load_order"])
    relev = sorted({n for n, t in tags.items() if "Relev" in t} | {x.lower() for x in (args.relev or [])})
    delev = sorted({n for n, t in tags.items() if "Delev" in t} | {x.lower() for x in (args.delev or [])})
    req = {"verb": "merge-leveled", **base, "target": str(target), "limit": args.limit, "mode": args.mode,
           "relev": relev, "delev": delev,
           "types": [t.strip().upper() for t in (args.type or "LVLI,LVLN").split(",")],
           "exclude": [x.strip() for x in (args.exclude or []) if x.strip()], "light": args.light}
    r = R.call(req, timeout=7200)
    r["semantics"] = {"mode": args.mode, "relev_plugins": len(relev), "delev_plugins": len(delev),
                      "rule": "Wrye Bash's list merger: every plugin adds references not seen yet; Delev plugins remove "
                              "what their masters list and they do not; Relev plugins re-assert their whole list and "
                              "header; untagged plugins copy header fields they set and OR the flags",
                      "tags_from": "plugin headers ({{BASH:...}}), Wrye Bash's taglist and the LOOT masterlist/userlist, "
                                   "then Data/BashTags/<plugin>.txt (wins); --relev/--delev add more"}
    if r.get("merged") and not args.no_validate:
        v = R.call(R.validate_request(game_root, target))
        r["validate"] = {k: v.get(k) for k in ("ok", "records", "dangling_links", "wrong_type_links", "errors")}
        r["ok"] = bool(v.get("ok"))
    return r, (0 if r.get("ok") else 1)


def cmd_records(args):
    from pathlib import Path

    from . import records as R
    from .game import find_game
    game_root = find_game(args.game)[0]
    plugins = [p.strip() for p in args.plugins.split(",")] if args.plugins else None
    if args.action == "find" and args.index:
        if not args.edid:
            raise ForgeError("records find --index needs --edid", "f4forge records find --index --edid 10mm")
        from .index import find_records, freshness
        rows = find_records(args.edid, args.limit, args.type, args.exact, args.plugin)
        out = {"source": "local index (f4forge index)", "count": len(rows), "results": rows}
        stale = (freshness(game_root) or {}).get("stale")
        if stale:
            out["stale"] = stale
            out["fix"] = "f4forge index (or search the live load order without --index)"
        return out, (0 if rows else 1)
    if args.action == "find":
        if not (args.edid or args.name or args.type):
            raise ForgeError("records find needs --edid, --name or --type", "f4forge records find --edid 10mm --type WEAP")
        req = {"verb": "find", **R.base_request(game_root, plugins), "edid": args.edid, "name": args.name,
               "type": args.type, "exact": args.exact, "limit": args.limit, "plugin": args.plugin}
        r = R.call(req)
        return r, (0 if r.get("count") else 1)
    if args.action == "show":
        if not args.formkey:
            raise ForgeError("records show needs a FormKey", "f4forge records show 004822:Fallout4.esm")
        return R.call({"verb": "show", **R.base_request(game_root, plugins), "formkey": args.formkey}), 0
    if args.action == "patch":
        return _records_patch(args, game_root, plugins)
    if args.action == "merge-leveled":
        return _records_merge_leveled(args, game_root, plugins)
    if args.action == "conflicts":
        if not args.plugin:
            raise ForgeError("records conflicts needs --plugin", "f4forge records conflicts --plugin MyMod.esp")
        return R.call({"verb": "conflicts", **R.base_request(game_root, plugins, [args.plugin]), "plugin": args.plugin,
                       "limit": args.limit}), 0
    target, project_root = _project_plugin_target(args)
    if args.action in ("new", "override"):
        _guard_patch_target(target, game_root)
    if args.action == "new" and args.edid:
        from .patchplan import EDID
        if not EDID.match(args.edid):
            raise ForgeError(f"EditorID {args.edid!r} has characters a plugin cannot keep (letters, digits and _ only)",
                             "f4forge records new --type MISC --edid My_Item01")
    from . import plugin as P
    floor = P.light_floor(P.read_header(target)) if target.is_file() else P.rules()["object_id_floor"]["default_floor"]
    if args.action == "validate":
        req = {"verb": "validate", **R.base_request(game_root, plugins), "target": str(target), "floor": floor}
        r = R.call(req)
        return r, (0 if r.get("ok") else 1)
    if args.action == "override":
        if not args.formkey:
            raise ForgeError("records override needs a FormKey", "f4forge records override 004822:Fallout4.esm --target X.esp")
        req = {"verb": "override", **R.base_request(game_root, plugins), "formkey": args.formkey, "target": str(target),
               "light": args.light}
    else:
        if not (args.type and args.edid):
            raise ForgeError("records new needs --type and --edid", "f4forge records new --type MISC --edid MyItem")
        req = {"verb": "new", "target": str(target), "type": args.type, "edid": args.edid, "light": args.light,
               "master": args.master, "floor": floor, "script": args.script, "start_enabled": args.start_enabled}
        if plugins:
            req.update(R.base_request(game_root, plugins))
    r = R.call(req)
    if project_root is not None and r.get("ok"):
        from . import spriggit as S
        r["yaml"] = S.export(target, None, str(project_root))
    return r, (0 if r.get("ok") else 1)


def cmd_papyrus(args):
    from pathlib import Path

    from . import papyrus as PY
    if args.action != "sources" and args.what:
        args.paths = [args.what] + list(args.paths)
    if args.action == "sources":
        from .game import find_game
        if args.what not in ("build", "status", None):
            raise ForgeError(f"papyrus sources {args.what}?", "f4forge papyrus sources build | status")
        if args.what != "build":
            m = PY.load_manifest()
            return ({"built": False, "fix": "f4forge papyrus sources build"} if not m else m), (0 if m else 1)
        return PY.build_sources(find_game(args.game)[0], args.route, args.sample), 0
    if args.action == "pex":
        rows = []
        for t in args.paths:
            info = PY.parse_pex(Path(t).read_bytes())
            rows.append({"file": t, **{k: info[k] for k in ("version", "game", "source", "user", "objects")}})
        return {"pex": rows}, 0
    if args.action == "decompile":
        if not args.out:
            raise ForgeError("papyrus decompile needs --out", "f4forge papyrus decompile X.pex --out <folder>")
        return PY.decompile([Path(p) for p in args.paths], Path(args.out)), 0
    # compile
    game_root = _game_root_or_none(args)
    project_root = None
    targets = [Path(p) for p in args.paths]
    if not targets:
        from .project import find_project
        project_root = find_project(args.project)
        targets = [project_root / "source" / "Scripts"]
        out = Path(args.out) if args.out else project_root / "data" / "Scripts"
    else:
        out = Path(args.out) if args.out else Path.cwd() / "build" / "Scripts"
    imports = list(args.import_dir or [])
    if not args.no_cache:
        imports += PY.import_dirs(project_root)
    r = PY.compile_scripts(targets, out, args.compiler, imports, game_root, args.release, args.final, args.optimize,
                           Path(args.flags) if args.flags else None)
    return r, (0 if r["ok"] else 1)


def cmd_material(args):
    import json as _json
    from pathlib import Path

    from . import bgsm
    if args.action == "show":
        doc = bgsm.parse(Path(args.target).read_bytes())
        if args.out:
            Path(args.out).write_text(bgsm.to_json(doc) + "\n", encoding="utf-8", newline="\n")
        return {"file": args.target, "material": doc, "textures": bgsm.textures(doc), "json": args.out}, 0
    if args.action == "build":
        if not args.out:
            raise ForgeError("material build needs --out <file.bgsm|.bgem>", "f4forge material build m.json --out m.bgsm")
        try:
            doc = _json.loads(Path(args.target).read_text(encoding="utf-8-sig"))
        except (ValueError, RecursionError) as e:
            raise ForgeError(f"{args.target} is not valid JSON: {e}", "f4forge material show <file.bgsm> prints the expected shape")
        if not isinstance(doc, dict) or not isinstance(doc.get("Type"), str):
            raise ForgeError(f"{args.target} is not a material: a JSON object with a Type is expected",
                             "f4forge material show <file.bgsm> prints the expected shape")
        data = bgsm.build(doc)
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_bytes(data)
        return {"file": args.out, "bytes": len(data), "type": doc["Type"], "version": doc.get("Version")}, 0
    # verify
    from .home import home_dir
    from .util import save_json
    targets = [Path(args.target)] if args.target else []
    if args.all_installed:
        from .game import find_game
        from .util import ci_child
        from . import ba2
        for p in sorted(ci_child(find_game(args.game)[0], "Data").glob("*.ba2")):
            try:
                if ba2.read_header(p)["type"] == "GNRL":
                    targets.append(p)
            except ForgeError:
                pass
    if not targets:
        raise ForgeError("material verify needs an archive or --all-installed", "f4forge material verify --all-installed")
    rows = [r for r in (bgsm.roundtrip_archive(t) for t in targets) if r["materials"]]
    full = _home_report("material-roundtrip.json", rows)
    total = sum(r["materials"] for r in rows)
    same = sum(r["byte_identical"] for r in rows)
    jt = sum(r.get("json_text", 0) for r in rows)
    vers = {}
    for r in rows:
        for k, v in r["versions"].items():
            vers[k] = vers.get(k, 0) + v
    return {"archives_with_materials": len(rows), "materials": total, "byte_identical": same, "json_text": jt,
            "failed": total - same - jt, "versions": dict(sorted(vers.items())), "full_result": str(full)}, (0 if total == same + jt else 1)


def cmd_tex(args):
    from pathlib import Path

    from . import textures as TX
    if args.action == "inspect":
        rows = [TX.inspect(Path(t), args.role) for t in args.targets]
        bad = [r for r in rows if not r["ok"]]
        return ({"results": rows} if len(rows) > 1 else rows[0]), (1 if bad else 0)
    out = Path(args.out) if args.out else Path.cwd()
    rows = [TX.convert(Path(t), out, args.role, args.alpha, args.format, args.name) for t in args.targets]
    return ({"results": rows} if len(rows) > 1 else rows[0]), 0


def cmd_nif(args):
    from pathlib import Path

    from . import nif
    if args.action == "info":
        return nif.info(Path(args.target)), 0
    installed = None
    if not args.no_index:
        from .index import assets
        installed = assets()
    project_data = Path(args.project) / "data" if args.project else None
    r = nif.check_refs(Path(args.target), project_data, installed)
    return r, (0 if r["ok"] else 1)


def cmd_mesh(args):
    from pathlib import Path

    from . import nif
    src = Path(args.source)
    if args.action == "import":
        out = Path(args.out) if args.out else src.with_suffix(".blend")
        return nif.blender_run("import", src, out), 0
    if args.action == "export":
        if not args.out:
            raise ForgeError("mesh export needs --out <file.nif>", "f4forge mesh export model.blend --out Meshes/X.nif")
        r = nif.blender_run("export", src, Path(args.out))
    else:
        out = Path(args.out) if args.out else src.with_name(src.stem + ".roundtrip.nif")
        r = nif.blender_run("roundtrip", src, out)
    r["nif"] = nif.info(Path(r["output"]))
    return r, 0


def cmd_index(args):
    from .game import find_game
    from .index import build
    out = build(find_game(args.game)[0], records=not args.no_records)
    if (out.get("records") or {}).get("skipped"):
        # The asset and script steps finished; the EditorID index did not and records.jsonl is the old one.
        out["ok"] = False
        out["error"] = "the record index step failed; records.jsonl was not rebuilt: " + out["records"]["skipped"]
        return out, 1
    return out, 0


def cmd_audio(args):
    from pathlib import Path

    from . import audio as A
    game_root = _game_root_or_none(args)
    t = Path(args.target) if args.target else None
    if args.action == "check":
        r = A.wav_check(t)
        return r, (0 if r["ok"] else 1)
    if args.action == "unfuz":
        lip, snd = A.fuz_unpack(t.read_bytes())
        out = Path(args.out) if args.out else t.parent
        out.mkdir(parents=True, exist_ok=True)
        (out / (t.stem + ".lip")).write_bytes(lip)
        (out / (t.stem + ".xwm")).write_bytes(snd)
        return {"fuz": str(t), "lip_bytes": len(lip), "xwm_bytes": len(snd),
                "xwm": A.riff_info(snd) if snd[:4] == b"RIFF" else None, "out": str(out)}, 0
    if args.action == "fuz":
        if not (args.lip and args.out):
            raise ForgeError("audio fuz needs <audio.xwm> --lip <file.lip> --out <file.fuz>", "f4forge audio --help")
        data = A.fuz_pack(Path(args.lip).read_bytes(), t.read_bytes())
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_bytes(data)
        return {"fuz": args.out, "bytes": len(data)}, 0
    if args.action == "encode":
        return A.encode(t, Path(args.out) if args.out else t.with_suffix(".xwm"), game_root, args.bitrate), 0
    if not args.text:
        raise ForgeError(f"audio {args.action} needs --text \"<the spoken line>\"", "f4forge audio --help")
    if args.action == "lip":
        return A.lip(t, args.text, Path(args.out) if args.out else t.with_suffix(".lip"), game_root, args.language), 0
    if not (args.plugin and args.voice_type and args.info):
        raise ForgeError("audio voice needs --plugin, --voice-type and --info <INFO FormID>", "f4forge audio --help")
    data_root = Path(args.out) if args.out else None
    if data_root is None:
        from .project import find_project
        data_root = find_project(args.project) / "data"
    return A.voice(t, args.text, data_root, args.plugin, args.voice_type, args.info, args.response, game_root), 0


def cmd_logs(args):
    from .logs import collect
    from .util import dumps
    game_root = _game_root_or_none(args)
    if args.full:
        return collect(game_root, args.lines or 200, args.mod), 0
    # Under 8 KB by default. Fields go first: the names of plugins that loaded fine, of clean logs and each crash
    # log's raw head are --full only. Rows second: fewer problem lines per log until the result fits.
    for lines in ([args.lines] if args.lines else [10, 5, 3, 1]):
        r = collect(game_root, lines, args.mod)
        if isinstance(r.get("f4se"), dict):
            r["f4se"].pop("loaded_names", None)
        if isinstance(r.get("plugin_logs_clean"), list):
            r["plugin_logs_clean"] = len(r["plugin_logs_clean"])
        for c in (r.get("crash_logs") or {}).get("latest", []):
            c.pop("head", None)
        r["lines_per_log"] = lines
        r["next"] = "f4forge logs --full (loaded plugin names, clean log names, crash heads, more lines per log)"
        if len(dumps(r).encode("utf-8")) < LISTING_CEILING:
            break
    return r, 0


def cmd_explain(args):
    from .logs import explain
    hits = explain(" ".join(args.text))
    return {"matches": hits, "hint": None if hits else "no known signature; f4forge logs shows the surrounding lines"}, (0 if hits else 1)


def cmd_mcm(args):
    from pathlib import Path

    from .mcm import validate, validate_installed
    lo = None
    try:
        from .game import find_game
        from .loadorder import load_order
        lo = {o["plugin"].lower() for o in load_order(find_game(args.game)[0])["order"]}
    except ForgeError:
        lo = None
    if args.installed:
        from .game import find_game
        r = validate_installed(find_game(args.game)[0], lo)
        r.pop("results")
        return r, (0 if not r["with_errors"] else 1)
    if not args.folder:
        raise ForgeError("mcm needs a MCM/Config/<Mod> folder or --installed", "f4forge mcm <folder>")
    r = validate(Path(args.folder), lo)
    return r, (0 if r["ok"] else 1)


def cmd_validate_cfg(args):
    from pathlib import Path

    from . import datakinds, frameworks_cfg
    lo = None
    try:
        from .game import find_game
        from .loadorder import load_order
        lo = {o["plugin"].lower() for o in load_order(find_game(args.game)[0])["order"]}
    except ForgeError:
        lo = None
    rows = []
    for f in args.files:
        p = Path(f)
        low = p.as_posix().lower()
        if "robco_patcher" in low and low.endswith(".ini"):
            rows.append(frameworks_cfg.robco_validate(p, None, lo))
        elif low.endswith("_swap.ini"):
            rows.append(frameworks_cfg.bos_validate(p))
        else:
            rows.append(datakinds.validate_any(p))
    bad = [r for r in rows if not r["ok"]]
    return ({"results": rows} if len(rows) > 1 else rows[0]), (1 if bad else 0)


def cmd_native(args):
    from pathlib import Path

    from . import native
    if args.action == "new":
        if not args.target:
            raise ForgeError("native new needs a plugin name", "f4forge native new MyPlugin --out <folder>")
        out = Path(args.out) if args.out else Path.cwd() / native._safe_name(args.target)
        return native.new(args.target, out, args.author or "", args.description or ""), 0
    if args.action == "check":
        r = native.check_dll(Path(args.target))
        return r, (0 if r["ok"] else 1)
    folder = Path(args.target) if args.target else Path.cwd()
    r = native.build(folder, args.mode)
    return r, (0 if r["ok"] else 1)


def cmd_ck(args):
    from . import ck
    from .game import find_game
    root = find_game(args.game)[0]
    if args.action == "info":
        return ck.info(root), 0
    if args.action == "ckpe-install":
        return ck.ckpe_install(root, args.approve), 0
    if args.action == "ckpe-uninstall":
        return ck.ckpe_uninstall(root, args.approve), 0
    if not args.plugin:
        raise ForgeError(f"ck {args.action} needs --plugin <file in Data>", "f4forge ck previs --plugin MyMod.esp")
    r = ck.run_job(args.action, root, args.plugin, args.approve, args.mode, args.scope, args.platform)
    return r, (0 if r.get("ok", True) else 1)


def _project(args):
    from .project import find_project
    return find_project(getattr(args, "project", None))


def cmd_new(args):
    import re as _re
    from pathlib import Path

    from .project import make_id, new_project
    kinds = args.kind or ["plugin"]
    folder = _re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", args.name).strip(". ") or make_id(args.name)
    out = Path(args.out) if args.out else Path.cwd() / folder
    if args.out is None:
        from .home import config_value
        ws = config_value("workspace_root")
        if ws and Path(ws).is_dir():
            out = Path(ws) / folder
    return new_project(args.name, kinds, out, args.author or "", args.description or "", not args.full_plugin, args.force,
                       game_root=_game_or_none(args.game)), 0


def cmd_templates(args):
    from .project import templates
    return {"templates": [{"kind": k, "title": v.get("title"), "files": v.get("files", []), "generated": v.get("generated", []),
                           "requires": [r["name"] for r in v.get("requires", [])], "notes": v.get("notes", "")}
                          for k, v in templates().items()]}, 0


def cmd_build(args):
    from .project import build
    r = build(_project(args), _game_root_or_none(args), args.skip)
    return r, (0 if r["ok"] else 1)


def cmd_check(args):
    from .check import check_project
    r = check_project(_project(args), args.game, args.compile)
    return r, (0 if r["ok"] else 1)


def cmd_package(args):
    from pathlib import Path

    from .package import build
    r = build(_project(args), Path(args.out) if args.out else None, True if args.archives else None,
              args.ba2_version, True if args.fomod else None, game_root=_game_root_or_none(args))
    return r, (0 if r["validation"]["ok"] else 1)


def cmd_validate(args):
    from pathlib import Path

    from .package import validate
    r = validate(Path(args.zip))
    if args.simulate is not None and r.get("fomod"):
        import zipfile

        from .fomod import simulate
        with zipfile.ZipFile(args.zip) as zf:
            r["simulation"] = simulate(zf, args.simulate)
    return r, (0 if r["ok"] else 1)


def cmd_deploy(args):
    from .deploy import deploy
    return deploy(_project(args), _game_root_or_none(args), args.approve, args.force, args.to, args.enable_plugin), 0


def cmd_undeploy(args):
    from .deploy import undeploy
    return undeploy(_project(args), _game_root_or_none(args), args.approve, args.to), 0


def cmd_bump(args):
    from .project import bump
    return bump(_project(args), args.part), 0


def cmd_nexus(args):
    from . import nexus
    if args.action == "mod":
        if not args.query:
            raise ForgeError("nexus mod needs an ID", "f4forge nexus mod 42147")
        if not args.query[0].isdigit():
            raise ForgeError(f"nexus mod needs a numeric mod ID, got {args.query[0]!r}",
                             "f4forge nexus mod 42147 (the number in the mod page URL), or f4forge nexus find <name>")
        return nexus.mod(int(args.query[0]), args.game_domain, args.description), 0
    if args.action == "find":
        if not args.query:
            raise ForgeError("nexus find needs a name", "f4forge nexus find RobCo Patcher")
        return {"results": nexus.find(" ".join(args.query), args.game_domain, args.limit)}, 0
    return nexus.page_kit(_project(args)), 0


def cmd_conflicts(args):
    from .datakinds import replacer_report
    from .game import find_game
    from .index import asset_source, assets
    from .project import load_manifest, plugin_build_path
    root = _project(args)
    m = load_manifest(root)
    game_root = find_game(args.game)[0]
    out = {"project": str(root)}
    inst = assets(game_root)
    if inst is None:
        out["assets"] = {"skipped": "no asset index", "fix": "f4forge index"}
    else:
        rep = replacer_report(root / "data", inst)
        out["assets"] = {"replaces_installed": [{"file": f, "provided_by": asset_source(f)} for f in rep["replaces_installed"][: args.limit]],
                         "count": len(rep["replaces_installed"])}
    if m.get("plugin"):
        bp = (root / "data" / m["plugin"]["name"]) if (root / "data" / m["plugin"]["name"]).is_file() else plugin_build_path(root, m)
        if bp.is_file():
            from . import records as R
            try:
                out["records"] = R.call({"verb": "overlap", **R.base_request(game_root, None), "target": str(bp), "limit": args.limit})
            except ForgeError as e:
                out["records"] = {"skipped": str(e), "fix": e.fix}
    return out, 0


def cmd_selftest(args):
    from .selftest import run
    r = run()
    return r, (0 if r["ok"] else 1)


def cmd_verify(args):
    from .verify import run_all
    r = run_all(args.quick, args.game)
    return r, (0 if r["ok"] else 1)


def cmd_tools(args):
    from . import tools as T
    root = T.tools_root(args.tools_root) if args.action != "status" or args.tools_root else None
    if args.action == "status":
        st = T.status(root=root, game_root=_game_root_or_none(args))
        if not args.full:
            # The listing stays under 8 KB: a working tool shows its id, status and version; one that needs work
            # keeps its detail and fix. --full adds role, routes, paths and probe output.
            keep = ("id", "status", "optional", "tag", "version", "detail", "fix", "page")
            st["tools"] = [{k: r[k] for k in keep if r.get(k) not in (None, "")} |
                           ({"commit": r["commit"][:12]} if r.get("commit") else {}) for r in st["tools"]]
            st["next"] = "f4forge tools status --full for paths, roles and probe output"
        return st, (0 if st["required_ok"] else 1)
    if args.action == "sync":
        res = T.sync(root=root, only=args.only, approve=args.approve)
        return res, (0 if not res["errors"] else 1)
    if not args.only or len(args.only) != 1:
        raise ForgeError("tools pin needs exactly one --only <id>", "f4forge tools pin --only spriggit --approve")
    return T.pin(args.only[0], approve=args.approve), 0


def _game_root_or_none(args):
    try:
        from .game import find_game
        return find_game(args.game)[0]
    except ForgeError:
        return None


def cmd_config(args):
    from .home import CONFIG_KEYS, config_path, load_config, set_config
    if args.set or args.unset:
        pairs = {}
        for item in args.set or []:
            if "=" not in item:
                raise ForgeError(f"--set needs key=value, got {item!r}", f"keys: {', '.join(CONFIG_KEYS)}")
            k, v = item.split("=", 1)
            pairs[k.strip()] = v.strip()
        for k in args.unset or []:
            pairs[k] = None
        cfg = set_config(pairs)
    else:
        cfg = load_config()
    return {"config": str(config_path()), "values": {k: cfg.get(k) for k in CONFIG_KEYS}}, 0


# --- parser ------------------------------------------------------------------------

def parser() -> argparse.ArgumentParser:
    p = ForgeParser(prog="f4forge", description="Fallout 4 Forge: make, check, package and ship Fallout 4 mods.")
    p.add_argument("--version", action="version", version=f"f4forge {__version__}")
    p.add_argument("--pretty", action="store_true", help="indent the JSON output")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=ForgeParser)

    def add(name, fn, desc):
        sp = sub.add_parser(name, description=desc, help=desc)
        sp.add_argument("--game", help="game folder (default: FALLOUT4_ROOT, config game_root, then auto-detect)")
        sp.add_argument("--pretty", action="store_true", default=argparse.SUPPRESS, help="indent the JSON output")
        sp.set_defaults(fn=fn)
        return sp

    add("doctor", cmd_doctor, "health in sections: toolchain, game, payload, tools, worker")
    s = add("capabilities", cmd_capabilities, "command index (generated from the parser); a name gives its arguments")
    s.add_argument("command", nargs="?", help="one command name: only that command's entry")
    s.add_argument("--full", action="store_true", help="every argument of every command (about 25 KB)")
    add("selftest", cmd_selftest, "offline self-test in a temp folder: data, topics, routing, BA2, materials, scaffold/check/package")
    s = add("verify", cmd_verify, "every check in one run, ending with a failures list (check, file, cause): doctor, "
            "knowledge, version mirrors, tool lock, selftest, then the test suite, worker, compilers, archives, index "
            "and the source archive; --quick runs the first five in seconds")
    s.add_argument("--quick", action="store_true", help="the fast checks only (says what it skipped)")
    s = add("plan", cmd_plan, "route a request: routes, commands in order, knowledge, tools and tiers, what to avoid")
    s.add_argument("request", nargs="+", help="what you want to make or fix, in words")
    s = add("knowledge", cmd_knowledge, "list knowledge topics or print one")
    s.add_argument("topic", nargs="?", help="topic name, e.g. archives")
    s = add("facts", cmd_facts, "facts with tier and source; a query filters by id or claim text")
    s.add_argument("query", nargs="*", help="text to match, e.g. ba2")
    s = add("game", cmd_game, "installed runtime, F4SE, Address Library, DLC, Creation Club, Creation Kit, mod managers")
    s.add_argument("--archives", action="store_true", help="also read every BA2 header (full list saved to the forge home)")
    s.add_argument("--plugins", action="store_true", help="also read every plugin header (counts by HEDR version)")
    s = add("ba2", cmd_ba2, "BA2 archives: list, extract, verify (one sampled entry inflated), pack (GNRL or DX10)")
    s.add_argument("action", choices=["list", "extract", "verify", "pack"], help="list | extract | verify | pack")
    s.add_argument("targets", nargs="*", help="archive(s); for pack the Data-relative source folder")
    s.add_argument("--out", help="extract: output folder; pack: archive to write")
    s.add_argument("--filter", help="glob on archive paths, e.g. '*.pex' or 'textures\\\\*'")
    s.add_argument("--limit", type=int, default=200, help="list: max entries")
    s.add_argument("--all-installed", action="store_true", help="verify every Data/*.ba2 of the installed game")
    s.add_argument("--sample", default="middle", choices=["first", "middle", "last"], help="verify: which entry to inflate")
    s.add_argument("--type", default="auto", choices=["auto", "GNRL", "DX10"], help="pack: archive type")
    s.add_argument("--ba2-version", type=int, default=1, choices=[1, 7, 8], help="pack: header version (default 1, D13)")
    s = add("plugin", cmd_plugin, "plugins: inspect, esl-check, export (plugin -> Spriggit YAML), build (YAML -> plugin)")
    s.add_argument("action", choices=["inspect", "esl-check", "export", "build"], help="inspect | esl-check | export | build")
    s.add_argument("target", nargs="?", help="plugin path or Data file name; build: the YAML tree (default: project plugin/)")
    s.add_argument("--edids", action="store_true", help="inspect: also index EditorIDs (inflates compressed records)")
    s.add_argument("--limit", type=int, default=50, help="inspect: max record types listed")
    s.add_argument("--out", help="export: YAML folder; build: plugin file to write")
    s.add_argument("--project", help="project folder (default: current folder or a parent with f4forge.json)")
    s = add("papyrus", cmd_papyrus, "Papyrus: sources build|status, compile (official or Caprica), decompile, pex")
    s.add_argument("action", choices=["sources", "compile", "decompile", "pex"], help="sources | compile | decompile | pex")
    s.add_argument("what", nargs="?", help="sources: build | status; other actions: the first path")
    s.add_argument("paths", nargs="*", help="compile: .psc files or folders (default: the project's source/Scripts); "
                                             "decompile/pex: .pex files")
    s.add_argument("--compiler", default="auto", choices=["auto", "official", "caprica"], help="compile driver")
    s.add_argument("--out", help="output folder (compile default: project data/Scripts)")
    s.add_argument("--import-dir", action="append", help="extra import folder (repeatable, searched first)")
    s.add_argument("--no-cache", action="store_true", help="compile: do not add the source cache imports")
    s.add_argument("--flags", help="compile: flags file (default: the forge's F4Forge_Papyrus_Flags.flg)")
    s.add_argument("--release", action="store_true", help="compile: strip DebugOnly code")
    s.add_argument("--final", action="store_true", help="compile: strip BetaOnly code")
    s.add_argument("--optimize", action="store_true", help="compile: optimise")
    s.add_argument("--route", default="auto", choices=["auto", "official", "decompiled"], help="sources build route")
    s.add_argument("--sample", type=int, help="sources build (decompiled): only the first N scripts")
    s.add_argument("--project", help="project folder (default: current folder or a parent with f4forge.json)")
    s = add("tex", cmd_tex, "textures: inspect DDS against role rules, convert images with role presets (texconv)")
    s.add_argument("action", choices=["inspect", "convert"], help="inspect <dds...> | convert <image...>")
    s.add_argument("targets", nargs="+", help="DDS files (inspect) or source images (convert)")
    s.add_argument("--role", help="texture role (default: from the file suffix): diffuse normal specular glow facemask "
                                  "environment greyscale generic ui")
    s.add_argument("--alpha", action="store_true", help="convert: keep alpha (diffuse -> BC3)")
    s.add_argument("--format", help="convert: explicit DXGI format, e.g. BC7_UNORM")
    s.add_argument("--name", help="convert: output file name (default: the input stem)")
    s.add_argument("--out", help="convert: output folder (default: current folder)")
    s = add("audio", cmd_audio, "audio/voice: check WAV, encode XWM, lip, voice (WAV+text -> FUZ in voice layout), fuz, unfuz")
    s.add_argument("action", choices=["check", "encode", "lip", "voice", "fuz", "unfuz"],
                   help="check <wav> | encode <wav> | lip <wav> --text | voice <wav> --text ... | fuz <xwm> --lip | unfuz <fuz>")
    s.add_argument("target", help="input file")
    s.add_argument("--text", help="lip/voice: the spoken line")
    s.add_argument("--out", help="output file (voice: Data-relative root folder; default: project data/)")
    s.add_argument("--lip", help="fuz: the .lip file")
    s.add_argument("--bitrate", type=int, help="encode: xWMA bitrate (20000 ... 192000)")
    s.add_argument("--language", default="USEnglish", help="lip: LipGenerator language")
    s.add_argument("--plugin", help="voice: plugin file name, e.g. MyMod.esp")
    s.add_argument("--voice-type", help="voice: voice type EditorID, e.g. NPCMBoston")
    s.add_argument("--info", help="voice: topic INFO FormID (hex)")
    s.add_argument("--response", type=int, default=1, help="voice: response number")
    s.add_argument("--project", help="project folder")
    s = add("logs", cmd_logs, "collect and triage F4SE, plugin, Papyrus and crash logs (read-only)")
    s.add_argument("--mod", help="only lines or logs mentioning this mod")
    s.add_argument("--lines", type=int, default=None, help="max problem lines per log (default 10; 200 with --full)")
    s.add_argument("--full", action="store_true", help="also loaded plugin names and crash log heads")
    s = add("explain", cmd_explain, "match an error text against the known-signature registry")
    s.add_argument("text", nargs="+", help="error text")
    s = add("mcm", cmd_mcm, "validate an MCM/Config/<Mod> folder (config.json, settings.ini, keybinds.json)")
    s.add_argument("folder", nargs="?", help="the MCM config folder")
    s.add_argument("--installed", action="store_true", help="validate every installed MCM config")
    s = add("validate-config", cmd_validate_cfg, "validate RobCo Patcher INIs, *_SWAP.ini, LooksMenu presets, BodySlide XML, INI files")
    s.add_argument("files", nargs="+", help="files to check")
    s = add("native", cmd_native, "native F4SE plugins: new (CommonLibF4 template), build (xmake/MSVC), check (DLL exports)")
    s.add_argument("action", choices=["new", "build", "check"], help="new <Name> | build [folder] | check <dll>")
    s.add_argument("target", nargs="?", help="new: plugin name; build: folder; check: DLL")
    s.add_argument("--out", help="new: output folder")
    s.add_argument("--author", help="new: author")
    s.add_argument("--description", help="new: description")
    s.add_argument("--mode", default="releasedbg", choices=["releasedbg", "debug", "release"], help="build: xmake mode")
    s = add("ck", cmd_ck, "Creation Kit tier: info, precombine, previs, facegen, ckpe-install/uninstall (dry run unless --approve)")
    s.add_argument("action", choices=["info", "precombine", "previs", "facegen", "ckpe-install", "ckpe-uninstall"])
    s.add_argument("--plugin", help="plugin file name in Data")
    s.add_argument("--mode", default="clean", choices=["clean", "filtered"], help="precombine/previs: clean or filtered")
    s.add_argument("--scope", default="all", choices=["all", "main", "ints", "other"], help="precombine/previs: cells")
    s.add_argument("--platform", default="X64", choices=["X64", "W32", "XB1", "PS4"], help="facegen: platform")
    s.add_argument("--approve", action="store_true", help="really run / install (writes into the game folder)")
    s = add("templates", cmd_templates, "list project kinds and what each scaffolds")
    s = add("new", cmd_new, "create a mod project (default folder: the workspace root) from one or more kinds")
    s.add_argument("name", help="mod name")
    s.add_argument("--kind", action="append", help="kind (repeatable): plugin papyrus mcm robco bos f4se textures materials "
                                                   "mesh looksmenu bodyslide audio")
    s.add_argument("--out", help="project folder (default: <workspace_root>/<Name>, else ./<Name>)")
    s.add_argument("--author", help="author")
    s.add_argument("--description", help="one-line description")
    s.add_argument("--full-plugin", action="store_true", help="plugin without the ESL flag")
    s.add_argument("--force", action="store_true", help="add kinds to an existing project folder")
    for name, fn, desc in (("build", cmd_build, "build the payload: plugin from YAML, scripts, materials, textures, voice"),
                           ("check", cmd_check, "validate the project: plugin, scripts, configs, assets, references, privacy; evidence tiers"),
                           ("package", cmd_package, "deterministic release zip from data/ (+ BA2, FOMOD) with receipt and validation"),
                           ("deploy", cmd_deploy, "copy data/ into the game (or --to a mod folder); dry run until --approve"),
                           ("undeploy", cmd_undeploy, "remove what deploy wrote and restore backups; dry run until --approve"),
                           ("bump", cmd_bump, "bump the version everywhere and keep the last good zip"),
                           ("conflicts", cmd_conflicts, "project vs installed: replaced assets and contested record overrides")):
        s = add(name, fn, desc)
        s.add_argument("--project", help="project folder (default: current folder or a parent with f4forge.json)")
        if name == "build":
            s.add_argument("--skip", action="append", choices=["plugin", "scripts", "materials", "textures", "voice"], help="skip a step")
        if name == "check":
            s.add_argument("--compile", action="store_true", help="also compile the scripts")
        if name == "package":
            s.add_argument("--out", help="output folder (default: <project>/dist)")
            s.add_argument("--archives", action="store_true", help="pack into <Plugin> - Main.ba2 / - Textures.ba2")
            s.add_argument("--ba2-version", type=int, choices=[1, 7, 8], help="BA2 header version (default 1)")
            s.add_argument("--fomod", action="store_true", help="add a basic FOMOD installer")
        if name in ("deploy", "undeploy"):
            s.add_argument("--approve", action="store_true", help="really copy/remove")
            s.add_argument("--to", help="a mod-manager mod folder instead of the game's Data")
        if name == "deploy":
            s.add_argument("--force", action="store_true", help="back up and replace files this project did not deploy")
            s.add_argument("--enable-plugin", action="store_true", help="also activate the plugin in plugins.txt (backed up)")
        if name == "bump":
            s.add_argument("part", help="major | minor | patch | X.Y.Z")
        if name == "conflicts":
            s.add_argument("--limit", type=int, default=100, help="max entries per list")
    s = add("validate", cmd_validate, "check any mod zip: layout, paperwork, dev files, script sources, paths, secrets, FOMOD")
    s.add_argument("zip", help="zip file")
    s.add_argument("--simulate", nargs="*", help="FOMOD: simulate an install choosing these optional plugins")
    s = add("nexus", cmd_nexus, "Nexus Mods: mod <id>, find <name> (public API, read-only), page (project page kit)")
    s.add_argument("action", choices=["mod", "find", "page"], help="mod <id> | find <name> | page")
    s.add_argument("query", nargs="*", help="mod ID or name")
    s.add_argument("--game-domain", default="fallout4", help="Nexus game domain")
    s.add_argument("--description", action="store_true", help="mod: include the description text")
    s.add_argument("--limit", type=int, default=10, help="find: max results")
    s.add_argument("--project", help="page: project folder")
    s = add("nif", cmd_nif, "NIF meshes: info (header, blocks, strings), refs (materials/textures checked)")
    s.add_argument("action", choices=["info", "refs"], help="info <nif> | refs <nif>")
    s.add_argument("target", help="NIF file")
    s.add_argument("--project", help="refs: project folder whose data/ also counts")
    s.add_argument("--no-index", action="store_true", help="refs: do not use the installed asset index")
    s = add("mesh", cmd_mesh, "meshes through headless Blender + PyNifly: import (nif->blend), export, roundtrip")
    s.add_argument("action", choices=["import", "export", "roundtrip"], help="import | export | roundtrip")
    s.add_argument("source", help="NIF (import/roundtrip) or .blend (export)")
    s.add_argument("--out", help="output file")
    s = add("index", cmd_index, "build the local index: asset paths, script names, EditorIDs (under the forge home)")
    s.add_argument("--no-records", action="store_true", help="skip the EditorID index (worker)")
    s = add("material", cmd_material, "BGSM/BGEM materials: show (to JSON), build (from JSON), verify (byte round trip)")
    s.add_argument("action", choices=["show", "build", "verify"], help="show <file> | build <json> --out | verify")
    s.add_argument("target", nargs="?", help="material file, JSON file, or archive for verify")
    s.add_argument("--out", help="show: write the JSON here; build: material file to write")
    s.add_argument("--all-installed", action="store_true", help="verify every material in the installed GNRL archives")
    s = add("worker", cmd_worker, "records worker (.NET, Mutagen): build | status")
    s.add_argument("action", choices=["build", "status"], help="build | status")
    s = add("records", cmd_records, "records via the worker: find, show, override, new, conflicts, validate, "
            "patch <plan.json> (override/new/edit with set/add/remove), merge-leveled (leveled-list merge patch)")
    s.add_argument("action", choices=["find", "show", "override", "new", "conflicts", "validate", "patch", "merge-leveled"],
                   help="find | show <FormKey> | override <FormKey> | new | conflicts | validate | patch <plan> | merge-leveled")
    s.add_argument("formkey", nargs="?", help="show/override: FormKey such as 004822:Fallout4.esm; patch: the plan file")
    s.add_argument("--check", action="store_true", help="patch: validate the plan only")
    s.add_argument("--relev", action="append", help="merge-leveled: treat this plugin as Relev too (repeat)")
    s.add_argument("--delev", action="append", help="merge-leveled: treat this plugin as Delev too (repeat)")
    s.add_argument("--mode", choices=["wrye", "all"], default="wrye",
                   help="merge-leveled: wrye = additions from all, removals/level changes only from Delev/Relev-tagged "
                   "plugins (default); all = every plugin counts as Relev and Delev")
    s.add_argument("--no-validate", action="store_true", help="patch/merge-leveled: skip the validate pass afterwards")
    s.add_argument("--exclude", action="append", help="merge-leveled: a plugin to leave out, e.g. an older merge or "
                   "bashed patch (repeat for more; names may contain commas)")
    s.add_argument("--edid", help="find: EditorID text (substring unless --exact); new: the new EditorID")
    s.add_argument("--name", help="find: display name text")
    s.add_argument("--type", help="record signature, e.g. WEAP, ARMO, MISC, QUST, OMOD, COBJ; merge-leveled: LVLI,LVLN")
    s.add_argument("--exact", action="store_true", help="find: EditorID must match exactly")
    s.add_argument("--index", action="store_true", help="find: use the local EditorID index (instant, no worker run)")
    s.add_argument("--limit", type=int, default=50, help="max results")
    s.add_argument("--plugin", help="find: only this plugin; conflicts: the plugin to check")
    s.add_argument("--plugins", help="restrict the load order to these comma-separated plugins (faster)")
    s.add_argument("--target", help="override/new/validate: plugin file to write or check (default: project build plugin)")
    s.add_argument("--light", action="store_true", help="new plugin: set the ESL flag")
    s.add_argument("--master", action="store_true", help="new plugin: set the ESM flag")
    s.add_argument("--script", help="new QUST: attach this Papyrus script (VMAD)")
    s.add_argument("--start-enabled", action="store_true", help="new QUST: Start Game Enabled")
    s.add_argument("--project", help="project folder (default: current folder or a parent with f4forge.json)")
    s = add("framework", cmd_framework, "framework configs from one plan: RobCo Patcher INIs, Base Object Swapper "
            "*_SWAP.ini, MCM menu (config.json, settings.ini, keybinds.json); each file validated after writing")
    s.add_argument("action", choices=["build", "check"])
    s.add_argument("plan", help="framework plan JSON (schema f4forge-framework-plan/1)")
    s.add_argument("--out", help="Data-relative output folder (default: the current project's data/)")
    s.add_argument("--project", help="project folder (default: current folder or a parent with f4forge.json)")
    s = add("mcp", cmd_mcp, "MCP server over stdio for every command (serve), client config snippets (config), "
            "the tool list (tools)")
    s.add_argument("action", nargs="?", default="serve", choices=["serve", "config", "tools"])
    s.add_argument("--surface", choices=["full", "compact"], default="full",
                   help="full: one tool per command; compact: f4forge_run + f4forge_capabilities")
    s = add("fomod", cmd_fomod, "FOMOD installers: check <plan>, build <plan> --source --out (zip or folder), "
            "test-install <zip|folder> [--choose option ...] (install into a sandbox and inspect the result)")
    s.add_argument("action", choices=["check", "build", "test-install"])
    s.add_argument("target", help="check/build: the FOMOD plan JSON; test-install: a FOMOD zip or folder")
    s.add_argument("--source", help="build: the folder with the option folders the plan names")
    s.add_argument("--out", help="build: output .zip or empty folder; test-install: keep the install here")
    s.add_argument("--choose", action="append", help="test-install: an option name to pick (repeat)")
    s = add("xedit", cmd_xedit, "FO4Edit on a sandbox copy: clean <plugin> (quick auto clean: ITM/UDR; the result goes "
            "to the workspace, never back into Data or staging; dry run until --approve), dirty (LOOT's dirty list by CRC)")
    s.add_argument("action", choices=["clean", "dirty"])
    s.add_argument("plugin", nargs="?", help="clean: a Data plugin name or a plugin file")
    s.add_argument("--out", help="clean: where to write the cleaned plugin (default <workspace>/_cleaned/<name>)")
    s.add_argument("--keep", action="store_true", help="clean: keep the sandbox folder for inspection")
    s.add_argument("--timeout", type=int, default=1800, help="clean: seconds before FO4Edit is stopped")
    s.add_argument("--approve", action="store_true", help="clean: run it (default: show the plan)")
    s = add("mod", cmd_mod, "inspect any existing mod (folder, zip/7z/rar, or staged Vortex mod name): plugins, BA2, "
            "assets, scripts, configs validated, FOMOD, files lost to other mods (read-only)")
    s.add_argument("action", choices=["inspect"])
    s.add_argument("target", help="mod folder, archive, or part of a staged Vortex mod name")
    s = add("vortex", cmd_vortex, "Vortex (read-only): status, mods [--filter], owner <Data path> [--like], "
            "lost <mod> (files another mod deployed instead)")
    s.add_argument("action", choices=["status", "mods", "owner", "lost"])
    s.add_argument("what", nargs="?", help="owner: a Data-relative path; lost: a staged mod name")
    s.add_argument("--filter", help="mods: only names containing this text")
    s.add_argument("--like", action="store_true", help="owner: substring match instead of the exact path")
    s.add_argument("--limit", type=int, default=500)
    s = add("loadorder", cmd_loadorder, "active load order: implicit masters, Creation Club, plugins.txt, missing masters")
    s.add_argument("--plugins-txt", help="plugins.txt to read (default: %%LOCALAPPDATA%%\\Fallout4\\plugins.txt)")
    s.add_argument("--full", action="store_true", help="list the whole order")
    s.add_argument("--limit", type=int, default=40, help="entries of the order shown without --full")
    s = add("tools", cmd_tools, "pinned tools: status, sync (dry run until --approve), pin (maintainer)")
    s.add_argument("action", choices=["status", "sync", "pin"], help="status | sync | pin")
    s.add_argument("--only", action="append", help="limit to one tool id (repeatable)")
    s.add_argument("--approve", action="store_true", help="really download and install (sync) or write the lock (pin)")
    s.add_argument("--tools-root", help="tools folder (default: config tools_root)")
    s.add_argument("--full", action="store_true", help="status: every field of every tool (paths, roles, probes)")
    s = add("config", cmd_config, "show or set the forge config (tools_root, workspace_root, game_root)")
    s.add_argument("--set", action="append", metavar="KEY=VALUE", help="set a key (repeatable)")
    s.add_argument("--unset", action="append", metavar="KEY", help="clear a key (repeatable)")
    return p


LOG_MAX_BYTES = 1_000_000


def _log(argv, code, seconds, error=None):
    """One JSON line per run. A failure carries its message, so the log explains it without a rerun; the file
    rolls over to f4forge.log.1 at 1 MB (one previous file kept)."""
    try:
        from . import redirect
        from .home import home_dir
        if redirect.home_write_block(home_dir()):
            return  # a log line written here would land in a packaged app's LocalCache (redirect.py)
        d = home_dir() / "logs"
        d.mkdir(parents=True, exist_ok=True)
        log = d / "f4forge.log"
        try:
            if log.stat().st_size > LOG_MAX_BYTES:
                import os
                os.replace(log, d / "f4forge.log.1")
        except OSError:
            pass
        row = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "v": __version__, "argv": argv, "exit": code, "s": seconds}
        if error:
            row["error"] = str(error)[:500]
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def _bug(e: Exception, pretty: bool) -> tuple[str, int]:
    """A forge bug: still JSON, with the trace tail for the report."""
    import traceback
    error = f"internal error: {type(e).__name__}: {e}"
    emit({"error": error, "trace": "".join(traceback.format_exception(e)).splitlines()[-6:],
          "fix": "report this with the command you ran (the invocation log holds the same line)"}, pretty)
    return error, 3


_OS_WHY = {FileNotFoundError: "not found", IsADirectoryError: "is a folder where a file was expected",
           NotADirectoryError: "is not a folder", FileExistsError: "already exists",
           PermissionError: "access denied (open in another program, read-only, or a folder where a file was expected)"}


def _without_json_flag(argv: list[str]) -> list[str]:
    """Output is always JSON, so accept the --json agents pass to every forge and drop it, wherever it sits.
    A --json after -- is a positional value (a mod or plugin literally named that), not a flag, and stays."""
    out, separated = [], False
    for a in argv:
        if a == "--":
            separated = True
        if a == "--json" and not separated:
            continue
        out.append(a)
    return out


def main(argv: list[str] | None = None) -> int:
    argv = _without_json_flag(sys.argv[1:] if argv is None else list(argv))
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    t = time.time()
    pretty = "--pretty" in argv
    error = None
    try:
        args = parser().parse_args(argv)
        pretty = bool(getattr(args, "pretty", False))
        _guard_out(args)
        result, code = args.fn(args)
        emit(result, pretty)
    except ForgeError as e:
        error = str(e)
        emit(e.envelope(), pretty)
        code = e.code
    except KeyboardInterrupt:
        error = "interrupted"
        emit({"error": error, "fix": "rerun the command"}, pretty)
        code = 130
    except OSError as e:
        if e.filename is None:
            error, code = _bug(e, pretty)
        else:
            # A path that is missing, a folder, or not readable/writable is the caller's to fix (exit 2), not a
            # forge bug (exit 3).
            import os
            error = f"{e.filename}: {_OS_WHY.get(type(e), e.strerror or 'I/O error')}"
            emit({"error": error,
                  "fix": f"check the path; a relative path resolves against the current folder {os.getcwd()}"}, pretty)
            code = 2
    except Exception as e:
        error, code = _bug(e, pretty)
    _log(argv, code, round(time.time() - t, 2), error)
    return code
