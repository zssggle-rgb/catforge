import assert from "node:assert/strict";
import test from "node:test";
import study from "./studies/MR-04.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const original = "最近四周冰箱平台电商的规模和份额怎样变了？";
const defaults = { category_code: "REFRIGERATOR", channel: "平台电商", weeks: 4, view: "size",
  period_comparison: true, dimension: "market", comparison_metric: "revenue" };
const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
test("route market size, share and oral requests into explicit equal-window comparisons", async () => {
  for (const prompt of [original, "平台电商冰箱近四周哪块占比掉了", "冰箱平台电商近4周对比前4周各市场份额变化",
    "帮我看看冰箱平台电商最近四周的市场规模和份额", "冰箱平台电商最近四周哪个细分市场销额占比下降最多？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "MR-04");
    assert.deepEqual(task.args, defaults, prompt);
    assert.equal(task.tool, "get_market_size");
  }
});

test("preserve channel, endpoints, metric, dimensions and operation order", async () => {
  assert.deepEqual((await route("截至26W08近四周冰箱平台电商的市场规模和份额")).args,
    { ...defaults, week: "26W08" });
  assert.deepEqual((await route("冰箱专业电商26W08对26W04各品牌销量份额怎么变了")).args,
    { ...defaults, channel: "专业电商", weeks: 1, week: "26W08", compare_week: "26W04",
      dimension: "brand", comparison_metric: "units" });
  for (const [noun, dimension] of [["机型", "sku"], ["价格带", "price_band"], ["品牌", "brand"]]) {
    assert.deepEqual((await route("近四周冰箱平台电商按" + noun + "看规模和份额")).args,
      { ...defaults, dimension });
  }
  for (const [word, operation] of [["交集", "intersection"], ["并集", "union"], ["仅前者", "left_only"], ["仅后者", "right_only"]]) {
    const prompt = "最近四周多门冰箱平台电商战场 M4-02 和 M4-01 " + word;
    const scope = { ...defaults, fields: ["M4-02", "M4-01"], operation, market: "多门冰箱" };
    assert.deepEqual((await route(prompt + "的规模")).args, scope);
    assert.deepEqual((await route(prompt + "各品牌销量占比多少")).args,
      { ...scope, comparison_metric: "units", dimension: "brand" });
  }
  const all = await route("冰箱市场规模多大？");
  assert.equal(all.args.weeks, 1);
  assert.ok(!all.args.channel && !all.args.brand);
});

test("a point share uses all markets, while a named market's scale and brand mix stay scoped", async () => {
  const full = { ...defaults, limit: 30 };
  assert.deepEqual((await route("平台电商近四周多门冰箱占比多少")).args, full);
  assert.deepEqual((await route("近四周平台电商中多门冰箱销售额占比多少")).args, full);
  assert.deepEqual((await route("近四周多门冰箱在专业电商销量占多少")).args,
    { ...full, channel: "专业电商", comparison_metric: "units" });
  assert.deepEqual((await route("近四周多门冰箱在平台电商的占比多少")).args, full);
  for (const prompt of ["冰箱市场多门冰箱销量占比下降最多吗", "冰箱市场中多门冰箱的销量份额",
    "多门冰箱占冰箱市场份额多少", "冰箱市场「多门冰箱」的份额变了多少"]) {
    const task = await route(prompt);
    assert.equal(task.question, "MR-04");
    assert.deepEqual(task.args, { category_code: "REFRIGERATOR", weeks: 1, view: "size", dimension: "market",
      comparison_metric: prompt.includes("销量") ? "units" : "revenue", period_comparison: true, limit: 30 });
    assert.equal(task.study.ctx.prompt, prompt);
  }
  const scoped = { ...defaults, market: "多门冰箱" };
  assert.deepEqual((await route("平台电商近四周多门冰箱规模多大")).args, scoped);
  assert.deepEqual((await route("近四周多门冰箱平台电商各品牌的销量份额")).args,
    { ...scoped, dimension: "brand", comparison_metric: "units" });
});

test("separate catalog membership, market share changes and per-channel scale", async () => {
  assert.deepEqual((await route("平台电商的冰箱，最近4周哪些细分市场占比升了？")).args, defaults);
  const { channel, ...each } = defaults;
  assert.deepEqual((await route("冰箱近四周按渠道看规模变化")).args, each);
  assert.deepEqual((await route("冰箱近四周分渠道看各品牌的份额")).args, { ...each, dimension: "brand" });
  assert.deepEqual((await route("冰箱平台电商各品牌的销量占比")).args,
    { ...defaults, weeks: 1, comparison_metric: "units", dimension: "brand" });
  for (const prompt of ["冰箱市场包含哪些细分市场？", "多门冰箱战场 M4-01 和 M4-04 交集有哪些机型？"])
    assert.equal((await route(prompt)).question, "MR-03", prompt);
});

test("a battlefield or a channel cannot serve as its own share denominator", async () => {
  const both = "最近四周多门冰箱平台电商战场 M4-01 和 M4-04 ";
  for (const prompt of [both + "并集在多门冰箱中销量占比多少", both + "并集占多门冰箱销量多少",
    both + "并集的销量份额", both + "交集的销量份额", both + "仅前者的销量份额", both + "仅后者的销量份额",
    "多门冰箱战场M4-01在多门冰箱中份额是多少", "冰箱市场中平台电商的份额是多少",
    "冰箱市场平台电商的销售额占比是多少", "冰箱平台电商销量占多少", "冰箱专业电商的份额怎么变了",
    "近四周多门冰箱中专业电商的销售额占比多少", "近四周专业电商在多门冰箱中销量占多少",
    "近四周多门冰箱里平台电商份额多少", "近四周专业电商占多门冰箱的销售额多少",
    "近四周多门冰箱平台电商销售额占比多少", "近四周冰箱市场「多门冰箱」内专业电商占比多少",
    "近四周冰箱平台电商的销售规模占比多少", "冰箱市场各品牌中专业电商的销量占比",
    "近四周冰箱专业电商在各细分市场的份额",
    "冰箱平台电商近4周对比前4周市场份额变化"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail("unexpected read"), pick: () => assert.fail("unexpected pick"),
      classify: () => assert.fail("unexpected classification"),
    }), error => error instanceof Clarify && error.question === "MR-04", prompt);
  }
});

