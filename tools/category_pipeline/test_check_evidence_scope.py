import unittest

from check_evidence_scope import Expected, expected


def example():
    title = {"kind": "selling_point", "title": "厂家原文", "evidence_id": "source"}
    point = dict(lead=[], technology=[], function=[], performance=[], parameters=[], basis=["E1.1"])
    reason = dict(points=["S1"], sources=["E1.1"], standards=["R1"], role="核心")
    edge = dict(role="直接回应", anchors=["E1.1"])
    return dict(identity=dict(sku="sku"), source_sha256="hash", passages={"E1.1": ["E1", "原文"]},
                provenance=dict(pending={}, source_conflicts=[], unresolved={}, removed_support={}),
                groups=dict(facts=dict(value=dict(source_slots={"E1": title}, parameters={})),
                            product=dict(value=dict(points={"S1": point})),
                            demand=dict(value=dict(directions={"R1": dict(refs=["E1.1"], question="问题")})),
                            links=dict(value=dict(rows={"R1": dict(edges={"S1": edge})}, held={})),
                            reasons=dict(value=dict(whole={"H1": reason}), view=dict(disagreements={}))))


class Oracle(unittest.TestCase):
    def test_background_does_not_invalidate_independent_quote(self):
        doc = example()
        doc["passages"]["E2.1"] = ["E2", "背景"]
        facts = doc["groups"]["facts"]["value"]
        facts["source_slots"]["E2"] = dict(kind="positioning", title="背景", evidence_id="extra")
        facts["parameters"]["P.a"] = {}
        doc["provenance"]["source_conflicts"] = [["E2.1", "P.a"]]
        doc["groups"]["product"]["value"]["points"]["S1"]["lead"] = ["E2.1"]
        q = doc["groups"]["demand"]["value"]["directions"]["R1"]
        q["refs"].append("E2.1")
        self.assertEqual(expected(doc).reasons, {"H1"})
        self.assertFalse(expected(doc).priority)
        q["refs"].remove("E1.1")
        self.assertFalse(expected(doc).paths)

    def test_counterexamples(self):
        doc = example()
        want = expected(doc)
        key = ("H1", "R1", "S1", "E1.1")
        proofs = {"H1": ("E1.1", "source", "原文")}
        paths = {key: ("source", "原文")}
        self.assertFalse(any(want.differences(paths, proofs).values()))
        self.assertTrue(want.differences({}, proofs)["missing"])
        self.assertTrue(want.differences(paths, {})["no_proof"])
        self.assertTrue(want.differences({key: ("source", "串句")}, proofs)["misquoted"])
        self.assertTrue(want.differences(paths, {"H1": ("E1.2", "source", "原文")})["wrong_proof"])
        doc["groups"]["reasons"]["view"]["disagreements"]["H1"] = True
        self.assertTrue(expected(doc).differences(paths, proofs)["unsafe"])
        self.assertEqual(expected(doc).reasons, {"H1"})
        doc["groups"]["links"]["value"]["held"]["R1/S1"] = []
        self.assertTrue(expected(doc).differences(paths, {})["excess"])

    def test_uncertain_scope_and_lead(self):
        doc = example()
        row = dict(level="lead", evidence=[dict(reason="H1", recovered=False)])
        self.assertTrue(expected(doc).check_field(row))
        row["evidence"][0]["recovered"] = True
        self.assertFalse(expected(doc).check_field(row))
        doc["provenance"]["unresolved"]["unknown"] = {}
        self.assertTrue(expected(doc).quarantine)
        self.assertFalse(expected(doc).paths)
