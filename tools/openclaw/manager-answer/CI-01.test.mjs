import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import study from "./studies/CI-01.mjs";
import { Clarify } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import { toolFailure } from "./runtime.mjs";

const context = (prompt, fields) => ({prompt, category: "REFRIGERATOR", dates: [], models: [], channels: [], ...fields});
const args = study.args(context("容声冰箱重点面向哪些家庭？"));

test("CI-01 binds a registered brand, including colloquial requests and category-first wording", () => {
  for (const [prompt, brand] of [
    ["容声冰箱重点面向哪些家庭？", "容声"],
    ["请帮我看看，海尔的冰箱是给谁用的？", "海尔"],
    ["美的冰箱在服务哪类人？", "美的"],
    ["冰箱这块，美菱瞄准谁？", "美菱"],
    ["冰箱里的容声主要面向哪些家庭？", "容声"],
    ["冰箱里的美的面向谁？", "美的"],
    ["冰箱里，容声适合谁？", "容声"],
    ["冰箱里，美的的目标人群有哪些？", "美的"],
    ["冰箱中的美的主要面向哪些家庭？", "美的"],
    ["冰箱，中科美菱服务谁？", "中科美菱"],
    ["说说卡萨帝冰箱的目标客群", "卡萨帝"],
    ["容声冰箱的人群画像，大家有什么共同需求？", "容声"],
    ["冰箱这块，美的主要服务哪些人群，有什么共同需求和差异？", "美的"],
    ["容声冰箱面向哪些家庭？他们之间有什么不同？", "容声"],
    ["容声冰箱究竟是给什么样的家庭设计的？", "容声"],
    ["容声冰箱主要服务谁，有哪些代表机型？", "容声"],
  ]) {
    assert.equal(study.match(context(prompt)), 2, prompt);
    assert.deepEqual(study.args(context(prompt)), {category_code: "REFRIGERATOR", brand,
      profile_type: "consumer_audience", limit: 5});
  }
  assert.equal(study.args(context("海信电视适合谁？", {category: "TV"})).category_code, "TV");
});

test("CI-01 separates market connectors from brands and recognizes consumer groups as the whole audience", () => {
  for (const [prompt, brand] of [
    ["冰箱市场上美菱主要卖给谁？", "美菱"],
    ["海尔冰箱主要服务哪些消费群体？", "海尔"],
    ["容声冰箱主要服务哪些群体？", "容声"],
    ["冰箱，容声的消费者画像", "容声"],
    ["冰箱市场上的美的面向什么样的消费者？", "美的"],
    ["冰箱市场里，海尔的目标消费群体有哪些？", "海尔"],
    ["冰箱市场中容声卖给哪些群体？", "容声"],
    ["冰箱，上菱的消费人群画像", "上菱"],
    ["上菱冰箱的目标群体是谁？", "上菱"],
    ["冰箱市场上，上菱主要服务哪些消费者群体？", "上菱"],
    ["冰箱市场上的上海双鹿针对哪些家庭？", "上海双鹿"],
    ["冰箱，上美菱的消费者画像", "上美菱"],
    ["冰箱市场上美的卖给谁？", "美的"],
    ["冰箱上菱主要服务哪些群体？", "上菱"],
    ["在冰箱市场上上菱主要服务哪些家庭？", "上菱"],
    ["在冰箱品类里，容声的消费者画像", "容声"],
    ["冰箱市场上的上菱的消费者画像", "上菱"],
    ["冰箱市场中，中科美菱的消费者画像", "中科美菱"],
  ]) {
    assert.equal(study.match(context(prompt)), 2, prompt);
    assert.deepEqual(study.args(context(prompt)), {...args, brand}, prompt);
  }
  for (const prompt of ["冰箱市场上菱主要卖给谁？", "冰箱市场上主要卖给谁？",
    "冰箱上美菱卖给谁？", "冰箱，消费者画像", "冰箱市场上的消费者画像", "冰箱市场上容声和美菱的消费者画像",
    "冰箱市场上菱的消费者画像", "冰箱市场中科美菱主要服务哪些群体？",
    "冰箱市场上美菱主要服务哪些消费群体，仅限三门款？"]) {
    assert.equal(study.match(context(prompt)), 2, prompt);
    assert.throws(() => study.args(context(prompt)), Clarify, prompt);
  }
});

