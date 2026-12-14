#!/usr/bin/env python3
"""Unit tests for mcp_server.py non-blocking wait_seconds, background, and status(task_id)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import mcp_server


MOCK_CLI = """#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
if args and args[0] == "status":
    print("mock status ok")
    sys.exit(0)

brief_idx = args.index("--brief") + 1
brief_text = Path(args[brief_idx]).read_text(encoding="utf-8")
state_dir = Path(os.environ["TEST_STATE_DIR"])
res_file = Path(os.environ["TEST_WORK_DIR"]) / f"result-{os.getpid()}.md"

if "FAIL_FAST" in brief_text:
    sys.stderr.write("mock error exit 13\\n")
    sys.exit(13)

task_id = f"T-{os.getpid()}"
task_path = state_dir / "tasks" / f"{task_id}-{os.getpid()}.json"
task_path.write_text(
    json.dumps(
        {
            "task_id": task_id,
            "pid": os.getpid(),
            "status": "running",
            "conv_id": "conv.mock.123",
            "dir": os.environ["TEST_WORK_DIR"],
            "result_path": str(res_file),
        }
    ),
    encoding="utf-8",
)

if "SLOW" in brief_text:
    time.sleep(1.4)

res_file.write_text("状态: ok\\n\\n## 结果\\nMock OK\\n\\nDONE\\n", encoding="utf-8")
task_path.write_text(
    json.dumps(
        {
            "task_id": task_id,
            "pid": os.getpid(),
            "status": "done",
            "conv_id": "conv.mock.123",
            "dir": os.environ["TEST_WORK_DIR"],
            "result_path": str(res_file),
        }
    ),
    encoding="utf-8",
)
print(str(res_file))
"""


class McpServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-geminidock-mcp-"))
        self.state_dir = self.tmp / "state"
        (self.state_dir / "tasks").mkdir(parents=True)
        self.mock_bin = self.tmp / "mock-gemini-app-run"
        self.mock_bin.write_text(MOCK_CLI, encoding="utf-8")
        self.mock_bin.chmod(0o755)

        self.orig_cli = mcp_server.CLI_BIN
        self.orig_state = mcp_server.STATE_DIR
        self.orig_probe = mcp_server.BACKGROUND_PROBE_SECONDS
        self.orig_env = (os.environ.get("TEST_STATE_DIR"), os.environ.get("TEST_WORK_DIR"))

        mcp_server.CLI_BIN = self.mock_bin
        mcp_server.STATE_DIR = self.state_dir
        mcp_server.BACKGROUND_PROBE_SECONDS = 0.6
        os.environ["TEST_STATE_DIR"] = str(self.state_dir)
        os.environ["TEST_WORK_DIR"] = str(self.tmp)

    def tearDown(self) -> None:
        mcp_server.CLI_BIN = self.orig_cli
        mcp_server.STATE_DIR = self.orig_state
        mcp_server.BACKGROUND_PROBE_SECONDS = self.orig_probe
        for k, v in zip(("TEST_STATE_DIR", "TEST_WORK_DIR"), self.orig_env):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tools_list_schema(self) -> None:
        resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = {t["name"]: set(t["inputSchema"]["properties"].keys()) for t in resp["result"]["tools"]}
        self.assertEqual(set(tools.keys()), {"dispatch", "followup", "status"})
        self.assertTrue({"dir", "brief_text", "timeout", "background", "wait_seconds"}.issubset(tools["dispatch"]))
        self.assertTrue({"conv_id", "dir", "text", "timeout", "background", "wait_seconds"}.issubset(tools["followup"]))
        self.assertTrue({"all", "task_id"}.issubset(tools["status"]))

    def test_sync_fast_task_returns_done(self) -> None:
        res = mcp_server._run_dispatch(str(self.tmp), "FAST_TASK", 5, wait_seconds=5)
        self.assertFalse(res.get("isError"))
        data = json.loads(res["content"][0]["text"])
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["conv_id"], "conv.mock.123")
        self.assertIn("Mock OK", data["result"])

    def test_sync_wait_seconds_hands_off_without_killing(self) -> None:
        res = mcp_server._run_dispatch(str(self.tmp), "SLOW_SYNC", 5, wait_seconds=0.4)
        self.assertFalse(res.get("isError"))
        data = json.loads(res["content"][0]["text"])
        self.assertEqual(data["status"], "running")
        self.assertTrue(data["task_id"].startswith("T-"))

        time.sleep(1.5)
        st = json.loads(mcp_server._run_status(task_id=data["task_id"])["content"][0]["text"])
        self.assertEqual(st["status"], "done")
        self.assertIn("Mock OK", st["result"])

    def test_background_dispatch_and_status_lookup(self) -> None:
        res = mcp_server._run_dispatch(str(self.tmp), "SLOW_BG", 5, background=True)
        self.assertFalse(res.get("isError"))
        data = json.loads(res["content"][0]["text"])
        self.assertEqual(data["status"], "running")
        self.assertGreater(data["pid"], 0)

        time.sleep(1.7)
        by_tid = json.loads(mcp_server._run_status(task_id=data["task_id"])["content"][0]["text"])
        by_pid = json.loads(mcp_server._run_status(task_id=str(data["pid"]))["content"][0]["text"])
        self.assertEqual(by_tid["status"], "done")
        self.assertEqual(by_pid["task_id"], data["task_id"])
        self.assertIn("Mock OK", by_tid["result"])

    def test_background_captures_fast_failure(self) -> None:
        res = mcp_server._run_dispatch(str(self.tmp), "FAIL_FAST", 5, background=True)
        self.assertTrue(res.get("isError"))
        self.assertIn("exit 13", res["content"][0]["text"])

    def test_status_missing_task_id_returns_error(self) -> None:
        res = mcp_server._run_status(task_id="non-existent-task-id")
        self.assertTrue(res.get("isError"))


if __name__ == "__main__":
    unittest.main()
