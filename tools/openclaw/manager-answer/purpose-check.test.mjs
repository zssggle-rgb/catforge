import { test } from "node:test";
import assert from "node:assert/strict";
import { prepare, inspectCase } from "../purpose-check.mjs";

const row={category_code:"A",version:"v",edition:"e"};
const catalog=[{...row,model:"A23",role:"own",sku:"X"},{...row,model:"B24",role:"competitor",sku:"Y"}];
const prompt="平台电商，A23 与 B24 价差如何，是否值得试降？";
const label={id:1,prompt,goal:"trial",terms:["试降"],needs:["gap"],exclude:["scenario"]};
const [gold]=prepare(catalog,[label]);
const record={prompt,plan:{subjects:catalog,anchors:["是否值得试降"],channel:"平台电商",goal:"trial",needs:["gap"]},
  evidence:[{...row,id:1,channel:"平台电商",sku:"X",peer:"Y",refs:["audit"],text:"data",kinds:["gap"]}],
  verdict:{goal:"trial",refs:[1]}};

test("reviewer pins gold to the original, permits reordering, rejects missing labels",()=>{
  assert.deepEqual(inspectCase(gold,record,true),[]);
  assert.deepEqual(inspectCase(gold,{...record,plan:{...record.plan,subjects:[...catalog].reverse()}}),[]);
  assert.throws(()=>prepare(catalog,[label,label]));
  assert.throws(()=>prepare(catalog,[{...label,terms:["未问"]}]));
  assert.deepEqual(inspectCase(gold,{}),["unresolved"]);
});
test("detect loss of purpose even with the right products",()=>{
  for(const [issue,change] of [["subjects",{subjects:[catalog[0]]}],["channel",{channel:null}],
    ["focus",{anchors:["降价5%"]}],["missing:gap",{needs:[]}],["excluded:scenario",{needs:["scenario","gap"]}],
    ["goal",{goal:"facts"}]]) assert.deepEqual(inspectCase(gold,{...record,plan:{...record.plan,...change}}),[issue]);
});
test("a correct plan cannot conceal missing, misattributed or unrelated evidence",()=>{
  for(const [issue,change] of [["scope",{peer:"Z"}],["scope",{edition:"other"}],["scope",{refs:[]}],
    ["scope",{channel:"专业电商"}],["unread:gap",{kinds:["value"]}],["extra",{kinds:["gap","scenario"]}]])
    assert.ok(inspectCase(gold,{...record,evidence:[{...record.evidence[0],...change}]},true).includes(issue));
  assert.deepEqual(inspectCase(gold,{...record,evidence:[]},true),["no-evidence"]);
  assert.deepEqual(inspectCase(gold,{...record,verdict:{goal:"trial",refs:[9]}},true),["unsupported"]);
});