test("CI-01 clarifies possible audience qualifiers before reading a brand", () => {
  for (const prompt of ["冰箱里，容声的家庭用户画像", "冰箱，容声家庭用户画像", "容声冰箱的家庭用户画像",
    "冰箱里的美的的家庭用户画像", "冰箱，容声的年轻消费者画像"]) {
    assert.equal(study.match(context(prompt)), 2, prompt);
    assert.throws(() => study.args(context(prompt)), Clarify, prompt);
  }
  assert.deepEqual(study.args(context("冰箱里，容声的消费者画像，重点看“家庭用户”")),
    {...args, audience_names: ["家庭用户"]});
  assert.deepEqual(study.args(context("冰箱里，美的的消费者画像")), {...args, brand: "美的"});
});

test("CI-01 leaves single products, buyer research, market maps, campaigns and rival strategy alone", () => {
  for (const prompt of ["这款冰箱适合谁", "美菱冰箱主要布局在哪些价带、面向谁？",
    "海尔冰箱用户怎么评价品牌？", "容声冰箱实际购买者有哪些人群？", "哪些冰箱需求组合已形成规模，谁在满足它们？",
    "容声冰箱谁在用？", "顾客怎样看容声冰箱", "容声冰箱面向谁做文案？",
    "容声冰箱消费者画像和品牌认知", "实际购买海尔冰箱的消费群体有哪些？",
    "容声冰箱的真实消费者画像", "冰箱市场上美菱实际卖给谁？", "容声冰箱消费者画像及品牌印象",
    "面向哪些家庭做容声冰箱的宣传方案", "容声冰箱主打哪些产品价值", "冰箱哪些价值战场竞争最集中？",
    "容声冰箱给哪些人做促销方案？", "冰箱里哪类人群有哪些需求，关联多大市场？"]) {
    assert.equal(study.match(context(prompt)), 0, prompt);
  }
  assert.equal(study.match(context("容声505面向谁", {models: ["容声505"]})), 0);
});

test("CI-01 never drops requested restrictions or guesses a brand", () => {
  for (const prompt of ["冰箱主要面向谁", "这个牌子的冰箱主要给谁用", "我们冰箱适合谁", "海尔和美菱冰箱的目标人群", "美的冰箱和空调面向哪些家庭",
    "容声冰箱和海尔重点面向哪些家庭？", "容声冰箱线上用户画像", "海尔冰箱只看高端系列，卖给谁",
    "容声冰箱人群画像，限三门款", "容声冰箱对开门款重点面向哪些家庭？", "容声三门款冰箱重点面向哪些家庭？",
    "容声冰箱面向哪些家庭？美的也一样吗？", "容声冰箱目标客群，美的也说说", "容声冰箱面向谁，海尔也讲一下",
    "容声冰箱人群画像，仅限能效一级", "容声冰箱对开门重点面向哪些家庭", "容声冰箱的目标客群包括囤货吗？",
    "容声冰箱的目标客群，比较囤货家庭、保鲜家庭、嵌入家庭", "容声冰箱的目标客群，比较囤货家庭、美的",
    "容声冰箱3000元以内主要面向谁", "容声冰箱主要面向哪些家庭，海尔呢"]) {
    assert.throws(() => study.args(context(prompt)), Clarify, prompt);
  }
  for (const fields of [{category: undefined}, {channels: ["平台电商", "专业电商"]}, {dates: ["最近四周"]},
    {dimension: {axis: "宽"}}, {models: ["容声505"]}]) {
    assert.throws(() => study.args(context("容声冰箱面向谁", fields)), Clarify);
  }
});

test("CI-01 refuses restricted brand spans before reading the roster", async () => {
  const never = () => assert.fail("a restricted brand must not reach a model or MCP");
  for (const term of ["广东", "华东", "东北地区", "广州", "旗舰店", "直营", "自营", "线下", "进口",
    "大容量", "三千元以上", "一级能效", "高端", "部分", "仅", "除开", "不看", "未归属",
    "上月", "预售", "主力", "新款", "双十一", "百亿补贴", "促销期", "超市", "其他",
    "国补期间", "京津冀", "限定", "不考虑", "不包括", "新上市", "带制冰的", "一级", "风冷", "除菌"]) {
    for (const prompt of [term + "容声冰箱重点面向哪些家庭？", "冰箱里，" + term + "容声主要服务谁？",
      "海尔" + term + "洗衣机的目标客群有哪些？"]) {
      await assert.rejects(dispatch(prompt, new AbortController().signal, {
        classify: never, read: never, pick: never,
      }), Clarify, prompt);
    }
  }
});

