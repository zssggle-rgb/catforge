import assert from "node:assert/strict";
import test from "node:test";
import {stressTest} from "./counterevidence.mjs";
import {profileFor} from "./purchase-index.mjs";
import {preparePurchases, readStudy, comparePurchases} from "./purchase-study.mjs";

function fixture() {
  const products=["a","b","c"].map((sku,i)=>{
    const proof="test-"+sku+"/E1.1", standard=sku+"/R1";
    const role=i ? "peer" : "subject";
    const original=["断网继续工作","重新同步文件","本地断网可用"][i];
    const uses=[{standard,task:"移动办公",scene:"出差",question:"网络不稳定能否办公",
      evidence:[proof]}];
    return {sku,role,model:"test "+sku,rank:i,purchase:{sku,position:"移动终端",review_status:"internal",
      audience:{audience:"经常外出"},position_refs:["origin"],
      reasons:{H1:{benefit:original,role:"辅助",uses}}},
      sources:[{sku,evidence_id:proof,kind:"claim",value:original,links:[
        {standard,reasons:["H1"],point:"S1",label:original,axes:[i===1?"sync":"work"],parameters:[]}]},
        {sku,evidence_id:proof+"-mode",field:"type",label:"机身",kind:"parameter",value:"轻薄"}]};
  });
  const cells=(u,v,p=10)=>Array.from({length:8},(_,i)=>({units:i<4?u:v,revenue:p*(i<4?u:v)}));
  const series={a:cells(30,15,13),b:cells(20,60),c:cells(10,10,12)};
  const panel={channel:"门店",comparable:5,included:["a","b","c"],series,totals:cells(200,200)};
  const inputs={products,panels:[panel],weeks:[1,2,3,4,5,6,7,8]};
  const run=()=>{
    const ctx={scope:{sku:"a",goal:"销量"},axes:{work:"离线办公",sync:"同步"},
      products:Object.fromEntries(products.map(p=>[p.sku,p.model])),
      stress:stressTest(inputs,"销量"),sources:Object.fromEntries(products.flatMap(
        p=>p.sources.map(v=>[v.evidence_id,v])))};
    return preparePurchases(ctx,inputs);
  };
  return {products,run,series,panel};
}

const both={a:["AH1"],b:["BH1"],why:"离线编辑和回传分别适合不同任务",check:"核对断网后能否继续编辑"};
const answer={entry:[both],choice:[both],premium:[both],doubt:"若两款都可离线编辑应撤回差异"};

test("retain adverse pair when a different comparison has shared language",()=>{
  const {run,products,series}=fixture();
  const initial=run();
  assert.equal(initial.index[0].focus[0].kind,"pressure");
  assert.equal(initial.index[0].common.length,0);
  assert.equal(initial.index[1].focus[0].kind,"reference");
  assert.deepEqual(initial.index[1].priceReference,["门店"]);
  products.reverse();
  for(const p of products) p.sources.reverse();
  assert.deepEqual(run(),initial);
  series.a[7].revenue=0;
  assert.equal(run().index[0].markets[0].higher,null);
  series.a[0]=null;
  assert(run().index.every(r=>r.markets.length===0 && !r.priceReference.length));
  assert(run().pairs.c);
});

test("an improving product retains a comparison without licensing intervention",()=>{
  const {run,series,products}=fixture();
  series.a.reverse();
  series.b.reverse();
  assert(run().index.every(p=>p.focus.every(f=>f.kind!=="pressure")));
  assert(run().pairs.c);
  products[2].purchase=null;
  assert(!run().pairs.c);
  const p=products[0];
  p.purchase.sku="b";
  assert.throws(()=>profileFor(p,"A"),/归属/);
  p.purchase.sku="a";
  p.purchase.reasons.H1.uses[0].evidence=["test-b/E1.1"];
  assert.throws(()=>profileFor(p,"A"),/路径/);
});

test("references, fallback and disjoint channel price windows",async()=>{
  const {run,series}=fixture();
  const pair=run().pairs.b;
  const good=readStudy(pair,answer);
  assert.equal(good.premium[0].applicable[0].side,"A");
  const one={...both,b:[]};
  assert.equal(readStudy(pair,{...answer,choice:[one]}).choice[0].status,"单方线索待补");
  for(const change of [{entry:[one]},{doubt:""},{choice:[{...both,a:["BH1"]}]},
    {entry:[{a:[],b:[]}]},{premium:undefined}])
    assert.throws(()=>readStudy(pair,{...answer,...change}));
  const signal=new AbortController().signal;
  const result=await comparePurchases(pair,async p=>p.invalid?JSON.stringify(answer):"invalid",signal);
  assert.deepEqual(result.result,good);
  assert.equal(result.attempts.length,2);
  assert.equal((await comparePurchases(pair,async()=>"{}",signal)).review,"pending");
  for (const c of series.a) c.revenue=c.units*9;
  assert.equal(run().pairs.b.view.markets[0].higher,"B");
  assert.throws(()=>readStudy(run().pairs.b,{...answer,premium:[one]}),/价差/);
  series.a[7].revenue=series.a[7].units*18;
  assert.throws(()=>readStudy(run().pairs.b,answer),/价差/);
  assert.deepEqual(readStudy(run().pairs.b,{...answer,premium:[]}).premium,[]);
});

test("recover common claims outside excerpts without inventing equivalence",()=>{
  const {run,products}=fixture();
  for (const p of products) {
    p.purchase.headings={["test-"+p.sku]:"同步 "+(p.sku==="a"?"Ａ":"A")};
    p.sources[0].links[0].parameters=["type"];
  }
  const pair=run().pairs.b;
  assert.deepEqual(pair.view.sharedManufacturerClaims,["同步 Ａ"]);
  const row=readStudy(pair,answer).choice[0];
  assert.deepEqual(row.counter.commonTitles,[{text:"同步 Ａ",refs:["test-a","test-b"]}]);
  assert.deepEqual(row.counter.equalFields.map(x=>x.field),["type"]);
  products[1].purchase.headings={};
  products[1].sources[1].value="加固";
  const next=run().pairs.b;
  assert.notEqual(next.key,pair.key);
  assert.deepEqual(readStudy(next,answer).choice[0].counter,{commonTitles:[],equalFields:[]});
});
