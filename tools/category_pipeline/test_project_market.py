import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from project_market import direct_response, markets, published_predecessor, retained_policy
from run import fingerprint, write_state

SPEC = ["door"]
QUESTION = {("A", "Q1"): dict(core=True, question="怎样冷藏更省空间"),
            ("A", "Q2"): dict(core=True, question="剩菜怎样分开存"),
            ("B", "Q1"): dict(core=True, question="怎样冷藏更省空间"),
            ("B", "Q3"): dict(core=True, question="蔬果怎么保持水分")}
# Each SKU carries its own selling-point names; the CSV only says which S code a standard used.
POINTS = {"A": {"S1": "可调搁架", "S2": "干湿分区"}, "B": {"S3": "窄机身", "S4": "保湿抽屉"}}

# The real 逐款归属.csv columns (audit/input-schema.json); the CSV has no parameters column.
COLUMNS = ["SKU", "购买问题编号", "基础市场", "问题编号", "角色", "购买问题", "因素名称", "题内序号", "关注点编号",
           "选择标准", "通用关注点", "卖点编号", "直接卖点", "厂家引文", "原文依据", "比较前提",
           "支持范围", "产品分组", "客群", "场景", "用户任务", "条件归属", "战场编码", "依据", "去向",
           "审阅说明", "价值战场", "条件战场", "编码", "直接回应", "本次采用卖点"]


