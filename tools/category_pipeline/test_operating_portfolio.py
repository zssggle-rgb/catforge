"""Portable synthetic records for the portfolio generator/checker contract."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from check_operating_portfolio import audit_portfolios, check_profile
from check_portfolio_input import audit_inputs


def example(sku):
    weeks = list("abcdefgh")
    scope = dict(instance="demo", source_id="default", project_id="work", category_code="sample",
                 snapshot="1", fact_manifest_hash="facts")
    products = []
    for key in ("small", "large", "external"):
        role = "peer" if key == "external" else "subject" if key == sku else "sibling"
        use = dict(standard=key+"/criterion", evidence=["claim"])
        reason = dict(benefit="task "+key, role="role", uses=[use])
        purchase = dict(sku=key, review_status="internal", position="test", position_refs=["claim"],
                        reasons=dict(reason=reason))
        link = dict(standard=use["standard"], reasons=["reason"], parameters=[])
        source = dict(kind="claim", value="text", evidence_id="claim", links=[link])
        products.append(dict(sku=key, role=role, model="model "+key, sources=[source], purchase=purchase))

    def cells(seq):
        return [dict(units=v, revenue=v*5) for v in seq]

    totals = cells([30]*8)
    series = dict(small=cells([3]*6+[5, 7]), large=cells([8]*6+[5, 4]), external=cells([7]*8))
    panel = dict(channel="shop", cohort="fixed", evidence_sha256="source-"+sku, members=5, comparable=4,
                 included=list(series), series=series, totals=totals,
                 reported=[dict(**t, observed_skus=5) for t in totals])
    inputs = dict(panels=[panel], edition="E", weeks=weeks, market="market", products=products)
    return dict(scope=scope, version="V", own=dict(identity=dict(sku=sku, brand="sample")),
                weekly_edition=dict(version="weekly", weeks=weeks), decision_inputs=inputs)


def generate(inputs, *, agenda=False):
    file, symbol = ("portfolio-input", "portfolioInputs") if agenda else ("operating-portfolio", "portfolioFacts")
    module = Path(__file__).resolve().parents[1]/"openclaw"/"manager-answer"/(file+".mjs")
    script = (f'import {{{symbol} as build}} from "{module.as_uri()}";'
              'import {readFileSync} from "node:fs";'
              'console.log(JSON.stringify(build(JSON.parse(readFileSync(0,"utf8")))))')
    result = subprocess.run(["node", "--input-type=module", "-e", script], text=True, check=True,
                            input=json.dumps(inputs), capture_output=True, timeout=15)
    return json.loads(result.stdout)


class ProfileTests(unittest.TestCase):
    def test_owner_and_original_links_are_required(self):
        p = example("small")["decision_inputs"]["products"][0]
        self.assertEqual(check_profile(p)["reasons"][0]["sku"], "small")
        p["sources"][0]["links"][0]["standard"] = "large/criterion"
        with self.assertRaises(ValueError):
            check_profile(p)
        p["purchase"] = None
        self.assertIsNone(check_profile(p))


@unittest.skipUnless(shutil.which("node"), "requires the project Node runtime")
class IndependentPortfolioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = [example("small"), example("large")]
        cls.groups = generate(cls.inputs)

    def test_all_subjects_must_reconcile(self):
        result = audit_portfolios(self.inputs[::-1], self.groups)
        self.assertEqual((result["entries"], result["groups"]), (2, 1))
        for cases, groups in [(self.inputs, []), (self.inputs[:1], self.groups),
                              (self.inputs*2, self.groups), (self.inputs, self.groups*2)]:
            with self.assertRaises(ValueError):
                audit_portfolios(cases, groups)
        changed = copy.deepcopy(self.inputs)
        changed[-1]["decision_inputs"]["panels"][0]["series"]["small"][6]["units"] -= 1
        with self.assertRaises(ValueError):
            audit_portfolios(changed, self.groups)

    def test_reject_modified_decision_inputs(self):
        for change in (
            lambda g: g["scope"].update(channel="different"),
            lambda g: g["entries"].pop(),
            lambda g: g["entries"][0]["comparisons"][0].update(role="unknown"),
            lambda g: g["entries"][0].update(evidence="source-small"),
            lambda g: g["common"]["products"][0]["profile"]["reasons"][0].update(sku="small"),
            lambda g: g["common"]["aggregate"]["units"].update(points=0),
            lambda g: g["common"]["aggregate"]["revenue"]["period"].update(marketEffect=1),
            lambda g: g["common"]["products"][0]["metrics"]["units"]["mix"].update(direction=1),
            lambda g: g.update(action="change")
        ):
            copy_groups = copy.deepcopy(self.groups)
            change(copy_groups[0])
            with self.assertRaises(ValueError):
                audit_portfolios(self.inputs, copy_groups)

    def test_unknown_baseline_and_one_comparable_product(self):
        for kept, expected in [([], "unknown"), (["small"], "single")]:
            data = example("small")
            panel = data["decision_inputs"]["panels"][0]
            panel["included"] = kept+["external"]
            panel["series"]["large"][-1] = None
            if not kept:
                panel["series"]["small"][-1] = None
            panel.pop("reported")
            inputs = [data]
            groups = generate(inputs)
            self.assertEqual(audit_portfolios(inputs, groups)["modes"], {expected: 1})
            self.assertIsNone(groups[0]["common"]["products"][0]["metrics"])


@unittest.skipUnless(shutil.which("node"), "requires the project Node runtime")
class AgendaTests(unittest.TestCase):
    def setUp(self):
        self.inputs = [example("large"), example("small")]
        for data in self.inputs:
            raw = data["decision_inputs"]
            for p in raw["products"]:
                p["sources"].append(dict(kind="parameter", field="demo", evidence_id="parameter", value=p["sku"]))
            panel = raw["panels"][0]
            for cell in panel["series"]["external"][6:]:
                cell.update(units=10, revenue=50)
            raw["panels"].append(dict(panel, channel="another"))

    def test_reject_resigned_wrong_answers(self):
        rows = generate(self.inputs, agenda=True)
        result = audit_inputs(self.inputs[::-1], rows)
        self.assertEqual(result["multi_channel_declines"], 1)
        self.assertEqual(result["selected"]["bilateral_pressure"], 2)
        for edit in (
            lambda r: r["comparisons"].pop(0),
            lambda r: r["comparisons"][0].update(other="other"),
            lambda r: r["comparisons"][0].update(missing=["large"]),
            lambda r: r["reviews"][0].update(kind="observe"),
            lambda r: r["reviews"][0].update(also=[]),
            lambda r: r["materials"][0]["quotes"][0].update(value="invented"),
            lambda r: r["materials"][0]["parameters"][0].update(value="other"),
            lambda r: r["materials"][0]["profile"]["reasons"][0].update(sku="other"),
            lambda r: r.update(pending=["large"]),
            lambda r: r.update(decision="replace"),
        ):
            altered = copy.deepcopy(rows)
            row = altered[0]
            edit(row)
            row.pop("key")
            row["key"] = sha256(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            with self.assertRaisesRegex(ValueError, "共同输入"):
                audit_inputs(self.inputs, altered)

    def test_missing_source_does_not_erase_market_facts(self):
        original = generate(self.inputs, agenda=True)
        self.inputs[0]["decision_inputs"]["products"][2]["purchase"] = None
        partial = generate(self.inputs, agenda=True)
        self.assertEqual(audit_inputs(self.inputs, partial)["selected"]["missing"], 2)
        for a, b in zip(original, partial):
            self.assertEqual(a["facts"], b["facts"])
            self.assertNotEqual(a["key"], b["key"])
        with self.assertRaises(ValueError):
            audit_inputs(self.inputs, original)

    def test_unknown_baseline_and_scope_conflict(self):
        d = self.inputs[0]
        panel = d["decision_inputs"]["panels"][0]
        panel["included"] = []
        single = [d]
        rows = generate(single, agenda=True)
        self.assertEqual(audit_inputs(single, rows)["multi_channel_declines"], 0)
        self.assertIn("no-baseline", {r["kind"] for x in rows for r in x["reviews"]})
        with self.assertRaises(ValueError):
            audit_inputs(single, rows, "other")
