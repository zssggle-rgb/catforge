"""Non-appliance fixtures. No authentication, model or service dependency."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import category_snapshot as builder
import snapshot_check as check
import snapshot_order as job
import snapshot_sources as sources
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
    def test_declared_measurements_preserve_both_sources_and_conditions(self):
        rate = dict(left=["a", "2"], right=["b", "3"], unit="h", subject="续航",
                    status="conditions_unverified")
        answer = dict(basis="reported", left_refs=["a"], right_refs=["b"], rates=[rate])
        row = dict(basis="reported", refs=["b"])
        left, right = {"a": {}}, {"b": {}, "c": {}}
        self.assertEqual(check._check_reading(row, answer, left, right), "reported")
        for change in (dict(rates=[]), dict(left_refs=[]), dict(rates=[dict(rate, status="verified")]),
                       dict(rates=[dict(rate, right=["c", "2"])]), dict(rates=[dict(rate, unit="")])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check._check_reading(row, dict(answer, **change), left, right)
        for a, b in (({}, right), (left, {})):
            with self.assertRaises(ValueError):
                check._check_reading(row, answer, a, b)
        with self.assertRaises(ValueError):
            check._check_reading(dict(row, basis="topic"), dict(answer, basis="topic"), left, right)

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

    def test_unpublished_verified_ledger_identity_is_the_pinned_manifest(self):
        target = self.root / "source.json"

        def asset(source, kind="metrics"):
            write_state(target, source)
            return sources._raw_asset({kind: str(target), kind + "_sha256": digest(target)}, kind)

        candidate = dict(status="verified", published=False)
        record = asset(candidate)
        self.assertEqual(record["run"], "verified-" + digest(target))
        self.assertNotEqual(asset(dict(candidate, revision=2))["run"], record["run"])
        self.assertEqual(asset(dict(event="event1", published=True))["run"], "event1")
        for source in (dict(candidate, published=True), dict(candidate, status="pending"), {}):
            with self.assertRaises(ValueError):
                asset(source)
        with self.assertRaises(ValueError):
            asset(candidate, "facts")

    def test_resolve_pinned_lineage_without_selecting_old_outputs(self):
        # Use disjoint source roots. Only the individual stage validators are doubled.
        data = self.data
        keys = sorted(data.roster.keys() - {"z"})
        docs = {s: sources.read(self.root / ("sku-" + s + ".json")) for s in keys}
        intake = self.root / "intake" / "a" / "manifest.json"
        intake.parent.mkdir(parents=True)
        write_state(intake, dict(data.intake, order=dict(run_id="a", program_sha256="test")))
        for name in ("facts", "metrics"):
            write_state(self.root / name, {"batch_key": name})

        def stage(name, params):
            root = self.root / ("test-" + name)
            folder = root / name / "r"
            folder.mkdir(parents=True)
            plan = root / "plan.json"
            program = sources.supply.program_hash() if name == "emerging" else "v"
            write_state(plan, dict(params, action=name, program_sha256=program, commit="sandbox", skus=keys,
                                   run_id="r"))
            files = {}
            for part in (("values", "markets", "peers") if name == "chain" else ("graph",)):
                target = folder / (part + ".json")
                write_state(target, {"layer": name + "/" + part})
                files[part] = digest(target)
            order = dict(action=name, stage="full", run_id="r", plan_sha256=digest(plan))
            path = folder / "manifest.json"
            report = dict(order=order, files=files, scope=data.scope, status="candidate", skus=keys, counts={},
                          program_sha256=program, commit="sandbox", source={})
            write_state(path, report)
            return path, report, plan

        claim, _, _ = stage("claims", {})
        cfg = dict(claims_manifest=str(claim), claims_sha256=digest(claim),
                   manifest=str(intake), manifest_sha256=digest(intake))
        for link, name in reversed(sources.PARENTS):
            if name == "chain":
                for key in ("facts", "metrics"):
                    cfg[key] = str(self.root / key)
                    cfg[key + "_sha256"] = digest(self.root / key)
            path, _, plan = stage(name, cfg)
            label = {"needs": "report", "field_plan": "field_manifest", "peer_plan": "peer_manifest",
                     "evidence_plan": "evidence_manifest"}.get(link, "manifest")
            cfg = {link: str(plan), link + "_sha256": digest(plan), label + "_sha256": digest(path)}

        def reference(path):
            dest = path.parents[2] / "proof.json"
            write_state(dest, dict(manifest=str(path), sha256=digest(path)))
            return dict(path=str(dest), sha256=digest(dest))

        basis, _, _ = stage("basis", cfg)
        end, ticket, _ = stage("emerging", dict(basis=reference(basis)))
        ref = reference(end)
        prior = dict(basis=data.basis, pins={}, scope=data.scope, weekly=[])
        with patch.object(sources.supply, "_accepted", return_value=(ticket, dict(anchors=keys), end)), \
                patch.object(sources.supply, "inputs", return_value=prior), \
                patch.object(sources.supply.audit, "verify", return_value={}), \
                patch.object(sources.chain_inputs, "load", return_value=dict(prior, docs=docs, roster=data.roster)), \
                patch.object(sources.segment_verify, "verify"):
            result = sources.load(ref, self.root)
            self.assertEqual(result.peers, {"layer": "peers/graph"})
            self.assertEqual(set(result.assets["chain"]["files"]), {"values", "markets"})
            write_state(self.root / "test-chain" / "chain" / "r" / "peers.json", {})
            self.assertEqual(sources.load(ref, self.root).edition(), result.edition())
            write_state(self.root / "test-peers" / "peers" / "r" / "graph.json", {})
            with self.assertRaises(ValueError):
                sources.load(ref, self.root)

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
