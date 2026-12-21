"""Offline, cross-segment and sparse-evidence tests for the field join."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from field_links import generate
from field_verify import verify


class FieldTests(TestCase):
    def setUp(self):
        scope = dict(project_id="p", category_code="TEST", version="v")
        members = {sku: dict(segment=segment, reason=None) for sku, segment in
                   (("a", "x"), ("b", "x"), ("c", "y"), ("d", "x"), ("e", "x"), ("f", "x"))}
        members["g"] = dict(segment=None, reason="no_recent_price")
        members["h"] = dict(segment=None, reason="missing_spec")
        drivers = dict(V=dict(name="休息时少受干扰", members=["a/R1", "a/R2", "b/R1", "c/R1", "g/R1", "h/R1"]),
                       W=dict(name="及时接收通知", members=["a/R1"]))
        questions = {k: dict(codes=["V"], direct={"S1": ["E1"]}, whole=[], status="candidate")
                     for k in drivers["V"]["members"]}
        questions["a/R1"].update(codes=["V", "W"], whole=["H1"])
        questions["d/R1"] = dict(codes=[], direct={}, whole=[], status="unverified")
        questions["d/R2"] = dict(codes=[], direct={}, whole=[], status="withdrawn")
        questions["d/R3"] = dict(codes=[], direct={"S1": ["E1"]}, whole=[], status="unmapped")
        self.data = dict(scope=scope, skus=sorted(set(members) - {"f"}),
                         markets=dict(scope=scope, members=members),
                         values=dict(scope=scope, questions=questions, drivers=drivers))

    def test_same_question_multiple_benefits_and_single_member_preserved(self):
        ask = Mock(side_effect=AssertionError("no model"))
        graph = generate(self.data, ask, 3)
        counts = verify(graph, self.data)
        self.assertEqual((counts["fields"], counts["multi"], counts["single_sku"]), (3, 1, 2))
        self.assertEqual(counts["linked_skus"], 3)
        self.assertEqual(len(graph["products"]["a"]["fields"]), 2)
        self.assertEqual(graph["questions"]["a/R1"]["whole"], ["H1"])
        by_pair = {(f["segment"], f["driver"]): f["members"] for f in graph["fields"].values()}
        self.assertEqual(by_pair, {("x", "V"): {"a": ["a/R1", "a/R2"], "b": ["b/R1"]},
                                   ("y", "V"): {"c": ["c/R1"]}, ("x", "W"): {"a": ["a/R1"]}})
        ask.assert_not_called()

    def test_pending_reasons_and_no_phantom_capability(self):
        graph = generate(self.data, None, 1)
        counts = verify(graph, self.data)
        for key in ("withdrawn", "unverified", "unmapped", "market_only"):
            self.assertEqual(counts[key], 1)
        for sku, reason in (("d", "no_eligible_value"), ("e", "no_questions"), ("f", "market_only"),
                            ("g", "no_segment"), ("h", "no_segment")):
            self.assertEqual(graph["products"][sku]["status"], reason)
            self.assertEqual(graph["products"][sku]["fields"], [])
        self.assertEqual(graph["products"]["h"]["market_gap"], "missing_spec")
        self.assertEqual(graph["questions"]["g/R1"]["drivers"], ["V"])
        self.assertEqual(graph["questions"]["g/R1"]["fields"], [])

    def test_stable_order_and_scope(self):
        initial = generate(self.data, None, 1)
        values = self.data["values"]
        for key in ("drivers", "questions"):
            values[key] = dict(reversed(list(values[key].items())))
        self.assertEqual(generate(self.data, None, 2), initial)
        self.data["markets"]["scope"] = dict(self.data["scope"], category_code="ANOTHER")
        with self.assertRaises(ValueError):
            generate(self.data, None, 1)
        with self.assertRaises(ValueError):
            verify(initial, self.data)

    def test_tampering_and_partial_upstream_omission(self):
        graph = generate(self.data, None, 1)
        code = graph["questions"]["b/R1"]["fields"][0]
        for path, value in (
            (("fields", code, "members", "b"), ["c/R1"]),
            (("fields", code, "amount"), "900"),
            (("fields", code, "single_sku"), True),
            (("questions", "a/R1", "direct"), {"S1": ["wrong"]}),
            (("products", "a", "fields"), []),
            (("fields",), {}),
        ):
            altered = deepcopy(graph)
            item = altered
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                verify(altered, self.data)
        self.data["values"]["drivers"]["V"]["members"].remove("c/R1")
        with self.assertRaises(ValueError):
            verify(generate(self.data, None, 1), self.data)
