import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import brand from "./studies/MR-01.mjs";

const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
const home = { view: "size", category_code: "REFRIGERATOR", brand: "容声", brand_landscape: true, weeks: 1 };
const args = prompt => brand.args({ prompt, category: "REFRIGERATOR", models: [] });

test("a qualifier on either side of the category cannot be part of a registered brand", async () => {
  for (const name of ["上菱", "美的", "TCL", "日立", "西门子", "华凌", "东芝", "中科美菱"]) {
    assert.deepEqual(args(name + "冰箱市场份额多少？"), { ...home, brand: name });
    assert.deepEqual(args("冰箱" + name + "近四周的市场地位如何？"), { ...home, brand: name, weeks: 4 });
    assert.deepEqual((await route("近四周专业电商" + name + "冰箱市场地位如何？")).args,
      { ...home, brand: name, weeks: 4, channel: "专业电商" });
  }
  for (const prefix of ["广东", "华东", "内蒙古", "中档", "中端", "西南", "东北", "北京市", "地区", "部分", "局部", "我方", "我的", "只要",
    "仅考虑", "除开", "不看", "未归属", "冲突", "今年", "今年以来", "上个月", "近30天", "本季度", "对开门",
    "三门", "双门", "单开门", "进口", "大容量", "四千到五千", "不计", "北上广", "500升", "3000元以下", "高端", "低价",
    "五千元档", "旗舰店", "城南店", "京东", "自营", "专业电商上海", "平台电商中档",
    "这台", "我的这台", "这两款", "自有", "自己的", "竞争对手", "我的那款", "指定款", "一台", "单台", "一款"]) {
    for (const name of ["容声", "美的", "TCL"]) for (const subject of [prefix + name + "冰箱", "冰箱" + prefix + name]) {
      for (const end of ["市场份额多少？", "市场地位如何？"]) {
        const prompt = subject + end;
        assert.throws(() => args(prompt), Clarify, prompt);
        await assert.rejects(dispatch(prompt, new AbortController().signal, {
          read: () => assert.fail("unexpected read " + prompt), classify: () => assert.fail("classifier " + prompt),
        }), Clarify, prompt);
      }
    }
  }
  for (const prompt of ["冰箱市场里不看三门冰箱的份额", "冰箱未归属的销量份额", "十字对开门冰箱市场份额",
    "冰箱市场只看多门冰箱的销量份额"]) assert.throws(() => args(prompt), Clarify, prompt);
});

test("single registered brand and category, before and after the category name", async () => {
  for (const [prompt, name] of [
    ["容声冰箱主要在哪些市场有地位？", "容声"], ["请问容声冰箱的市场地位如何？", "容声"],
    ["海尔冰箱的市场地位是什么水平？", "海尔"], ["海尔冰箱在哪些市场比较有优势？", "海尔"],
    ["容声在冰箱行业的排名怎么样？", "容声"], ["换成美菱冰箱，主要在哪些市场有地位？", "美菱"], ["冰箱品类，海尔主要在哪些市场有地位？", "海尔"],
    ["容声品牌在冰箱市场排名第几？", "容声"], ["美的冰箱的市场位置怎么样？", "美的"],
    ["冰箱市场，美的品牌排名如何？", "美的"], ["Hisense冰箱的优势市场和薄弱市场有哪些？", "Hisense"],
    ["我想看看容声冰箱主要在哪些市场有地位？", "容声"], ["冰箱里面容声有哪些市场有优势？", "容声"],
    ["容声冰箱在各个市场的排名和地位怎样？", "容声"], ["容声冰箱在哪些市场地位较高？", "容声"],
    ["容声冰箱品牌在哪些市场最有优势，哪些市场偏弱？", "容声"], ["容声冰箱的排名靠前吗？", "容声"],
  ]) {
    const task = await route(prompt);
    assert.equal(task.question, "MR-01", prompt);
    assert.equal(task.tool, "get_market_size");
    assert.deepEqual(task.args, { ...home, brand: name });
  }
});

