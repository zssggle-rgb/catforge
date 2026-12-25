"""Synthetic, offline tests. No answers from any business acceptance set."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from audit_purchase_pairs import covered, discover, example, extract, gaps, index
from review_purchase_pairs import findings, main, prepare, review
from run import digest, write_state


def product(sku):
    rid = sku + "/Q"
    profile = dict(source_sha256=sku, reasons={"H": dict(role="核心", text="理由", standards=[rid])},
                   standards={rid: dict(compare="用途", refs=["r"], codes=["v"])},
                   passages={"r": dict(slot="e", evidence_id=sku, text="结果")},
                   sources={"e": dict(title="标题", description="条件和结果", evidence_id=sku)},
                   conflicts=[])
    proof = SimpleNamespace(sku=sku, source=sku, intact_reasons={"H"}, priority={"H"},
                            paths={("H", "Q", "S", "r"): (sku, "结果")})
    return profile, proof


def reason():
    return dict(routes=[], benefits=[], prior=[], inherited=None)


def fixture():
    needs = dict(scope={}, questions={s + "/Q": dict(source=dict(compare="用途"), codes=dict(standards=["n"]))
                                     for s in "ab"}, catalogue=dict(standards={"n": {"name": "共同问题"}}))
    pair = dict(relation=dict(rank=1), reasons={"H": reason(), "other": dict(reason(), routes=["v"])},
                readings={"H": dict(basis="claim", claims={"p": ["r"]}, review=[]),
                          "other": dict(review=["r"])})
    return needs, pair


class DiscoveryTests(TestCase):
    def test_local_path_and_slot(self):
        p, proof = product("a")
        needs, pair = fixture()
        idx = index("a", p, needs, proof)

        def candidates(trial=None):
            return list(gaps(pair, idx, idx, {"H"}, p, {"H": trial or {}}))

        self.assertEqual(len(candidates()), 1)
        self.assertFalse(candidates()[0][3])
        self.assertTrue(candidates({"echoes": [["r", "r", "hit"]]})[0][3])
        pair["reasons"]["other"]["inherited"] = "撤回"
        self.assertFalse(candidates())
        pair["reasons"]["other"]["inherited"] = None
        pair["readings"]["H"]["review"] = ["r"]
        self.assertFalse(candidates())
        pair["readings"]["H"]["review"] = []
        pair["reasons"]["H"]["inherited"] = "待核"
        self.assertFalse(candidates())
        pair["choices"] = {"k": dict(label="P", left=[dict(reason="other")])}
        self.assertFalse(covered(pair, "H"))
        pair["choices"]["k"]["left"].append(dict(reason="H"))
        self.assertTrue(covered(pair, "H"))

    def test_reference_integrity(self):
        p, proof = product("a")
        needs, _ = fixture()
        with self.assertRaises(ValueError):
            index("b", p, needs, proof)
        with self.assertRaises(ValueError):
            example(p, "b/r", "v", needs)
        proof.intact_reasons.clear()
        self.assertFalse(index("a", p, needs, proof))
        proof.intact_reasons.add("H")
        p["passages"]["r"]["text"] = "串文"
        with self.assertRaises(ValueError):
            index("a", p, needs, proof)
        with self.assertRaises(ValueError):
            example(p, "a/r", "v", needs)

    @patch("audit_purchase_pairs.observe")
    @patch("audit_purchase_pairs.expected", side_effect=lambda doc, _: doc)
    def test_pinned_graph(self, oracle, observer):
        needs, pair = fixture()
        frozen = SimpleNamespace(pin="x", scope={}, originals=lambda: {s: product(s)[1] for s in "ab"},
                                 load=lambda key: needs)
        basis = dict(profiles={s: product(s)[0] for s in "ab"}, comparisons={"a": {"b": pair}, "b": {}},
                     catalogue={"v": "共同主题"})
        peers = {"tracking": {"main": {"a": [{"sku": "b"}], "b": []}}}
        comparison = dict(products={"a": dict(reasons={"H": dict(trials={"b": {}})}), "b": {}})
        observed = dict(reasons={"a": ["H"], "b": ["H"]}, results=[
            dict(s="a", t="b", hints=[], shared=[dict(code="v", refs=["a/r", "b/r"])])])
        observer.return_value = observed, {}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            marks = {}
            for k, graph in (("basis", basis), ("peers", peers), ("comparisons", comparison)):
                path = root / (k + ".json")
                write_state(path, dict(graph, scope={}))
                marks[k] = digest(path)
            base, receipt = root / "input", root / "receipt"
            common = dict(source="x", scope={}, publishable=False, files=marks)
            write_state(base, common)
            write_state(receipt, dict(common, reconstructed=digest(base)))
            args = (frozen, (base, digest(base)), (receipt, digest(receipt)))
            report = extract(*args)
            self.assertTrue(report["gaps"][0]["visible"])
            self.assertTrue(report["shared"][0]["aligned"])
            self.assertFalse(report["publishable"])
            write_state(root / "basis.json", {})
            with self.assertRaises(ValueError):
                extract(*args)
        observed["results"].clear()
        with self.assertRaises(ValueError):
            discover(frozen, basis, peers, comparison)
        pair["relation"]["rank"] = 2
        with self.assertRaises(ValueError):
            discover(frozen, basis, peers, comparison)


def archive():
    a, b = [[dict(heading="栏目", context="仅限搭配", text=s)] for s in "甲乙"]
    return dict(schema="purchase-pair-audit-v3", publishable=False, scope={},
                limits={s: dict(spec=s, position=None, denied={}) for s in "ab"},
                gaps=[dict(key=["a", "H", "b", "I"], reasons=["一", "二"], focus=True, questions=["目的"], quotes=[a, b]),
                      dict(key=["b", "I", "a", "H"], reasons=["二", "一"], focus=False, questions=["目的"], quotes=[b, a])],
                shared=[dict(key=[s, "v", t], questions=["主题"], quotes=[a, b])
                        for s, t in ("ab", "ba")])


class ReviewTests(TestCase):
    def test_reversed_pages(self):
        entries, queue = prepare(archive())
        self.assertEqual((len(entries), len(queue)), (3, 2))
        seen = {}

        def answer(stage, prompt, data):
            seen[stage] = data
            return {"items": [[i, "P" if stage.endswith("reverse") else "D", "交集"] for i, *_ in data]}

        result = list(findings(entries, review(queue, answer, 3)))
        self.assertEqual(seen["purchase_forward"][0][2:], seen["purchase_reverse"][-1][2:][::-1])
        self.assertIn({"一", "二"}, [{a[0], b[0]} for _, _, a, b in seen["purchase_forward"]])
        self.assertEqual(result[0]["label"], "P")
        self.assertNotEqual(result[0]["votes"][0]["reversed"], result[1]["votes"][0]["reversed"])

    def test_isolate_invalid_and_large(self):
        def answer(stage, prompt, data):
            return {"items": [[1, "D", "重复"], [1, "D", "重复"], [2, "S", "异用"]]}

        entries, queue = prepare(archive())
        self.assertEqual({r["status"] for r in findings(entries, review(queue, answer, 4))}, {"invalid"})
        res = list(findings(entries, review(queue, lambda *a: {"items": [[1, "S", "异用"], [2, "S", "异用"]]}, 4)))
        self.assertEqual({v["label"] for v in res}, {"S"})
        src = archive()
        src["gaps"][0]["quotes"][0][0]["context"] = "x" * 12000
        entries, queue = prepare(src)
        self.assertTrue(all(x["status"] == "oversize" for x in findings(entries, review(queue, None, 4))))
        src["gaps"].append(src["gaps"][0])
        with self.assertRaises(ValueError):
            prepare(src)
        with self.assertRaises(ValueError):
            prepare(dict(archive(), gaps=[dict(archive()["gaps"][0], quotes=[[], []])]))

    def test_offline_entry(self):
        with TemporaryDirectory() as tmp:
            file, target = Path(tmp) / "input", Path(tmp) / "result"
            write_state(file, archive())
            args = ["audit", "--audit", str(file), digest(file), "--replay", tmp, "--model", "mock",
                    "--out", str(target)]
            with patch("sys.argv", args), patch("review_purchase_pairs.replay", return_value=lambda *a: {}):
                main()
                self.assertTrue((target / "results.json").exists())
                with self.assertRaises(ValueError):
                    main()
