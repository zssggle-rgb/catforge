// Private QA only. Feed JSONL from a frozen business receipt, never a model answer.
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {deepStrictEqual,strictEqual} from "node:assert";
import {managerCard} from "../openclaw/feishu-expert/card.mjs";
import {dispatch} from "../openclaw/manager-answer/dispatch.mjs";
import {createDecisionReader} from "../openclaw/manager-answer/decision.mjs";
import {weeklyBrief} from "../openclaw/manager-answer/weekly-brief.mjs";

const raw=readFileSync(process.argv[2]);
strictEqual(createHash("sha256").update(raw).digest("hex"),process.argv[3]);
const prompts=["经营五问","经营诊断","最近经营得怎么样？","哪些竞争对手正在对我产生威胁？",
  "与竞品相比有什么优势和不足？","卖点是否需要调整？","价格是否需要调整，为什么？"];
for(const line of raw.toString().trim().split("\n")){
  const {data}=JSON.parse(line);
  const {model,sku}=data.own.identity;
  const read=async(name,args)=>{
    strictEqual(name,"analyze_key_product_performance");
    deepStrictEqual(args,{own:model,lookup:"model",view:"diagnosis"});
    return structuredClone(data);
  };
  const unexpected=()=>{throw Error("unexpected model call")};
  const ops={read,decision:createDecisionReader(read,unexpected),pick:unexpected,classify:unexpected};
  const run=q=>dispatch(model+" "+q,AbortSignal.timeout(5000),ops);
  const a=await run(prompts[0]);
  strictEqual(a.decision.method,"weekly-five-v1");
  const bytes=Buffer.byteLength(JSON.stringify(managerCard(a)));
  for(const q of prompts) deepStrictEqual((await run(q)).text,a.text);
  const reverse=structuredClone(data);
  reverse.decision_inputs.products.reverse();
  reverse.decision_inputs.panels.reverse();
  deepStrictEqual(weeklyBrief({},reverse).text,a.text);
  const {version,headline,sections,report,action}=a;
  console.log(JSON.stringify({sku,model,version,headline,sections,report,action,bytes}));
}