class CompetitorResumeTests(unittest.TestCase):
    def test_retained_cohort_inherits_only_a_verified_policy_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            previous = work / "previous"
            previous.mkdir()
            policy = {"policy": "air_conditioner"}
            self.assertIs(retained_policy(work, policy), policy)
            write_state(work / "retained-verify.json", {"status": "verified"})
            write_state(work / "retained.json", {"previous": str(previous)})
            write_state(previous / "competitors-verify.json", {"status": "failed"})
            with self.assertRaisesRegex(ValueError, "竞品回读"):
                retained_policy(work, policy)
            write_state(previous / "competitors-verify.json", {"status": "verified"})
            binding = {"project_id": "catforge", "category_code": "AC", "semantics_sha256": "original"}
            write_state(previous / "competition-config.json", {"criterion_binding": binding})
            self.assertEqual(retained_policy(work, policy)["criterion_binding"], binding)
            explicit = dict(policy, criterion_binding={"semantics_sha256": "explicit"})
            self.assertIs(retained_policy(work, explicit), explicit)

    def test_previous_brand_release_is_pinned_for_changed_content(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = "a" * 64
            package = root / "graph-code" / key
            package.mkdir(parents=True)
            manifest = dict(batch_key=key, previous=None, version="run-brand-1-old", scope={"brand":"Home"},
                            approved_review_sha256="original")
            write_state(package / "manifest.json", manifest)
            receipt = root / "verify.json"
            write_state(receipt, dict(status="verified", is_current=True, brain_id="brain", source="default",
                                      entry=f"sources/graph-{key}-batch-{'b' * 64}",
                                      manifest_sha256=fingerprint(manifest)))
            target = {"expected_brain_id":"brain", "source":"default"}
            self.assertIsNone(published_predecessor(receipt,target,root,"run-brand-1-","Home","original"))
            self.assertEqual(published_predecessor(receipt,target,root,"run-brand-1-","Home","updated"),key)
            with self.assertRaisesRegex(ValueError,"品牌"):
                published_predecessor(receipt,target,root,"run-brand-1-","Other","updated")


def field_row(sku, code, qid, standard, quote, adopted):
    """One real source row: 直接回应 is an S-code to name object, 本次采用卖点 a JSON list."""
    row = {name: "" for name in COLUMNS}
    row.update(编码=code, SKU=sku, 购买问题编号=qid, 购买问题=QUESTION[(sku, qid)]["question"],
               选择标准=standard, 厂家引文=quote, 本次采用卖点=json.dumps(adopted),
               直接回应=json.dumps({sid: POINTS[sku][sid] for sid in adopted}))
    return row


def build(root, rows, questions=QUESTION):
    (root / "profiles").mkdir()
    inventory = {}
    for sku in dict.fromkeys(s for s, _ in questions):
        inventory[sku] = dict(parameters=dict(door="单门"))
        (root / "profiles" / sku).mkdir()
        points = [dict(id=sid, dimension="卖点", name=name, statement=name, evidence=[], knowledge=[])
                  for sid, name in POINTS[sku].items()]
        doc = {"items": points, "购买决策因素画像": {"购买问题": [
            dict(编号=q, 购买问题=v["question"], 本款角色="核心选购因素" if v["core"] else "重点比较因素")
            for (s, q), v in questions.items() if s == sku]}}
        (root / "profiles" / sku / "五维分析.json").write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (root / "inventory.json").write_text(json.dumps({"products": inventory}), encoding="utf-8")
    (root / "criteria-catalogue.json").write_text(json.dumps({"groups": [
        dict(code=code, name="标准" + code) for code in ("K1", "K2", "K3")]}, ensure_ascii=False),
        encoding="utf-8")
    (root / "research").mkdir()
    (root / "research" / "市场研究.json").write_text(json.dumps({"market_segments": [
        dict(id="R", result="嵌入式冰箱以超薄机身减少厨房占用")]}, ensure_ascii=False), encoding="utf-8")
    (root / "criteria-reviews" / "v1").mkdir(parents=True)
    with (root / "criteria-reviews" / "v1" / "逐款归属.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def shape():
    return dict(period="W1", channels=["线上"], spec_fields=SPEC, battlefield_limit=4,
                base_markets=[dict(name="单门市场", specs=[["单门"]], limit=2)])


class MarketReuseTests(unittest.TestCase):
    def test_complete_configured_shape_is_returned_untouched(self):
        configured = shape()
        configured.update(battlefield_limit=6, pending_fields=[])
        configured["base_markets"] = [
            dict(name="空调挂机", specs=[["挂机"]], fields=[
                dict(code="AC1", name="快速制冷", outcome="进房即凉", needs=["K1"], needs_match="all",
                     prefer_over=["AC2"]),
                dict(code="AC2", name="夜间省电", outcome="低功耗运行", needs=["K2"])]),
            dict(name="空调柜机", specs=[["柜机"]], fields=[
                dict(code="AC3", name="大空间送风", outcome="全屋覆盖", needs=["K1"])])]
        configured["needs"] = {"K1": dict(codes=["K1"], criterion=r"\S", point=r"\S")}
        configured["research_segments"] = ["R"]
        with tempfile.TemporaryDirectory() as folder:
            out = markets(Path(folder), Path(folder) / "missing", configured, {"model": "m"}, "v1")
        self.assertIs(out, configured)
        self.assertEqual(out["base_markets"][0]["fields"][0]["prefer_over"], ["AC2"])

    def test_partial_configuration_is_refused(self):
        broken = shape()
        broken["base_markets"][0]["fields"] = [dict(code="X", name="半配置", outcome="越界", needs=["K1"])]
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "Partially configured"):
                markets(Path(folder), Path(folder) / "missing", broken, {"model": "m"}, "v1")
        missing_needs = shape()
        missing_needs["base_markets"][0]["fields"] = [dict(code="X", name="无规则", outcome="越界", needs=["K1"])]
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "need"):
                markets(Path(folder), Path(folder) / "missing", missing_needs, {"model": "m"}, "v1")


