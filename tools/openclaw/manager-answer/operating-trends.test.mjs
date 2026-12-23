import {test} from "node:test";
import assert from "node:assert/strict";
import {recentChange,trendFacts} from "./operating-trends.mjs";

const weeks=Array.from({length:8},(_,i)=>"T"+i);
const cells=list=>list.map(x=>x==null ? null : {units:String(x),revenue:String(2*x)});
function example() {
  const products=[{sku:"one",role:"subject"},{sku:"two",role:"peer"},{sku:"alt",role:"sibling"}];
  const series={
    one:cells([40,40,40,40,10,15,25,24]),
    two:cells([10,10,10,10,50,40,30,28]),
    alt:cells([0,0,0,0,5,6,10,12])
  };
  const panel={channel:"门店",included:Object.keys(series),cohort:"group",evidence_sha256:"receipt",
    comparable:4,members:5,totals:cells(weeks.map(()=>100)),series};
  return {products,weeks,panels:[panel]};
}
const read=(inputs,sku="one",goal="销量")=>trendFacts(inputs,{weeks,sku,goal}).channels[0];

test("a reversal can coexist with a lower level and no last-week acceleration",()=>{
  const inputs=example();
  const {products,pairs,counts}=read(inputs);
  const t=products.one.result.market;
  assert.equal(t.position,-1);
  assert.equal(t.phase,"recovering");
  assert.equal(t.endVsPrior,-1);
  assert.equal(t.recent.lastStep,-1);
  assert.equal(t.recent.equivalent,24);
  assert.equal(pairs.find(p=>p.sku==="two").signal,"relative_gain");
  assert.equal(pairs.find(p=>p.sku==="alt").signal,"both_up");
  assert.equal(counts,null);
  assert.equal(products.one.result.observed,null);
  inputs.products.reverse();
  assert.deepEqual(read(inputs).pairs,pairs);
  const swapped=read(inputs,"two").pairs.find(p=>p.sku==="one");
  assert.equal(swapped.signal,"relative_pressure");
  assert.equal(swapped.mix.phase,"retreating");
  assert.equal(swapped.mix.recent.late+pairs[1].mix.recent.late,100);
  assert.deepEqual(swapped.joint,pairs[1].joint);
});

test("weighted windows, overlapping weeks, a single influential point and a missing denominator",()=>{
  const analyze=(values,bases=[100,100,100,100])=>recentChange(values,bases,weeks.slice(-4));
  assert.equal(analyze([1,1,1,4],[1,9,2,5]).early,20);
  assert.deepEqual(analyze([11,3,8,9]).sensitive,["T5"]);
  assert.deepEqual(analyze([25,26,27,3]).sensitive,["T7"]);
  assert.equal(analyze([10,16,15,20]).stability,"overlap");
  assert.equal(analyze([1,1,1,1]).stability,"level");
  assert.equal(analyze([1,1,0,1],[2,2,0,2]).stability,"unknown");
  assert.equal(analyze([0,null,1,1]).direction,null);
  assert.equal(analyze([2,3,4,5],[4,6,8,10]).direction,0);
  assert.throws(()=>analyze([5]),/四周/);
});

test("one episode can be robust for the rival and ambiguous for the subject",()=>{
  const inputs=example(), p=inputs.panels[0];
  p.series.one=cells([2,2,2,2,4,7,19,6]);
  p.series.two=cells([5,5,5,5,5,7,11,22]);
  const {products,pairs}=read(inputs);
  assert.equal(products.one.result.last.reading,"mixed");
  assert.equal(products.one.result.last.delta,-13);
  assert.equal(products.two.result.last.delta,11);
  assert.equal(products.two.result.last.marketDelta,0);
  assert.equal(products.two.result.last.reading,"above");
  assert.equal(pairs[1].signal,"other_up");
  assert.equal(pairs[1].mix.recent.stability,"dependent");
});

test("missing and actual zero have distinct effects, outsiders cannot become pressure",()=>{
  const inputs=example(), p=inputs.panels[0];
  p.series.two[4]=null;
  p.included=["one","alt"];
  const pair=read(inputs).pairs[1];
  assert.equal(pair.signal,"reference");
  assert.equal(pair.joint,null);
  assert.equal(pair.mix.recent.stability,"unknown");
  assert.equal(pair.gap[4],null);
  p.series.two[4]=cells([0])[0];
  const observed=read(inputs).pairs[1];
  assert.equal(observed.mix.recent.weekly[0],100);
  assert.equal(observed.gap[4],null);
  p.included=[];
  assert.equal(read(inputs).products.one.result,null);
  assert.throws(()=>read({...inputs,weeks:weeks.slice(0,7)}),/期间/);
});

test("opposed coverage limits the claim, quantities and sales use different denominators",()=>{
  const inputs=example(), p=inputs.panels[0];
  p.reported=cells([100,100,100,100,100,100,400,400]).map(c=>({...c,observed_skus:5}));
  const result=read(inputs);
  assert.equal(result.pairs[1].signal,"scope_conflict");
  assert.deepEqual(result.products.one.result.disagreement,["recent"]);
  p.series.one[7].revenue=3;
  assert.equal(read(inputs,"one","销额").products.one.result.market.recent.stability,"dependent");
  p.reported[2].units=1;
  assert.throws(()=>read(inputs),/固定组/);
});
