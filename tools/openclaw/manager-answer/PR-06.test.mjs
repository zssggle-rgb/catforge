import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import study from "./studies/PR-06.mjs";
import { managerCard } from "../feishu-expert/card.mjs";
import { continueWith, dispatch } from "./dispatch.mjs";
import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
import { Clarify, plan } from "./task.mjs";

const signal = new AbortController().signal;
const model = "XX-505A(S)";
const channel = "专业电商";
const modules = new Map([["PR-06", study]]);
const route = s => plan(s, () => assert.fail("missed " + s), undefined, modules);
const prefix = "小美505在专业电商同档";
const prompt = prefix + "有优势吗？机身宽度不超过600毫米";
const width = { metric: "body_width", maximum: "600", unit: "mm" };

test("ask for a channel before the original question, preserve variants and adjacent questions", async () => {
  await assert.rejects(route("容声505对同价位冰箱最能拿得出手的地方在哪里？"),
    e => e instanceof Clarify && e.question === "PR-06" && /渠道/.test(e.message));
  for (const intent of ["哪点最能打", "有多强", "优势和短板在哪", "有什么使用限制", "配置差距大吗",
    "里最能拿得出手的地方在哪里", "比起来有啥优劣势", "有哪些长处和不足", "中能打吗",
    "产品的共同选择标准，哪些能力领先、相当或落后？哪些条件限制了使用？"]) {
    const task = await route(prefix + intent);
    assert.equal(task.question, "PR-06");
    assert.deepEqual(task.args, { sku: "小美505", lookup: "model", profile_type: "product_benchmark", channel });
  }
  const task = await route("小美 XX-505A（S）冰箱平台电商同价位哪项领先");
  assert.equal(task.args.sku, model);
  assert.equal(task.args.category_code, "REFRIGERATOR");
  assert.equal(task.args.channel, "平台电商");
  const dated = await route("小美 XX-2024A 在专业电商同档表现咋样");
  assert.equal(dated.args.sku, "XX-2024A");
  const named = await route("美的 BCD-505A 专业电商同档能打吗");
  assert.equal(named.args.sku, "BCD-505A");
  for (const s of ["小美505产品定义", "小美505主打什么卖点", "小美505同档参考份额还有多少增长空间",
    "小美505为何少卖了", "小美505在同价位的销量排名", "小美505用户购买理由", "小美505同档有哪些竞品"]) {
    assert.equal(study.match({ prompt: s, models: ["小美505"] }), 0);
  }
  assert.equal(study.match({ prompt: "小美冰箱和小冰冰箱相比，哪些能力更突出？", models: [] }), 0);
  assert.equal(study.match({ prompt: "小美505与小冰502同档谁有优势？", models: ["小美505", "小冰502"] }), 0);
});

test("keep the measurement, axis, unit and open angle, clarify other constraints", async () => {
  assert.deepEqual((await route(prompt)).args.conditions, [width]);
  assert.deepEqual((await route(prefix + "机身深度≤60.5CM，开门90°能取出整个抽屉吗？")).args.conditions,
    [{ metric: "body_depth", maximum: "60.5", unit: "cm" }, { metric: "drawer_removal_90" }]);
  for (const stem of ["样牌 XY-618A 专业电商和同档比，机身厚度最多 60 cm，",
    "容声505专业电商和同档比，机身厚度最多60cm，", "美菱502在专业电商和同档比，机身深度最多60厘米，"]) {
    const baseline = (await route(stem + "满足条件吗？")).args;
    assert.deepEqual(baseline.conditions, [{ metric: "body_depth", maximum: "60", unit: "cm" }]);
    for (const question of ["符合条件吗？", "是否符合要求？", "能过吗？"]) {
      assert.deepEqual((await route(stem + question)).args, baseline);
    }
    await assert.rejects(route(stem + "符合条件吗？对照组换成海尔"), Clarify);
  }
  for (const s of ["柜位宽只有60厘米", "机身宽60厘米", "整机宽度不超过0mm", "整机深度不超过60.5555cm",
    "机身宽度不超过600mm，深度65行吗", "机身宽度最多600mm，机身深度要合适", "机身宽不超过600mm²",
    "机身深度上限60cm还要能塞进门", "机身深度上限60cm左右", "机身宽不超过600mm或开门90°取出抽屉",
    "机身宽不超过600mm且机身深不超过60cm", "宽度不超过600mm", "柜位只有60厘米", "机身宽小于600mm",
    "机身宽不超过600mm且高度不超过2米", "机身深度最大为60cm，另需散热", "开门80°完整取出抽屉",
    "90°开门怎么样", "上半年优势", "近四周有优势吗", "只比竞品，有什么优势", "价带3000至低于5000优势",
    "和平台电商都有优势吗", "同价位静音有没有优势"]) {
    await assert.rejects(route(prefix + s), Clarify, s);
  }
  await assert.rejects(route("小美505+Pro在专业电商同档强在哪"), Clarify);
  await assert.rejects(route("小美505洗衣机在专业电商同档强在哪"), Clarify);
});

