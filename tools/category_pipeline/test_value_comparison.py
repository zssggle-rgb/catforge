"""Run the independent evidence checker with a synthetic non-appliance pair."""
from copy import deepcopy
from unittest import TestCase

from check_value_comparison import check_pair, compatible_units, quote_axes, check_sources


class ValueAuditTest(TestCase):
    def test_source_scope(self):
        profile = dict(identity=dict(sku="A"), source_sha256="f", parameters={},
                       standards={"A/R1": dict(question="响应快吗", codes=["speed"])},
                       demand={"A/R1": dict(need={}, response=dict(edges={"S1": dict(
                           role="直接回应", anchors=["E1.1"])}))},
                       sources={"E1": dict(kind="selling_point", evidence_id="raw", title="响应迅速")},
                       passages={"E1.1": dict(slot="E1", text="响应迅速", evidence_id="raw")},
                       reasons={"H1": dict(refs=["E1.1"], standards=["A/R1"])},
                       points={"S1": dict(name="速度", basis=["E1.1"], parameters=[])})
        approval = dict(identity=dict(sku="A"), source_sha256="f",
                        groups=dict(reasons=dict(view=dict(disagreements={}),
                                                 value=dict(whole={"H1": dict(points=["S1"])}))),
                        provenance=dict(pending={}, source_conflicts=[], unresolved={}, removed_support={}))
        link = dict(standard="A/R1", point="S1", label="速度", parameters=[], axes=["speed"],
                    concern="响应快吗", reasons=["H1"])
        source = dict(kind="claim", value="响应迅速", evidence_id="raw/E1.1", label="速度", links=[link])
        item = dict(sku="A", sources=[source])
        names = {"speed": "响应速度"}
        self.assertEqual(quote_axes(profile,"E1.1",names), {"speed"})
        check_sources(item, profile, approval, {}, names)
        approval["provenance"]["removed_support"] = {"H1":["S1"]}
        with self.assertRaises(ValueError):
            check_sources(item, profile, approval, {}, names)
        check_sources(dict(item, sources=[]), profile, approval, {}, names)

    def test_comparison(self):
        def row(sku, text, axis):
            link = dict(axes=[axis], point="P", label="启动响应", parameters=["width"])
            return dict(sku=sku, sources=[dict(value=text, kind="claim", evidence_id=sku, links=[link]),
                                          dict(kind="parameter", field="width", label="宽度", value="无", links=[])])
        products = [row("A","启动响应10ms","speed"), row("B","启动响应8ms","speed")]
        inputs = dict(products=products, axes={"speed":"响应速度"}, edition="e")
        group = dict(code="speed", name="响应速度", left=["V1"], right=["V3"], example=["V1","V3"])
        field = dict(field="width", left="V2", right="V4", linked=True)
        pair = dict(schema="value-comparison-v1", sku="A", peer="B", edition="e",
                    shared=[group], left=[], right=[], fields=[field], recheck=[])
        decision = dict(scope=dict(sku="A"),selected=dict(sku="B"),valueComparison=pair,quotes=[])
        report = "响应速度　启动响应10ms / 启动响应8ms。宽度　无 / 无"
        check_pair(inputs, decision, report)
        for change in (dict(shared=[]),dict(peer="X"),dict(fields=[]),dict(edition="stale"),
                       dict(shared=[dict(group,example=["V1","V4"])])):
            with self.assertRaises(ValueError):
                check_pair(inputs, dict(decision, valueComparison=dict(pair,**change)))
        with self.assertRaises(ValueError):
            check_pair(inputs, decision, report.replace("10ms","11ms"))
        varied = deepcopy(inputs)
        varied["products"][1]["sources"][0]["links"][0]["axes"] = ["ease"]
        separate = dict(pair, shared=[], left=[dict(point="P",label="启动响应",refs=["V1"])],
                        right=[dict(point="P",label="启动响应",refs=["V3"])],
                        recheck=[dict(left="P",right="P",labels=["启动响应","启动响应"])])
        check_pair(varied, dict(decision,valueComparison=separate))
        with self.assertRaises(ValueError):
            check_pair(varied, dict(decision,valueComparison=dict(separate,recheck=[])))
        self.assertFalse(compatible_units("响应10ms","续航8小时"))
        self.assertTrue(compatible_units("启动迅速","响应8ms"))
