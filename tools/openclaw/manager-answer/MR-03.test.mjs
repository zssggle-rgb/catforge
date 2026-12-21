import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

import study from "./studies/MR-03.mjs";
import { Clarify } from "./task.mjs";

const prompt = "冰箱市场分成哪些细分市场？同一款能同时进几个价值战场？";
const ctx = { prompt, models: [], category: "REFRIGERATOR" };
const args = study.args(ctx);
const query = (prompt, conditions) => study.args({ ...ctx, prompt, ...conditions });

test("distinguish a market map from position, size, competition and other studies", () => {
  for (const text of [prompt, "冰箱怎么分块，一台能进好几个场吗", "冰箱市场都分哪几块？", "彩电怎么划分细分市场？", "多门冰箱有没有重叠的价值战场？",
    "按价格、规格等如何划分冰箱细分市场？在各市场中，消费者围绕哪些选购问题比较，涉及哪些机型？",
    "多门冰箱M4-01和M4-02的交集", "冰箱市场有哪些？", "多门冰箱有哪些款",
    "冰箱哪些机型没进战场？", "冰箱还有多少款未归属？", "多门冰箱战场 M4-01 和 M4-04 交集有哪些机型？"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 2, text);
    assert.ok(query(text));
  }
  for (const text of ["冰箱", "冰箱的产品价值地图", "冰箱市场容量和各品牌份额", "容声冰箱市场地位怎么样",
    "冰箱价值战场竞争格局", "冰箱哪些细分市场增长快？", "冰箱最值得买哪款", "冰箱品牌布局",
    "冰箱怎么选", "冰箱的消费者洞察地图", "容声505卖得怎么样", "多门冰箱哪些款卖得好",
    "冰箱哪些价值战场竞争最集中，哪些最分散？", "我们在哪些冰箱战场更有优势，弱点在哪？",
    "容声冰箱主要在哪些市场有地位？", "美菱冰箱在哪些价带和战场重点布局？"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 0, text);
  }
  assert.equal(study.match({ ...ctx, models: ["容声505"], prompt: "容声505进了哪些战场" }), 0);
  assert.equal(study.match({ models: [], prompt: "煮饭的肉怎么分块" }), 0);
  assert.equal(study.match({ ...ctx, prompt: "冰箱分哪几类" }), 1);
});

test("accept introductory requests and market composition without dropping a filter", () => {
  for (const text of ["给我看冰箱市场地图", "看下冰箱市场地图", "打开冰箱市场地图", "冰箱市场包含哪些细分市场？",
    "请给我看看冰箱市场地图", "帮我看一下冰箱市场地图", "冰箱市场里都包括哪几个基础市场？",
    "请打开冰箱市场地图", "冰箱市场含哪些细分市场？", "能不能给我看下冰箱市场地图", "我想看一看冰箱市场地图"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 2, text);
    assert.deepEqual(query(text), args, text);
  }
  assert.deepEqual(query("帮我看多门冰箱有哪些机型"), { ...args, market: "多门冰箱" });
  for (const text of ["给我看容声冰箱市场地图", "看下冰箱市场地图，只看容声", "打开冰箱市场地图，限两门",
    "冰箱市场包含哪些细分市场？不看多门冰箱", "冰箱市场地图只含美的", "冰箱市场地图不含三门冰箱",
    "冰箱市场包含哪些细分市场？只看专业渠道", "冰箱市场地图包含容声", "看下十字对开门冰箱有哪些机型"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 2, text);
    assert.throws(() => query(text), Clarify, text);
  }
});

