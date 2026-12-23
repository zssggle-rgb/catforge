import assert from "node:assert/strict";
import {test} from "node:test";
import {identifyIssues,observations} from "./operating-priority.mjs";
import {actionOptions} from "./action-options.mjs";
import {stressTest} from "./counterevidence.mjs";
import {createHash} from "node:crypto";
import {operatingCase,modelCase,priceChecks,studyIndex} from "./operating-case.mjs";
import {preparePurchases,readStudy} from "./purchase-study.mjs";
import {initial,oppose,resolve,decide,judgeCase,judgmentSections} from "./operating-judgment.mjs";

function setup() {
  const cells=(x,y)=>Array.from({length:8},(_,i)=>({units:i<4?x:y,revenue:(i<4?x:y)*5}));
  const products=["a","b"].map((sku,i)=>{
    const standard=sku+"/P", proof=sku+"/E1", value=i?"自动同步":"断网工作";
    const sources=[{evidence_id:proof,kind:"claim",value,sku,links:[
      {standard,label:value,point:"p",axes:["office"],parameters:[],reasons:["H1"]}]}];
    const uses=[{task:"外出办公",question:"如何处理弱网",standard,evidence:[proof]}];
    return {sku,role:i?"peer":"subject",rank:i,sources,model:sku,purchase:{sku,review_status:"internal",
      position:"办公设备",audience:{},reasons:{H1:{role:"核心",benefit:value,uses}}}};
  });
  const channel="零售";
  const panel={channel,comparable:5,members:5,series:{a:cells(100,10),b:cells(100,50)},
    totals:cells(500,150),included:["a","b"]};
  const inputs={products,panels:[panel],weeks:[1,2,3,4,5,6,7,8],axes:{office:"办公"}};
  const facts={F1:{kind:"market",sku:"a",channel,text:"份额下降"},F2:{kind:"peer",sku:"b",channel}};
  const ctx={scope:{sku:"a",goal:"销量",weeks:inputs.weeks},model:"a",products:{a:"a",b:"b"},facts,
    axes:inputs.axes,sources:{V1:products[0].sources[0],V2:products[1].sources[0]},key:"offline",
    options:actionOptions(inputs,facts,"销量"),stress:stressTest(inputs,"销量")};
  const pair=preparePurchases(ctx,inputs).pairs.b;
  const answer={entry:[],choice:[{a:["AH1"],b:["BH1"],why:"断网时能否工作",check:"移除连接后实际试用"}],
    premium:[],doubt:"若两者均可使用本地文件"};
  const receipt={id:pair.key,attempts:[JSON.stringify(answer)],result:readStudy(pair,answer)};
  const map=new Map([[pair.key,receipt]]);
  return {ctx,inputs,map,receipt,board:operatingCase(ctx,inputs,map)};
}

const first={defaultPlan:"保留零售断网办公展示位",issue:"核实相对压力来源",premise:"切换任务有感知差异",lead:"E2",instead:"E1",cross:null,
  impact:"在同一市场相对下滑",urgency:"去周之后仍然成立",reason:"弱网时能否完成工作"};
const challenge={boundary:"能影响时机不影响定位",proposal:"先查同一市场变化",delay:"推迟可能误判成交条件",rival:"E1",cross:null,test:"E3",effect:"keep",reason:"成交条件变化可能影响表现"};
const final={defaultPlan:first.defaultPlan,relation:"timing",issue:first.issue,reason:first.reason,lead:"E2",source:"E2",ask:"conditions",basis:["E2","E5"],test:"E3",watch:null,
  order:"first",other:"E1",cross:null,tradeoff:"先比较对手再回看市场",response:"accept",resolution:"撤回功能归因先核条件",
  condition:"成交权益是否相同",yes:"同条件再对比产品选择",no:"先复核渠道成交条件",switchWhen:"若全市场都走弱先查整体"};
const signal=new AbortController().signal;