class MarketGroundingTests(unittest.TestCase):
    def run_market(self, rows, answers, questions=QUESTION):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build(root, rows, questions)
            with patch("project_market.deepseek", side_effect=answers) as provider:
                out = markets(root, root / "profiles", shape(), {"model": "m"}, "v1")
            decision = json.loads((root / "market-1-decision.json").read_text())
            return dict(out=out, decision=decision, prompt=provider.call_args_list[0].args[0])

    def test_insufficient_evidence_stays_pending(self):
        rows = [field_row("A", "K1", "Q1", "冷藏室可调搁架", "搁架可调", ["S1"]),
                field_row("B", "K3", "Q3", "保湿抽屉", "保湿抽屉", ["S4"])]
        out = self.run_market(rows, [
            {"fields": [dict(name="两个SKU各一项", outcome="合并", needs=["K1", "K3"])]},
            {"fields": []}])["out"]
        self.assertEqual(out["base_markets"][0]["fields"], [])
        self.assertEqual([f["name"] for f in out["pending_fields"][0]["fields"]], ["两个SKU各一项"])

    def test_model_receives_real_questions_and_names_sources(self):
        rows = [field_row("A", "K1", "Q1", "冷藏室可调搁架", "搁架可调", ["S1"]),
                field_row("B", "K3", "Q3", "保湿抽屉", "保湿抽屉", ["S4"])]
        result = self.run_market(rows, [
            {"fields": [dict(name="暂不成立", outcome="待核", needs=["K1", "K3"])]}, {"fields": []}])
        observed = json.loads(result["prompt"].split("\n", 1)[1])["observed"]
        self.assertEqual({row["code"] for row in observed}, {"K1", "K3"})
        evidence = {row["code"]: row["evidence"] for row in observed}
        self.assertEqual({item["sku"] for item in evidence["K1"]}, {"A"})   # real per-SKU evidence rows
        adopted = {p["sid"]: p["name"] for p in evidence["K1"][0]["adopted"]}
        self.assertEqual(adopted, {"S1": "可调搁架"})
        self.assertEqual(evidence["K1"][0]["source"], "搁架可调")
        self.assertEqual(evidence["K1"][0]["qid"], "Q1")
        self.assertNotIn("evidence_name", result["prompt"])


def real_points(sku, *codes):
    return {sid: dict(id=sid, dimension="卖点", name=POINTS[sku][sid]) for sid in codes}


class DirectResponseTests(unittest.TestCase):
    def test_adopted_sales_points_are_named_from_the_same_row(self):
        row = field_row("A", "K1", "Q1", "冷藏室可调搁架", "搁架可调", ["S1"])
        points = real_points("A", "S1", "S2")
        self.assertEqual(direct_response(row, points), [{"sid": "S1", "name": "可调搁架"}])
        self.assertNotIn("S2", str(direct_response(row, points)))
        row["直接回应"] = json.dumps({"S1": "可调搁架", "S2": "干湿分区"})
        row["本次采用卖点"] = "[]"
        self.assertEqual(direct_response(row, points), [])

    def test_unadopted_or_out_of_bounds_codes_raise(self):
        points = real_points("A", "S1", "S2")
        cases = [(["S2"], {"S1": "可调搁架"}, "not answered"),
                 (["S9"], {"S9": "越界"}, "not in this SKU"),
                 ("S1", {"S1": "可调搁架"}, "list"),
                 (["S1"], ["S1"], "object")]
        for adopted, direct, message in cases:
            with self.subTest(message=message):
                row = field_row("A", "K1", "Q1", "冷藏室可调搁架", "搁架可调", ["S1"])
                row["本次采用卖点"] = json.dumps(adopted)
                row["直接回应"] = json.dumps(direct)
                with self.assertRaisesRegex(ValueError, message):
                    direct_response(row, points)

    def test_non_selling_point_dimension_raises(self):
        row = field_row("A", "K1", "Q1", "冷藏室可调搁架", "搁架可调", ["S1"])
        points = {"S1": dict(id="S1", dimension="场景", name="可调搁架")}
        with self.assertRaisesRegex(ValueError, "not a selling point"):
            direct_response(row, points)


