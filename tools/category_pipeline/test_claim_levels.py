from copy import deepcopy
import unittest
from unittest.mock import Mock

from claim_levels import meaning, select_plan, validate_plan


def detail(code,name):
    return dict(code=code,name=name,definition=name+"的作用",boundary=name+"的边界")


def group(name,children):
    return dict(name=name,question="是否需要"+name+"？",definition=name+"的利益",boundary="以原文条件为准",children=children)


class ClaimLevelTests(unittest.TestCase):
    def setUp(self):
        self.details = [detail("a","独立分区"),detail("b","母婴专筒"),detail("c","预约"),detail("d","添衣"),detail("x","小众功能")]
        self.quotes = {d["code"]:[{"SKU":"S1","证据原句":d["name"]},{"SKU":"S2","证据原句":d["name"]}] for d in self.details}
        self.plan = dict(primary=[group("分开洗",["a","b"]),group("预约洗衣",["c"]),group("中途添衣",["d"])],
                         features=[dict(child="x",kind="sku",reason="特殊环境")])

    def test_new_category_no_template_needs_review_and_complete_partition(self):
        model = Mock(side_effect=[{},self.plan])
        self.assertEqual(select_plan(self.details,self.quotes,{"max_primary":3},model),self.plan)
        self.assertEqual(model.call_count,2)
        with self.assertRaisesRegex(ValueError,"上限"):
            validate_plan(self.plan,self.quotes,2)
        for modified in (["a"],["a","b","d"],["a","q"]):
            broken = deepcopy(self.plan)
            broken["primary"][0]["children"] = modified
            with self.assertRaisesRegex(ValueError,"唯一去向"):
                validate_plan(broken,self.quotes,3)
        broken=deepcopy(self.plan)
        broken["primary"][1]["question"]=broken["primary"][2]["question"]
        with self.assertRaisesRegex(ValueError,"购买问题重复"):
            validate_plan(broken,self.quotes,3)

    def test_scope_and_semantics_survive_local_code_change(self):
        plan = deepcopy(self.plan)
        original = {d["code"]:{"meaning_sha256":meaning(d)} for d in self.details}
        for row in plan["primary"]:
            row["children"]=[original[c] for c in row["children"]]
        plan["features"][0]["child"]=original["x"]
        details = [dict(d,code=d["code"]+"1") for d in self.details]
        quotes = {c+"1":v for c,v in self.quotes.items() if c!="x"}
        model = Mock(side_effect=AssertionError("相同语义应复用"))
        result = select_plan(details,quotes,{"reference":plan},model)
        self.assertEqual([r["children"] for r in result["primary"]],[["a1","b1"],["c1"],["d1"]])
        self.assertEqual(result["features"],[])
        details[1]["definition"]="意义已变"
        model = Mock(return_value={"matches":[dict(child="b1",target="pending",reason="新定义需核对")]})
        result = select_plan(details,quotes,{"reference":plan},model)
        self.assertEqual(result["features"][0]["kind"],"pending")
        model.return_value={"matches":[dict(child="b1",target="分开洗",quote="未出现在资料中",reason="相似")] }
        with self.assertRaisesRegex(ValueError,"引文"):
            select_plan(details,quotes,{"reference":plan},model)

    def test_zero_source_and_unassigned_detail_not_promoted(self):
        model=Mock(side_effect=[self.plan,self.plan,self.plan])
        with self.assertRaisesRegex(ValueError,"唯一去向"):
            select_plan(self.details,{k:v for k,v in self.quotes.items() if k!="a"},{},model)

    def test_single_model_benefit_keeps_its_evidence_as_a_sku_feature(self):
        quotes = {**self.quotes, "d": [{"SKU": "S1", "证据原句": "中途添衣"}]}
        result = select_plan(self.details, quotes, {}, Mock(side_effect=[self.plan, self.plan]))
        self.assertEqual([group["children"] for group in result["primary"]], [["a", "b"], ["c"]])
        self.assertIn(dict(child="d", kind="sku", reason="本批引文只支撑一款型号，保留为 SKU 特征。"),
                      result["features"])

    def test_over_limit_requires_explicit_disposition_and_recounts(self):
        move=dict(name="中途添衣",target="sku",reason="本次只在特定型号场景下采用")
        model=Mock(side_effect=[self.plan,self.plan,{"moves":[move]}])
        result=select_plan(self.details,self.quotes,{"max_primary":2},model)
        self.assertEqual(len(result["primary"]),2)
        self.assertEqual({r["child"] for r in result["features"]},{"d","x"})
        with self.assertRaisesRegex(ValueError,"上限"):
            select_plan(self.details,self.quotes,{"max_primary":2},Mock(side_effect=[self.plan,self.plan,{"moves":[]}]))
