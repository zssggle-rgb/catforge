"""Synthetic products with switchable shapes, routes, price windows and evidence."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import peer_links
import peer_order as job
import peer_verify
from run import digest, write_state


def fixture():
    scope = dict(project_id="test", category_code="optical", version="demo")
    market = dict(minimum_peer_price_ratio=.65, boundary_gap=.22)
    g = dict(scope=scope, schema="category-purpose-fields-v2", products={}, segments={})
    d = dict(skus=list("abcdefgh"), scope=scope, pin="sealed", config=dict(market=market),
             purposes=g, roster={}, docs={}, comparison=dict(scope=scope, products={}),
             markets=dict(scope=scope, periods=dict(recent=["1", "2"]), members={}),
             weekly=[], facets=["P.form"])
    for k, topics in zip(d["skus"], ("xy", "xy", "xy", "x", "y", "xy", "xy", "xy")):
        price = 130 if k == "f" else 100
        segment = None if k == "h" else "alt" if k == "f" else "base"
        d["markets"]["members"][k] = dict(segment=segment, price=str(price), recent=dict(units=2),
                                          spec="mobile", capacity_band=None, price_band=int(price > 100))
        d["roster"][k] = dict(brand_name=k, model_name=k, own=k in "ag", in_pool=k != "a")
        params = {"P.form": dict(raw="round" if k == "c" else "flat"),
                  "P.route": dict(raw="light" if k in "de" else "lens")}
        d["comparison"]["products"][k] = dict(parameters=params)
        d["docs"][k] = dict(groups=dict(reasons=dict(value=dict(whole={
            q: dict(role="核心", sources=[q]) for q in topics}))), passages={q: [q, q] for q in topics})
        g["products"][k] = dict(links={q: dict(level="lead", config=["P.route"] if q == "y" else [],
                                               evidence=[dict(reason=q, role="核心", refs=[q], recovered=False)])
                                       for q in topics})
        for week in ("1", "2"):
            sales = (170 if week == "1" else 90) if k == "f" else price
            d["weekly"].append(dict(model_code=k, period_label=week, channel="store",
                                    quantity_units=1, amount_cny=sales))
    for seg, keys in (("base", "abcdeg"), ("alt", "f")):
        fields = {}
        for q in "xy":
            pool = dict(skus=[k for k in keys if q in g["products"][k]["links"]])
            fields[q] = dict(lead=pool, extended=pool)
        g["segments"][seg] = dict(total=dict(skus=list(keys)), fields=fields, market_only=[])
    return d


def compare(d):
    callback = Mock(side_effect=AssertionError("unexpected model request"))
    graph = peer_links.generate(d, callback, 1)
    callback.assert_not_called()
    counts = peer_verify.verify(graph, d)
    assert counts["skus"] == len(d["skus"])
    return graph


def lookup(graph):
    return {edge["sku"]: edge for edge in graph["peers"]["a"]}


class PurposeTests(TestCase):
    def test_readback_uses_upstream_receipts_and_actual_market(self):
        d = fixture()
        with TemporaryDirectory() as temp:
            ws = Path(temp)
            folder = ws / "purposes" / "input"
            folder.mkdir(parents=True)

            def pin(target, value):
                write_state(target, value)
                return digest(target)

            base = ws / "source.json"
            evidence = ws / "evidence.json"
            parent = ws / "fields.json"
            evidence_sha = pin(evidence, dict(baseline=str(base), baseline_sha256=pin(base, dict(config=d["config"]))))
            field = dict(run_id="input", action=job.field_order.ACTION, evidence_plan=str(evidence),
                         evidence_plan_sha256=evidence_sha)
            order = dict(action=field["action"], run_id="input", stage="full", count=len(d["skus"]),
                         plan_sha256=pin(parent, field))
            files = dict(graph=pin(folder / "graph.json", dict(d["purposes"], source=d["pin"])),
                         audit=pin(folder / "audit.json", {}))
            report = dict(order=order, counts={}, skus=d["skus"], files=files, status="candidate", scope=d["scope"])
            checksum = pin(folder / "manifest.json", report)
            cfg = dict(field_plan=str(parent), field_plan_sha256=order["plan_sha256"], field_manifest_sha256=checksum,
                       skus=d["skus"][:-1], facets=d["facets"])
            pin(ws / "input-order.json", order)
            pin(ws / "input-ack.json", job.comparison_order.receipt(order, cfg["field_manifest_sha256"]))
            seed = dict(d, docs={k: dict(identity=dict(sku=k)) for k in d["skus"]},
                        registered={"products": d["comparison"]["products"]}, values=dict(sources=d["docs"]))
            with patch.object(job.field_order, "inputs", return_value=seed), patch.object(
                    job.field_verify, "verify", return_value={}), patch.object(
                    job.chain_inputs, "metrics", return_value=(d["roster"], d["weekly"])):
                actual = job.inputs(cfg, ws)
                self.assertEqual(actual["pin"], cfg["field_manifest_sha256"])
                self.assertEqual(actual["weekly"], d["weekly"])
                self.assertIs(actual["registered"], seed["registered"])
                with self.assertRaises(ValueError):
                    job.inputs(dict(cfg, skus=["a"]), ws)
                pin(ws / "input-ack.json", {})
                with self.assertRaises(ValueError):
                    job.inputs(cfg, ws)

    def test_routes_and_population(self):
        d = fixture()
        result = compare(d)
        pairs = lookup(result)
        self.assertEqual(result["unplaced"], ["h"])
        self.assertEqual(pairs["b"]["priority"], "key")
        self.assertNotIn("price", pairs["b"]["kinds"])
        self.assertEqual(pairs["c"]["priority"], "repeated")
        self.assertIn("functional", pairs["c"]["kinds"])
        self.assertEqual(pairs["d"]["relax"], ["P.route"])
        self.assertEqual(pairs["g"]["priority"], "compare")
        self.assertIn("internal", pairs["g"]["kinds"])
        self.assertEqual(pairs["f"]["kinds"], ["price"])
        self.assertEqual(pairs["f"]["pressure"], ["store"])
        self.assertEqual(pairs["f"]["priority"], "watch")
        d["weekly"].reverse()
        d["skus"].reverse()
        self.assertEqual(compare(d), result)

    def test_no_data_not_absence(self):
        d = fixture()
        d["comparison"]["products"]["b"]["parameters"]["P.form"]["raw"] = "-"
        d["roster"]["c"]["own"] = None
        self.assertEqual(lookup(compare(d))["b"]["unknown"], ["P.form"])
        self.assertEqual(lookup(compare(d))["c"]["priority"], "review")
        d["weekly"] = [r for r in d["weekly"] if r["model_code"] != "g"]
        self.assertEqual(compare(d)["pending"]["a"]["g"], "no_common_period")
        d["weekly"].append(d["weekly"][0])
        with self.assertRaises(ValueError):
            compare(d)

    def test_equal_options_then_market_traction(self):
        d = fixture()
        d["roster"]["g"]["own"] = False
        self.assertEqual(lookup(compare(d))["g"]["priority"], "key")
        d["markets"]["members"]["b"]["recent"]["units"] = 4
        pairs = lookup(compare(d))
        self.assertEqual(pairs["g"]["displaced_by"], ["b"])
        self.assertEqual(pairs["g"]["priority"], "compare")
        self.assertEqual(pairs["c"]["priority"], "repeated")

    def test_channel_crossing(self):
        d = fixture()
        for row in d["weekly"]:
            if row["model_code"] == "b":
                row["amount_cny"] = 105 if row["period_label"] == "1" else 95
        self.assertEqual(lookup(compare(d))["b"]["price_signal"], "alert")
        d["weekly"].extend([dict(model_code=k, period_label="2", channel="other", quantity_units=1,
                                 amount_cny=100) for k in "ab"])
        self.assertEqual(lookup(compare(d))["b"]["price_signal"], "observe")

    def test_sparse_segment_and_price_only(self):
        d = fixture()
        result = compare(d)
        self.assertIn("a", [e["sku"] for e in result["peers"]["f"]])
        self.assertEqual(lookup(result)["f"]["priority"], "watch")
        self.assertEqual(result["pending"]["c"]["f"], "price_only")
        self.assertFalse(any(e["price_signal"] == "alert" for e in result["peers"]["a"]))
        d["markets"]["members"]["f"]["capacity_band"] = 1
        self.assertEqual(compare(d)["pending"]["f"]["a"], "different_scale")

    def test_shared_source_nested_and_universal(self):
        d = fixture()
        x = d["purposes"]["products"]["c"]["links"]["x"]["evidence"][0]
        x.update(reason="y", refs=["y"])
        self.assertFalse(lookup(compare(d))["c"]["independent"])
        d = fixture()
        seg = d["purposes"]["segments"]["base"]
        seg["fields"]["y"]["lead"] = dict(skus=list("abcg"))
        self.assertFalse(lookup(compare(d))["c"]["independent"])
        seg["fields"]["y"]["extended"] = seg["total"]
        self.assertNotEqual(lookup(compare(d))["b"]["priority"], "key")

    def test_withdrawal_and_weak_evidence(self):
        d = fixture()
        original = lookup(compare(d))
        links = d["purposes"]["products"]["c"]["links"]
        del links["y"]
        partial = lookup(compare(d))
        self.assertEqual(partial["b"], original["b"])
        self.assertEqual(partial["c"]["shared"], ["x"])
        self.assertEqual(partial["c"]["priority"], "compare")
        links["x"]["level"] = "option"
        self.assertEqual(compare(d)["pending"]["a"]["c"], "option_only")
        links.clear()
        self.assertNotIn("c", lookup(compare(d)))

    def test_reject_mutations(self):
        d = fixture()
        g = compare(d)
        for change in (lambda x: x["peers"]["a"].pop(),
                       lambda x: x["reverse"]["b"].clear(),
                       lambda x: x["nodes"]["a"]["lead"]["x"][0]["refs"].clear(),
                       lambda x: lookup(x)["g"].update(priority="key"),
                       lambda x: lookup(x)["c"]["observed"][0].update(delta="20"),
                       lambda x: lookup(x)["b"].update(independent=[]),
                       lambda x: x.update(source="different")):
            fake = deepcopy(g)
            change(fake)
            with self.assertRaises(ValueError):
                peer_verify.verify(fake, d)

    def test_no_price_overlap_no_dynamic_upgrade(self):
        d = fixture()
        for r in d["weekly"]:
            if r["model_code"] == "f":
                r["amount_cny"] = 130
        self.assertEqual(compare(d)["pending"]["a"]["f"], "budget")
        d["config"]["market"].pop("boundary_gap")
        self.assertEqual(compare(d)["pending"]["a"]["f"], "budget")

    def test_approval_and_receipts(self):
        d = fixture()
        with TemporaryDirectory() as temp:
            ws = Path(temp)

            def register(agent, workspace, folder, run, phase, value, **kwargs):
                path = ws / (run + "-" + phase + ".json")
                write_state(path, value)
                return path

            def run(name, keys, pilot=None):
                plan = ws / name / "plan.json"
                plan.parent.mkdir()
                write_state(plan, dict(action=job.ACTION, run_id=name, skus=keys, pilot=pilot, facets=d["facets"],
                                       field_manifest_sha256="fields", field_plan_sha256="plan",
                                       program_sha256=job.program_hash()))
                with patch.object(job, "inputs", return_value=dict(d, skus=keys)), patch.object(
                        job, "submit", side_effect=register):
                    job.execute(plan, digest(plan), ws, ws)
                return plan.parent / "peers" / name / "manifest.json"

            with self.assertRaises(ValueError):
                run("early", d["skus"])
            manifest = run("pilot", d["skus"][:-1])
            review = ws / "review.json"
            write_state(review, dict(manifest=str(manifest), sha256=digest(manifest), reviewer="qa",
                                     checks=dict.fromkeys(job.CHECKS, True), decision="pass"))
            proof = dict(path=str(review), sha256=digest(review))
            self.assertTrue(run("full", d["skus"], proof).exists())
            write_state(ws / "pilot-ack.json", {})
            with self.assertRaises(ValueError):
                run("invalid", d["skus"], proof)