test("CI-01 keeps an explicitly named brand intact and checks only its own span", () => {
  const question = "品牌「上海双鹿」冰箱的目标客群，比较「大容量家庭」和「高端家庭」";
  assert.deepEqual(study.args(context(question)), { ...args, brand: "上海双鹿", audience_names: ["大容量家庭", "高端家庭"] });
  assert.deepEqual(study.args(context("品牌「甲乙」洗衣机面向谁？", { category: "WASHER" })),
    { ...args, brand: "甲乙", category_code: "WASHER" });
  assert.equal(study.match(context("容声冰箱促销方案主要面向哪些家庭？")), 0);
  assert.equal(study.match(context("容声冰箱做促销选哪几款，补贴由谁承担？")), 0);
  for (const prompt of ["广东容声冰箱面向谁？", "广东品牌「容声」冰箱面向谁？",
    "品牌「容声」部分冰箱面向谁？", "品牌「海尔」和「美菱」冰箱面向谁？",
    "品牌「高端容声」冰箱面向谁？", "品牌「容声」冰箱面向谁？只看广东"]) {
    assert.throws(() => study.args(context(prompt)), Clarify, prompt);
  }
});

test("only a scoped roster miss becomes a fixed brand clarification", () => {
  const message = "所选品类的授权目录中没有该品牌，请核对品牌登记名称";
  const result = detail => ({ isError: true, content: [{ type: "text", text: "tool error: " + detail }] });
  for (const [tool, input, detail] of [
    ["get_brand_profile", args, message],
    ["get_product_value_map", { brand: "甲方" }, "该品类的授权目录没有此主品牌，请核对登记名称。"],
    ["get_market_size", { brand: "甲方", brand_landscape: true }, "未找到授权主品牌。"],
    ["get_market_size", { brand: "甲方", view: "opportunity", opportunity_review: true }, "未找到授权主品牌。"],
  ]) {
    const failure = toolFailure(tool, input, result(detail + " private"));
    assert.ok(failure instanceof Clarify);
    assert.match(failure.message, /品牌全名/);
    assert.doesNotMatch(failure.message, /private/);
  }
  for (const detail of ["请求超出授权范围", "数据版本已切换", "当前数据或参数不可用", "未找到授权主品牌。"]) {
    assert.equal(toolFailure("get_brand_profile", args, result(detail)).message, "unavailable expert data");
  }
  assert.equal(toolFailure("get_market_size", args, result("未找到授权主品牌。")).message, "unavailable expert data");
  for (const change of [{brand: " "}, {view: "size"}, {opportunity_review: "true"}, {opportunity_review: false}]) {
    const query = { brand: "甲方", view: "opportunity", opportunity_review: true, ...change };
    assert.equal(toolFailure("get_market_size", query, result("未找到授权主品牌。")).message, "unavailable expert data");
  }
  assert.equal(toolFailure("get_brand_profile", {}, result(message)).message, "unavailable expert data");
  assert.match(toolFailure("get_sku_profile", {}, result("需要完整型号")).message, /完整型号/);
});

