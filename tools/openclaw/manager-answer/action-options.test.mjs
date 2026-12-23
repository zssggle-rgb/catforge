import test from "node:test";
import assert from "node:assert/strict";
import {actionOptions,channelFacts,describe,followUp} from "./action-options.mjs";

function study(units, prices=units.map(()=>10), other=units.map(()=>10), role="peer") {
  const cells = (n, price=10) => ({units:String(n),revenue:String(n*price)});
  const a = units.map((v,i)=>v===null ? null : cells(v,prices[i]));
  const b = other.map(n=>cells(n));
  const panel = {channel:"甲",comparable:2,series:{a,b},included:["a","b"],
    totals:units.map((v,i)=>({units:v+other[i],revenue:v*prices[i]+other[i]*10}))};
  const facts = {F1:{channel:"甲",sku:"a",kind:"market"},F2:{channel:"甲",sku:"b",kind:role}};
  const products = ["a","b"].map((sku,i)=>({sku,role:i?role:"subject",sources:[{kind:"claim"}]}));
  return goal=>actionOptions({products,panels:[panel],weeks:[1,2,3,4,5,6,7,8]},facts,goal);
}

test("concentration, gaps and observed interruptions are different",()=>{
  const both=[5,5,5,5,1,1,1,12];
  const common=study(both,undefined,both)();
  assert.equal(common["observe-F1"].ownLast,80);
  assert.equal(common["observe-F1"].restLast,80);
  assert(!common["supply-F1"]);
  assert(!study(both.with(4,0),undefined,both.with(4,0))()["supply-F1"]);
  assert.deepEqual(Object.keys(study(both.with(4,null))()),["sample-F1"]);
  const stopped=study(both.with(4,0))();
  assert.deepEqual(stopped["supply-F1"].breaks,[5]);
  assert.match(describe(stopped["supply-F1"]),/有报零成交/);
  assert(!study(both.with(0,0).with(4,0))()["supply-F1"]);
  assert.equal(study(both,undefined,both.map(()=>0))()["observe-F1"].restLast,null);
});

test("loss of mix does not by itself justify a price experiment",()=>{
  const own=[20,20,20,20,10,10,10,10], prices=[10,10,10,10,20,20,20,20];
  const other=own.toReversed();
  const ext=study(own,prices,other)();
  assert(ext["price-F2"] && ext["message-F2"] && ext["rival-F2"]);
  assert.match(describe(ext["price-F2"],"乙","销额"),/溢价扩大稳定/);
  const mix=study(own,prices,other,"sibling")();
  assert(mix["terms-F2"] && !mix["price-F2"] && !mix["message-F2"]);
  const unstable=study(own,[10,10,10,10,8,8,8,35],other)();
  assert(unstable["rival-F2"] && !unstable["price-F2"]);
  assert(!study(own,prices)()["price-F2"]);
  assert.equal(study(own,prices)("销额")["observe-F1"].trend,"持平");
  assert(study(own.with(0,100),prices.with(4,2))()["observe-F1"]);
  assert(study([1,1,1,90,5,5,5,5])()["sample-F1"]);
});

test("a new observation is separate from the already computed joint share",()=>{
  const cells = (a,b) => [a,a,a,a,b,b,b,b].map(units=>({units}));
  const panel = {channel:"甲",included:["a","b"],series:{a:cells(20,10),b:cells(10,40)},totals:cells(100,100)};
  const next = (action,premium=false)=>followUp({panels:[panel]}, {sku:"a"}, {channel:"甲",sku:"b",action,premium});
  assert.deepEqual(next("terms").joint,[20,20]);
  assert.match(next("terms",true).next,/价差收窄/);
  panel.included.pop();
  assert.equal(next("rival").joint,null);
  assert.equal(next("observe"),null);
});

test("channel volume and weekly progression are distinct from period robustness",()=>{
  const scope={sku:"a",goal:"销额"};
  const cells=values=>[0,0,0,0,...values].map(revenue=>({revenue}));
  const panel={channel:"甲",included:["a"],series:{a:cells([2,3,6,4])},totals:cells([10,10,10,10])};
  assert.match(channelFacts(panel,scope),/本款15元，固定组40元，各周份额20→30→60→40%，未呈单向/);
  panel.series.a=cells([1,2,3,4]);
  assert.match(channelFacts(panel,scope),/逐周上升/);
  panel.totals=cells([0,10,10,10]);
  assert.match(channelFacts(panel,scope),/未知.*部分周无分母/);
  panel.series.a[7]=null;
  assert.equal(channelFacts(panel,scope),null);
});
