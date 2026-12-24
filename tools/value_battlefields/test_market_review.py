import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path

import test_battlefields as legacy
from audiences import evidence
from battlefields import digest, run, validate
from demand_review import ROLES, review_markets, semantic_key


def rules():
    cfg = dict(legacy.RULE)
    cfg.pop("themes")
    cfg.update(
        battlefield_limit=21,
        conditional_point="选配",
        needs={"fresh": dict(codes=["FRESH"], criterion="失水", point="保湿")},
        base_markets=[
            dict(
                name="双门冰箱",
                specs=[["双门", "大容量"]],
                fields=[dict(code="A", name="蔬菜保鲜", outcome="减少蔬菜失水", needs=["fresh"])],
            )
        ],
    )
    return cfg


def inspect(docs, cfg, extra_specs=None):
    attrs = {s: dict(door="双门", litres="大容量") for s in docs}
    attrs.update(extra_specs or {})
    links = {}
    for s, d in docs.items():
        for q in d["购买决策因素画像"]["购买问题"]:
            for i, c in enumerate(q["选择标准"], 1):
                links[s, q["编号"], c["关注点"], i] = [
                    dict(编码="FRESH", 本次采用卖点=json.dumps(c["直接回应"]))
                ]
    return review_markets(docs, attrs, {}, dict.fromkeys(docs, "单品牌"), links, cfg, {}, evidence)