class FixtureMarketTests(unittest.TestCase):
    """Real source rows: the adopted list wins, and only a same-SKU same-question pair is a combination."""

    QUESTIONS = {("A", "Q1"): dict(core=True, question="怎样冷藏更省空间"),
                 ("A", "Q2"): dict(core=True, question="剩菜怎样分开存"),
                 ("B", "Q1"): dict(core=True, question="怎样冷藏更省空间"),
                 ("B", "Q3"): dict(core=True, question="蔬果怎么保持水分")}

    def run_market(self, rows, answers):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build(root, rows, self.QUESTIONS)
            with patch("project_market.deepseek", side_effect=answers) as provider:
                out = markets(root, root / "profiles", shape(), {"model": "m"}, "v1")
            return out, provider.call_args_list[0].args[0]

    def positive(self):
        # One SKU (A) answers K1 and K2 under the same core question Q1; K2 also names S1 unadopted.
        row = field_row("A", "K2", "Q1", "干湿分区", "干湿分开", ["S2"])
        return [field_row("A", "K1", "Q1", "冷藏室可调搁架", "搁架可调", ["S1"]),
                dict(row, 直接回应=json.dumps({"S1": "可调搁架", "S2": "干湿分区"})),
                field_row("B", "K3", "Q3", "保湿抽屉", "保湿抽屉", ["S4"])]

    def test_same_sku_same_question_selects_a_real_pair(self):
        out, prompt = self.run_market(self.positive(), [
            {"fields": [dict(name="同题真组合", outcome="同一问题同时满足", needs=["K1", "K2"])]},
            {"fields": []}])
        fields = out["base_markets"][0]["fields"]
        self.assertEqual([(f["name"], f["needs"]) for f in fields], [("同题真组合", ["K1", "K2"])])
        evidence = fields[0]["evidence"]
        self.assertEqual((evidence["sku"], evidence["qid"]), ("A", "Q1"))
        # The unadopted S1 named in K2 is never forwarded downstream.
        self.assertEqual(evidence["adopted"], {"K1": "可调搁架", "K2": "干湿分区"})
        observed = json.loads(prompt.split("\n", 1)[1])["observed"]
        k2 = next(row for row in observed if row["code"] == "K2")
        self.assertEqual({p["sid"] for item in k2["evidence"] for p in item["adopted"]}, {"S2"})
        # Every real code is accounted for: published, pending or reported unresolved; none vanish.
        self.assertEqual(out["unresolved"], [dict(market="单门市场", code="K3", skus=["B"])])
        self.assertEqual(out["pending_fields"], [])

    def test_different_sku_different_question_is_a_counterexample(self):
        rows = self.positive() + [field_row("B", "K1", "Q1", "窄机身进小厨房", "窄机身", ["S3"])]
        out, _ = self.run_market(rows, [
            {"fields": [dict(name="跨款跨题", outcome="拼合", needs=["K3", "K2"])]},
            {"fields": []}])
        self.assertEqual(out["base_markets"][0]["fields"], [])
        pending = out["pending_fields"][0]["fields"]
        self.assertEqual([(f["name"], f["needs"]) for f in pending], [("跨款跨题", ["K3", "K2"])])
        self.assertNotIn("跨款跨题", {f["name"] for f in out["base_markets"][0]["fields"]})
        self.assertEqual(set(out["needs"]), {"K1", "K2", "K3"})

    def test_foreign_code_is_not_stripped_and_accepted(self):
        out, _ = self.run_market(self.positive(), [
            {"fields": [dict(name="夹带外码", outcome="混合", needs=["K1", "K2", "ZZ"])]},
            {"fields": []}])
        self.assertEqual(out["base_markets"][0]["fields"], [])
        pending = out["pending_fields"][0]["fields"]
        self.assertEqual([(f["needs"], f["reason"]) for f in pending],
                         [(["K1", "K2", "ZZ"], "包含基础市场外编码，须核对来源")])

    def test_unused_real_code_is_reported_not_lost(self):
        # K3 has real evidence but the model never proposes it.
        out, _ = self.run_market(self.positive(), [
            {"fields": [dict(name="只覆盖一题", outcome="单一", needs=["K1"])]}, {"fields": []}])
        self.assertEqual(out["unresolved"], [dict(market="单门市场", code="K2", skus=["A"]),
                                             dict(market="单门市场", code="K3", skus=["B"])])
        self.assertEqual([f["needs"] for f in out["base_markets"][0]["fields"]], [["K1"]])
        self.assertIn("K3", out["needs"])  # Source vocabulary includes the unresolved criterion.
