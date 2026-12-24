import assert from "node:assert/strict";
import test from "node:test";
import {stressTest, counterChecks} from "./counterevidence.mjs";

const cells = (n,price = 10) => ({units:String(n),revenue:String(n*price)});
function sample() {
  const weeks = Array.from("abcdefgh");
  const products = ["subject","peer","sibling","sibling"].map((role,i) =>
    ({sku:String(i),model:"型号"+i,role,rank:role==="peer"?1:null}));
  const series = {
    0:weeks.map((_,i)=>cells(i < 4 ? 2 : i === 7 ? 1 : 3,i === 7 ? 100 : 10)),
    1:weeks.map(()=>cells(3,8)), 2:weeks.map(()=>cells(2,12)), 3:weeks.map(()=>cells(1,40))
  };
  const panel = {channel:"甲",comparable:5,included:Object.keys(series),series,
    totals:weeks.map((_,i)=>cells(i===7 ? 30 : 10,20))};
  return {weeks,products,panels:[panel]};
}

test("market instability need not erase the pair trend or invert every price gap",()=>{
  const input = sample();
  const result = stressTest(input);
  const [row] = result.rows;
  assert.deepEqual(row.relative,[-2,-3,-3,-3,3]);
  assert.deepEqual(row.turns,["h"]);
  assert.deepEqual(row.excluding,[28.57,20.83]);
  assert.deepEqual(row.pairs.map(p=>p.reversed),[false,true,false]);
  assert.deepEqual(row.pairs[1].fragile,["h"]);
  const facts = Object.fromEntries(input.products.map(p => ["F"+p.sku,{...p,channel:"甲",kind:p.role}]));
  const checks = counterChecks(result,facts,{support:"F0",counter:"F3"});
  assert.match(checks.F0.text,/去h后3台/);
  assert.equal(checks.F1.anchor,true);
  assert.match(checks.F2.text,/本款较低→本款较高/);
  assert.match(checks.F3.text,/本款较低→本款较低/);
  assert.match(checks.F3.text,/本款占比20→16.67%，两款合计占比30→23.33%/);
  assert.deepEqual(result,stressTest({...input,products:input.products.reverse()}));
  assert.throws(()=>counterChecks(result,{}, {support:"F0"}));
  assert.deepEqual(stressTest(input,"销额").rows[0].relative,[70,60,60,60,30]);
});

test("one specific pair still weak after every market reversal is retained independently",()=>{
  const data=sample();
  const panel=data.panels[0];
  panel.series[2]=data.weeks.map((_,i)=>cells(i<4 ? 1 : 3));
  const result = stressTest(data);
  const facts = Object.fromEntries(data.products.map(p => ["F"+p.sku,{...p,channel:"甲",kind:p.role}]));
  const checks = counterChecks(result,facts,{support:"F0",counter:"F1"});
  assert.equal(checks.F2.anchor,true);
  assert.match(checks.F2.text,/局部变化仍成立/);
  assert.equal(checks.F1.anchor,false);
});

test("missing weeks and empty comparators do not create evidence",()=>{
  const input = sample();
  const [panel] = input.panels;
  const second = structuredClone(panel);
  second.channel = "乙";
  second.series[0][7]=cells(20);
  input.panels.push(second);
  assert.equal(stressTest(input).split,true);
  panel.series[0][3]=null;
  second.series[1][2]=null;
  second.series[2][7]=cells(0);
  second.included=["0","2","3"];
  second.comparable=3;
  const {rows,split} = stressTest(input);
  assert.equal(split,false);
  const a=rows.find(r=>r.channel==="甲"), b=rows.find(r=>r.channel==="乙");
  assert.deepEqual(a.missing,["d"]);
  assert.equal(a.pairs,undefined);
  assert.equal(b.excluding,null);
  assert.equal(b.pairs[0].byWeek.at(-1),null);
  assert.equal(b.pairs[0].lastOpposes,false);
});
