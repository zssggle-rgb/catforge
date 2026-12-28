from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import admission as rule
from . import admission_source as sources
from . import admission_store as store
from . import category_worker, pool_update
from .engine import digest, write
from .sources import read


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.sku = "FZ00000217"
        self.old = dict(project_id="test", category_code="FREEZER", category="冰柜", version="v1",
                        model_code="FZ00000012", brand_name="Own", own=True)
        self.attrs = dict(model_code=self.sku, brand_name="Brand", model_name="M-12", width=60,
                          height=78, thickness=44, prod_class="小冷冻柜", conpacity="120")
        self.doc = dict(model_code=self.sku, category="冰柜", brand="Brand", model_name="M-12", id=4)
        self.doc.update({f"slot{i}_{k}": "120升大容量" for i in range(1, 9) for k in ("title", "desc")})
        self.market = dict(spec_fields=["prod_class"], capacity_field="conpacity",
                           base_markets=[dict(specs=[["小冷冻柜"]])])
        self.quote = dict(source="checker", model_code=self.sku, category="冰柜", platform="JD", shop="S",
                          goods_id="a", platform_sku="b", hand="199", title="120L", day="2027-01-02",
                          brand="Brand", model="M-12")
        self.links = {rule.link(self.quote): {self.sku}}

    def decide(self, **kw):
        opts = dict(code="FREEZER", sku=self.sku, entries=[(self.attrs, self.doc, {"units": 1}, [9, 7])],
                    market=self.market, prices=[self.quote], brands={"OWN"}, links=self.links, label="冰柜", hold="")
        return rule.decide(**dict(opts, **kw))

    def test_non_own_feed_and_identity(self):
        self.assertFalse(self.decide().reasons)
        for item in (dict(hand="NaN"), dict(hand="0"), dict(hand="99999"), dict(shop=None),
                     dict(brand="Other"), dict(model="x"), dict(source="market_order")):
            self.assertTrue(self.decide(prices=[dict(self.quote, **item)]).reasons)
        self.assertFalse(self.decide().own)
        self.links[rule.link(self.quote)].add("OTHER")
        self.assertTrue(self.decide().reasons)

    def test_own_is_brand_based_across_categories_and_feeds(self):
        brands = rule.own_brands([dict(self.old, brand_name="Ｂrand ", category_code="TV")])
        for source in ("market_order", "checker"):
            result = self.decide(brands=brands, prices=[dict(self.quote, source=source)])
            self.assertTrue(result.own)
            self.assertEqual(result.reasons, [])
        conflict = self.decide(brands=brands, prices=[dict(self.quote, id=4, title="181L")])
        self.assertTrue(conflict.own)
        self.assertEqual(conflict.reasons, ["过半报价标题另标规格"])
        self.assertIn("checker:4", str(conflict.observations))
        self.assertFalse(self.decide(brands={"BRAND HOME"}).own)
        self.assertIsNone(self.decide(entries=[]).own)
        with self.assertRaises(ValueError):
            rule.own_brands([dict(self.old, brand_name="-")])

    def test_own_admission_requires_compatible_policy_and_signed_role(self):
        from dataclasses import asdict
        prior = [dict(self.old, brand_name="Brand")]
        result = asdict(self.decide(brands={"BRAND"}))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "admission.json"
            write(path, result)
            args = prior, {self.sku: result}, path, datetime(2027, 1, 3), "2026-12-27", "2027-01-02"
            self.assertEqual(store.additions(*args), {})
            row, = store.additions(*args, allow_own=True)["FREEZER"]
            self.assertTrue(row["own"] and row["in_pool"])
            member = {k: row[k] for k in ("brand_name", "model_name", "own", "in_pool")}
            expected = {"FREEZER": {"members": {self.sku: member}}}
            store.verify([row], expected)
            self.assertTrue(store.statement(prior, [row], dry=True).endswith("ROLLBACK;"))
            with self.assertRaises(ValueError):
                store.statement(prior, [dict(row, own=False)])
            with self.assertRaises(ValueError):
                store.verify([dict(row, own=False)], expected)
            result["own"] = False
            with self.assertRaises(ValueError):
                store.additions(*args, allow_own=True)

    def test_absence_is_not_a_claim(self):
        for records in ([], [(self.attrs, self.doc, None, [1, 2])], [(self.attrs, self.doc, {}, None)],
                        [(self.attrs, self.doc, {"units": 1}, [2, 4])] * 2):
            self.assertTrue(self.decide(entries=records).reasons)
        self.attrs["width"] = "0.00"
        self.doc["slot8_desc"] = "-"
        self.assertEqual(len(self.decide().reasons), 2)
        self.assertTrue(self.decide(market=dict(self.market, base_markets=[])).reasons)

    def test_components_and_majority(self):
        self.doc["slot7_title"] = "接水盘2.5L大容量"
        self.assertFalse(self.decide().reasons)
        self.doc["slot7_title"] = "冷柜容量130升大容量"
        self.assertTrue(self.decide().reasons)
        self.doc["slot7_title"] = "120升大容量"
        other = dict(self.quote, title="130L")
        self.assertFalse(self.decide(prices=[other, self.quote]).reasons)
        self.assertTrue(self.decide(prices=[other, other, self.quote]).reasons)
        self.assertEqual(rule.title_numbers("WASHER", "双筒2+10KG"), {12})
        self.assertEqual(rule.title_numbers("WASHER", "三件套 10KG+3KG洗鞋机"), set())
        self.assertTrue(list(rule.conflicts("WASHER", {}, {"slot2_desc": "2kg+2kg"}, [], 14)))

    def test_rollover(self):
        self.assertEqual(sources.periods(date(2027, 1, 3), "27W01"),
                         ("2026-10", [(2027, 1), (2026, 53), (2026, 52), (2026, 51)]))
        self.assertEqual(sources.periods(date(2026, 1, 3), "26W01")[1][1], (2025, 52))

    def test_idempotent_screen_and_coverage(self):
        with patch.object(sources, "pool", return_value=[self.old]) as pool, patch.object(
                rule, "read", return_value=self.market), patch.object(sources, "fetch", return_value={
                    self.sku: [(self.attrs, self.doc, {"units": 1}, [9, 7])]}):
            args = ({"markets": {"FREEZER": "test"}}, [self.quote, dict(self.quote, day="2026-12-20",
                    model_code="FZ00000077")], date(2027, 1, 2), "26W53", {})
            roster, decisions = rule.screen(*args)
            self.assertEqual(set(decisions), {self.sku})
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / "audit.json"
                write(src, decisions)
                entries = store.additions(roster, decisions, src, datetime(2027, 1, 3), "2026-12-27", "2027-01-02")
                new = entries["FREEZER"]
                self.assertEqual(new[0]["version"], "v1")
                self.assertFalse(new[0]["own"])
                pool.return_value = roster + new
                self.assertEqual(rule.screen(*args)[1], {})
                with self.assertRaises(ValueError):
                    rule.screen(*args, scope={self.sku})
                with self.assertRaises(ValueError):
                    store.additions(pool.return_value, decisions, src, datetime.now(), "a", "b")

    def test_signed_roles_and_sql(self):
        role = dict(brand_name="B", model_name="M'\n;DROP", own=False, in_pool=True)
        row = dict(self.old, **role, **{"model_code": self.sku})
        expected = {"FREEZER": {"members": {self.sku: role}}}
        store.verify([row], expected)
        for invalid in ([row, row], [dict(row, own=True)], [dict(row, model_name="other")], []):
            with self.assertRaises(ValueError):
                store.verify(invalid, expected)
        for reverse in (True, False):
            stmt = store.statement([self.old], [row], reverse, dry=True)
            self.assertNotIn(role["model_name"], stmt)
            self.assertIn("SHARE ROW EXCLUSIVE", stmt)
            self.assertIn("EXCEPT ALL", stmt)
            self.assertTrue(stmt.endswith("ROLLBACK;"))
        with self.assertRaises(ValueError):
            store.statement([row], [row])

    def test_promotion_changes_only_the_flag_and_reverts_without_deleting(self):
        row = dict(self.old, model_code="FZ00000056", own=False, in_pool=True, source_file_id="original")
        before = [self.old, row]
        new = store.promotions(before)
        self.assertEqual(new, [dict(row, own=True)])
        self.assertIn("UPDATE public.sku_pool s SET own=TRUE", store.statement(before, new))
        self.assertIn("UPDATE public.sku_pool s SET own=FALSE", store.statement(before, new, reverse=True))
        for r in (dict(new[0], source_file_id="other"), dict(new[0], in_pool=False), row):
            with self.assertRaises(ValueError):
                store.statement(before, [r])
        self.assertFalse(store.promotions([self.old, *new]))

    def test_no_switch_after_failed_comparison_or_moved_checkpoint(self):
        with patch.object(pool_update.category_publish, "activate") as switch, patch.object(
                pool_update.category_publish, "validate", side_effect=ValueError("diverged")) as verify:
            with self.assertRaises(ValueError):
                pool_update.publish({}, {}, None, {}, {}, None, None, {}, {})
            switch.assert_not_called()
            verify.side_effect = None
            with patch.object(pool_update, "registry"), patch.object(pool_update.expert_weekly,
                    "plan_for", return_value=({}, {"new": 1})), self.assertRaises(ValueError):
                pool_update.publish({}, {}, None, {}, {}, None, None, {}, {})
            switch.assert_not_called()

    def test_retry_does_not_suppress_content_review_or_exceed_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            plan = job / "deployment.json"
            report = job / "candidates/day/report.json"
            write(plan, dict(run_id="day", pipeline={}, scope=[dict(sku="A"), dict(sku="B")]))
            good = report.parent / "A"
            (good / "calls").mkdir(parents=True)
            write(good / "receipt.json", {})
            order = dict(run_id="day")
            bad = report.parent / "B"
            bad.mkdir()

            def generate(reason, count):
                write(bad / "bundle.json", dict(state="review", reason=reason, blocked="compact"))
                sha = digest(bad / "bundle.json")
                write(bad / "receipt.json", dict(order=order, sha256=sha, metrics=dict(issued=count)))
                write(report, dict(order=order, finished=True, results={
                    "A": dict(state="partial"), "B": dict(state="review", sha256=sha)}))
                return category_worker.retry_incomplete(job, plan, report)

            with self.assertRaises(ValueError):
                generate("容量冲突", 3)
            with self.assertRaises(ValueError):
                generate("未收到完整 JSON", 6)
            self.assertTrue(generate("未收到完整 JSON", 4))
            self.assertTrue((job / "incomplete/day/B/bundle.json").is_file())
            self.assertFalse(bad.exists())
            self.assertTrue((good / "receipt.json").is_file())
            self.assertEqual(read(plan)["pipeline"]["limit"], 6)
            self.assertEqual(read(plan)["reuse_from"], "day")