test("check comparable periods and pinned study receipts independently",()=>{
  const a={week:"first",gap:12,share:45,mix:45};
  const b={week:"next",gap:8,share:44,mix:49};
  assert.match(priceChecks([a,b])[0],/固定组份额未升/);
  assert.match(priceChecks([b,a])[0],/固定组份额未降/);
  assert.deepEqual(priceChecks([a,{...b,gap:null},b,b]),[]);
  assert.deepEqual(priceChecks([a,{...b,share:50}]),[]);
  const {receipt}=setup();
  const json=JSON.stringify(receipt);
  const digest=s=>createHash("sha256").update(s).digest("hex");
  assert.deepEqual(studyIndex(Buffer.from(json),digest(json)).get(receipt.id),receipt);
  const repeated=json+"\n"+json;
  assert.throws(()=>studyIndex(repeated,digest(repeated)),/重复/);
  assert.throws(()=>studyIndex(json,"wrong"),/批次/);
});

test("falling volumes still permit investigation, without extra experiment rights",()=>{
  const {board,map,receipt,ctx,inputs}=setup();
  assert.equal(board.work.W2.action,"rival");
  assert.equal(board.work.W3.action,"conditions");
  assert.equal(board.work.W4.action,"value");
  assert.equal(Object.keys(board.work).length,5);
  assert.equal(board.evidence.E5.kind,"choice");
  assert.equal(modelCase(board,ctx.sources).profiles["b (b)"].AH1.at(-1),"断网工作");
  const bare=operatingCase(ctx,inputs);
  assert.deepEqual(bare.withheld,["b"]);
  assert.notEqual(board.key,bare.key);
  receipt.result.choice[0].left=["BH1"];
  assert.throws(()=>operatingCase(ctx,inputs,map),/回执/);
  receipt.id="invalid";
  assert.throws(()=>operatingCase(ctx,inputs,map),/版本/);
});

test("no deference to challenger, typed work branches and restricted experiments",()=>{
  const {board}=setup();
  const i=initial(board,first), c=oppose(board,i,challenge);
  const f=resolve(board,i,c,final);
  assert.deepEqual(decide(board,i,c,f).changes,{problem:false,channel:false});
  for (const invalid of [{test:"E1"},{response:"unknown"},{source:"W1"},{yes:f.no},
    {ask:"value",basis:["E2"]},{yes:"W0"},{resolution:""},{basis:["missing"]},{switchWhen:""}])
    assert.throws(()=>resolve(board,i,c,{...final,...invalid}));
  assert.throws(()=>oppose(board,i,{...challenge,delay:""}));
  assert.throws(()=>resolve(board,i,c,{...final,condition:"下周份额达到32%即达标"}),/数值目标/);
  assert.throws(()=>oppose(board,i,{...challenge,effect:"invalid"}));
  assert.throws(()=>initial(board,{...first,instead:first.lead}),/可选 E1/);
  assert.throws(()=>initial(board,{...first,lead:"E3"}),/可选 E1、E2/);
  const parallel=resolve(board,i,c,{...final,order:"parallel",source:"E1",pick:"W3"});
  assert.equal(parallel.pick,"W5");
  const d=decide(board,i,c,parallel);
  assert.equal(d.changes.problem,false);
  assert.equal(d.selected.sku,"a");
  assert.equal(parallel.lead,"E2");
  assert.throws(()=>resolve(board,i,c,{...final,source:"E1",ask:"value"}));
  board.work.W3.action="price";
  assert.throws(()=>resolve(board,i,c,{...final,ask:"price"}),/试验/);
});