test("send only explicit catalog filters and preserve left/right order", () => {
  assert.deepEqual(args, { category_code: "REFRIGERATOR", include_membership_summary: true });
  assert.deepEqual(query("彩电市场地图", { category: "TV" }), { ...args, category_code: "TV" });
  assert.deepEqual(query("冰箱只有基础市场的机型"), { ...args, coverage: "base_only" });
  assert.deepEqual(query("冰箱未归属"), { ...args, coverage: "unassigned" });
  assert.deepEqual(query("冰箱归属有冲突的机型"), { ...args, coverage: "conflict" });
  assert.deepEqual(query("冰箱市场「多门冰箱」专业电商3200至低于5000的机型", { channel: "专业电商" }),
    { ...args, market: "多门冰箱", channel: "专业电商", band: "3200至低于5000" });
  for (const unit of ["", "元"]) {
    const text = "冰箱市场「多门冰箱」专业电商3200至低于5000" + unit + "的机型";
    assert.equal(study.match({ ...ctx, prompt: text }), 2);
    assert.equal(study.match({ ...ctx, prompt: text, models: ["至低于5000"] }), 0);
  }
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

test("preserve the complete market name, polarity and postposed qualifiers before any read", () => {
  for (const text of [
    "非多门冰箱有哪些机型？", "不看多门冰箱，市场地图还剩哪些？", "十字对开门冰箱有哪些机型？",
    "冰箱市场地图，只看容声", "冰箱市场地图里容声有哪些机型？", "冰箱市场地图，限美的", "冰箱市场地图，只看两门",
    "冰箱市场地图，不包括市场「多门冰箱」", "多门冰箱以外的市场有哪些款？", "冰箱市场地图只查新牌子",
    "冰箱市场地图里风直冷的机型", "冰箱市场「多门冰箱」的机型只看某某牌", "某某牌多门冰箱的成员名单",
    "多门冰箱战场M4-01和M4-02的交集，只查容声",
  ]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 2, text);
    assert.throws(() => query(text), Clarify, text);
  }
  for (const text of ["冰箱市场地图，只看多门冰箱", "冰箱市场「多门冰箱」有哪些机型？"]) {
    assert.deepEqual(query(text), { ...args, market: "多门冰箱" });
  }
  for (const [word, operation] of [["交集", "intersection"], ["仅前者", "left_only"]]) {
    assert.deepEqual(query("冰箱市场「多门冰箱」M4-01 与 M4-02 " + word),
      { ...args, market: "多门冰箱", fields: ["M4-01", "M4-02"], operation });
  }
});

// Independent adversarial fixture. The Python protocol test also passes actual
// get_market_map structuredContent to this adapter for every supported view.
function bind(data) {
  const { lookup, ...selection } = data.market_map.selection;
  const query = { ...selection, category_code: ctx.category, offset: 0, limit: 5, displayed_summary: null };
  const original = ["suggestions-v1", "MarketData",
    { version: data.version, summary: data.summary, market_map: data.market_map }, query,
    data.report, data.follow_ups, data.provenance.evidence];
  const sorted = (_, x) => x && !Array.isArray(x) && typeof x === "object"
    ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => a < b ? -1 : 1)) : x;
  data.analysis_id = createHash("sha256").update(JSON.stringify(original, sorted)).digest("hex");
  return data;
}

function receipt() {
  const fields = [1, 2].map(i => ({ code: "M4-0" + i, name: "场" + i, node: "f" + i, count: 1 }));
  const markets = ["多门冰箱", "三门冰箱"].map((name, i) => ({
    name, count: 5, with_fields: 1, supplement: 4, priced: null, spec_fields: ["门体"], specs: [[name.slice(0, 2)]],
    fields: i ? fields.map(f => ({ ...f, node: "other" + f.node })) : fields,
  }));
  const members = Array.from({ length: 5 }, (_, i) =>
    ({ sku: "S" + i, model: "T" + i, brand: "甲", market: markets[i % 2].name, source: "supplement", fields: [] }));
  const selection = { coverage: "all", lookup: "sku", fields: [], operation: "intersection" };
  const example = { sku: "S8", model: "T8", market: markets[0].name, node: "n8", market_node: "m4",
    field_codes: fields.map(f => f.code), proofs: fields.map(f => ({
      sku: "S8", relation: "购买问题支持入场", source: f.node, target: "q", question_number: "Q1", name: f.name,
      code: f.code, question: { node: "q", role: "主问", factor: "耗电", question: "省电吗" },
    })) };
  const participation = { method_version: "1.0", with_fields: 2, multiple: 2, links: 4, max_fields: 2,
    tied: 2, distribution: [{ fields: 0, members: 8 }, { fields: 2, members: 2 }], missing_questions: 0,
    overlapping_pairs: 2, example, supplement: 8, graph_only_base: 0, unassigned: 0, conflicts: 0 };
  const page = { question_id: "MR-03", method_version: "1.0", version: "v", coverage: "authorized_subset",
    scope: { category_code: ctx.category, snapshot: "snap" }, authorized: 10, matches: 10, unassigned: 0, conflicts: 0,
    markets, members, offset: 0, next_offset: 5, selection, participation };
  const evidence = [], findings = [];
  function cite(path, excerpt, label) {
    const ref = "e" + evidence.length;
    evidence.push({ evidence_id: ref, field_path: "/market_map" + path, excerpt, source: "图谱" });
    if (label) findings.push({ label, detail: excerpt, confidence: "coverage", evidence_refs: [ref] });
    return [ref];
  }
  const root = cite("", "本品类授权 10 款，未归属 0 款，归属冲突 0 款。", "查询范围");
  cite("/members", members.map(m => m.brand + " " + m.model).join("、"), "第 1 至 5 款");
  cite("/markets", "多门冰箱 5 款，三门冰箱 5 款。", "基础市场");
  cite("/participation", "本次命中 10 款，2 款有直接战场关系，其中 2 款参与多个战场。单款最多参与 2 个战场，达到这一数量的有 2 款。共 4 条入场关系，2 对战场有共同机型。", "战场覆盖");
  cite("/participation/example", "多门冰箱的 T8 参与 2 个战场。其中「场1」依据“省电吗”（主问）；「场2」依据“省电吗”（主问）。", "同款入场依据");
  const lead = "「场1」、「场2」并列，各关联 1 款。";
  for (const [i, m] of markets.entries()) {
    cite("/markets/" + i, "共 5 款，其中 1 款关联 2 个战场，4 款仅有基础市场归属。规格组合为门体为" +
      m.specs[0][0] + "。战场包括M4-01 场1、M4-02 场2。", m.name + "（全部授权机型）");
    cite("/markets/" + i + "/fields", lead);
  }
  const follow_ups = [
    { question: "多门冰箱中，哪个选购方向关联的机型最多？", answer: lead + "机型覆盖数不能代表消费者偏好强弱。", evidence_refs: ["e6"] },
    { question: "跨战场的机型怎么统计？", answer: "以机型为单位，同款可参与多个战场。看合计时取并集去重。", evidence_refs: root },
    { question: "能从机型数判断市场份额吗？", answer: "还需要同渠道、同业务期的成交量额及可比市场分母。", evidence_refs: root },
  ];
  return bind({ version: "v", summary: "授权范围内共 10 款，已确认 2 个基础市场。", market_map: page,
    report: { findings }, follow_ups, provenance: { evidence, snapshot_id: "snap" } });
}

