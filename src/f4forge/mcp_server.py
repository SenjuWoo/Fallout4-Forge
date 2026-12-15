"""MCP server over stdio for every f4forge command (standard library only).

Tools are generated from the CLI parser, so the server never drifts from the commands: one tool per command
(`f4forge_<command>`) with an input schema built from its arguments, or with `--surface compact` just two tools
(`f4forge_run` taking an argv list, and `f4forge_capabilities`). A call runs `python -m f4forge ...` in a child
process and returns its JSON; exit 0/1 are results (1 = findings), 2 and up are tool errors (isError).

Protocol: newline-delimited JSON-RPC 2.0 on stdin/stdout, logs on stderr. Versions 2024-11-05 through
2025-11-25 use the initialize handshake (the server answers with the client's version when it knows it, else its
newest); 2026-07-28 is stateless (server/discover, a protocol version in each request's _meta, resultType and the
server's identity in each result's _meta, ttlMs/cacheScope on the cacheable tool list, error -32022 for an unknown
version). A tool result carries the command's JSON twice: as text, and parsed as structuredContent. Writes keep the CLI's own gates: commands that write the game or a
mod manager folder stay dry runs unless the tool call passes approve=true, and forge-home writers stop in a
redirected process (redirect.py).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import __version__

LEGACY_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
STATELESS_VERSIONS = ("2026-07-28",)
SUPPORTED = STATELESS_VERSIONS + LEGACY_VERSIONS
SKIP = {"mcp"}
# Commands that only read (no file written anywhere). Everything else may write into a project, the workspace
# or the forge home; DESTRUCTIVE ones can write the game folder (always behind --approve).
READ_ONLY = {"doctor", "capabilities", "plan", "knowledge", "facts", "game", "explain", "logs", "mcm",
             "validate-config", "validate", "templates", "loadorder", "vortex", "mod", "conflicts"}
DESTRUCTIVE = {"deploy", "undeploy", "ck"}
INSTRUCTIONS = ("Fallout 4 Forge: make, check, edit, patch and package Fallout 4 mods. Start with f4forge_doctor and "
                "f4forge_plan (routes a request to commands). Every tool returns JSON. Commands that write the game "
                "folder are dry runs unless approve=true; the game's Data folder and Vortex staging are never edited "
                "in place (Vortex hardlinks them). Record edits: f4forge_records (patch plans, merge-leveled); "
                "existing mods: f4forge_mod inspect, f4forge_vortex.")


def _commands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return dict(a.choices)
    return {}


def _schema(sp: argparse.ArgumentParser) -> tuple[dict, list[tuple[str, argparse.Action]]]:
    props, required, order = {}, [], []
    for a in sp._actions:
        if isinstance(a, (argparse._HelpAction,)) or a.dest in ("pretty", "fn"):
            continue
        key = a.dest
        if a.option_strings:
            if isinstance(a, (argparse._StoreTrueAction,)):
                s = {"type": "boolean"}
            elif isinstance(a, argparse._AppendAction) or a.nargs in ("*", "+"):
                s = {"type": "array", "items": {"type": "string"}}
            elif a.type is int:
                s = {"type": "integer"}
            else:
                s = {"type": "string"}
        else:
            if a.nargs in ("*", "+"):
                s = {"type": "array", "items": {"type": "string"}}
            else:
                s = {"type": "string"}
            if a.nargs not in ("?", "*"):
                required.append(key)
        if a.choices and s.get("type") == "string":
            s["enum"] = list(a.choices)
        if a.help and a.help != argparse.SUPPRESS:
            s["description"] = a.help
        props[key] = s
        order.append((key, a))
    schema = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema, order


def tools(surface: str = "full") -> list[dict]:
    from .cli import parser as build_parser
    cmds = _commands(build_parser())
    if surface == "compact":
        return [
            {"name": "f4forge_run", "title": "Run any f4forge command",
             "description": "Run f4forge with an argv list, e.g. [\"mod\", \"inspect\", \"MyMod\"]. "
                            "f4forge_capabilities lists every command and argument.",
             "inputSchema": {"type": "object", "properties": {"argv": {"type": "array", "items": {"type": "string"}}},
                             "required": ["argv"], "additionalProperties": False},
             "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}},
            {"name": "f4forge_capabilities", "title": "List f4forge commands",
             "description": "Command index generated from the parser; command=<name> for that command's arguments, "
                            "full=true for every argument of every command (large).",
             "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}, "full": {"type": "boolean"}},
                             "additionalProperties": False},
             "annotations": {"readOnlyHint": True, "openWorldHint": False}}]
    out = []
    for name, sp in sorted(cmds.items()):
        if name in SKIP:
            continue
        schema, _ = _schema(sp)
        ro = name in READ_ONLY
        ann = {"readOnlyHint": ro, "openWorldHint": name in ("nexus", "tools")}
        if not ro:
            ann["destructiveHint"] = name in DESTRUCTIVE
        out.append({"name": "f4forge_" + name.replace("-", "_"), "title": f"f4forge {name}",
                    "description": sp.description or name, "inputSchema": schema, "annotations": ann})
    return out


def argv_for(command: str, arguments: dict) -> list[str]:
    from .cli import parser as build_parser
    cmds = _commands(build_parser())
    sp = cmds.get(command)
    if sp is None:
        raise KeyError(command)
    _, order = _schema(sp)
    known = {k for k, _ in order}
    unknown = sorted(set(arguments) - known)
    if unknown:
        raise ValueError(f"unknown argument(s) for {command}: {', '.join(unknown)}")
    # Options first, then "--", then positionals: a positional value can never be read as a flag (an argument
    # "--approve" given as a plugin name stays a plugin name).
    argv = [command]
    for key, a in order:
        v = arguments.get(key)
        if not a.option_strings or v is None or v is False:
            continue
        flag = a.option_strings[-1]
        if v is True:
            argv.append(flag)
        elif isinstance(a, argparse._AppendAction):
            for x in (v if isinstance(v, list) else [v]):
                argv += [flag, str(x)]
        elif a.nargs in ("*", "+"):
            argv += [flag, *[str(x) for x in (v if isinstance(v, list) else [v])]]
        else:
            argv += [flag, str(v)]
    pos = []
    for key, a in order:
        v = arguments.get(key)
        if not a.option_strings and v is not None:
            pos += [str(x) for x in v] if isinstance(v, list) else [str(v)]
    if pos:
        argv += ["--", *pos]
    return argv


def run_cli(argv: list[str], timeout: int = 7200) -> tuple[int, str]:
    # The child imports this same package: its folder goes first on PYTHONPATH, so a bare checkout started through
    # the isolated launcher (python -I, no PYTHONPATH) and an installed copy both resolve to it.
    src = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ, PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.pathsep.join([src] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))
    proc = subprocess.Popen([sys.executable, "-m", "f4forge", *argv], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=env)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # stop the whole tree (a command may have started FO4Edit or the Creation Kit), nothing else
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        else:
            proc.kill()
        proc.communicate()
        return 3, json.dumps({"error": f"timed out after {timeout}s", "argv": argv})
    return proc.returncode, (out.strip() or json.dumps({"error": (err or "no output")[-2000:]}))


class Server:
    def __init__(self, surface: str = "full"):
        self.surface = surface
        self._tools = None

    def tool_list(self) -> list[dict]:
        if self._tools is None:
            self._tools = tools(self.surface)
        return self._tools

    def _version_of(self, params: dict) -> str | None:
        meta = (params or {}).get("_meta") or {}
        return meta.get("io.modelcontextprotocol/protocolVersion")

    def handle(self, msg: dict) -> dict | None:
        mid = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            return None if "id" not in msg else {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "params must be an object"}}
        if method is None:
            return None  # a response from the client; this server sends no requests
        is_note = "id" not in msg

        def ok(result):
            return None if is_note else {"jsonrpc": "2.0", "id": mid, "result": result}

        def err(code, message, data=None):
            if is_note:
                return None
            e = {"code": code, "message": message}
            if data is not None:
                e["data"] = data
            return {"jsonrpc": "2.0", "id": mid, "error": e}
        stateless_v = self._version_of(params)
        if stateless_v is not None and stateless_v not in SUPPORTED:
            return err(-32022, "Unsupported protocol version", {"supported": list(SUPPORTED), "requested": stateless_v})
        stateless = stateless_v in STATELESS_VERSIONS
        info = {"name": "fallout4-forge", "title": "Fallout 4 Forge", "version": __version__}
        # 2026-07-28: every result says it is complete and names the server (there is no initialize to do it once).
        complete = {"resultType": "complete", "_meta": {"io.modelcontextprotocol/serverInfo": info}} if stateless else {}
        if method == "initialize":
            req = params.get("protocolVersion")
            v = req if req in LEGACY_VERSIONS else LEGACY_VERSIONS[0]
            return ok({"protocolVersion": v, "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": info, "instructions": INSTRUCTIONS})
        if method == "server/discover":
            return ok({"resultType": "complete", "supportedVersions": list(SUPPORTED),
                       "capabilities": {"tools": {"listChanged": False}},
                       "_meta": {"io.modelcontextprotocol/serverInfo": info}, "instructions": INSTRUCTIONS,
                       "ttlMs": 3600000, "cacheScope": "private"})
        if method in ("notifications/initialized", "notifications/cancelled"):
            return None
        if method == "ping":
            return ok({**complete})
        if method == "tools/list":
            cache = {"ttlMs": 3600000, "cacheScope": "private"} if stateless else {}
            return ok({**complete, "tools": self.tool_list(), **cache})
        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                return err(-32602, "arguments must be an object")
            names = {t["name"] for t in self.tool_list()}
            if name not in names:
                return err(-32602, f"Unknown tool: {name}")
            try:
                if name == "f4forge_run":
                    argv = [str(x) for x in args.get("argv") or []]
                    if not argv or argv[0] == "mcp":
                        raise ValueError("argv must name an f4forge command (not mcp)")
                elif name == "f4forge_capabilities":
                    argv = ["capabilities"] + ([str(args["command"])] if args.get("command") else []) + \
                        (["--full"] if args.get("full") else [])
                else:
                    argv = argv_for(name[len("f4forge_"):].replace("_", "-"), args)
            except (KeyError, ValueError) as e:
                return ok({**complete, "content": [{"type": "text", "text": json.dumps({"error": str(e)})}], "isError": True})
            code, text = run_cli(argv)
            result = {**complete, "content": [{"type": "text", "text": text}], "isError": code >= 2,
                      "_meta": {**complete.get("_meta", {}), "f4forge/exit": code, "f4forge/argv": argv}}
            try:
                result["structuredContent"] = json.loads(text)
            except ValueError:
                pass
            return ok(result)
        return err(-32601, f"Method not found: {method}")


def serve(surface: str = "full", stdin=None, stdout=None) -> int:
    if stdin is None:
        try:
            sys.stdin.reconfigure(encoding="utf-8")
            sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        except (AttributeError, ValueError):
            pass
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    srv = Server(surface)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if isinstance(msg, list):
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Batches are not supported"}}
            elif not isinstance(msg, dict):
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
            else:
                try:
                    resp = srv.handle(msg)
                except Exception as e:  # never kill the session over one request
                    resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": f"internal error: {e}"}}
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


def config_snippets() -> dict:
    """Ready-to-use client entries; nothing is written. The launcher keeps the forge's own interpreter and venv."""
    from .home import home_dir
    launcher = home_dir() / "bin" / "f4forge.cmd"
    cmd = str(launcher) if launcher.is_file() else sys.executable
    args = ["mcp"] if launcher.is_file() else ["-m", "f4forge", "mcp"]
    entry = {"command": cmd, "args": args}
    return {"command": cmd, "args": args,
            "claude_code": f"claude mcp add --scope user fallout4-forge -- \"{cmd}\" {' '.join(args)}",
            "json": {"mcpServers": {"fallout4-forge": entry}},
            "codex_toml": f"[mcp_servers.fallout4-forge]\ncommand = {json.dumps(cmd)}\nargs = {json.dumps(args)}\n",
            "compact": "append --surface compact to args for two tools instead of one per command",
            "note": ("register from an ordinary terminal; the bundle's own MCP profile writer (Set-McpProfile.ps1) is "
                     "the pack's place for machine-wide entries (docs/BUNDLE-ROW.md has the row)")}
