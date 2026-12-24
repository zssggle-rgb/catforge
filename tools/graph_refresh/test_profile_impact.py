"""Synthetic categories and evidence. No network, credentials or model calls."""
import copy
import io
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tools.fact_graph.review import hash_of
from . import impact_source, profile_impact
from .engine import digest, write
from .impact_check import check
from .impact_source import Case, restored
from .profile_impact import assess
from .sources import fingerprints


def sample(**kw):
    claim = dict(slot=9, title="适合短途移动", description="轻巧便携，标准模式续航8小时", tag="")
    before = dict(sku="x", row_id=1, period="2026-04", claims=[claim], attributes={"mode": "A"})
    after = dict(before, row_id=17, claims=[dict(claim, tag="轻巧便携")])
    candidate = dict(anchor="x", peer="y", channel="online", market="B", confidence="candidate",
                     controls=[1, 2], evidence_id=hash_of([1, 2]))
    case = Case("x", ["manufacturer"], before, dict(profile=after), "A", "A",
                [dict(kind="battlefield", name="portable")], [["x", "z"], ["z", "x"]],
                {"waterproof": [9]}, [candidate],
                dict(through="26W12", positive=[12], observed=[12]), True,
                {"mode": {"label": "类型", "boundary": "限定用途"}})
    return replace(case, **kw)


def changed(market="B"):
    c = sample(market=market, changes=["attributes"])
    return replace(c, product=dict(profile=dict(c.before, attributes={"mode": "B"})))


def fresh():
    return sample(before=None, previous_market=None, memberships=[], previous_pairs=[], market="B",
                  changes=["eligibility", "positioning", "manufacturer"], restored=False)


PROOF = dict(period="26W12", category_code="C")


