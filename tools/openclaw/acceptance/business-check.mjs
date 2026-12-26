// Offline only. No dependency on routing, generation, gold labels or scoring.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {contrasts, observations} from "./business-panel.mjs";

const method="business-audit-v1";
const instructions=readFileSync(new URL("business-review.md",import.meta.url),"utf8");
const hash=x=>createHash("sha256").update(JSON.stringify(x)).digest("hex");
export const requestDigest=input=>hash([method,instructions,input]);
export const reviewInstructions=instructions;
const named=x=>typeof x==="string" && !!x.trim();
const codes=new Set(["fact","overreach","conflict","unanswered","alternative","priority","reversal","check","support"]);

function bind({prompt,plan,answer,evidence},receipt) {
  const own=plan.subjects.find(s=>s.role==="own"), other=plan.subjects.find(s=>s.role==="competitor");
  assert.equal(plan.subjects.length,other ? 2 : 1);
  const inputs=receipt.decision_inputs;
  assert.ok(named(prompt) && named(plan.goal) && named(own.sku) && named(own.edition) &&
    named(own.version) && named(receipt.scope.project_id) && named(receipt.scope.category_code) &&
    named(answer.source) && answer.source===receipt.analysis_id && answer.version===receipt.version &&
    own.sku===receipt.own.identity.sku && inputs.weeks.length===8 && new Set(inputs.weeks).size===8);
  for (const s of plan.subjects) assert.ok(s.version===answer.version && s.edition===inputs.edition &&
    s.category_code===receipt.scope.category_code && inputs.products.some(p=>p.sku===s.sku &&
    p.role===(s===own?"subject":"peer")));
  assert.ok(evidence.length && new Set(evidence.map(f=>f.id)).size===evidence.length);
  for (const f of evidence) {
    assert.ok(/^F[0-9]+$/.test(f.id) && f.sku===own.sku && f.version===own.version &&
      f.edition===own.edition && named(f.text) && f.refs?.length && f.refs.every(named));
    if (f.peer) assert.ok((!other || f.peer===other.sku) &&
      inputs.products.some(p=>p.sku===f.peer && p.role==="peer"));
    if (f.channel) assert.ok((!plan.channel || plan.channel===f.channel) &&
      inputs.panels.some(p=>p.channel===f.channel && f.refs.includes(p.evidence_sha256)));
  }
  return {own,other,inputs};
}

// Only assess statements the user could see. An omitted unsafe field is not a claim.
export function visible(answer) {
  const section=label=>answer.sections.find(s=>s.label===label)?.body;
  const visible={answer:answer.headline,reason:section("判断依据"),
    caution:section("适用边界"),next:answer.action};
  for (const key of ["next","caution"]) if (answer.decision.omitted?.includes(key)) delete visible[key];
  return visible;
}

function gate(plan,decision,claims,evidence,peer) {
  if (!["reviewed","limited"].includes(decision.status)) return "status";
  if (decision.goal!==plan.goal) return "goal";
  if (!Array.isArray(decision.refs)) return "reference";
  const cited=decision.refs.map(id=>evidence.find(f=>f.id===id));
  if (!cited.every(Boolean)) return "reference";
  if (!cited.length && decision.status==="limited") return "withheld";
  if (!cited.length || !named(claims.answer) || !named(claims.reason)) return "incomplete";
  if (peer && !cited.some(f=>f.peer===peer.sku)) return "peer";
  // Presence is necessary but insufficient. The auditor checks attribution and direction.
  for (const field of Object.values(claims).filter(named)) {
    for (const [,n,unit] of field.matchAll(/(?<![\w.])(\d+(?:\.\d+)?)\s*(元|台|%|％)/gu)) {
      if (!cited.some(f=>f.channel ? f.measures?.[unit.normalize("NFKC")]?.includes(+n) :
        f.text.includes(n+unit))) return "quantity";
    }
  }
}

function request(record,inputs,own,other,claims,extra) {
  const {prompt,plan,evidence,answer}=record;
  const facts=Object.fromEntries(evidence.map(f=>[f.id,f.text]));
  if (evidence.some(f=>f.channel)) {
    facts.W={market:inputs.market,weeks:inputs.weeks};
    for(const [i,panel] of inputs.panels.entries()) {
      if (plan.channel && plan.channel!==panel.channel) continue;
      const rosters=(Array.isArray(extra) ? extra : [extra]).filter(r=>r?.channel===panel.channel);
      assert.ok(rosters.length<=1);
      facts["M"+(i+1)]=contrasts(inputs,panel,own.sku,other?.sku,rosters[0]);
    }
  }
  return {question:prompt,goal:plan.goal,channel:plan.channel,
    products:plan.subjects.map(({role,model})=>({role,model})),
    cited:answer.decision.refs,claims,facts};
}

// A broken review or an invented reference must not become an approval.
export function parseReview(raw,input) {
  const result=JSON.parse(raw.trim().replace(/^`{3}(?:json)?\s*|\s*`{3}$/gu,""));
  assert.ok(named(result.assessment) && Array.isArray(result.findings) && result.findings.length<=5);
  const findings=result.findings.map(({field,code,impact,refs,why})=>{
    assert.ok(Object.hasOwn(input.claims,field) && named(input.claims[field]) &&
      codes.has(code) && ["change","qualify"].includes(impact) && named(why) &&
      Array.isArray(refs) && refs.length && refs.every(id=>typeof id==="string" &&
        (id==="Q" || Object.hasOwn(input.facts,id))));
    return {field,code,impact,refs,why};
  });
  return {assessment:result.assessment,findings};
}

/**
 * @param {{prompt:string,plan:object,answer:object,evidence:object[]}} record Sealed visible answer.
 * @param {object} receipt Original diagnosis, bound to the same analysis ID.
 * @param {object|object[]|undefined} extra Independently sealed census, if available.
 * @param {(request:object)=>Promise<string>|string} complete Stateless review or captured reply.
 */
export async function audit(record,receipt,extra,complete) {
  let trace={method,record:hash(record)};
  try {
    const {own,other,inputs}=bind(record,receipt);
    const {plan,answer,evidence}=record, claims=visible(answer);
    const scope={project_id:receipt.scope.project_id,category_code:own.category_code,sku:own.sku,
      version:own.version,edition:own.edition,source:answer.source};
    trace={...trace,scope};
    const issue=gate(plan,answer.decision,claims,evidence,other);
    if (issue) return {...trace,status:issue==="withheld"?"limited":"invalid",issue};
    const input=request(record,inputs,own,other,claims,extra);
    const digest=requestDigest(input);
    trace={...trace,digest};
    if (Object.values(input.facts).some(f=>f.rosterMismatch)) return {...trace,status:"pending",issue:"roster"};
    trace.observations=Object.values(input.facts).filter(f=>f.ownQty).flatMap(observations);
    const raw=await complete({instructions,input,digest});
    const result=parseReview(raw,input);
    const status=result.findings.some(f=>f.impact==="change")?"revise":
      answer.decision.status==="limited"?"limited":result.findings.length?"qualify":"usable";
    return {...trace,...result,status};
  } catch {
    return {...trace,status:"pending",issue:trace.digest?"review":"input"};
  }
}
