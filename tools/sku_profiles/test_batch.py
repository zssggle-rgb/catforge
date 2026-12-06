import json
import fcntl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from batch import Batch, DETAIL, PROFILE_FILE, ROOT, ProviderUnavailable, codex, digest, load, release_version, save
from compact import apply_edits, expand_detail, expand_profile, excerpts, relevant_terms


def split():
    items = []
    for key, dim, name, ref in [("S01", "卖点", "切换光照", "E2"), ("A01", "客群", "读者", "E1"),
                                ("T01", "任务", "看清书页", "E2"), ("C01", "关注点", "可调范围", "E2")]:
        items.append({"id": key, "name": name, "dimension": dim, "knowledge": [], "statement": name,
                      "prominence": "主推", "interpretation": "原文归纳", "confidence": "可回查",
                      "evidence": [{"ref": ref, "excerpt": "读者" if ref == "E1" else "灯光可调"}]})
    return {"positioning": {"statement": "方便阅读", "evidence": ["E1"]}, "items": items,
            "relations": [{"from": "C01", "to": "S01", "relation": "由卖点回应", "scope": "灯光档位"},
                          {"from": "S01", "to": "P.level", "relation": "关联本款参数", "scope": "三级"}]}


def profile():
    return {"产品定义画像": {"整款定位": "阅读", "本款价值主张": [
        {"编号": "M1", "本款承诺": "灯光可调", "顾客利益": "看清书页", "卖点明细": ["S01"], "支持范围": "仅指档位"}],
        "支撑与配套卖点": []}, "购买决策因素画像": {"客户需求": [
            {"编号": "Q1", "目标客群": ["A01"], "需求表述": "读者在阅读时调到合适的亮度",
             "使用场景": [], "用户任务": ["T01"], "购买选择标准": [
                 {"原生关注点": "C01", "选择标准": "有几个档", "改变取舍的场景": [], "回应": [
                     {"编号": "M1", "卖点明细": ["S01"], "依据作用": "直接回应", "贡献": "三级可选"}]}]}]},
        "后续跨款分析": {"候选价值战场": [{"编号": "B1", "名称": "阅读照明", "入围需求编号": ["Q1"], "入围理由": "可调"}],
                        "候选价值驱动因素": [{"编号": "D1", "候选战场编号": "B1", "需求编号": "Q1",
                                     "选择标准编号": "C01", "产品依据编号": ["M1"], "比较问题": "可调档位",
                                     "适用条件": "阅读光照", "比较指标": "档数", "证据状态": "标称"}]}}


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {"skill": "skills/catforge-sku-profile", "model": "mock", "attempts": 2, "timeout_seconds": 10,
                    "inventory": "inventory.json", "research": "research.json", "output": "run",
                    "expected_count": 2, "project_id": "p", "category_code": "LAMP",
                    "parameter_source": "dim", "statement_source": "claims"}
        self.product = {"brand": "测试", "model": "L", "parameters": {"level": 3}, "statements": [
            {"slot": 1, "kind": "audience_text", "title": "读者", "description": "经常阅读", "row_id": 1},
            {"slot": 2, "kind": "selling_point", "title": "灯光可调", "description": "三级灯光", "row_id": 1}]}
        save(self.root / "inventory.json", {"snapshot": "s", "products": dict.fromkeys(["L2", "L1"], self.product)})
        save(self.root / "research.json", {"scope": {"project_id": "p", "category_code": "LAMP",
                                                     "version": "1", "snapshot": "s"},
                                         "run_id": "research", "knowledge": []})
        self.calls = []

    def worker(self, prompt, _):
        value = json.loads(prompt.split("本款输入：\n", 1)[1].split("\n上次输出", 1)[0])
        second = "items" in value
        self.calls.append((value["sku"], second))
        return profile() if second else split()

    def test_order_limit_resume_and_validation(self):
        batch = Batch(self.cfg, self.root, self.worker)
        self.assertEqual(batch.run(1), 0)
        self.assertEqual(batch.run(), 0)
        self.assertEqual(self.calls, [("L1", False), ("L1", True), ("L2", False), ("L2", True)])
        self.assertEqual(batch.report(), {"已校验": 2})
        detail = load(batch.out / "L1" / DETAIL)
        value = load(batch.out / "L1" / PROFILE_FILE)
        self.assertEqual(value["产品定义画像"]["本款价值主张"][0]["相关参数"], ["P.level"])
        self.assertEqual(detail["items"][0]["evidence"][0]["excerpt"], "灯光可调")
        self.assertEqual(value["购买决策因素画像"]["目标客群原文"][0]["title"], "读者")
        (batch.out / "L1" / PROFILE_FILE).write_text("{}")
        batch.run(1)
        self.assertEqual(self.calls[-1], ("L1", True))
        self.assertEqual(len(self.calls), 5)

    def test_original_one_pass_without_baseline(self):
        rules = (ROOT / self.cfg["skill"] / "SKILL.md").read_bytes()
        cfg = dict(self.cfg, model_io="five_dimensions", skill_sha256=digest(rules))
        prompts = []
        def worker(prompt, _):
            prompts.append(prompt)
            return {"pos": ["阅读照明", "E1.1"], "items": [
                ["A1", "读者", "经常阅读", "明", "定位", "E1.1", ""],
                ["S1", "调光", "可调灯光", "明", "主推", "E2.1 P.level", ""]],
                "relations": [["A1", "看重", "S1", "E1 E2"]],
                "notes": {"E2.1": "亮度口径未说明", "E1": ""}}
        batch = Batch(cfg, self.root, worker, sku="L1")
        self.assertEqual(batch.run(), 0)
        self.assertEqual(batch.run(), 0)
        self.assertEqual(len(prompts), 1)
        self.assertTrue(prompts[0].startswith(rules.decode()))
        result = load(batch.out / "L1/五维分析.json")
        self.assertEqual(result["source_slots"]["E2"]["item_ids"], ["S1"])
        self.assertEqual(result["relations"][0]["relation"], "看重")
        self.assertIn("P.level", result["relations"][1]["evidence"])
        self.assertFalse((batch.out / "L1" / PROFILE_FILE).exists())
        with self.assertRaisesRegex(ValueError, "审阅版本不同"):
            Batch(dict(cfg, skill_sha256="wrong"), self.root, worker)

    def test_profile_failure_resume_from_detail(self):
        def failing(prompt, config):
            value = self.worker(prompt, config)
            if "产品定义画像" in value:
                value["后续跨款分析"]["候选价值驱动因素"][0]["选择标准编号"] = "C99"
            return value
        batch = Batch(self.cfg, self.root, failing)
        self.assertEqual(batch.run(1), 1)
        self.assertTrue((batch.out / "L1" / DETAIL).is_file())
        self.assertFalse((batch.out / "L1" / PROFILE_FILE).exists())
        self.assertEqual(batch.report(), {"待重试": 1, "待处理": 1})
        Batch(self.cfg, self.root, self.worker).run(1)
        self.assertEqual(self.calls.count(("L1", False)), 1)

    def test_release_configuration_and_discovery(self):
        cfg = load(ROOT / "configs/sku-profile/air-conditioner.json")
        skill = ROOT / cfg["skill"]
        self.assertEqual(release_version(cfg), (skill / "VERSION").read_text().strip())
        self.assertEqual(cfg["skill_sha256"], digest((skill / "SKILL.md").read_bytes()))
        self.assertTrue((ROOT / ".agents/skills/catforge-sku-profile").samefile(skill))
        for change in ({"skill_version": None}, {"skill_version": "0.0.0"}, {"skill_sha256": ""},
                       {"model_io": "compact"}, {"profile_views": False}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                release_version(dict(cfg, **change))

    def test_two_views_share_one_analysis_and_keep_conditions_separate(self):
        release = load(ROOT / "configs/sku-profile/air-conditioner.json")
        cfg = dict(self.cfg, model_io="five_dimensions", profile_views=True,
                   skill_sha256=release["skill_sha256"], skill_version=release["skill_version"])
        answer = {"pos": ["阅读照明", "E2"], "items": [
            ["A1", "读者", "阅读人群", "明", "定位", "E1.1", ""],
            ["T1", "阅读", "看清书页", "归", "需", "E1.1", ""],
            ["T2", "选择亮度档位", "切换档位", "归", "需", "E2.2", ""],
            ["S1", "调光", "可调灯光", "明", "主", "E2.1", ""],
            ["S2", "三级", "三档", "明", "配", "E2.2", ""],
            ["C1", "灯光可调性", "能否调光", "归", "需", "E2.1", ""]],
            "groups": [["主", "按需调光", "S1 S2"]], "relations": [],
            "notes": {"参数": "档数不能表示亮度范围"},
            "questions": [["阅读照明调节", "核心选购因素", "E2.1", "阅读时能调光吗", "A1", "", "T1", [
                ["C1", "能否调节", "S1", "S2@T2", "同档位比较"]]]],
            "drivers": [["Q1", "C1", "M1", "A1 T1", "可用调光范围", "亮度范围", "相同光源下比较可用范围", "E1.1", "E2.2"]]}
        calls = []
        def worker(prompt, _):
            calls.append(prompt)
            return answer
        batch = Batch(cfg, self.root, worker, sku="L1")
        self.assertEqual(batch.run(), 0)
        self.assertEqual(batch.run(), 0)
        self.assertEqual(len(calls), 1)
        result = load(batch.out / "L1/五维分析.json")
        self.assertEqual([(r["from"], r["to"]) for r in result["relations"]], [("C1", "S1")])
        receipt = load(batch.out / "L1/执行记录.json")
        for record in (load(batch.out / "运行清单.json"), receipt, result):
            self.assertEqual(record["skill_version"], cfg["skill_version"])
            self.assertEqual(record["skill_sha256"], cfg["skill_sha256"])
        need = result["购买决策因素画像"]["购买问题"][0]
        self.assertEqual((need["因素名称"], need["本款角色"]), ("阅读照明调节", "核心选购因素"))
        self.assertEqual(need["角色依据"], [{"片段": "E2.1", "原文": "灯光可调"}])
        standard = need["选择标准"][0]
        self.assertEqual((standard["产品分组"], standard["比较前提"]), (["M1"], ["S2"]))
        self.assertEqual(result["产品定义画像"]["整款定位"], result["positioning"])
        self.assertEqual(standard["比较前提关联"], [{"卖点": "S2", "目标": "T2"}])
        self.assertIn("参数：档数不能表示亮度范围", result["review_observations"])
        driver, = result["候选价值驱动因素"]
        self.assertEqual((driver["客户需求"], driver["本款价值主张"], driver["用户任务"]), ("Q1", ["M1"], ["T1", "T2"]))
        self.assertEqual((driver["直接回应卖点"], driver["比较前提卖点"]), (["S1"], ["S2"]))
        self.assertEqual(set(driver["原文依据"]), {"E1", "E2"})
        self.assertEqual(driver["差异化依据"][0]["片段"], "E2.2")
        from five_dimensions import add_profiles
        for groups in ([["配", "少了一项", "S1"]], [["主", "引用客群", "A1"]]):
            with self.assertRaises(ValueError):
                add_profiles(dict(answer, groups=groups), result)
        with self.assertRaisesRegex(ValueError, "比较前提"):
            add_profiles(dict(answer, questions=[["照明", "辅助考虑因素", "E2.1", "问题", "A1", "", "", [["C1", "标准", "S1", "S1", "档位"]]]]), result)
        for name, role, refs in (("", "重点比较因素", "E1.1"), ("照明", "不明角色", "E2.1"),
                                 ("照明", "重点比较因素", "E9.9")):
            with self.subTest(name=name, role=role), self.assertRaisesRegex(ValueError, "购买决策因素"):
                add_profiles(dict(answer, questions=[[name, role, refs, *answer["questions"][0][3:]]]), result)
        for position, wrong in ((0, "Q2"), (1, "C9"), (2, "M2"), (3, "A1 U9 T1"), (3, "T1"), (3, "A1"), (7, "E9.9"), (8, "")):
            row = list(answer["drivers"][0])
            row[position] = wrong
            with self.subTest(position=position, wrong=wrong), self.assertRaises(ValueError):
                add_profiles(dict(answer, drivers=[row]), result)
        self.assertEqual(add_profiles(dict(answer, drivers=[]), result)["候选价值驱动因素"], [])

    def test_scene_changes_a_linked_choice_and_differs_from_goal(self):
        from five_dimensions import validate_scenes
        items = {"U1": {"dimension": "场景", "name": "同住者已经入睡"},
                 "T1": {"dimension": "任务", "name": "看清书页"}}
        need = {"使用场景": ["U1"], "用户任务": ["T1"], "选择标准": [{"关注点": "C1"}]}
        edges = {("U1", "对应关注点", "C1")}
        validate_scenes([need], items, edges)
        validate_scenes([dict(need, 使用场景=[])], {"T1": items["T1"]}, set())
        with self.assertRaisesRegex(ValueError, "受影响的目标或标准"):
            validate_scenes([need], items, {("U1", "对应关注点", "C2")})
        with self.assertRaisesRegex(ValueError, "没有对应的购买需求"):
            validate_scenes([], items, edges)
        items["U1"]["name"] = "看清书页"
        with self.assertRaisesRegex(ValueError, "重名"):
            validate_scenes([need], items, edges)

    def _completed_release(self):
        release = load(ROOT / "configs/sku-profile/air-conditioner.json")
        cfg = dict(self.cfg, model_io="five_dimensions", profile_views=True, skill_version=release["skill_version"],
                   skill_sha256=release["skill_sha256"], scheduling={"initial_workers": 1, "max_workers": 2})
        answer = {"pos": ["阅读时按需调光", "E2"], "items": [
            ["S1", "灯光可调", "调整阅读照明", "明", "主", "E2.1", ""]],
            "groups": [["主", "阅读时按需调光", "S1"]], "notes": {}, "relations": [], "questions": [], "drivers": []}
        batch = Batch(cfg, self.root, lambda *_: answer)
        self.assertEqual(batch.run(), 0)
        return batch

    def test_field_notes_reach_model_and_pin_a_new_run(self):
        report = load(self.root / self.cfg["research"])
        fields = ["level", "empty"]
        report["field_review"] = [dict(field=k, knowledge_ids=[]) for k in fields]
        save(self.root / self.cfg["research"], report)
        old = self._completed_release()
        config = self.root / "category.json"
        facts = self.root / "facts.json"
        save(facts, {"inputs": {"sku_attributes": {"table": "dim", "parameter_fields": fields}}})
        save(config, dict(scope=report["scope"], field_dictionary="fields.json", fact_config=str(facts)))
        item = dict(label="档位", meaning="可选范围", boundary="照度另查", status="已解释")
        dictionary = dict(version="1", project_id="p", category_code="LAMP", source_table="dim",
                          fields=dict.fromkeys(fields, item), basis="原表", missing_policy="缺值未知")
        save(self.root / "fields.json", dictionary)
        cfg = dict(old.cfg, category_research_config=str(config))
        self.assertEqual(Batch(cfg, self.root).audit()["SKU数"], 2)
        with self.assertRaisesRegex(ValueError, "新的输出目录"):
            Batch(cfg, self.root).run()
        inputs = []
        def worker(prompt, config):
            inputs.append(json.loads(prompt.split("本款输入：\n")[-1]))
            return old.worker(prompt, config)
        cfg["output"] = "annotated"
        new = Batch(cfg, self.root, worker)
        self.assertEqual(new.run(), 0)
        self.assertEqual(inputs[0]["参数"], {"P.level": 3})
        self.assertEqual(inputs[0]["属性字段释义"], {"P.level": list(item.values())})
        self.assertEqual(load(new.out / "运行清单.json")["field_dictionary"], new.dictionary.stamp)
        with self.assertRaisesRegex(ValueError, "没有定义"):
            new.dictionary.for_parameters(["P.unknown"])
        save(self.root / "fields.json", dict(dictionary, basis="修订"))
        with self.assertRaisesRegex(ValueError, "新的输出目录"):
            Batch(cfg, self.root).run()

    def test_release_resume_checks_manifest_and_only_repairs_damaged_sku(self):
        batch = self._completed_release()
        path = batch.out / "运行清单.json"
        old = dict(load(path), pipeline_sha256="e2f5356859ed08bbbba27ee99673fbafc6cfe30f5354e98bb6860cd2790557ae")
        save(path, old)
        with patch.object(batch, "worker", wraps=batch.worker) as model:
            batch.cfg["scheduling"] = {"max_workers": 1}
            self.assertEqual(batch.run(), 0)
            model.assert_not_called()
            (batch.out / "L2/五维分析.json").write_text("{}")
            self.assertEqual(batch.run(), 0)
            self.assertEqual(model.call_count, 1)
            self.assertTrue(batch.cached_result("L2"))
        self.assertEqual(load(path), old)
        for change in ({"pipeline_sha256": "unknown"}, {"model": "different"}, {"input_sha256": "changed"}):
            save(path, dict(old, **change))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "输入、规则或计算版本变化"):
                batch.audit()

    def test_readback_validates_source_evidence_and_scope_without_model(self):
        batch = self._completed_release()
        with patch.object(batch, "worker", side_effect=AssertionError("unexpected model call")):
            summary = batch.audit()
            self.assertEqual(summary["SKU数"], 2)
            self.assertEqual(len(summary["需业务复核"]), 2)
            folder = batch.out / "L1"
            row = load(folder / "五维分析.json")
            row["items"][0]["evidence"][0]["excerpt"] = "不属于这个型号"
            save(folder / "五维分析.json", row)
            receipt = load(folder / "执行记录.json")
            receipt["original_sha256"] = digest((folder / "五维分析.json").read_bytes())
            save(folder / "执行记录.json", receipt)
            with self.assertRaisesRegex(ValueError, "L1 核验失败.*条目原文"):
                batch.audit()

    def test_only_one_writer_or_auditor_at_a_time(self):
        batch = self._completed_release()
        with (batch.out / ".lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for operation in (batch.run, batch.audit):
                with self.assertRaises(BlockingIOError):
                    operation()

    def test_cli_audit_and_resume_with_configured_concurrency(self):
        batch = self._completed_release()
        config = self.root / "category.json"
        save(config, batch.cfg)
        common = ["batch.py", "--config", str(config), "--data-root", str(self.root)]
        from batch import main
        for args in (common, common + ["--audit-only"]):
            with patch("sys.argv", args), patch("profile_engine.subprocess.run", side_effect=AssertionError):
                self.assertEqual(main(), 0)
        with patch("sys.argv", common + ["--audit-only", "--limit", "1"]), self.assertRaises(SystemExit):
            main()
        (batch.out / "运行清单.json").unlink()
        with self.assertRaisesRegex(ValueError, "缺运行清单"):
            batch.run()

    def test_incomplete_detail_or_unverifiable_quote(self):
        for mutate in (lambda d: d["items"].pop(0),
                       lambda d: d["items"][0]["evidence"][0].update(excerpt="编造"),
                       lambda d: d["items"][0]["knowledge"].append("不存在")):
            def invalid(_prompt, _cfg):
                result = split()
                mutate(result)
                return result
            batch = Batch(self.cfg, self.root, invalid)
            self.assertEqual(batch.run(1), 1)
            self.assertFalse((batch.out / "L1" / DETAIL).exists())

    def test_refuses_changed_inputs_and_invalid_cohort(self):
        Batch(self.cfg, self.root, self.worker).run(1)
        changed = dict(self.cfg, model="replacement")
        with self.assertRaisesRegex(ValueError, "输出目录"):
            Batch(changed, self.root, self.worker).run()
        with self.assertRaisesRegex(ValueError, "名单数"):
            Batch(dict(self.cfg, expected_count=3), self.root)
        data = load(self.root / "inventory.json")
        data["snapshot"] = "other"
        save(self.root / "inventory.json", data)
        with self.assertRaisesRegex(ValueError, "快照"):
            Batch(self.cfg, self.root)

    def test_provider_stops_without_looping(self):
        def unavailable(*args):
            raise ProviderUnavailable("quota")
        batch = Batch(self.cfg, self.root, unavailable)
        with self.assertRaises(ProviderUnavailable):
            batch.run()
        self.assertEqual(batch.report(), {"待重试": 1, "待处理": 1})
        self.assertEqual(len(load(batch.out / "L1/执行记录.json")["attempts"]), 1)

    def test_cli_process(self):
        def invoke(command, **kwargs):
            self.assertEqual(kwargs["input"], "test")
            Path(command[command.index("-o") + 1]).write_text('```json\n{"sample":true}\n```')
            return type("Done", (), {"returncode": 0})
        with patch("profile_engine.subprocess.run", side_effect=invoke):
            self.assertEqual(codex("test", self.cfg), {"sample": True})
        with patch("profile_engine.subprocess.run", return_value=type("Failed", (), {
            "returncode": 1, "stderr": "ERROR: usage limit reached"})):
            with self.assertRaises(ProviderUnavailable):
                codex("test", self.cfg)

    def test_documented_partial_need_and_text_lists(self):
        def partial(prompt, config):
            result = self.worker(prompt, config)
            if "产品定义画像" in result:
                row = result["购买决策因素画像"]["客户需求"][0]
                row.update(购买选择标准=[], 原文依据=["E2"])
                result["后续跨款分析"]["候选价值驱动因素"] = []
                result["产品定义画像"]["本款价值主张"][0]["支持范围"] = ["限标称档位", "未测阅读舒适度"]
            return result
        batch = Batch(self.cfg, self.root, partial)
        self.assertEqual(batch.run(1), 0)
        result = load(batch.out / "L1" / PROFILE_FILE)
        row = result["购买决策因素画像"]["客户需求"][0]
        self.assertEqual(row["未关联维度"], ["购买选择标准"])
        self.assertIn("E2", row["原文依据"])
        self.assertEqual(row["购买选择标准"], [])
        self.assertEqual(result["产品定义画像"]["本款价值主张"][0]["支持范围"], "限标称档位\n未测阅读舒适度")

    def test_compact_runs_only_selected_sku_and_reads_verified_detail(self):
        data = load(self.root / "inventory.json")
        for p in data["products"].values():
            for r in p["statements"]:
                r["role"] = r["kind"]
        save(self.root / "inventory.json", data)
        calls = []
        def worker(prompt, config):
            data = json.loads(prompt.split("本款输入：\n", 1)[1])
            calls.append(data["sku"])
            if "原句" in data:
                return {"pos": ["阅读灯", "E1.1 E2 E2.1"], "items": [
                    ["S01", "调光", "E2.1", "", "主", "明", "可调灯光"],
                    ["A01", "读者", "E1.1", "", "需", "明", "读者"],
                    ["T01", "看书", "E1.2", "", "需", "归", "看清书页"],
                    ["C01", "调光范围", "E2.1", "", "需", "归", "比较档位"]],
                    "edges": [["S01", "P.level", "档数"], ["T01", "C01", "阅读"],
                              ["C01", "S01", "可调"]]}
            self.assertTrue((self.root / "trial/L2" / DETAIL).is_file())
            return {"claims": [["M1", "主", "S01", "可调光", "阅读", "只指档位"]],
                    "needs": [["Q1", "看清书页", "A01", "", "T01", "阅读",
                               [["C01", "档位多少", "", "S01", [["S01", "P.level", "按档位比较"]], "三级"]]]],
                    "fields": [["B1", "阅读", "Q1", "需要调光"]], "drivers": [
                        ["D1", "B1", "Q1", "C01", "M1", "档数", "相同光源", "档位", "标称"]]}
        cfg = dict(self.cfg, model_io="compact", output="trial")
        b = Batch(cfg, self.root, worker, sku="L2")
        self.assertEqual(b.run(), 0)
        self.assertEqual(calls, ["L2", "L2"])
        self.assertEqual(load(b.out / "运行清单.json")["sku_order"], ["L2"])
        self.assertEqual(load(b.out / "L2" / DETAIL)["positioning"]["evidence"], ["E1", "E2"])
        self.assertFalse((b.out / "L1").exists())
        receipt = load(b.out / "L2/执行记录.json")
        self.assertTrue(all(a["prompt_bytes"] and a["reply_bytes"] for a in receipt["attempts"]))
        value = load(b.out / "L2" / PROFILE_FILE)
        replies = value["购买决策因素画像"]["客户需求"][0]["购买选择标准"][0]["回应"]
        self.assertEqual([r["依据作用"] for r in replies], ["直接回应", "比较条件"])
        self.assertEqual(replies[1]["条件依据"], ["P.level"])
        with self.assertRaisesRegex(ValueError, "没有 SKU"):
            Batch(cfg, self.root, worker, sku="absent")

    def test_compact_rejects_missing_evidence_and_ambiguous_claim(self):
        base = {"source_slots": {"E1": {"title": "调光", "description": "读书，三级调光。"}},
                "parameters": {}}
        anchors = excerpts(base["source_slots"])
        self.assertEqual(anchors["E1.3"], ("E1", "三级调光"))
        terms = {"K1": {"title": "亮度", "aliases": ["调光"], "result": "", "use": ""},
                 "K2": {"title": "声音", "result": "", "use": ""}}
        self.assertEqual(set(relevant_terms(base, terms, None)), {"K1"})
        with self.assertRaises(KeyError):
            expand_detail({"pos": ["定位", "E1"], "items": [
                ["S01", "灯光", "E1.99", "", "主", "明", "可调"]], "edges": []}, anchors)
        answer = {"claims": [[k, "主", "S01", "灯光", "阅读", "档数"] for k in ("M1", "M2")],
                  "needs": [["Q1", "阅读", "", "", "", "", [["C01", "档数", "", "S01", [], "灯"]]]],
                  "fields": [], "drivers": []}
        with self.assertRaisesRegex(ValueError, "指定所属主张"):
            expand_profile(answer, {"positioning": {"statement": "阅读"}, "items": [{"id": "S01"}]})

    def test_repair_preserves_prior_answer(self):
        before = {"edges": [["C1", "S1"]]}
        after = apply_edits(before, [[["edges", 0, 1], "S2"], [["edges", "-"], ["C2", "S1"]]])
        self.assertEqual(after["edges"], [["C1", "S2"], ["C2", "S1"]])
        self.assertEqual(before["edges"], [["C1", "S1"]])
        with self.assertRaises(ValueError):
            apply_edits(before, [[["edges", -1], "invalid"]])


if __name__ == "__main__":
    unittest.main()
