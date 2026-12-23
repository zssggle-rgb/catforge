"""Business acceptance over the original input, independently of model prose."""
from copy import deepcopy
from unittest import TestCase

from check_operating_decisions import Auditor, check_business_language, number
from check_value_comparison import check_review_evidence


class BusinessReviewTest(TestCase):
    def setUp(self):
        self.inputs = dict(products=[dict(sources=[
            dict(value="便携启动"), dict(label="接口", value="通用"),
            dict(evidence_id="doc", value="无需联网")]),
            dict(sources=[dict(value="快速启动"), dict(label="接口", value="通用")])])
        pair = dict(shared=[dict(example=["V1", "V4"], name="易用")],
                    fields=[dict(left="V2", right="V5")],
                    left=[dict(label="离线", refs=["V3"])], right=[])
        rows = [dict(id="C1", refs=["V1","V4"], text="易用（便携启动 / 快速启动）"),
                dict(id="A1", refs=["V3"], text="离线（无需联网）")]
        self.report = "。".join(r["text"] for r in rows)+"。接口（通用 / 通用）"
        self.result = dict(scope=dict(sku="own"), valueComparison=pair, selected={"sku":"peer"},
                           limits=[dict(sku="peer", id="F2")],
                           diagnosis=dict(support="F2", basis=["C1"]),
                           challenge=dict(test="S1"),
                           objectionSource=dict(ref="F2", id="S1", refs=["V2","V5"],
                                                text="接口（通用 / 通用）"),
                           final=dict(basis=["C1","A1"], quotes=["V1","V4"]),
                           reasoning=dict(evidence=rows, text=self.report))

    def test_validate_both_stages_and_objection(self):
        check_review_evidence(self.inputs, self.result, self.report)
        for k, patch in [("final", {"quotes":["V4","V1"]}), ("final", {"basis":["A1"]}),
                         ("diagnosis", {"basis":[]}), ("challenge", {"test":"D1"}),
                         ("reasoning", {"text":"错误内容"}), ("objectionSource", {"ref":"F1"}),
                         ("objectionSource", {"refs":["V2","V4"]})]:
            case = deepcopy(self.result)
            case[k].update(patch)
            with self.assertRaises(ValueError):
                check_review_evidence(self.inputs, case, self.report)

    def test_sales_pressure_and_comparison_material_are_independent(self):
        audit = Auditor.__new__(Auditor)
        audit.weeks = list(range(8))
        audit.rows = {(s, "web"): {w: (number(n), number(1)) for w, n in enumerate(values)}
                      for s, values in {"a": [10]*8, "c": [10]*4+[30]*4, "d": [0]*8}.items()}
        other = dict(sku="c", role="peer")
        stress = dict(rows=[dict(channel="web", pairs=[dict(sku="b", role="peer"), other,
                                                        dict(sku="d", role="sibling")])])
        selected = dict(channel="web", sku="b", shift=[-8, -5], delta=-8)
        decision = dict(scope=dict(sku="a", goal="销量"), selected=selected)

        def flags():
            return audit.review_pressure(decision, stress)

        self.assertEqual(flags(), [dict(kind="stronger_pair", channel="web", selected="b",
                                        other="c", shift=[-25, -25], delta=-40)])
        other["role"] = "sibling"
        self.assertFalse(flags())
        other["role"] = "peer"
        for patch in (dict(delta=-41), dict(shift=[-25, -1]), dict(sku="a"), dict(sku="missing")):
            decision["selected"] = {**selected, **patch}
            self.assertFalse(flags())
        decision["selected"] = selected
        decision["scope"]["goal"] = "销额"
        self.assertFalse(flags())
        for s in ("a", "c"):
            for w in range(1, 4):
                audit.rows[s, "web"][w] = (number(0), number(0))
        self.assertFalse(flags())

    def test_no_comparison(self):
        self.result.update(valueComparison=None, objectionSource=None, reasoning=None,
                           final=dict(basis=[], quotes=[]), challenge=dict(test=None))
        self.result["diagnosis"]["basis"] = []
        self.result["limits"][0]["sku"] = self.result["selected"]["sku"] = "own"
        check_review_evidence(self.inputs, self.result, "")

    def test_misinterpretation_despite_matching_citations(self):
        self.result["challenge"]["reason"] = "共同登记不能证明本款具有独有优势"
        check_business_language(self.result)
        for stage in ("diagnosis", "challenge", "final"):
            for sentence in ("对照品不支持这一功能", "本款独有连接能力", "仅凭宣传足以支撑价差"):
                case = deepcopy(self.result)
                case[stage]["reason"] = sentence
                with self.assertRaises(ValueError):
                    check_business_language(case)
        self.result["final"]["ifYes"] = "若剔除末周后仍走弱，继续等待"
        with self.assertRaises(ValueError):
            check_business_language(self.result)
