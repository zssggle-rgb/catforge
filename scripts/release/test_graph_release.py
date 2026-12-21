import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import graph
import receiver


REPO = Path(__file__).resolve().parents[2]


class GraphReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
        cls.bundle = graph.package(REPO, cls.sha)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "deploy"
        self.root.mkdir()
        self.data = self.home / "data/brains"
        self.data.mkdir(parents=True)
        (self.data / "current").write_text("accepted-graph")
        self.env = dict(FM_RELEASE_TARGET=json.dumps(dict(
            host="example.invalid", user="deploy", directory=str(self.root), branch="main")),
            FM_RELEASE_KEY="key", FM_RELEASE_KNOWN_HOSTS="pins",
            FM_RELEASE_WORKSPACE=str(REPO), FM_RELEASE_SHA=self.sha)
        self.request = dict(self.bundle, action="deploy", qa=True)

    def tearDown(self):
        self.assertEqual((self.data / "current").read_text(), "accepted-graph")

    def legacy(self):
        # Reproduce the pre-existing launcher and release layout in a disposable directory.
        old = dict(self.request, sha="a" * 40)
        self.root.joinpath("releases").mkdir()
        folder = self.root / "releases" / old["sha"]
        receiver.stage(self.root, old, True).rename(folder)
        (folder / "GRAPH_SHA256").unlink()
        (folder / "tools/gtm-sample").mkdir()
        (folder / "tools/gtm-sample/demo").write_text("not shipped")
        (self.root / "current").symlink_to(folder)
        python = self.home / "runtime/onnx/bin/python3"
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        launcher = self.root / "run-category"
        launcher.write_text('#!/bin/sh\n[ "$1" = --version ] && cat "$HOME/deploy/current/SOURCE_COMMIT"\n')
        launcher.chmod(0o700)
        return folder

    def test_registered_entrypoints_and_exact_git_content(self):
        for name in ("qa", "release"):
            config = json.loads((REPO / ".forgemind" / (name + ".json")).read_bytes())
            for action in ("deploy", "probe"):
                entry = REPO / config[action]
                self.assertTrue(os.access(entry, os.X_OK))
                self.assertEqual(entry.parent, REPO / "scripts/release")
        files = self.bundle["files"]
        self.assertIn("tools/category_pipeline/acceptance.py", files)
        self.assertIn("configs/metric-graph/catalog.json", files)
        for required in ("category_pipeline/expert_pack", "graph_refresh/change_plan", "metric_graph/sources"):
            self.assertIn("tools/" + required + ".py", files)
        self.assertTrue(all(k.startswith(("tools/", "configs/", "skills/")) for k in files))
        for name in ["apps/api-server/app/main.py", "data/brains/current", "tools/openclaw/key",
                     "tools/gtm-sample/server.py", "tools/fact_graph/../secret", "tools/fact_graph/.env"]:
            self.assertFalse(receiver.included(name))
        with self.assertRaisesRegex(ValueError, "SHA mismatch"):
            graph.invoke("deploy", dict(self.env, FM_RELEASE_SHA="b"*40))
        with self.assertRaises(ValueError):
            graph.package(REPO, "main")

    def test_production_transition_and_rollback_are_code_only(self):
        old = self.legacy()
        before = receiver.apply(self.root, {"action": "preflight"}, False)
        self.assertEqual(before["deploy_sha"], old.name)
        self.assertFalse((self.root / "graph-history").exists())
        deploy = dict(self.request, qa=False, before=before)
        live = receiver.apply(self.root, deploy, False)
        self.assertEqual(live["deploy_sha"], self.sha)
        self.assertEqual(live["graph_sha256"], self.bundle["digest"])
        self.assertFalse((receiver.current(self.root) / "tools/gtm-sample").exists())
        with self.assertRaisesRegex(ValueError, "changed since preflight"):
            receiver.apply(self.root, deploy, False)
        self.assertEqual(receiver.apply(self.root, dict(deploy, before=live), False), live)
        reverse = {"action": "rollback", "from": self.sha, "sha": old.name,
                   "digest": before["graph_sha256"], "tree": before["source_tree"]}
        with self.assertRaisesRegex(ValueError, "current changed"):
            receiver.apply(self.root, {**reverse, "from": old.name}, False)
        self.assertEqual(receiver.apply(self.root, reverse, False), before)
        self.assertEqual(receiver.current(self.root), old)
        self.assertTrue((self.root / "graph-versions" / self.sha).is_dir())

    def test_failed_live_probe_restores_pointer(self):
        old = self.legacy()
        before = receiver.probe(self.root, False)
        check = receiver.check_runtime

        def fail_new(root, folder, qa, active=False):
            if folder.name == self.sha and active:
                raise ValueError("broken launcher")
            check(root, folder, qa, active)

        with patch.object(receiver, "check_runtime", side_effect=fail_new):
            with self.assertRaisesRegex(ValueError, "broken launcher"):
                receiver.apply(self.root, dict(self.request, before=before), False)
        self.assertEqual(receiver.current(self.root), old)

    def test_tampering_and_invalid_archives_never_activate(self):
        for name in ("../escape", "/tmp/escape", "tools/fact_graph/../../secret", "apps/app"):
            with self.assertRaisesRegex(ValueError, "invalid archive"):
                receiver.apply(self.root, dict(self.request, files={name: ""}), True)
        with self.assertRaisesRegex(ValueError, "graph content changed"):
            receiver.apply(self.root, dict(self.request, digest="0"*64), True)
        self.assertFalse(os.path.lexists(self.root / "current"))
        receiver.apply(self.root, self.request, True)
        target = receiver.current(self.root)
        (target / receiver.START).write_text("tampered")
        with self.assertRaisesRegex(ValueError, "content changed"):
            receiver.probe(self.root, True)
        with self.assertRaisesRegex(ValueError, "invalid skill"):
            (target / next(iter(receiver.LINKS))).unlink()
            receiver.probe(self.root, True)

    def test_cli_qa_uses_only_isolated_home_and_returns_machine_readable_sha(self):
        ssh = self.home / "ssh"
        ssh.write_text('#!/bin/sh\nfor arg do last=$arg; done\nexec sh -c "$last"\n')
        ssh.chmod(0o700)
        env = dict(os.environ, HOME=str(self.home), PATH=str(self.home) + ":" + os.environ["PATH"],
                   FM_QA_WORKSPACE=str(REPO), FM_QA_HOST="isolated-test",
                   FM_QA_SSH_CONFIG="test-config", FM_QA_SHA=self.sha)
        def invoke(script):
            return json.loads(subprocess.check_output([REPO / "scripts/release" / script],
                                                      cwd=self.home, env=env, timeout=25))
        self.assertFalse(invoke("qa-probe")["healthy"])
        self.assertEqual(invoke("qa-deploy")["deploy_sha"], self.sha)
        del env["FM_QA_SHA"]
        self.assertTrue(invoke("qa-probe")["healthy"])
        folder = receiver.current(self.home / ".local/share/catforge-graph-qa")
        (folder / "SOURCE_TREE").write_text("f" * 40)
        self.assertFalse(invoke("qa-probe")["healthy"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_pinned_ssh_and_invalid_targets(self):
        req = {}
        argv = graph.command(self.env, False, req)
        self.assertIn("-oStrictHostKeyChecking=yes", argv)
        self.assertIn("-oUserKnownHostsFile=pins", argv)
        self.assertEqual(req["directory"], str(self.root))
        self.assertIn("sudo -n -H -u catforge-graph-test", argv[-1])
        with self.assertRaises(ValueError):
            graph.command(dict(self.env, FM_RELEASE_TARGET=json.dumps(dict(
                host="example.invalid", user="deploy", branch="main", directory="/opt/catforge"))), False, {})
        with self.assertRaisesRegex(ValueError, "wrong graph target"):
            receiver.receive(dict(qa=False, directory=str(self.home), action="probe"))

    def test_broken_candidate_entry_does_not_activate(self):
        files = dict(self.bundle["files"])
        files[receiver.START] = base64.b64encode(b"raise SystemExit(4)").decode()
        digest = receiver.fingerprint({k: base64.b64decode(v) for k, v in files.items()})
        with self.assertRaises(subprocess.CalledProcessError):
            receiver.apply(self.root, dict(self.request, files=files, digest=digest), True)
        self.assertFalse((self.root / "current").exists())
