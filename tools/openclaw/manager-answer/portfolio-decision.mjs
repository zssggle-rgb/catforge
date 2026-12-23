// Internal, non-executable proposals. One shared scope, many independently owned entries.
import assert from "node:assert/strict";
import {fingerprint} from "./operating-case.mjs";

const method="portfolio-decision-v1";
const sorted=xs=>[...xs].sort();
function index(rows,key) {
  const map=new Map(rows.map(v=>[key(v),v]));
  assert(map.size && map.size===rows.length,"缺少记录或重复身份");
  return map;
}
// Preserve the original channel headings and their continuations. The
// language reader must not move a clause into a neighbouring channel.
function partList(plan,channels) {
  const parts=[];
  let channel=channels.length===1 ? channels[0] : null;
  for (const fragment of plan.split(/(?<=[，,；;。\n])/u)) {
    const section=fragment.trimStart();
    if (!section) continue;
    const names=channels.filter(c=>section.includes(c));
    const header=names.length===1 && section.startsWith(names[0]);
    if (header) channel=names[0];
    else if (names.length) channel=null;
    const last=parts.at(-1);
    if (!last || last.channel!==channel || header || /[；;。\n]\s*$/u.test(last.text))
      parts.push({channel,text:section});
    else last.text+=fragment;
  }
  return parts;
}
const request=(phase,scope,body)=>({method,phase,id:fingerprint([method,phase,scope,body]),...body});

/** Prepare two independent readings of the same frozen proposals. The group
 * reviewer never sees the extracted stances or the previous reviewer's flags.
 * @param {object[]} groups verified portfolioFacts
 * @param {object[]} boards pinned original case boards
 * @param {object[]} answers unedited v9 replies
 */
export function prepareDecisions(groups,boards,answers) {
  const byKey=index(groups,g=>g.key), cases=index(boards,b=>b.scope.sku), replies=index(answers,a=>a.sku);
  assert.deepEqual(sorted(replies.keys()),sorted(cases.keys()));
  const sources=new Map(), audits=new Map(), seen=new Set();
  for (const key of sorted(byKey.keys())) {
    const {scope,entries,common,method:prior}=byKey.get(key);
    assert(prior==="operating-portfolio-v1" && entries.length &&
      key===fingerprint([prior,...Object.values(scope)]),"组合范围标识不符");
    const proposals=[];
    for (const e of entries) {
      const owner=e.sku,b=cases.get(owner),d=replies.get(owner)?.decision;
      assert(b && d?.status==="reviewed" && d.method===b.method && b.method==="action-review-v9" &&
        d.key===b.key && d.decisionId===fingerprint([b.key,d.diagnosis,d.challenge,d.final,d.audit]));
      assert.deepEqual(b.scope,d.scope);
      for (const [k,v] of Object.entries(b.scope)) if (k!=="sku") assert.deepEqual(scope[k],v);
      const panel=b.trends.channels.find(t=>t.channel===scope.channel);
      assert(panel && panel.cohort===scope.cohort && panel.evidence===e.evidence && scope.roster.includes(owner),"与原渠道证据不符");
      const keyOfEntry=JSON.stringify([owner,scope.channel]);
      assert(!seen.has(keyOfEntry),"重复渠道入口");
      seen.add(keyOfEntry);
      const roster=Object.fromEntries(common.products.map(p=>[p.sku,p.model]));
      assert.deepEqual(sorted(Object.keys(roster)),scope.roster);
      for (const [id,name] of Object.entries(roster)) assert.equal(name,b.products[id]);
      const channels=sorted(b.trends.channels.map(t=>t.channel));
      const peers=Object.fromEntries(sorted(Object.keys(b.products)).filter(id=>!(id in roster)).map(id=>[id,b.products[id]]));
      const plan=d.final.defaultPlan;
      const read=request("read",d.decisionId,{owner,channels,roster,peers,issue:d.final.issue,parts:partList(plan,channels)});
      assert(read.parts.length);
      if (sources.has(owner)) assert.deepEqual(sources.get(owner).read,read);
      sources.set(owner,{b,d,read});
      const excerpts=read.parts.filter(p=>p.channel===scope.channel).map(p=>p.text);
      if (excerpts.length) proposals.push({owner,model:roster[owner],plan:excerpts.join("\n")});
    }
    if (proposals.length>1) audits.set(key,request("audit",key,{channel:scope.channel,goal:scope.goal,
      proposals:proposals.sort((a,b)=>a.owner<b.owner?-1:1)}));
  }
  for (const [owner,b] of cases) for (const t of b.trends.channels)
    assert(seen.has(JSON.stringify([owner,t.channel])),"原答渠道未覆盖");
  return {groups:sorted(byKey.keys()).map(k=>byKey.get(k)),sources,audits};
}

