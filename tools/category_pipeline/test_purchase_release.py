import csv
from collections import defaultdict
import json
from pathlib import Path
from types import SimpleNamespace
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from openpyxl import Workbook

import graph_delivery as delivery
import purchase_release as pub
from purchase_evidence import reviewed, validate_category
from pool_retention import retire_details
from storage import Inventory, artifacts
from purchase_graph import build_relations
from run import digest, fingerprint, write_state
from scope import read_rosters
from stages import CODE
from start import await_pool_order, start


class PurchaseReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve()
        self.config = conf = CODE / "configs/fact-graph/refrigerator.json"
        fc = delivery.load_config(conf)[0]
        self.code = code = fc["category"]["code"]
        self.fc = fc
        self.meta = dict(category_code=code, project_id=fc["project_id"], snapshot="snap", version="v1", period="W")
        book = Workbook()
        book.active.title = "本品机型"
        book.create_sheet("机型池")
        for sheet in book:
            sheet.append(["品类", "机型编码", "品牌", "标准机型"])
            for sku in "ABCD":
                sheet.append(["冰箱", sku, sku, sku+"型"])
        self.book = root / "book.xlsx"
        book.save(self.book)
        book.close()
        write_state(root / "excel-scope.json", dict(category="冰箱",
                    source_rows=read_rosters(self.book, "冰箱", "本品机型", "机型池")))
        products = {s: dict(brand=s, model=s+"型") for s in "ABCD"}
        write_state(root / "inventory.json", dict(snapshot="snap", products=products))
        config = root / "config.json"
        write_state(config, dict(self.meta, brand_groups=[]))
        self.item = dict(work=str(root), binding=str(config), binding_sha256=digest(config),
                         config=str(config), config_sha256=digest(config), snapshot="snap",
                         brain_id="brain", project_id=fc["project_id"])
        calc = root / "deployment.json"
        out = root / "out"
        self.calc = dict(action="review_model_pool", mode="decisions", run_id="r1", workbook=str(self.book),
                         workbook_sha256=digest(self.book), categories={code: self.item}, output=str(out))
        write_state(calc, self.calc)
        self.rows = []
        brands = {}
        def side(sku):
            return dict(products[sku], sku=sku, positioning={"evidence_id": "ref"}, market="k", spec="x")
        for sku in products:
            folder = out / code / fingerprint(sku)[:24] / "rank"
            folder.mkdir(parents=True)
            offers = {sku: [dict(anchor=side(sku), peer=side(peer), prices={}, limits=["缺价"],
                               route="用途", needs=[], shared_tasks=[]) for peer in products if peer != sku]}
            stamp = fingerprint(offers)
            write_state(folder / "运行摘要.json", dict(self.meta, choice_candidates_sha256=stamp))
            write_state(folder / "选购方案候选.json", offers)
            decision = dict(task="冷藏", required="家用", preference="嵌入", gain="温区", tradeoff="空间", kind="方案")
            verdicts = {peer: dict(status="pass", reason="同用途", refs=["本/"+peer, "候/"+peer],
                                    decision=decision) for peer in products if peer != sku}
            proof = folder / "选购方案复核.json"
            write_state(proof, dict(self.meta, candidates_sha256=stamp, decisions={sku: verdicts}))
            brands[sku] = dict(brand=sku, ranking=str(folder), counts={sku: 0}, snapshot="snap",
                               choice_review_sha256=digest(proof))
            self.rows.append(dict(products[sku], category=code, sku=sku, choice_pass=3, choice_count=3,
                                  task_pass=0, task_checks=0, choice_extra=0, extra_pass=0))
        self.category = dict(matched=4, unmatched=0, brands=brands)
        report = dict(mode="decisions", run_id="r1", subjects=4, deployment_sha256=digest(calc),
                      workbook_sha256=digest(self.book), categories={code: self.category},
                      status="blocked", published=False, unblocked_below_minimum=4)
        build_relations(out, report, self.rows)
        with (out / "pool-skus.csv").open("w") as stream:
            writer = csv.DictWriter(stream, list(self.rows[0]))
            writer.writeheader()
            writer.writerows(self.rows)
        report["sku_sha256"] = digest(out / "pool-skus.csv")
        write_state(out / "pool-report.json", report)
        self.settings = dict(action="publish_purchase_graph", run_id="r1", results=str(out), calculation=str(calc),
                             approval=dict(decision="approved", reference="owner", report_sha256=digest(out/"pool-report.json"),
                                           relations_sha256=report["purchase_graph"]["sha256"]),
                             output=str(root / "published"), previous={code: None}, program="sha")
        self.deployment, self.request = root/"release.json", root/"order.json"
        write_state(self.deployment, self.settings)
        write_state(self.request, dict(action="publish_purchase_graph", run_id="r1",
                                       deployment_sha256=digest(self.deployment)))

    def test_retire_only_independent_pool_details_after_successful_replay(self):
        root = self.root / "out"
        calc = Path(self.settings["calculation"])
        self.calc.update(manage_storage=True, lease=str(self.root / "lease"))
        write_state(calc, self.calc)
        folder = root / self.code / fingerprint("A")[:24] / "rank"
        detail = folder / "逐对候选核验.csv"
        detail.write_text("regenerable")
        proof = folder / "运行摘要.json"
        report = json.loads((root / "pool-report.json").read_bytes())
        registry = root / "pool-storage.json"
        inputs = {self.code: "frozen"}
        write_state(registry, vars(Inventory(inputs, *artifacts(root))))
        report.update(storage_sha256=digest(registry), deployment_sha256=digest(calc))
        write_state(root / "pool-report.json", report)
        self.settings["approval"]["report_sha256"] = digest(root / "pool-report.json")
        write_state(self.deployment, self.settings)
        accepted = self.root / "accepted.json"
        write_state(accepted, {"status": "verified"})
        settings = dict(publication=dict(path=str(self.deployment), sha256=digest(self.deployment)),
                        acceptance=dict(path=str(accepted), sha256=digest(accepted)),
                        lease=self.calc["lease"], run_id=self.calc["run_id"])
        with patch("pool_retention.pool_inputs", return_value=inputs), patch("pool_retention.verify_live") as live:
            preview = retire_details(settings)
            self.assertEqual(preview["files"], 1)
            self.assertTrue(detail.is_file())
            settings.update(plan_sha256=preview["plan_sha256"], approval=dict(
                decision="approved", reference="fixture", readers_drained=True, independent_pool=True))
            live.side_effect = ValueError("missing")
            with self.assertRaisesRegex(ValueError, "missing"):
                retire_details(settings)
            self.assertTrue(detail.is_file())
            live.side_effect = None
            self.assertEqual(retire_details(settings)["status"], "verified")
            self.assertTrue(retire_details(settings)["reused"])
            self.assertTrue(proof.is_file())
            self.assertFalse(detail.exists())
            self.assertEqual(len(reviewed(self.settings)[1][self.code]), 12)

    def test_full_replay_and_archived_evidence(self):
        out = self.root / "out"
        before = reviewed(self.settings)[1]
        self.assertEqual(len(before[self.code]), 12)
        with tarfile.open(out/"review-evidence.tar.gz", "w:gz") as archive:
            archive.add(out / self.code, arcname="./"+self.code)
        (out / self.code).rename(out / "offline")
        self.assertEqual(reviewed(self.settings)[1], before)
        with tarfile.open(out/"review-evidence.tar.gz", "w:gz"):
            pass
        with self.assertRaisesRegex(ValueError, "缺少"):
            reviewed(self.settings)

    def test_no_unapproved_or_tampered_edges(self):
        with self.assertRaises(ValueError):
            reviewed(dict(self.settings, approval=dict(self.settings["approval"], decision="pending")))
        out = self.root / "out"
        proof = next(out.glob("*/*/rank/选购方案复核.json"))
        data = proof.read_bytes()
        proof.write_text("{}")
        with self.assertRaisesRegex(ValueError, "复核摘要"):
            reviewed(self.settings)
        proof.write_bytes(data)
        with (out/"pool-relations.jsonl").open("a") as stream:
            stream.write("{}")
        with self.assertRaisesRegex(ValueError, "已变化"):
            reviewed(self.settings)

    def test_pool_leak_duplicate_shortage_and_evidence(self):
        edges = reviewed(self.settings)[1][self.code]
        for records in (edges[:-1], edges+[edges[0]], [dict(edges[0], peer="missing")]+edges[1:],
                        [dict(edges[0], snapshot="old")]+edges[1:], [dict(edges[0], reason="")]+edges[1:]):
            with self.assertRaises(ValueError):
                validate_category(self.code, self.item, self.book, self.rows, self.category, records)
        config = Path(self.item["config"])
        write_state(config, dict(self.meta, brand_groups=[["A", "B"]]))
        with self.assertRaisesRegex(ValueError, "端点"):
            validate_category(self.code, dict(self.item, config_sha256=digest(config), binding_sha256=digest(config)),
                              self.book, self.rows, self.category, edges)

    def test_only_pinned_order_may_publish(self):
        with self.assertRaises(ValueError):
            start(self.deployment, request=self.request)
        with self.assertRaises(ValueError):
            pub.run_release(self.deployment, self.request)
        stamp = digest(self.deployment)
        with patch.object(pub, "run_release", return_value={"published":True}) as run:
            self.assertTrue(await_pool_order(self.deployment, self.request, stamp)["published"])
            run.assert_called_once_with(self.deployment, self.request, expected=stamp)
        write_state(self.request, {"action": "review_model_pool"})
        with self.assertRaises(ValueError):
            await_pool_order(self.deployment, self.request, stamp)

    def test_graph_and_native_readback(self):
        edges = reviewed(self.settings)[1][self.code]
        fm = dict(batch_key="snap", category=self.code)
        write_state(self.root / "facts-verify.json", dict(status="verified", manifest_sha256=fingerprint(fm), brain_id="brain"))
        write_state(self.root / "battle-publish-bind.json",
                    dict(expected_target_name=self.fc["publish"]["expected_target_name"], target="target"))
        nodes = []
        def node(kind, key, **data):
            nodes.append(dict(id=kind+"-"+fingerprint([key]), kind=kind, key=[key], title=key, data=data))
        node("category", "冰箱")
        for sku in "ABCD":
            node("sku", sku, model_code=sku, model_name=sku+"型", registered_brand={"brand_name":sku})
        with patch.object(pub, "load_package", return_value=(self.fc, fm, nodes, [])), patch.object(pub, "upstream", return_value={}):
            rel = pub.prepare(self.code, self.item, self.settings, edges, self.root)
        target = SimpleNamespace(name=self.fc["publish"]["expected_target_name"], source=self.fc["publish"]["source_id"],
                                 expected_brain_id="brain")
        with patch.object(delivery.Target, "load", return_value=target), patch.object(delivery, "load_config", return_value=(self.fc, {})):
            _, manifest, graph = rel.open()
        audit = pub.read(rel.package/"review.json")
        def fetch(brain, g, slugs, direction):
            result = defaultdict(dict)
            for (a, b, _), value in g.links.items():
                src, dst = (a, b) if direction == "out" else (b, a)
                if src in slugs:
                    result[src][dst] = json.loads(value)
            return result
        with patch.object(pub, "adjacent", side_effect=fetch):
            self.assertEqual(pub.reconcile(None, graph, manifest, audit)["verified_pairs"], 12)
            rows = pub.live_choices(None, graph, audit["skus"], "in", ["A"])
            self.assertEqual({r["detail"]["anchor"] for r in rows}, set("BCD"))
        with patch.object(pub, "adjacent", return_value={}):
            with self.assertRaisesRegex(ValueError, "覆盖不足"):
                pub.reconcile(None, graph, manifest, audit)

    def test_staging_failure_never_switches(self):
        releases = {k: SimpleNamespace(manifest_sha256=k, brain_id=k) for k in "ab"}
        def deliver(phase, release, reconcile):
            if release.brain_id == "b" and phase == "stage":
                raise ValueError("incomplete")
            return dict(status="verified", manifest_sha256=release.manifest_sha256, brain_id=release.brain_id,
                        entry="batch", current_entry="pointer", source="default",
                        is_current=True, pages_missing_before=0, links_missing_before=0)
        with patch.object(delivery, "deliver_one", side_effect=deliver) as run:
            with self.assertRaises(ValueError):
                delivery.deliver_all(releases, self.root, None)
            self.assertEqual([c.args[0] for c in run.call_args_list], ["stage","stage"])
            run.reset_mock()
            for key, value in releases.items():
                write_state(self.root / (key+"-activate.json"), deliver("activate", value, None))
            delivery.deliver_all(releases, self.root, None, verify_only=True)
            self.assertEqual([c.args[0] for c in run.call_args_list], ["verify","verify"])

    def test_every_publisher_must_read_the_same_current_version(self):
        proof = dict(status="verified", manifest_sha256="m", brain_id="b", source="default",
                     entry="batch", current_entry="pointer", is_current=True,
                     pages_missing_before=0, links_missing_before=0)
        delivery.confirm_delivery(proof, proof)
        for key in ("brain_id", "entry", "source", "manifest_sha256", "current_entry", "is_current",
                    "pages_missing_before", "links_missing_before", "status", "differences"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                delivery.confirm_delivery(proof, dict(proof, **{key:"different"}))

    def test_repaired_evidence_requires_matching_accepted_receipt(self):
        folder = self.root
        manifest = dict(scope={"snapshot":"s"})
        write_state(folder/"manifest.json", manifest)
        receipt = dict(status="verified", is_current=True, brain_id="b", current_entry="current",
                       package=str(folder), manifest_sha256=fingerprint(manifest))
        write_state(folder/"claims-verify.json", dict(receipt, manifest_sha256="old"))
        write_state(folder/"claims-evidence-verify.json", receipt)
        write_state(folder/"acceptance-report.json", dict(status="passed", live_graphs=dict(claims=receipt)))
        self.assertEqual(delivery.verified_pointer(folder,"claims","b","s"), ("current",fingerprint(manifest)))
        write_state(folder/"acceptance-report.json", dict(status="failed"))
        with self.assertRaises(ValueError):
            delivery.verified_pointer(folder,"claims","b","s")

    def test_changed_predecessor_or_upstream(self):
        manifest = dict(scope={"project_id":"p"}, graph="g", previous=None, batch_key="k", upstream={"slug":"m"})
        brain = Mock()
        graph = SimpleNamespace(source="default")
        brain.sql.side_effect = [json.dumps([json.dumps({"manifest_sha256":"m"}),None]), ""]
        self.assertIsNone(delivery.check_inputs(brain, graph, manifest))
        for previous in ({"batch":"other"}, {"batch":"k","manifest_sha256":"different"}):
            brain.sql.side_effect = [json.dumps([json.dumps({"manifest_sha256":"m"}),None]),
                                     json.dumps([json.dumps(previous),None])]
            with self.assertRaises(ValueError):
                delivery.check_inputs(brain, graph, manifest)
        brain.sql.side_effect = [json.dumps([json.dumps({"manifest_sha256":"old"}),None])]
        with self.assertRaisesRegex(ValueError, "上游"):
            delivery.check_inputs(brain, graph, manifest)
