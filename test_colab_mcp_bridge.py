#!/usr/bin/env python3
"""Unit tests for colab_mcp_bridge.py and setup-colab.sh (zero third-party deps, Python 3.9+)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent
BRIDGE_SCRIPT = REPO_DIR / "colab_mcp_bridge.py"
SETUP_COLAB_SCRIPT = REPO_DIR / "setup-colab.sh"

FAKE_UPSTREAM_SOURCE = r'''#!/usr/bin/env python3
import json
import sys

connected = False

INITIAL_TOOLS = [
    {
        "name": "open_colab_browser_connection",
        "description": "Opens a connection to Google Colab browser session.",
        "inputSchema": {"type": "object", "properties": {}},
    }
]

UNLOCKED_TOOLS = INITIAL_TOOLS + [
    {
        "name": "add_code_cell",
        "description": "Adds a Python code cell to the connected Colab notebook.",
        "inputSchema": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
        },
    },
    {
        "name": "run_code_cell",
        "description": "Runs a code cell in the connected Colab runtime.",
        "inputSchema": {
            "type": "object",
            "properties": {"cell_id": {"type": "string"}},
            "required": ["cell_id"],
        },
    },
]

def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        continue
    if method == "initialize":
        emit({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {"listChanged": True}},
                "serverInfo": {"name": "FakeColabMCP", "version": "1.0.0"},
            },
        })
        continue
    if method == "tools/list":
        emit({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": UNLOCKED_TOOLS if connected else INITIAL_TOOLS},
        })
        continue
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "open_colab_browser_connection":
            connected = True
            emit({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
            emit({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": "true"}],
                    "structuredContent": {"result": True},
                },
            })
            continue
        if name == "crash_now":
            sys.exit(42)
        if not connected:
            emit({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Tool {name} not available before connection"},
            })
            continue
        if name == "add_code_cell":
            emit({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"cell_id": "cell-1", "code": args.get("code", "")})}]
                },
            })
            continue
        if name == "run_code_cell":
            emit({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"executed {args.get('cell_id')}: NVIDIA T4 OK"}]
                },
            })
            continue
        emit({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unknown tool: {name}"},
        })
        continue
    emit({
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    })
'''


class _BridgeClient:
    def __init__(self, upstream_bin: str) -> None:
        env = os.environ.copy()
        env["GEMINIDOCK_COLAB_MCP_BIN"] = upstream_bin
        self.proc = subprocess.Popen(
            [sys.executable, str(BRIDGE_SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.notifications: list[dict] = []

    def send(self, payload: dict) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def rpc(self, req_id: int, method: str, params: dict | None = None) -> dict:
        req: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            req["params"] = params
        self.send(req)
        assert self.proc.stdout is not None
        while True:
            raw = self.proc.stdout.readline()
            if not raw:
                raise RuntimeError("Bridge stdout closed unexpectedly")
            msg = json.loads(raw)
            if "id" not in msg:
                self.notifications.append(msg)
                continue
            if msg.get("id") == req_id:
                return msg

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        for stream in (self.proc.stdout, self.proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass


class TestColabMCPBridge(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(prefix="colab-bridge-test-")
        self.fake_upstream = Path(self.tmpdir.name) / "fake_colab_mcp.py"
        self.fake_upstream.write_text(FAKE_UPSTREAM_SOURCE, encoding="utf-8")
        os.chmod(self.fake_upstream, 0o755)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_full_connect_unlock_and_dual_call_paths(self) -> None:
        client = _BridgeClient(str(self.fake_upstream))
        try:
            init_resp = client.rpc(
                1,
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "unit-test", "version": "1.0"},
                },
            )
            self.assertEqual(init_resp["result"]["capabilities"]["tools"]["listChanged"], True)
            client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

            list1 = client.rpc(2, "tools/list", {})
            tool_names_before = [t["name"] for t in list1["result"]["tools"]]
            for expected in ("colab_connect", "colab_status", "colab_list_tools", "colab_call_tool", "open_colab_browser_connection"):
                self.assertIn(expected, tool_names_before)
            self.assertNotIn("run_code_cell", tool_names_before)

            status1 = client.rpc(3, "tools/call", {"name": "colab_status", "arguments": {}})
            st1_data = json.loads(status1["result"]["content"][0]["text"])
            self.assertTrue(st1_data["upstream_running"])
            self.assertFalse(st1_data["connected"])
            self.assertEqual(st1_data["unlocked_tool_count"], 0)

            # Calling locked tool before connect gives helpful error hint
            locked = client.rpc(4, "tools/call", {"name": "colab_call_tool", "arguments": {"name": "run_code_cell", "arguments": {"cell_id": "c1"}}})
            self.assertTrue(locked["result"]["isError"])
            self.assertIn("colab_connect", locked["result"]["content"][0]["text"])

            # Connect via static colab_connect tool -> triggers notification + returns unlocked tool schemas
            conn = client.rpc(5, "tools/call", {"name": "colab_connect", "arguments": {}})
            self.assertFalse(conn["result"]["isError"])
            conn_data = json.loads(conn["result"]["content"][0]["text"])
            self.assertTrue(conn_data["connected"])
            self.assertEqual(conn_data["unlocked_tool_count"], 2)
            unlocked_names = [t["name"] for t in conn_data["tools"]]
            self.assertEqual(unlocked_names, ["add_code_cell", "run_code_cell"])
            self.assertTrue(any(n.get("method") == "notifications/tools/list_changed" for n in client.notifications))

            # Path A: call unlocked tool through static colab_call_tool (for clients without list_changed)
            add_res = client.rpc(
                6,
                "tools/call",
                {
                    "name": "colab_call_tool",
                    "arguments": {"name": "add_code_cell", "arguments": {"code": "print('hi')"}},
                },
            )
            self.assertFalse(add_res["result"].get("isError", False))
            self.assertEqual(json.loads(add_res["result"]["content"][0]["text"])["cell_id"], "cell-1")

            # Path B: call unlocked tool directly as native MCP tool (for dynamic clients)
            run_res = client.rpc(7, "tools/call", {"name": "run_code_cell", "arguments": {"cell_id": "cell-1"}})
            self.assertFalse(run_res["result"].get("isError", False))
            self.assertIn("NVIDIA T4 OK", run_res["result"]["content"][0]["text"])

            # Updated tools/list now includes dynamic upstream tools directly too
            list2 = client.rpc(8, "tools/list", {})
            tool_names_after = [t["name"] for t in list2["result"]["tools"]]
            self.assertIn("add_code_cell", tool_names_after)
            self.assertIn("run_code_cell", tool_names_after)

            # Recursive meta-tool invocation is rejected
            rec = client.rpc(9, "tools/call", {"name": "colab_call_tool", "arguments": {"name": "colab_connect"}})
            self.assertTrue(rec["result"]["isError"])
            self.assertIn("递归", rec["result"]["content"][0]["text"])
        finally:
            client.close()

    def test_upstream_crash_recovers_cleanly_on_next_call(self) -> None:
        client = _BridgeClient(str(self.fake_upstream))
        try:
            client.rpc(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
            client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

            crash_resp = client.rpc(2, "tools/call", {"name": "colab_call_tool", "arguments": {"name": "crash_now"}})
            self.assertTrue(crash_resp["result"]["isError"])

            # Next call restarts upstream automatically
            status = client.rpc(3, "tools/call", {"name": "colab_status", "arguments": {}})
            st_data = json.loads(status["result"]["content"][0]["text"])
            self.assertTrue(st_data["upstream_running"])
            self.assertFalse(st_data["connected"])
        finally:
            client.close()

    def test_missing_upstream_binary_degrades_gracefully(self) -> None:
        missing = str(Path(self.tmpdir.name) / "does-not-exist-colab-mcp")
        client = _BridgeClient(missing)
        try:
            init_resp = client.rpc(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
            self.assertIn("result", init_resp)
            tools_resp = client.rpc(2, "tools/list", {})
            names = [t["name"] for t in tools_resp["result"]["tools"]]
            self.assertEqual(names, ["colab_connect", "colab_status", "colab_list_tools", "colab_call_tool"])

            status = client.rpc(3, "tools/call", {"name": "colab_status", "arguments": {}})
            self.assertTrue(status["result"]["isError"])
            st_data = json.loads(status["result"]["content"][0]["text"])
            self.assertFalse(st_data["upstream_running"])
            self.assertIn("setup-colab.sh", st_data["error"])
        finally:
            client.close()

    def test_setup_colab_dry_run_scripts(self) -> None:
        for extra in (["--dry-run"], ["--uninstall", "--dry-run"]):
            proc = subprocess.run(
                ["bash", str(SETUP_COLAB_SCRIPT), *extra],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)


if __name__ == "__main__":
    unittest.main()
