// One bounded comparison at a time. The model proposes relationships, not facts,
// reference numbers, weights, discounts or operating actions.
import { createHash } from "node:crypto";
import { indexPurchases, profileFor } from "./purchase-index.mjs";
import { compareValues, outcomeTexts } from "./value-comparison.mjs";

const hash = s=>createHash("sha256").update(JSON.stringify(s)).digest("hex");
const sorted = xs=>[...new Set(xs)].sort();
const version = "purchase-study-v1";

function brief(p) {
  const reasons = {};
  for (const [key,v] of Object.entries(p.uses)) {
    reasons[key] = {role:v.role,benefit:v.benefit,
      situations:sorted(v.paths.map(u=>[u.task,u.scene,u.criterion ?? u.question].filter(Boolean).join(" · "))),
      claims:sorted(v.paths.flatMap(u=>u.originals))};
  }
  return {position:p.position, audience:sorted(Object.values(p.audience)), reasons};
}

function registration(a,b) {
  const fields = p=>{
    const out = new Map();
    for (const r of p.sources.filter(s=>s.kind==="parameter" && s.field)) {
      out.set(r.field,out.has(r.field) ? null : r);
    }
    return out;
  };
  const x=fields(a), y=fields(b);
  return sorted([...x.keys()]).filter(k=>x.get(k) && y.get(k)).map(k=>{
    const l=x.get(k), r=y.get(k);
    return {field:k,label:l.label,a:l.value,b:r.value,refs:[l.evidence_id,r.evidence_id]};
  });
}

function sharedHeadings(a,b) {
  const canonical = s=>s.normalize("NFKC").toLowerCase().replace(/\s+/gu," ").trim();
  const rows = [];
  for (const [first,x] of Object.entries(a.headings)) {
    for (const [second,y] of Object.entries(b.headings)) {
      if (canonical(x)===canonical(y)) rows.push({text:x,refs:[first,second]});
    }
  }
  return rows;
}

// Return only the checks attached to the reasons actually selected. They do
// not prove performance equivalence or supply new positive evidence.
function counterEvidence(pair, reasons) {
  const paths = reasons.flatMap(r=>r.paths);
  const fields = new Set(paths.flatMap(p=>p.fields));
  const origins = new Set(paths.flatMap(p=>p.evidence.map(k=>k.replace(/\/[^/]+$/u,""))));
  return {equalFields:pair.fields.filter(f=>fields.has(f.field) && f.a===f.b),
    commonTitles:pair.headings.filter(h=>h.refs.some(k=>origins.has(k)))};
}

export function preparePurchases(ctx, inputs) {
  const own = inputs.products.find(p=>p.sku===ctx.scope.sku);
  const a = profileFor(own,"A");
  const index = indexPurchases(ctx,inputs);
  const pairs = {};
  for (const row of index.filter(r=>r.focus.length)) {
    const product = inputs.products.find(p=>p.sku===row.sku);
    const b = profileFor(product,"B");
    if (!a || !b || !Object.keys(a.uses).length || !Object.keys(b.uses).length) continue;
    const fields = registration(own,product), headings = sharedHeadings(a,b);
    const view = {A:brief(a), B:brief(b), relation:row.role, shared:row.common,
      registration:fields.map(({label,a,b})=>[label,a,b]), markets:row.markets};
    if (headings.length) view.sharedManufacturerClaims = sorted(headings.map(h=>h.text));
    if (ctx.outcomes?.[row.sku])
      view.reviewedQuestions = outcomeTexts(compareValues(ctx,row.sku),ctx.sources).map(r=>r.text);
    const key = hash([version,ctx.scope,row.sku,view]);
    pairs[row.sku] = {key,a,b,fields,headings,view};
  }
  return {version,scope:ctx.scope,index,pairs};
}

function hypothesis(s) {
  if (typeof s!=="string" || s.trim().length<4 || s.length>180) throw Error("说明选购场景及仍待核验的条件");
  return s.trim();
}

export function readStudy(pair, answer) {
  const {a,b,view,key} = pair;
  const bind = (refs,p)=>{
    if (!Array.isArray(refs) || refs.length>3 || new Set(refs).size!==refs.length ||
        refs.some(k=>typeof k!=="string" || !Object.hasOwn(p.uses,k))) throw Error("只选对应一方真实存在的购买理由编号");
    return refs.map(id=>p.uses[id]);
  };
  const link = (v,kind)=>{
    const left=bind(v.a,a), right=bind(v.b,b);
    if (!left.length && !right.length) throw Error("无依据请省略该项");
    const both=!!left.length && !!right.length;
    if (kind==="entry" && !both) throw Error("共同入围须有双边依据");
    return {kind,left:sorted(v.a),right:sorted(v.b),
      counter:counterEvidence(pair,[...left,...right]),
      status:both ? "双边线索待核" : "单方线索待补", hypothesis:hypothesis(v.why),
      verify:kind==="entry" ? null : hypothesis(v.check)};
  };
  const rows = (name,max)=>{
    if (!Array.isArray(answer[name]) || answer[name].length>max) throw Error("请按模板及数量返回数组");
    return answer[name].map(v=>link(v,name));
  };
  const entry=rows("entry",2), choice=rows("choice",2), premium=rows("premium",3);
  const prices = view.markets.flatMap(m=>m.higher ? [{channel:m.channel,side:m.higher}] : []);
  const upgrades = premium.map(row=>{
    const applicable=prices.filter(p=>p.side==="A" ? row.left.length : row.right.length);
    if (!applicable.length) throw Error("价差不稳或缺乏高价方理由，请省略该项升级假设");
    return {...row,applicable};
  });
  return {key,subject:a.sku,partner:b.sku,entry,choice,premium:upgrades,
    doubt:hypothesis(answer.doubt), review:"hypotheses"};
}

export async function comparePurchases(pair, complete, signal) {
  let invalid;
  const attempts=[];
  for (let i=0;i<2;i++) {
    signal.throwIfAborted();
    const text = await complete({...pair.view,invalid},signal);
    attempts.push(text);
    try {
      const result = readStudy(pair,JSON.parse(text.replace(/^```(?:json)?\s*|\s*```$/gu,"")));
      return {result,attempts};
    } catch (error) {
      invalid = error instanceof SyntaxError ? "仅返回合法 JSON" : error.message;
    }
  }
  return {key:pair.key,review:"pending",attempts,invalid};
}
