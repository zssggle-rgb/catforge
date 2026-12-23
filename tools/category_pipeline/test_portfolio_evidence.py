"""Offline contract tests. Deliberately reuse local IDs and unrelated wording."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from check_portfolio_evidence import audit_evidence
from check_portfolio_decisions import digest
from check_portfolio_value import audit_value, check_links, check_review, fresh_views, views, VALUE_METHOD, GROUNDS
from test_operating_portfolio import example


@unittest.skipUnless(shutil.which("node"), "node required for pinned replay")
class EvidenceTests(unittest.TestCase):
    def test_new_batch_rejects_changed_choice_and_withdrawn_local_work(self):
        stats = audit_value(self.inputs, self.rows, self.fresh)
        self.assertEqual((stats["changes"], stats["shared"], stats["omitted"]), (1, 1, 1))
        self.assertEqual(stats["no-baseline"], 1)
        for mutate in (
            lambda r, a: r["plan"].update(refs=[["M1", "unknown"]]),
            lambda r, a: r["calls"][0].update(input=digest({"prior_answer": r["plan"]})),
            lambda r, a: a[0].update(tradeoff="改写内容"),
            lambda r, a: r["active"]["local"].update(M1="撤下的工作"),
        ):
            batch = deepcopy(self.fresh)
            group = next(rec for rec in batch if rec["result"]["active"])
            result = group["result"]
            mutate(result, group["answers"])
            del result["id"]
            result["id"] = digest(result)
            for answer in group["answers"]:
                answer["id"] = result["id"]
            with self.assertRaises(ValueError):
                audit_value(self.inputs, self.rows, batch)

    def test_fresh_batch_rebuilds_views_without_prior_judgments(self):
        by_key = views(self.inputs, self.rows, self.results, self.captures)
        for row, view in fresh_views(self.inputs, self.rows):
            self.assertEqual(digest(view), digest(by_key[row["key"]]))
            if not view["total"]:
                continue
            base = dict(focus="M1", edge=None, tradeoff="选择服务", refs=[["M1", "reason"]])
            check_links(view, base)
            check_links(view, dict(base, refs=[], tradeoff=None))
            for refs in ([], [["M1", "wrong"]], [["M2", "reason"]], [["M1"]]):
                with self.assertRaises(ValueError):
                    check_links(view, dict(base, refs=refs))
        with self.assertRaises(ValueError):
            audit_value(self.inputs, self.rows, self.results)

    def test_review_integrity_and_local_scope(self):
        by_key = views(self.inputs, self.rows, self.results, self.captures)
        key = next(k for k, f in by_key.items() if f["total"])
        facts = by_key[key]
        other = next(k for k in by_key if k != key)
        self.assertEqual(check_review(by_key[other], None, {"input": other, "skipped": True}), "skipped")
        plan = {"local": {"M1": "核实"}}
        request = dict(method=VALUE_METHOD, phase="audit", facts=facts, plan=plan)
        reply = dict(hold=False, omit=["M1"], effect="market", note=sorted(GROUNDS)[0])
        receipt = dict(input=key, source=digest(plan), verdict=reply,
                       calls=[dict(input=digest(request), raw=json.dumps(reply))])
        self.assertEqual(check_review(facts, plan, receipt), "market")
        for bad in (dict(note="新编的对手功效"), dict(omit=["M2"]), dict(hold=1), dict(effect="unknown")):
            changed = deepcopy(receipt)
            changed["calls"][0]["raw"] = json.dumps(dict(reply, **bad))
            with self.assertRaises(ValueError):
                check_review(facts, plan, changed)
        with self.assertRaises(ValueError):
            check_review(facts, plan, dict(receipt, verdict=dict(reply, hold=True)))
        with self.assertRaises(ValueError):
            check_review(dict(facts, values={}), plan, receipt)

    @classmethod
    def setUpClass(cls):
        cls.inputs = [example("small"), example("large")]
        for data in cls.inputs:
            d = data["decision_inputs"]
            d["axes"] = {"A": "使用便利"}
            for p in d["products"]:
                sku = p["sku"]
                p["purchase"]["audience"] = {"group": "test"}
                p["purchase"]["headings"] = {"h": "title"}
                p["purchase"]["reasons"]["reason"]["uses"][0].update(
                    scene="daily", question="how", task="prepare", criterion="easy")
                p["sources"][0]["links"][0].update(axes=["A"], parameters=["field"])
                p["sources"].append(dict(kind="parameter", evidence_id="ref", field="field",
                                         label="size", value=sku, boundary="registered"))
            d["panels"].append(dict(d["panels"][0], channel="empty", included=[]))
        root = Path(__file__).resolve().parent
        src = """
