"""Offline candidate only. No dependency on a category, model, roster or release."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import recompute_evidence as job
from run import digest, write_state


class ReplayTests(TestCase):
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