/** One textual observation must be attributable to exactly one original. */
export function parseObservation(q,raw) {
  const view=JSON.parse(raw.trim().replace(/^```(?:json)?\s*|\s*```$/gu,""));
  const cites=(text,part)=>typeof text==="string" && text.trim().length>=2 && part.includes(text);
  if (q.phase==="audit") {
    const {verdict,quotes,reason,resource}=view;
    assert(["compatible","exclusive","tension","unknown"].includes(verdict));
    const contested=verdict==="exclusive" || verdict==="tension";
    assert((contested ? typeof resource==="string" && resource.trim().length>1 : resource===null) &&
      Array.isArray(quotes) && (contested ? new Set(quotes.map(r=>r.owner)).size>=2 : !quotes.length) &&
      typeof reason==="string" && reason.trim());
    for (const r of quotes) assert(cites(r.quote,q.proposals.find(v=>v.owner===r.owner)?.plan??""));
    return {verdict,quotes:quotes.map(({owner,quote})=>({owner,quote})),reason,resource};
  }
  const {parts,primary}=view,seen=new Set();
  assert(Array.isArray(parts) && (primary===null || Object.hasOwn(q.peers,primary)));
  const actions=parts.map(({part,mode,sku,quote})=>{
    const source=q.parts[part-1];
    assert(Number.isInteger(part) && source && cites(quote,source.text) && !seen.has(part));
    seen.add(part);
    assert(["local","unknown","promote","replace","preserve"].includes(mode));
    assert(["promote","replace"].includes(mode)?Object.hasOwn(q.roster,sku):sku===null);
    return {part,channel:source.channel,mode,sku,quote};
  }).sort((a,b)=>a.part-b.part);
  assert(q.parts.every((_,i)=>actions.some(a=>a.part===i+1)),"遗漏原文");
  return {parts:actions,primary};
}

/** Missing, truncated or malformed review must not be silently treated as agreement. */
export function observation(q,row) {
  assert(q.id===row.id && q.phase===row.phase && Array.isArray(row.attempts) &&
    row.attempts.length>=1 && row.attempts.length<=2,"审查回执错版");
  for (const raw of row.attempts) {
    try {return parseObservation(q,raw);} catch { /* keep other independent entries */ }
  }
  return null;
}

// A portfolio is scoped by channel, not by who asked. A held draft stays a
// draft, including when a local check does not apply to the other channel.
function contribution(group,entry,source,view) {
  const {scope,common}=group,{d,b,read}=source;
  const lead=b.evidence[d.final.lead], check=b.evidence[d.final.source];
  const here=scope.channel===lead.channel, linked=check?.channel===scope.channel;
  const held=d.audit.flags.includes("default-unconfirmed");
  const controlled=held && (!check || d.audit.scope!==d.final.source || linked);
  const areas=[];
  if (!view) areas.push("unread");
  const unscoped=read.parts.filter(p=>p.channel===null).map(p=>p.text);
  if (unscoped.length) areas.push("unscoped");
  if (!entry.comparable) areas.push("no-baseline");
  if (here && view?.primary && !d.final.basis.some(id=>{
    const ref=b.evidence[id];
    return ref?.sku===view.primary && (!ref.channel || ref.channel===scope.channel);
  })) areas.push("primary-reference");
  if (linked && d.audit.flags.length) areas.push("dependency");
  const actions=(view?.parts??[]).filter(p=>p.channel===scope.channel).map(p=>({
    ...p,original:read.parts[p.part-1].text
  }));
  if (!actions.length) areas.push("no-statement");
  const current=common.products.find(p=>p.sku===entry.sku).metrics;
  const movement=current?.[scope.goal==="销额"?"revenue":"units"];
  const signals=entry.comparisons.filter(p=>p.joint && ["both_up","relative_pressure","relative_gain","scope_conflict"].includes(p.signal))
    .map(({sku,signal})=>({sku,signal}));
  return {owner:entry.sku,decisionId:d.decisionId,evidence:entry.evidence,reading:read.id,
    issue:here?d.final.issue:null,lead:here?lead.sku:null,primary:here?view?.primary??null:null,
    condition:linked?d.final.condition:null,trigger:here?d.final.switchWhen:null,
    state:controlled?"held":held?"separate-draft":"original",actions,unscoped,areas,signals,
    change:movement?.points??null,sensitive:movement?.market.recent.sensitive??null};
}

