"""Exercise candidate definition, deduplication, evidence offsets and unknowns with invented rows."""

import csv
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import ac_demand_candidates as demand
import compact_ac_scenes as compact
import complete_ac_demand as full
import group_ac_demand as grouped
import export_ac_demand_graph as graph
import publish_ac_demand_graph as publisher


class DemandCandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.csv = self.root / "mock.csv"
        self.statements = self.root / "statements.json"
        self.pack = SCRIPTS / "data" / "ac_demand_candidates_v1.tsv"
        self.rules = demand.definitions(self.pack)
        self.output = self.root / "review"

    def write_rows(self, *rows):
        fields = ["期次", "型号编码", "原表行ID", "型号", "品牌"]
        fields += [p + s for p in [*demand.SLOTS.values(), "目标人群"] for s in ("标签", "标题", "说明")]
        with self.csv.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fields)
            writer.writeheader()
            for i, row in enumerate(rows, 1):
                values = dict(期次="2026-10", 型号编码=f"AC0{i}", 原表行ID=str(i), 型号=f"A{i}", 品牌=f"B{i}")
                writer.writerow({**values, **row})

    def collect(self, *rows):
        self.write_rows(*rows)
        demand.collect(self.csv, "2026-10", self.statements)
        return json.loads(self.statements.read_text())["records"]

    def test_same_sku_multiple_tasks_roles_and_repeatability(self):
        sentence = "前句。  断网状态下仍可控制空调，另有安装选项。"
        r, s, unknown = self.collect(
            dict(核心定位说明=sentence, 商详TOP1标题="离线语音控制", 差异化定位说明="离线AI算法省电", 目标人群标题="关注电费"),
            dict(商详TOP1说明="蓝牙智联断网控制", 目标人群说明="只写家庭"),
            dict(目标人群说明="-", 核心定位说明="无"),
        )
        self.assertFalse(unknown["statements"])
        hits = list(demand.matches(r, self.rules))
        evidence = next(h for h in hits if h["code"] == "offline-control" and h["field"] == "核心定位说明")
        self.assertEqual(sentence[evidence["start"]:evidence["end"]], evidence["quote"])
        self.assertEqual(evidence["evidence_id"], "model_point_comparison:1:slot1")
        self.assertIn("offline-save", {h["code"] for h in hits})
        self.assertTrue(all(h["slot"] == 3 for h in hits if h["dimension"] == "关注点"))
        result = demand.propose(self.statements, self.pack, self.output)
        self.assertEqual(result, demand.propose(self.statements, self.pack, self.output))
        self.assertEqual(result["covered"], {"场景": 2, "任务": 2, "关注点": 1})
        with (self.output / "候选定义及数量.csv").open(encoding="utf-8-sig") as stream:
            row = next(r for r in csv.DictReader(stream) if r["候选编码"] == "offline-control")
            self.assertEqual((row["SKU数"], row["品牌数"]), ("2", "2"))
        self.assertEqual(result["files"]["逐款归属.csv"], demand.sha(self.output / "逐款归属.csv"))

    def test_excludes_other_objects_lists_negation_and_unconnected_goals(self):
        rows = self.collect(dict(商详TOP1说明="封闭空间散热差，室内新风。", 商详TOP2标题="不支持离线语音控制",
                                 其余卖点槽位9说明="离线语音风随声动鸿蒙AI省电。", 核心定位说明="省电",
                                 差异化定位说明="睡觉", 商详TOP4说明="低噪"),
                            dict(核心定位说明="新风增氧换气，引入室外鲜氧并排出室内污浊空气，解决密闭空间二氧化碳浓度高导致的憋闷问题"))
        codes = {h["code"] for h in demand.matches(rows[0], self.rules)}
        self.assertIn("outdoor-fit", codes)
        self.assertTrue({"windows", "ventilate", "offline-save", "offline-control", "sleep-quiet", "concern-energy"}.isdisjoint(codes))
        self.assertIn("ventilate", {h["code"] for h in demand.matches(rows[1], self.rules)})

    def test_invalid_contracts(self):
        self.write_rows(dict(), dict(型号编码="AC01"))
        with self.assertRaises(ValueError):
            demand.collect(self.csv, "2026-10", self.statements)
        with self.assertRaises(ValueError):
            demand.collect(self.csv, "2026-13", self.statements)
        self.write_rows()
        with self.assertRaises(ValueError):
            demand.collect(self.csv, "2026-10", self.statements)
        bad_rules = self.root / "invalid.tsv"
        lines = self.pack.read_text().splitlines()
        bad_rules.write_text("\n".join(lines + [lines[1]]) + "\n")
        with self.assertRaises(ValueError):
            demand.definitions(bad_rules)
        bad_rules.write_text(self.pack.read_text().replace("\toffline\n", "\tunknown-scene\n"))
        with self.assertRaises(ValueError):
            demand.definitions(bad_rules)
        self.statements.write_text("{}")
        with self.assertRaises(ValueError):
            demand.propose(self.statements, self.pack, self.output)

    def test_compact_scenes_deduplicate_and_distinguish_recovered_skus(self):
        groups = SCRIPTS / "data" / "ac_scene_groups_v2.tsv"
        self.collect(dict(目标人群标题="大客厅", 核心定位说明="客厅也适用。大空间"),
                     dict(商详TOP1说明="数字抽真空安装服务"),
                     dict(核心定位说明="不支持数字抽真空安装服务"),
                     dict(商详TOP2说明="全天放心开不怕电费涨", 目标人群标题="看重能效"))
        result = compact.summarize(self.statements, self.pack, groups, self.output)
        self.assertEqual((result["baseline_coverage"], result["coverage"]), (1, 3))
        self.assertEqual(result["group_counts"]["space"], 1)
        self.assertEqual(result, compact.summarize(self.statements, self.pack, groups, self.output))
        with (self.output / "逐款场景归属.csv").open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["场景归类状态"] for r in rows], ["原规则已有依据", "本次补识别", "待核原文", "本次补识别"])
        self.assertEqual(rows[1]["场景大类"], "选购、安装与维护")
        unknown = self.root / "missing.tsv"
        unknown.write_text(groups.read_text().replace("living,large-living,", ""))
        details = {k:v for k,v in self.rules.items() if v.dimension == "场景"}
        with self.assertRaises(ValueError):
            compact.scene_groups(unknown, details)
        unknown.write_text(groups.read_text().replace("draft,sleep,", "draft,living,sleep,"))
        with self.assertRaises(ValueError):
            compact.scene_groups(unknown, details)

    def test_nineteen_scenes_preserve_evidence_and_separate_distinct_conditions(self):
        self.collect(dict(核心定位说明="不开窗即可换气。", 商详TOP1说明="梅雨季。花粉"),
                     dict(商详TOP1说明="数字抽真空安装服务。全天放心开不怕电费涨"))
        packs = SCRIPTS / "data"
        previous = compact.summarize(self.statements, self.pack, packs / "ac_scene_groups_v2.tsv", self.output / "old")
        current = compact.summarize(self.statements, self.pack, packs / "ac_scene_groups_v3.tsv", self.output / "new")
        self.assertEqual(previous["coverage"], current["coverage"])
        self.assertEqual(current["coverage"], 2)
        self.assertEqual(current["version"], "ac-scene-groups-v3")
        self.assertEqual(len(current["group_counts"]), 19)
        for key in ("closed-windows", "damp", "air-pollution", "operation", "installation"):
            self.assertEqual(current["group_counts"][key], 1)
        evidence = []
        for directory in ("old", "new"):
            with (self.output / directory / "逐款场景原文.jsonl").open() as stream:
                hits = [json.loads(line) for line in stream]
                evidence.append([(h["sku"], h["code"], h["field"], h["start"], h["end"]) for h in hits])
        self.assertCountEqual(*evidence)
        mixed = self.root / "mixed.tsv"
        mixed.write_text((packs / "ac_scene_groups_v3.tsv").read_text().replace("ac-scene-groups-v3", "ac-scene-groups-v2", 1))
        with self.assertRaisesRegex(ValueError, "single scene grouping version"):
            compact.summarize(self.statements, self.pack, mixed, self.output / "mixed")

    def test_complete_view_preserves_provenance_without_filling_unsupported_skus(self):
        self.collect(dict(目标人群说明="拥有大客厅的家庭用户", 商详TOP4说明="18米远距送风实现全屋快速冷暖"),
                     dict(目标人群说明="需要380V电源的大空间用户", 商详TOP1说明="标准化安装服务，采用数字抽真空技术，使抽真空过程可视化"),
                     dict(目标人群说明="拥有大客厅的家庭用户"),
                     dict(目标人群说明="不关注大客厅的家庭用户", 商详TOP4说明="18米远距送风实现全屋快速冷暖"))
        data = SCRIPTS / "data"
        scenes = self.root / "scenes"
        small = compact.summarize(self.statements, self.pack, data / "ac_scene_groups_v4.tsv", scenes)
        self.assertEqual(len(small["group_counts"]), 15)
        extra = data / "ac_demand_additions_v2.tsv"
        result = full.complete(self.statements, self.pack, extra, scenes, self.output)
        self.assertEqual(result, full.complete(self.statements, self.pack, extra, scenes, self.output))
        self.assertEqual(result["dimensions"]["关注点"]["covered"], 2)
        with (self.output / "逐款三维归属.csv").open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["关注点归属依据"] for r in rows], [full.INFERRED,full.DIRECT,"无依据待核","无依据待核"])
        self.assertIn("安装新机时看清抽真空过程", rows[1]["任务（直接支持）"])
        with (self.output / "任务关注点逐条依据.jsonl").open() as stream:
            evidence = [json.loads(line) for line in stream]
        hit = next(h for h in evidence if h["sku"]=="AC01" and h["rule"]=="space-focus")
        self.assertEqual(hit["anchor"][0]["evidence_id"], "model_point_comparison:1:slot3")
        self.assertEqual(hit["support"][0]["evidence_id"], "model_point_comparison:1:slot7")
        (scenes / "逐款场景归属.csv").write_text("bad")
        with self.assertRaisesRegex(ValueError, "inputs differ"):
            full.complete(self.statements, self.pack, extra, scenes, self.output)

    def test_task_and_concern_rollup_deduplicates_but_retains_weak_evidence(self):
        self.collect(dict(目标人群说明="追求快速冷暖的家庭用户", 差异化定位说明="30秒速冷。开机后迅速达到舒适温度。到家前预冷"),
                     dict(目标人群说明="追求快速冷暖的家庭用户", 商详TOP1说明="30秒速冷"),
                     dict(目标人群说明="家庭用户"))
        data = SCRIPTS / "data"
        scenes = self.root / "scenes"
        compact.summarize(self.statements, self.pack, data / "ac_scene_groups_v4.tsv", scenes)
        full.complete(self.statements, self.pack, data / "ac_demand_additions_v2.tsv", scenes, self.output)
        groups = data / "ac_demand_groups_v1.tsv"
        out = self.root / "grouped"
        result = grouped.regroup(self.output, groups, out)
        self.assertEqual(result["covered"], {"任务":2,"关注点":2})
        self.assertEqual(result, grouped.regroup(self.output, groups, out))
        stats = grouped.read_rows(out / "分类与款数.csv")
        ready = next(r for r in stats if r["编码"]=="ready")
        self.assertEqual((ready["SKU数"],ready["有直接支持"],ready["仅本款推导"]), ("2","1","1"))
        rows = grouped.read_rows(out / "逐款归并明细.csv")
        self.assertEqual(rows[2]["任务（直接支持）"]+rows[2]["任务（仅推导）"], "")
        missing = self.root / "incomplete.tsv"
        missing.write_text(groups.read_text().replace("fast-start,arrival", "arrival"))
        with self.assertRaisesRegex(ValueError, "Unknown detail"):
            grouped.regroup(self.output, missing, out)
        missing.write_text(groups.read_text().replace("arrival,return-heat", "arrival,arrival"))
        with self.assertRaisesRegex(ValueError, "repeated detail"):
            grouped.load_groups(missing)
        (self.output / "任务关注点逐条依据.jsonl").write_text("{}")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            grouped.regroup(self.output, groups, out)

    def test_decision_view_requires_timed_energy_evidence(self):
        self.collect(dict(目标人群说明="关注电费支出的家庭用户", 商详TOP1说明="一年约省电360度"),
                     dict(目标人群说明="追求节能的家庭用户", 商详TOP1说明="超一级能效"),
                     dict(目标人群说明="关注电费支出的家庭用户", 商详TOP1说明="6年包修可节省800至2000元"),
                     dict(目标人群说明="追求家居美观的家庭用户", 商详TOP1说明="一年约省电360度"))
        data = SCRIPTS / "data"
        scenes = self.root / "scenes"
        compact.summarize(self.statements, self.pack, data / "ac_scene_groups_v4.tsv", scenes)
        extra = data / "ac_demand_additions_v2.tsv"
        criteria = data / "ac_decision_criteria_v1.tsv"
        background = data / "ac_demand_background_v1.txt"
        full.complete(self.statements, self.pack, extra, scenes, self.output, criteria=criteria, background=background)
        out = self.root / "specific"
        grouped.regroup(self.output, data / "ac_decision_groups_v2.tsv", out)
        rows = grouped.read_rows(out / "逐款归并明细.csv")
        self.assertIn("指定时长的耗电量或电费", rows[0]["关注点（仅推导）"])
        for r in rows[1:]:
            self.assertNotIn("指定时长的耗电量或电费", r["关注点（直接支持）"]+r["关注点（仅推导）"])
        self.assertEqual(rows[1]["关注点（直接支持）"]+rows[1]["关注点（仅推导）"], "")
        with self.assertRaisesRegex(ValueError, "both decision criteria"):
            full.complete(self.statements,self.pack,extra,scenes,self.output,criteria=criteria)

    def test_graph_reuses_source_identity_and_publishes_only_reviewed_pages(self):
        self.collect(dict(目标人群说明="关注电费支出的家庭用户", 商详TOP1说明="一年约省电360度",
                          差异化定位说明="断网状态下仍可控制空调"),
                     dict(目标人群说明="关注呼吸健康的家庭用户"))
        data = SCRIPTS / "data"
        scenes, classified = self.root / "scenes", self.root / "specific"
        compact.summarize(self.statements, self.pack, data / "ac_scene_groups_v4.tsv", scenes)
        full.complete(self.statements, self.pack, data / "ac_demand_additions_v2.tsv", scenes, self.output,
                      criteria=data / "ac_decision_criteria_v1.tsv", background=data / "ac_demand_background_v1.txt")
        grouped.regroup(self.output, data / "ac_decision_groups_v2.tsv", classified)
        approval = dict(period="2026-10", review_ref="test-review", scenes_manifest=demand.sha(scenes / "manifest.json"),
                        demand_manifest=demand.sha(classified / "manifest.json"))
        pages, manifest = graph.build(scenes, classified, approval)
        self.assertEqual((pages, manifest), graph.build(scenes, classified, approval))
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            graph.build(scenes, classified, {**approval, "scenes_manifest": "wrong"})
        slug = graph.profile_slug("2026-10", "AC01")
        self.assertIn("[[wiki/concepts/ac-demand-concern-running-cost]] · 本款联合推导", pages[slug])
        for slot in (3, 4):
            self.assertIn(f"[[sources/ac-claim-2026-10-ac01-slot{slot}]]", pages[slug])
        self.assertNotIn("ac01-slot4", pages[graph.profile_slug("2026-10", "AC02")])
        month = pages["analysis/ac-demand-2026-10-concern-running-cost"]
        self.assertEqual(month.count("[[sources/ac-sku-ac01]]"), 1)
        self.assertNotIn("ac02", month)
        stage, root = self.root / "stage", self.root / "brain"
        for key, body in pages.items():
            dest = stage / "pages" / (key + ".md")
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_text(body)
        (stage / "manifest.json").write_text(json.dumps(manifest))
        approval["graph_manifest_sha256"] = demand.sha(stage / "manifest.json")
        with self.assertRaisesRegex(ValueError, "Missing external source"):
            publisher.checked_pages(stage, root, manifest, approval)
        for source in re.findall(r"\[\[(sources/[^\]]+)\]\]", "\n".join(pages.values())):
            dest = root / (source + ".md")
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.touch()
        cli = MagicMock()
        cli.__enter__.return_value.return_value = dict(source_id="default", frontmatter=dict(
            project_id="catforge-test", category_code="AC", record_kind="fact_batch"))
        registered = json.dumps({"sources": [{"id": "default", "local_path": str(root)}]})
        receipt = self.root / "receipt.json"
        with patch.object(publisher.subprocess, "check_output", return_value=registered), \
                patch.object(publisher, "StdioBrain", return_value=cli), patch.object(publisher.subprocess, "run"), \
                patch.object(publisher, "verify", return_value={"verified_pages": len(pages)}):
            for _ in range(2):
                publisher.publish(stage, "brain", root, approval, receipt)
            self.assertEqual(json.loads(receipt.read_text())["verified_pages"], len(pages))
            (root / (slug + ".md")).write_text("another approved version")
            with self.assertRaisesRegex(ValueError, "Conflicting canonical"):
                publisher.publish(stage, "brain", root, approval, receipt)
            with self.assertRaisesRegex(ValueError, "Canonical root"):
                publisher.publish(stage, "brain", self.root / "wrong", approval, receipt)
