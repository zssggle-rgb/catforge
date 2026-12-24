"""Cross-language checks using synthetic records only. Never request a model in CI."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from audit_portfolio_choice import _optional_sections, audit_batch
from check_portfolio_decisions import digest
from test_portfolio_candidates import fixture


@unittest.skipUnless(shutil.which("node"), "node required for offline replay")
class BlindChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = fixture()
        panels = d["decision_inputs"]["panels"]
        panels.append(dict(panels[0], channel="no basis", included=[]))
        cls.inputs = [d]
        root = Path(__file__).resolve().parents[1]/"openclaw"/"manager-answer"
        source = """
import {readFileSync} from "node:fs";
import {portfolioInputBatches} from "./portfolio-input.mjs";
import {portfolioCandidates} from "./portfolio-candidates.mjs";
import {portfolioQuestions} from "./portfolio-questions.mjs";
import {choiceFacts} from "./portfolio-choice.mjs";
import {judgeChoice, portfolioAnswer} from "./portfolio-judgment.mjs";
const inputs=JSON.parse(readFileSync(0,"utf8"));
const all=[];
for(const goal of ["销量及市场份额","销额"]){
 const batches=portfolioInputBatches(inputs,goal), rows=batches.map(t=>t.row);
 const c=portfolioCandidates(inputs,goal),books=portfolioQuestions(inputs,rows,c,goal);
 const packets=[],records=[];
 for(const [i,b] of batches.entries()){
  const facts=choiceFacts(b,books[i],c[i]);
  packets.push({key:b.row.key,facts});
  const [edge,pair]=Object.entries(facts.edges)[0]??[];
  const choice={focus:pair?.owner,edge,decision:"保留安排",why:"共同因素",defer:"新增任务不改变本期取舍",risk:"检查窗口"};
  const run=async req=>{
   if(req.phase==="challenge"&&!req.invalid)return "{}";
   if(req.phase==="audit")return JSON.stringify({hold:false,omit:["work"],note:"没有改变决定"});
   if(req.phase==="decide")return JSON.stringify({...choice,work:"新建文档",use:"展示理由",
     switchWhen:{member:choice.focus,metric:"price",direction:"up",effect:"重新比较"},response:"暂缓研究"});
   return JSON.stringify(choice);
  };
  const result=await judgeChoice(b.row,facts,run,AbortSignal.timeout(2000));
  records.push({result,answers:b.row.facts.entries.map(e=>portfolioAnswer(rows,result,e.sku))});
 }
 all.push([rows,c,books,packets,records]);
}
console.log(JSON.stringify(all));
"""
        result = subprocess.run(["node", "--input-type=module", "-e", source], cwd=root, timeout=15,
                                check=True, input=json.dumps(cls.inputs), text=True, capture_output=True)
        cls.batches = json.loads(result.stdout)

    def test_both_goals_and_incomplete_channel(self):
        for bundle in self.batches:
            rows = list(audit_batch(self.inputs, *bundle))
            self.assertEqual({r["status"] for r in rows}, {"reviewed", "no-baseline"})
            self.assertEqual(sum(bool(r["monitor"]) for r in rows), 1)
            self.assertFalse(any(r["findings"]["work"] for r in rows))

    def test_invalid_followup_preserves_an_independent_decision(self):
        facts = next(p["facts"] for p in self.batches[0][-2] if p["facts"]["aggregate"])
        base = dict(focus="M1", edge=None, refs=[], tradeoff=None, decision="维持分工",
                    work="核实前提", use="决定是否重排", switchWhen=dict(member="outside"))
        with self.assertRaises(ValueError):
            _optional_sections(dict(base), facts, False)
        _optional_sections(base, facts, True)
        self.assertEqual(base["withheld"], ["switchWhen"])
        self.assertEqual(base["work"], "核实前提")
        bad = dict(base, tradeoff="无原句", refs=[["M1", "missing"]], use=None)
        _optional_sections(bad, facts, True)
        self.assertEqual(bad["withheld"], ["tradeoff", "work"])
        self.assertEqual(bad["decision"], "维持分工")

    def test_resigned_wrong_basis_is_not_a_receipt(self):
        for change in ("answer", "visibility", "source", "restored", "extra", "missing"):
            batch = deepcopy(self.batches[0])
            record = next(z for z in batch[-1] if z["result"]["plan"])
            r = record["result"]
            if change == "visibility":
                r["calls"][1]["input"] = r["calls"][0]["input"]
            if change == "restored":
                r["active"]["work"] = r["plan"]["work"]
            if change == "source":
                packet = next(x for x in batch[-2] if x["key"] == r["input"])
                packet["facts"]["old"] = r["initial"]
                r["packet"] = digest(packet["facts"])
            if change == "extra":
                r["calls"].append(r["calls"][-1])
            if change == "missing":
                batch[-1].pop()
            if change == "answer":
                record["answers"][0]["decision"] = "另外行动"
            r["id"] = digest({k:v for k,v in r.items() if k != "id"})
            for answer in record["answers"]:
                answer["id"] = r["id"]
            with self.assertRaises(ValueError):
                list(audit_batch(self.inputs, *batch))
