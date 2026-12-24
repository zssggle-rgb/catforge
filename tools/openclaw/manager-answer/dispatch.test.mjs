import test from "node:test";
import assert from "node:assert/strict";
import { plan, Clarify } from "./task.mjs";
import { accept, classifier, continueWith, dispatch } from "./dispatch.mjs";
import { measure } from "./replay.mjs";

const models = ["AB-459XYZ", "XY-620B"];
const q = models.join(" 和 ") + " 机身宽度上限750毫米怎么选？";
const part = { label: "尺寸初筛", body: "机身宽上限75 cm。两款资料待核。", evidence_refs: ["/comparison"] };
const brief = {
  question_id: "CR-06", category_code: "REFRIGERATOR", scope: { category_code: "REFRIGERATOR" },
  version: "v", analysis_id: "test", source_analysis_id: "original", method_version: "1.3",
  compact: true, headline: "对比", subjects: models, focus: "selection",
  manager_report: "对比\n\n" + part.label + "　" + part.body, sections: [part], options: [],
  next_checks: ["建议核对预留。"], follow_ups: [], evidence_paths: { "/comparison": "/record/comparison" },
};
const signal = new AbortController().signal;
const pick = async () => "PICK 0 1 0";

test("a replay sends only the natural question, never passes the expected outcome to the Agent", async () => {
  const row = { id: "q1", prompt: q, question: "CR-06", version: "v", source: brief.analysis_id };
  const run = async (...args) => {
    assert.deepEqual(args, [q, signal]);
    return dispatch(q, signal, { read: () => brief, pick });
  };
  const score = await measure(run, row, signal);
  assert.equal(score.status, "matched");
  assert.equal(score.selection, "agent");
  assert.equal(score.report, undefined);
  assert.equal((await measure(run, { ...row, source: "wrong" }, signal)).status, "mismatch");
  assert.equal((await measure(() => ({ clarification: "clarify" }), row, signal)).status, "clarify");
});

test("only one verified primary. Wrong role, topic, suffix, version, axis and incomplete result are rejected", async () => {
  const task = await plan(q);
  assert.equal(accept(task, brief).question, "CR-06");
  for (const patch of [{ question_id: "PR-05" }, { subjects: models.slice(0, 1) }, { subjects: [models[0], "XY-620C"] },
    { evidence_paths: {} }, { method_version: "1.2" }, { sections: [] }])
    assert.throws(() => accept(task, { ...brief, ...patch }));
  for (const changed of ["柜位宽", "机身深", "机身宽上限74cm"]) {
    const replacement = { ...part, body: changed };
    assert.throws(() => accept(task, { ...brief, sections: [replacement], manager_report: "对比\n\n尺寸初筛　" + changed }));
  }
  assert.throws(() => accept({ ...task, args: { version: "old" } }, brief));
  assert.throws(() => accept({ ...task, required: ["成交"] }, brief));
  assert.throws(() => accept({ ...task, conditions: { channels: ["平台电商"] }, required: ["成交"] },
    { ...brief, focus: "comparison" }));
});

test("only transient read failure retries, same task and one pick, no stale result after cancellation", async () => {
  let reads = 0, picks = 0;
  const result = await dispatch(q, signal, { read: async (tool, args) => {
    assert.equal(tool, "compare_products");
    assert.equal(args.prompt, q);
    if (++reads === 1) throw Object.assign(Error(), { code: "ECONNRESET" });
    return brief;
  }, pick: () => { picks++; return "invented answer"; } });
  assert.equal(result.report, brief.manager_report);
  assert.equal(result.actionSource, "default");
  assert.deepEqual([reads, picks, result.retried], [2, 1, true]);
  const incomplete = await dispatch(q, signal, {
    read: () => brief, pick: () => { throw Object.assign(Error(), { stage: "length" }); },
  });
  assert.equal(incomplete.presentationFailure, "length");
  assert.equal(incomplete.actionSource, "default");
  assert.equal(incomplete.report, brief.manager_report);
  await assert.rejects(dispatch(q, signal, { read: () => brief, pick: () => { throw Error(); } }));
  await assert.rejects(dispatch(q, signal, { read: () => { reads++; throw Error("timeout"); }, pick }));
  const ac = new AbortController();
  await assert.rejects(dispatch(q, ac.signal, { read: () => { ac.abort(); return brief; }, pick }));
  assert.equal(reads, 3);
});