test("CI-01 keeps one or two explicit audience names without turning them into brands", () => {
  for (const prompt of ["容声冰箱囤货家庭和保鲜家庭有哪些共同需求？", "容声冰箱的目标客群里，比较“囤货家庭”与“保鲜家庭”",
    "容声冰箱的目标客群，请比较囤货家庭和保鲜家庭", "容声冰箱的目标客群，请比较囤货家庭、保鲜家庭",
    "容声冰箱的目标客群是否包括囤货家庭与保鲜家庭？", "容声冰箱的目标客群，比较囤货家庭与「保鲜家庭」"]) {
    assert.equal(study.match(context(prompt)), 2);
    assert.deepEqual(study.args(context(prompt)), {...args, audience_names: ["囤货家庭", "保鲜家庭"]});
  }
  assert.deepEqual(study.args(context("容声冰箱的目标客群中重点看「囤货家庭」")).audience_names, ["囤货家庭"]);
  assert.deepEqual(study.args(context("容声冰箱的目标客群，重点看囤货家庭")).audience_names, ["囤货家庭"]);
  assert.deepEqual(study.args(context("容声冰箱的目标客群包括囤货家庭吗？")).audience_names, ["囤货家庭"]);
  assert.deepEqual(study.args(context("容声冰箱的目标客群，请比较有孩家庭与小户型家庭")).audience_names,
    ["有孩家庭", "小户型家庭"]);
  assert.throws(() => study.args(context("容声冰箱的目标客群，比较“甲”“乙”“丙”")), Clarify);
});

// Independent JSON fixture. Re-seal selected mutations to exercise row checks
// even when the changed content carries a consistent display checksum.
function seal(data) {
  const {members, ...header} = data.brand_audience;
  const payload = [data.analysis_id, data.summary, header, data.coverage_comparison, data.report, data.gaps,
    data.provenance, data.follow_ups];
  const keys = new Set();
  JSON.stringify(payload, (key, value) => { keys.add(key); return value; });
  data.presentation_digest = createHash("sha256").update(JSON.stringify(payload, [...keys].sort())).digest("hex");
  return data;
}

function receipt({empty = false, legacy = false} = {}) {
  const original = {kind: "audience_text", evidence_id: "a1", value: "节能家庭"};
  const member = (sku, model) => ({product: {brand: "容声", model, sku}, role: "own", originals: sku === "B" ? [original] : []});
  const target = code => ({code, name: "家庭", node: "n" + code});
  const example = {model: "型号乙", original, task_node: null, task_tag: null, case: {sku: "B",
    audience: {local: "L", tags: [target("X"), target("Y")], source_ids: ["a1"]},
    question_node: "q", factor: "用电", tasks: [], criteria: [{local_audiences: {L: "节能家庭"},
      responses: [{common: [target("C")]}]}]}};
  const codes = empty ? [] : ["X", "Y"];
  const page = {brand: "容声", question_id: "CI-01", method_version: "1.0", source_methods: {"CI-04": "1.0"},
    basis: "authorized_category_models", scope: {category_code: "REFRIGERATOR", snapshot: "s"},
    buyer_profile_status: "unavailable", version: "v", offset: 0, next_offset: null, total_skus: 2,
    members: {A: member("A", "型号甲"), B: member("B", "型号乙")}, local_audiences: [], total_local_audiences: 0,
    shared_tasks: {}, shared_concerns: empty ? {} : {C: codes},
    audiences: codes.map(code => ({audience: target(code), skus: ["B"], cases: [structuredClone(example.case)],
      tasks: [], concerns: [{target: target("C"), skus: ["B"]}]})),
    no_common_audience_skus: empty ? ["A", "B"] : ["A"], no_question_skus: ["A"]};
  const contrast = {shared: null, left_only: null, right_only: null};
  const comparison = {method_version: "1.1", total: 2, classified: empty ? 0 : 1, unclassified: empty ? 2 : 1,
    roster: ["A", "B"], missing_models: empty ? {A: "型号甲", B: "型号乙"} : {A: "型号甲"}, tag_buckets: empty ? {} : {2: ["B"]},
    focus: codes, challenger_ceiling: empty ? null : 2, lead_at_risk: empty ? null : true,
    groups: codes.map((code, group_index) => ({code, name: "家庭", group_index, coverage: 1, rank: 1, breadth: "single",
      remaining_support: 0, remaining_total: 1, example: structuredClone(example), overlap_with_leader: ["B"], exclusive_skus: []})),
    pair: empty ? null : {left: "X", right: "Y", overlap_skus: ["B"], same_question_skus: ["B"],
      tasks: contrast, concerns: {...contrast, shared: "C"}}};
  const data = {version: "v", analysis_id: "ID", summary: "仅作单款线索", brand_audience: page, report: {findings: []},
    gaps: ["买家待查"], follow_ups: [],
    provenance: {snapshot_id: "s", evidence: []}};
  function add(label, field_path, detail) {
    const id = "E" + (data.provenance.evidence.length + 1);
    data.provenance.evidence.push({evidence_id: id, field_path, excerpt: detail});
    data.report.findings.push({label, detail, evidence_refs: [id]});
  }
  add("资料覆盖", legacy ? "/brand_audience/no_common_audience_skus" : "/coverage_comparison",
    legacy ? "1 款缺通用客群依据，1 款缺选购问题。" : "资料不足");
  for (const [i, code] of codes.entries()) {
    if (legacy) add("家庭", "/brand_audience/audiences/" + i, "涉及 1 款。通用任务关系待补。共同关注点包括家庭。");
    else {
      add("家庭（" + code + "）", "/coverage_comparison/groups/" + i, "单款线索");
      if (i === 0) add("两组需求", "/coverage_comparison/pair", "共标一款。");
    }
  }
  if (legacy) {
    data.provenance.evidence.push({evidence_id: "groups", field_path: "/brand_audience/audiences"},
      {evidence_id: "buyer", field_path: "/brand_audience/buyer_profile_status"});
    return {...data, summary: "容声在本品类有 2 款授权机型，1 款有通用客群依据。", follow_ups: [
      {question: "哪些型号缺少可归类的客群依据？", evidence_refs: ["E1"],
        answer: "1 款缺通用客群依据，1 款缺选购问题。可按页核对这些完整型号及已有原文。"},
      {question: "能把各客群覆盖的机型数相加吗？", evidence_refs: ["groups"],
        answer: "同一款可以关联多个人群。看合计时按授权机型去重。"},
      {question: "这些客群可以代表实际买家吗？", evidence_refs: ["buyer"],
        answer: "当前只有产品面向的人群资料，实际买家构成待独立调查。"},
    ]};
  }
  if (!empty) {
    add("补齐会改判吗", "/coverage_comparison/challenger_ceiling", "可能改判。");
  }
  data.provenance.evidence.push({evidence_id: "tags", field_path: "/coverage_comparison/tag_buckets"},
    {evidence_id: "missing", field_path: "/coverage_comparison/missing_models"},
    {evidence_id: "buyer", field_path: "/brand_audience/buyer_profile_status"});
  data.follow_ups = [
    {question: "重叠吗", answer: empty ? "待核" : "一款", evidence_refs: empty ? ["tags"] : ["tags", "E3"]},
    {question: "还缺哪些款", answer: "查未归类清单", evidence_refs: ["missing"]},
    {question: "代表买家吗", answer: "待核", evidence_refs: ["buyer"]},
  ];
  return seal({...data, coverage_comparison: comparison});
}

