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

    def test_full_deployment_only_for_identified_incompatibility(self):
        base = self.commit("README.md")
        sha = self.commit("apps/api-server/alembic/versions/02.py")
        main = runpy.run_path(str(HERE / "deploy"))["main"]
        observed = dict(api=base, web=base)
        with patch.dict(os.environ, FM_QA_SHA=sha), patch.dict(main.__globals__,
                verify_pair=lambda: None, remote=lambda *a, **k: subprocess.CompletedProcess([], 0, json.dumps(observed))):
            with patch.dict(main.__globals__, full_deploy=lambda value: value):
                self.assertEqual(main(), sha)
                observed["api"] = "0" * 40
                self.assertEqual(main(), sha)
                observed["api"] = "invalid"
                with self.assertRaises(ValueError):
                    main()

    def test_missing_base_does_not_reinstall_or_hide_the_full_revision(self):
        sha = self.commit("README.md")
        actual = dict(web=sha, api=sha)
        main = runpy.run_path(str(HERE / "deploy"))["main"]
        with patch.dict(os.environ, FM_QA_SHA=sha, FM_QA_BASE_SHA="0" * 40), patch.dict(
                main.__globals__, verify_pair=lambda: None,
                remote=lambda *a, **k: subprocess.CompletedProcess([], 0, json.dumps(actual)),
                full_deploy=lambda sha: self.fail("Repeated full deployment")):
            self.assertEqual(hot.candidate_revision(sha, actual, hot.classify), sha)
            main()
            actual["api"] = "pending:" + "b" * 40 + ":" + sha
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                main()

    def test_api_hot_update_no_consent_and_pair_check(self):
        home = self.root.resolve()
        directory = home / "forgemind/project"
        directory.mkdir(parents=True)
        config = directory / ("project-" + "a" * 24 + "-environment.json")
        ssh = self.root / "ssh_config"
        ssh.touch()
        config.write_text(json.dumps(dict(test_host="paired", test_url="https://test", ssh_config=str(ssh))))
        with patch.dict(os.environ, HOME=str(home), FM_QA_HOST="paired", FM_QA_URL="https://test",
                        FM_QA_SSH_CONFIG=str(ssh), FM_QA_CONFIG=str(config)):
            hot.verify_pair()
            with patch.dict(os.environ, FM_QA_HOST="other"), self.assertRaises(ValueError):
                hot.verify_pair()

    def test_unknown_outcome_does_not_reinstall(self):
        sha = self.commit(WEB_FILE)
        main = runpy.run_path(str(HERE / "deploy"))["main"]
        def unavailable(*a, **kwargs):
            raise TimeoutError()
        with patch.dict(os.environ, FM_QA_SHA=sha), patch.dict(main.__globals__, verify_pair=lambda: None,
                remote=unavailable, full_deploy=lambda value: self.fail("unexpected install")):
            with self.assertRaises(TimeoutError):
                main()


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
