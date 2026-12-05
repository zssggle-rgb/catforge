import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from batch import Batch, DETAIL, PROFILE_FILE, ProviderUnavailable, codex, load, save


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
        with patch("batch.subprocess.run", side_effect=invoke):
            self.assertEqual(codex("test", self.cfg), {"sample": True})
        with patch("batch.subprocess.run", return_value=type("Failed", (), {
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


if __name__ == "__main__":
    unittest.main()
