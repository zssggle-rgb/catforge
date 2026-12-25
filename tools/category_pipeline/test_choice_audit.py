"""Synthetic inputs only. All model I/O is stubbed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import choice_audit as audit
from test_check_evidence_scope import example


def snapshot():
    docs, profiles, questions = {}, {}, {}
    for sku in ("a", "b", "c"):
        docs[sku] = example()
        docs[sku]["identity"]["sku"] = sku
        rid = sku + "/R1"
        questions[rid] = dict(source=dict(compare="条件"), codes=dict(standards=["q"]))
        profiles[sku] = dict(
            standards={rid: dict(compare="条件", refs=["E1.1"])},
            reasons={"H1": dict(role="核心" if sku != "b" else "重要", standards=[rid])},
            fields={"scene": dict(active=["H1"])},
            passages={"E1.1": dict(evidence_id="source", text="原文")})
    candidate = dict(relation=dict(rank=1), reasons={"H1": dict(routes=[], tier="prior")})
    strict = dict(relation=dict(rank=1), reasons={"H1": dict(routes=["strict"])})
    assets = dict(
        basis=dict(scope={}, profiles=profiles, topics={"scene": dict(name="场合")},
                   comparisons=dict(a=dict(b=candidate, c=dict(relation=dict(rank=2))), c=dict(a=strict))),
        peers=dict(scope={}, tracking=dict(main=dict(a=[dict(sku="b")], b=[], c=[dict(sku="a")]))),
        comparison=dict(scope={}, products={s: dict(parameters={}) for s in docs}),
        needs=dict(scope={}, questions=questions, catalogue=dict(standards={"q": dict(name="问题")})))
    return SimpleNamespace(scope={}, pin="pin", snapshot=dict(edition="digest"), originals=lambda: docs,
                           load=assets.__getitem__, plan=lambda _: dict(config=dict(market={})))


class QualificationTests(TestCase):
    def test_recover_only_eligible_pairs_and_keep_local_witness(self):
        src = snapshot()
        graph = audit.extract(src)
        self.assertEqual((graph["products"], graph["directions"], graph["original"]), (3, 2, 1))
        case, = graph["cases"]
        self.assertTrue(case["other"])
        self.assertEqual([s[0]["question"] for s in case["paths"]], ["a/R1", "b/R1"])
        self.assertEqual(audit.prepare(case, False), ["问题", ["原文"], ["原文"]])
        src.originals()["b"]["provenance"]["pending"]["S1"] = "pending"
        self.assertFalse(audit.extract(src)["cases"])

    def test_fail_closed_on_cross_link_and_changed_quote(self):
        for layer, key, value in (("peers", "scope", {"other": True}), ("peers", "tracking", {"main": {}})):
            src = snapshot()
            src.load(layer)[key] = value
            with self.assertRaises(ValueError):
                audit.extract(src)
        src = snapshot()
        src.load("basis")["profiles"]["a"]["passages"]["E1.1"]["text"] = "改写"
        with self.assertRaises(ValueError):
            audit.extract(src)

    def test_intersection_requires_active_topic_and_lead(self):
        for key in ("topic", "role", "anchor", "standard"):
            src = snapshot()
            a = src.load("basis")["profiles"]["a"]
            if key == "topic":
                a["fields"] = {}
            elif key == "role":
                a["reasons"]["H1"]["role"] = "重要"
            elif key == "anchor":
                a["standards"]["a/R1"]["refs"] = []
            else:
                src.load("needs")["questions"]["a/R1"]["codes"]["standards"] = ["other"]
            self.assertFalse(audit.extract(src)["cases"])

    def test_bad_rows_are_local_and_cannot_vote(self):
        batch = [["q", ["a"], ["b", "c"]]] * 2
        good = [2, "P", 1, 2, "限制"]
        for bad in ([], [[1, "D", 2, 1, "越界"]], [[1, "D", True, 1, "布尔"]],
                    [[1, "D", 1, 1, "重复"]] * 2, [[1, "X", 1, 1, "未知"]], [[1, "P"]]):
            invalid, valid = audit.parse(dict(items=bad + [good]), batch, True)
            self.assertIsNone(invalid)
            self.assertEqual(valid["refs"], [2, 1])
            self.assertEqual(audit.reconcile([invalid, valid]), ("U", "invalid"))
        self.assertEqual(list(audit.parse(None, batch, False)), [None, None])

    def test_disagreement_never_promotes_and_no_majority_override(self):
        for pair, outcome in [("DD", "D"), ("DP", "P"), ("PP", "P"), ("SD", "U"),
                              ("SS", "S"), ("UP", "U"), ("US", "U"), ("UU", "U")]:
            self.assertEqual(audit.reconcile([dict(vote=v) for v in pair])[0], outcome)

        def stub(stage, prompt, data):
            rows = []
            for i, name, l, r in data:
                a, b = (l, r) if stage == "forward" else (r, l)
                self.assertEqual((a, b), ([name + "1"], [name + "2"]))
                vote = "S" if stage == "reverse" and name == "y" else "D"
                rows.append([i, vote, 1, 1, name])
            return dict(items=rows[::-1])

        cases = [dict(question=q, paths=[[dict(text=q + "1")] * 2, [dict(text=q + "2")]]) for q in "xyz"]
        audit.judge(cases, stub, 2)
        self.assertEqual([v["label"] for v in cases], ["D", "U", "D"])
        self.assertEqual(cases[1]["control"]["vote"], "D")

    def test_isolated_receipt_replays_only_exact_pages(self):
        with TemporaryDirectory() as root, patch.object(audit, "Frozen", return_value=snapshot()):
            base = ["audit", "--source", "snap", "sha", "--model", "stub", "--out"]
            fresh, again = [Path(root) / d for d in ("fresh", "again")]
            response = dict(items=[[1, "P", 1, 1, "限于共同用途"]])
            with patch("sys.argv", base + [str(fresh)]), patch("model_api.deepseek", return_value=response) as ask:
                audit.main()
                self.assertEqual(ask.call_count, 3)
            calls = fresh / "calls"
            with patch("sys.argv", base + [str(again), "--replay", str(calls)]), patch.object(audit, "bounded") as ask:
                audit.main()
                ask.assert_not_called()
            result = audit.read(again / "output.json")
            self.assertFalse(result["publishable"])
            self.assertEqual(audit.read(fresh / "output.json")["graphs"], result["graphs"])
            with self.assertRaises((FileNotFoundError, ValueError)):
                audit.replay(calls, "other")("swap", "changed", [])