test("allow specific metrics but never silently broaden a requested subset to all peers", async () => {
  const base = "容声505专业电商同价位有优势吗？";
  for (const subset of ["只看海尔", "只跟美的比", "只和同品牌的比", "仅限美菱和海尔", "只看三千元以内的",
    "仅考虑一级能效", "只看3000元以内的", "就看云舟", "单看东岳家的", "只比自家", "只看制冷方式是风冷的",
    "只看能效等级和飞舟", "只看机身宽度不超过750毫米的机型", "跟云舟比", "不含竞品", "限于十字门冰箱",
    "限飞舟", "跟飞舟家的冰箱", "对标云舟", "对照海尔", "就比东岳", "三千以内的", "拿飞舟当对手",
    "除开美菱", "以美的为对手", "对手选海尔", "竞品用美的", "算美的、海尔", "限风冷",
    "不包括美的", "以美的为参照", "比较对象为海尔", "参考组是海尔", "除美的之外", "对比海尔", "对照组换成海尔",
    "美的作为对照", "和海尔比", "风冷的怎么样", "限定一级能效", "不带海尔的"]) {
    let calls = 0;
    await assert.rejects(dispatch(base + subset, signal, { modules, read: () => { calls++; } }),
      e => e instanceof Clarify && /完整参考组/.test(e.message), subset);
    assert.equal(calls, 0);
  }
  for (const date of ["上个月", "这个月", "上个季度", "最近三周", "上个星期"]) {
    await assert.rejects(dispatch(base + date, signal, { modules, read: () => assert.fail("date read") }), Clarify);
  }
  const original = (await route(base)).args;
  for (const metric of ["只看能效等级", "仅关注制冷方式和嵌入类型", "单看制冰方式、温控方式", "只比冷藏容量与耗电量",
    "只看制冷方式和温控方式比较", "跟同价位的其他机型比起来呢", "和同档对手相比怎么样", "与同档相比"]) {
    assert.deepEqual((await route(base + metric)).args, original);
  }
  assert.deepEqual((await route(base + "跟同价位的其他冰箱比起来呢")).args,
    { ...original, category_code: "REFRIGERATOR" });
  assert.deepEqual((await route(base + "只看机身宽度不超过750毫米")).args.conditions, [{ ...width, maximum: "750" }]);
  assert.deepEqual((await route(base + "只看开门90°完整取出抽屉")).args.conditions, [{ metric: "drawer_removal_90" }]);
});

function sign(data) {
  const { version, summary, benchmark, reference_scope, coverage, number_literals, report, follow_ups, provenance } = data;
  const input = { sku: "A", category_code: "REFRIGERATOR", displayed_summary: null, profile_type: "product_benchmark",
    channel, conditions: [width] };
  const body = ["suggestions-v1", "BenchmarkData", { version, summary, benchmark, reference_scope, coverage, number_literals },
    input, report, follow_ups, provenance.evidence];
  const json = JSON.stringify(body, (_, value) => value && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(Object.keys(value).sort().map(k => [k, value[k]])) : value);
  data.analysis_id = createHash("sha256").update(json).digest("hex");
  return data;
}

// This intentionally carries no reference group. The SDK test also feeds
// the actual Python presenter through the adapter for priced and unpriced SKUs.
function receipt() {
  const scope = { category_code: "REFRIGERATOR", instance: "i", project_id: "test", source_id: "s",
    snapshot: "local", fact_manifest_hash: "a".repeat(64) };
  const product = { sku: "A", model, node: "sku-A", brand: "小美" };
  const market_edition = { version: "v", manifest_sha256: "a".repeat(64) };
  const market = { ...product, market: "多门", band: null, source: "graph", fields: [] };
  const definition = { product, scope, question_id: "PR-05", method_version: "1.0", version: "v",
    editions: { battlefield: market_edition } };
  const checks = [{ condition: { ...width }, status: "fail", reason: "above_limit", excess: "1",
    observations: [{ unit: "cm", value: "60.1", evidence_ids: ["text"], excerpt: "60.1cm宽度" }] }];
  const benchmark = { scope, version: "v", question_id: "PR-06", method_version: "1.0", status: "unavailable",
    reason: "no_band_table", market, channel, market_edition, definition, checks };
  const summary = "小美 " + model + " 超出上限 1 mm。";
  const detail = "本款标称 601 mm，超出上限 1 mm。本款条件单独核对，同档强弱不可比。";
  const group = "专业电商本版未绑定价格带表。";
  const refs = ["E3", "E1", "E2", "E4", "E5"];
  const evidence = ["market", "reason", "checks/0", "checks/0/observations", "definition/product"].map((path, i) =>
    ({ source: "fixture", evidence_id: "E" + (i + 1), field_path: "/benchmark/" + path, excerpt: i < 2 ? group : detail }));
  const findings = [{ label: "参考组", detail: group, confidence: "coverage", evidence_refs: ["E1", "E2"] },
    { label: "机身宽度不超过 600 mm", detail, confidence: "conditional", evidence_refs: refs }];
  const follow_ups = ["还差多少证据才能比较？", "参考组怎么确定？", "哪些条件影响安装？"].map((question, i) =>
    ({ question, answer: [group, group + "需同版分档。", detail][i], evidence_refs: i === 1 ? ["E1", "E2"] : [...refs] }));
  return sign({ schema_version: "1.2", generation: "rules", version: "v", summary, benchmark, coverage: [],
    reference_scope: null, number_literals: {}, report: { title: "同档能力", context: "标称值", focus: "建议核实安装图。", findings },
    gaps: ["缺少同档依据"], provenance: { snapshot_id: "local", evidence }, follow_ups });
}

