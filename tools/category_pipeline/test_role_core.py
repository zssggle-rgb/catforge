"""Small synthetic markets, masked peer rankings, gate and corruption tests."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import role_core as build
import role_core_check as audit
import role_core_order as job
import role_facts
from test_peer_tracking import compare, records
from test_role_facts import fixture, register


class TestRoles(TestCase):
    def setUp(self):
        raw = fixture()
        raw["topics"]["q"]["signals"] = [["P", "无"], ["Q", "A"]]
        self.keys = list("abcz")
        facts = role_facts.generate(raw, self.keys)
        ranks = dict(a=["b"], b=["a"], c=[], z=[])
        self.data = dict(facts=facts, pins={}, nodes=raw["nodes"], original=ranks, grouping={"Q"}, scope={})
        self.masks = {k: deepcopy(ranks) for k in facts["topics"]}

    def checked(self):
        graph = build.generate(self.data, self.keys, self.masks)
        audit.verify(graph, self.data, self.keys, self.masks)
        self.assertEqual(graph, build.generate(self.data, self.keys[::-1], self.masks))
        return graph["markets"]["m"]["fields"]["q"]

    def test_explicit_registration_and_absence(self):
        item = self.checked()
        same, other = item["config"]
        self.assertEqual([2, 3, 3], same["supply"]["sku_bounds"])
        self.assertEqual([2, 4, 4], same["supply"]["unit_bounds"])
        self.assertEqual("uncertain", same["supply"]["status"])
        self.assertEqual("segment_definition", other["supply"]["status"])
        self.assertEqual("specific_peers", item["focus"]["competition"])
        self.assertFalse(item["focus"]["market"]["core_candidate"])
        self.assertEqual(["e"], item["claim"]["unknown"])
        self.data["facts"]["index"]["a"]["conflicts"].append(dict(field="P"))
        reg = self.checked()["config"][0]
        self.assertEqual(["a"], reg["disputed"])
        self.assertEqual(["a", "e"], reg["supply"]["unknown"])

    def test_rank_dependent_and_corruption(self):
        self.masks["q"].update(a=[], b=[])
        self.assertEqual("rank_dependent", self.checked()["drivers"]["d"]["focus"]["competition"])
        for route, value in [("focus.retained", [["a", "b"]]), ("focus.market.core_candidate", True),
                             ("claim.status", "base_candidate"), ("claim.unknown", []), ("drivers", {}),
                             ("config", []), ("focus.arena.size", 3), ("focus.selling", True)]:
            graph = build.generate(self.data, self.keys, self.masks)
            row = graph["markets"]["m"]["fields"]["q"]
            for key in route.split(".")[:-1]:
                row = row[key]
            row[route.split(".")[-1]] = value
            with self.assertRaises(ValueError):
                audit.verify(graph, self.data, self.keys, self.masks)
        with self.assertRaises(ValueError):
            build.generate(self.data, ["a", "a"], self.masks)

    def test_perturbation_not_veto(self):
        ids = set("abcd")
        brands = {s: s for s in ids}
        index = {s: dict(market=dict(recent=dict(units=1))) for s in ids}
        total = dict(skus=sorted(ids), units=4)
        ranks = {s: sorted(ids - {s}) for s in ids}
        for leads, fragile in [(ids, []), (set("abc"), list("abc"))]:
            focus = build._focus(index, brands, ids, ids, leads, ranks, ranks)
            self.assertTrue(focus["market"]["core_candidate"])
            self.assertEqual(fragile, focus["market"]["sensitive_to"])
            independent = audit._entry(index, brands, total, ids, ids, leads, ranks, ranks, Counter(), "")
            self.assertEqual(focus, independent["focus"])
            self.assertEqual("base_candidate", independent["claim"]["status"])
        narrow = build._focus(index, brands, set("abcdefgh"), ids, ids, ranks, ranks)
        self.assertFalse(narrow["market"]["core_candidate"])
        self.assertTrue(narrow["arena"]["core_candidate"])
        self.assertEqual("mixed", build._base(index, brands, ids, set("ab"), set("cd"), 4)["status"])
        self.assertEqual("volume_unknown", build._base(index, brands, ids, ids, set(), None)["status"])
        brands.update(dict.fromkeys(ids, "x"))
        self.assertEqual("limited_brands", build._focus(index, brands, ids, ids, ids, ranks, ranks)["competition"])

    def test_rerank(self):
        data = records()
        nodes = compare(data)["nodes"]
        snapshot = deepcopy((data, nodes))
        masks = job.rankings(dict(facts=dict(topics={"x": {}}), ranking=data, nodes=nodes))
        self.assertEqual(set(nodes), set(masks["x"]))
        self.assertEqual(snapshot, (data, nodes))
        tracking = build.rerank(data, nodes, "x")
        tracking["main"]["a"] = []
        with self.assertRaises(ValueError):
            audit.check_mask(data, nodes, "x", tracking)

    def test_source_pins_and_review(self):
        with TemporaryDirectory() as tmp, patch.object(job.upstream, "inputs") as load, \
                patch.object(job.upstream.audit, "verify", return_value={}), \
                patch.object(job.peer_order, "inputs", return_value=dict(scope={}, pin="fields")):
            ws = Path(tmp)
            raw = fixture()
            raw.update(source=dict(peers="rank", purposes="fields"), pin=dict(periods=[]))
            raw["market"].update(spec_fields=["form"], capacity_field="size")
            load.return_value = raw

            def ref(name, payload):
                path = ws / (name + ".json")
                return dict(plan=str(path), plan_sha256=job.seal(path, payload))

            peer = ref("peers", dict(program_sha256=job.peer_order.program_hash()))
            evidence = ref("evidence", dict(peer_plan=peer["plan"], peer_plan_sha256=peer["plan_sha256"],
                                            peer_manifest_sha256="rank"))
            reason = ref("reason", evidence)
            previous = job.upstream.program_hash()
            cfg = ref("prior", dict(reason, action=job.upstream.ACTION, program_sha256=previous,
                                    skus=self.keys, run_id="test"))
            folder = ws / "facts" / "test"
            folder.mkdir(parents=True)
            order = dict(action=job.upstream.ACTION, stage="full", count=4, run_id="test",
                         plan_sha256=cfg["plan_sha256"])
            files = dict(graph=job.seal(folder / "graph.json", self.data["facts"]))
            manifest = folder / "manifest.json"
            sha = job.seal(manifest, dict(order=order, status="candidate", files=files, counts={}, scope={},
                                          program_sha256=previous, source=raw["pins"], skus=self.keys))
            job.seal(ws / "test-order.json", order)
            job.seal(ws / "test-ack.json", job.receipt(order, sha))
            proof = dict(sha256=sha, manifest=str(manifest), decision="pass", reviewer="tester",
                         checks=dict.fromkeys(job.upstream.CHECKS, True))
            cfg.update(manifest_sha256=sha, review_sha256=job.seal(ws / "independent.json", proof))
            self.assertEqual({"P.size", "P.form"}, job.inputs(cfg, ws)["grouping"])
            raw["source"]["peers"] = "changed"
            with self.assertRaisesRegex(ValueError, "竞品版本"):
                job.inputs(cfg, ws)

    def test_gate_and_signed_cache(self):
        with TemporaryDirectory() as tmp, patch.object(job, "inputs", return_value=self.data), \
                patch.object(job, "submit", register), patch.object(job, "rankings", return_value=self.masks) as run:
            ws = Path(tmp)

            def launch(name, keys, proof=None):
                plan = ws / name / "plan.json"
                plan.parent.mkdir()
                sha = job.seal(plan, dict(action=job.ACTION, run_id=name, skus=keys, commit="abc",
                                         program_sha256=job.program_hash(), pilot=proof))
                job.execute(plan, sha, None, ws)
                return plan.parent / "roles" / name / "manifest.json"

            with self.assertRaisesRegex(ValueError, "先独立"):
                launch("blocked", self.keys)
            pilot = launch("pilot", ["a", "b"])
            path = ws / "check.json"
            sha = job.seal(path, dict(decision="pass", reviewer="independent", manifest=str(pilot),
                                      sha256=job.digest(pilot), checks=dict.fromkeys(job.CHECKS, True)))
            proof = dict(path=str(path), sha256=sha)
            result = launch("full", self.keys, proof)
            self.assertEqual(4, job.read(result)["counts"]["products"])
            run.assert_called_once()
            (pilot.parent / "masks.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "摘要"):
                launch("tamper", self.keys, proof)
