"""No network. Exercise historical decisions, source isolation and the full-run gate."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import benefit_order as runner
import change_inputs
from tools.graph_refresh import reason_delta as delta, reason_check as audit
from tools.graph_refresh.change_plan import Pair, decide
from tools.graph_refresh.material_changes import Document, Record

RULES = [dict(field="weight", pattern=r"净重(?P<amount>\d+)克")]


def source(s="a"):
    a = Document("2025-01", 1, {1: ("", "遮阳防雨", "机身净重12克"), 2: ("", "附赠保护套", "旅行收纳")})
    b = Document("2025-02", 2, {4: ("", "防雨遮阳", "增加自动收拢，净重11克"), 7: ("", "断电照明", "应急照明")})
    c = Document("2025-03", 3, {9: ("", "赠送保护套", "附赠保护套")})
    pair = Pair(s, "history", a, b)
    record = Record(s, dict(brand_name=s), [a, b, c], None, {"weight": "12"}, {}, [], [], [], {})
    ctx = change_inputs.Context(record, {}, {}, [pair], [], [], [])
    base = decide(pair, {k: "feature" for k in (1, 2, 4, 7)},
                  [["新益", 0, 4, "自动收拢 → 方便"], ["少证", 2, 0, "附赠保护套 → 防护"]])
    old = dict(status="reuse", limits=["partial"], holds=[], source=s, history=[pair.key()])
    previous = dict(scope=dict(category_code="outdoor"), products={s: old}, comparisons={pair.key(): base})
    return pair, {s: ctx}, previous


VOTE = {"复核": {"0": ["补强", "自动收拢", "遮阳防雨", "更省力"], "1": ["少证", "附赠保护套", "", "少证"]},
        "补查": [["新增", "应急照明", "", "夜间应急"]]}


class Benefits(unittest.TestCase):
    def setUp(self):
        self.p, self.ctx, self.prev = source()
        self.k = self.p.key()
        self.base = self.prev["comparisons"][self.k]
        self.ask = Mock(return_value={"C1": VOTE})
        self.out = runner._plan(self.ctx, self.prev, RULES, {}, self.ask, 1)

    def test_retention_and_independent_discovery(self):
        counts = audit.verify(self.ctx, self.prev, RULES, self.out)
        self.assertEqual([counts[k] for k in ("新益/补强", "少证/少证", "补查/新增", "repeated/少证")], [1]*4)
        self.assertNotIn("2025-03", str(self.ask.call_args))
        self.assertEqual(self.out["current"]["a"]["limits"], ["partial"])
        self.assertEqual(self.out, runner._plan(self.ctx, self.prev, RULES, self.out, None, 1))

    def test_recall_outside_previous(self):
        self.base["observations"] = []
        v = dict(复核={}, 补查=VOTE["补查"])
        result = delta.resolve(self.p, self.base, v)
        self.assertEqual(result["findings"][0]["decision"], "新增")

    def test_local_abstention(self):
        for item in (None, ["新增"], ["少证", "自动收拢", "", "跨侧"],
                     ["补强", "自动收拢", "虚假", "反证"], ["新增", "断电照明", "", "错位"]):
            v = deepcopy(VOTE)
            v["复核"]["0"] = item
            rows = delta.resolve(self.p, self.base, v)["findings"]
            self.assertEqual([r["decision"] for r in rows], ["待核", "少证", "新增"])
        for bad in ({}, None, {"复核": 5, "补查": [5]}):
            self.assertTrue(delta.resolve(self.p, self.base, bad)["unresolved"])
        failed = runner._plan(self.ctx, self.prev, RULES, {}, Mock(side_effect=TimeoutError), 1)
        self.assertGreater(audit.verify(self.ctx, self.prev, RULES, failed)["unresolved"], 0)

    def test_exact_and_qualified(self):
        for text in ("部分型号适用", "选配"):
            self.p.new.slots[4] = ("", text, "自动收拢")
            self.assertEqual(delta.resolve(self.p, self.base, VOTE)["findings"][0]["decision"], "待核")
        self.p.old.slots[3] = ("", "应急照明", "")
        self.assertEqual(delta.resolve(self.p, self.base, VOTE)["findings"][-1]["decision"], "待核")

    def test_measurement(self):
        self.assertEqual(delta.measurements(self.p.old, {"weight": "12.00"}, RULES), [])
        self.assertEqual(delta.measurements(self.p.old, {}, RULES), [])
        self.assertEqual(delta.measurements(self.p.new, {"weight": "12"}, RULES)[0]["quote"], "净重11克")
        self.ctx["a"].raw.documents.pop()
        out = runner._plan(self.ctx, self.prev, RULES, {}, self.ask, 1)
        self.assertEqual(audit.verify(self.ctx, self.prev, RULES, out)["measurement_skus"], 1)
        out["current"]["a"]["measurement_leads"] = []
        with self.assertRaises(ValueError):
            audit.verify(self.ctx, self.prev, RULES, out)

    def test_refuse_mutations(self):
        for case in range(9):
            out = deepcopy(self.out)
            row = out["historical"][self.k]
            first = row["findings"][0]
            tests = [lambda: row["findings"].pop(1), lambda: first.update(decision="撤销"),
                     lambda: first.update(source=[2, "附赠保护套"]), lambda: first.update(opposite=[]),
                     lambda: out["current"]["a"].update(limits=[]), lambda: out.update(build=True),
                     lambda: out["followup"][self.k].update({"1": []}), lambda: row.update(sku="b"),
                     lambda: first.update(review_status="approved")]
            tests[case]()
            with self.assertRaises((ValueError, KeyError)):
                audit.verify(self.ctx, self.prev, RULES, out)

    def test_replay_and_gate(self):
        cfg = dict(skus=["a"], pilot=None, action=runner.ACTION, commit="local", model="mock", rules=RULES,
                   program_sha256=runner.program_hash(), workers=1, budget=1, run_id="pilot", upstream={})
        with self.assertRaises(ValueError):
            runner._order(cfg, "hash", self.ctx)
        b, other, _ = source("b")
        cfg["skus"].append("b")
        with self.assertRaises(ValueError):
            runner._order(cfg, "hash", {**self.ctx, **other})
        cfg["pilot"] = {"path": "proof"}
        self.assertEqual(runner._order(cfg, "hash", {**self.ctx, **other})["stage"], "full")
        with TemporaryDirectory() as tmp:
            stage, prompt, data = self.ask.call_args.args
            key = runner.fingerprint(["mock", stage, prompt + "\n" + runner.packed(data)])
            path = Path(tmp)/"calls"/(key+".json")
            path.parent.mkdir()
            ans = self.ask.return_value
            runner.seal(path, dict(stage=stage, prompt=key, answer=ans, sha256=runner.fingerprint(ans)))
            self.assertEqual(runner._replay(cfg, Path(tmp), self.ctx, self.prev, {}, self.out)[0]["pairs"], 1)
            path.unlink()
            with self.assertRaises(ValueError):
                runner._replay(cfg, Path(tmp), self.ctx, self.prev, {}, self.out)

    def test_no_mixing(self):
        b = Pair("a", "history", self.p.new, self.ctx["a"].raw.documents[-1])
        pairs = {p.key(): p for p in (self.p, b)}
        batches = list(delta.requests(pairs, dict.fromkeys(pairs, self.base)))
        self.assertEqual(len(batches), 2)
        bad = Pair("b", "history", self.p.old, self.p.new, ("future",))
        with self.assertRaises(ValueError):
            list(delta.requests({bad.key(): bad}, {bad.key(): self.base}))
