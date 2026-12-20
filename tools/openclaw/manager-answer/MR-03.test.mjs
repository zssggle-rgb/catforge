import test from "node:test";
import assert from "node:assert/strict";

import { Clarify } from "./task.mjs";
import study from "./studies/MR-03.mjs";

const prompt = "冰箱市场分成哪些细分市场？同一款能同时进几个价值战场？";
const ctx = { prompt, models: [], category: "REFRIGERATOR" };
const args = study.args(ctx);
const query = (prompt, conditions) => study.args({ ...ctx, prompt, ...conditions });

test("distinguish a market map from position, size, competition and other studies", () => {
  for (const text of [prompt, "冰箱市场都分哪几块？", "彩电怎么划分细分市场？", "多门冰箱有没有重叠的价值战场？",
    "冰箱哪些机型没进战场？", "冰箱还有多少款未归属？", "多门冰箱战场 M4-01 和 M4-04 交集有哪些机型？"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 2, text);
    assert.ok(query(text));
  }
  for (const text of ["冰箱", "冰箱的产品价值地图", "冰箱市场容量和各品牌份额", "容声冰箱市场地位怎么样",
    "冰箱价值战场竞争格局", "冰箱哪些细分市场增长快？", "冰箱最值得买哪款", "冰箱品牌布局",
    "冰箱怎么选", "冰箱的消费者洞察地图", "容声505卖得怎么样",
    "冰箱哪些价值战场竞争最集中，哪些最分散？", "我们在哪些冰箱战场更有优势，弱点在哪？",
    "容声冰箱主要在哪些市场有地位？", "美菱冰箱在哪些价带和战场重点布局？"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 0, text);
  }
  assert.equal(study.match({ ...ctx, models: ["容声505"], prompt: "容声505进了哪些战场" }), 0);
  assert.equal(study.match({ ...ctx, prompt: "冰箱分哪几类" }), 1);
});

test("send only explicit catalog filters and preserve left/right order", () => {
  assert.deepEqual(args, { category_code: "REFRIGERATOR" });
  assert.deepEqual(query("彩电市场地图", { category: "TV" }), { category_code: "TV" });
  assert.deepEqual(query("冰箱只有基础市场的机型"), { ...args, coverage: "base_only" });
  assert.deepEqual(query("冰箱未归属"), { ...args, coverage: "unassigned" });
  assert.deepEqual(query("冰箱归属有冲突的机型"), { ...args, coverage: "conflict" });
  assert.deepEqual(query("冰箱市场「多门冰箱」专业电商3200至低于5000的机型", { channel: "专业电商" }),
    { ...args, market: "多门冰箱", channel: "专业电商", band: "3200至低于5000" });
  for (const [word, operation] of [["交集", "intersection"], ["去重合计", "union"], ["仅前者", "left_only"], ["仅后者", "right_only"]]) {
    assert.deepEqual(query("多门冰箱价值战场M4-04和M4-01的" + word),
      { ...args, market: "多门冰箱", fields: ["M4-04", "M4-01"], operation });
  }
});

test("clarify rather than silently broadening explicit scope", () => {
  for (const conditions of [{ category: undefined }, { models: ["容声505"] }, { dates: ["最近四周"] },
    { channels: ["平台电商", "专业电商"] }, { dimension: { axis: "宽" } }]) {
    assert.throws(() => query(prompt, conditions), Clarify);
  }
  for (const text of ["冰箱市场地图只看500升", "容声冰箱市场地图", "冰箱专业电商3000元以下市场地图",
    "多门冰箱未归属", "多门冰箱战场M4-01与M4-01交集", "冰箱价值战场M4-01", "冰箱未归属和归属冲突",
    "冰箱的嵌入战场有哪些机型", "多门冰箱M4-01和M4-02分别看看", "冰箱市场地图下一页", "冰箱只看本品"]) {
    assert.throws(() => query(text), Clarify, text);
  }
});