test("reject changed limits, object, observation, status, peer injection, valid but unrelated paths or answers", async () => {
  const ctx = (await route(prompt)).study.ctx;
  assert.equal(study.verify(receipt(), ctx), true);
  for (const mutate of [
    b => { b.channel = "平台电商" }, b => { b.definition.product.model = "XX-505" },
    b => { b.definition.version = "other" }, b => { b.market.node = "wrong" },
    b => { b.peers = [] }, b => { b.market.band = "其他" }, b => { b.status = "ok" },
    b => { b.checks[0].condition.maximum = "601" }, b => { b.checks[0].condition.unit = "cm" },
    b => { b.checks[0].condition.metric = "body_depth" }, b => { b.checks[0].status = "pass" },
    b => { b.checks[0].observations[0].excerpt = "60.1cm面板宽度" }, b => { b.checks[0].excess = "0" },
    b => { b.checks[0].observations[0].evidence_ids = [] },
  ]) {
    const data = receipt();
    mutate(data.benchmark);
    assert.throws(() => study.verify(sign(data), ctx));
  }
  for (const mutate of [
    d => { d.provenance.evidence[3].field_path = "/benchmark/definition/product" },
    d => { d.report.findings[1].evidence_refs.reverse() },
    d => { d.follow_ups[2].evidence_refs = ["E1"] }, d => { d.follow_ups[0].answer = "换答案" },
    d => { d.follow_ups.reverse() }, d => { d.analysis_id = "another" },
  ]) {
    const data = receipt();
    mutate(data);
    assert.throws(() => study.verify(data, ctx));
  }
});

test("preserve the chosen SKU, approved condition and original follow-ups through simulated cards", async () => {
  const options = [model, "XX-505B"].map((m, i) => ({ model: m, sku: i ? "B" : "A", brand: "小美",
    category_code: "REFRIGERATOR", version: "v" }));
  const selection = await dispatch(prompt, signal, { modules, read: () => ({ status: "choose_model", field: "sku", options }) });
  const resume = continueWith(selection, selection.models[0]);
  const read = (tool, args) => {
    assert.deepEqual(args.conditions, [width]);
    assert.equal(args.sku, model);
    assert.equal(args.version, "v");
    const data = receipt();
    if (args.follow_up) data.reply = data.follow_ups.find(x => x.question === args.follow_up.question);
    return captureReceipt(tool, args, data);
  };
  const full = prompt.replace("小美505", selection.models[0]);
  const result = await dispatch(full, signal, { modules, read, pick: () => "PICK 0 1 3" }, resume);
  const card = JSON.stringify(managerCard(result));
  assert.match(card, /超出上限 1 mm/);
  assert.match(card, /未绑定价格带/);
  assert.doesNotMatch(card, /领先|同档参考 0/);
  const evidence = followEvidence(result);
  assert.deepEqual(evidence.order, [3, 1, 2]);
  for (const [i, item] of result.followUps.entries()) {
    const choice = { number: i + 1, question: item.question };
    assert.deepEqual(await resolveFollow(evidence, choice, signal, read), item);
    assert.deepEqual(await resolveFollow(structuredClone(evidence), choice, signal, read), item);
  }
  const fallback = await dispatch(full, signal, { modules, read, pick: () => "PICK 9 9 9" }, resume);
  assert.equal(fallback.actionSource, "default");
  const wrong = structuredClone(resume);
  wrong.studyPicks[0].sku = "B";
  await assert.rejects(dispatch(full, signal, { modules, read }, wrong));
});
