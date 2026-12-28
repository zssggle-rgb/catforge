"""No network, host services, owner decisions or production data are used here."""
import asyncio
import json
import os
import grp
import sys
import types
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

from tools.fact_graph.review import hash_of
from tools.metric_graph import test_pool
from tools.metric_graph.test_checker_policy import competitor
from tools.metric_graph.test_evidence import listing
from . import engine, release, sources, units, verify
from .test_refresh import baseline


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_publish_then_rollback(self):
        root = self.root
        policy, before, checked, report = baseline()
        graph = root / "graph"
        app = root / "app"
        old = app / "old"
        index = graph / "own-choices" / "initial"
        path = root / "run"
        folder = path / "TV"
        for d in [index, old / "choice", old / "app", graph / "TV/objects", folder / "graph"]:
            d.mkdir(parents=True)
        for s in (before["summary"], checked["summary"]):
            s["project_id"] = "catforge"
            s["sources"]["ranks"].update(purchase_manifest="purchase", brain_id="brain", source_id="default")
        before["summary"]["manifest_digest"] = "a" * 64
        event = hash_of(before)
        history = graph / "TV/history" / event
        history.mkdir(parents=True)
        engine.write(history / "event.json", before)
        engine.write(graph / "TV/current.json", dict(event=event))
        old_cert = graph / "TV" / ("verified-" + event + ".json")
        engine.write(old_cert, dict(event=event, version="old"))
        release.link(graph / "TV/verified.json", old_cert.name)
        release.link(app / "active", "old")
        release.link(app / "previous", "old")
        release.link(graph / "own-choices/current.json", "initial/manifest.json")
        (old / "app/SOURCE_COMMIT").write_text("v")
        engine.write(old / "choice/review.json", {})
        data = dict(roster=[{"sku": "A"}], pool_pairs=[], edition=dict(version="old"))
        engine.write(old / "metric-weekly.json", data)
        q = dict(choice_sha256=engine.digest(old / "choice/review.json"), approval={"decision": "approved"},
                 metric_sha256=engine.digest(old / "metric-weekly.json"), edges=[dict(version="old")])
        engine.write(index / "TV.json", q)
        choices = engine.digest(index / "TV.json")
        engine.write(index / "manifest.json", dict(approval=q["approval"], categories=dict(TV=choices)))
        engine.write(old / "release.json", dict(grant=dict(own=["A"]), own_choices_sha256=choices))
        engine.write(root / "plan", dict(category="TV", additional_categories=[],
                     metric_release_sha256=engine.digest(old_cert), own_choices_sha256=engine.digest(index / "manifest.json")))
        report["previous"] = checked["previous"] = event
        fresh = dict(batch_id="new", pool={}, files={}, purchase_manifest="purchase", input_sha256="x",
                     project_id="catforge", category_code="TV", weekly={}, weeks=["26W01"])
        checked["summary"].update(batch_id="new", manifest_digest=hash_of(fresh))
        checked["audit_sha256"] = hash_of(checked["summary"])
        engine.write(folder / "graph/manifest.json", fresh)
        engine.write(folder / "semantic.json", {})
        engine.write(folder / "audit.json", checked)
        site = dict(app=str(app), state=str(root), graph=str(graph), plan=str(root / "plan"), primary="TV",
                    revision="v", approval=policy, markets={"TV": {}},
                    prices=dict(user=grp.getgrgid(os.getgid()).gr_name))
        def export_weekly(spec, dest, grant, purchase, projection):
            data["edition"]["version"] = "new"
            engine.write(dest / "metric-weekly.json", data)
            return engine.digest(dest / "metric-weekly.json")
        def activate(site, version):
            if version == "rollback":
                release.link(app / "active", "old")
                return
            new = app / "new"
            new.mkdir()
            engine.write(new / "metric-weekly.json", data)
            spec = sources.read(root / "plan")
            engine.write(new / "own-choices.json", sources.read(Path(spec["own_choices"]).parent / "TV.json"))
            release.link(app / "active", "new")
        stub = types.SimpleNamespace(export_weekly=export_weekly)
        with patch.dict(sys.modules, {"export": stub}), patch.object(release, "service", side_effect=activate), \
             patch.object(verify, "probe", return_value={"TV": "ok"}):
            release.publish(site, path, {"TV": report})
            self.assertNotEqual(release.layout(site)["events"]["TV"], event)
            self.assertEqual(release.recover(site, True), "reverted")
            self.assertEqual(release.layout(site)["events"]["TV"], event)

    def test_timer_config(self):
        site = dict(app="/apps", state="/state", plan="/plans/current")
        files = units.render(site, self.root, self.root / "site")
        timers = [v for k, v in files.items() if k.endswith("timer")]
        self.assertEqual(len(timers), 1)
        self.assertIn("Unit=catforge-refresh@routine.service", timers[0])
        self.assertIn("OnCalendar=*-*-* 01:00:00 Asia/Shanghai", timers[0])
        post = files["catforge-spec-review.service.d/90-base-review.conf"]
        self.assertIn("ExecStartPost=", post)
        self.assertIn(" -m tools.graph_refresh.base_review ", post)
        self.assertTrue(all("Asia/Shanghai" in t and "Persistent=yes" in t for t in timers))
        self.assertRaises(ValueError, units.render, site, Path("../tmp"), self.root)

    def test_read_only_days_on_real_contract(self):
        fixture = test_pool.PoolTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        ev = fixture.select()
        src = self.root / "src"
        src.mkdir()
        code = fixture.cfg.category
        market = self.root / "criteria"
        engine.write(market, {})
        ev.domain["segmentation"] = {"config_sha256": engine.digest(market)}
        for item in fixture.materials:
            if item["source"] == "manufacturer":
                item["row"].update({f"slot{i}_{k}": None for k in ["title", "desc", "tag"] for i in (1, 2, 3)})
        (src / "input.jsonl").write_bytes((fixture.root / "base").read_bytes())
        engine.write(src / "pool.ev", ev.payload())
        engine.write(src / "semantic.json", sources.fingerprints(fixture.base.roster, fixture.materials))
        manifest = dict(input_sha256=fixture.base.digest, supplement_digest=ev.digest)
        stamp = hash_of(manifest)
        folder = self.root / code / "objects" / stamp
        folder.mkdir(parents=True)
        engine.write(folder / "manifest.json", manifest)
        record = dict(summary=dict(roster=ev.pool["profiles"], manifest_digest=stamp, weeks=fixture.base.weeks))
        event = hash_of(record)
        history = self.root / code / "history" / event
        history.mkdir(parents=True)
        engine.write(history / "event.json", record)
        engine.write(self.root / code / "current.json", dict(event=event))
        site = dict(graph=str(self.root), floor=.7)
        prior = dict(event=event, input=str(src), semantic=engine.digest(src / "semantic.json"))
        guard = {k: dict(scope=v["scope"]) for k, v in sources.read(src / "semantic.json").items()}
        incoming = [listing(id=99, day="2026-01-13"), competitor(4, "例店", day="2026-01-13")]
        with patch.object(engine, "snapshot", side_effect=AssertionError("unexpected scan")), \
                patch.object(engine, "price_scope", return_value=guard):
            quotes = self.root / "quotes"
            result = engine.prepare_quotes(site, quotes, prior, code, fixture.base.weeks[-1],
                                           incoming, ["2026-01-13"])
            self.assertTrue(result["update"])
            self.assertFalse(result["profiles_checked"])
            self.assertEqual(engine.digest(quotes / "input.jsonl"), fixture.base.digest)
            self.assertEqual(engine.digest(quotes / "semantic.json"), prior["semantic"])
            self.assertEqual(sources.read(quotes / "pool.ev")["pool"], ev.pool)
            self.assertEqual(result["rows"], len(ev.daily) + 2)
            guard.pop(next(iter(guard)))
            blocked = engine.prepare_quotes(site, self.root / "changed", prior, code,
                                            fixture.base.weeks[-1], incoming, ["2026-01-13"])
            self.assertFalse(blocked["update"])
            self.assertIn(["exited"], blocked["semantic"].values())
            self.assertFalse((self.root / "changed" / "pool.ev").exists())
            with self.assertRaises(ValueError):
                engine.prepare_quotes(site, self.root / "unknown", None, code, "26W02", incoming, [])

        def snapshot(site, cfg, through, folder, *, first):
            self.assertEqual(first, "26W01")
            (folder / "raw").write_bytes((src / "input.jsonl").read_bytes())
            for name, rows in (("material", fixture.materials), ("inventory", ev.inventory)):
                (folder / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
        with patch.object(engine, "snapshot", side_effect=snapshot):
            report = engine.prepare(site, "daily", self.root / "run", prior, code, "26W02",
                                    [listing(id=99, day="2026-01-13"), competitor(4, "例店", day="2026-01-13")],
                                    ["2026-01-13"])
            self.assertTrue(report["update"])
            self.assertEqual(report["weekly"], 0)
            self.assertEqual(report["rows"], len(ev.daily) + 2)
            self.assertFalse(report["semantic"])
            self.assertRaises(ValueError, engine.prepare, site, "daily", self.root / "fail",
                              dict(prior, event="stale"), code, "26W02", [], [])

            # A changed document still needs review even after metrics advance.
            fixture.materials[0]["row"]["slot4_title"] = "new claim"
            site.update(markets={code: str(market)}, overrides={}, app=str(self.root), primary=code)
            (self.root / "active").mkdir()
            engine.write(self.root / "active/own-choices.json", {"edges": []})
            with patch.object(engine, "review", return_value=dict(schema="market-screen/v2",
                              review_status="pending", memberships={}, candidates=[])):
                publication = self.root / "prices"
                report = engine.prepare(site, "daily", publication, prior, code, "26W02",
                                        [listing(id=99, day="2026-01-13"),
                                         competitor(4, "例店", day="2026-01-13")], ["2026-01-13"])
                self.assertTrue(report["update"])
                self.assertEqual(report["pending_profiles"], {"A": ["manufacturer"]})
                self.assertEqual(engine.digest(publication / "semantic.json"), prior["semantic"])
                self.assertEqual(sources.read(publication / "pool.ev")["pool"], ev.pool)
                self.assertEqual(engine.digest(publication / "review.json"), report["review"])
                check = engine.prepare(site, "profiles", self.root / "check", prior, code, "26W02", [], [])
                self.assertFalse(check["update"])
                self.assertEqual(check["pending_profiles"], report["pending_profiles"])

    def test_reverse_optional_direction(self):
        one = dict(direction="own_to_competitor", own_to_competitor={"peer":"B"})
        self.assertFalse(verify.has_direction(one, "competitor_to_own"))
        self.assertTrue(verify.has_direction(one, "own_to_competitor"))
        with self.assertRaises(ValueError):
            verify.has_direction(dict(one, direction="mutual"), "competitor_to_own")

    def test_live_roundtrip(self):
        root = self.root
        nodes = [dict(id=s, data=dict(channel="C", period_label="W", model_code=s,
                                      quantity_units=1, amount_cny=5)) for s in ("A", "X")]
        roster = [dict(model_code=s, own=s == "A", in_pool=True) for s in ("A", "X")]
        engine.write(root / "metric-weekly.json", dict(nodes=nodes, roster=roster,
                     edition=dict(version="v", weeks=["W"])))
        engine.write(root / "release.json", {})
        engine.write(root / "own-choices.json", dict(edges=[dict(anchor="A", peer="X")]))
        info = dict(category_code="TV", version=engine.digest(root / "release.json"), weekly_version="v",
                    weeks=["W"], own_count=1, competitor_count=1)
        products = [dict(sku=s, own=s == "A", in_pool=True, channels={"C": [
            dict(week="W", units=1, revenue=5, average_cny=5, evidence_ids=[s])]}) for s in ("A", "X")]
        page = dict(categories=[info], matches=2, products=products, observations=[
            dict(week="W", channel="C", units=2, revenue=10, weighted_price=5, reported_skus=2, amount_skus=2)])
        own = dict(identity=dict(sku="A"), retail=dict(channels=products[0]["channels"]))
        query = AsyncMock(side_effect=[page, dict(own=own), dict(own=own, other=dict(identity=dict(sku="X")),
                          differences=[{}]), dict(matches=[dict(own=dict(sku="A"), own_to_competitor=True)])])
        self.assertEqual(asyncio.run(verify.check(info, root, query))["cells"], 2)
        self.assertEqual(query.await_count, 4)
        engine.write(root / "release.json", dict(supplemental_pool_own=["A"]))
        info["version"] = engine.digest(root / "release.json")
        edge = dict(anchor="A", peer="X")
        engine.write(root / "own-choices.json", dict(edges=[edge],
                     peer_increment=dict(index=dict(outgoing={"A": ["X"]}))))
        query = AsyncMock(side_effect=[page, dict(own=own, alternatives=[edge]), dict(own=own),
                          dict(own=own, other=dict(identity=dict(sku="X")), differences=[{}]),
                          dict(matches=[dict(own=dict(sku="A"), own_to_competitor=True)])])
        self.assertEqual(asyncio.run(verify.check(info, root, query))["cells"], 2)
        self.assertEqual(query.await_args_list[1].args, (verify.SINGLE,))
        with self.assertRaisesRegex(ValueError, "Incomplete reclassified"):
            asyncio.run(verify.check(info, root, AsyncMock(side_effect=[page, dict(own=own, alternatives=[])])))

    def test_service_rollback_after_unhealthy_live_result(self):
        root = self.root
        for folder in ("old", "new"):
            (root / folder).mkdir()
        (root / "active").symlink_to("old")
        (root / "previous").symlink_to("old")
        site = dict(app=str(root), state=str(root), plan=str(root / "plan"), revision="new", graph=str(root))
        before = dict(plan={"original": True}, bundle=str(root / "old"), events={}, checkpoint={})
        after = dict(plan={"original": False}, events={}, checkpoint={})
        tx = dict(before=before, after=after, pinned=after["plan"], path=str(root), weekly={}, choices={})
        def service(site, version):
            release.link(root / "active", "old" if version == "rollback" else "new")
        def point(site, target, gid):
            release.atomic(Path(site["plan"]), target["plan"])
        with patch.object(release, "service", side_effect=service) as service_mock, \
             patch.object(release, "point", side_effect=point), \
             patch.object(release, "layout", return_value=before), \
             patch.object(verify, "probe", side_effect=ValueError):
            self.assertRaises(ValueError, release.switch, site, tx, os.getgid())
            self.assertEqual(service_mock.call_count, 2)
        self.assertEqual((root / "active").resolve(), root / "old")
        self.assertEqual(sources.read(root / "plan"), before["plan"])
        self.assertTrue((root / "reverted.json").exists())
        self.assertFalse((root / "transaction.json").exists())
