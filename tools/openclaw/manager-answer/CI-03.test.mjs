import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import study from "./studies/CI-03.mjs";
import { dispatch } from "./dispatch.mjs";
import { Clarify, plan } from "./task.mjs";

const base = {category_code: "REFRIGERATOR", view: "demand", weeks: 1, limit: 5};
const classify = () => assert.fail("CI-03 does not use the classifier");
const ctx = prompt => ({prompt, models: [], category: "REFRIGERATOR", channels: []});

test("CI-03 binds category demand, periods, direction, and same-question conditions before reading", async () => {
  for (const [prompt, extra] of [
    ["哪些冰箱需求组合已形成规模，谁在满足它们？", {}],
    ["冰箱哪些客群在什么场景下产生什么需求，关注哪些因素，偏好什么价值？各自关联多大市场？", {}],
    ["帮我看看冰箱的消费者洞察地图", {}],
    ["冰箱哪些需求已经有成交规模？哪些品牌在覆盖？", {}],
    ["冰箱，用电这组关联多大生意？", {group_name: "用电"}],
    ["冰箱需求组“净化”与“用电”两组去重后成交有多大？", {group_name: "净化", compare_group: "用电"}],
    ["冰箱需求地图，任务「task:T1」和「concern:CR1」的交集有多大？", {group: "task:T1", compare_group: "concern:CR1"}],
    ["冰箱场景“炎热天气”对应哪些需求，各自销量如何？", {metric: "units", path_filter: {scene: "炎热天气"}}],
    ["冰箱消费者洞察地图，客群“小家庭”，场景“炎热天气”，关注点“耗电量”，价值“省电”",
      {path_filter: {audience: "小家庭", scene: "炎热天气", concern: "耗电量", value: "省电"}}],
    ["冰箱近四周的需求地图，按销额看", {weeks: 4, metric: "revenue"}],
    ["冰箱需求组合 26W50 对比 26W49 销量和销额", {week: "26W50", compare_week: "26W49"}],
    ["最近两周洗衣机需求地图按成交量看", {category_code: "WASHER", weeks: 2, metric: "units"}],
  ]) {
    const task = await plan(prompt, classify);
    assert.equal(task.question, "CI-03", prompt);
    assert.equal(task.tool, "get_consumer_map");
    assert.deepEqual(task.args, {...base, ...extra}, prompt);
  }
});

test("CI-03 never widens a filtered market or uses a layout query for one channel", async () => {
  for (const prompt of ["用电这组关联多大生意", "冰箱平台电商需求地图", "冰箱各渠道需求地图合计成交额",
    "冰箱需求组合线上有多大规模", "海尔冰箱的消费者洞察地图", "三门冰箱需求地图", "冰箱需求地图只看保鲜",
    "冰箱需求地图排除净化", "冰箱需求地图，场景“厨房”与场景“商店”", "冰箱需求地图，“甲”“乙”“丙”",
    "冰箱需求地图，场景“厨房”与“冬天”", "冰箱需求地图各组合计", "冰箱品牌“海尔”需求地图",
    "冰箱需求地图下的这两组交集", "冰箱近十四周需求地图", "冰箱需求地图26W53对比26W54",
    "冰箱需求地图近4周对比前3周", "冰箱需求地图去年成交量", "冰箱需求地图上周成交较本周如何",
    "冰箱需求地图 26W01 对比 26W02", "冰箱近4周 26W50 对比 26W48 需求地图"]) {
    let calls = 0;
    await assert.rejects(dispatch(prompt, new AbortController().signal, {classify, read: () => {calls++;}}),
      e => e instanceof Clarify && e.question === "CI-03", prompt);
    assert.equal(calls, 0, prompt);
  }
});

test("CI-03 separates single dimensions, a named filter, and quoted market names", async () => {
  for (const [prompt, extra] of [
    ["冰箱哪些客群已经有成交规模？", {rank_dimension: "audience"}],
    ["冰箱哪些客群的成交规模最大？", {rank_dimension: "audience"}],
    ["冰箱按消费人群看销量", {rank_dimension: "audience", metric: "units"}],
    ["冰箱哪些场景有成交规模？", {rank_dimension: "scene"}],
    ["冰箱需求地图，场景成交规模最大的是哪个？", {rank_dimension: "scene"}],
    ["冰箱需求地图按场景看销售额", {rank_dimension: "scene", metric: "revenue"}],
    ["冰箱哪个关注点成交最高？", {rank_dimension: "concern"}],
    ["冰箱关注点“耗电量”的成交规模", {path_filter: {concern: "耗电量"}}],
    ["冰箱场景“炎热天气”的成交规模", {path_filter: {scene: "炎热天气"}}],
    ["冰箱哪些需求组合已形成规模？", {}],
  ]) assert.deepEqual(study.args(ctx(prompt)), {...base, ...extra}, prompt);
  for (const prompt of ["冰箱市场「客群」的成交规模", "冰箱市场「场景」的成交规模",
    "冰箱市场「消费人群」的成交规模", "冰箱细分市场为“关注点”的销量", '冰箱基础市场 "需求组合" 销售额']) {
    assert.equal(study.match(ctx(prompt)), 0, prompt);
  }
  for (const prompt of ["冰箱客群、场景的成交规模", "冰箱需求组“节能”按客群看销量",
    "冰箱需求地图只看市场「客群」", "冰箱需求地图，场景“夏季”按关注点看销售额"]) {
    assert.throws(() => study.args(ctx(prompt)), Clarify, prompt);
  }
});

