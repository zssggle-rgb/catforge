"""Non-appliance fixtures. No authentication, model or service dependency."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import category_snapshot as builder
import snapshot_check as check
import snapshot_order as job
from run import digest, write_state
from snapshot_sources import Sources, recheck


def sample(root):
    scope = dict(project_id="factory", category_code="portable", version="1")
    accepted, profiles, roster, members = {}, {}, {}, {}
    for s in "abc":
        identity = dict(scope, sku=s, model=s, brand=s)
        roster[s] = dict(own=s == "a")
        members[s] = dict(segment=None, semantic=True)
        profiles[s] = dict(identity=identity, source_sha256=s, market=members[s], cards={}, fields={}, reasons={},
                           conflicts=[], held_links={}, unassigned=dict(reasons=[]), sources={}, audiences={},
                           passages={}, standards={})
        document = dict(identity=identity, source_sha256=s, provenance=dict(state="complete"), passages={},
                        groups=dict(facts=dict(value=dict(source_slots={})), reasons=dict(value=dict(whole={}), view={}),
                                    product={}, links=dict(value=dict(held=[]), unpaired=[])))
        path = root / ("sku-" + s + ".json")
        write_state(path, document)
        accepted[s] = dict(sha256=digest(path), state="complete")
    roster["z"] = dict(own=False)
    members["z"] = dict(semantic=False, segment=None)
    intake = dict(accepted=accepted, excluded={"z": "review"})
    file = root / "manifest.json"
    write_state(file, intake)
    assets = {"intake": dict(manifest=str(file), sha256=digest(file), run="a", program="p", files={})}
    periods = dict(history=["20W01"], recent=["20W01"], channels=["retail"])
    supply = dict(groups={"spec": dict(items=profiles, checks={"x": dict(decision="watch")})})
    sections = {s: {} for s in profiles}
    items = {s: dict(main=[], segment=None, links={}, peers={}) for s in profiles}
    return Sources(scope, assets, dict(profiles=profiles, comparisons=sections, catalogue={}, topics={}), supply,
                   intake, roster, dict(members=members, periods=periods), dict(products=items, topics={}, segments={}),
                   dict(tracking=dict(main={s: [] for s in items}, tracked_by={})),
                   dict(index=profiles, topics={}, drivers={}, markets={}), dict(products=items, markets={}),
                   dict(products=items), 0, {s: [] for s in profiles})


def submit(agent, workspace, folder, name, phase, payload, **kwargs):
    target = workspace / (name + "-" + phase + ".json")
    write_state(target, payload)
    return target


class SnapshotTests(TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.data = sample(self.root)

    def test_unknown_preserved_and_order_invariant(self):
        graph = builder.build(self.data, list("abc"))
        self.assertEqual(graph, builder.build(self.data, list("cba")))
        self.assertEqual(graph["coverage"]["market_only"], ["z"])
        self.assertEqual(graph["supply_reviews"], {"spec": {"x": "watch"}})
        stats = check.verify(graph, self.data, list("abc"))
        self.assertEqual((stats["unplaced"], stats["no_main"]), (3, 3))
        for keys in ([], ["a", "a"], ["z"]):
            with self.assertRaises(ValueError):
                check.verify(graph, self.data, keys)

    def test_mixed_sources_and_invented_results(self):
        initial = builder.build(self.data, ["a", "b"])
        for keys, value in [
            (["scope", "project_id"], "other"), (["edition"], "old"),
            (["periods", "daily_quotes"], "2030-01-01"), (["coverage", "market_only"], []),
            (["products", "a", "incoming"], ["b"]), (["products", "a", "source"], "b"),
            (["products", "a", "profile_state"], "partial"), (["products", "a", "market"], "invented"),
            (["supply_reviews", "spec", "x"], "candidate"), (["review_status"], "approved"),
        ]:
            graph = deepcopy(initial)
            target = graph
            for k in keys[:-1]:
                target = target[k]
            target[keys[-1]] = value
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                check.verify(graph, self.data, ["a", "b"])

    def test_replaced_input_is_rejected(self):
        recheck(self.data.assets)
        write_state(self.root / "manifest.json", {"new": True})
        with self.assertRaises(ValueError):
            recheck(self.data.assets)

    def test_gate_and_sealed_readback(self):
        cfg = dict(action=job.ACTION, run_id="trial", commit="test", program_sha256=job.program_hash(),
                   accepted={"path": "unused"}, skus=["a", "b"])

        def run(plan):
            path = self.root / plan["run_id"] / "plan.json"
            path.parent.mkdir(exist_ok=True)
            write_state(path, plan)
            with patch.object(job.snapshot_sources, "load", return_value=self.data), patch.object(job, "submit", submit):
                job.execute(path, digest(path), None, self.root)
                target = path.parent / "snapshots" / plan["run_id"] / "manifest.json"
                job.readback(target, digest(target), self.root)
                return target

        manifest = run(cfg)
        full = dict(cfg, run_id="rest", skus=list("abc"))
        with self.assertRaises(ValueError):
            run(full)
        p = self.root / "proof.json"
        proof = dict(manifest=str(manifest), sha256=digest(manifest), decision="pass", reviewer="qa",
                     checks={k: True for k in job.CHECKS})
        write_state(p, proof)
        full["pilot"] = dict(path=str(p), sha256=digest(p))
        with self.assertRaises(ValueError):
            run(dict(full, commit="other"))
        completed = run(full)
        write_state(completed.parent / "graph.json", {})
        with self.assertRaises(ValueError):
            job.readback(completed, digest(completed), self.root, self.data)
        write_state(p, dict(proof, checks={}))
        with self.assertRaises(ValueError):
            run(dict(full, pilot=dict(path=str(p), sha256=digest(p))))