test("no read when qualifiers cannot be represented", async () => {
  for (const prompt of ["冰箱平台电商占全渠道份额多少", "冰箱市场渠道份额怎样变了", "冰箱市场排除多门冰箱的份额",
    "最近十四周冰箱市场份额", "近四周对比前两周冰箱市场份额", "上月冰箱市场份额", "冰箱市场份额只看容声",
    "冰箱市场份额，限两门", "十字对开门冰箱市场份额", "冰箱市场里不看三门冰箱的份额",
    "冰箱市场M4-01交集规模", "冰箱市场前四周销量", "冰箱市场品牌和价带份额", "冰箱市场容量只看500升",
    "冰箱市场26W02对26W03规模", "冰箱市场近四周26W08对26W07销量", "最近四周平台电商市场份额",
    "冰箱平台电商和专业电商市场规模", "冰箱各战场的规模", "多门冰箱战场M4-01与M4-02规模",
    "冰箱市场26W08和26W04占比", "冰箱市场25W53份额", "冰箱市场26W99份额", "冰箱市场26W00份额",
    "冰箱市场只看多门冰箱的销量份额", "冰箱市场平台电商占比多少", "冰箱近四周按渠道看份额",
    "最近四周冰箱平台电商按渠道看销量和份额", "冰箱近四周分渠道看销量占比", "冰箱各渠道的份额怎么变了",
    "近四周冰箱按 渠道 看份额", "冰箱未归属的销量份额"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail("unexpected read"), pick: () => assert.fail("unexpected pick"),
      classify: () => assert.fail("unexpected classification"),
    }), Clarify, prompt);
  }
});

