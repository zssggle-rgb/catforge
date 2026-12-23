// Internal QA on an explicitly pinned input. Default only indexes the authorised scope.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {buildFacts} from "../openclaw/manager-answer/decision-facts.mjs";
import {preparePurchases,comparePurchases} from "../openclaw/manager-answer/purchase-study.mjs";
import {loadPurchaseStudy} from "../openclaw/manager-answer/runtime.mjs";

const [file,digest,mode="index",...args]=process.argv.slice(2);
const input=readFileSync(file);
assert.equal(createHash("sha256").update(input).digest("hex"),digest);
const lines=s=>s.toString().trim().split("\n").map(JSON.parse);
const plans=new Map();
for (const {data} of lines(input)) {
  const {model,sku}=data.own.identity;
  const options={own:model,lookup:"model",view:"diagnosis",category_code:data.scope.category_code,version:data.version};
  const ctx=buildFacts(data,options,model,"销量及市场份额");
  const plan=preparePurchases(ctx,data.decision_inputs);
  assert(!plans.has(sku));
  plans.set(sku,plan);
  if (mode==="index") console.log(JSON.stringify(plan));
}
assert(plans.size && ["index","live","replay","refresh"].includes(mode));
if (mode!=="index") {
  const expected=new Map([...plans.values()].flatMap(plan=>Object.values(plan.pairs).map(pair=>[pair.key,pair])));
  if (mode==="live") {
    const [root,...subjects]=args;
    assert(subjects.length && subjects.every(s=>plans.has(s)) && new Set(subjects).size===subjects.length);
    const complete=await loadPurchaseStudy(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",root);
    for (const sku of subjects) for (const pair of Object.values(plans.get(sku).pairs)) {
      const raw=await comparePurchases(pair,complete,AbortSignal.timeout(140000));
      console.log(JSON.stringify({id:pair.key,...raw}));
    }
  } else if (mode==="refresh") {
    // Reuse replies only for the exact same model input and subject. Rebuild the
    // derived checks from scratch. Never take a manually selected alternative.
    const [root,...files]=args;
    assert(files.length);
    const prior=new Map();
    for (const path of files) for (const record of lines(readFileSync(path))) {
      assert(!prior.has(record.id),"ambiguous receipt");
      prior.set(record.id,record.attempts);
    }
    let complete;
    for (const pair of expected.values()) {
      const cache=prior.get(pair.key);
      if (!cache && !complete) complete=await loadPurchaseStudy(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",root);
      let i=0;
      const run=cache ? async()=>cache[i++] : complete;
      const raw=await comparePurchases(pair,run,AbortSignal.timeout(140000));
      if (cache) assert.deepEqual(cache,raw.attempts);
      console.log(JSON.stringify({id:pair.key,...raw}));
    }
  } else {
    for (const path of args) for (const record of lines(readFileSync(path))) {
      const pair=expected.get(record.id);
      assert(pair,"unexpected or duplicated receipt");
      let i=0;
      const got=await comparePurchases(pair,async()=>record.attempts[i++],new AbortController().signal);
      assert.deepEqual({id:pair.key,...got},record);
      expected.delete(pair.key);
    }
    assert.equal(expected.size,0,"incomplete replay");
    console.log(JSON.stringify({subjects:plans.size,status:"replayed"}));
  }
}
