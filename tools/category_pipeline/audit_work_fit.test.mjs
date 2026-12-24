import {test} from "node:test";
import assert from "node:assert/strict";
import {blindCase,assess} from "./audit_work_fit.mjs";

const board={key:"v",scope:{sku:"x"},work:{
  W1:{action:"conditions"},W2:{action:"supply"},W3:{action:"observe"},W4:{action:"value"}
},issues:{links:{W1:"E1",W2:"E1",W3:"E1",W4:"E2"}}};
const data=pick=>blindCase(board,{key:"v",scope:board.scope,final:{
  pick,issue:"成交机会",reason:"是否影响经营",condition:"在售状态及权益有无变化"
}});
const trial=(input,...needs)=>assess(input,JSON.stringify({needs:needs.map(([kind,quote])=>({kind,quote}))}),"W1");
test("fit is independent of original selection, allows equally relevant checks",()=>{
  const a=data("W1");
  assert.deepEqual(a,data("W3"));
  assert.deepEqual(Object.keys(a.payload),["decision","why","question"]);
  assert.deepEqual(trial(a,["availability","在售状态"]).map(r=>r.fit),["direct","direct","miss"]);
  assert.deepEqual(trial(a,["availability","在售状态"],["trade","权益"]).map(r=>r.fit),
    ["direct","partial","miss"]);
});
test("reject invented evidence and unregistered intent, preserve uncertainty",()=>{
  assert.throws(()=>data("none"));
  assert.throws(()=>trial(data("W1"),["coverage","样本"]));
  assert.throws(()=>trial(data("W1"),["invalid","权益"]));
  assert.throws(()=>trial(data("W1")));
  assert(trial(data("W1"),["unknown","变化"]).every(r=>r.fit==="unknown"));
});