class MarketReviewTest(unittest.TestCase):
    def setUp(self):
        self.cfg = rules()
        self.doc = legacy.sku_doc("one", "甲")

    def test_three_roles_without_price_or_peer_and_unknown_market(self):
        docs = {s: legacy.sku_doc(s, "同品牌") for s in ("A", "B", "C", "D")}
        for s, role in zip(docs, ROLES):
            docs[s]["购买决策因素画像"]["购买问题"][0]["本款角色"] = role
        tabs = inspect(docs, self.cfg, {"D": {"door": "未知", "litres": "大容量"}})
        self.assertEqual([r["最强角色"] for r in tabs["逐款归属"]], [*ROLES, "未归属"])
        self.assertEqual(tabs["逐款归属"][-1]["状态"], "规格待核")
        self.assertEqual(tabs["逐对可比"], [])
        self.assertEqual(tabs["品类价值战场"][0]["成员SKU数"], 3)

    def test_multi_reason_same_question_and_priority_within_question(self):
        fields = self.cfg["base_markets"][0]["fields"]
        self.cfg["needs"]["second"] = dict(codes=["FRESH"], criterion="口感", point="保湿")
        fields.extend(
            [
                dict(code="B", name="口感", outcome="留住口感", needs=["second"]),
                dict(
                    code="C",
                    name="两者兼顾",
                    outcome="同时满足",
                    needs=["fresh", "second"],
                    prefer_over=["A"],
                ),
            ]
        )
        q = self.doc["购买决策因素画像"]["购买问题"][0]
        q2 = copy.deepcopy(q)
        q2.update(编号="Q2", 本款角色=ROLES[1])
        self.doc["购买决策因素画像"]["购买问题"].append(q2)
        q["选择标准"].append(dict(关注点="C2", 选择标准="保留清脆口感", 直接回应=["S1"]))
        tabs = inspect({"one": self.doc}, self.cfg)
        self.assertEqual([r["战场编码"] for r in tabs["逐题去向"]], ["B | C", "A"])
        self.assertEqual(tabs["逐款归属"][0]["战场数"], 3)
        self.assertEqual(len(tabs["跨场交集"]), 3)
        self.assertEqual(len(tabs["逐条购买依据"]), 3)

    def test_conditions_gaps_and_subject_market_isolation(self):
        self.doc["items"][0]["statement"] = "这个抽屉为选配"
        q = self.doc["购买决策因素画像"]["购买问题"][0]
        q["选择标准"].append(dict(关注点="C2", 选择标准="失水", 直接回应=[], 比较前提=["S1"]))
        self.doc["购买决策因素画像"]["购买问题"].append(dict(q, 编号="Q2", 选择标准=[]))
        other = copy.deepcopy(self.cfg["base_markets"][0])
        other.update(name="四门冰箱", specs=[["四门", "大容量"]])
        other["fields"][0]["code"] = "B"
        self.cfg["base_markets"].append(other)
        tabs = inspect({"one": self.doc}, self.cfg)
        self.assertEqual(tabs["战场成员"], [])
        self.assertEqual(tabs["逐条购买依据"][0]["条件归属"], "A")
        self.assertEqual(tabs["逐条购买依据"][1]["去向"], "缺直接卖点")
        self.assertEqual(tabs["逐题去向"][1]["去向"], "缺选择标准")
        self.assertEqual([r["成员SKU数"] for r in tabs["品类价值战场"]], [0, 0])

    def test_alternative_needs_admit_only_the_individually_evidenced_paths(self):
        field = self.cfg["base_markets"][0]["fields"][0]
        self.cfg["needs"]["second"] = dict(codes=["FRESH"], criterion="口感", point="保湿")
        field["needs"].append("second")
        self.assertEqual(inspect({"one": self.doc}, self.cfg)["战场成员"], [])
        original_key = semantic_key(self.cfg["base_markets"][0], field, self.cfg)
        field["needs_match"] = "any"
        tabs = inspect({"one": self.doc}, self.cfg)
        self.assertEqual(tabs["战场成员"][0]["直接依据"], "Q1/C1/S1")
        self.assertNotEqual(original_key, semantic_key(self.cfg["base_markets"][0], field, self.cfg))

    def test_config_limits_and_market_ambiguity(self):
        market = self.cfg["base_markets"][0]
        market["fields"] = [dict(market["fields"][0], code=str(i), name=f"名称{i}") for i in range(21)]
        validate(self.cfg)
        with self.assertRaisesRegex(ValueError, "数量"):
            validate(dict(self.cfg, battlefield_limit=20))
        with self.assertRaisesRegex(ValueError, "重叠"):
            validate(dict(self.cfg, base_markets=[market, dict(market, name="其他")]))
        market["fields"][0]["prefer_over"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "优先关系"):
            validate(self.cfg)

    def test_entrypoint_review_replay_and_stale_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            legacy.MarketsTest().fixture(root)
            market = self.cfg["base_markets"][0]
            fld = market["fields"][0]
            (root / "rules.json").write_bytes(legacy.encoded(self.cfg))
            binding = json.loads((root / "bind.json").read_bytes())
            scope = json.loads((root / "c/核对.json").read_bytes())
            scope.pop("files")
            row = dict(
                sku="A",
                field="A",
                question="Q1",
                position=1,
                criterion="C1",
                point="S1",
                decision="不归属",
                reason="该条件不适用",
                evidence_id="EA",
            )
            pack = dict(scope=scope, definitions={"A": semantic_key(market, fld, self.cfg)}, paths=[row])

            def run_review():
                raw = legacy.encoded(pack)
                (root / "reviews.json").write_bytes(raw)
                binding.update(reviewed_paths="reviews.json", reviewed_paths_sha256=digest(raw))
                (root / "bind.json").write_bytes(legacy.encoded(binding))
                return run(root / "conf.json", root / "bind.json")

            audit = run_review()
            self.assertEqual((audit["covered"], audit["uncovered"], audit["questions"]), (2, 1, 3))
            self.assertEqual(audit, run_review())
            with (root / "out/v1/战场成员.csv").open(encoding="utf-8-sig") as f:
                self.assertEqual([r["SKU"] for r in csv.DictReader(f)], ["B", "C"])
            fld["name"] = "新显示名"
            self.assertEqual(semantic_key(market, fld, self.cfg), pack["definitions"]["A"])
            row["evidence_id"] = "其他型号证据"
            with self.assertRaisesRegex(ValueError, "引文"):
                run_review()
            row.update(evidence_id="EA", point="S2")
            with self.assertRaisesRegex(ValueError, "失效"):
                run_review()
            fld["outcome"] = "不同需求"
            (root / "rules.json").write_bytes(legacy.encoded(self.cfg))
            with self.assertRaisesRegex(ValueError, "定义变化"):
                run_review()
