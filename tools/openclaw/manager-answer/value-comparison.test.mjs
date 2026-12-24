import assert from "node:assert/strict";
import test from "node:test";
import { compareValues, comparable, explainValues } from "./value-comparison.mjs";
import { auditProposal } from "./decision-review.mjs";

const claim = (sku,point,axis,label,value) => ({
  sku,kind:"claim",label,value,links:[{axes:[axis],point,label,parameters:["size"]}]
});
const fixture = () => ({
  axes:{speed:"响应快",mass:"易携带",grip:"易握持"},
  products:{A:"本款",B:"对照"},scope:{sku:"A",edition:"r1"},
  sources:{
    V1:claim("A","s","speed","启动","瞬时启动"),V2:claim("B","s","speed","启动","快速启动"),
    V3:claim("A","m","mass","便携防滑手柄","配防滑手柄"),
    V4:claim("B","g","grip","防滑手柄","提供防滑手柄"),
    V5:{sku:"B",kind:"parameter",field:"size",label:"尺寸",value:"小型"}
  },
  options:{"terms-F2":{action:"terms",sku:"B",ref:"F2"}},
  facts:{F1:{kind:"market"},F2:{kind:"sibling"}}
});

test("same choice, distinct tradeoffs and a candidate shared expression remain separate",()=>{
  const ctx=fixture(), pair=compareValues(ctx,"B");
  assert.deepEqual(pair.shared,[{code:"speed",name:"响应快",left:["V1"],right:["V2"],example:["V1","V2"]}]);
  assert.deepEqual(pair.recheck.map(r=>[r.left,r.right]),[["m","g"]]);
  assert.deepEqual(pair.recheck[0].labels,["便携防滑手柄","防滑手柄"]);
  assert.equal(pair.fields[0].left,null);
  assert.equal(pair.left[0].label,"便携防滑手柄");
  assert.ok(explainValues(pair,ctx.sources).flat().join("").includes("瞬时启动"));
  ctx.sources=Object.fromEntries(Object.entries(ctx.sources).reverse());
  assert.deepEqual(compareValues(ctx,"B"),pair);
  assert.equal(compareValues(ctx,"A"),null);
  assert.throws(()=>compareValues(ctx,"C"),/授权/);
  ctx.sources.V6={...ctx.sources.V5};
  assert.equal(compareValues(ctx,"B").fields[0].right,null);
});

test("a possible overlap is not authority for same-topic quotes",()=>{
  const ctx=fixture();
  const p={pick:"terms-F2",priority:"verify",counter:"F1",issue:"先核对使用体验",reason:"确认是否存在共同利益",
    premise:"若差距持续则继续核查"};
  assert.equal(auditProposal({...p,quotes:["V1","V2"]},ctx).value,"V1");
  for(const quotes of [["V3","V4"],["V2","V1"],["V1","V4"],["V1","V5"],["V1"]])
    assert.throws(()=>auditProposal({...p,quotes},ctx),/同题/);
  assert.equal(comparable(ctx.sources.V1,ctx.sources.V1),false);
  assert.equal(auditProposal({...p,quotes:[]},ctx).value,null);
  ctx.sources.V1.value="响应仅10ms";
  ctx.sources.V2.value="续航达8小时";
  assert.equal(compareValues(ctx,"B").shared[0].example,null);
  ctx.sources.V2.value="低至20ms";
  assert.ok(compareValues(ctx,"B").shared[0].example);
  ctx.sources.V1.links[0].axes.push("mass");
  assert.equal(compareValues(ctx,"B").shared[0].example,null);
  assert.throws(()=>auditProposal({...p,quotes:["V1","V2"]},ctx),/同题/);
});
