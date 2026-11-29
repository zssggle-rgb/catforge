import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ac_claim_parameter_links as links
from ac_disclosed_specs import build_disclosures, extract_specs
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

    def test_circulation_and_panel_disclosures(self):
        def claim(title, desc, slot):
            return {"title":title,"description":desc,"tag":"","evidence_id":f"row1:slot{slot}"}
        claims = {4:claim("挂机身材柜机风量","",4), 5:claim("循环风量","大循环风量1350m³/h。",5),
                  6:claim("面板","月岩灰面板、PET拉丝覆膜，搭配星芒式新风口。",6),
                  7:claim("独立新风","新风量60m³/h。",7)}
        pages = build_disclosures("AC1","2026-10",claims,links.sentences)
        airflow = pages["analysis/ac-claim-spec-2026-10-ac1-circulation-airflow"]
        self.assertEqual([(r["slot"],r["spec_slots"]) for r in airflow[2]],[(4,[5]),(5,[5])])
        self.assertEqual(airflow[3][5][0]["raw_value"],"1350m³/h")
        kinds = extract_specs(claims[6],links.sentences)
        self.assertEqual(set(kinds),{"panel-color","panel-finish","outlet-design"})
        self.assertEqual(kinds["panel-finish"][0][-1],"PET拉丝覆膜")
        self.assertEqual(set(extract_specs(claims[7],links.sentences)),{"fresh-airflow"})
        self.assertFalse(build_disclosures("AC1","2026-10",{4:claims[4]},links.sentences))
        ambiguous = claim("无需扩孔125m³/h大风量","无需扩孔新风量达125m³/h，扩孔可达246m³/h，室内颗粒物洁净空气量大于300m³/h。",10)
        specs = extract_specs(ambiguous,links.sentences)
        self.assertEqual(set(specs),{"fresh-airflow"})
        self.assertEqual({e[-1] for e in specs["fresh-airflow"]},{"125m³/h","246m³/h"})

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
