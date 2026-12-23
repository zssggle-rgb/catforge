import assert from "node:assert/strict";
import {test} from "node:test";
import {blindLink,assessLink} from "./audit_decision_link.mjs";
import {contrast} from "../openclaw/manager-answer/decision-link.mjs";

const board={key:"a",scope:{sku:"x"},products:{x:"甲",y:"乙"},
  issues:{groups:["x","y"].map(sku=>({sku,relation:"外部",observations:[{id:sku,channel:"零售"}]})),
    links:{A:"x",B:"y"}},work:{A:{action:"conditions"},B:{action:"conditions"}}};
const f={issue:"本周是否延长支持时段",defaultPlan:"本周保留现有时段",lead:"x",source:"y",
  ask:"conditions",condition:"乙是否停止夜间服务",yes:"停服则安排夜班",no:"照常则保持白班",
  switchWhen:"晚间来电回落则重评",relation:"decision"};
const build=(final=f,probe=false)=>blindLink(board,{key:board.key,scope:board.scope,final},probe);
function review(x){
  return {scope:"y",usable:true,reason:"安排受影响",triggers:x.payload.triggers.map(t=>t===f.switchWhen),
    branches:x.payload.branches.map(pair=>({role:pair.includes(f.yes)?"decision":"same",unsupported:false,
      note:"班次改变",sides:pair.map(s=>s===f.yes?"yes":s===f.no?"no":"either")}))};
}

test("blind checker isolates same decisions, wrong direction, wrong actor and unrelated signals",()=>{
  const x=build(f,true);
  assert.equal(x.payload.branches.length,2);
  assert(!("source" in x.payload || "lead" in x.payload || "relation" in x.payload));
  const a=assessLink(x,JSON.stringify(review(x)));
  assert(a.original.prerequisite);
  assert(a.identical.flags.includes("same-action"));
  assert(a.paraphrase.flags.includes("same-action"));
  assert(a.reverse.flags.includes("reversed"));
  assert(a.sameTaskOtherScope.flags.includes("scope-mismatch"));
  assert(a.replaceConditionDecision.flags.includes("unrelated-trigger"));
  assert.equal(build().hash,build({...f,yes:f.no,no:f.yes}).hash);
  assert.equal(build().hash,build({...f,source:"x"}).hash);
  assert.notEqual(build().hash,build({...f,issue:"改为增加外勤班次"}).hash);
});

test("timing may matter, background, unknown or unsupported evidence cannot block the default",()=>{
  for(const role of ["timing","context","parallel","unknown"]) {
    const x=build({...f,relation:role}), a=review(x);
    a.branches[0].role=role;
    assert.equal(assessLink(x,JSON.stringify(a)).original.prerequisite,role==="timing");
    a.branches[0].unsupported=true;
    assert(!assessLink(x,JSON.stringify(a)).original.prerequisite);
  }
  const x=build(), a=review(x);
  for (const change of [{usable:false},{scope:null},{triggers:[null]}])
    assert(!assessLink(x,JSON.stringify({...a,...change})).original.prerequisite);
  for (const change of [{scope:"invalid"},{branches:[]},{triggers:[1]},{branches:[{}]}])
    assert.throws(()=>assessLink(x,JSON.stringify({...a,...change})));
});

test("an executable default can stand without an investigative task",()=>{
  const x=build({...f,condition:null,yes:null,no:null,relation:"none",source:null});
  assert.deepEqual(x.payload.branches,[]);
  const a=assessLink(x,JSON.stringify({...review(x),scope:null})).original;
  assert.deepEqual(a.flags,[]);
  assert(!a.prerequisite);
});

test("only confirmed changes to the same choice may block it",()=>{
  const x=build(), v=assessLink(x,JSON.stringify(review(x))).original;
  const verify=effect=>contrast(v,JSON.stringify({effect,choice:"夜班安排",why:"核实后是否增班"}));
  assert(verify("decision").prerequisite);
  for(const kind of ["timing","unchanged","unknown"]) assert(!verify(kind).prerequisite);
  assert.throws(()=>verify("anything"));
  assert.throws(()=>contrast({...v,prerequisite:false},"{}"));
});