test("CI-01 preserves the source findings and the obligatory overlap, accepts released legacy pages", () => {
  const data = receipt();
  assert.equal(study.verify(data, {args}), true);
  const selected = study.present(data, {args});
  assert.equal(selected.primary[0], data.report.findings[0]);
  assert.equal(selected.primary[2].label, "两组需求");
  assert.equal(selected.primary[3], data.report.findings[3]);
  assert.equal(selected.optional[0], data.report.findings[4]);
  assert.deepEqual(selected.subjects, []);
  const old = receipt({legacy: true});
  assert.equal(study.present(old, {args}).primary[1], old.report.findings[1]);
  assert.throws(() => study.verify(old, {args: {...args, audience_names: ["X"]}}));
  const unknown = receipt({empty: true});
  const result = study.present(unknown, {args});
  assert.deepEqual(result.primary, unknown.report.findings);
  assert.match(result.actions[0], /未归类/);
});

test("CI-01 off-page examples keep their own local audience quote, paging and names are bound", () => {
  const data = receipt();
  data.brand_audience.next_offset = 1;
  delete data.brand_audience.members.B;
  for (const g of data.brand_audience.audiences) g.cases = [];
  const request = {...args, limit: 1};
  assert.equal(study.verify(seal(data), {args: request}), true);
  assert.throws(() => study.verify(data, {args}));
  assert.throws(() => study.verify(data, {args: {...request, audience_names: ["家庭"]}}));
  assert.throws(() => study.verify(data, {args: {...request, audience_names: ["Y", "X"]}}));
  data.coverage_comparison.groups[0].example.original.evidence_id = "a2";
  assert.throws(() => study.verify(seal(data), {args: request}));
});