test("bind selection across model spacing and keep task id, version, constraints and other side", async () => {
  const original = q.replace(models[1], "样牌 620");
  const options = [models[1], "XY-620C"].map(model => ({ model, sku: model, brand: "样牌", version: "v",
    category_code: "REFRIGERATOR" }));
  const first = await dispatch(original, signal, {
    classify: classifier(() => JSON.stringify({ question: "CR-06", cue: "怎么选", models: [models[0], "样牌 620"] })),
    read: () => ({ ...brief, status: "choose_model", requested: "样牌620", options, field: "competitor" }),
    pick: () => assert.fail(),
  });
  assert.throws(() => continueWith(first, "样牌 XY-620A"));
  const resume = continueWith(first, first.models[0]);
  const second = await dispatch(q, signal, { read: (_, args) => {
    assert.equal(args.version, "v");
    assert.equal(args.prompt, q);
    return brief;
  }, pick }, resume);
  assert.equal(second.binding.id, first.binding.id);
  assert.deepEqual(second.binding.models, models);
  await assert.rejects(plan(q.replace("620B", "620C"), undefined, resume), Clarify);
});

test("decline underspecified model sets, invalid JSON, mixed tasks and unsupported windows", async () => {
  const suggest = async () => ({ question: "BA-05", cue: "销量", models: ["样牌620"] });
  for (const prompt of ["样牌620 与 另牌459 谁销量高", "样牌6200 销量如何", "样牌620 上月销量如何",
    "AB-459XYZ 卖点和销量如何"]) await assert.rejects(plan(prompt, suggest), Clarify);
  await assert.rejects(plan("有无类似产品", classifier(() => "guess")), Clarify);
  const price = await plan(models.join("和") + "成交价相差多少钱");
  assert.equal(price.args.focus, "prices");
  assert.equal(price.args.reference_model, models[1]);
});

test("selection cannot be replaced by transaction data. Require both parts of a mixed question", async () => {
  const both = await plan(models.join(" 与 ") + "怎么选？谁卖得好？");
  assert.throws(() => accept(both, brief));
  assert.throws(() => accept(both, { ...brief, focus: "transactions" }));
  assert.equal(accept(both, { ...brief, focus: "comparison" }).focus, "comparison");
  const choice = await plan(models.join(" 和 ") + "如何选");
  assert.throws(() => accept(choice, { ...brief, focus: "transactions" }));
  const bothParts = await plan(models.join(" 和 ") + "哪款好，谁卖得好？");
  assert.throws(() => accept(bothParts, { ...brief, focus: "transactions" }));
});

test("two brands with the same capacity are not interchangeable", async () => {
  const pair = await plan("样牌620和新牌620怎么选", () => ({
    question: "CR-06", models: ["样牌620", "新牌620"], cue: "怎么选",
  }));
  const headline = "样牌 AB-620X 与 新牌 XY-620B";
  const response = { ...brief, headline, subjects: ["AB-620X", "XY-620B"],
    manager_report: brief.manager_report.replace("对比", headline) };
  assert.equal(accept(pair, response).headline, headline);
  assert.throws(() => accept(pair, { ...response, headline: headline.replace("新牌", "他牌"),
    manager_report: response.manager_report.replace("新牌", "他牌") }));
});

test("no silent widening of time, platform exclusions or dimension scope", async () => {
  for (const query of ["只看京东的成交", "只看平台电商，不要专业电商的销量", "只看专业电商，排除平台电商", "上周销量",
    "和XY-620B机身宽度75cm，高度180cm可以吗"]) {
    await assert.rejects(plan("AB-459XYZ " + query), Clarify);
  }
  assert.equal((await plan("AB-459XYZ 近四周与前四周销量比较")).question, "BA-05");
  assert.equal((await plan("AB-459XYZ 宣传10年保修有依据吗")).question, "PR-05");
});
