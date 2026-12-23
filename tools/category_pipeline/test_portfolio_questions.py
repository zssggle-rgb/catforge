"""Question and review contracts on anonymous products, including legacy reply boundaries."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from check_portfolio_questions import audit_questions
from review_portfolio_questions import review_plan, review_batch
from test_operating_portfolio import example, generate
from test_portfolio_candidates import fixture, build


def index(inputs, agenda, candidates):
    cmd = ["node", str(Path(__file__).with_name("build_portfolio_questions.mjs"))]
    with TemporaryDirectory() as directory:
        for n, batch in enumerate(([dict(data=d) for d in inputs], agenda, candidates)):
            path = Path(directory)/str(n)
            raw = "".join(json.dumps(r)+"\n" for r in batch).encode()
            path.write_bytes(raw)
            cmd.extend((str(path), sha256(raw).hexdigest()))
        run = subprocess.run(cmd, text=True, capture_output=True, check=True, timeout=15)
        return list(map(json.loads, run.stdout.splitlines()))


@unittest.skipUnless(shutil.which("node"), "requires Node")
class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = fixture()
        p = d["decision_inputs"]["panels"][0]
        d["decision_inputs"]["panels"].append(dict(p, channel="no sales", included=[]))
        cls.inputs = [d]
        cls.agenda = generate(cls.inputs, agenda=True)
        cls.candidates = build(cls.inputs)
        cls.books = index(cls.inputs, cls.agenda, cls.candidates)

    def test_reordering_and_authorization(self):
        self.assertEqual(self.books, index(self.inputs, self.agenda[::-1], self.candidates[::-1]))
        counts = audit_questions(self.inputs, self.agenda, self.candidates, self.books)
        self.assertEqual(counts["questions"], 6)
        book = next(b for b in self.books if b["aggregate"])
        pair = next(d for d in book["directions"] if d["owner"] == "large" and d["other"] == "third")
        self.assertEqual((pair["source"], pair["gap"]), ("within-roster", [0, .5, 0, 0, -1, 2]))
        self.assertEqual(pair["receipt"], "small")
        self.assertFalse(any(d["owner"] == "large" and d["other"] == "external" for d in book["directions"]))
        self.assertFalse(next(b for b in self.books if not b["aggregate"])["directions"])

    def test_input_checks_reject_stale_or_modified_even_resigned(self):
        with self.assertRaises(subprocess.CalledProcessError):
            index(self.inputs, self.agenda, self.candidates[:1])
        for edit in (lambda b: b["windows"].reverse(),
                     lambda b: b["questions"].pop(),
                     lambda b: b["directions"][0].update(receipt="unknown"),
                     lambda b: b["directions"][0]["gap"].__setitem__(1, 100),
                     lambda b: b["directions"][-1].update(source="peer"),
                     lambda b: b["aggregate"]["fixed"].reverse(),
                     lambda b: b["scope"].update(channel="elsewhere")):
            changed = deepcopy(self.books)
            edit(next(b for b in changed if b["aggregate"]))
            self.assertNotEqual(changed, self.books)
            with self.assertRaises(ValueError):
                audit_questions(self.inputs, self.agenda, self.candidates, changed)
        with self.assertRaises(ValueError):
            list(review_batch(self.inputs, self.agenda, self.candidates, self.books, []))

    def test_reserve_missing_prices_and_missing_profile(self):
        d = example("small")
        raw = d["decision_inputs"]
        panel = raw["panels"][0]
        panel.pop("reported")
        panel["series"]["small"] = [dict(units=3, revenue=15)]*8
        panel["series"]["external"][-1] = dict(units=0, revenue=0)
        raw["products"][0]["purchase"] = None
        a, c = generate([d], agenda=True), build([d])
        books = index([d], a, c)
        audit_questions([d], a, c, books)
        direction = next(d for d in books[0]["directions"] if d["other"] == "external")
        self.assertIsNone(direction["gap"][-1])
        self.assertIsNone(direction["joint"]["reported"])
        self.assertEqual(direction["access"], "lookup")


def changes(n):
    return dict(fixed=[n]*5, reported=[n]*5)


def sample():
    def member(s, kind):
        recent = dict(weekly=[2, 4, 3, 1], early=3, late=2)
        return dict(sku=s, kind=kind, alert=True, basis="both",
                    trend=dict(position="below", market=dict(recent=recent), last=dict(reading="mixed")))

    def product(s):
        ref = "quote"+s
        return dict(sku=s, quotes=[dict(id=ref, value="户外阅读抗眩光")],
                    parameters=[dict(field="config", id=s+"/p", value="B" if s == "b" else "A")],
                    links=[dict(ref=ref, reason="r", name="户外阅读", id="driver")])

    def direction(s, n, source="sibling"):
        return dict(id=s, owner="a", other=s, source=source, joint=changes(-1), counterpart=changes(1),
                    roles=["external-gain"] if source == "peer" else [], shared=["driver"],
                    gap=[1, n+5, 1, 1, -2, n])

    c = dict(input="key", scope=dict(roster=["a", "b", "c"]),
             issues=[member("a","pressure"),member("b","growth"),member("c","observe")],
             products=list(map(product, "abcd")),
             aggregate=dict(market=dict(prior=7, recent=dict(early=8, late=9))))
    questions = [dict(sku=s, externalGains=["d"] if s == "a" else [],
                      counterexamples=[dict(driver="driver", via=["b", "c"])] if s == "a" else []) for s in "abc"]
    b = dict(input="key", scope=c["scope"], aggregate=changes(1), questions=questions,
             directions=[direction("b", 11), direction("c", 23), direction("d", 37, "peer")],
             windows=[["w1", "w2"], ["w3", "w4"]])
    p = dict(focus="M1", edge="b", refs=[["M1", "r"], ["M3", "r"]],
             why="组合由7%到9%，后两周均价高约11元", tradeoff="对方末周便宜23元", switchWhen="下一期再核对")
    return b, c, p


class BusinessTests(unittest.TestCase):
    def test_legacy_conflicts_are_local_and_positive_control_survives(self):
        b, c, p = sample()
        report = review_plan(b, c, p)
        codes = {f["code"] for f in report["checks"]}
        self.assertTrue({"last-as-pooled", "comparison-needs-rebinding", "baseline-window",
                         "shared-loss-vs-external", "decline-before-price-crossing"} <= codes)
        self.assertEqual(report["monitor"]["status"], "unbound")
        self.assertEqual([q["cited"] for q in report["claims"][0]["counter"]], [False, True])
        opt = next(f for f in report["checks"] if f["scope"] == "choice")
        self.assertEqual(opt["evidence"]["contrasts"][0]["same"], ["c"])
        p.update(why="组合由8%到9%，后两周均价高16元", tradeoff="对方末周便宜11元")
        fresh = {f["code"] for f in review_plan(b, c, p)["checks"]}
        self.assertFalse({"last-as-pooled", "comparison-needs-rebinding", "baseline-window"} & fresh)
        p.update(edge=None, why="组合由7%到9%")
        self.assertIn("baseline-window", {f["code"] for f in review_plan(b, c, p)["checks"]})
        p.update(why="组合由此前四周7%到9%")
        self.assertNotIn("baseline-window", {f["code"] for f in review_plan(b, c, p)["checks"]})

    def test_alert_does_not_replace_persistent_issue_or_force_a_reversal(self):
        b, c, p = sample()
        p.update(focus="M2", refs=[], edge=None)
        report = review_plan(b, c, p)
        self.assertEqual(report["checks"][0]["evidence"]["alternatives"], ["a"])
        c["issues"][0]["basis"] = "fixed"
        # The priority warning drops out. The independent baseline conflict remains.
        self.assertEqual([f["code"] for f in review_plan(b, c, p)["checks"]], ["baseline-window"])
        c["issues"][1]["kind"] = "check-scope"
        self.assertEqual(review_plan(b, c, p)["checks"][0]["code"], "conflicting-coverage")
        self.assertIsNone(review_plan(b, c, None)["focus"])
        with self.assertRaises(ValueError):
            review_plan(b, c, dict(p, edge="c"))

    def test_retrieval_requires_a_second_anchor_and_has_no_veto(self):
        b, c, p = sample()
        a, other = c["products"][:2]
        a["links"].append(dict(ref="quotea", reason="r", name="持久光照", id="x"))
        p.update(tradeoff="持久体验")
        other["quotes"][0]["value"] = "持久续航"
        self.assertFalse(review_plan(b, c, p)["wording"])
        other["quotes"][0]["value"] = "户外阅读持久续航"
        self.assertEqual(review_plan(b, c, p)["wording"][0]["fragment"], "持久")
        b["directions"][0]["joint"]["reported"][3] = 0
        self.assertNotIn("shared-loss-vs-external", [f["code"] for f in review_plan(b, c, p)["checks"]])