function agreement(rows,blind) {
  if (!rows.some(r=>r.actions.length)) return "unavailable";
  if (rows.length<2) return "single-entry";
  const active=rows.filter(r=>r.state!=="held" && r.actions.length);
  const plans=active.flatMap(r=>r.actions.map(a=>({...a,owner:r.owner})));
  const unclear=rows.some(r=>r.areas.some(a=>a==="unread" || a==="unscoped")) ||
    plans.some(a=>a.mode==="unknown");
  if (unclear) return "review";
  if (rows.filter(r=>r.actions.length).length<2) return "single-proposal";
  if (!blind || blind.verdict==="unknown") return "review";
  const choices=plans.filter(p=>p.mode==="promote" || p.mode==="replace");
  const disputes=choices.flatMap(p=>plans.filter(q=>q.owner!==p.owner &&
    (q.mode==="preserve" || q.sku && q.sku!==p.sku)).map(q=>[p,q]));
  // A draft excluded by its original audit cannot displace another entry.
  // Preserve the blind concern for reconsideration if the draft is reinstated.
  if (active.length<2) return "partial";
  if (blind.verdict==="compatible") return disputes.length?"review":"compatible";
  // A shared constraint needs both independent readings on the same source
  // clauses. Promotion alone does not prove anyone loses a resource.
  const joint=disputes.filter(pair=>pair.every(p=>blind.quotes.some(r=>
    r.owner===p.owner && (p.original.includes(r.quote) || r.quote.includes(p.quote)))));
  if (!joint.length) return "review";
  if (blind.verdict==="exclusive" && joint.some(pair=>pair.some(p=>p.mode==="replace"))) return "conflict";
  return "tension";
}

function shared(proposals,status) {
  const commitments=[],local=[],deferred=[];
  for (const p of proposals) for (const a of p.actions) {
    const ref={owner:p.owner,part:a.part};
    if (p.state==="held" || a.mode==="unknown") deferred.push(ref);
    else if (a.mode==="local") local.push(ref);
    else commitments.push(ref);
  }
  // These are pointers into verbatim proposals, never authority to execute.
  return {commitments,local,deferred,reviewShared:["review","conflict","tension"].includes(status)};
}

/** No suggested action is a release. Keep the statements behind each decision
 * so that an unrelated action can be inspected even if the shared one fails. */
export function organizeDecisions(ctx,receipts) {
  const pending=index(receipts,r=>r.id);
  const take=q=>{
    assert(pending.has(q.id),"缺少审查回执");
    const result=observation(q,pending.get(q.id));
    pending.delete(q.id);
    return result;
  };
  const parsed=new Map([...ctx.sources].map(([sku,x])=>[sku,take(x.read)]));
  const results=ctx.groups.map(g=>{
    const proposals=g.entries.map(e=>contribution(g,e,ctx.sources.get(e.sku),parsed.get(e.sku)));
    const query=ctx.audits.get(g.key),blind=query?take(query):null;
    const status=agreement(proposals,blind);
    const decision={method,group:g.key,scope:g.scope,review_status:"internal",confidence:"conditional",
      proposals,audit:query?.id??null,blind,status,shared:shared(proposals,status)};
    return {...decision,id:fingerprint(decision)};
  });
  assert(!pending.size,"多余审查回执");
  return results;
}
