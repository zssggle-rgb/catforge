import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ac_claim_parameter_links as links
from verify_ac_claim_parameter_links import verify
from export_ac_gbrain_facts import PARAMETERS


class ClaimParameterTest(unittest.TestCase):
    def setUp(self):
        self.rules = links.load_rules()
        self.params = dict.fromkeys(PARAMETERS, "")
        self.params.update(model_code="AC1", fresh_ac="是", intelligent_voice="是", comfortable_wind="是",
                           conpacity="3500", refrigeration_num="1匹半", is_frequency="变频",
                           if_sus="挂式", temperature="冷暖", energy_level="新一级", hot_value="0")

    def match(self, text):
        return links.match_claim({"title":"", "description":text, "tag":""}, self.params, self.rules)

    def test_two_roles_and_exact_sentence(self):
        text = "支持远场语音控制。断网可控制开关、新风和温度。"
        hits = self.match(text)
        self.assertEqual(set(hits), {"fresh_ac","intelligent_voice"})
        e = hits["fresh_ac"][0]
        self.assertEqual(e["role"], "被控制的功能")
        self.assertEqual(e["quote"], text[e["start"]:])

    def test_conflict_missing_and_unrelated(self):
        self.params.update(fresh_ac="否", comfortable_wind="-")
        hits = self.match("独立新风和防直吹。新风道抑振。")
        self.assertEqual(set(hits), {"fresh_ac"})
        self.assertEqual([e["role"] for e in hits["fresh_ac"]], ["来源待核"])
        self.assertFalse(self.match("没有新风。采用全新风道。突破传统柜机送风局限。整机十年包修。"))

    def test_capacity_and_grade(self):
        hits = self.match("1.5匹适配15至23平米。额定制冷量为3.5kW。超一级能效。")
        self.assertEqual(hits["refrigeration_num"][0]["role"], "规格对应")
        self.assertEqual([x["role"] for x in hits["conpacity"]], ["能力背景","额定数值对应"])
        self.assertEqual(hits["energy_level"][0]["role"], "等级口径待核")
        self.assertEqual(self.match("最大制热量达8000W")["hot_value"][0]["role"], "额定值待核")

    def test_component_conditions_and_no_fabricated_extreme_output(self):
        hits = self.match("星芒式新风口。以动态优化压缩机速度实现55℃制冷、-32℃制热。")
        self.assertEqual(hits["fresh_ac"][0]["role"], "相关部件")
        self.assertEqual(set(hits), {"temperature","is_frequency","fresh_ac"})
        self.assertFalse(self.match("满足大冷量需求。柜机般风量。"))

    def test_only_existing_fields_are_linked(self):
        self.assertFalse(self.match("柜机风量高达1350m³/h。PET拉丝覆膜月岩灰面板。"))
        hits = self.match("月岩灰面板、PET拉丝覆膜，配星芒式新风口。")
        self.assertEqual(set(hits), {"fresh_ac"})
        self.assertEqual(hits["fresh_ac"][0]["role"], "相关部件")

    def test_snapshot_join_and_output(self):
        slot = {"slot":2,"title":"柔风与新风","description":"新风四档可调。","tag":"差异化定位",
                "evidence_id":"model_point_comparison:1:slot2"}
        claim = {**slot,"model_code":"AC1","period":"2026-10","row_id":"1","table":"public.model_point_comparison"}
        param = {"table":"public.kt_dim","raw":self.params}
        snap = {"model_code":"AC1","parameter_record":param,"manufacturer_statements":{"row_id":"1","slots":[slot]}}
        def source(kind, data):
            return json.dumps({"slug":f"sources/ac-{kind}","body":"```json\n"+json.dumps(data)+"\n```"})
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d/"facts"
            rows = [source("params-2026-10-ac1",param),source("facts-2026-10-ac1",snap),
                    source("claim-2026-10-ac1-slot2",claim)]
            src.write_text("\n".join(rows))
            out = links.build(src,"2026-10",d/"batch",1)
            self.assertEqual(out["summary"]["relations"],2)
            stored,forward,backward = [],[],[]
            for slug, targets in out["links"].items():
                self.assertTrue(slug.startswith("analysis/ac-claim-param-"))
                self.assertEqual(len(targets),3)
                self.assertIn("sources/ac-claim-2026-10-ac1-slot2",targets)
                body = (d/"batch"/"pages"/(slug+".md")).read_text().split("\n---\n",1)[1]
                stored.append(json.dumps({"slug":slug,"model_code":"AC1","body":body}))
                forward.extend(f"{slug}\t{t}" for t in targets)
                backward.extend(f"{t}\t{slug}" for t in targets)
            for name,data in (("stored",stored),("forward",forward),("back",backward)):
                (d/name).write_text("\n".join(data))
            checks = (d/"batch",src,"2026-10",d/"stored",d/"forward",d/"back")
            self.assertEqual(verify(*checks)["verified_relations"],2)
            (d/"back").write_text("\n".join(backward[:-1]))
            with self.assertRaisesRegex(ValueError,"backlinks"):
                verify(*checks)
            with self.assertRaisesRegex(ValueError,"new output"):
                links.build(src,"2026-10",d/"batch",1)
            with self.assertRaisesRegex(ValueError,"count"):
                links.build(src,"2026-10",d/"other",3)
            src.write_text("\n".join(rows + rows[:1]))
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                links.read_facts(src,"2026-10")
            claim["title"] = "后来修改"
            src.write_text("\n".join(rows[:2]+[source("claim-2026-10-ac1-slot2",claim)]))
            with self.assertRaisesRegex(ValueError,"differs"):
                links.read_facts(src,"2026-10")
