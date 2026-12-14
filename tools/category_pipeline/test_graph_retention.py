import json
from pathlib import Path
from statistics import median
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import graph_retention as gc
from industry import freeze_graph
from run import digest, fingerprint, write_state
from stages import CODE
from start import await_pool_order, start
from storage import capacity, impact


def pin(path):
    return dict(path=str(path), sha256=digest(path))


class RetentionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.graph = "freezer-market"
        self.options = dict(graph_name="测试", graph_code=self.graph, link_source="catforge-test")
        conf = CODE / "configs/fact-graph/freezer.json"
        self.cfg = gc.load_config(conf)[0]
        self.brain = Mock(t=SimpleNamespace(source=self.cfg["publish"]["source_id"],
                          expected_brain_id="unit", name=self.cfg["publish"]["expected_target_name"]))
        self.brain.sql.return_value = "0"
        self.plan = dict(graph=self.graph, category_code="FREEZER", run_id="unit", catalog={},
                         options=self.options, fact_config=pin(conf))
        self.entry = "sources/catforge-freezer-market-current"
        self.pointers = self.enterContext(patch("graph_retention.current_entries"))
        self.enterContext(patch("graph_retention.database_usage", return_value={}))
        self.enterContext(patch("publish.Projection.missing", return_value=(set(), set())))
        self.prev = None
        self.add(0)
        self.add(1)
        self.add(2)

    def add(self, week):
        scope = dict(project_id="catforge", category_code="FREEZER", period=f"W{week:03}", snapshot="snap")
        nodes = {}
        for kind in ("batch", "market"):
            key = [kind, scope["period"]]
            uid = kind + "-" + fingerprint(key)
            nodes[kind] = dict(kind=kind, key=key, title=kind, id=uid)
        edge = {"kind": "owns", "from": nodes["batch"]["id"], "to": nodes["market"]["id"], "evidence": []}
        graph = SimpleNamespace(nodes=nodes, scope=scope, edges={1: edge}, facts=SimpleNamespace(used={}))
        _, _, m, projection, path = freeze_graph(graph, dict(self.options, packages=self.root / "packages"),
            self.cfg, f"w{week:03}", {}, dict(previous=self.prev, review_status="approved"))
        key = self.prev = m["batch_key"]
        state = dict(batch=key, graph=self.graph, entry=projection.root, manifest_sha256=fingerprint(m))
        self.plan["catalog"][key] = dict(path=str(path), manifest_sha256=fingerprint(m))
        receipt = dict(status="verified", is_current=True, brain_id="unit", source=self.brain.t.source,
                       manifest_sha256=fingerprint(m), current_entry=self.entry, entry=projection.root,
                       pages_missing_before=0, links_missing_before=0)
        for name in ("published", "verified"):
            file = self.root / (name + ".json")
            write_state(file, receipt)
            self.plan[name] = pin(file)
        self.pointers.return_value = ({self.graph: state}, {self.entry: fingerprint(state)})

    def approved(self):
        preview = gc.maintain(self.brain, self.plan, self.root)
        self.assertEqual(preview["status"], "preview")
        self.assertIn("READ ONLY", self.brain.sql.call_args.args[0])
        return dict(self.plan, plan_sha256=preview["plan_sha256"],
                    approval=dict(decision="approved", reference="test", readers_drained=True))

    def test_100_switches_including_52_weeks_then_100_retries(self):
        samples = []
        for week in range(2, 102):
            if week > 2:
                self.add(week)
            plan = self.approved()
            result = gc.maintain(self.brain, plan, self.root)
            removed = self.plan["catalog"].pop(result["retire"])
            self.assertFalse(Path(removed["path"]).exists())
            self.assertEqual(set(self.plan["catalog"]), set(result["retained"]))
            samples.append(sum(f.stat().st_size for f in self.root.rglob("*") if f.is_file()))
        self.assertLessEqual(median(samples[-10:]), median(samples[:10]) * 1.05)
        plan["catalog"] = dict(plan["catalog"], **{result["retire"]: removed})
        self.brain.sql.reset_mock()
        for _ in range(100):
            self.assertTrue(gc.maintain(self.brain, plan, self.root)["reused"])
        self.brain.sql.assert_not_called()

    def test_recovery_after_database_commit_and_partial_removal(self):
        plan = self.approved()
        with patch("graph_retention.remove_exact", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            gc.maintain(self.brain, plan, self.root)
        old = Path(next(iter(plan["catalog"].values()))["path"])
        (old / "nodes.jsonl").unlink()
        self.brain.sql.reset_mock()
        self.assertEqual(gc.maintain(self.brain, plan, self.root)["status"], "verified")
        self.assertFalse(old.exists())
        self.assertTrue(all("DELETE FROM" not in call.args[0] for call in self.brain.sql.call_args_list))

    def test_exact_key_inspection_ignores_unregistered_directories(self):
        (self.root / "packages" / self.graph / "orphan").mkdir()
        inspection = dict(self.plan, package_roots=[str(self.root / "packages")])
        report = gc.inspect_storage(self.brain, inspection)
        self.assertEqual(report["catalog"], self.plan["catalog"])
        self.assertEqual((report["current"], report["previous"]), (1, 1))
        self.assertGreater(report["package_bytes"]["candidate"], 0)
        inspection.pop("graph")
        self.assertEqual(len(gc.inspect_storage(self.brain, inspection)["catalog"]), 2)
        inspection["package_roots"] *= 2
        with self.assertRaisesRegex(ValueError, "多份"):
            gc.inspect_storage(self.brain, inspection)

    def test_drift_failed_publish_and_unknown_file_block_cleanup(self):
        plan = self.approved()
        old = Path(next(iter(plan["catalog"].values()))["path"])
        with self.assertRaises(ValueError):
            gc.maintain(self.brain, dict(plan, plan_sha256="changed"), self.root)
        with self.assertRaises(ValueError):
            gc.maintain(self.brain, dict(plan, approval=dict(plan["approval"], readers_drained=False)), self.root)
        write_state(old / "unknown.json", {})
        with self.assertRaisesRegex(ValueError, "未登记"):
            gc.maintain(self.brain, plan, self.root)
        (old / "unknown.json").unlink()
        with patch("publish.Projection.missing", return_value=({"missing"}, set())), self.assertRaises(ValueError):
            gc.maintain(self.brain, plan, self.root)
        self.assertTrue((old / "manifest.json").is_file())
        write_state(self.root / "verified.json", {"status": "failed"})
        with self.assertRaisesRegex(ValueError, "摘要"):
            gc.maintain(self.brain, plan, self.root)

    def test_path_and_lease(self):
        lock = self.root / "lock"
        lock.touch()
        with gc.exclusive(lock), self.assertRaises(BlockingIOError), gc.exclusive(lock):
            self.fail()
        old = Path(next(iter(self.plan["catalog"].values()))["path"])
        (old / "review.json").unlink()
        (old / "review.json").symlink_to(lock)
        with self.assertRaisesRegex(ValueError, "链接"):
            self.approved()
        self.assertTrue(lock.exists())

    def test_pinned_dispatch(self):
        dep, order = self.root / "dep", self.root / "order"
        write_state(dep, dict(action="manage_graph_retention", run_id="id"))
        write_state(order, {})
        with self.assertRaises(ValueError):
            start(dep)
        with self.assertRaises(ValueError):
            await_pool_order(dep, order, digest(dep))
        with patch("graph_retention.run_retention", return_value="preview") as task:
            self.assertEqual(await_pool_order(dep, order, digest(dep)), "preview")
            task.assert_called_once_with(dep, order, digest(dep))

    def test_pointer_scope_and_duplicate(self):
        row = json.dumps([self.entry, 'heading\n\n{"graph":"freezer-market"}', self.graph])
        self.brain.sql.return_value = row
        heads, pointers = self.pointers_original(self.brain)
        self.assertIn(self.graph, heads)
        self.assertEqual(len(pointers), 1)
        self.brain.sql.return_value += "\n" + row
        with self.assertRaises(ValueError):
            self.pointers_original(self.brain)

    pointers_original = staticmethod(gc.current_entries)

    def test_capacity_and_impact(self):
        mib = 1 << 20
        item = dict(path=str(self.root), peak_bytes=3000 * mib)
        with patch("storage.shutil.disk_usage", return_value=(100 << 30, 80 << 30, 20 << 30)):
            self.assertTrue(capacity([item]))
            with self.assertRaises(ValueError):
                capacity([item, item])
        self.assertEqual(impact({"TV": "a", "AC": "b", "REF": "a"}, {"TV": "a", "REF": "b", "W": "x"}),
                         {"TV": "reuse", "AC": "withdraw", "W": "full_category", "REF": "full_category"})
