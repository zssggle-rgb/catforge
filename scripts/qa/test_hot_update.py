import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hot_update as hot


class CandidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = patch.dict(os.environ, FM_QA_WORKSPACE=str(self.root))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args]).decode().strip()

    def commit(self, path):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(path)
        self.git("add", path)
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def test_candidate_checks_only_affected_components(self):
        base = self.commit("README.md")
        self.git("update-ref", "refs/forgemind/default", base)
        sha = self.commit(WEB_FILE)
        self.assertEqual(hot.scope(sha, hot.classify), {"web"})
        self.assertEqual(hot.candidate_revision(sha, {"api": base, "web": sha}, hot.classify), sha)
        self.assertEqual(hot.candidate_revision(sha, {"api": base, "web": base}, hot.classify), base)
        self.assertIsNone(hot.candidate_revision(sha, {"api": sha, "web": base}, hot.classify))
        self.assertIsNone(hot.candidate_revision(sha, {"api": base, "web": None}, hot.classify))
        self.assertIsNone(hot.candidate_revision(None, {"api": base, "web": sha}, hot.classify))

    def test_code_only_skips_peer(self):
        base = self.commit("README.md")
        self.git("update-ref", "refs/forgemind/default", base)
        sha = self.commit("tests/test_fixture.txt")
        deploy = runpy.run_path(str(HERE / "deploy"))["main"]
        with patch.dict(os.environ, FM_QA_SHA=sha):
            deploy()

    def test_cli_marks_decision_distinct_from_failure(self):
        with patch.object(hot, "candidate_sha", side_effect=hot.DecisionRequired("owner")), self.assertRaises(SystemExit) as exit:
            runpy.run_path(str(HERE / "deploy"), run_name="__main__")
        self.assertEqual(exit.exception.code, 75)
        with patch.object(hot, "candidate_sha", side_effect=ValueError("failure")), self.assertRaises(ValueError):
            runpy.run_path(str(HERE / "deploy"), run_name="__main__")

    def test_approval_binds_owner_host_sha_and_selected_option(self):
        sha = "b" * 40
        project = "project-" + "b" * 24
        config = self.root / f"forgemind/project/{project}-environment.json"
        context = self.root / ".agent-autoloop/worker/runs/2-1/context.json"
        config.parent.mkdir(parents=True)
        context.parent.mkdir(parents=True)
        config.write_text(json.dumps({"qa_decision_owner": "developer", "test_host": "paired",
                                      "test_url": "http://qa", "ssh_config": "/pair/config"}))
        answer = {"title": f"热更新 paired 的 API 服务 {sha}", "by": "developer", "card": 9, "about": "task-id",
                  "options": ["稍后", "同意仅重启该 API 服务"], "choice": 1}
        event = {"id": "card:9", "source": project + "-member", "type": "card.answered",
                 "summary": answer["title"], "subject": "task-id"}
        def write(answers, events):
            native = {"answers": answers, "events": events}
            context.write_text(json.dumps(native))
            context.with_name("entry.json").write_text(json.dumps({"run": 2, "attempt": 1, "dir": str(context.parent),
                "job": {"agent": {"id": project + "-member-dev"}, "rule": {"name": project + "-qa-member"},
                        "context": native}}))
        with patch.dict(os.environ, HOME=str(self.root), AGENT_AUTOLOOP_RUN="2", FM_QA_CONFIG=str(config),
                        AGENT_AUTOLOOP_CONTEXT=str(context), FM_QA_URL="http://qa", FM_QA_SSH_CONFIG="/pair/config"):
            write([answer], [event])
            hot.owner_consent("paired", sha)
            for field, value in [("choice", 0), ("choice", True), ("by", "another"), ("title", "old issue"), ("about", "other-task")]:
                write([{**answer, field: value}], [event])
                with self.assertRaises(ValueError):
                    hot.owner_consent("paired", sha)
            write([answer, {**answer, "card": 12, "choice": 0}], [event, {**event, "id": "card:12"}])
            with self.assertRaises(ValueError):
                hot.owner_consent("paired", sha)
            write([answer], [event])
            with patch.dict(os.environ, AGENT_AUTOLOOP_CONTEXT=str(self.root / "any.json")), self.assertRaises(ValueError):
                hot.owner_consent("paired", sha)
            with patch.dict(os.environ, AGENT_AUTOLOOP_RUN="3"), self.assertRaises(ValueError):
                hot.owner_consent("paired", sha)


WEB_FILE = "apps/factory-web/src/app.ts"


class RuntimeTest(unittest.TestCase):
    def test_deploy_excludes_installer_and_schema(self):
        path = runpy.run_path(str(HERE / "deploy"))["path_in_container"]
        self.assertEqual(path(WEB_FILE), "src/app.ts")
        self.assertEqual(path("apps/api-server/app/main.py"), "app/main.py")
        for name in ["apps/api-server/alembic/versions/01.py", "apps/factory-web/package-lock.json", "docker-compose.yml"]:
            with self.assertRaises(ValueError):
                path(name)

    def test_frontend_applies_without_api_or_host_restart(self):
        import io
        import tarfile
        import target
        deploy = runpy.run_path(str(HERE / "deploy"))
        old, new = "a" * 40, "b" * 40
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            deploy["put"](tar, "manifest", json.dumps({"part": "web", "old": old, "new": new,
                           "files": [["src/App.ts", True], ["src/deleted.ts", False]]}).encode())
            deploy["put"](tar, "0", b"candidate")
        buffer.seek(0)
        with tarfile.open(fileobj=buffer) as tar, patch.object(target, "container", return_value="paired-web"), \
                patch.object(target, "revision", return_value=old), patch.object(target, "docker") as docker:
            target.apply(tar)
        self.assertTrue(all(c.args[0] == "exec" for c in docker.call_args_list))
        self.assertEqual(docker.call_args_list[1].kwargs["input"], b"candidate")
        self.assertEqual(docker.call_args_list[-1].args[-1], new)


if __name__ == "__main__":
    unittest.main()