test("only retry the broken round, hide first rationale and preserve objection",async()=>{
  const {board,ctx}=setup();
  const buffered=[first,"{",challenge,final];
  const result=await judgeCase(board,ctx.sources,async p=>{
    if(p.phase==="contrast") {
      assert(!p.owners && !p.defaultPlan && !p.source && p.outcomes.length===2);
      return JSON.stringify({choice:"是否提前安排",effect:"timing",why:"只改变日期"});
    }
    if(p.phase==="audit") {
      assert(!p.tasks && !p.issues && !p.source && !p.relation && !p.diagnosis);
      return JSON.stringify({scope:"E2",usable:true,reason:"待核时保持原定安排",triggers:[true],
        branches:[{role:"timing",unsupported:false,note:"只影响准备工作的时间",
          sides:p.branches[0].map(s=>s===final.yes?"yes":"no")}]});
    }
    if(p.phase==="challenge") assert(p.claim.defaultPlan && p.claim.premise===first.premise && !p.claim.reason && !p.diagnosis);
    assert.equal(!!p.tasks,p.phase==="decide");
    assert(p.issues.length===2);
    const row=buffered.shift();
    return typeof row==="string"?row:JSON.stringify(row);
  },signal);
  assert.equal(result.calls.length,6);
  assert(result.audit.prerequisite);
  assert.equal(result.external,"维持价格和页面");
  const sections=judgmentSections(board,result);
  assert(sections.some(s=>s.label==="末周对照"));
  const pair=observations(board).find(r=>r.id==="E2");
  const comparison={...board,products:{...board.products,c:"第三款"},
    evidence:{...board.evidence,E99:{...board.evidence.E2,sku:"c"}}};
  pair.stronger=["E99"];
  assert(judgmentSections(comparison,result).some(s=>s.label==="备选复核" && s.body.includes("第三款")));
  delete pair.stronger;
  assert(sections.some(s=>s.body.includes(challenge.reason)));
  assert(sections.some(s=>s.label==="外部压力参照"));
  for (const [gap,label] of [[-2,"低2元"],[2,"高2元"],[null,"价差待核"],[0,"价相同"]]) {
    board.evidence.E2.gap=[0,gap];
    const shown=judgmentSections(board,result).find(s=>s.label==="外部压力参照");
    assert.ok(shown.body.includes(label));
  }
  await assert.rejects(judgeCase(board,ctx.sources,async()=>"{}",signal),/待核/);
});

test("a value reference alone cannot license a competing pressure claim",async()=>{
  const {ctx,inputs}=setup();
  inputs.panels[0].series.a.reverse();
  ctx.stress=stressTest(inputs,"销量");
  ctx.options=actionOptions(inputs,ctx.facts,"销量");
  const board=operatingCase(ctx,inputs);
  const brief=modelCase(board,ctx.sources);
  assert.equal(brief.choices[0].external[0].signal,"unsettled");
  assert(!brief.comparisonScope);
  const option={...first,lead:"E1",instead:"E2"};
  const calls=[{...option,lead:"E3"},option,
      {...challenge,rival:"E2",effect:"keep",test:"E1"},
      {...final,lead:"E1",source:"E1",ask:"observe",other:"E2",basis:["E1"],test:"E1"}];
  const reviewed=await judgeCase(board,ctx.sources,async()=>JSON.stringify(calls.shift()),signal);
  assert.equal(reviewed.calls.length,5);
  assert(!reviewed.audit.prerequisite);
  assert.equal(reviewed.changes.problem,false);
  assert(judgmentSections(board,reviewed).some(s=>s.label==="判断待核"));
});

test("recent alternatives require aligned, complete channels and retain relevant purchase comparisons",()=>{
  const {ctx,inputs,board}=setup();
  const view=modelCase(board,ctx.sources);
  assert(view.issues.some(g=>g.comparison.includes("E5")));
  const scope=view.issues.find(g=>g.product==="a").observations[0];
  assert.equal(scope.finalWeekPctOfOwnPeriod,25);
  assert(!Object.hasOwn(scope,"lastWeight"));
  const panel=inputs.panels[0], evidence={};
  panel.series.c=structuredClone(panel.series.b);
  panel.series.c[7].units=100;
  const other=structuredClone(panel);
  other.channel="直销";
  inputs.panels.push(other);
  for (const [i,p] of inputs.panels.entries()) {
    for (const sku of ["b","c"]) {
      const shared={sku,channel:p.channel};
      evidence[sku+i]={...shared,kind:"pair",shift:sku==="b"?[-1,1]:[-5,-2],delta:sku==="b"?-10:-20};
      evidence["period"+sku+i]={...shared,kind:"period"};
    }
  }
  const read=()=>identifyIssues(ctx,inputs,evidence,{}).groups.find(g=>g.sku==="b");
  assert.deepEqual(read().alternatives,[["c0","c1"]]);
  assert.deepEqual(read().observations[0].stronger,["c0"]);
  inputs.panels.reverse();
  assert.deepEqual(read().alternatives,[["c0","c1"]]);
  other.series.c[7].units=10;
  assert.deepEqual(read().alternatives,[]);
  other.series.c[7]=null;
  assert.deepEqual(read().alternatives,[]);
});

