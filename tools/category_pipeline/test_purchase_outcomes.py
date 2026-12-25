from copy import deepcopy
from unittest import TestCase

from check_purchase_outcomes import verify
from purchase_outcomes import link
from complete_purchase_reviews import complete


def fixture():
    p = dict(passages={"r": {"text": "claim", "evidence_id": "e"}},
             reasons={"h": {"text": "benefit", "refs": ["r"]}})
    b = dict(comparisons={"a": {"b": {"relation": {"rank": 3}}}}, profiles={"a": p, "b": p})
    quote = dict(ref="r", source="e", text="claim", heading="slot", context="claim")
    g = dict(key=["a", "h", "b", "h"], reasons=["benefit", "benefit"], rank=3, questions=["question"],
             quotes=[[quote], [quote]], focus=False)
    limits = dict(spec=None, position=None, denied={})
    o = dict(gaps=[g], shared=[dict(g, key=["a", "axis", "b"])], limits={"a": limits, "b": limits})

    def ask(stage, _, data):
        return {"items": [[i, "P" if stage.endswith("reverse") else "D", "result"] for i, *_ in data]}

    return o, complete(o, ask, ask, 2), b


class TestComparisonLayer(TestCase):
    def test_two_different_uses(self):
        observed, votes, basis = fixture()
        linked = link(observed, votes)
        self.assertEqual(verify(linked, observed, votes, basis), {"example_P": 1, "reason_P": 1})
        self.assertNotIn("result", str(linked))
        self.assertNotIn("b", linked)

    def test_fails_closed(self):
        observed, votes, basis = fixture()
        before = link(observed, votes)
        for key, value in (("match", "D"), ("right", []), ("left", ["another/r"]), ("questions", ["x"])):
            bad = deepcopy(before)
            bad["a"]["b"][0][key] = value
            with self.assertRaises(ValueError):
                verify(bad, observed, votes, basis)
        for bad in (votes[:-1], votes + votes):
            with self.assertRaises(ValueError):
                link(observed, bad)
        votes[0]["votes"][0] = None
        with self.assertRaises(ValueError):
            verify(before, observed, votes, basis)
