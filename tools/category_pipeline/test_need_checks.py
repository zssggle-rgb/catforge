"""Synthetic candidate readback. Do not derive expected results from the generator."""
from copy import deepcopy
from unittest import TestCase

from need_checks import verify
from run import fingerprint


class NeedCheckTests(TestCase):
    def setUp(self):
        self.scope = dict(project_id="p", category_code="test", version="v", fact_snapshot="one")
        self.cc = dict(scope=self.scope, slots={})
        self.docs = []
        catalogue = dict(audiences={}, tasks={}, scenes={}, concerns={}, standards={})
        self.graph = dict(schema="category-needs-v1", scope=self.scope, confidence="候选",
                          review_status="candidate", products={}, questions={}, catalogue=catalogue)
        first = ["a/R1", "b/R1"]
        both = sorted(first + ["a/R2", "b/R2"])

        def node(dim, name, members, questions, skus):
            code = "ND-" + fingerprint(["p", "test", dim, name])[:20]
            catalogue[dim][code] = dict(name=name, members=members.copy(), questions=questions.copy(),
                                        skus=skus, brands=[k.upper() for k in skus])
            return code

        audience = node("audiences", "多人共用", ["a/E3", "b/E3"], ["a/R1"], ["a", "b"])
        self.special = node("audiences", "轮班人群", ["a/E3"], [], ["a"])
        task = node("tasks", "接收通知", both, both, ["a", "b"])
        scene = node("scenes", "休息时", first, first, ["a", "b"])
        concern = node("concerns", "干扰", first, first, ["a", "b"])
        standard = node("standards", "可关闭声音", first, first, ["a", "b"])
        for sku in ("a", "b"):
            identity = dict(self.scope, sku=sku, brand=sku.upper(), model=sku)
            group = dict(kind="audience_text", description="多人共用", evidence_id=sku + "-3")
            if sku == "a":
                group["description"] += "、轮班人群"
            slots = dict(E3=group, E4=dict(kind="selling_point", evidence_id=sku + "-4"))
            passages = {"E3.1": ["E3", group["description"]], "E4.1": ["E4", "可静音提示"],
                        "E4.2": ["E4", "状态显示"]}
            directions = dict(R1=dict(question="会打扰休息吗", refs=["E4.1"], compare="可关闭声音",
                                      task="接收通知", concern="干扰", scene="休息时", audience=["E3.1"]),
                              R2=dict(question="能看清吗", refs=["E4.1"], compare="提示清晰度",
                                      task="接收通知", concern="可见性", scene="", audience=[]))
            edge = dict(role="直接回应", anchors=["E4.1"])
            rows = dict(R1=dict(state="有厂家依据", standard="可关闭声音", context="休息时", edges={"S1": edge}),
                        R2=dict(state="未核实", standard="提示清晰度", context="", edges={}))
            reasons = dict(drivers={"R1": {"anchors": ["E4.1"]}}, whole={"H1": {"standards": ["R1"]}})
            groups = dict(facts=dict(value=dict(source_slots=slots)),
                          product=dict(value=dict(points={"S1": {"basis": ["E4.1"]}})),
                          demand=dict(value=dict(directions=directions)), links=dict(value=dict(rows=rows)),
                          reasons=dict(value=reasons))
            self.docs.append(dict(identity=identity, source_sha256=sku, groups=groups, passages=passages))
            self.cc["slots"][sku + "/E4"] = dict(evidence_id=sku + "-4",
                                                 decision=dict(claims=[dict(ref=i) for i in ("1", "2", "1")]))
            codes = sorted([audience, self.special]) if sku == "a" else [audience]
            self.graph["products"][sku] = dict(identity=identity, source_sha256=sku,
                                               benefits={"S1": dict(source={"basis": ["E4.1"]},
                                                                    questions=[sku + "/R1"])},
                                               audiences=dict(E3=dict(source=group, codes=codes, quotes={
                                                   c: "多人共用" if c == audience else "轮班人群" for c in codes})))
            for r, q in directions.items():
                labels = dict(audiences=[], tasks=[task], scenes=[], concerns=[], standards=[])
                if r == "R1":
                    labels.update(audiences=[audience] if sku == "a" else [], scenes=[scene],
                                  concerns=[concern], standards=[standard])
                self.graph["questions"][sku + "/" + r] = dict(
                    source=q, links=rows[r], claims={sku + "/E4": [0, 2]}, codes=labels,
                    whole=["H1"] if r == "R1" else [], driver=reasons["drivers"].get(r))
        self.graph = deepcopy(self.graph)
        self.audit = dict(products=["a", "b"], reviewed=both, decisions=[
            dict(key="a/R2", dim="tasks", action="add", before=[], after=[task]),
            dict(key="b/R1", dim="audiences", action="hold", before=[audience], after=[]),
        ])

    def check(self, graph=None, audit=None):
        return verify(graph or self.graph, audit or self.audit, self.docs, self.cc, self.scope)

    def test_partial_multi_and_same_passage_without_response(self):
        counts = self.check()
        self.assertEqual((counts["questions"], counts["direct"], counts["unpaired"], counts["claim_refs"]),
                         (4, 2, 2, 8))
        self.assertEqual((counts["audiences"], counts["drivers"], counts["decisions"]), (2, 2, 2))
        self.docs.reverse()
        self.assertEqual(self.check(), counts)

    def test_evidence_and_response_cannot_be_rewritten(self):
        graph = deepcopy(self.graph)
        graph["products"]["b"]["benefits"]["S1"]["questions"].append("b/R2")
        with self.assertRaisesRegex(ValueError, "产品利益"):
            self.check(graph)
        first = self.graph["questions"]["a/R1"]
        for change in (dict(claims={"a/E4": [0, 1, 2]}), dict(claims={"b/E4": [0, 2]}),
                       dict(claims={"a/E4": [False, 2]}), dict(links=first["links"]),
                       dict(driver=first["driver"]), dict(whole=["H1"]), dict(source=first["source"])):
            graph = deepcopy(self.graph)
            graph["questions"]["a/R2"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(graph)
        self.cc["slots"]["a/E4"]["evidence_id"] = "b-4"
        with self.assertRaises(ValueError):
            self.check()

    def test_forbid_inferred_audience_and_missing_scene_even_with_matching_reverse_links(self):
        for key, dim in (("a/R2", "audiences"), ("b/R1", "audiences"), ("a/R2", "scenes")):
            graph = deepcopy(self.graph)
            code = self.special if dim == "audiences" else next(iter(graph["catalogue"][dim]))
            graph["questions"][key]["codes"][dim] = [code]
            node = graph["catalogue"][dim][code]
            node["questions"] = sorted(node["questions"] + [key])
            if dim == "scenes":
                node["members"] = node["questions"]
            with self.subTest(dim=dim, key=key), self.assertRaisesRegex(ValueError, "客群|场景"):
                self.check(graph)

    def test_no_duplicate_members_or_mislabeled_coverage(self):
        for field in ("members", "questions", "brands", "skus", "name"):
            graph = deepcopy(self.graph)
            node = next(iter(graph["catalogue"]["tasks"].values()))
            node[field] += node[field][:1]
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(graph)
        self.graph["questions"]["b/R2"]["codes"]["tasks"] *= 2
        with self.assertRaises(ValueError):
            self.check()

    def test_scope_and_review(self):
        for change in (dict(action="hold"), dict(action="remove"), dict(action="create"),
                       dict(key="a/E3"), dict(after=[])):
            audit = deepcopy(self.audit)
            audit["decisions"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(audit=audit)
        for change in (dict(reviewed=[]), dict(products=["a"]), dict(decisions=self.audit["decisions"] * 2)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(audit=dict(self.audit, **change))
        for change in (dict(scope={}), dict(review_status="approved"), dict(confidence=" ")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(dict(self.graph, **change))
        self.docs.append(self.docs[0])
        with self.assertRaises(ValueError):
            self.check()
