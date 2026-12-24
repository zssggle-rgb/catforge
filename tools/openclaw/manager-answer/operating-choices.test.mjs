import {test} from "node:test";
import assert from "node:assert/strict";
import {choiceView,weeklyChoices,movementState,reviewWindow} from "./operating-choices.mjs";
import {trendFacts} from "./operating-trends.mjs";

function fixture() {
  const weeks=[1,2,3,4,5,6,7,8], scope={weeks,sku:"a",goal:"销额"};
  const products=["subject","sibling","peer","peer"].map((role,i)=>({sku:"abcd"[i],role}));
  const cells=xs=>xs.map(revenue=>({units:1,revenue}));
  const series={a:cells([1,2,3,4,4,3,2,1]),b:cells([1,1,1,1,1,3,6,9]),
    c:cells([4,4,4,4,4,5,6,7]),d:Array(8).fill(null)};
  const channel="门店";
  const panel={channel,comparable:4,included:["a","b","c"],series,totals:cells(Array(8).fill(20))};
  const trends=trendFacts({weeks,products,panels:[panel]},scope);
  const issues={groups:products.map(({sku})=>({sku,observations:[{channel,id:sku}]}))};
  const evidence=Object.fromEntries(products.map(({sku})=>[sku,{sku,channel}]));
  return {scope,trends,evidence,issues,products:{a:"甲",b:"乙",c:"丙"},choices:weeklyChoices(trends,issues)};
}

test("summary preserves the market, brand, issue and review target independently",()=>{
  const b=fixture();
  const [v]=choiceView(b);
  assert.deepEqual(v.subject.share,[17.5,7.5]);
  assert.deepEqual(v.portfolio.share,[27.5,45]);
  assert.deepEqual(v.external[0].other.actual,[4,5,6,7]);
  assert.deepEqual(v.internal[0].gap,[3,0,-4,-8]);
  assert.deepEqual(v.references,["d"]);
  const watch={id:"b",metric:"mix",direction:"down"};
  assert.deepEqual(reviewWindow(b,watch),{id:"b",channel:"门店",product:"甲（对照乙）",through:8,metric:"本款在双款内占比",
    direction:"连续两周下降",state:"met"});
  assert.equal(reviewWindow(b,{id:"a",metric:"portfolio",direction:"up"}).state,"met");
  assert.equal(reviewWindow(b,null),null);
  for (const bad of [{id:"a"},{id:"d"},{id:"x"},{metric:"portfolio"},{metric:"other"},{direction:"?"}])
    assert.throws(()=>reviewWindow(b,{...watch,...bad}),/watch/);
  b.trends.channels[0].products.a.result=null;
  assert.equal(choiceView(b)[0].subject,null);
  assert.equal(reviewWindow(b,{id:"a",metric:"share",direction:"up"}).state,"unknown");
});

test("one channel, separate authorised portfolio, outside rival and non-market reference",()=>{
  const b=fixture(), [c]=b.choices;
  assert.deepEqual(c.internal,["b"]);
  assert.deepEqual(c.external,["c"]);
  assert.deepEqual(c.references,["d"]);
  assert.deepEqual(c.portfolio.recent.weekly,[25,30,40,50]);
  const {trends,issues}=b;
  issues.groups.reverse();
  assert.deepEqual(weeklyChoices(trends,issues),b.choices);
  issues.groups.shift();
  assert.deepEqual(weeklyChoices(trends,issues)[0].references,[]);
  issues.groups.shift();
  assert.throws(()=>weeklyChoices(trends,issues),/遗漏/);
  assert.throws(()=>weeklyChoices(trends,{groups:[]}),/本款/);
  trends.channels[0].products.a.values[5]=20;
  assert.throws(()=>weeklyChoices(trends,issues),/超出/);
  trends.channels[0].products.a.result=null;
  trends.channels[0].pairs.forEach(p=>p.joint=null);
  assert.equal(weeklyChoices(trends,issues)[0].portfolio.recent,null);
});

test("two completed transitions, explicit future start, unknowns and inverse hypotheses",()=>{
  const b=fixture();
  const check=(id,metric,direction="up",after=null)=>movementState(b,{id,metric,direction,after});
  assert.equal(check("b","mix","down"),"met");
  assert.equal(check("b","mix"),"unmet");
  assert.equal(check("c","share"),"met");
  assert.equal(check("a","portfolio"),"met");
  assert.equal(check("b","joint"),"met");
  assert.equal(check("b","mix","down",8),"pending");
  assert.equal(check("b","mix","down",6),"met");
  assert.equal(check("c","share","up",2),"unknown");
  assert.equal(check("d","share"),"unknown");
  assert.equal(check("z","share"),"unknown");
  assert.equal(check("a","mix"),"unknown");
  assert.equal(check("b","unsupported"),"unknown");
  b.trends.channels[0].pairs[0].mix.recent.weekly[2]=null;
  assert.equal(check("b","mix","down"),"unknown");
});
