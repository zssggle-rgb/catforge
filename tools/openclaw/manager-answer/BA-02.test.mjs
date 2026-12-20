import test from "node:test";
import assert from "node:assert/strict";
import { plan, Clarify } from "./task.mjs";
import { hasStudyIntent } from "./study.mjs";
import { dispatch } from "./dispatch.mjs";
const {default: risk} = await import("./studies/BA-02.mjs");

const route = text => plan(text, () => assert.fail("unexpected classification"));
const base = {view:"brand_risk", category_code:"REFRIGERATOR", brand:"容声", weeks:4};
const original = "容声冰箱最值得先处理的风险和机会有哪些？";

test("BA-02 preserves brand, category and comparable windows", async () => {
  for (const q of [original, "容声冰箱增长是否依赖少数爆款？", "容声冰箱经营风险与机会是什么？",
    "容声冰箱先盯哪个风险？", "容声冰箱哪些新增长点值得关注？", "冰箱容声爆款依赖有多大？",
    "容声冰箱最值得关注的增长点有哪些？", "容声冰箱主要经营风险有哪些？"]) {
    assert.ok(hasStudyIntent(q),q);
    const task = await route(q);
    assert.equal(task.question,"BA-02",q);
    assert.equal(task.tool,"get_market_size");
    assert.deepEqual(task.args,base,q);
  }
  for (const brand of ["美的","海尔","西门子","TCL"]) {
    const t = await route(brand + "冰箱近两周专业电商对比前两周，哪些风险值得先处理？");
    assert.deepEqual(t.args,{...base,brand,weeks:2,channel:"专业电商"});
  }
  assert.deepEqual((await route("容声多门冰箱平台电商近两周主要经营风险有哪些？")).args,
    {...base,market:"多门冰箱",channel:"平台电商",weeks:2});
  assert.deepEqual((await route("容声冰箱市场「厨房」26W50对比26W46，经营风险与机会有哪些？")).args,
    {...base,market:"厨房",week:"26W50",compare_week:"26W46",weeks:1});
});

test("BA-02 adapter validates full wording including overlaps with share and growth studies", () => {
  for (const q of ["增长是否依赖少数品类、渠道或爆款？哪些重要市场持续失份额，哪些新增长点值得关注？",
    "哪块一直掉份额？","哪些市场持续失份额？","增长是不是就靠一款？","哪些市场的份额一直在掉？",
    "增长靠少数爆款吗？","最值得先处理的风险和机会有哪些？"]) {
    for (const channel of ["专业电商","平台电商"]) {
      const prefix = "容声冰箱只看"+channel+"，";
      const ctx = {models:[],channels:[channel],channel,category:base.category_code,prompt:prefix+q};
      assert.equal(risk.match(ctx),2);
      assert.deepEqual(risk.args(ctx),{...base,channel});
      for (const extra of ["品牌地位如何？","大盘减少了多少？","市场规模是多少？","增长来自哪里？",
        "市场份额怎样变化？","只看华南","城南站","最近十四周","3000元以上","排除多门","增长靠大盘还是份额？"]) {
        for (const prompt of [prefix+extra+q,ctx.prompt+extra])
          assert.throws(()=>risk.args({...ctx,prompt}),Clarify,prompt);
      }
    }
  }
});

test("missing or unsupported scopes never become broader BA-02 reads", async () => {
  let calls = 0;
  for(const scope of ["冰箱","我家冰箱","品牌冰箱","近四周冰箱","容声","华东容声冰箱","容声冰箱3000元以上",
    "容声和海尔冰箱","容声冰箱专业电商和平台电商","容声冰箱只看专业电商城南仓","容声冰箱只看系列",
    "容声冰箱市场「厨房」战场M1","容声冰箱门店","容声冰箱和洗衣机","容声冰箱26W55","容声冰箱近14周",
    "容声冰箱近两周对比前三周","容声冰箱最近四周26W08对比26W07","容声冰箱上月","容声冰箱跨渠道合计"]) {
    const q = scope+"最值得先处理的风险和机会有哪些？";
    await assert.rejects(dispatch(q,new AbortController().signal,{read:()=>{ calls++; }}),Clarify,q);
  }
  assert.equal(calls,0);
});

test("adjacent studies and non-business risks keep their own intent",async()=>{
  for(const [q,id] of [["容声冰箱增长靠大盘、份额还是产品结构？","BA-01"],["容声冰箱增长靠哪款产品？","BA-01"],
    ["冰箱增长往哪走，谁吃到，我们跟上没？","BA-03"],["容声冰箱产品组合谁拖累？","BA-04"],
    ["容声冰箱市场地位如何？","MR-01"],["容声冰箱增长空间有多大？","MR-02"],
    ["最近四周冰箱平台电商的规模和份额怎样变了？","MR-04"]]) assert.equal((await route(q)).question,id);
  for(const prompt of ["容声冰箱促销风险有哪些？","同门倒挂的风险有哪些？","食品安全风险有哪些？",
    "市场「经营风险」的销量","核心价值靠一款支撑？","容声冰箱上次促销有效吗？"])
    assert.equal(risk.match({prompt,models:[]}),0);
});
