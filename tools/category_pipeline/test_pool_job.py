import hashlib
import sys
import unittest
from unittest.mock import patch

from openpyxl import Workbook

from pool_job import (carried_rejections, check_counts, partition, prepare_category, process_brand, repair_limit,
                      reuse_review_cache, review_choices, roster, run_pool)
from run import digest, fingerprint, write_state
from scope import read_rosters
from stages import CODE
from start import await_pool_order, start
from acceptance import read, table


class PoolJobTests(unittest.TestCase):
    def setUp(self):
        if str(CODE) not in sys.path:
            sys.path.insert(0, str(CODE))
        from tools.sku_competition import test_competition
        fixtures = test_competition.TestBrandRun()
        fixtures.setUp()
        self.addCleanup(fixtures.doCleanups)
        self.work = w = fixtures.root
        self.sheet = book = w / "models.xlsx"
        wb = Workbook()
        wb.active.title = "本品机型"
        wb.create_sheet("机型池")
        products = {r["SKU"]: dict(brand=r["品牌"], model=r["型号"]) for r in table(w / "roster.csv")}
        for sheet in wb:
            sheet.append(["品类", "机型编码", "品牌", "标准机型"])
            for sku, product in products.items():
                if (sheet.title == "机型池" and sku != "h") or (sheet.title == "本品机型" and sku in ("a", "h")):
                    sheet.append(["测试", sku, product["brand"], product["model"]])
        wb["机型池"].append(["测试", "missing", "另一品牌", "unknown"])
        wb.save(book)
        wb.close()
        write_state(w / "inventory.json", dict(snapshot="snap", products=products))
        write_state(w / "excel-scope.json", dict(category="测试", workbook_sha256=digest(book),
                    source_rows=read_rosters(book, "测试", "本品机型", "机型池")))
        scope = dict(category_code="TEST", project_id="unit", snapshot="snap")
        manifest = dict(scope=scope, approved_review_sha256=read(fixtures.bind)["reviews"]["approved_battlefields_sha256"])
        write_state(w / "manifest.json", manifest)
        write_state(w / "battle-verify.json", dict(brain_id="brain", status="verified", is_current=True,
                    manifest_sha256=fingerprint(manifest), package=str(w)))
        write_state(w / "acceptance-options.json", dict(model={}, workers=1))
        self.item = dict(work=str(w), config=str(fixtures.cfg), config_sha256=digest(fixtures.cfg),
                         binding=str(fixtures.bind), binding_sha256=digest(fixtures.bind),
                         project_id="unit", snapshot="snap", brain_id="brain", battle_sha256=fingerprint(manifest))
        self.deployment = w / "deployment.json"
        self.request = w / "order.json"
        self.settings = dict(action="review_model_pool", run_id="run", mode="audit", workbook=str(book),
                             workbook_sha256=digest(book), output="out", categories={"TEST": self.item})
        write_state(self.deployment, self.settings)
        write_state(self.request, dict(action="review_model_pool", run_id="run", deployment_sha256=digest(self.deployment)))

    def test_choices_cannot_change_direct_coverage_or_bypass_holds_and_scope(self):
        shard = self.work
        write_state(shard / "excel-scope.json", dict(candidates=["b", "c"]))
        choices = {"a": [dict(anchor=dict(sku="a"), peer=dict(sku=p)) for p in ("b", "c")]}
        summary = dict(category_code="TEST", version="1", period="W", project_id="unit", snapshot="snap",
                       choice_candidates_sha256=fingerprint(choices))
        path = shard / "选购方案候选.json"
        write_state(path, choices)
        rows = [dict(sku="a", unblocked=0)]
        args = shard, shard, summary, rows
        self.assertIsNone(review_choices(*args, False, set()))
        self.assertEqual(rows[0]["choice_count"], 2)
        with patch("pool_job.review_packets", return_value={"a": {"b": {"status": "pass"}}}) as review:
            stamp = review_choices(*args, True, {("a", "c")})
            self.assertEqual(stamp, digest(shard / "选购方案复核.json"))
            self.assertEqual(set(review.call_args.args[0][0]["checks"]), {"b"})
            self.assertEqual((rows[0]["choice_pass"], rows[0]["unblocked"]), (1, 0))
            with self.assertRaises(ValueError):
                review_choices(*args, True, set())
        write_state(shard / "excel-scope.json", dict(candidates=["c"]))
        with self.assertRaises(ValueError):
            review_choices(*args, True, set())
        write_state(path, {})
        with self.assertRaises(ValueError):
            review_choices(*args, True, set())

    def test_one_shot_order_is_bound_to_the_registered_deployment(self):
        expected = digest(self.deployment)
        with self.assertRaises(ValueError):
            await_pool_order(self.deployment, self.request, "another")
        with self.assertRaises(TimeoutError):
            await_pool_order(self.deployment, self.work / "absent", expected, timeout=0)
        with patch("pool_job.run_pool", return_value={"status": "blocked"}) as run:
            self.assertEqual(await_pool_order(self.deployment, self.request, expected)["status"], "blocked")
            run.assert_called_once_with(self.deployment, self.request)
        write_state(self.request, dict(action="review_model_pool", run_id="other", deployment_sha256=expected))
        with self.assertRaises(ValueError):
            await_pool_order(self.deployment, self.request, expected)

    def test_managed_run_reuses_only_complete_identical_inputs(self):
        (self.work / "lease").touch()
        self.settings.update(manage_storage=True, program="a" * 40, lease=str(self.work.resolve() / "lease"),
                             capacity=[dict(path=str(self.work), peak_bytes=1000)])
        (self.work / "SOURCE_COMMIT").write_text(self.settings["program"])
        write_state(self.deployment, self.settings)
        write_state(self.request, dict(action="review_model_pool", run_id="run",
                                       deployment_sha256=digest(self.deployment)))
        with patch("pool_job.CODE", self.work), patch("storage.shutil.disk_usage",
                                                       return_value=(200 << 30, 0, 140 << 30)):
            first = run_pool(self.deployment, self.request)
            with patch("pool_job.ProcessPoolExecutor", side_effect=AssertionError("duplicate computation")):
                replay = run_pool(self.deployment, self.request)
            self.assertTrue(replay.pop("reused"))
            self.assertEqual(first["storage_sha256"], replay["storage_sha256"])
            (self.work / "out/TEST/pool.json").unlink()
            with self.assertRaisesRegex(ValueError, "复算材料"):
                run_pool(self.deployment, self.request)

    def test_cache_requires_the_same_pool_and_registered_file_digest(self):
        a, b = self.work.resolve() / "before", self.work.resolve() / "after"
        folder = "TEST/" + "a"*24
        for root in (a, b):
            (root / folder).mkdir(parents=True)
            write_state(root / "TEST/pool.json", dict(snapshot="s", skus=["x"]))
        write_state(a / "pool-report.json", dict(status="blocked", mode="decisions", workbook_sha256="w",
                                                 categories={"TEST": {}}, run_id="original"))
        name = folder + "/rank/复算/" + "c"*16 + "/选购方案质检缓存/" + "b"*64 + ".json"
        (a / name).parent.mkdir(parents=True)
        write_state(a / name, dict(checks={}))
        src = dict(directory=str(a), sha256="wrong")
        with self.assertRaisesRegex(ValueError, "摘要"):
            reuse_review_cache(src, b, "w", ["TEST"])
        self.assertFalse((b / name).exists())
        src["sha256"] = hashlib.sha256(f"{digest(a / name)}  {name}\n".encode()).hexdigest()
        self.assertEqual(reuse_review_cache(src, b, "w", ["TEST"])["files"], 1)
        self.assertEqual(digest(a / name), digest(b / name))
        write_state(b / "TEST/pool.json", dict(snapshot="new", skus=["x"]))
        with self.assertRaisesRegex(ValueError, "快照"):
            reuse_review_cache(src, b, "w", ["TEST"])

    def test_supplement_sends_only_unseen_peers_after_a_short_first_review(self):
        folder = self.work
        peers = list("bcdefghi")
        write_state(folder / "excel-scope.json", dict(candidates=peers, purchase_decisions=True))
        write_state(folder / "acceptance-options.json", dict(model={}, workers=1))
        offered = {"a": [dict(anchor=dict(sku="a"), peer=dict(sku=k), prices={}, route="方案",
                              limits=[], needs=[], shared_tasks=[]) for k in peers]}
        write_state(folder / "选购方案候选.json", offered)
        summary = dict(project_id="p", version="1", snapshot="s", category_code="test", period="W",
                       choice_candidates_sha256=fingerprint(offered))
        for passes, expected in ((2, 8), (3, 6)):
            sent = []
            def review(packets, *_):
                packet, = packets
                self.assertEqual(set(packet["evidence"]), set(packet["checks"]))
                self.assertEqual(len(packet["sources"]), 2 * len(packet["checks"]))
                sent.extend(packet["checks"])
                return {"a": {k: dict(status="pass" if k in peers[:passes] + ["i"] else "fail")
                              for k in packet["checks"]}}
            rows = [dict(sku="a", unblocked=5)]
            with patch("pool_job.review_packets", side_effect=review):
                review_choices(folder, folder, summary, rows, "decisions", set())
            self.assertEqual(sent, peers[:expected])
            self.assertEqual(rows[0]["choice_count"], expected)
            self.assertEqual(rows[0]["choice_pass"], 3)
            self.assertEqual(rows[0]["extra_pass"], 3 - passes)

    def test_decision_mode_reviews_even_covered_subjects_and_keeps_empty_ones(self):
        from tools.sku_competition import competition
        from purchase_graph import build_relations
        load = competition.load
        def with_evidence(*args, **kwargs):
            loaded = load(*args, **kwargs)
            for sku, product in loaded[4].items():
                if sku != "c":
                    product.positioning = dict(title="衣袜分洗", evidence_id="slot/" + sku)
            return loaded

        def decisions(packets, *_):
            return {p["id"]: {k: dict(status="pass", refs=["本/" + k, "候/" + k], reason="同类分区洗护",
                    decision=dict(kind="直接", task="分洗", required="衣袜分洗", preference="洗鞋",
                                  gain="更快", tradeoff="放弃洗鞋")) for k in p["checks"]} for p in packets}

        jobs, _, _ = prepare_category("TEST", self.item, self.sheet, digest(self.sheet), self.work, "decisions")
        rows, brands = [], {}
        with patch.object(competition, "load", side_effect=with_evidence), \
                patch("acceptance.review_packets", side_effect=decisions), \
                patch("pool_job.review_packets", side_effect=decisions):
            for job in jobs:
                items, report = process_brand(job)
                rows.extend(items)
                brands[report["brand"]] = report
        batch = dict(categories={"TEST": dict(brands=brands)})
        build_relations(self.work, batch, rows)
        self.assertEqual(batch["purchase_graph"]["subjects"], 4)
        self.assertTrue(any(r["unblocked"] and r["choice_pass"] for r in rows))
        self.assertEqual(next(r["choice_pass"] for r in rows if r["sku"] == "c"), 0)

    def test_all_brands_and_old_home_outside_pool_and_zero_candidates(self):
        result = run_pool(self.deployment, self.request)
        self.assertEqual((result["subjects"], result["below_minimum"], result["status"]), (4, 4, "blocked"))
        self.assertEqual(result["unblocked_below_minimum"], 4)
        for row in table(self.work / "out/pool-skus.csv"):
            self.assertEqual(row["unblocked"], row["unblocked_unreviewed"])
            self.assertEqual(row["business_pass"], "0")
        self.assertFalse(result["published"])
        cat = result["categories"]["TEST"]
        self.assertEqual((len(cat["brands"]), cat["unmatched"]), (3, 1))
        self.assertEqual(set(read(self.work / "out/TEST/pool.json")["skus"]), set("abcd"))
        self.assertEqual({row["sku"] for row in table(self.work / "out/pool-skus.csv")}, set("abcd"))
        for shard in (self.work / "out/TEST").glob("*/rank"):
            self.assertTrue((shard / "diagnostic/feedback.json").is_file())
            for row in table(shard / "逐对候选核验.csv"):
                self.assertIn(row["候选SKU"], "abcd")
                self.assertNotEqual(row["本品SKU"], row["候选SKU"])
        with self.assertRaises(FileExistsError):
            run_pool(self.deployment, self.request)

    def test_offer_conflict_is_visible_without_any_supplement(self):
        from tools.sku_competition import competition
        jobs, _, _ = prepare_category("TEST", self.item, self.sheet, digest(self.sheet), self.work, False)
        job = next(j for j in jobs if read(j[0])["brand"] == "本")
        load = competition.load

        def with_conflict(*args, **kwargs):
            loaded = load(*args, **kwargs)
            loaded[4]["a"].offer_conflicts = ("套装与单机冲突",)
            return loaded

        with patch.object(competition, "load", side_effect=with_conflict):
            rows, report = process_brand(job)
        self.assertEqual(report["review"]["offer_unit_pending"], ["a"])
        self.assertTrue(rows[0]["unit_pending"])
        self.assertEqual((rows[0]["recognized"], rows[0]["unblocked"]), (0, 0))

    def test_compressed_candidate_tables_preserve_price_and_count_audits(self):
        write_state(self.deployment, dict(self.settings, compact_audits=True))
        write_state(self.request, dict(action="review_model_pool", run_id="run", deployment_sha256=digest(self.deployment)))
        result = run_pool(self.deployment, self.request)
        self.assertEqual(result["subjects"], 4)
        self.assertEqual(len(list((self.work / "out/TEST").glob("*/rank/逐对候选核验.csv.gz"))), 3)
        for row in table(self.work / "out/pool-skus.csv"):
            self.assertEqual(int(row["unblocked"]), sum(int(row[k]) for k in (
                "trade_up", "lower_price", "regular_budget", "missing_price", "other_conditions")))

    def test_review_runs_even_when_count_is_blocked(self):
        jobs, _, _ = prepare_category("TEST", self.item, self.sheet, digest(self.sheet), self.work, True)
        with patch("acceptance.review_packets", side_effect=lambda packets, *_: {
                p["id"]: {key: {"status": "pass"} for key in p["checks"]} for p in packets}) as review:
            for job in jobs:
                rows, result = process_brand(job)
                self.assertEqual(result["status"], "blocked")
            self.assertEqual(review.call_count, len(jobs))
            self.assertTrue(any(call.args[0] for call in review.call_args_list))

    def test_identity_and_deployment_guards(self):
        for field in ("binding_sha256", "project_id", "snapshot", "brain_id", "battle_sha256"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                prepare_category("TEST", dict(self.item, **{field: "wrong"}), self.sheet, digest(self.sheet), self.work, False)
        with self.assertRaises(ValueError):
            start(self.deployment, until="battle", request=self.request)
        with self.assertRaises(ValueError):
            start(self.deployment)
        with patch("pool_job.run_pool", return_value=dict(status="blocked", run_id="run", subjects=4,
                                                         below_minimum=1, zero=0)), self.assertRaises(SystemExit) as result:
            start(self.deployment, request=self.request)
        self.assertEqual(result.exception.code, 2)
        write_state(self.deployment, dict(self.settings, mode="review"))
        with self.assertRaises(ValueError):
            run_pool(self.deployment, self.request)

    def test_rejection_receipts_are_scoped_and_cumulative(self):
        files = {}
        for i, ids in enumerate((["a"*64], ["a"*64, "b"*64])):
            path = self.work / f"previous-{i}" / "feedback.json"
            path.parent.mkdir()
            rejected = {"a": {"b": ids}}
            write_state(path, rejected)
            write_state(path.parent / "运行摘要.json", dict(snapshot="snap", project_id="unit", brand="本",
                        category_code="TEST", input_hashes=dict(rejected_proofs=fingerprint(rejected))))
            files[str(path)] = digest(path)
        products = read(self.work / "inventory.json")["products"]
        item = dict(self.item, prior_rejections=files)
        self.assertEqual(carried_rejections(item, "TEST", products, {"a", "b"}), {"本": rejected})
        self.assertEqual(carried_rejections(item, "TEST", products, {"a"}), {})
        with self.assertRaises(ValueError):
            carried_rejections(item, "OTHER", products, {"a", "b"})
        write_state(path, {})
        with self.assertRaises(ValueError):
            carried_rejections(item, "TEST", products, {"a", "b"})

    def test_targeted_review_does_not_approve_the_brand(self):
        jobs, _, _ = prepare_category("TEST", self.item, self.sheet, digest(self.sheet), self.work, "shortfalls")
        with patch("acceptance.review_packets", side_effect=lambda packets, *_: {
                p["id"]: {k: {"status": "pass"} for k in p["checks"]} for p in packets}):
            for job in jobs:
                rows, result = process_brand(job)
                self.assertNotEqual(result["status"], "passed")
                self.assertEqual(result["review"]["review_skus"], [r["sku"] for r in rows])

    def test_old_config_retries_only_for_new_rejections(self):
        self.assertEqual(repair_limit({}), 3)
        self.assertEqual(repair_limit({"business_review_retries": 0}), 0)
        self.assertEqual(repair_limit({"business_review_retries": 8}), 8)
        jobs, _, _ = prepare_category("TEST", self.item, self.sheet, digest(self.sheet), self.work, "shortfalls")
        job = next(j for j in jobs if read(j[0])["brand"] == "本")
        with patch("acceptance.review_packets", side_effect=lambda packets, *_: {
                p["id"]: {k: dict(status="fail", unsupported=[1], proof_errors=[
                    dict(index=1, issue="source", reason="引文不支持该理由")]) for k in p["checks"]} for p in packets}):
            _, result = process_brand(job)
        self.assertEqual(result["counts"], {"a": 0})
        self.assertEqual(len(result["next_rejections"]), 1)
        self.assertEqual(len(read(job[0].parent / "rank/竞品复验记录.json")), 2)
        item = dict(self.item, prior_rejections=result["next_rejections"])
        self.assertIn("本", carried_rejections(item, "TEST", read(self.work / "inventory.json")["products"], set("abcd")))

    def test_malformed_pool_or_claimed_coverage(self):
        with self.assertRaises(ValueError):
            roster({"x": dict(model="M", brand="A")}, {"x": dict(model="M", brand="B")})
        with self.assertRaises(ValueError):
            partition({"x": dict(brand="A")}, {"x"}, [["A"]], "A")
        with self.assertRaises(ValueError):
            check_counts([{"本品SKU": "x", "认定": "1"}], dict(minimum_competitors=3, anchors=1, below_minimum={}))