class ImpactTest(unittest.TestCase):
    def verified(self, case, action):
        prior = copy.deepcopy(case)
        row = assess(case)
        self.assertEqual(action, row["action"])
        check(PROOF, [case], [json.loads(json.dumps(row))])
        self.assertEqual(case, prior)
        return row

    def test_label_is_not_a_new_fact(self):
        case = sample()
        row = self.verified(case, "reuse")
        self.assertEqual(row["tasks"], ["provenance"])
        self.assertIn("no_new_claim_from_label", row["limits"])
        self.assertEqual(row["existing_directions"], [])
        case.after["claims"][0]["tag"] = "永久保障"
        self.verified(case, "review")
        case.after["claims"][0]["tag"] = "续航80小时"
        self.verified(case, "review")
        case.after["claims"][0]["tag"] = "续航8天"
        self.verified(case, "review")
        case.after["claims"][0]["tag"] = "续航8小时"
        self.verified(case, "reuse")
        case.after["claims"][0]["description"] = "换了整套资料"
        self.verified(case, "review")

    def test_no_automatic_transfer_across_document_or_market(self):
        for case in (sample(restored=False), sample(market=None), sample(market="Q"),
                     sample(changes=["positioning"]), sample(before=None), sample(previous_market=None)):
            self.verified(case, "review")
        c = sample()
        c.after["period"] = "2026-05"
        self.verified(c, "review")

    def test_market_migration_preserves_both_directions(self):
        c = changed()
        row = self.verified(c, "market_move")
        self.assertEqual(row["existing_directions"], [["x", "z"], ["z", "x"]])
        self.assertEqual(row["market_review"], ["A", "B"])
        self.assertIn("peer_ranks", row["tasks"])
        self.assertNotIn("five_groups", row["tasks"])
        c.candidates[0]["market"] = "A"
        with self.assertRaises(ValueError):
            check(PROOF, [c], [row])

    def test_local_evidence_does_not_expand_membership(self):
        c = changed("A")
        row = self.verified(c, "local_evidence")
        self.assertEqual(row["previous_topics"], ["portable"])
        self.assertNotIn("markets", row["tasks"])
        self.assertNotIn("peer_ranks", row["tasks"])
        c.after["attributes"]["mode"] = None
        self.assertIn("missing_is_unknown", self.verified(c, "local_evidence")["limits"])

    def test_first_profile_and_inactive_week(self):
        c = fresh()
        row = self.verified(c, "first_profile")
        self.assertIn("five_groups", row["tasks"])
        self.assertTrue(row["possible_directions"])
        self.assertEqual(row["field_review"], ["mode"])
        for observation, signal in (([], "unobserved"), ([12], "observed")):
            c = replace(c, availability=dict(through="26W12", positive=[], observed=observation))
            row = self.verified(c, "first_profile")
            self.assertEqual(row["sales_signal"], signal)
            self.assertFalse(row["possible_directions"])
            self.assertNotIn("peer_ranks", row["tasks"])
            self.assertIn("five_groups", row["tasks"])

    def test_check_disagrees_with_wrong_decisions(self):
        c = changed()
        for edit in (dict(existing_directions=[["x", "z"]]), dict(slots=[9]), dict(market_review=["B"]),
                     dict(action="reuse"), dict(review_status="approved"), dict(fields={}),
                     dict(tasks=["five_groups"]), dict(previous_topics=["waterproof"]),
                     dict(possible_directions=[]), dict(boundaries={}), dict(evidence_id="bad"),
                     dict(availability={}), dict(limits=[]), dict(document=["2026-04", 999]), dict(field_review=[]),
                     dict(confirmed_value="waterproof"), dict(screen_only={})):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                check(PROOF, [c], [dict(assess(c), **edit)])
        with self.assertRaises(ValueError):
            check(PROOF, [c], [])

    def test_prior_period_cannot_hide_behind_a_new_label(self):
        scope = dict(model_code="x", model_name="M", brand_name="Z", own=True, in_pool=False)
        rows = [dict(source="manufacturer", row=dict(model_code="x", data_period=f"2026-0{i}",
                     id=i, slot1_tag="", slot9_tag="", slot9_title="轻巧便携")) for i in (3, 4)]
        baseline = fingerprints([scope], rows)["x"]
        rows[1]["row"].update(slot9_tag="便携", id=15, updated_at="new")
        ref = [dict(period="2026-04", new=15, old=4)]
        args = scope, rows, ref, dict(sample().before, row_id=4), baseline, {9: {"tag": "slot9_tag"}}
        self.assertTrue(restored(*args))
        self.assertEqual(rows[1]["row"]["id"], 15)
        rows[0]["row"]["slot9_title"] = "changed"
        self.assertFalse(restored(*args))

    def test_readback_never_invokes_generator(self):
        with patch.object(profile_impact, "batches", return_value=[(PROOF, [sample()])]):
            args = Path("site"), Path("batch")
            report = profile_impact.report(*args)
            with patch.object(profile_impact, "assess", side_effect=AssertionError):
                self.assertEqual(report, profile_impact.report(*args, report))
                report["counts"] = {"first_profile": 1}
                with self.assertRaises(ValueError):
                    profile_impact.report(*args, report)

    def test_cli_only_prints_a_plan(self):
        with patch.object(sys, "argv", ["impact", "site", "batch"]), \
                patch.object(profile_impact, "batches", return_value=[]), \
                patch.object(sys, "stdout", new_callable=io.StringIO) as output:
            profile_impact.main()
            self.assertEqual(json.loads(output.getvalue())["review_status"], "pending")

    def test_missing_scope_is_fatal(self):
        with patch.object(impact_source, "pg", return_value=b"") as pg, self.assertRaises(ValueError):
            impact_source._readback({}, impact_source.configuration("TV"), "26W12", {"x": {}})
        self.assertIn("READ ONLY", pg.call_args.args[1])
        self.assertTrue(pg.call_args.args[1].strip().endswith("ROLLBACK;"))

    def test_sealed_batch_readback_and_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "run" / "TV"
            folder.mkdir(parents=True)
            live = root / "active"
            live.mkdir()
            cfg = impact_source.configuration("TV")
            scope = dict(category_code="TV", project_id=cfg.project, instance="fixture")
            roster = dict(scope, model_code="x", model_name="M", brand_name="B", version="v",
                          own=True, in_pool=False)
            old = [dict(source="attributes", row=dict(model_code="x", feature="A"))]
            material = [dict(source="attributes", row=dict(model_code="x", feature="B"))]
            write(root / "semantic.json", fingerprints([roster], old))
            base = digest(root / "semantic.json")
            case = changed()
            data = dict(case.product, model="M", brand="B", own=True, in_pool=False)
            delta = dict(x=["attributes"])
            write(root / "market", dict(spec_fields=["mode"], needs={}, base_markets=[
                dict(name=k, specs=[[k]], fields=[]) for k in ("A", "B")]))
            domain = dict(segmentation=dict(config_sha256=digest(root / "market")), ranks=[],
                          members=[dict(sku="x", name="A", kind="market")])
            evidence = dict(scope, pool=dict(profiles={"x": case.before}), domain=domain,
                            inventory=[dict(model_code="x", claims=[])])
            write(root / "pool.ev", evidence)
            active = dict(event="event", summary=dict(weeks=["26W12"], supplement_digest=hash_of(evidence)))
            write(root / "checkpoint.json", dict(TV=dict(input=tmp, semantic=base, event="event")))
            write(live / "own-choices.json", dict(status="approved", edges=[]))
            write(live / "fields.json", dict(scope, fields={}))
            write(live / "release.json", dict(scope=scope, field_dictionary="fields.json",
                                             own_choices_sha256=digest(live / "own-choices.json")))
            write(folder / "source-changes.json", dict(previous="event", baseline=base, references={},
                                                       incoming=fingerprints([roster], material)))
            write(folder / "review.json", dict(scope, changes=delta, exclusions={}, version="v",
                  membership_type="test", review_status="pending", period="26W12", profiles={"x": data},
                  memberships={"x": dict(market="B", spec=["B"], reason="claim_screening", fields={})},
                  candidates=[], previous=[]))
            review = dict(category="TV", previous="event", through="26W12", semantic={}, lost=0, pending=[],
                          pending_profiles=delta, review=digest(folder / "review.json"),
                          sources=digest(folder / "source-changes.json"))
            write(folder / "report.json", review)
            write(folder.parent / "reports.json", {"TV": review})
            config = root / "site"
            write(config, dict(state=tmp, graph=tmp, app=tmp, primary="TV", overrides={},
                               markets=dict(TV=str(root / "market"))))
            write(folder.parent / "result.json", dict(job="profiles", path=str(folder.parent),
                  status="unchanged", policy=digest(config)))
            records = [roster, *material, dict(model_code="x", **case.availability)]
            with patch.object(impact_source, "current", return_value=active), \
                    patch.object(impact_source, "_projections"), \
                    patch.object(impact_source, "pg", return_value=b"\n".join(json.dumps(x).encode()
                                                                              for x in records)):
                plan = profile_impact.report(config, folder.parent)
                self.assertEqual(plan["counts"], {"review": 1})  # Unexplained source field.
                active["event"] = "stale"
                with self.assertRaisesRegex(ValueError, "Stale"):
                    profile_impact.report(config, folder.parent)
