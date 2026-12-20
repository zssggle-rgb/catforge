import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
const { default: study } = await import("./studies/BA-04.mjs");

const original = "容声冰箱组合减量主要出在哪几款？";
const base = { category_code: "REFRIGERATOR", view: "portfolio", portfolio_focus: "units_down", weeks: 4 };
const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));

test("a channel does not turn portfolio changes into whole-market sales", async () => {
  for (const [prompt, channel, brand, portfolio_focus] of [
    ["容声冰箱在平台电商的组合销量下降主要出在哪几款？", "平台电商", "容声", "units_down"],
    ["专业电商容声冰箱产品线销量增长来自哪几款？", "专业电商", "容声", "units_up"],
    ["专业电商，容声冰箱组合销量下降", "专业电商", "容声", "units_down"],
    ["冰箱平台电商同门销量增长", "平台电商", undefined, "units_up"],
    ["冰箱专业电商新老款销量变化", "专业电商", undefined, "turn"],
    ["近四周美的冰箱平台电商产品组合销售额下滑", "平台电商", "美的", "revenue_down"],
    ["近四周美的冰箱专业电商产品组合销售额下滑", "专业电商", "美的", "revenue_down"],
    ["容声冰箱平台电商产品组合销额增长", "平台电商", "容声", "revenue_up"],
  ]) {
    const task = await route(prompt);
    assert.equal(task.question, "BA-04");
    assert.deepEqual(task.args, { ...base, channel, ...(brand && { brand }), portfolio_focus }, prompt);
  }
  await assert.rejects(route("冰箱平台电商的市场规模和产品组合销量下降情况"), Clarify);
  await assert.rejects(route("冰箱专业电商和平台电商产品组合销量合计"), Clarify);
  assert.deepEqual((await route("容声冰箱组合近四周平台电商销量下降了多少台？")).args,
    { ...base, brand: "容声", channel: "平台电商" });
});

test("an amount qualifies a change even when the direction ends in 量", async () => {
  for (const channel of ["平台电商", "专业电商"]) {
    for (const [metric, unit] of [["销售额", "revenue"], ["销额的", "revenue"], ["销量", "units"], ["", "units"]]) {
      for (const [change, direction] of [["增量", "up"], ["减量", "down"]]) {
        const prompt = "容声冰箱在" + channel + "的组合" + metric + change + "主要出在哪几款？";
        assert.deepEqual((await route(prompt)).args,
          { ...base, channel, brand: "容声", portfolio_focus: unit + "_" + direction }, prompt);
      }
    }
  }
});

test("only the channel outside a quoted catalog name scopes either query", async () => {
  for (const mark of ["", "是", "为", "：", ": "]) {
    const market = "专业电商产品组合";
    const scope = "冰箱基础市场" + mark + "「" + market + "」";
    const size = await route(scope + "的销售额");
    assert.equal(size.question, "MR-04");
    assert.deepEqual(size.args, { category_code: "REFRIGERATOR", view: "size", period_comparison: true,
      comparison_metric: "revenue", weeks: 1, dimension: "market", market });
    assert.deepEqual(size.conditions.channels, []);
    const portfolio = await route("容声" + scope + "最近两周平台电商组合销售额下滑");
    assert.deepEqual(portfolio.args, { ...base, market, channel: "平台电商", brand: "容声",
      weeks: 2, portfolio_focus: "revenue_down" });
    assert.deepEqual(portfolio.conditions.channels, ["平台电商"]);
    for (const suffix of ["的销售额", "组合销售额下滑"])
      await assert.rejects(route(scope + "专业电商和平台电商" + suffix), Clarify);
  }
});

test("portfolio words inside an exact market name do not specify the roster or focus", async () => {
  for (const market of ["产品组合", "高价值组合区", "产品线", "同门", "新老款", "需求组合", "价带组合"]) {
    for (const marker of ["", "是", "为", "：", ": "]) {
      const name = "基础市场" + marker + "「" + market + "」";
      const size = await route("冰箱" + name + "的销量");
      assert.equal(size.question, "MR-04", name);
      assert.equal(size.args.market, market);
      assert.equal(size.args.dimension, "market");
      const group = await route("容声冰箱" + name + "平台电商产品组合销量下降");
      assert.equal(group.question, "BA-04", name);
      assert.deepEqual(group.args, { ...base, channel: "平台电商", market, brand: "容声" }, name);
    }
  }
});