test("CI-03 leaves product demand, value, layout, competition, motivation and market attribution separate", () => {
  for (const prompt of ["我品冰箱满足了哪些需求组合？", "冰箱有哪些价值需求我们没有合适的产品覆盖？",
    "冰箱这款适合什么家庭，需求什么场景？", "冰箱产品现在主要在提供哪些价值？每种价值对应多大生意？",
    "顾客为什么会把它列入备选？", "容声冰箱主要服务哪些家庭？", "冰箱市场容量有多大？",
    "最近四周冰箱市场、需求和竞争发生了什么变化？", "冰箱供需布局和覆盖有什么缺口？"]) {
    assert.equal(study.match(ctx(prompt)), 0, prompt);
  }
  assert.equal(study.match({...ctx("容声505对应哪些需求和场景，销量有多高？"), models: ["容声505"]}), 0);
});

// A pre-extension ConsumerMapData with no classified groups. The historic
// report can state coverage but must never masquerade as the new ranking.
function oldReceipt() {
  const version = "v", scope = {category_code: "REFRIGERATOR", snapshot: "s"};
  const member = {question_id: "CI-04", version, scope, editions: {}, product: {sku: "A"}, needs: []};
  const consumer_map = {question_id: "CI-03", method_version: "1.0", version, scope,
    source_methods: {"CI-04": "1.0", "MR-04": "1.0"}, editions: {}, members: {A: member},
    weekly_edition: {version: "w", weeks: ["26W02"]}, windows: {current: ["26W02"], previous: []},
    total: 1, matched: 1, offset: 0, next_offset: null, selected_group: null, category_channels: [],
    ungrouped_channels: [], groups: [], ungrouped: ["A"], no_questions: ["A"], multiple_groups: []};
  const summary = "品类授权 1 款，0 款可归入需求分组，1 款待归类。";
  const report = {findings: [{label: "授权范围", detail: summary, evidence_refs: ["E1"]}]};
  const evidence = [{evidence_id: "E1", field_path: "/consumer_map", excerpt: summary}];
  const follow_ups = [1,2,3].map(i => ({question: "问" + i, answer: "核对" + i, evidence_refs: ["E1"]}));
  const payload = {version, summary, consumer_map};
  const query = {category_code: base.category_code, week: null, weeks: 1, compare_week: null, offset: 0,
    limit: 5, group: null, displayed_summary: null};
  const content = ["suggestions-v1", "ConsumerMapData", payload, query, report, follow_ups, evidence];
  const serialized = JSON.stringify(content, (_, v) => v && typeof v === "object" && !Array.isArray(v)
    ? Object.fromEntries(Object.keys(v).sort().map(k => [k,v[k]])) : v);
  return {...payload, report, follow_ups, provenance: {evidence, snapshot_id: "s", weekly_version: "w"},
    gaps: ["关联机型可跨组重叠。价量按每个渠道分别观察，实际购买理由和人群规模需独立证据。"],
    analysis_id: createHash("sha256").update(serialized).digest("hex")};
}

test("CI-03 legacy overview retains only verified coverage; no made-up paths or ranking", () => {
  const data = oldReceipt();
  assert.deepEqual(study.present(data,{args:base}).primary, data.report.findings);
  for (const args of [{metric:"revenue"},{group_name:"节能"},{path_filter:{scene:"夏季"}},{rank_dimension:"scene"}])
    assert.throws(() => study.verify(data,{args:{...base,...args}}), Clarify);
  for (const modify of [d=>d.consumer_map.members = {}, d=>d.consumer_map.weekly_edition.version = "old",
    d=>d.follow_ups[1].answer = "随意答", d=>d.gaps = [], d=>d.provenance.evidence[0].field_path = "/summary"]) {
    const changed = structuredClone(data);
    modify(changed);
    assert.throws(() => study.verify(changed, {args:base}), /回执|引用/u);
  }
});
