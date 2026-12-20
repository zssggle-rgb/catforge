import assert from "node:assert/strict";
import test from "node:test";
import adapter from "./studies/PR-04.mjs";
import { dispatch } from "./dispatch.mjs";
import { Clarify, plan } from "./task.mjs";

const route = s => plan(s, () => assert.fail("unrouted " + s));
const original = "冰箱有哪些价值需求我们没有合适的产品覆盖？";
const prefix = "冰箱专业电商";
const defaults = { category_code: "REFRIGERATOR", view: "layout", layout_insights: true,
  channel: "专业电商", section: "coverage" };

test("original asks for a channel and installed studies honor same-question supply", async () => {
  await assert.rejects(route(original), /渠道/u);
  for (const text of ["有哪些价值需求我们没有合适的产品覆盖？", "我们还有哪些需求没接住？",
    "竞品有产品而我们没有覆盖的需求有哪些？", "我方还缺哪些产品？", "产品布局怎么查？",
    "哪些需求只有竞品覆盖？", "竞品有而我们没有的需求有哪些？", "哪些需求我们没做？",
    "我方有哪些价值需求没有产品接得住？", "哪些价值需求是我们还没覆盖到的？", "哪些需求缺合适的产品？",
    "我方有哪些需求未覆盖？哪款资料需要补？", "产品布局，哪些市场已有方案而我方缺位？", "已有本品覆盖的价值组合有哪些？"]) {
    const task = await route(prefix + text);
    assert.equal(task.question, "PR-04");
    assert.equal(task.tool, "get_consumer_map");
    assert.deepEqual(task.args, defaults);
  }
  assert.deepEqual((await route("冰箱平台电商 2026W50 哪些产品定位重复？")).args,
    {...defaults, channel: "平台电商", week: "2026W50", section: "overlaps"});
  for (const text of ["我们哪些产品存在重叠？", "有哪些本品在同档互相重叠？", "哪些产品定位重复？各自还覆盖什么？"]) {
    assert.deepEqual((await route(prefix + text)).args, {...defaults, section: "overlaps"});
  }
  const catalog = "各系列、价位提供哪些价值组合？哪些产品定位重复？哪些市场已有方案而我方缺位？";
  for (const text of ["产品布局成员明细", "各价位本品提供哪些价值组合", "产品布局，" + catalog]) {
    assert.deepEqual((await route(prefix + text)).args, {...defaults, section: "members"});
  }
  const isolated = new Map([["PR-04", adapter]]);
  for (const [text, section] of [[catalog, "members"], ["哪些市场已有方案而我方缺位？", "coverage"]]) {
    const task = await plan(prefix + text, () => assert.fail(text), undefined, isolated);
    assert.deepEqual(task.args, {...defaults, section});
  }
});

test("unsupported subsets and time windows stop before any read", async () => {
  for (const constraint of ["只看高端", "海尔", "不含美菱", "限十字门", "保鲜需求", "低于3000", "只看已确认系列",
    "品牌为甲", "给小家庭", "26W54", "26W02 和 26W04", "近四周", "上周", "去年同期", "各渠道", "平台电商",
    "本周", "26W04和最新周", "基础市场：「节能」", "排除同档本品", "不含未分档机型", "机身厚度最多60厘米"]) {
    let reads = 0;
    await assert.rejects(dispatch(prefix + "产品布局，" + constraint, new AbortController().signal, {
      read() { reads++; },
    }), Clarify, constraint);
    assert.equal(reads, 0);
  }
});

test("ordinary value, demand, strategy and quoted market names stay with their studies", () => {
  for (const prompt of ["冰箱产品现在主要在提供哪些价值？每种价值对应多大生意？", "冰箱的哪些价值覆盖机型最多？",
    "哪些冰箱需求组合已形成规模，谁在满足它们？", "冰箱专业电商我品哪些型号贡献最多？",
    "冰箱我方的竞争优势和短板", "哪些产品定位重复需要合并或保留？", "冰箱新品如何补位？",
    ...["是", "为", "：", ": ", ""].map(mark => "冰箱市场" + mark + "「产品布局」的成交规模")]) {
    assert.equal(adapter.match({prompt, models: []}), 0, prompt);
  }
  assert.equal(adapter.match({prompt: prefix + "本品位置重叠吗", models: ["AB-260"]}), 0);
});

test("a legacy page or demand answer cannot substitute for a layout receipt", () => {
  for (const data of [{}, {consumer_map: {}}, {product_layout: {question_id: "PR-04"}}]) {
    assert.throws(() => adapter.verify(data, {args: defaults}));
  }
});
