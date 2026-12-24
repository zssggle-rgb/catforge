// A reviewer sees unordered outcomes, never the proposed relation or selected task.
import assert from "node:assert/strict";
import {fingerprint as key} from "./operating-case.mjs";
import {reviewWindow} from "./operating-choices.mjs";

const order=(a,b)=>key(a).localeCompare(key(b));
const distinct=values=>[...new Map(values.map(v=>[key(v),v])).values()].sort(order);
const roles=["decision","timing","parallel","context","unknown","same"];
const text=x=>typeof x==="string" && x.trim() && x.length<=500;
const parse=raw=>JSON.parse(raw.trim().replace(/^```(?:json)?\s*|\s*```$/gu,""));

// The narrow view can withdraw a proposed dependency, never create one.
export function contrast(audit,raw) {
  assert(audit.prerequisite);
  const {choice,effect,why}=parse(raw);
  assert(text(choice) && text(why) && ["decision","timing","unchanged","unknown"].includes(effect));
  const confirmed=effect===audit.role;
  return {...audit,contrast:{choice,effect,why},prerequisite:confirmed,
    flags:confirmed?[]:["role-mismatch"]};
}

export function blindLink(board,d,cases={original:d.final}) {
  assert.equal(d.key,board.key);
  assert.deepEqual(d.scope,board.scope);
  const f=d.final;
  const scopes=Object.fromEntries(board.issues.groups.flatMap(g=>g.observations.map(o=>
    [o.id,[o.channel,g.sku===board.scope.sku?"本品":g.relation,board.products[g.sku]]])));
  const rows=Object.values(cases);
  const branches=distinct(rows.filter(r=>r.condition && r.yes!==r.no).map(r=>[r.yes,r.no].sort(order)));
  const payload={scopes,decision:f.issue,defaultPlan:f.defaultPlan??null,question:f.condition,
    branches,triggers:distinct(rows.map(r=>r.switchWhen))};
  if (f.watch) payload.window=reviewWindow(board,f.watch);
  // Use product-bound benefits independently of the writer's selected references.
  if (f.defaultPlan && board.reasons) {
    const owners=new Map();
    for (const pair of Object.values(board.reasons)) {
      for (const {sku,benefit} of Object.values(pair)) {
        if (!owners.has(sku)) owners.set(sku,new Set());
        if (benefit) owners.get(sku).add(benefit);
      }
    }
    payload.owners=[...owners].map(([sku,reasons])=>[board.products[sku],
      sku===board.scope.sku?"本款":"对照",[...reasons]]);
  }
  return {payload,cases,hash:key(payload)};
}

export function assessLink({payload,cases},raw) {
  const a=parse(raw);
  assert(a.scope===null || Object.hasOwn(payload.scopes,a.scope));
  assert(typeof a.usable==="boolean" && text(a.reason));
  assert(Array.isArray(a.branches) && a.branches.length===payload.branches.length);
  assert(Array.isArray(a.triggers) && a.triggers.length===payload.triggers.length &&
    a.triggers.every(t=>t===null || typeof t==="boolean"));
  for (const b of a.branches) {
    assert(roles.includes(b.role) && typeof b.unsupported==="boolean" && text(b.note));
    assert(Array.isArray(b.sides) && b.sides.length===2 &&
      b.sides.every(s=>["yes","no","either","unknown"].includes(s)));
  }
  const items={};
  for (const [label,f] of Object.entries(cases)) {
    const flags=[];
    const trigger=a.triggers[payload.triggers.indexOf(f.switchWhen)];
    if (trigger!==true) flags.push(trigger===false?"unrelated-trigger":"unclear-trigger");
    if (!f.defaultPlan || !a.usable) flags.push("default-unconfirmed");
    let role="none",note=a.reason;
    if (f.condition) {
      if (a.scope!==f.source) flags.push(a.scope===null?"scope-unconfirmed":"scope-mismatch");
      if (f.yes===f.no) role="same";
      else {
        const i=payload.branches.findIndex(pair=>pair.includes(f.yes) && pair.includes(f.no));
        const b=a.branches[i];
        role=b.role;
        note=b.note;
        const sides=[f.yes,f.no].map(s=>b.sides[payload.branches[i].indexOf(s)]);
        if (sides[0]==="no" || sides[1]==="yes") flags.push("reversed");
        else if (sides[0]!=="yes" || sides[1]!=="no") flags.push("direction-unconfirmed");
        if (b.unsupported) flags.push("unsupported");
      }
      if (role==="same") flags.push("same-action");
      if (role==="unknown") flags.push("link-unconfirmed");
    }
    if (f.relation && role!==f.relation) flags.push("role-mismatch");
    items[label]={role,flags,note,scope:a.scope,reason:a.reason,
      prerequisite:!flags.length && ["decision","timing"].includes(role)};
  }
  return items;
}