const request = { ...ctx, args };
test("all five initial rows lack direct fields, keep the full result and a later tied SKU on this page", () => {
  const data = receipt();
  assert.equal(study.verify(data, request), true);
  const out = study.present(data, request);
  assert.deepEqual(out.subjects, []);
  assert.equal(out.primary[0], data.report.findings[2]);
  assert.equal(out.primary[1], data.report.findings[3]);
  assert.equal(out.optional[0], data.report.findings[4]);
  assert.match(out.actions[0], /^建议.*翻完/);
});

test("reject even re-bound cross-market paths with equal counts and equal leaders", () => {
  for (const change of [
    (p, d) => { const e = d.provenance.evidence; [e[5].field_path, e[7].field_path] = [e[7].field_path, e[5].field_path]; },
    (p, d) => d.provenance.evidence[6].field_path = "/market_map/markets/1/fields",
    (p, d) => d.follow_ups[0].evidence_refs = ["e8"],
    (p, d) => d.follow_ups[0].answer = d.follow_ups[0].answer.replace("「场1」、", ""),
    (p, d) => d.follow_ups[0].question = "三门冰箱中，哪个选购方向关联的机型最多？",
    p => p.markets[0].spec_fields = ["错标"], p => p.markets[0].specs = [["三门"]],
    p => p.participation.example.proofs[0].sku = "S9", p => p.participation.example.proofs[0].target = "other",
    p => p.participation.example.proofs[1].source = "f1", p => p.participation.example.proofs.pop(),
    (p, d) => { d.provenance.evidence[3].excerpt = d.report.findings[3].detail = "单款最多参与 3 个战场。"; },
    p => p.participation.example.field_codes = ["M4-01", "M4-01"],
    p => p.question_id = "MR-05", p => p.version = "other", p => p.scope.category_code = "TV",
    p => p.selection.market = "多门冰箱", p => p.selection.channel = "专业电商", p => p.selection.coverage = "conflict",
    p => p.selection.fields = ["M4-01"], p => p.offset = 2, p => p.next_offset = null,
    p => p.members.pop(), p => p.members[0].market = "其他", p => p.members[0].sku = "S2",
    p => p.participation.tied = 1, p => p.participation.multiple = 1, p => p.markets[0].count = 7,
    p => p.participation.links = 1, p => delete p.participation,
    (p, d) => d.report.findings[1].detail = "错配", (p, d) => d.report.findings[2].evidence_refs = ["e0"],
    (p, d) => d.provenance.evidence[3].field_path = "/market_map/members",
  ]) {
    const data = receipt();
    change(data.market_map, data);
    bind(data);
    assert.throws(() => study.verify(data, request), /市场地图/, String(change));
    assert.throws(() => study.present(data, request), /市场地图/, String(change));
  }
});

test("bind ordered questions, raw rows, limits and version to the original analysis", () => {
  for (const change of [d => d.follow_ups.reverse(), d => d.market_map.participation.example.proofs[0].question_number = "Q2",
    d => d.summary = "替换摘要", d => d.market_map.scope.snapshot = "other", d => d.analysis_id = "other"]) {
    const data = receipt();
    change(data);
    assert.throws(() => study.verify(data, request), /市场地图/);
  }
  assert.throws(() => study.verify(receipt(), { ...request, args: { ...args, version: "other" } }), /市场地图/);
});


test("field codes alone do not request membership in a competition question", () => {
  for (const text of ["冰箱哪些战场一家独大", "多门冰箱 M4-01 的 HHI", "冰箱哪些战场有多少实力接近的对手",
    "冰箱哪些价值战场一枝独秀", "三门冰箱 M2-03 的冠亚差"]) {
    assert.equal(study.match({ ...ctx, prompt: text }), 0, text);
  }
  for (const name of ["HHI", "一家独大", "领先", "份额集中度", "竞争格局", "品牌份额谁领先"]) {
    for (const marker of ["", "为", "是", ": ", "："]) {
      const text = "冰箱市场" + marker + "「" + name + "」有哪些机型？";
      assert.equal(study.match({ ...ctx, prompt: text }), 2, text);
      assert.equal(query(text).market, name, text);
    }
  }
});