test("CI-01 rejects cross-question examples, bad denominators, wrong breadth, valid but swapped paths", () => {
  for (const corrupt of [
    d => d.brand_audience.brand = "海尔", d => d.brand_audience.scope.category_code = "TV",
    d => d.brand_audience.version = "old", d => d.brand_audience.offset = 5, d => d.brand_audience.total_skus = 9,
    d => d.brand_audience.no_common_audience_skus.push("B"), d => d.brand_audience.audiences[0].skus.push("B"),
    d => d.brand_audience.audiences[0].cases[0].criteria[0].local_audiences = {K: "其他"},
    d => d.coverage_comparison.groups[0].example.model = "错款",
    d => d.coverage_comparison.groups[0].example.case.question_node = "q2",
    d => d.coverage_comparison.groups[0].example.task_node = "跨题任务",
    d => d.coverage_comparison.groups[0].example.original.value = "其他人群",
    d => d.coverage_comparison.groups[0].coverage = 9, d => d.coverage_comparison.groups[0].breadth = "broad",
    d => d.coverage_comparison.groups[0].group_index = 1, d => d.coverage_comparison.classified = 2,
    d => d.coverage_comparison.lead_at_risk = false, d => d.coverage_comparison.pair.tasks.shared = "第三组",
    d => d.coverage_comparison.tag_buckets[2].push("A"), d => d.coverage_comparison.pair.overlap_skus = [],
    d => d.provenance.evidence[1].field_path = "/coverage_comparison/groups/1",
    d => d.follow_ups[0].evidence_refs = ["tags", "E2"],
    d => d.report.findings[1].detail = "替换内容", d => d.report.findings[1].evidence_refs = ["E4"],
  ]) {
    const data = receipt();
    corrupt(data);
    assert.throws(() => study.verify(seal(data), {args}), /回执/, String(corrupt));
  }
});

test("CI-01 detects text, reply and original reference substitutions after computation", () => {
  for (const mutate of [d => d.analysis_id = "other", d => d.gaps = [], d => d.summary = "已确认主打",
    d => d.follow_ups[0].answer = "替换答案", d => d.follow_ups[0].evidence_refs = ["E2"],
    d => d.report.findings[1].detail = d.provenance.evidence[1].excerpt = "无依据的结论"]) {
    const data = receipt();
    mutate(data);
    assert.throws(() => study.present(data, {args}), /回执/);
  }
});

test("CI-01 also checks released 1.0 evidence, answers and the local task links", () => {
  for (const change of [
    d => d.report.findings[1].detail = d.provenance.evidence[1].excerpt = "涉及 1 款。另有其他任务。",
    d => d.follow_ups[0].answer = "其他答案", d => d.follow_ups[0].evidence_refs = ["groups"],
    d => d.brand_audience.audiences[0].concerns = [],
    d => d.brand_audience.audiences[0].cases[0].criteria[0].responses[0].common = [],
  ]) {
    const legacy = receipt({legacy: true});
    change(legacy);
    assert.throws(() => study.verify(legacy, {args}), /回执/);
  }
});


test("CI-01 only masks complete market names when matching audience language", () => {
  for (const name of ["品牌份额谁领先", "面向谁", "目标人群", "消费者画像", "适合哪些家庭"]) {
    for (const marker of ["", "为", "是", "：", ": "]) {
      assert.equal(study.match(context("冰箱市场" + marker + "「" + name + "」的份额")), 0, name);
    }
  }
  const outside = "容声冰箱主要服务哪些人群？仅限市场为「价值战场」";
  assert.equal(study.match(context(outside)), 2);
  assert.throws(() => study.args(context(outside)), Clarify);
  assert.equal(study.match(context(outside, {models: ["BCD-500"]})), 0);
  assert.equal(study.match(context("容声冰箱市场为「适合谁」的真实购买者画像")), 0);
  assert.equal(study.match(context("冰箱市场为「品牌份额谁领先")), 2);
  assert.throws(() => study.args(context("容声冰箱主要服务哪些家庭？", {channels: ["平台电商"]})), Clarify);
  assert.deepEqual(study.args(context("容声冰箱的消费者画像，重点看“家庭用户”")),
    {...args, audience_names: ["家庭用户"]});
});