test("exact market, field, channel and comparable periods must survive planning", async () => {
  for (const [part, extra] of [
    ["最近四周在专业电商的销量和销额排名如何", { weeks: 4, channel: "专业电商" }],
    ["只看平台电商，市场位置变了吗", { brand_comparison: true, channel: "平台电商" }],
    ["26W50对26W46的市场地位如何", { week: "26W50", compare_week: "26W46", brand_comparison: true }],
    ["在多门冰箱市场排名如何", { market: "多门冰箱" }],
    ["在市场「厨房」的品牌排名第几", { market: "厨房" }],
    ["在市场“厨房”的战场M3-02排名如何", { market: "厨房", brand_field: "M3-02" }],
    ["在战场「温控」的市场地位如何", { brand_field: "温控" }],
    ["在各渠道和价格带的市场地位怎样", { brand_breakdown: "price_band" }],
    ["在各价格带和渠道的规模、份额、排名如何？哪些是优势市场和薄弱市场", { brand_breakdown: "price_band" }],
    ["按战场及渠道看品牌地位", { brand_breakdown: "field" }],
    ["近四周在平台电商位次变了没有", { weeks: 4, channel: "平台电商", brand_comparison: true }],
    ["的市场地位较上期有变动吗", { brand_comparison: true }],
    ["最近四周各价带的份额和排名如何", { brand_breakdown: "price_band", weeks: 4 }],
    ["在各价值战场的排名如何", { brand_breakdown: "field" }],
    ["在市场“厨房”的价格带“高”排名第几", { market: "厨房", brand_band: "高" }],
    ["近两周对比前两周市场排名上升了吗", { weeks: 2, brand_comparison: true }],
  ]) {
    const task = await route("容声冰箱" + part + "？");
    assert.deepEqual(task.args, { ...home, ...extra }, part);
  }
  assert.deepEqual((await route("在专业电商看容声冰箱主要在哪些市场有地位？")).args, { ...home, channel: "专业电商" });
});

test("ambiguity, extra scopes and missing identity stop before reading", async () => {
  for (const start of ["容声", "冰箱", "我家冰箱", "我们冰箱", "哪个品牌冰箱", "容声和美菱冰箱", "冰箱市场容声和美菱",
    "容声冰箱和美菱冰箱", "冰箱容声及海尔", "容声冰箱上月", "容声冰箱近四周对比前两周", "容声冰箱近三周26W50对26W49",
    "容声冰箱在京东", "容声冰箱只看专业电商城南店", "容声冰箱只看平台电商高价带", "容声冰箱不含专业电商",
    "容声冰箱在市场M3", "容声冰箱上期", "容声冰箱按价带和渠道中的旗舰店看", "容声冰箱在平台电商上周",
    "容声冰箱全渠道", "容声冰箱在专业电商和平台电商", "容声冰箱在战场M1和M2", "容声冰箱没有专业电商的",
    "容声冰箱在各价带和各战场", "容声冰箱在各战场和战场M1", "容声冰箱在价带“高”", "容声冰箱在3000至4000元", "容声冰箱在市场“甲”和市场“乙”",
    "冰箱品牌市占率排名如何？", "容声冰箱里面专业电商的排名和份额是多少？", "容声冰箱中平台电商的销量占比和排名如何？"]) {
    const prompt = start.endsWith("？") ? start : start + "市场地位如何？";
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail("unexpected read " + prompt), classify: () => assert.fail("classifier " + prompt),
    }), Clarify, prompt);
  }
});

test("map, category composition, SKU, growth, strategy and other brand views retain ownership", async () => {
  for (const prompt of ["冰箱各品牌份额如何？", "多门冰箱销售额占比多少？", "冰箱市场分成哪些细分市场？",
    "冰箱平台电商的规模和份额怎样变了？", "容声冰箱组合减量主要出在哪几款？", "容声冰箱增长靠大盘、份额还是产品结构？",
    "容声冰箱的增长空间主要在哪些市场？", "容声冰箱产品价值在哪里？", "美菱冰箱在哪些价带和战场重点布局？",
    "我们在哪些冰箱战场更有优势，弱点在哪？", "容声冰箱在同门价格体系中的位置？"])
    assert.equal(brand.match({ prompt, models: [] }), 0, prompt);
  assert.equal(brand.match({ prompt: "冰箱容声505的市场位置变了吗？", models: ["容声505"] }), 0);
  assert.equal((await route("冰箱容声505的市场位置变了吗？")).question, "MR-05");
  assert.equal((await route("冰箱各品牌份额如何？")).question, "MR-04");
  assert.equal((await route("多门冰箱销售额占比多少？")).question, "MR-04");
});
