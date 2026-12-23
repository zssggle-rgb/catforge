"""End-to-end synthetic replay. No external model, account or production fixture."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from check_portfolio_decisions import digest
from check_portfolio_judgment import audit_judgments
from test_operating_portfolio import example


@unittest.skipUnless(shutil.which("node"), "node required for offline replay")
class JudgmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = [example("large"), example("small")]
        for d in cls.inputs:
            panel = d["decision_inputs"]["panels"][0]
            d["decision_inputs"]["panels"].append(dict(panel, channel="missing", included=[]))
        root = Path(__file__).resolve().parents[1]/"openclaw"/"manager-answer"
        source = """
import {portfolioInputs} from "./portfolio-input.mjs";
import {judgePortfolio,portfolioAnswer} from "./portfolio-judgment.mjs";
import {readFileSync} from "node:fs";
const proposals = {focus:"M1",edge:null,move:"verify",why:"对照走弱",action:"先查波动"};
const run = async ({phase,invalid})=>{
  if(phase==="audit")return JSON.stringify({hold:false,omit:["M1"],note:"局部待核"});
  if(phase==="decide")return JSON.stringify({...proposals,response:"部分采纳",switchWhen:"回升就复查",
    local:{M1:"待核方案",M2:"复核资料"}});
  if(phase==="challenge"&&!invalid)return "{}";
  return JSON.stringify({...proposals,risk:"单期敏感"});
};
const rows=portfolioInputs(JSON.parse(readFileSync(0,"utf8"))),out=[];
for(const row of rows){
  const result=await judgePortfolio(rows,row,run,AbortSignal.timeout(5000));
  out.push({result,answers:row.facts.entries.map(e=>portfolioAnswer(rows,result,e.sku))});
}
console.log(JSON.stringify([rows,out]));
"""
        test = subprocess.run(["node", "--input-type=module", "-e", source], cwd=root,
                              input=json.dumps(cls.inputs), capture_output=True, text=True, check=True, timeout=10)
        cls.rows, cls.results = json.loads(test.stdout)

    def test_blind_reread_and_local_withdrawal(self):
        result = audit_judgments(self.inputs, self.rows, self.results[::-1])
        self.assertEqual(dict(result), dict(shared=1, entries=4, calls=5, reviewed=1, **{"no-baseline": 1}))
        with self.assertRaises(ValueError):
            audit_judgments(self.inputs, self.rows, self.results[:1])
        with self.assertRaises(ValueError):
            audit_judgments(self.inputs, self.rows, self.results*2)

    def test_modified_input_receipt_or_decision_is_rejected_after_rehash(self):
        for mutate in (
            lambda r, a: r["calls"][1].update(input=digest(r["initial"])),
            lambda r, a: r["calls"][2].update(input=digest(r["plan"])),
            lambda r, a: r["plan"].update(focus="M2"),
            lambda r, a: r["challenge"].update(action="另一件事"),
            lambda r, a: r["active"]["local"].update(M1="待核方案"),
            lambda r, a: r["audit"].update(hold=True),
            lambda r, a: a[0].update(action="擅自换位"),
            lambda r, a: a[0].update(task="待核方案"),
            lambda r, a: a[0]["basis"].update(total=[0, 0]),
            lambda r, a: a[0].update(review="忽略反证"),
            lambda r, a: a[1].update(risks=[]),
            lambda r, a: a.pop(),
        ):
            altered = copy.deepcopy(self.results)
            row = next(x for x in altered if x["result"]["active"])
            r, answers = row["result"], row["answers"]
            mutate(r, answers)
            r.pop("id")
            r["id"] = digest(r)
            for answer in answers:
                answer["id"] = r["id"]
            with self.assertRaises(ValueError):
                audit_judgments(self.inputs, self.rows, altered)
