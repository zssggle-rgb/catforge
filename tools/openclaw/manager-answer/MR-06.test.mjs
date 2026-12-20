import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import space from "./studies/MR-06.mjs";

const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
const original = "容声505如果拿到同档参考份额，还有多少可争取空间？";
const defaults = { category_code: "REFRIGERATOR", sku: "容声505", lookup: "model", view: "space",
  space_assessment: true, space_metric: "revenue", weeks: 1 };

test("share scenario asks for category and exact product together, latest week unless specified", async () => {
  await assert.rejects(route(original), e => e instanceof Clarify && e.question === "MR-06" &&
    /品类.*完整型号/u.test(e.message));
  await assert.rejects(route("这款冰箱如果拿到同档参考份额，能多卖多少台？"), e =>
    e instanceof Clarify && e.question === "MR-06" && /完整型号/u.test(e.message));
  for (const prompt of ["冰箱" + original, "容声505冰箱按同档参考份额算算有多少空间？",
    "冰箱容声505按同档参考份额，大概还有多少增长空间？", "冰箱容声505按同档参考份额估算新增金额",
    "冰箱容声505同档参考份额下的增量是多少？",
    "冰箱容声505的同档参考份额是多少？", "冰箱容声505如果拿到同档参考份额，能增加多少销额？"]) {
    const result = await route(prompt);
    assert.equal(result.question, "MR-06");
    assert.equal(result.tool, "get_market_map");
    assert.deepEqual(result.args, defaults, prompt);
    assert.equal(result.additional, undefined);
  }
  assert.deepEqual((await route("冰箱容声505如果拿到同档参考份额，预计能多卖多少台？")).args,
    { ...defaults, space_metric: "units" });
  assert.deepEqual((await route("冰箱容声505在专业电商近两周同档参考能多卖多少台？")).args,
    { ...defaults, channel: "专业电商", weeks: 2, space_metric: "units" });
});

test("only a named whole channel can be requested without more conditions", async () => {
  for (const [subject, sku] of [["样牌 XY-505A", "XY-505A"], ["容声505，", "容声505"]]) {
    for (const channel of ["专业电商", "平台电商"]) {
      const prefix = "冰箱" + subject + "只看" + channel;
      const question = "如果拿到同档参考份额，还有多少可争取空间？";
      assert.deepEqual((await route(prefix + question)).args, { ...defaults, sku, channel });
      for (const range of ["城南店", "3000至4000这一档", "高价带", "中价位", "旗舰店", "和其他渠道"])
        await assert.rejects(route(prefix + range + question), Clarify, range);
    }
  }
});

test("user target, two direct fields and channel remain explicit through selection", async () => {
  for (const value of ["0", "15", "20.125", "100"]) {
    const prompt = "冰箱 样牌 XY-505A 在平台电商截至26W50近四周按战场M4-02和M5-03并集，目标份额" + value + "％，能多卖多少台？";
    assert.deepEqual((await route(prompt)).args, { ...defaults, sku: "XY-505A", channel: "平台电商",
      weeks: 4, week: "26W50", space_metric: "units", target_share_pct: value, reference_fields: ["M4-02", "M5-03"] });
  }
  assert.deepEqual((await route("冰箱容声505在战场M1按目标份额15%估算增量销额")).args,
    { ...defaults, reference_fields: ["M1"], target_share_pct: "15" });
  assert.deepEqual((await route("冰箱容声505如果拿到15%的目标份额，能多卖多少台？")).args,
    { ...defaults, space_metric: "units", target_share_pct: "15" });
});

