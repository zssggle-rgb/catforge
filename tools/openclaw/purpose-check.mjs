// Offline only. Labels are supplied by the reviewer, independent of task
// generation, model prompts, and chosen tools. Never package the gold set.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { expected } from "./identity-check.mjs";

const norm = s => s.normalize("NFKC").toUpperCase();
const pin = s => [s.sku,s.role,s.category_code,s.version,s.edition,norm(s.model)].join("|");
const distinct = xs => [...new Set(xs)].sort().join("\n");

export function prepare(catalog, labels) {
  assert.ok(Array.isArray(labels) && labels.length && new Set(labels.map(x=>x.id)).size===labels.length);
  return labels.map(label=>{
    const {prompt,goal,needs,terms=[],exclude=[]} = label;
    assert.ok(label.id && prompt && goal && needs.length && needs.every(k=>!exclude.includes(k)));
    assert.ok(terms.every(x=>x && prompt.includes(x)), "invalid intent label");
    const subjects=[...new Map(expected(prompt,catalog).map(x=>[x.sku,x])).values()];
    const channels=[...new Set(prompt.match(/(?:平台|专业)电商/gu))];
    assert.ok(subjects.some(x=>x.role==="own") && channels.length<=1);
    return {...label,terms,exclude,subjects,channel:channels[0]??null};
  });
}

// Score what must be answered, not the order of reads or a particular wording.
export function inspectCase(gold, record, execution=false) {
  const {plan, evidence, verdict}=record??{};
  if (!plan) return ["unresolved"];
  const issues=[];
  if (gold.prompt!==record.prompt) issues.push("input");
  if (plan.goal!==gold.goal) issues.push("goal");
  if (plan.channel!==gold.channel) issues.push("channel");
  if (!Array.isArray(plan.subjects) || plan.subjects.length!==gold.subjects.length ||
      distinct(plan.subjects.map(pin))!==distinct(gold.subjects.map(pin))) issues.push("subjects");
  const quotes=plan.anchors??[];
  if (!quotes.length || quotes.some(x=>!x || !gold.prompt.includes(x)) ||
      gold.terms.some(t=>!quotes.some(x=>x.includes(t)))) issues.push("focus");
  for (const k of gold.needs) if (!plan.needs?.includes(k)) issues.push("missing:"+k);
  for (const k of gold.exclude) if (plan.needs?.includes(k)) issues.push("excluded:"+k);
  if (!execution) return issues;
  if (!Array.isArray(evidence) || !evidence.length) return [...issues,"no-evidence"];
  const own=gold.subjects.find(s=>s.role==="own"), other=gold.subjects.find(s=>s.role==="competitor");
  if (evidence.some(f=>f.sku!==own.sku || f.version!==own.version || f.edition!==own.edition ||
      (f.channel && gold.channel && f.channel!==gold.channel) ||
      (other && f.peer && f.peer!==other.sku) || !f.text || !f.refs?.length)) issues.push("scope");
  if (other && !evidence.some(f=>f.peer===other.sku)) issues.push("no-comparison");
  for (const k of gold.needs) if (!evidence.some(f=>f.kinds.includes(k) &&
      (!gold.channel || f.channel===gold.channel || ["value","claim"].includes(k)))) issues.push("unread:"+k);
  if (gold.exclude.some(k=>evidence.some(f=>f.kinds.includes(k)))) issues.push("extra");
  if (!verdict || verdict.goal!==gold.goal || !verdict.refs?.length ||
      verdict.refs.some(id=>!evidence.some(f=>f.id===id)) ||
      (other && !verdict.refs.some(id=>evidence.some(f=>f.id===id && f.peer===other.sku))))
    issues.push("unsupported");
  return issues;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url) {
  const [catalog,labels,records]=process.argv.slice(2,5).map(file=>JSON.parse(readFileSync(file,"utf8")));
  const cases=prepare(catalog,labels);
  const byId=new Map(records.map(r=>[r.id,r]));
  assert.equal(records.length,cases.length);
  assert.equal(byId.size,cases.length);
  const results=cases.map(c=>({id:c.id,issues:inspectCase(c,byId.get(c.id),process.argv.includes("--evidence"))}));
  console.log(JSON.stringify(results));
  if (results.some(r=>r.issues.length)) process.exitCode=1;
}