test("a product value's sales are not a market's size, even without a value adapter", async () => {
  for (const prompt of ["冰箱同一种价值有哪些技术和产品方案？各方案覆盖哪些机型、价位和成交规模？",
    "冰箱哪些价值成交规模最大？", "冰箱产品价值的成交规模", "洗衣机各价值的规模",
    "冰箱共同卖点对应多大成交规模？", "冰箱通用卖点有哪些，规模多大？", "冰箱价值「分区收纳」的成交规模"]) {
    const category = prompt.includes("洗衣机") ? "WASHER" : "REFRIGERATOR";
    assert.equal(study.match({ prompt, models: [], category }), 0, prompt);
  }
  const battlefield = "最近四周多门冰箱平台电商价值战场 M4-02 和 M4-01 交集的规模";
  assert.deepEqual((await route(battlefield)).args, { ...defaults, fields: ["M4-02", "M4-01"],
    operation: "intersection", market: "多门冰箱" });
  assert.equal((await route("冰箱市场「高价值组合区」的规模")).args.market, "高价值组合区");
  await assert.rejects(route("冰箱哪些价值战场的规模最大？"),
    error => error instanceof Clarify && error.question === "MR-04" && /战场编码/.test(error.message));
});

test("consumer groups and quoted market names with the same words select different populations", async () => {
  const modules = new Map([["MR-04", study]]);
  for (const label of ["客群", "消费群体", "消费洞察地图", "人群", "场景", "关注点", "用户任务", "需求", "消费者"]) {
    const query = "冰箱哪些" + label + "已有成交规模？";
    assert.equal(study.match({ prompt: query, models: [], category: "REFRIGERATOR" }), 0, label);
    for (const marker of ["", "是", "为", "：", ": "]) {
      const market = "冰箱市场" + marker + "「" + label + "」的成交规模";
      const task = await plan(market, undefined, undefined, modules);
      assert.equal(task.args.market, label);
      assert.equal(task.tool, "get_market_size");
    }
  }
  for (const prompt of ["冰箱关注点“耗电量”的成交规模", "冰箱场景「小厨房」有多大规模",
    "冰箱市场「多门冰箱」哪些客群有规模？", "冰箱需求图谱中 task:T01 的成交规模"]) {
    assert.equal(study.match({ prompt, models: [], category: "REFRIGERATOR" }), 0, prompt);
  }
});

test("adjacent single-product, market map, competition and business diagnosis stay distinct", () => {
  for (const prompt of ["冰箱分成哪些市场", "最近四周冰箱市场、需求和竞争发生了什么变化？",
    "冰箱市场有哪些品牌竞争最集中", "容声冰箱品牌排名和市场地位", "容声冰箱增长靠大盘、份额还是产品结构？",
    "美菱冰箱的价带布局", "冰箱哪些需求有成交规模", "冰箱市场份额增长机会有多大"]) {
    assert.equal(study.match({ prompt, models: [], category: "REFRIGERATOR" }), 0);
  }
  assert.equal(study.match({ prompt: "容声505在冰箱市场的份额", models: ["容声505"] }), 0);
});


test("a battlefield share used to identify the leader is distinct from the sales mix", async () => {
  for (const prompt of ["冰箱各战场品牌份额谁领先", "冰箱哪些战场谁领先份额最集中",
    "冰箱哪些战场的销额份额一家独大", "多门冰箱 M4-01 品牌份额谁领跑"]) {
    assert.equal(study.match({ prompt, models: [], category: "REFRIGERATOR" }), 0, prompt);
  }
  const t = await route("最近四周多门冰箱平台电商战场 M4-01 各品牌份额");
  assert.equal(t.question, "MR-04");
  assert.deepEqual(t.args, { ...defaults, dimension: "brand", market: "多门冰箱", fields: ["M4-01"] });
  for (const name of ["一家独大", "HHI", "品牌份额谁领先", "战场份额最集中", "组合竞争格局"]) {
    const request = await route("冰箱市场：「" + name + "」的规模");
    assert.equal(request.question, "MR-04", name);
    assert.equal(request.args.market, name);
    const share = await route("冰箱市场「" + name + "」的份额");
    assert.equal(share.question, "MR-04", name);
    assert.equal(share.args.market, undefined);
    assert.equal(share.args.limit, 30);
    const marked = await plan("冰箱市场为「" + name + "」的份额", undefined, undefined, new Map([["MR-04", study]]));
    assert.deepEqual(marked.args, share.args);
  }
});