function receipt() {
  const fields = [1, 2].map(i => ({ code: "M4-0" + i, name: "场" + i, node: "f" + i, count: 1 }));
  const group = { name: "多门冰箱", count: 6, with_fields: 1, fields };
  const members = Array.from({ length: 5 }, (_, i) =>
    ({ sku: "S" + i, model: "T" + i, market: group.name, source: "supplement", fields: [] }));
  const selection = { coverage: "all", lookup: "sku", fields: [], operation: "intersection" };
  const participation = { with_fields: 1, multiple: 1, links: 2, max_fields: 2, missing_questions: 0,
    supplement: 5, graph_only_base: 0, unassigned: 0, conflicts: 0 };
  const page = { question_id: "MR-03", method_version: "1.0", version: "v", coverage: "authorized_subset",
    scope: { category_code: ctx.category, snapshot: "snap" }, authorized: 6, matches: 6, unassigned: 0, conflicts: 0,
    markets: [group], members, offset: 0, next_offset: 5, selection, participation };
  const evidence = ["", "/members", "/markets", "/participation", "/markets/0", "/markets/0/fields/0"]
    .map(path => ({ evidence_id: "ref" + path, field_path: "/market_map" + path, excerpt: "内容" + path }));
  const findings = evidence.map(e => ({ label: e.field_path, detail: e.excerpt, evidence_refs: [e.evidence_id] }));
  return { version: "v", market_map: page, report: { findings }, provenance: { evidence, snapshot_id: "snap" } };
}

test("highlight whole membership despite a first page of only supplemental SKUs", () => {
  const data = receipt();
  const out = study.present(data, { ...ctx, args });
  assert.deepEqual(out.subjects, []);
  assert.equal(out.primary[0], data.report.findings[2]);
  assert.equal(out.primary[1], data.report.findings[3]);
  assert.equal(out.optional[0], data.report.findings[5]);
  assert.match(out.actions[0], /^建议.*翻完/);
  const page = data.market_map;
  page.selection.coverage = "base_only";
  page.matches = 5;
  page.next_offset = null;
  Object.assign(page.participation, { with_fields: 0, multiple: 0, max_fields: 0, links: 0 });
  const subset = study.present(data, { ...ctx, args: { ...args, coverage: "base_only" } });
  assert.equal(subset.primary.at(-1), data.report.findings[1]);
  assert.deepEqual(subset.optional, []);
});

test("reject swapped scope, bad paging, duplicate members and spliced references", () => {
  for (const change of [
    p => p.question_id = "MR-05", p => p.version = "other", p => p.scope.category_code = "TV",
    p => p.selection.market = "多门冰箱", p => p.selection.channel = "专业电商", p => p.selection.coverage = "conflict",
    p => p.selection.fields = ["M4-01"], p => p.offset = 2, p => p.next_offset = null,
    p => p.members.pop(), p => p.members[0].market = "其他", p => p.members[0].sku = "S2",
    p => p.participation.multiple = 2, p => p.markets[0].count = 7, p => p.participation.links = 1,
    (p, d) => d.report.findings[1].detail = "错配", (p, d) => d.report.findings[2].evidence_refs = ["ref"],
    (p, d) => d.provenance.evidence[3].field_path = "/market_map/members",
  ]) {
    const data = receipt();
    change(data.market_map, data);
    assert.throws(() => study.present(data, { ...ctx, args }), /市场地图/, String(change));
  }
});

test("select only a validated pair and reject swapping members or scope", () => {
  const data = receipt();
  const page = data.market_map;
  const text = "多门冰箱战场M4-01和M4-02的交集";
  const request = { prompt: text, args: query(text) };
  Object.assign(page.selection, { market: "多门冰箱", fields: ["M4-01", "M4-02"] });
  page.members = [{ ...page.members[0], source: "graph", fields: page.markets[0].fields }];
  page.matches = 1;
  page.next_offset = null;
  page.participation.supplement = 0;
  page.overlap = { intersection: 1, left_only: 0, right_only: 0, union: 1 };
  for (const path of ["/overlap", "/markets/0/fields/1"]) {
    data.provenance.evidence.push({ evidence_id: path, field_path: "/market_map" + path, excerpt: path });
    data.report.findings.push({ label: path, detail: path, evidence_refs: [path] });
  }
  const out = study.present(data, request);
  assert.equal(out.primary[0].label, "/overlap");
  assert.equal(out.optional.length, 2);
  page.overlap.union = 2;
  assert.throws(() => study.present(data, request), /市场地图/);
  page.overlap.union = 1;
  page.members[0].fields = page.members[0].fields.slice(0, 1);
  assert.throws(() => study.present(data, request), /市场地图/);
});

test("an older page still gives the catalog, never a page-derived maximum", () => {
  const data = receipt();
  delete data.market_map.participation;
  data.report.findings.splice(2, 2);
  assert.throws(() => study.present(data, { prompt, args }), Clarify);
  const out = study.present(data, { prompt: "冰箱有哪些细分市场", args });
  assert.equal(out.primary[0], data.report.findings[0]);
  assert.ok(out.optional.includes(data.report.findings[2]));
});
