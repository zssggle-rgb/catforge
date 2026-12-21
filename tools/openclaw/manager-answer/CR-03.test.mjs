import assert from "node:assert/strict";
import test from "node:test";
import study from "./studies/CR-03.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const original = "冰箱哪些价值战场竞争最集中，哪些最分散？";
const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
const base = { category_code: "REFRIGERATOR", view: "competition", limit: 30, weeks: 1 };

test("unprefixed battlefield competition questions preserve the full category", async () => {
  for (const prompt of [original, "冰箱哪块一家独大？", "冰箱哪块最分散", "冰箱哪个战场HHI最高",
    "冰箱每个战场谁领先，份额集中还是分散，有多少实力接近的对手，竞争是否加剧？",
    "冰箱各战场有多少实力接近的对手", "冰箱各战场竞争加剧了吗", "冰箱各战场谁领跑？",
    "冰箱哪个价值战场最卷？", "冰箱各战场谁追得最紧？", "冰箱战场上的头部差距是拉大还是缩小？",
    "冰箱在各个战场上谁领先？", "冰箱各战场销额集中度最高的是哪一个？", "冰箱哪个战场接近的对手最多？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "CR-03", prompt);
    assert.equal(task.tool, "get_market_size");
    assert.equal(task.skill, "catforge-market-competition");
    assert.deepEqual(task.args, base);
  }
});

test("keep the exact market, field, channel and two non-overlapping periods", async () => {
  assert.deepEqual((await route("最近四周对比前四周多门冰箱平台电商战场M4-01谁领先")).args,
    { ...base, market: "多门冰箱", fields: ["M4-01"], channel: "平台电商", weeks: 4 });
  assert.deepEqual((await route("冰箱专业电商26W08对26W04各战场竞争格局")).args,
    { ...base, channel: "专业电商", week: "26W08", compare_week: "26W04" });
  for (const mark of ["是", "为", "：", ": ", ""]) {
    const t = await route("冰箱市场" + mark + "「厨房」战场M1谁领先");
    assert.deepEqual(t.args, { ...base, market: "厨房", fields: ["M1"] });
  }
  assert.deepEqual((await route("冰箱市场「规模」各战场竞争最集中的是哪个")).args, { ...base, market: "规模" });
});

test("ambiguous or unsupported filters never start a tool call", async () => {
  for (const prompt of ["哪块一家独大", "冰箱战场M4-01谁领先", "多门冰箱战场M4-01和M4-02竞争格局",
    "多门冰箱和三门冰箱哪个战场竞争最集中", "冰箱全渠道哪个战场竞争最集中",
    "冰箱平台电商和专业电商哪个战场竞争最集中", "冰箱各战场排除海尔谁领先", "冰箱按销量看各战场竞争格局",
    "冰箱容声在哪个战场竞争最集中", "冰箱战场嵌入贴合谁领先", "冰箱线上各战场竞争强度",
    "冰箱市场「平台电商」各战场谁领先？",
    "冰箱近14周各战场竞争格局", "冰箱近四周对比前两周各战场竞争格局", "上月冰箱各战场竞争格局",
    "冰箱26W54各战场竞争强度", "冰箱26W02对26W04各战场竞争强度", "冰箱近4周26W04对26W02各战场竞争格局"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail("unexpected read"), pick: () => assert.fail("unexpected pick"),
      classify: () => assert.fail("unexpected classification"),
    }), e => e instanceof Clarify, prompt);
  }
});

test("leave catalog, market size, branded strength, single SKU and quoted names with their own studies", async () => {
  for (const prompt of ["冰箱单品受谁威胁", "冰箱我方哪些价值战场有优势，弱点在哪", "冰箱各战场本品的竞争强度",
    "冰箱价值战场有哪些", "冰箱平台电商最近四周的规模和份额", "冰箱市场「一家独大」的规模",
    "冰箱市场为「竞争格局」的份额", "冰箱市场：「集中度」有哪些机型", "冰箱最近四周市场、需求和竞争发生什么变化",
    "冰箱需求组竞争格局", "冰箱多门市场品牌份额排名"]) {
    assert.equal(study.match({ prompt, models: [] }), 0, prompt);
  }
  assert.equal(study.match({ prompt: "BCD-505冰箱在哪个战场领先", models: ["BCD-505"] }), 0);
  assert.equal((await route("最近四周冰箱平台电商的规模和份额怎样变了？")).question, "MR-04");
  assert.equal((await route("冰箱市场包含哪些细分市场？")).question, "MR-03");
});


test("competition alone owns leadership and HHI in both field codes and natural questions", async () => {
  for (const prompt of ["冰箱哪些战场一家独大", "冰箱各战场品牌份额谁领先", "冰箱哪些战场谁领先份额最集中",
    "冰箱哪些战场竞争更激烈了？", "冰箱哪些战场有多少实力接近的对手", "冰箱各战场谁的销额份额最高",
    "冰箱各战场哪个品牌的份额最大？", "冰箱哪些价值战场的份额最集中", "冰箱哪块头部份额差距变小了"]) {
    const t = await route(prompt);
    assert.equal(t.question, "CR-03", prompt);
    assert.deepEqual(t.args, base, prompt);
  }
  for (const prompt of ["多门冰箱 M4-01 的 HHI", "多门冰箱m4-01的hhi 指数", "多门冰箱 M4-01 的赫芬达尔指数",
    "多门冰箱战场M4-01谁的品牌份额最高", "多门冰箱 M4-01 的品牌份额第一是谁"]) {
    const t = await route(prompt);
    assert.equal(t.question, "CR-03", prompt);
    assert.deepEqual(t.args, { ...base, market: "多门冰箱", fields: ["M4-01"] }, prompt);
  }
});

test("preserve a second, independent question and reject other denominators before reading", async () => {
  for (const [prompt, goal] of [
    ["冰箱哪些战场一家独大，还有哪些机型？", "细分市场与价值战场地图"],
    ["多门冰箱 M4-01 有哪些机型，谁领先？", "细分市场与价值战场地图"],
    ["冰箱市场怎么分，哪些战场一家独大？", "细分市场与价值战场地图"],
    ["冰箱哪些战场竞争最集中，各自规模多大？", "市场容量、组成与份额"],
    ["冰箱市场规模有多大？各战场品牌份额谁领先？", "市场容量、组成与份额"],
    ["多门冰箱 M4-01 的 HHI 和各品牌份额各占多少？", "市场容量、组成与份额"],
  ]) {
    await assert.rejects(route(prompt), e => e instanceof Clarify && e.message.includes(goal) &&
      e.message.includes("价值战场竞争格局与强度"), prompt);
  }
  for (const prompt of ["冰箱各战场销量份额谁领先", "冰箱各战场品牌销额份额谁领先，排除海尔",
    "冰箱专业电商与平台电商合计各战场谁领先", "冰箱 M4-01 的 HHI", "多门冰箱 M4-01 与 M4-02 谁领先"]) {
    await assert.rejects(route(prompt), Clarify, prompt);
  }
});
