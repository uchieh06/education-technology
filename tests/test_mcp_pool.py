"""Step 4.5: shared MCP sessions (coordinator._Pool). Starts real MCP servers; no API calls.

Run:  python -m unittest discover -s tests -v
"""
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import coordinator  # noqa: E402
import decision  # noqa: E402

P2 = dict(gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5, budget=1_200_000, field="MS Data Science",
          countries="UK, Australia")


def board(result):
    return [(d["id"], d["tier"], d["status"], d["budget"]["state"]) for d in result["rows"]]


def server_pids(name):
    out = subprocess.run(["pgrep", "-P", str(os.getpid()), "-f", f"mcp_servers/{name}.py"],
                         capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


class Pool(unittest.TestCase):
    def setUp(self):
        coordinator.shutdown()
        self.reuse = mock.patch.object(coordinator, "REUSE", True)
        self.reuse.start()

    def tearDown(self):
        coordinator.shutdown()
        self.reuse.stop()

    def test_same_board_as_per_request_servers(self):
        pooled = board(decision.match(P2))
        with mock.patch.object(coordinator, "REUSE", False):
            fresh = board(decision.match(P2))
        self.assertEqual(pooled, fresh)

    def test_started_once_then_reused(self):
        first = decision.match(P2)["trace"]
        second = decision.match(P2)["trace"]
        self.assertEqual([t["tool"] for t in first if not coordinator.is_call(t)], [coordinator.STARTED] * 2)
        self.assertEqual([t["tool"] for t in second if not coordinator.is_call(t)], [coordinator.REUSED] * 2)
        self.assertEqual([t["tool"] for t in first if coordinator.is_call(t)],
                         [t["tool"] for t in second if coordinator.is_call(t)])

    def test_one_process_per_server(self):
        for _ in range(5):
            decision.match(P2)
        self.assertEqual(len(server_pids("program_db")), 1)
        self.assertEqual(len(server_pids("date_tool")), 1)

    def test_killed_server_is_started_again(self):
        want = board(decision.match(P2))
        for pid in server_pids("program_db"):
            os.kill(pid, signal.SIGKILL)
        time.sleep(0.3)
        t0 = time.perf_counter()
        got = decision.match(P2)
        self.assertEqual(board(got), want)
        self.assertLess(time.perf_counter() - t0, coordinator.REQUEST_TIMEOUT_S + 10)
        self.assertIn(coordinator.STARTED, [t["tool"] for t in got["trace"] if t["server"] == "program_db"])
        self.assertTrue(coordinator.REUSE)  # recovered inside the pool, no fallback needed
        self.assertEqual(len(server_pids("program_db")), 1)

    def test_concurrent_requests_from_threads(self):
        want, results, errors = board(decision.match(P2)), [], []

        def work():
            try:
                for _ in range(5):
                    results.append(board(decision.match(P2)))
            except Exception as e:  # pragma: no cover - reported below
                errors.append(e)

        threads = [threading.Thread(target=work) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(errors, [])
        self.assertEqual(results, [want] * 20)

    def test_profile_writes_are_seen_by_the_next_read(self):
        uid = "pool-test-user"
        try:
            coordinator.save_profile(uid, {"gpa": 3.9, "plan": ["AU-ADL-MDS"]})
            self.assertEqual(coordinator.load_profile(uid)["plan"], ["AU-ADL-MDS"])
            coordinator.save_profile(uid, {"plan": []})
            self.assertEqual(coordinator.load_profile(uid)["plan"], [])
        finally:
            import json
            import config
            data = json.loads(config.PROFILE_FILE.read_text(encoding="utf-8"))
            data.pop(uid, None)
            config.PROFILE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_falls_back_to_per_request_servers_when_the_pool_fails(self):
        real = coordinator._params

        def broken(name):  # the shared server can't start; the per-request one can
            if threading.current_thread().name == "mcp-pool":
                return coordinator.StdioServerParameters(command=sys.executable, args=["-c", "raise SystemExit(1)"])
            return real(name)

        with mock.patch.object(coordinator, "_params", broken):
            got = decision.match(P2)
            self.assertFalse(coordinator.REUSE)  # switched off for the rest of this process
        self.assertTrue(got["rows"])
        self.assertIn(coordinator.STARTED, [t["tool"] for t in got["trace"]])


if __name__ == "__main__":
    unittest.main()
