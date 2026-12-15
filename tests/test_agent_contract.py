"""Agent contract: the checks every forge CLI and its MCP bridge must pass.

Shared shape across forges; only BASE (how to start this CLI) differs. Runs under
unittest and pytest, standard library only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ["-m", "f4forge"]
PYTHONPATH = ["src"]
BRIDGE = ROOT / "forge_mcp.py"


def cli(*args: str, timeout: float = 180) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if PYTHONPATH:
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT / p) for p in PYTHONPATH] + [env.get("PYTHONPATH", "")])
    return subprocess.run([sys.executable, *BASE, *args], cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)


class AgentContract(unittest.TestCase):
    def test_version_exits_zero(self):
        r = cli("--version")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"\d+\.\d+\.\d+")

    def test_capabilities_and_plan_accept_json(self):
        for args in (("capabilities", "--json"), ("plan", "make a new thing", "--json")):
            r = cli(*args)
            self.assertNotEqual(r.returncode, 2, f"{args}: usage error\n{r.stdout}\n{r.stderr}")
            json.loads(r.stdout[r.stdout.index("{") if "{" in r.stdout else 0:] or "null")

    def test_unknown_command_fails_with_usage(self):
        r = cli("no-such-command-xyz")
        self.assertNotEqual(r.returncode, 0)

    def test_usage_error_is_one_envelope_naming_the_subcommand(self):
        # Fleet rule: one JSON envelope on stdout, stderr empty, exit 2, with error, fix and next; next names the
        # subcommand's own entry, never the whole listing.
        for args, want in ((("plugin", "build", "--yaml", "nowhere", "--json"), "f4forge capabilities plugin"),
                           (("recrods", "find", "--json"), "f4forge capabilities records"),
                           (("ba2", "lst", "x"), "f4forge capabilities ba2")):
            r = cli(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertEqual(r.stderr, "", args)
            self.assertEqual(len(r.stdout.strip().splitlines()), 1, args)
            env = json.loads(r.stdout)
            self.assertTrue(env["error"] and env["fix"], env)
            self.assertEqual(env["next"], want, env)
            self.assertIn(want, env["fix"])

    def test_default_listings_stay_under_the_byte_ceiling(self):
        # Listings an agent reads whole are under 8 KB by default; --full gives everything.
        ceiling = 8192
        for args in (("capabilities",), ("capabilities", "records"), ("doctor",), ("knowledge",), ("facts",),
                     ("tools", "status"), ("logs",), ("plan", "make a new weapon mod")):
            r = cli(*args)
            self.assertLess(len(r.stdout.encode("utf-8")), ceiling, args)
            json.loads(r.stdout)
        full = json.loads(cli("capabilities", "--full").stdout)
        self.assertTrue(all("args" in c for c in full["commands"]))
        index = json.loads(cli("capabilities").stdout)
        self.assertEqual([c["command"] for c in index["commands"]], [c["command"] for c in full["commands"]])
        self.assertIn("f4forge capabilities <command>", index["next"])

    def test_help_and_version_start_nothing(self):
        for args in (("--help",), ("--version",), ("verify", "--help"), ("tools", "--help")):
            r = cli(*args, timeout=60)
            self.assertEqual(r.returncode, 0, args)
            self.assertEqual(r.stderr, "", args)

    @unittest.skipUnless(BRIDGE.is_file(), "this forge ships its own MCP server")
    def test_mcp_bridge_stdio_handshake(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "x_capabilities", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "no/such"}]
        feed = "".join(json.dumps(m) + "\n" for m in msgs)
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / x) for x in PYTHONPATH] + [os.environ.get("PYTHONPATH", "")]))
        r = subprocess.run([sys.executable, str(BRIDGE)], input=feed, capture_output=True, text=True,
                           encoding="utf-8", timeout=240, cwd=ROOT, env=env)
        replies = {m["id"]: m for m in map(json.loads, r.stdout.splitlines())}
        init = replies[1]["result"]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        tid = init["serverInfo"]["name"]
        names = [t["name"] for t in replies[2]["result"]["tools"]]
        for k in ("plan", "capabilities", "doctor", "run"):  # a richer server may add tools; these four are the contract
            self.assertIn(f"{tid}_{k}", names)
        self.assertIn("error", replies[3])  # wrong prefix is refused, not guessed
        self.assertEqual(replies[4]["error"]["code"], -32601)
        call = {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": f"{tid}_capabilities", "arguments": {}}}
        r = subprocess.run([sys.executable, str(BRIDGE)], input=json.dumps(call) + "\n", capture_output=True,
                           text=True, encoding="utf-8", timeout=240, cwd=ROOT, env=env)
        res = json.loads(r.stdout)["result"]
        self.assertFalse(res["isError"], res)
        self.assertTrue(res["structuredContent"]["commands"])


if __name__ == "__main__":
    unittest.main()
