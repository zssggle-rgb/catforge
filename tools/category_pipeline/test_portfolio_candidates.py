"""Synthetic cross-language tests. No live accounts, product names or network calls."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from check_portfolio_candidates import audit_candidates
from test_operating_portfolio import example, generate


def build(cases, goal="销量及市场份额", pin=None):
    path = Path(__file__).with_name("build_portfolio_candidates.mjs")
    with TemporaryDirectory() as directory:
        source = Path(directory)/"records"
        raw = "".join(json.dumps(dict(data=c))+"\n" for c in cases).encode()
        source.write_bytes(raw)
        cmd = ["node", str(path), str(source), pin or sha256(raw).hexdigest(), goal]
        result = subprocess.run(cmd, capture_output=True, check=True, timeout=12, text=True)
        return [json.loads(s) for s in result.stdout.splitlines()]


def fixture():
    data = example("small")
    raw = data["decision_inputs"]
    raw["axes"] = {"shared": "Common benefit"}
    sibling = example("large")["decision_inputs"]["products"][0]
    sibling["sku"] = sibling["purchase"]["sku"] = "third"
    sibling["purchase"]["reasons"]["reason"]["uses"][0]["standard"] = "third/use"
    sibling["sources"][0]["links"][0]["standard"] = "third/use"
    raw["products"].append(sibling)
    for item in raw["products"]:
        receipt = item["sources"][0]
        receipt["links"][0]["axes"] = ["shared"]
        receipt["links"].append(dict(standard="unrelated", reasons=["reason"], axes=["wrong"]))
    panel = raw["panels"][0]
    panel["included"].append("third")
    panel["series"]["third"] = [dict(units=2, revenue=2*v) for v in [5]*6+[6, 3]]
    return data


@unittest.skipUnless(shutil.which("node"), "requires Node")
class CandidateTests(unittest.TestCase):
    def checked(self, cases):
        rows = build(cases)
        audit_candidates(cases, generate(cases, agenda=True), rows)
        return rows[0]

    def test_unknown_entry_can_be_the_problem_but_cannot_borrow_a_peer(self):
        row = self.checked([fixture()])
        risk = next(x for x in row["issues"] if x["kind"] == "pressure")
        self.assertEqual(risk["sku"], "large")
        self.assertEqual(risk["questions"]["lastPrices"]["lower"], ["third"])
        self.assertEqual(risk["questions"]["checkClaims"], [dict(id="shared", others=["small", "third"])])
        pair = next(c for c in row["comparisons"] if c["other"] == "third" and c["owner"] == "large")
        self.assertEqual(pair["source"], "within-roster")
        self.assertEqual(pair["pooledGaps"], [0, 0.5])
        self.assertEqual(pair["gaps"], [0, 0, -1, 2])
        self.assertFalse(any(c["owner"] == "large" and c["other"] == "external" for c in row["comparisons"]))

    def test_missing_prices_no_profile_and_only_one_denominator(self):
        case = fixture()
        raw = case["decision_inputs"]
        raw["products"][-1]["purchase"] = None
        panel = raw["panels"][0]
        del panel["reported"]
        panel["series"]["third"][-1] = dict(units=0, revenue=0)
        row = self.checked([case])
        risk = next(x for x in row["issues"] if x["sku"] == "large")
        self.assertEqual(risk["basis"], "fixed")
        self.assertEqual(risk["questions"]["lastPrices"]["equal"], ["small"])
        pair = next(c for c in row["comparisons"] if c["owner"] == "large" and c["other"] == "third")
        self.assertIsNone(pair["gaps"][-1])
        self.assertEqual(pair["shared"], [])

    def test_direction_checks_are_independent_of_weekly_overlap_and_warning(self):
        for sequence, kind in [([9, 6, 7, 3], "pressure"), ([9, 6, 8, 3], "observe"),
                               ([3, 3, 8, 6], "recovery")]:
            with self.subTest(seq=sequence):
                case = example("small")
                panel = case["decision_inputs"]["panels"][0]
                panel["series"]["large"][4:] = [dict(units=x, revenue=5*x) for x in sequence]
                x = self.checked([case])["issues"][0]
                self.assertEqual(x["kind"], kind)
                self.assertTrue(x["alert"])

    def test_conflict_unavailable_and_single_member_pressure(self):
        case = example("large")
        panel = case["decision_inputs"]["panels"][0]
        for row in panel["reported"][4:6]:
            row.update(units=100, revenue=500)
        self.assertEqual(self.checked([case])["issues"][0]["kind"], "check-scope")
        del panel["reported"]
        panel["included"] = ["large"]
        result = self.checked([case])
        self.assertEqual([x["kind"] for x in result["issues"]], ["pressure", "no-baseline"])
        self.assertFalse(result["comparisons"])
        self.assertEqual(result["issues"][0]["questions"]["externalGains"], [])

    def test_growth_direction_can_agree_even_when_historical_position_does_not(self):
        case = example("small")
        panel = case["decision_inputs"]["panels"][0]
        for row in panel["reported"][4:]:
            row.update(units=100, revenue=500)
        x = self.checked([case])["issues"][1]
        self.assertEqual((x["kind"], x["trend"]["position"]), ("growth", "conflict"))

    def test_half_cent_and_equal_neighbors(self):
        case = fixture()
        panel = case["decision_inputs"]["panels"][0]
        for key in ("small", "third"):
            for row in panel["series"][key]:
                row["revenue"] = row["units"]*4.995
        q = self.checked([case])["issues"][0]["questions"]
        self.assertEqual(q["lastPrices"]["equal"] or q["lastPrices"]["lower"], ["small", "third"])

    def test_shared_scope_order_is_irrelevant_but_source_conflicts_fail(self):
        a, b = example("small"), example("large")
        self.assertEqual(build([a, b]), build([b, a]))
        self.checked([b, a])
        b["decision_inputs"]["panels"][0]["series"]["small"][0]["units"] += 1
        with self.assertRaises(subprocess.CalledProcessError):
            build([a, b])
        with self.assertRaises(subprocess.CalledProcessError):
            build([a], pin="old")

    def test_reject_modified_evidence_and_classifications(self):
        cases = [fixture()]
        agenda, rows = generate(cases, agenda=True), build(cases)
        for mutate in (lambda r: r["issues"][0].update(kind="observe"),
                       lambda r: r["scope"].update(channel="elsewhere"),
                       lambda r: r["issues"][0]["questions"]["checkClaims"].clear(),
                       lambda r: r["comparisons"].pop(),
                       lambda r: r["comparisons"][0].update(source="peer"),
                       lambda r: r["products"][0]["links"][0].update(ref="other"),
                       lambda r: r["comparisons"][1]["pooledGaps"].reverse(),
                       lambda r: r["comparisons"][0]["gaps"].__setitem__(0, 99)):
            changed = deepcopy(rows)
            mutate(changed[0])
            self.assertNotEqual(changed, rows)
            with self.assertRaises(ValueError):
                audit_candidates(cases, agenda, changed)
