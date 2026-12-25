import test from "node:test";
import assert from "node:assert/strict";
import { compareValues, comparable, explainValues } from "./value-comparison.mjs";

const claim = (sku,axis) => ({sku,kind:"claim",evidence_id:sku,value:sku+"说明",
  links:[{point:sku,label:sku,axes:[axis],parameters:[]}]});
const group = {left:["a"],right:["b"],match:"P",questions:["夜间使用"],reasons:["q","r"],axis:null};
const input = {scope:{sku:"a"},products:{a:"A",b:"B"},axes:{x:"方向",y:"其他"},
  sources:{V1:claim("a","x"),V2:claim("b","y")},outcomes:{b:[group]}};

test("cross-axis evidence remains scoped to its actual sources",()=>{
  const pair = compareValues(input,"b");
  assert.equal(pair.outcomes.length,1);
  assert.match(JSON.stringify(explainValues(pair,input.sources)),/限共同部分/);
  assert.equal(comparable(input.sources.V1,input.sources.V2,input.axes,[group]),false);
  const reduced = compareValues({...input,sources:{V1:input.sources.V1}},"b");
  assert.deepEqual(reduced.outcomes,[]);
});
test("no representative substitution after a failed review",()=>{
  const sources={...input.sources,V2:claim("b","x")};
  const held={...group,axis:"x",reasons:[],match:"S"};
  const result = compareValues({...input,sources,outcomes:{b:[held]}},"b");
  assert.deepEqual(result.shared,[]);
  assert.equal(compareValues({...input,sources,outcomes:null},"b").shared.length,1);
  assert.equal(comparable(sources.V1,sources.V2,input.axes,[held]),false);
  assert.equal(comparable(sources.V1,sources.V2,input.axes,[{...held,match:"D"}]),true);
});