test("a premium comparison must have a paired channel in the decision",()=>{
  const {board}=setup();
  const i=initial(board,first),c=oppose(board,i,challenge);
  board.evidence.E99={kind:"premium",keys:["BH1"],sku:"b",applicable:[{channel:"其他"}]};
  const r={...final,source:"E1",basis:["E99"]};
  assert.throws(()=>resolve(board,i,c,r),/升级/);
  board.evidence.E99.applicable=[{channel:"零售"}];
  assert(resolve(board,i,c,r).basis.includes("E99"));
});

test("cross-channel materiality is independent of menu length, missing cells and report coverage",()=>{
  const {ctx,inputs,map}=setup();
  const panel=inputs.panels[0];
  const alt=structuredClone(panel);
  alt.channel="经销";
  alt.series.b[5]=null;
  alt.included=["a"];
  alt.members=9;
  inputs.panels.push(alt);
  ctx.facts.F3={kind:"market",channel:alt.channel,sku:"a",text:"固定组可比"};
  ctx.places=[{field:null,size:{channel:alt.channel,current:{units:800},previous:{units:2000},
    growth:{matched_skus:5,previous_units:2000,current_units:600}}}];
  ctx.options=actionOptions(inputs,ctx.facts,"销量");
  ctx.stress=stressTest(inputs,"销量");
  const board=operatingCase(ctx,inputs,map);
  const other=observations(board).filter(p=>p.channel===alt.channel);
  assert.equal(other.length,1);
  assert.deepEqual(other[0].coverage,[100,75]);
  assert.equal(other[0].relative,-80);
  assert.equal(other[0].lastWeight,25);
  assert.deepEqual(other[0].fixedShare,[20,6.67]);
  assert.deepEqual(other[0].reportedShare,[20,5]);
  assert.deepEqual(other[0].recent[0],{own:10,total:150,share:6.67,lower:2.86});
  assert.throws(()=>initial(board,first),/cross/);
  const decision=initial(board,{...first,cross:other[0].id});
  assert.equal(oppose(board,decision,{...challenge,rival:null}).cross,null);
  const independent={...challenge,rival:null,effect:"parallel",cross:other[0].id};
  assert.equal(oppose(board,decision,independent).effect,"parallel");
  assert.throws(()=>oppose(board,decision,{...independent,cross:null}),/并行/);
  assert.throws(()=>oppose(board,decision,{...independent,rival:decision.lead,effect:"replace"}),/替换/);
  assert.throws(()=>oppose(board,decision,{...challenge,cross:"E1"}),/cross/);
  const objection=oppose(board,decision,{...challenge,cross:other[0].id});
  assert.throws(()=>resolve(board,decision,objection,final),/cross/);
  const tie=resolve(board,decision,objection,{...final,order:"parallel",other:other[0].id,cross:other[0].id});
  assert.equal(tie.order,"parallel");
  const report=judgmentSections(board,decide(board,decision,objection,tie));
  assert(!report.some(s=>s.label==="两种分母" && s.body.includes(alt.channel)));
  const separate=resolve(board,decision,objection,{...tie,source:other[0].id});
  const review=judgmentSections(board,decide(board,decision,objection,separate));
  assert(review.some(s=>s.label==="末两周" && s.body.includes("经销。") && s.body.includes("6.67%")));
  const menu={...board.work,copy:board.work.W2};
  const shuffled=Object.fromEntries(Object.entries(menu).reverse());
  const again=identifyIssues(ctx,inputs,board.evidence,shuffled);
  assert.deepEqual(again.groups,board.issues.groups);
  assert.deepEqual(modelCase(board,ctx.sources),modelCase({...board,issues:again,work:shuffled},ctx.sources));
  ctx.places[0].size.growth.matched_skus=4;
  const changed=identifyIssues(ctx,inputs,board.evidence,menu);
  assert.equal(observations({issues:changed}).find(p=>p.channel===alt.channel).coverage,null);
});

