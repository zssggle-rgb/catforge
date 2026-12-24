import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import graph_session as session


def sha(data):
    return hashlib.sha256(data).hexdigest()


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "plan.json"
        self.script = self.root / "action.py"
        self.script.write_text("import sys\nprint(sys.argv[1])\n")
        audit = dict(script=str(self.script), sha256=sha(self.script.read_bytes()),
                     args=["audit"], timeout=3, requires=[], uses=1)
        self.plan = dict(batch="test", session="agent:main:case", goal="audit", gateway="/unused",
                         receipts=str(self.root), actions=dict(
                             audit=audit, publish=dict(audit, args=["publish"], requires=["audit"])))

    def run_plan(self, *decisions):
        choices = iter(decisions)

        def gateway(argv, **kwargs):
            self.assertEqual(argv[:4], ["/unused", "agent", "--session-key", "agent:main:case"])
            reply = Path(argv[argv.index("--message") + 1].split("write 向 ")[1].split(" 写入")[0])
            reply.write_text(json.dumps(next(choices)))
            return subprocess.CompletedProcess(argv, 0)

        data = json.dumps(self.plan).encode()
        self.file.write_bytes(data)
        with patch.object(session.subprocess, "run", side_effect=gateway):
            return session.run(self.file, sha(data))

    def status(self):
        return json.loads((self.root / "session.json").read_bytes())["status"]

    def test_action_sequence_and_receipts(self):
        events = self.run_plan(dict(action="audit"), dict(action="publish"), dict(action="stop"))
        self.assertEqual([e["exit_code"] for e in events], [0, 0])
        self.assertEqual(Path(events[1]["log"]).read_text().strip(), "publish")
        self.assertEqual(self.status(), "stopped")
        with self.assertRaisesRegex(ValueError, "already started"):
            self.run_plan()

    def test_operator_digest(self):
        self.file.write_text("{}")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            session.run(self.file, "0" * 64)

    def test_changed_program_rejected(self):
        self.script.write_text("raise SystemExit(3)")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.run_plan(dict(action="audit"))
        self.assertEqual(self.status(), "interrupted")

    def test_injected_arguments_rejected(self):
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.run_plan(dict(action="audit", args=["unregistered"]))

    def test_missing_prerequisite(self):
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.run_plan(dict(action="publish"))

    def test_failed_check_does_not_unlock_publication(self):
        with patch.object(session, "_execute", return_value=2) as runner:
            with self.assertRaisesRegex(ValueError, "unavailable"):
                self.run_plan(dict(action="audit"), dict(action="publish"))
            runner.assert_called_once()

    def test_replay_rejected(self):
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.run_plan(dict(action="audit"), dict(action="audit"))

    def test_retry_with_new_success_receipt(self):
        self.plan["actions"]["audit"]["uses"] = 2
        with patch.object(session, "_execute", side_effect=[2, 0, 0]):
            events = self.run_plan(dict(action="audit"), dict(action="audit"),
                                   dict(action="publish"), dict(action="stop"))
        self.assertEqual([event["exit_code"] for event in events], [2, 0, 0])
        self.assertEqual(json.loads((self.root / "session.json").read_bytes())["failed"], [])

    def test_invalid_budget(self):
        self.plan["actions"]["audit"]["uses"] = 99
        with self.assertRaisesRegex(ValueError, "invalid"):
            self.run_plan()

    def test_timeout_terminates_child(self):
        self.script.write_text("import time\ntime.sleep(10)\n")
        self.plan["actions"]["audit"].update(sha256=sha(self.script.read_bytes()), timeout=1)
        events = self.run_plan(dict(action="audit"), dict(action="stop"))
        self.assertEqual(events[0]["exit_code"], 124)
        self.assertEqual(json.loads((self.root / "session.json").read_bytes())["failed"], ["audit"])

    def test_gateway_failure(self):
        self.file.write_text(json.dumps(self.plan))
        with patch.object(session.subprocess, "run", side_effect=subprocess.TimeoutExpired("gateway", 1)):
            with self.assertRaises(subprocess.TimeoutExpired):
                session.run(self.file, sha(self.file.read_bytes()))
        self.assertEqual(self.status(), "interrupted")
