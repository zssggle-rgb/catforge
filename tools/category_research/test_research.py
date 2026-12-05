import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inventory
import research as r


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.state = self.base / "state.json"
        self.run = {"scope": {"category_code": "A", "category_name": "测试", "cutoff": "2026-12-05",
                              "region": "地区", "channel": "渠道", "period": "一期", "version": "一",
                              "snapshot": "v1"}, "skill": "skill", "run_id": "v1", "completed": {},
                    "sku_index": {"A1": ["AX", "甲", "甲"], "A2": ["BX", "乙", "乙"]},
                    "questions": [dict(number=i, title="问题", question="含义", method="调研") for i in (1, 2)]}
        r.save(self.state, r.dump(self.run))
        self.row = dict(number=1, run_id="v1", status="部分覆盖", summary="本期结果", gaps=["下一项调查"],
                        sources=[dict(id="S", title="研究", publisher="作者", location="fact-pack:batch",
                                      period="当期", accessed="2026-12-05", method="原始调查")],
                        findings=[dict(id="F", section="observations", title="规模", result="量额", use="估算",
                                       kind="测量", confidence="同口径", review_status="candidate",
                                       evidence_refs=[dict(source_id="S", locator="表1")])])

    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            r.main(["--state", str(self.state), *map(str, args)])
        return output.getvalue()

    def test_order_idempotency_and_publish(self):
        with self.assertRaises(ValueError):
            r.publish(self.run, self.base / "pub")
        second = dict(self.row, number=2, status="查过但缺证据", findings=[])
        with self.assertRaises(ValueError):
            r.record_one(self.state, second)
        receipt = self.base / "reply"
        r.save(receipt, r.dump(self.row))
        self.assertEqual(json.loads(self.cli("record", receipt))["number"], 2)
        self.cli("record", receipt)
        with self.assertRaises(ValueError):
            r.record_one(self.state, dict(self.row, summary="冲突"))
        r.record_one(self.state, second)
        self.assertIsNone(json.loads(self.cli("next")))
        self.cli("report", self.base / "pub")
        self.cli("report", self.base / "pub")
        data = r.read(self.base / "pub/市场研究.json")
        self.assertEqual(len(data["sources"]), 1)
        self.assertEqual(len(data["coverage"]), 2)
        self.assertEqual(data["observations"][0]["category_code"], "A")
        (self.base / "pub/市场研究.md").write_text("修改")
        with self.assertRaises(ValueError):
            self.cli("report", self.base / "pub")

    def test_bad_receipts_do_not_change_progress(self):
        bad = [dict(run_id="other"), dict(status="已覆盖"), dict(sources=[]), dict(findings=[]),
               dict(sources=self.row["sources"] * 2),
               dict(findings=[dict(self.row["findings"][0], evidence_refs=[dict(source_id="missing", locator="图1")])])]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                r.record_one(self.state, dict(self.row, **change))
        self.assertEqual(r.read(self.state), self.run)

    def test_pair_identity_and_conflicts(self):
        models = [dict(brand="甲", model="ax", match_status="本批已匹配", sku="A1"),
                  dict(brand="乙", model="BX", match_status="本批已匹配", sku="A2")]
        pair = dict(self.row["findings"][0], section="competitive_references", models=models,
                    compared_by="作者", purchase_question="比较两款")
        r.validate(dict(self.row, findings=[pair]), self.run)
        models[0]["sku"] = "A2"
        with self.assertRaises(ValueError):
            r.validate(dict(self.row, findings=[pair]), self.run)
        r.record_one(self.state, self.row)
        for row in [dict(self.row, number=2), dict(self.row, number=2, findings=[], status="查过但缺证据",
                         sources=[dict(self.row["sources"][0], title="另一个来源")])]:
            with self.assertRaises(ValueError):
                r.record_one(self.state, row)

    def test_worker_dispatch_resume(self):
        ok = dict(stdout=r.dump(self.row))
        second = dict(self.row, number=2, status="不适用", sources=[], findings=[], gaps=["范围为其他品类"])
        with patch("research.subprocess.run", side_effect=[type("Result", (), ok), TimeoutError()]):
            with self.assertRaises(TimeoutError):
                self.cli("run", "--worker", "mock")
        self.assertEqual(json.loads(self.cli("next"))["number"], 2)
        with patch("research.subprocess.run", return_value=type("Result", (), {"stdout": r.dump(second)})) as mock:
            self.cli("run", "--worker", "mock")
            self.cli("run", "--worker", "mock")
            self.assertEqual(mock.call_count, 1)

    def test_refresh_and_unicode_model(self):
        self.assertEqual(r.model_key("XⅡPro"), r.model_key("XIIPRO"))
        self.assertNotEqual(r.model_key("XⅡPro"), r.model_key("XⅡ"))
        self.run.update(guide_hashes={}, inventory_config={})
        self.run["scope"]["project_id"] = "factory"
        self.run["completed"]["1"] = self.row
        newer = dict(self.run, scope=dict(self.run["scope"], version="二"), run_id="v2", completed={})
        r.inherit(newer, self.run, [2], "新增来源")
        self.assertEqual(r.next_task(newer)["number"], 2)
        self.assertEqual(newer["completed"]["1"]["inherited_from"], "v1")
        newer["scope"]["snapshot"] = "different"
        with self.assertRaises(ValueError):
            r.inherit(newer, self.run, [1], "新快照")

    def test_init_and_inventory(self):
        config = r.ROOT / "configs/category-research/air-conditioner.json"
        nodes = [("sku", dict(model_code="A", model_name="X", registered_brand={"brand_name":"甲"})),
                 ("parameter", dict(model_code="A", field="if_sus", raw="挂式")),
                 ("weekly_retail", dict(model_code="A", channel="线上", period_label="W1", amount_cny="10", quantity_units="2")),
                 ("weekly_retail", dict(model_code="A", channel="线上", period_label="W1", amount_cny=None, quantity_units="0"))]
        node_path = self.base / "nodes.jsonl"
        node_path.write_text("".join(json.dumps(dict(kind=k, data=v))+"\n" for k,v in nodes))
        manifest = dict(category="AC", batch_key="hash", nodes={"sku":1},
                        output_sha256={"nodes":hashlib.sha256(node_path.read_bytes()).hexdigest()})
        m = self.base / "manifest.json"
        m.write_text(r.dump(manifest))
        res = inventory.summarize(self.base, r.read(config)["inventory"])
        self.assertEqual(res["excluded"]["缺数量或金额"], 1)
        self.assertEqual(res["weekly"][0]["mean"], "5.00")
        ix = self.base / "inventory.json"
        ix.write_text(r.dump(res))
        self.state = self.base / "new.json"
        self.cli("init", "--config", config, "--manifest", m, "--inventory", ix)
        self.cli("init", "--config", config, "--manifest", m, "--inventory", ix)
        self.assertEqual(len(r.read(self.state)["questions"]), 10)
        ix.write_text(r.dump(dict(res, snapshot="other")))
        with self.assertRaises(ValueError):
            self.cli("init", "--config", config, "--manifest", m, "--inventory", ix)
        node_path.write_text("")
        with self.assertRaises(ValueError):
            inventory.summarize(self.base, r.read(config)["inventory"])
