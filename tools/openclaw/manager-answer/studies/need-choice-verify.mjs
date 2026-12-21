import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { weekStart } from "./PR-03-verify.mjs";

function check(ok) {
  if (!ok) throw Error("同题选择、产品证据、成交范围或追问原件不一致。");
}

function canonical(v) {
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  if (!v || typeof v !== "object") return JSON.stringify(v);
  const keys = Object.keys(v).sort((a,b) => Buffer.compare(Buffer.from(a),Buffer.from(b)));
  return "{" + keys.map(k => JSON.stringify(k)+":"+canonical(v[k])).join(",") + "}";
}

const digest = x => typeof x === "string" && /^[a-f0-9]{64}$/u.test(x);
const unique = x => x.length === new Set(x).size;

function expected(args) {
  const choice = {market:null,brand:null,need:null,band:null,week:null,weeks:4,
    compare_week:null,opening:null,campaign:null,script:null};
  if (args.need_choice) Object.assign(choice,args.need_choice);
  else Object.assign(choice,{market:args.market,brand:args.brand,need:args.line_need,band:args.line_band ?? null,
    week:args.week ?? null,weeks:args.weeks,compare_week:args.compare_week ?? null});
  return {choice,channel:args.channel ?? null,focus_need:args.focus_need ?? null,
    focus:args.message_focus ?? null,conditions:args.conditions ?? []};
}

function supplyProof(data,request) {
  const {choice,channel} = request, s = data.decision.supply;
  const p = data.portfolio_plan, r = data.coverage_review;
  if (!s) return check(!p && data.decision.outcome !== "prototype");
  check(s.market === choice.market && s.channel === channel && (!choice.brand || s.brand === choice.brand) &&
    (!choice.need || choice.need === s.need) && s.current.length === choice.weeks &&
    (!choice.week || weekStart(choice.week) === weekStart(s.current.at(-1))) &&
    (!choice.compare_week || weekStart(choice.compare_week) === weekStart(s.previous.at(-1))) &&
    unique(s.members) && unique(s.alternatives) && unique(s.union) && s.alternatives.every(x=>s.members.includes(x)));
  if (s.value_tests.length || data.decision.outcome === "prototype") {
    check(s.comparable && !s.pending.length && !s.alternatives.length && s.value_tests.length && s.union.length >= 2);
    for (const t of s.value_tests) {
      check(t.skus.length===t.models.length && unique(t.skus) && new Set(t.models).size>=2 &&
        t.skus.every(x=>s.union.includes(x) && !s.members.includes(x)) && t.evidence_ids.length>=2 &&
        (!choice.band || t.band===choice.band) && digest(t.proof_sha256));
      if (p) check(r.opportunities.some(g=>g.market===s.market && g.band===t.band && g.need_key===s.need &&
        g.value_code===t.value && g.direction==="test_new" && g.comparable && g.standards.some(x=>
          x.standard===t.standard && same(x.prerequisites,t.prerequisites)) &&
        g.fields.some(f=>f.code===t.field && t.skus.every(x=>f.reference_skus.includes(x))) &&
        t.skus.every((x,i)=>g.competitors.some(y=>x===y.sku && y.model===t.models[i] &&
          t.evidence_ids.includes(y.evidence_id) && Number(y.revenue)>0))));
    }
  }
  const sources = data.decision.sources;
  check(sources.some(x=>x.question_id==="PI-01" && x.period===s.current.at(-1) && digest(x.analysis_id)));
  if (!p) return check(s.members.includes(data.strategy.product.sku) && data.strategy.task_keys.includes(s.need));
  const b = p.business;
  check(r.remove_skus===null && b.selection.market===s.market && b.brand===s.brand &&
    p.layout_week===s.current.at(-1) && same(b.windows,{current:s.current,previous:s.previous}) &&
    r.weekly_version===s.weekly_version && r.price_period===s.price_period &&
    same(s.members,b.members.map(x=>x.sku).sort()) && same(s.members,p.roles.map(x=>x.identity.sku).sort()) &&
    s.alternatives.every(sku=>r.links.some(l=>l.sku===sku && l.need===s.need && l.evidence_ids.length && l.fields.length)));
}

export function verifyChoice(data,args) {
  const {schema_version,analysis_id,report,gaps,follow_ups,provenance,generation,reply,...body}=data;
  const {decision,version,strategy:s}=body;
  const query = expected(args);
  check(schema_version==="1.2" && !reply && ["rules","fallback"].includes(generation) &&
    same(gaps,decision.gaps) && same(query,decision.request) && decision.method_version==="1.0" &&
    !!s===!!args.need_choice && (!args.version || args.version===version));
  const raw = ["suggestions-v1",s?"ChoiceData":"LineData",body,query,report,follow_ups,provenance.evidence];
  check(createHash("sha256").update(canonical(raw)).digest("hex")===analysis_id);
  const rows = decision.sources;
  check(unique(rows.map(x=>x.question_id)) && rows.length===report.findings.length &&
    rows.every((x,i)=>x.version===version && (!x.analysis_id || digest(x.analysis_id)) &&
      (x.channel===null || x.channel===query.channel) &&
      report.findings[i].detail===x.fact+x.limitation+x.reconsider &&
      provenance.evidence[i].field_path==="/decision/sources/"+i));
  supplyProof(data,query);
  if (s) {
    check(rows[0].question_id==="CS-01" && digest(rows[0].analysis_id) && rows[0].channel===null &&
      rows[1].question_id==="PI-02" && rows[1].channel===query.channel &&
      !!s.competitor===!!args.competitor && s.product.sku!==s.competitor?.sku &&
      same(s.checks.map(c=>c.condition),query.conditions) && s.peer_checks.every(c=>query.conditions.some(d=>same(c.condition,d))));
    check(s.copies.every(c=>c.revision.sku===s.product.sku && c.qualified.every(i=>c.quoted.includes(i))) &&
      same([...(s.claim?.source_ids ?? []),...s.copies.map(c=>c.revision.evidence_id)],rows[0].evidence_ids));
    if (s.claim) check(s.claim.product_node===s.product.node && digest(s.claim.binding) && s.quotes.length &&
      s.standard && s.question);
    if (s.campaign_binding) check(s.claim && digest(s.campaign_binding) && query.choice.campaign &&
      rows.some(x=>x.question_id==="CS-02" && digest(x.analysis_id) && same(x.evidence_ids,s.claim.source_ids)));
    if (s.script_binding) check(query.choice.script && s.script_binding===s.campaign_binding &&
      rows.some(x=>x.question_id==="CS-03" && digest(x.analysis_id) && same(x.evidence_ids,s.claim.source_ids)));
    if (decision.outcome==="iterate") check(s.checks.some(c=>c.status==="fail"));
    if (decision.outcome==="copy" || s.campaign_binding) check(s.claim && !query.choice.opening &&
      s.checks.every(c=>c.status==="pass"));
  }
  return true;
}
