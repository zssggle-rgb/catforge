"""Offline candidate only. No dependency on a category, model, roster or release."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import recompute_evidence as job
from run import digest, write_state


class ReplayTests(TestCase):
    def test_original_scope_follows_sealed_purpose_review(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "fields.json"
            scope = dict(category_code="demo", project_id="p", version="v")
            write_state(path, dict(scope, fields={"x": {}}))
            data = dict(scope=dict(scope, dictionary_sha256=digest(path)), docs={"a": {}},
                        comparison={"old": {}}, audit={})
            before = deepcopy(data)
            scoped = dict(docs={"a": {"checked": True}}, comparison={"scoped": True})
            with patch.object(job.field_order, "evidence_inputs", return_value=scoped) as project:
                job._original_inputs(data, {}, path)
                self.assertEqual(before, data)
                project.assert_not_called()
                data["audit"]["uses"] = {}
                job._original_inputs(data, {}, path)
                project.assert_called_once_with(before["docs"], before["comparison"], {})
                self.assertEqual(data["use_fields"], {"x": {}})
                self.assertEqual(data["comparison"], scoped["comparison"])
                self.assertEqual(data["docs"], scoped["docs"])
                write_state(path, dict(scope, fields={}))
                with self.assertRaises(ValueError):
                    job._original_inputs(data, {}, path)

    def test_check_order_does_not_change_manifest(self):
        with TemporaryDirectory() as root, patch.object(job, "LAYERS", {"layer"}):
            source = SimpleNamespace(scope={}, pin="snapshot")
            graph = dict(scope={}, review_status="candidate")
            receipts = []
            for name, stats in (("x", dict(b=1, a=2)), ("y", dict(a=2, b=1))):
                result = job.Candidate(source, Path(root) / name)
                result.save("layer", graph, stats)
                for key in ("votes", "reviews", "masks"):
                    result.save(key, {})
                result.finish()
                receipts.append(digest(result.root / "isolated.json"))
            self.assertEqual(*receipts)

    def test_replay_only_adds_pinned_use_decisions(self):
        with TemporaryDirectory() as root:
            path, dictionary = Path(root) / "audit.json", Path(root) / "dictionary.json"
            write_state(dictionary, dict(category_code="demo", project_id="p", version="v", fields={}))
            scope = dict(category_code="demo", project_id="p", version="v", dictionary_sha256=digest(dictionary))
            write_state(path, dict(votes={}, uses={}, requirements={}, uses_sha256="receipt"))
            pins = (path, digest(path), "graph")
            data = dict(scope=scope, audit=dict(votes={}))
            for altered in (dict(data, audit=dict(votes={"changed": []})),
                            dict(data, scope=dict(scope, project_id="other"))):
                with self.assertRaises(ValueError):
                    job.apply_use_audit(altered, pins, dictionary)
            job.apply_use_audit(data, pins, dictionary)
            self.assertEqual(data["audit"], job.read(path))
            self.assertEqual(data["use_fields"], {})
            write_state(path, {})
            with self.assertRaises(ValueError):
                job.apply_use_audit(data, pins, dictionary)

    def test_pin_and_identity(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            doc = root / "sku-s.json"
            write_state(doc, dict(identity=dict(sku="s"), source_sha256="a"))
            path = root / "manifest.json"
            write_state(path, dict(accepted={"s": {"sha256": digest(doc)}}))
            src = root / "snapshot.json"
            write_state(src, dict(assets={"intake": dict(manifest=str(path), sha256=digest(path))},
                                  scope={}, products={"s": dict(source="a")}))
            for pin in (None, "wrong"):
                with self.assertRaises(ValueError):
                    job.Frozen(src, pin)
            batch = job.Frozen(src, digest(src))
            self.assertEqual(batch.originals()["s"]["source_sha256"], "a")
            with self.assertRaises(ValueError):
                batch.load("intake", "unbound")
            batch.snapshot["products"]["s"]["source"] = "other"
            with self.assertRaises(ValueError):
                batch.originals()

    def test_review_tracks_current_direction_and_local_restrictions(self):
        def comparison(rank):
            return dict(relation=dict(rank=rank), reasons={"h": {}})
        facts = dict(products={"a": dict(comparisons={"b": comparison(1), "c": comparison(None)})})
        blocked = dict(a={"bad"}, b={"bad"}, c=set())
        original = ["a", "b", "h", [], "l", "r"]
        values = [original, ["a", "c", "h", [], "l", "r"], ["a", "b", "h", [], "l", "bad"],
                  ["a", "b", "h", [], "bad", "r"], ["a", "b", "other", [], "l", "r"]]
        self.assertEqual(list(job.current_reviews(facts, values, blocked)), [original])

    def test_never_inherit_a_changed_passage(self):
        row = ["a", "h", "b", dict(left=["x"], right=["y"])]
        frozen = SimpleNamespace(load=lambda _, part=None: [row] if part else {"products": {}})
        engine = job.reason_comparison
        with (patch.object(engine, "evidence", return_value={}),
              patch.object(engine, "generate", return_value={"products": {}}),
              patch.object(job.reason_challenge, "candidates", return_value={("a", "h", "b"): True}),
              patch.object(job.reason_challenge, "material", side_effect=["x", "y", "x", "x"])):
            call = lambda: job.inherited(frozen, {"skus": ["a", "b"]}, {"a": set(), "b": set()})
            self.assertEqual(call(), (set(), []))
            self.assertEqual(call(), ({("a", "h", "b")}, [row]))
        with self.assertRaises(RuntimeError):
            job.offline()

    def test_cannot_publish_overwrite_mix_or_finish_partial(self):
        with TemporaryDirectory() as root:
            dest = Path(root) / "candidate"
            batch = SimpleNamespace(scope={"category_code": "X"}, pin="source")
            out = job.Candidate(batch, dest)
            with self.assertRaises(FileExistsError):
                job.Candidate(batch, dest)
            with self.assertRaises(ValueError):
                out.save("purposes", dict(scope={}, review_status="candidate"), {})
            with self.assertRaises(ValueError):
                out.finish()
            for name in job.LAYERS:
                out.save(name, dict(scope=batch.scope, review_status="candidate"), {})
            for name in ("votes", "reviews", "masks"):
                out.save(name, [])
            with self.assertRaises(ValueError):
                out.save("reviews", [])
            out.finish()
            self.assertIs(job.read(dest / "isolated.json")["publishable"], False)
            write_state(dest / "masks.json", ["tampered"])
            with self.assertRaises(ValueError):
                out.finish()
