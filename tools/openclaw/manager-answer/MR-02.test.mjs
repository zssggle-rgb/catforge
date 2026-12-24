import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import study from "./studies/MR-02.mjs";

const route = prompt => plan(prompt, () => assert.fail("unexpected classifier " + prompt));
const request = { category_code: "REFRIGERATOR", brand: "容声", view: "opportunity", opportunity_review: true, weeks: 1 };
const ctx = prompt => ({ prompt, category: "REFRIGERATOR", models: [] });

test("growth opportunities use one main brand and the requested market, channel and windows", async () => {
  for (const [prompt, extra] of [
    ["容声冰箱的增长空间主要在哪些市场？", {}],
    ["容声冰箱增长空间，近四周对比上期？", { weeks: 4 }],
    ["最近4周容声冰箱，增长空间主要集中在哪些市场？", { weeks: 4 }],
    ["容声冰箱的增长机会主要分布在哪些细分市场？", {}],
    ["我想看看容声冰箱在哪些市场还有增长空间？", {}],
    ["冰箱，海尔的增长机会主要在哪里？", { brand: "海尔" }],
    ["容声冰箱在多门冰箱市场有增长空间吗？", { market: "多门冰箱" }],
    ["上菱冰箱在市场「厨房」的增长空间如何？", { brand: "上菱", market: "厨房" }],
    ["TCL洗衣机的增长空间在哪些市场？", { brand: "TCL", category_code: "WASHER" }],
    ["近四周美的冰箱在专业电商还有哪些增长机会？", { brand: "美的", weeks: 4, channel: "专业电商" }],
    ["容声冰箱在平台电商截至26W50近两周对比26W48，哪些市场有增长机会？",
      { channel: "平台电商", week: "26W50", compare_week: "26W48", weeks: 2 }],
  ]) {
    const task = await route(prompt);
    assert.equal(task.question, "MR-02", prompt);
    assert.equal(task.tool, "get_market_size");
    assert.deepEqual(task.args, { ...request, ...extra }, prompt);
  }
  for (const prompt of ["容声冰箱哪些市场还有增长潜力？",
    "容声冰箱哪些市场容量大、增长快，而品牌份额仍低？哪些市场已占优势但整体趋缓？"]) {
    assert.equal(study.match(ctx(prompt)), 2);
    assert.deepEqual(study.args(ctx(prompt)), request);
  }
  const channel = "专业电商";
  assert.deepEqual(study.args({ ...ctx("近四周容声冰箱只看专业电商，增长机会在哪些市场？"), channel, channels: [channel] }),
    { ...request, weeks: 4, channel });
});

test("literal thresholds are bounded, decimal and retain the 80 percent sensitivity baseline", async () => {
  for (const [text, rules] of [
    ["覆盖门槛从80%放宽到60%后有哪些新增", { min_matched_pct: "60" }],
    ["可比覆盖率从80%降到60.001%", { min_matched_pct: "60.001" }],
    ["可比覆盖率提高到90％", { min_matched_pct: "90" }],
    ["把可比成员覆盖率调到60.25%", { min_matched_pct: "60.25" }],
    ["市场规模10000元以上", { min_market_revenue: "10000" }],
    ["市场销额至少10.05万元，增速超过10%，慢增门槛为-5%", { min_market_revenue: "100500", fast_growth_pct: "10", slow_growth_pct: "-5" }],
    ["覆盖至少100%，规模不低于1000.50元，增速不超过0%", { min_matched_pct: "100", min_market_revenue: "1000.5", slow_growth_pct: "0" }],
  ]) {
    const task = await route("容声冰箱的增长空间，" + text + "？");
    assert.deepEqual(task.args, { ...request, rules }, text);
  }
});

test("do not turn unavailable limits, roles, terms, or product counts into a whole brand request", async () => {
  for (const part of ["我的容声", "广东容声", "这台容声", "除开容声", "两款容声", "上季度容声", "自有容声",
    "容声和美的", "容声旗舰店", "我方", "容声冰箱和美菱", "今年容声", "未归属", "本台容声", "旗下容声", "容量大容声", "规模大容声",
    "大型容声", "小型容声", "沪上容声", "重点美的", "主力容声", "主推美的", "副牌美的", "库存美的",
    "三门容声", "3000元以上容声"]) assert.throws(() => study.args(ctx(part + "冰箱的增长空间主要在哪些市场？")), Clarify);
  for (const part of ["覆盖门槛0%", "覆盖门槛101%", "覆盖率从70%放宽到60%", "覆盖率降至90%", "覆盖率至少70",
    "覆盖率60%和80%", "覆盖率60%，覆盖率50%", "快增门槛为2%，慢增门槛为3%", "市场规模至少0元",
    "上期", "前一期对比本期", "市场地位如何", "品牌排名", "同比增幅", "多门冰箱之外", "市场规模100元以上，规模至少60元",
    "销量增长", "专业电商城南店", "只看平台电商高价带", "按市场“厨房”和市场“客厅”",
    "按专业电商和平台电商合计", "只看已准入", "渠道不可达", "线上", "不看多门冰箱", "只看战场M3", "上周"]) {
    const prompt = "容声冰箱的增长空间主要在哪些市场，" + part + "？";
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail("unexpected read " + prompt), classify: () => assert.fail("unexpected classifier " + prompt),
    }), Clarify, prompt);
  }
});

test("brand standing, category, product scenarios, risk, value and competitor strategy retain their scope", async () => {
  for (const prompt of ["容声冰箱最值得先处理的风险和机会有哪些？", "容声冰箱的市场地位如何？", "容声冰箱增长靠大盘、份额还是产品结构？",
    "容声冰箱有哪些需求空白机会？", "冰箱市场规模和增速如何？", "容声冰箱在同档参考份额下有多少增长空间？",
    "冰箱里的新品机会", "美的冰箱的竞争对手布局有什么机会？"]) assert.equal(study.match(ctx(prompt)), 0);
  assert.equal((await route("容声冰箱主要在哪些市场有地位？")).question, "MR-01");
  assert.equal((await route("冰箱容声505按同档参考份额，大概还有多少增长空间？")).question, "MR-06");
  assert.equal((await route("近四周冰箱专业电商的规模和份额怎样变了？")).question, "MR-04");
});