import {readFileSync} from "node:fs";
import {portfolioInputs} from "./portfolio-input.mjs";
import {judgePortfolio,portfolioAnswer} from "./portfolio-judgment.mjs";
import {comparisonReader} from "./portfolio-evidence.mjs";
import {valueMethod} from "./portfolio-value.mjs";
const cases=JSON.parse(readFileSync(0,"utf8")),rows=portfolioInputs(cases),results=[],fresh=[];
const read=comparisonReader(cases,rows);
for(const row of rows){
  const complete=async ({phase,facts,invalid})=>{
    if(phase==="audit") return JSON.stringify({hold:false,omit:[],note:"可供复查"});
    if(phase==="decide" && !invalid) return "{}";
    const edge=Object.keys(facts.edges).at(phase==="decide"?-1:0);
    const focus=facts.edges[edge].owner;
    return JSON.stringify({focus,edge,move:"compare",why:"可比较",action:"核对购买线索",
      risk:"可能波动",response:"暂不变更",switchWhen:"下次复核",local:{}});
  };
  const result=await judgePortfolio(rows,row,complete,AbortSignal.timeout(3000));
  results.push({result,answers:row.facts.entries.map(e=>portfolioAnswer(rows,result,e.sku))});
  const current=await judgePortfolio(rows,row,async q=>{
    if(q.phase==="audit")return JSON.stringify({hold:false,omit:["M1"],effect:"changes",
      note:"产品依据支持有限的分工或比较"});
    const v=JSON.parse(await complete(q));
    return JSON.stringify({...v,local:{M1:"核对"},tradeoff:"试用不同环境",refs:[[v.focus,"reason"]]});
  },AbortSignal.timeout(3000),read,valueMethod);
  fresh.push({result:current,answers:row.facts.entries.map(e=>portfolioAnswer(rows,current,e.sku))});
}
console.log(JSON.stringify([rows,results,fresh]));
"""
        run = subprocess.run(["node", "--input-type=module", "-e", src], cwd=root.parent/"openclaw"/"manager-answer",
                             input=json.dumps(cls.inputs), check=True, text=True, capture_output=True, timeout=10)
        cls.rows, cls.results, cls.fresh = json.loads(run.stdout)
        with TemporaryDirectory() as folder:
            def pin(name, items):
                path = Path(folder)/name
                path.write_text("".join(json.dumps(x, ensure_ascii=False, separators=(",", ":"))+"\n"
                                        for x in items), encoding="utf-8")
                return [str(path), sha256(path.read_bytes()).hexdigest()]
            args = ["node", str(root/"replay_portfolio_judgment.mjs"), *pin("agenda", cls.rows), "evidence",
                    *pin("old", cls.results), *pin("inputs", [{"data": d} for d in cls.inputs])]
            proc = subprocess.run(args, check=True, capture_output=True, text=True, timeout=10)
            cls.captures = list(map(json.loads, proc.stdout.splitlines()))
            cls.bad_pin = subprocess.run([*args[:-1], "invalid"], capture_output=True, timeout=10)
            # Even with a matching batch hash a completed review is not eligible for re-voting.
            resume = [*args[:4], "value-resume", "unused", *args[-2:], *pin("complete", cls.fresh)]
            cls.revote = subprocess.run(resume, capture_output=True, timeout=10)

    def test_changed_decision_and_empty_market(self):
        stats = audit_evidence(self.inputs[::-1], self.rows, self.results, self.captures[::-1])
        self.assertEqual(stats["groups"], 2)
        self.assertEqual(stats["changed_direction"], 1)
        self.assertEqual(stats["bilateral"], 1)
        self.assertEqual(stats["external"], 2)
        self.assertNotEqual(self.bad_pin.returncode, 0)
        self.assertIn("只恢复同版未收到响应的决定", self.revote.stderr.decode())

    def test_private_paths_and_invocation_cannot_diverge(self):
        for case in (
            lambda c, q: c["directions"].pop(),
            lambda c, q: c["directions"][0].update(source="wrong"),
            lambda c, q: c["directions"][0]["weekly"][0]["other"].update(price=999),
            lambda c, q: c["products"][0]["reasons"][0]["uses"][0].update(scene="wrong"),
            lambda c, q: c["products"][0]["reasons"][0]["uses"][0].update(drivers=[]),
            lambda c, q: c["products"][0]["parameters"][0].update(boundary=None),
            lambda c, q: q[0].update(evidence={}),
            lambda c, q: q[-1].update(input=q[0]["input"]),
            lambda c, q: q[-1]["evidence"]["products"][0].update(quotes=[]),
            lambda c, q: q[-1].update(evidence=q[-2]["evidence"]),
            lambda c, q: q.pop(),
        ):
            altered = deepcopy(self.captures)
            row = next(x for x in altered if x["requests"])
            case(row["catalogue"], row["requests"])
            with self.assertRaises(ValueError):
                audit_evidence(self.inputs, self.rows, self.results, altered)
        with self.assertRaises(ValueError):
            audit_evidence(self.inputs, self.rows, self.results, self.captures[:1])
        with self.assertRaises(ValueError):
            audit_evidence(self.inputs, self.rows, self.results, self.captures*2)