test("a combination of needs, audiences or scenes is not a product portfolio", async () => {
  const demand = { category_code: "REFRIGERATOR", view: "demand", weeks: 4, limit: 5 };
  const installed = existsSync(new URL("./studies/CI-03.mjs", import.meta.url));
  for (const [prompt, expected] of [
    ["冰箱需求组合 26W50 对比 26W49 销量和销额", { ...demand, weeks: 1, week: "26W50", compare_week: "26W49" }],
    ["冰箱需求组合近4周销量与销额", demand],
    ["冰箱客群组合最近4周销量和销额", { ...demand, rank_dimension: "audience" }],
    ["冰箱人群组合近4周销量和销额", { ...demand, rank_dimension: "audience" }],
    ["冰箱场景组合近4周销量和销额", { ...demand, rank_dimension: "scene" }],
    ["冰箱关注点组合近四周销量", { ...demand, rank_dimension: "concern", metric: "units" }],
  ]) {
    assert.equal(study.match({ prompt, models: [] }), 0, prompt);
    if (installed) {
      const task = await route(prompt);
      assert.equal(task.question, "CI-03", prompt);
      assert.equal(task.tool, "get_consumer_map");
      assert.deepEqual(task.args, expected);
    }
  }
  const product = await route("近4周对比前4周，容声冰箱组合减量出在谁？");
  assert.equal(product.question, "BA-04");
  assert.deepEqual(product.args, { ...base, brand: "容声" });
});

test("BA-04 keeps the exact requested brand and both directions of spoken questions", async () => {
  for (const prompt of [original, "哪几款拖累了容声冰箱组合？", "近4周对比前4周，容声冰箱组合减量出在谁？",
    "容声冰箱组合销量下滑，谁在补量", "帮我看看容声冰箱产品线，哪款掉量最多？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "BA-04");
    assert.equal(task.tool, "get_market_size");
    assert.equal(task.skill, "catforge-business-performance");
    assert.deepEqual(task.args, { ...base, brand: "容声" }, prompt);
  }
  assert.deepEqual((await route("冰箱我品哪几款拖累了组合")).args, base);
  assert.deepEqual((await route("美的冰箱组合哪几款贡献了增量？")).args,
    { ...base, brand: "美的", portfolio_focus: "units_up" });
  assert.deepEqual((await route("容声在平台电商的冰箱组合减量主要出在哪几款？")).args,
    { ...base, brand: "容声", channel: "平台电商" });
  assert.deepEqual((await route("海尔洗衣机组合销售额增加最多的是哪款")).args,
    { ...base, brand: "海尔", category_code: "WASHER", portfolio_focus: "revenue_up" });
});

test("preserve scope, endpoints and question-specific focus", async () => {
  const full = "容声冰箱各系列、新老款、不同价位分别贡献多少？新品放量时，老款和整个组合的销量、销额如何变化？";
  assert.deepEqual((await route(full)).args, { ...base, brand: "容声", portfolio_focus: "turn" });
  assert.deepEqual((await route("近4周冰箱组合基础市场「厨房」的减量主要出在哪几款")).args,
    { ...base, market: "厨房" });
  assert.deepEqual((await route("截至26W08近四周对比26W04前四周容声冰箱组合减量出在哪几款")).args,
    { ...base, week: "26W08", compare_week: "26W04", brand: "容声" });
  assert.deepEqual((await route("专业电商多门冰箱本品组合26W08对26W07减量出在哪几款")).args,
    { ...base, week: "26W08", compare_week: "26W07", weeks: 1, market: "多门冰箱", channel: "专业电商" });
  for (const [prompt, focus] of [
    ["冰箱我品新款起量老款怎样", "turn"], ["容声冰箱组合新老款是不是在相互替代", "turn"],
    ["冰箱组合最近四周销售额下降最多的是哪几款", "revenue_down"],
    ["海尔冰箱我品按系列看增减", "series"], ["容声冰箱组合价档迁移怎样", "band"],
    ["全体本品冰箱组合经营表现", "overview"],
  ]) assert.equal((await route(prompt)).args.portfolio_focus, focus, prompt);
});

test("ambiguous filters, brands, windows, and missing category never fall through to the full roster", async () => {
  for (const prefix of ["京东", "全渠道", "近十四周", "上月", "线上", "26W55", "26W08至26W10",
    "最近四周对比前三周", "专业电商和平台电商", "排除新品", "去掉老款", "基础市场「厨房」战场M1",
    "海尔和", "美的、", "仅看3000元以上", "截至26W08近四周对比26W06", "今年", "除去", "全部品牌"]) {
    await assert.rejects(route(prefix + original), Clarify, prefix);
  }
  await assert.rejects(route("容声产品组合哪几款拖累最多"), Clarify);
  let reads = 0;
  await assert.rejects(dispatch("京东" + original, new AbortController().signal,
    { read() { ++reads; }, pick() { assert.fail(); } }), Clarify);
  assert.equal(reads, 0);
});

test("single products, market structure, price trials and layout stay with adjacent studies", () => {
  for (const prompt of ["容声冰箱增长靠大盘、份额还是产品结构？", "冰箱销量和份额怎么变了？",
    "容声冰箱哪些要补位，哪些要合并或保留？", "组合增量靠促销吗？", "冰箱产品组合要不要降价保住销量？",
    "我品和同门的价格体系倒挂了吗？", "哪些竞品拖累组合？", "冰箱本品经营表现怎样？"])
    assert.equal(study.match({ prompt, models: [] }), 0, prompt);
  assert.equal(study.match({ prompt: "BCD-500A 是组合减量主力吗？", models: ["BCD-500A"] }), 0);
});
