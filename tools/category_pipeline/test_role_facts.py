"""Synthetic products and local dispatch doubles. No model or network."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import role_facts as builder
import role_facts_check as audit
import role_facts_order as job
from field_markets import totals
from test_reason_comparison import sample


def fixture():
    data = sample()
    data.update(pins={"batch": "b"}, reviews={}, topics={"q": {}, "empty": {}})
    data["graph"].update(drivers={"d": {"name": "便携"}}, benefits={"products": {}})
    for s, p in data["graph"]["products"].items():
        m = data["members"][s]
        m["recent"] = dict(units=1, amount="12.00")
        p.update(identity=dict(sku=s, brand=data["nodes"][s]["brand"]), segment=m["segment"],
                 questions={}, fields={"q": dict(active=["h"], level="lead",
                                                paths={"d": dict(basis="standard", standards=["r"], reasons=["h"])})},
                 parameters={"P": dict(raw="无"), "Q": dict(raw="-")})
        data["graph"]["benefits"]["products"][s] = dict(fields={})
        data["reviews"][s] = dict(pool={}, reasons={}, counterexamples={})
    data["members"]["e"] = dict(segment="m", recent=dict(units=2, amount="4.00"))
    data["purposes"] = dict(segments={m: dict(name=m, total=totals(keys, data["members"]))
                                      for m, keys in [("m", "abe"), ("n", "c")]})
    data["main"]["b"] = [dict(sku="a", rank=1)]
    for s, t in [("a", "b"), ("b", "a")]:
        trial = dict(prior=["d"], slots=["x"], challenge=[], business="待核" if s == "a" else "收窄",
                     review=dict(excerpt="续航", right=["r"], action="保留"))
        data["reviews"][s].update(pool={t: dict(rank=1)}, reasons=dict(h=dict(role="核心", trials={t: trial})))
    return data


def register(agent, workspace, folder, run, phase, payload, **kwargs):
    path = workspace / (run + "-" + phase + ".json")
    job.seal(path, payload)
    return path


class TestFacts(TestCase):
    def setUp(self):
        self.data = fixture()
        self.keys = list("abcz")

    def build(self):
        g = builder.generate(self.data, self.keys)
        self.counts = audit.verify(g, self.data, self.keys)
        return g

    def test_partial_direction_and_market_total(self):
        g = self.build()
        m = g["markets"]["m"]
        self.assertEqual((4, 2), (m["total"]["units"], m["profiled"]["units"]))
        self.assertEqual(["e"], m["market_only"])
        self.assertEqual(["z"], g["unplaced"])
        self.assertEqual({"P": {"无": ["a", "b"]}}, m["parameters"])
        self.assertEqual(1, self.counts["pairs"])
        self.assertEqual(0, self.counts["stable_brand"])
        self.assertEqual(2, len(m["fields"]["q"]["drivers"]["d"]["pairs"][0]["directions"]))
        self.assertIsNone(g["products"]["a"]["comparisons"]["b"]["reasons"]["h"]["quote"])
        self.assertEqual("续航", g["products"]["b"]["comparisons"]["a"]["reasons"]["h"]["quote"])
        self.assertNotIn("other", g["index"]["a"]["passages"])
        self.assertEqual(g, builder.generate(self.data, self.keys[::-1]))

    def test_missing_evidence_keeps_parent(self):
        self.data["graph"]["products"]["a"]["fields"]["q"]["paths"]["d"]["basis"] = "supplement"
        field = self.build()["markets"]["m"]["fields"]["q"]
        self.assertEqual(["a", "b"], field["active"]["skus"])
        self.assertEqual([["a", "b"]], field["pairs"])
        self.assertEqual([], field["drivers"]["d"]["pairs"])
        self.assertEqual(1, self.counts["ungrounded"])

    def test_unlinked_and_unknown(self):
        self.data["graph"]["products"]["b"]["fields"]["q"].update(active=[], level="review", paths={})
        self.data["members"]["c"]["recent"]["units"] = None
        self.data["purposes"]["segments"]["n"]["total"].update(price=None, units=None)
        g = self.build()
        self.assertEqual(["b"], g["markets"]["m"]["fields"]["q"]["review"])
        self.assertIsNone(g["markets"]["n"]["profiled"]["units"])
        for keys in ([], ["a", "a"], ["e"]):
            with self.assertRaises(ValueError):
                builder.generate(self.data, keys)

    def test_same_brand_no_competition(self):
        self.data["nodes"]["b"]["brand"] = self.data["graph"]["products"]["b"]["identity"]["brand"] = "A"
        self.assertFalse(self.build()["markets"]["m"]["fields"]["q"]["pairs"])
        self.assertEqual(0, self.counts["paired"])

    def test_market_display_uses_profile_after_identity_check(self):
        baseline = self.build()
        self.data["nodes"]["b"]["brand"] = " ｂ "
        self.assertEqual(self.build(), baseline)
        self.data["nodes"]["b"]["brand"] = "A"
        with self.assertRaisesRegex(ValueError, "品牌身份"):
            audit.verify(baseline, self.data, self.keys)

    def test_case_variant_cannot_create_a_competing_brand(self):
        self.data["graph"]["products"]["b"]["identity"]["brand"] = "A"
        self.data["nodes"]["b"]["brand"] = "a"
        market = self.build()["markets"]["m"]
        self.assertEqual(market["brands"], ["A"])
        self.assertEqual(market["fields"]["q"]["pairs"], [])

    def test_target_only_neighbour_is_not_proof(self):
        graph = self.data["graph"]["products"]
        del graph["a"]["fields"]["q"]
        graph["b"]["passages"]["extra"] = dict(slot="x", text="重量", evidence_id="b")
        graph["b"]["questions"]["k"] = dict(refs=["extra", "other"])
        self.data["docs"]["b"]["passages"]["extra"] = ("x", "重量")
        out = self.build()
        target = out["products"]["a"]["comparisons"]["b"]
        self.assertEqual(["q"], target["target_only"])
        self.assertFalse(target["shared"])
        self.assertIsNone(target["reasons"]["h"]["quote"])
        ctx = out["index"]["b"]["context"]["q"]
        self.assertEqual({"extra": ["k"]}, ctx["standard_leads"])
        ctx["reason_refs"].append("extra")
        with self.assertRaises(ValueError):
            audit.verify(out, self.data, self.keys)

    def test_mutations_fail(self):
        graph = self.build()
        for path, val in [
            ("scope", {"version": "other"}), ("roles", True), ("markets.m.total.units", 2),
            ("markets.m.fields.q.pairs", []), ("markets.m.fields.q.drivers.d.promoted", {}),
            ("markets.m.fields.q.drivers.d.sensitivity.without_top", 7), ("index.a.passages.r.text", "wrong"),
            ("products.a.comparisons.b.relation.rank", 2), ("products.a.comparisons.b.reasons.h.quote", "续航"),
            ("products.b.comparisons.a.reasons.h.state", "保留"), ("markets.m.parameters", {}),
        ]:
            copy = deepcopy(graph)
            target = copy
            for part in path.split(".")[:-1]:
                target = target[part]
            target[path.split(".")[-1]] = val
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.verify(copy, self.data, self.keys)

    def test_sealed_upstream_and_mismatched_version(self):
        data = self.data
        ws_name = "baseline"
        with TemporaryDirectory() as tmp, patch.object(job.upstream, "inputs", return_value=data), \
                patch.object(job.upstream.audit, "verify", return_value={}):
            ws = Path(tmp)
            plan = ws / "plan.json"
            sha = job.seal(plan, dict(run_id=ws_name, program_sha256=job.upstream.program_hash(),
                                      action=job.upstream.ACTION, skus=self.keys))
            order = dict(run_id=ws_name, action=job.upstream.ACTION, plan_sha256=sha, stage="full", count=4)
            folder = ws / "comparisons" / ws_name
            folder.mkdir(parents=True)
            graph = dict(schema="reason-comparison-v2", products=data["reviews"])
            files = dict(graph=job.seal(folder / "graph.json", graph), votes=job.seal(folder / "votes.json", []))
            report = dict(order=order, status="candidate", files=files, scope=data["scope"], counts={},
                          source=data["pin"], skus=self.keys)
            checksum = job.seal(folder / "manifest.json", report)
            job.seal(ws / "baseline-order.json", order)
            job.seal(ws / "baseline-ack.json", job.receipt(order, checksum))
            cfg = dict(plan=str(plan), plan_sha256=sha, manifest_sha256=checksum)
            data["source"] = {}
            self.assertEqual(job.inputs(cfg, ws)["pins"]["comparisons"], files["graph"])
            data["scope"] = {"version": "other"}
            with self.assertRaisesRegex(ValueError, "范围"):
                job.inputs(cfg, ws)

    def test_gate(self):
        with TemporaryDirectory() as tmp, patch.object(job, "inputs", return_value=self.data), \
                patch.object(job, "submit", register):
            ws = Path(tmp)

            def run(name, keys, proof=None):
                plan = ws / name / "plan.json"
                plan.parent.mkdir()
                sha = job.seal(plan, dict(action=job.ACTION, run_id=name, skus=keys, commit="abc",
                                         program_sha256=job.program_hash(), pilot=proof))
                job.execute(plan, sha, None, ws)
                return plan.parent / "facts" / name / "manifest.json"

            with self.assertRaisesRegex(ValueError, "先独立"):
                run("blocked", self.keys)
            pilot = run("pilot", ["a", "b"])
            path = ws / "check.json"
            sha = job.seal(path, dict(decision="pass", reviewer="test", manifest=str(pilot),
                                      sha256=job.digest(pilot), checks=dict.fromkeys(job.CHECKS, True)))
            proof = dict(path=str(path), sha256=sha)
            result = run("full", self.keys, proof)
            self.assertEqual(4, job.read(result)["counts"]["products"])
            (pilot.parent / "graph.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "摘要"):
                run("corrupt", self.keys, proof)
