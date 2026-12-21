import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from graphlib import CycleError
from pathlib import Path
from unittest.mock import call, patch

from tools.expert_queue import delivery_status as queue


class DeliveryStatusTest(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((queue.ROOT / queue.PLAN).read_text(encoding="utf-8"))
        self.catalog = json.loads((queue.ROOT / queue.STUDIES).read_text(encoding="utf-8"))
        self.studies = {code: queue.Study(**item) for code, item in self.catalog.items()}

    def files(self, code):
        return self.studies[code].files(code)

    def test_current_catalog(self):
        source, studies, _ = queue.snapshot()
        self.assertEqual(source, "worktree")
        self.assertEqual(len(studies), 32)
        self.assertEqual({k for k, s in studies.items() if not s.requires}, {"MR-03", "CI-05", "CI-01", "CS-01"})
        self.assertEqual(self.files("MR-03"), [
            "tools/openclaw/manager-answer/studies/MR-03.mjs",
            "tools/openclaw/manager-answer/MR-03.test.mjs",
            "tools/openclaw/skills/catforge-market-map/studies/MR-03.md",
            "docs/expert-qa/delivery/MR-03.md",
        ])
        paths = [p for k in studies for p in self.files(k)]
        self.assertEqual(len(set(paths)), 128)
        self.assertTrue(all(r["state"] == "complete" for r in queue.evaluate(studies, set(paths)).values()))

    def test_partition_and_dependency_integrity(self):
        for wrong in ("BA-05", "CI-06", "ZZ-01"):
            broken = self.studies.copy()
            broken[wrong] = broken.pop("CI-05")
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                queue._validate(self.plan, broken)
        for fields in (dict(wave=3), dict(issue=1), dict(skill="../secret"), dict(team=" "),
                       dict(requires=[]), dict(requires=["MR-03", "MR-03"]), dict(requires=["CI-06"])):
            broken = self.studies.copy()
            broken["MR-04"] = replace(broken["MR-04"], **fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                queue._validate(self.plan, broken)
        with self.assertRaises(ValueError):
            queue._validate(self.plan + self.plan[:1], self.studies)
        with self.assertRaises(ValueError):
            queue._unique([("MR-03", {}), ("MR-03", {})])

    def test_original_graph_cannot_hide_missing_deps_or_cycles(self):
        mr = next(q for q in self.plan if q["id"] == "MR-03")
        for dep in ("CI-06", "unknown"):
            mr["requires"] = [dep]
            with self.assertRaises(ValueError):
                queue._validate(self.plan, self.studies)
        mr["requires"] = ["MR-04"]
        with self.assertRaises(CycleError):
            queue._validate(self.plan, self.studies)

    def test_partial_and_transitive_wait_even_across_waves(self):
        ready = queue.evaluate(self.studies, set())
        self.assertEqual(ready["MR-03"]["state"], "ready")
        self.assertEqual(ready["MR-04"]["state"], "waiting")
        paths = set(self.files("MR-03")[1:] + self.files("MR-04"))
        status = queue.evaluate(self.studies, paths)
        self.assertEqual(status["MR-03"]["state"], "partial")
        self.assertEqual(status["MR-03"]["missing"], self.files("MR-03")[:1])
        self.assertEqual(status["MR-04"]["state"], "complete")
        self.assertEqual(status["MR-04"]["blocked_by"], ["MR-03"])
        self.assertEqual(status["PR-03"]["blocked_by"], ["MR-04"])
        self.assertEqual(status["PR-03"]["state"], "waiting")
        paths.update(self.files("MR-03"))
        self.assertEqual(queue.evaluate(self.studies, paths)["PR-03"]["state"], "ready")

    def test_worktree_excludes_empty_files_directories_and_links(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(queue, "ROOT", Path(tmp).resolve()):
            (queue.ROOT / "test").write_text("hello", encoding="utf-8")
            (queue.ROOT / "zero").touch()
            (queue.ROOT / "dir").mkdir()
            (queue.ROOT / "link").symlink_to("test")
            available = queue._available(["test", "missing", "zero", "dir", "link"], None)
            self.assertEqual(available, {"test"})

    def test_git_reads_one_commit_and_excludes_symlinks_and_empty_blobs(self):
        sha = "1" * 40
        paths = self.files("MR-03")
        tree = (f"100644 blob {sha}      5\t{paths[0]}\0"
                f"120000 blob {sha}      4\t{paths[1]}\0"
                f"100755 blob {sha}      0\t{paths[2]}\0")
        with patch.object(queue, "_git", side_effect=[sha + "\n", json.dumps(self.plan),
                                                       json.dumps(self.catalog), tree]) as git:
            source, _, available = queue.snapshot("delivery")
        self.assertEqual(source, sha)
        self.assertEqual(available, {paths[0]})
        self.assertEqual(git.call_args_list[:3], [
            call("rev-parse", "--verify", "--end-of-options", "delivery^{commit}"),
            call("show", f"{sha}:{queue.PLAN}"), call("show", f"{sha}:{queue.STUDIES}"),
        ])
        self.assertEqual(git.call_args.args[:5], ("ls-tree", "-l", "-z", sha, "--"))

    def test_invalid_ref_never_falls_back_to_local_files(self):
        with self.assertRaises(ValueError):
            queue.snapshot(" ")
        with patch.object(queue.subprocess, "run", side_effect=subprocess.CalledProcessError(128, "git")) as git:
            with self.assertRaises(subprocess.CalledProcessError):
                queue.snapshot("missing")
        git.assert_called_once()
        self.assertEqual(git.call_args.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")

    def test_cli_filter_does_not_hide_upstream_and_check_never_claims_acceptance(self):
        paths = set(self.files("PR-03"))
        with patch.object(queue, "snapshot", return_value=("source", self.studies, paths)):
            with redirect_stdout(io.StringIO()) as buf, self.assertRaises(SystemExit) as failed:
                queue.main(["--wave", "3", "--team", "消费与产品", "--check", "PR-03", "--json"])
            self.assertEqual(failed.exception.code, 1)
            report = json.loads(buf.getvalue())
            self.assertIn("未核实", report["notice"])
            self.assertEqual(report["counts"], {"complete": 1})
            self.assertEqual(report["studies"]["PR-03"]["blocked_by"], ["MR-04"])
            paths.update(self.files("MR-03") + self.files("MR-04"))
            with redirect_stdout(io.StringIO()) as buf:
                queue.main(["--check", "PR-03"])
            self.assertIn("文件齐备", buf.getvalue())
