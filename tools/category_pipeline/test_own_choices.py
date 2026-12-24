import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from decision_supplement import supplement
from own_choice_package import index_relations, package
from own_choice_release import stage
from own_choices import calculate, freeze, manufacturer, partition, rank_hints, weekly
from run import digest, fingerprint, write_state
from tools.sku_competition.matching import Product


class OwnReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = w = Path(temp.name)
        self.scope = dict(project_id="test", category_code="TEST", period="W", snapshot="s")
        rows = [dict(model_code=k, brand_name=k, model_name=k, in_pool=k != "a", own=k in "az") for k in "abcdz"]
        nodes = [dict(id="ref"+k, data=dict(model_code=k, period_label="W", channel="甲",
                      average_price_cny="100", quantity_units="1")) for k in "abcdz"]
        self.data = dict(grant=dict(own=list("az"), competitors=list("bcd")), archive=list("bcdz"), profiles={},
                         scope=self.scope, release_sha256="r", metric_sha256="m", choice_sha256="c",
                         metrics=dict(roster=rows, nodes=nodes, pool_pairs=[["z", "b"]],
                                      edition=dict(version="v", weeks=["W"], release_sha256="r")))
        self.market = dict(period="W", channels=["甲"], median_min=2, quartile_min=4,
                           round_steps=[[0, 10]], price_gap=.25, boundary_gap=.05, capacity_gap=.15)
        self.products = {k: Product(k, {"品牌": k, "型号": k, "基础市场": "小", "原始规格": "小"},
                         {}, [], "", "", set(), {}, positioning=dict(evidence_id=k, title=k))
                         for k in "abcdz"}
        self.cfg = dict(self.scope, brand_groups=[list("az")])
        write_state(w / "bind.json", dict(reviews={}, profiles="profiles"))
        write_state(w / "config.json", self.cfg)
        write_state(w / "inventory.json", dict(products={k: dict(brand=k) for k in self.products}))
        write_state(w / "acceptance-options.json", dict(model={}, workers=1))
        self.item = dict(work=str(w), config=str(w / "config.json"), config_sha256=digest(w / "config.json"),
                         binding=str(w / "bind.json"), binding_sha256=digest(w / "bind.json"), snapshot="s",
                         project_id="test", brain_id="team")
        self.out = w / "review" / "TEST"

    @staticmethod
    def review(packets, *args):
        return {p["id"]: {b: dict(status="pass", reason="同一任务", refs=["本/"+b, "候/"+b],
                    decision=dict(kind="直接", task="洗涤", required="洗", preference="低噪",
                                  gain="省电", tradeoff="更慢")) for b in p["checks"]} for p in packets}

    def run_review(self):
        bound = ("a", None, self.cfg, self.market, self.products, {}, {}, {}, {}, {}, {}, "s", {})
        with patch("own_choices.load", return_value=bound), patch("pool_job.review_packets", self.review):
            return calculate("TEST", self.item, self.data, self.out, review=True)

    def test_replay_direction_price_and_evidence(self):
        self.assertEqual(self.run_review(), {"a": 3})
        write_state(self.root / "TEST.json", self.data)
        path = self.root / "pkg"
        report = package(self.root, self.out.parent, path, ["TEST"])
        self.assertEqual(report["status"], "pending_business_review")
        self.assertEqual(report["purchase_graph"]["types"], {"直接竞品": 3})
        index = json.loads((path / "index.json").read_bytes())["TEST"]
        self.assertEqual(set(index["outgoing"]), {"a"})
        self.assertEqual(index["incoming"]["b"], ["a"])
        edges = list(map(json.loads, (path / "pool-relations.jsonl").read_text().splitlines()))
        approval = dict(decision="approved", reference="fixture", report_sha256=digest(path / "pool-report.json"),
                        relations_sha256=digest(path / "pool-relations.jsonl"))
        target = self.root / "released"
        args = (path, self.root, self.out.parent, target)
        with self.assertRaises(ValueError):
            stage(*args, dict(approval, decision="pending"), "a" * 40)
        self.assertEqual(stage(*args, approval, "a" * 40)["TEST"], digest(target / "TEST.json"))
        with self.assertRaises(ValueError):
            index_relations(edges + edges[:1], {"TEST": self.data})
        self.data["metrics"]["nodes"][0]["data"]["period_label"] = "other"
        with self.assertRaises(ValueError):
            index_relations(edges, {"TEST": self.data})
        write_state(self.out / "选购方案复核.json", {})
        with self.assertRaises(ValueError):
            package(self.root, self.out.parent, self.root / "tampered", ["TEST"])

    def test_missing_price_and_shortfall(self):
        self.data["metrics"]["nodes"] = []
        self.assertEqual(self.run_review(), {"a": 0})
        write_state(self.root / "TEST.json", self.data)
        report = package(self.root, self.out.parent, self.root / "pkg", ["TEST"])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["purchase_graph"]["below_three"], 1)

    def test_out_of_pool_group_and_duplicate(self):
        self.cfg["brand_groups"][0].append("b")
        with self.assertRaises(ValueError):
            self.run_review()
        nodes = self.data["metrics"]["nodes"]
        with self.assertRaises(ValueError):
            weekly(nodes + nodes, self.products, self.market)
        self.data["metrics"]["roster"][1]["in_pool"] = False
        with self.assertRaises(ValueError):
            partition(self.data)
        bad = dict(eligible_anchors=["a"], candidates=["b"])
        invalid = dict(anchor={"sku": "a"}, peer={"sku": "z"})
        with self.assertRaises(ValueError):
            supplement(None, None, dict(minimum_competitors=3), bad, {}, {}, None,
                       retrieve=lambda short: {"a": [invalid]})

    def test_freeze_rejects_changed_receipt(self):
        w = self.root
        (w / "choice").mkdir()
        write_state(w / "choice/review.json", dict(skus=dict.fromkeys("bcdz")))
        manifest = dict(approval=dict(decision="approved"), output_sha256={
            "review.json": digest(w / "choice/review.json")})
        write_state(w / "choice/manifest.json", manifest)
        (w / "objects").mkdir()
        path = w / "objects/nodes.jsonl"
        path.write_text(json.dumps(dict(id="profile:a", data=dict(sku="a"))) + "\n")
        edition = self.data["metrics"]["edition"]
        edition["input_sha256"] = "digest"
        write_state(w / "verified.json", dict(**edition, status="verified", category_code="TEST", event="one",
                    publication={"metrics": "objects"}, files={"objects/nodes.jsonl": digest(path)}))
        write_state(w / "current.json", dict(event="one"))
        edition["release_sha256"] = digest(w / "verified.json")
        write_state(w / "metric-weekly.json", self.data["metrics"])
        write_state(w / "release.json", dict(scope=self.scope, grant=self.data["grant"], mode="choices",
                    supplemental_own=["a"], choices=dict(manifest_sha256=fingerprint(manifest)),
                    metric_weekly_sha256=digest(w / "metric-weekly.json")))
        self.assertEqual(partition(freeze(w, w, {"a": {}}))[1], ["a"])
        write_state(w / "current.json", dict(event="two"))
        with self.assertRaises(ValueError):
            freeze(w, w, {"a": {}})

    def test_manufacturer_identity_and_provenance(self):
        src = dict(model_code="a", model_name="a", brand="a", id=1, data_period="date")
        for n in range(1, 4):
            src.update({f"slot{n}_title": "节能", f"slot{n}_desc": "省电"})
        p = dict(row_id=1, sku="a", period="date", attributes={"size": "小"},
                 claims=[dict(slot=4, description="省水")])
        row = self.data["metrics"]["roster"][0]
        market = dict(spec_fields=["size"], capacity_field="size",
                      base_markets=[dict(name="测试", specs=[["小"]])])
        args = ("a", row, dict(source=src, profile=p), market, self.cfg)
        product = manufacturer(*args)
        self.assertEqual(product.cited_slots["public.model_point_comparison:1:4"], "省水")
        self.assertFalse(product.core)
        p["row_id"] = 2
        with self.assertRaises(ValueError):
            manufacturer(*args)

    def test_old_ranking_is_a_hint_only(self):
        edges = self.root / "edges.jsonl"
        details = [dict(relation="入选本款竞品榜", detail={"本品SKU": "a", "候选SKU": k, "名次": 1}) for k in "bz"]
        edges.write_text(json.dumps(dict(name="SKU竞品榜关联", evidence=details)) + "\n")
        m = dict(scope=self.scope, output_sha256={"edges.jsonl": digest(edges)})
        write_state(self.root / "manifest.json", m)
        write_state(self.root / "competitor-brand-1-verify.json",
                    dict(status="verified", package=str(self.root), brain_id="team", manifest_sha256=fingerprint(m)))
        args = (self.root, self.item, self.scope, ["a"], ["b"])
        self.assertEqual(rank_hints(*args), {"a": {"b": 1}})
        edges.write_text("")
        with self.assertRaises(ValueError):
            rank_hints(*args)
