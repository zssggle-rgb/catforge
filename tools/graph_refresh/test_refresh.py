import asyncio
import copy
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import configuration, read_extract
from tools.metric_graph.test_sources import example
from . import candidates, engine, release, screen_check, sources, verify
from .__main__ import run


def source(row_id, day, hour="10", price="100"):
    return dict(id=row_id, day=day, hour=hour, source="market_order", page=price, written="test")


def baseline():
    record = dict(project_id="p", category_code="TV", weeks=["26W01"], roster={"A": [True, True]},
                  definitions={"x": 1}, no_units=[], missing={}, weekly=dict(quarantined=0, groups=1),
                  sources={name: dict(days=["2026-01-01"]) for name in
                           "checker market_order scope attributes identity manufacturer profiles members product ranks voc voc_scope".split()})
    before = dict(event="a", summary=record)
    report = dict(category="TV", previous="a", update=True, pending=[], lost=0, semantic={}, through="26W01")
    checked = dict(previous="a", audit_sha256=hash_of(record), summary=copy.deepcopy(record))
    policy = dict(scope="routine_facts", review_status="approved", reference="test", reviewer="policy")
    return policy, before, checked, report


class Refresh(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_common_and_gap(self):
        full = {"a": 100, "b": 100}
        counts = dict(x={"26W01": full, "26W02": full, "26W03": full},
                      y={"26W01": full, "26W02": dict(a=90, b=12)})
        def run():
            return sources.common(counts, {k: list(full) for k in counts}, "26W01", date(2026, 1, 13), .7)
        self.assertEqual(run(), ("26W01", dict(x="26W02", y="26W01")))
        counts["y"]["26W02"] = full
        self.assertEqual(run()[0], "26W02")
        counts["y"]["26W01"] = {"a": 100}
        self.assertRaises(ValueError, run)

    def test_late_prices(self):
        days = sources.price_days(date(2026, 1, 9), 7, "2026-01-01")
        self.assertEqual(len(days), 8)
        d = days[-1]
        original = [source(1, d), source(2, d, "20"), dict(source(3, d), source="checker")]
        merged, missing, delta = sources.merge_daily(original, original[1:], [d], .7)
        self.assertEqual(missing, [["market_order", d]])
        self.assertEqual(len(merged), 3)
        self.assertFalse(delta)
        updated = [dict(r, written="tomorrow", id=r["id"] + 5) for r in original]
        self.assertFalse(sources.merge_daily(original, updated, [d], .7)[2])
        updated[0]["page"] = "99"
        replay, _, delta = sources.merge_daily(original, updated, [d], .7)
        self.assertEqual(delta, [["market_order", d]])
        self.assertFalse(sources.merge_daily(replay, updated, [d], .7)[2])
        self.assertRaises(ValueError, sources.merge_daily, original, updated + updated, [d], .7)

    def test_scope_and_material(self):
        roster = [dict(model_code="A", model_name="M", brand_name="B", in_pool=True, own=False)]
        row = dict(model_code="A", write_time="x")
        src = [dict(source="attributes", row=row), dict(source="manufacturer",
               row=dict(model_code="A", id=1, slot1_title="定位", slot4_title="卖点"))]
        old = sources.fingerprints(roster, src)
        row["write_time"] = "y"
        self.assertEqual(old, sources.fingerprints(roster, src))
        src[1]["row"]["slot1_title"] = "change"
        self.assertEqual(candidates.impact(old, sources.fingerprints(roster, src)), {"A": ["positioning"]})
        src[1]["row"]["slot4_title"] = "changed"
        roster[0]["own"] = True
        new = sources.fingerprints(roster, src)
        self.assertEqual(candidates.impact(old, new)["A"], ["manufacturer", "positioning", "scope"])
        self.assertEqual(candidates.impact({}, new), {"A": ["entered"]})
        self.assertEqual(candidates.impact(old, {}), {"A": ["exited"]})

    def test_snapshot(self):
        cfg = configuration("TV")
        raw = b"".join((json.dumps(r) + "\n").encode() for r in example(cfg))
        with patch.object(sources, "pg", return_value=raw + b'{"source":"attributes"}\n{"sku":"s"}\n') as pg:
            sources.snapshot({}, cfg, "26W02", self.root)
            self.assertIn('"slot1_title"', pg.call_args.args[1])
            self.assertEqual(pg.call_args.args[1].count("BEGIN "), 1)
        f = read_extract(self.root / "raw", cfg)
        self.assertEqual(engine.compare_weekly(f, f), ([], []))
        later = copy.deepcopy(f)
        later.controls[0]["units"] = 3
        later.controls.pop()
        delta, lost = engine.compare_weekly(f, later)
        self.assertEqual((len(delta), len(lost)), (2, 1))
        self.assertEqual(candidates.prices(f)["A", "平台电商"][0], 3000)
        site = dict(state=str(self.root), channels=["平台电商"])
        with patch.object(sources, "pg", return_value=raw):
            self.assertRaises(ValueError, sources.hold_weeks, site, cfg, "26W01", "26W02")
            self.assertIsNone(sources.hold_weeks(site, cfg, "26W01", "26W01"))

    def test_market_relations(self):
        cfg = configuration("TV")
        file = self.root / "raw"
        file.write_text("".join(json.dumps(r) + "\n" for r in example(cfg)))
        frozen = read_extract(file, cfg)
        products = {k: dict(brand=k, own=k == "A", in_pool=True, profile=dict(attributes=dict(kind="T"),
                    claims=[dict(slot=4, title="节能")])) for k in ("A", "X")}
        basis = dict(channels=["平台电商"], cuts={"M": [3500]}, labels={"M": ["low", "high"]})
        domain = dict(members=[], segmentation=basis)
        rules = dict(spec_fields=["kind"], capacity_field="capacity", broad_values=[], price_gap=.2,
                     boundary_gap=.1, base_markets=[dict(name="M", specs=[["T"]],
                     fields=[dict(name="E", needs=["energy"])])], needs={"energy": dict(point="节能")})
        def evaluate(overrides):
            packet = candidates.review(cfg, frozen, products, {}, {"X": ["entered"]}, domain, rules, overrides, [])
            candidates.verify_review(packet, products)
            return packet
        packet = evaluate([])
        edge, = packet["candidates"]
        self.assertEqual((edge["anchor"], edge["peer"], edge["shared"]), ("A", "X", []))
        edge["shared"] = ["M · E"]
        self.assertRaises(ValueError, candidates.verify_review, packet, products)
        edge["shared"] = []
        edge["peer"] = "A"
        self.assertRaises(ValueError, candidates.verify_review, packet, products)
        packet = evaluate([dict(when={"kind": "T"}, market="custom", compare_actual=True)])
        self.assertEqual(packet["candidates"][0]["match"], "按实价比较")
        self.assertNotIn("custom", basis["cuts"])
        products["X"]["in_pool"] = False
        self.assertFalse(evaluate([])["candidates"])
        products["X"]["in_pool"] = True
        products["A"]["own"] = False
        packet = evaluate([])
        self.assertEqual({(e["anchor"], e["peer"]) for e in packet["candidates"]}, {("A", "X"), ("X", "A")})
        packet["candidates"].pop()
        self.assertRaises(ValueError, screen_check.verify, packet, frozen, products, domain, rules, [], [])
        frozen.controls[:] = [r for r in frozen.controls if r["model_code"] != "X" or int(r["week"]) == 1]
        stale = evaluate([])
        self.assertEqual(stale["activity"]["X"]["平台电商"]["period"], "26W01")
        self.assertFalse(stale["candidates"])
        stale["activity"]["X"]["平台电商"]["period"] = "26W02"
        self.assertRaises(ValueError, screen_check.verify, stale, frozen, products, domain, rules, [], [])

    def test_external_policy(self):
        policy, before, checked, report = baseline()
        self.assertEqual(release.authorize(policy, before, checked, report)["previous"], "a")
        for field in ("pending", "semantic", "lost"):
            self.assertRaises(ValueError, release.authorize, policy, before, checked, dict(report, **{field: 1}))
        for key in ("checker", "scope", "attributes", "manufacturer", "profiles", "identity", "ranks", "members"):
            bad = copy.deepcopy(checked)
            bad["summary"]["sources"][key]["days"] = []
            bad["audit_sha256"] = hash_of(bad["summary"])
            self.assertRaises(ValueError, release.authorize, policy, before, bad, report)
        self.assertRaises(ValueError, release.authorize, policy, before, dict(checked, previous="x"), report)

    def test_atomic_copy_and_lock(self):
        r = self.root
        release.atomic(r / "a", {"test": 1})
        release.link(r / "entry", "a")
        self.assertEqual(sources.read(r / "entry"), {"test": 1})
        import os
        release.install(r / "a", r / "b", os.getgid())
        self.assertRaises(ValueError, release.install, r / "a", r / "b", os.getgid())
        release.link(r / "entry", "b")
        self.assertEqual((r / "entry").resolve(), r / "b")
        with release.locked(dict(graph=str(r), markets={})):
            with self.assertRaises(BlockingIOError), release.locked(dict(graph=str(r), markets={})):
                pass
        self.assertRaises(ValueError, release.plans, dict(category="X", additional_categories=[dict(category="X")]))

    def test_approval_checks_original_fingerprints_and_pending_material(self):
        policy, before, audit, report = baseline()
        site = dict(state=str(self.root), graph=str(self.root), approval=policy)
        for name in ("review.json", "semantic.json", "source-changes.json"):
            engine.write(self.root / name, {"sample": name})
        engine.write(self.root / "audit.json", audit)
        engine.write(self.root / "checkpoint.json", dict(TV=dict(event=before["event"],
                     semantic=engine.digest(self.root / "semantic.json"))))
        report.update(sources=engine.digest(self.root / "source-changes.json"),
                      review=engine.digest(self.root / "review.json"), pending_profiles={"A": ["attributes"]})
        args = (site, self.root, self.root, {}, report, None)
        with patch.object(release, "current", return_value=before), \
                patch.object(release, "install_reviewed", return_value="ok"):
            self.assertEqual(release.stage_graph(*args), "ok")
            for name in ("review.json", "semantic.json", "source-changes.json"):
                engine.write(self.root / name, {"changed": True})
                self.assertRaises(ValueError, release.stage_graph, *args)
                engine.write(self.root / name, {"sample": name})

    def test_failed_publication_and_stale_restore(self):
        site = dict(state=str(self.root), plan=str(self.root/"plan"), revision="x", app=str(self.root))
        tx = dict(before=dict(bundle="/previous", plan={}, events={}), after=dict(plan={}),
                  pinned={"pin": True}, path=str(self.root), weekly={})
        with patch.object(release, "service", side_effect=RuntimeError), patch.object(release, "restore") as restore:
            self.assertRaises(RuntimeError, release.switch, site, tx, None)
            restore.assert_called_once()
        self.assertTrue((self.root / "reverted.json").exists())
        release.atomic(self.root / "plan", {"unrelated": 1})
        self.assertRaises(ValueError, release.restore, site, tx, None)

    def test_idempotent(self):
        site = dict(graph=str(self.root), state=str(self.root), reserve_bytes=1, publish=False)
        report = dict(update=False, semantic={}, pending=[], lost=0)
        with patch("tools.graph_refresh.__main__.scan", return_value={"TV": report}), \
                patch("tools.graph_refresh.__main__.build") as build:
            self.assertEqual(run(site, "daily", self.root, date.today()), "unchanged")
            build.assert_not_called()
            report["lost"] = 1
            self.assertEqual(run(site, "weekly", self.root, date.today()), "held")
            report.update(lost=0, update=True)
            self.assertEqual(run(site, "weekly", self.root, date.today()), "staged")
            build.assert_called_once()

    def test_live_contract(self):
        r = self.root
        node = dict(id="i", data=dict(model_code="A", channel="C", period_label="W",
                                      quantity_units=2, amount_cny=9))
        raw = dict(nodes=[node], roster=[dict(model_code="A", own=True, in_pool=True)],
                   edition=dict(version="v", weeks=["W"]))
        self.assertRaises(ValueError, verify.expected, dict(raw, nodes=[node, node]))
        engine.write(r / "metric-weekly.json", raw)
        engine.write(r / "release.json", {})
        info = dict(weekly_version="v", weeks=["W"], version=engine.digest(r / "release.json"),
                    own_count=1, competitor_count=0, category_code="TV")
        query = AsyncMock(return_value=dict(categories=[info], matches=1, observations=[]))
        with self.assertRaises(ValueError):
            asyncio.run(verify.check(info, r, query))