test("use weighted prices, observed revenue, and the same channel for both sides",()=>{
  const {ctx,inputs,board}=setup();
  ctx.scope.goal="销额";
  const panel=inputs.panels[0];
  panel.series.a[4]={units:0,revenue:0};
  panel.series.a[5]={units:20,revenue:200};
  const issues=identifyIssues(ctx,inputs,board.evidence,board.work);
  const [market,pair]=observations({issues});
  assert.deepEqual(market.own,[2000,300]);
  assert.equal(pair.halves[0].gap,5);
  assert.equal(pair.omitLast.own,250);
  assert.equal(pair.before.mix,50);
  assert.equal(pair.now.mix,23.08);
  panel.series.a[5]={units:0,revenue:0};
  const missing=identifyIssues(ctx,inputs,board.evidence,board.work);
  assert.equal(observations({issues:missing})[1].halves[0].gap,null);
  assert.throws(()=>identifyIssues(ctx,inputs,{},board.work),/缺少/);
});

test("an objection may switch subjects and a single question does not require an invented rival",()=>{
  const {board}=setup();
  const i=initial(board,first);
  const c=oppose(board,i,{...challenge,test:"E1",effect:"replace"});
  const f=resolve(board,i,c,{...final,lead:"E1",other:"E2",test:"E1",basis:["E1"]});
  assert.deepEqual(decide(board,i,c,f).changes,{problem:true,channel:false});
  board.issues.groups=board.issues.groups.filter(g=>g.sku==="a");
  assert.equal(initial(board,{...first,lead:"E1",instead:null}).instead,null);
});

test("no open question requires no artificial task and never authorizes a trial",async()=>{
  const {board,ctx}=setup();
  const none={...final,relation:"none",ask:null,condition:null,yes:null,no:null,source:null};
  assert.throws(()=>resolve(board,first,challenge,{...none,ask:"conditions"}));
  const seq=[first,challenge,none,{scope:null,usable:true,branches:[],triggers:[true],reason:"继续保留"}];
  const d=await judgeCase(board,ctx.sources,async()=>JSON.stringify(seq.shift()),signal);
  assert.equal(d.selected,null);
  assert.equal(d.final.pick,null);
  assert(!d.audit.flags.length && !d.audit.prerequisite);
  assert(!judgmentSections(board,d).some(s=>s.label==="核验后的取舍"));
  assert.match(d.action,/无需前置/);
});

test("incomplete review does not promote or display an untrusted branch",async()=>{
  const {board,ctx}=setup();
  const seq=[first,challenge,final,{}];
  const d=await judgeCase(board,ctx.sources,async()=>JSON.stringify(seq.shift()),signal);
  assert.match(d.next,/待核/);
  assert(d.audit.flags.includes("audit-unavailable"));
  assert(!judgmentSections(board,d).some(r=>r.body.includes(final.yes) || r.body.includes(final.defaultPlan)));
});

test("the blind review sees owners, not an assumed attribution or the proposed work",async()=>{
  const {board,ctx}=setup();
  const seq=[first,challenge,final];
  const d=await judgeCase(board,ctx.sources,async p=>{
    if(p.phase!=="audit") return JSON.stringify(seq.shift());
    assert.deepEqual(p.owners,[["a","本款",["断网工作"]],["b","对照",["自动同步"]]]);
    assert(!p.tasks && !p.source && !p.relation);
    return JSON.stringify({scope:"E2",usable:false,reason:"归属存在疑问",triggers:[true],
      branches:[{role:"timing",unsupported:false,note:"只影响时机",sides:["no","yes"]}]});
  },signal);
  assert(d.audit.flags.includes("default-unconfirmed"));
  assert(!d.action.includes(final.defaultPlan));
});

test("references use matched windows and peers excluding the subject, missing stays unknown",()=>{
  const {inputs,ctx}=setup();
  const p=inputs.panels[0];
  p.series.a[6].units=30;
  const read=()=>observations(operatingCase(ctx,inputs)).find(o=>o.sensitivity).sensitivity;
  assert.deepEqual(read(),{byEarly:10,byPrevious:30,restLastPct:25.93,groupLastPct:25,omitLastShare:11.11});
  p.series.a[6].units=null;
  assert.equal(read().byPrevious,null);
});
