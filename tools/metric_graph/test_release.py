import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.fact_graph.review import hash_of
from .package import compile_files, verify, write_package
from .release import activate, audit, changes, current, main
from .sources import configuration, read_extract
from .test_sources import example, save_input


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = configuration("REFRIGERATOR")

    def candidate(self, name):
        rows = example(self.cfg)
        rows[1]["row"]["imported_at"] = name
        src = self.root/(name+".jsonl")
        save_input(src, rows)
        frozen = read_extract(src, self.cfg)
        folder = self.root/name
        write_package(folder, compile_files(self.cfg, frozen))
        return folder, audit(verify(folder, self.cfg, frozen), frozen, {})

    def apply(self, item, previous=None, action="publish", pin=None):
        folder, summary = item
        approval = dict(action=action, audit_sha256=pin or hash_of(summary), previous=previous,
                        reviewer="test", reference="fixture", review_status="approved")
        return activate(self.root, folder, summary, approval, previous, action)

    def test_first_publish_stale_review_and_rollback(self):
        a = self.candidate("a")
        b = self.candidate("b")
        root = self.root/self.cfg.category
        self.assertIsNone(current(root))
        first = self.apply(a)
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.apply(b)
        with self.assertRaisesRegex(ValueError, "Review"):
            self.apply(b, first, pin="wrong")
        self.assertEqual(current(root)["event"], first)
        second = self.apply(b, first)
        self.assertEqual(current(root)["changes"]["sources"], ["scope"])
        with self.assertRaisesRegex(ValueError, "Rollback"):
            self.apply(self.candidate("other"), second, "rollback")
        final = self.apply(a, second, "rollback")
        self.assertEqual(current(root)["event"], final)
        self.assertEqual(current(root)["summary"], a[1])
        (b[0]/"coverage.json").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.apply(b, final)
        self.assertEqual(current(root)["event"], final)

    def test_cli_and_definition_versions(self):
        out, summary = self.candidate("a")
        stream = io.StringIO()
        with redirect_stdout(stream):
            main(["audit", "--category", self.cfg.category, "--input", str(self.root/"a.jsonl"), "--out", str(out)])
        self.assertEqual(json.loads(stream.getvalue())["audit_sha256"], hash_of(summary))
        changed = dict(summary, definitions={k: "changed" for k in summary["definitions"]})
        with self.assertRaisesRegex(ValueError, "new version"):
            changes(summary, changed)
        daily = dict(summary, sources=dict(summary["sources"], checker={"digest": "new"}))
        self.assertEqual(changes(summary, daily)["outputs"], ["competitor_listing"])