test("reject uncertain denominators, dates, product, target or price before making a read", async () => {
  for (const part of ["+Pro", "旗舰版", "在平台电商和专业电商", "全渠道合计", "在京东", "不含平台电商",
    "在多门冰箱", "在战场M1和M2交集", "在战场M1和M1", "在战场M1、M2、M3", "在战场M1和M2分别算",
    "在战场甲", "最近十四周", "上周", "截至26W55", "在26W50对26W46", "在近四周对比前两周",
    "按目标份额-1%", "按目标份额101%", "按目标份额10%或15%", "按目标份额15", "按目标份额",
    "按销额份额15%", "按销额目标份额15%", "按销售额的参考份额15%", "按销售额占比15%", "按目标份额提升5个百分点", "按目标份额增长5%",
    "按他们的目标份额15%", "按同档中位数或目标份额15%", "如果降价5%", "以保证利润为目标"]) {
    const prompt = "冰箱容声505" + part + "，还有多少可争取空间？";
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail("unexpected read " + prompt), classify: () => assert.fail("unexpected classifier"),
    }), Clarify, prompt);
  }
});

test("leave ordinary sales, positioning, promotion thresholds, rivals and brand questions to their owners", async () => {
  for (const prompt of ["冰箱容声505份额下降了多少？", "冰箱容声505市场位置怎么样？", "容声505最近销量",
    "冰箱容声505为什么会下单？", "容声505专业电商降5%，要多卖多少台才能保住销额？",
    "冰箱容声505在同档机型中的能力如何？", "容声505和竞品比份额谁更高？", "容声505份额下降，要不要跟价？",
    "冰箱容声505的市场位置受竞品冲击吗？", "冰箱容声505的品牌增长还有多少可争取空间？"])
    assert.equal(space.match({ prompt, models: ["容声505"] }), 0, prompt);
  assert.equal(space.match({ prompt: "冰箱市场有多少空间", models: [] }), 0);
  assert.equal((await route("冰箱容声505在专业电商近两周的销量份额变化如何？")).question, "MR-05");
});

test("market position plus conditional space share the channel and explicit or default window in both orders", async () => {
  const trial = "如果拿到同档参考份额，还有多少可争取空间？";
  const actual = "市场位置变了吗？";
  for (const part of [trial + actual, actual + trial]) {
    for (const [when, time] of [["", { weeks: 4 }], ["近两周", { weeks: 2 }],
      ["截至26W08近两周对比前两周", { weeks: 2, week: "26W08" }]]) {
      const task = await route("冰箱容声505在专业电商" + when + part);
      const tasks = [task, task.additional[0].task];
      assert.deepEqual(tasks.map(t => t.question), part.startsWith(trial) ? ["MR-06", "MR-05"] : ["MR-05", "MR-06"]);
      const scope = { ...time, channel: "专业电商" };
      const ask = id => tasks.find(t => t.question === id).args;
      assert.deepEqual(ask("MR-06"), { ...defaults, ...scope });
      for (const [k, v] of Object.entries(scope)) assert.equal(ask("MR-05")[k], v);
    }
  }
});

test("a separate price trial may carry the shared week scope, never the share target", async () => {
  const price = { match: () => 2, args: ctx => ({ own: ctx.models[0], lookup: "model", channel: ctx.channel }) };
  const modules = new Map([["MR-06", space], ["PS-01", price]]);
  for (const clause of ["在专业电商近四周降5%，要多卖多少台才能保住销额？",
    "最近4周在专业电商如果降价5%要多卖多少台才能保住销额？"]) {
    for (const target of ["如果拿到同档参考份额", "按目标份额15%"]) {
      const opportunity = target + "，还有多少可争取空间？";
      for (const part of [clause + opportunity, opportunity + clause]) {
        const task = await plan("冰箱容声505" + part, assert.fail, undefined, modules);
        const item = task.question === "MR-06" ? task : task.additional[0].task;
        assert.deepEqual(item.args, { ...defaults, channel: "专业电商", weeks: 4,
          ...(target.includes("15") && { target_share_pct: "15" }) }, part);
      }
    }
  }
  for (const part of ["在京东", "上个月", "涨过", "如果降价5%后再"]) {
    const prompt = "冰箱容声505如果拿到同档参考份额，还有多少可争取空间？" +
      part + "降5%，要多卖多少台才能保住销额？";
    await assert.rejects(plan(prompt, assert.fail, undefined, modules), Clarify, part);
  }
});
