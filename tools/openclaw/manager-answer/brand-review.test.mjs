import assert from "node:assert/strict";
import test from "node:test";
import { plan, Clarify } from "./task.mjs";
import { hasStudyIntent } from "./study.mjs";
import { dispatch, dispatchConfirmedOffers } from "./dispatch.mjs";

const question = "市场变化对品牌的影响有多大？哪款要先处理，做活动会不会破坏同门价序？";
const prompt = "容声冰箱只看专业电商，" + question;
const abort = new AbortController().signal;
const fail = () => assert.fail("unexpected model or tool");
const route = q => plan(q,fail);

test("wave 5 binds the complete original question before a serial read",async()=>{
  for (const q of [question,"品牌销额下跌，要不要马上发券？"]) {
    assert.equal(hasStudyIntent(q),true);
    await assert.rejects(dispatch(q,abort,{read:fail,classify:fail}),/主品牌和品类/u);
  }
  for (const brand of ["容声","美的","海尔"]) for (const channel of ["平台电商","专业电商"])
    for (const only of ["","只看"]) for (const [time,weeks] of [["",4],["近四周",4],["最近两周",2],["26W50对比26W46",1]]) {
      const text = time+brand+"冰箱"+only+channel+"，"+question;
      const task = await route(text);
      assert.ok(task.review.intent.spans.every(({at,raw})=>at>=0 && text.slice(at,at+raw.length)===raw));
      assert.deepEqual(task.study.sequence,["BA-01","BA-03","BA-02","PS-03"]);
      const items = [task,...task.review.parts.map(p=>p.task)];
      const base = {category_code:"REFRIGERATOR",channel,weeks,...(weeks===1 ? {week:"26W50",compare_week:"26W46"} : {})};
      assert.deepEqual(items.map(t=>t.args),[{...base,brand,view:"brand_performance"},{...base,view:"environment"},
        {...base,brand,view:"brand_risk",operating_goal:"revenue"},
        {category_code:"REFRIGERATOR",channel,brand,weeks:1,view:"pricing_ladder",...(weeks===1 ? {week:"26W50"} : {})}]);
      assert.ok(items.every(t=>t.prompt===text && t.tool==="get_market_size"));
    }
});

test("offer duration, sales decline and operating periods cannot authorize a trial",async()=>{
  for (const clause of ["销额下跌，要不要马上发券？","销量降5%，是否做促销？","先核查哪款？品牌销量下降，先不要发券",
    "销量降5%，试算活动会不会破坏同门价序？"]) {
    const t = await route("容声冰箱专业电商，"+clause);
    assert.deepEqual(t.study.sequence,["BA-01","BA-02"]);
    assert.equal(t.review.intent.activity,!clause.includes("不要发券"));
    assert.ok(!t.args.promotion_selection && !t.args.pricing_trial && !t.args.promotion_brief);
  }
  const t = await route("最近四周容声冰箱只看平台电商，先保量。哪款要先处理，做两周活动会不会破坏同门价序？");
  assert.equal(t.args.weeks,4);
  assert.equal(t.review.intent.duration,"做两周活动");
  assert.equal(t.review.parts[0].task.args.operating_goal,"units");
  assert.equal(t.review.parts[1].task.args.weeks,1);
  assert.ok(!t.review.parts[1].task.args.pricing_trial);
  for (const term of ["两周活动","一周的促销","3个业务周发券"]) {
    const scoped = await route("容声冰箱只看平台电商，哪款要先处理，"+term+"会不会破坏同门价序？");
    assert.equal(scoped.args.weeks,4);
    assert.equal(scoped.review.intent.duration,term);
    assert.equal(scoped.review.parts[1].task.args.weeks,1);
  }
  for (const term of ["五周活动","12周活动","最近两周促销","两周活动三周促销"])
    await assert.rejects(dispatch("容声冰箱专业电商，哪款要先处理，"+term+"会不会破坏同门价序？",abort,{read:fail}),Clarify);
  for(const scope of ["容声冰箱","容声多门冰箱专业电商","容声冰箱市场「平台电商专属冰箱」，只看专业电商"]) {
    const t = await route(scope+"，"+question);
    assert.deepEqual(t.study.sequence,["BA-01","BA-03","BA-02"]);
    assert.match(t.review.parts.at(-1).missing,/整类|核价渠道/u);
    if (scope.includes("专属")) {
      assert.equal(t.args.market,"平台电商专属冰箱");
      assert.equal(t.args.channel,"专业电商");
    }
  }
  const reversed = await route("容声冰箱平台电商，做活动会不会破坏同门价序？先查哪款？市场变化对品牌影响多大？");
  assert.deepEqual(reversed.study.sequence,["BA-01","BA-03","BA-02","PS-03"]);
  assert.equal((await route("市场变化对容声冰箱的影响有多大？先查哪款？")).args.brand,"容声");
});

test("reject extra goals and mismatched or missing scopes before any read", async()=>{
  for(const add of ["市场规模是多少？","增长来自哪款？","品牌地位如何？","增长空间多大？","大盘减少了多少？",
    "哪些市场持续掉份额？","只看华南","除外","拼多多","两渠道合计","只看3000元以上","厨房系列","城南仓",
    "冰箱战场M4-01","平台电商","最近十四周","对比上月","不含多门","营业利润","已经授权试价","降价5%","XY-505A"]) {
    for (const q of ["容声冰箱只看专业电商，"+add+question,prompt+add]) {
      await assert.rejects(dispatch(q,abort,{read:fail,classify:fail}),Clarify,q);
    }
  }
  for(const who of ["容声","冰箱","容声、美的冰箱","容声和美的冰箱","容声冰箱和洗衣机","容声冰箱26W00","我家冰箱",
    "容声冰箱最近四周对比前两周","容声冰箱26W50最近四周对比26W48","容声冰箱先保量再保额"]) {
    await assert.rejects(dispatch(who+question,abort,{read:fail,classify:fail}),Clarify,who);
  }
  for(const input of [{},{promotion:{request:{promotion_selection:{}}}},{promotion:{},pricing:{}}])
    await assert.rejects(dispatchConfirmedOffers(abort,{read:fail},input),Clarify);
  await assert.rejects(dispatch(prompt,AbortSignal.abort(),{read:fail}),{name:"AbortError"});
});

test("independent studies keep their route, historical effects and quotes are not joined",async()=>{
  for (const [q,id] of [
    ["容声冰箱市场变化对品牌的影响有多大？","BA-01"],["容声冰箱增长靠大盘还是份额？","BA-01"],
    ["容声冰箱最值得先处理的风险和机会有哪些？","BA-02"],["冰箱增长往哪走，谁吃到，我们跟上没？","BA-03"],
    ["容声冰箱产品组合谁拖累？","BA-04"],["容声冰箱专业电商价格体系怎么定？","PS-03"],
    ["容声冰箱市场地位如何？","MR-01"],["最近四周冰箱平台电商的规模和份额怎样变了？","MR-04"]]) {
    const t = await route(q);
    assert.equal(t.question,id,q);
    assert.ok(!t.review);
  }
  for (const q of ["客服怎么回复“"+question+"”","上次活动效果如何？"+question,"顾客问品牌销额下跌，要不要马上发券？"]) {
    const task = await plan(q,()=>undefined).catch(()=>null);
    assert.ok(!task?.review);
  }
});
