import test from "node:test";
import assert from "node:assert/strict";

import { dispatch, continueWith } from "./dispatch.mjs";
import { Clarify, plan } from "./task.mjs";
import { managerCard } from "../feishu-expert/card.mjs";
import { measure, replayPassed } from "./replay.mjs";

const signal = new AbortController().signal;
const model = "XY-618A";
const prompt = "样牌 XY-618A 专业电商销量下降，应该先查市场还是自己？降5%要多卖多少台才能保住销额？";
const labels = { "BA-06": "先核市场收缩。", "PS-01": "仅为保额门槛。", "MR-05": "本期位置。", "CI-05": "只看选购理由。", "MR-06": "仅为参考空间。" };
const adapter = id => ({
  match: () => 2,
  args: ({ models: [code], channel }) => (id === "CI-05" || id === "MR-05" || id === "MR-06" ?
    { lookup: "model", sku: code } :
    { lookup: "model", own: code, channel, view: id === "BA-06" ? "diagnosis" : "price_adjustment" }),
  present: d => ({ subjects: [model], primary: d.report.findings }),
});
const modules = (...ids) => new Map(ids.map(id => [id, adapter(id)]));
const pair = modules("PS-01", "BA-06");
const replay = { id: "joint", prompt, question: "BA-06", version: "v1", source: "source-BA-06",
  additional: [{ question: "PS-01", source: "source-PS-01" }] };
const scope = { instance: "private", source_id: "s", project_id: "p", category_code: "REFRIGERATOR",
  snapshot: "release", fact_manifest_hash: "h" };
function receipt(id) {
  const product = { model, sku: "A", brand: "样牌" };
  const study = { question_id: id, scope: { ...scope }, version: "v1" };
  const detail = labels[id];
  const row = { ...study, product };
  const period = { first_week: "26W47", last_week: "26W50", expected_weeks: 4, reported_volume_weeks: 4,
    reported_revenue_weeks: 4, units: "20", revenue: "60000.00", average_cny: "3000.00", evidence_ids: ["t1", "t2"] };
  const target = {
    "BA-06": { ...study, identity: product, channels: [{ channel: "专业电商", own: { current: period } }] },
    "PS-01": { price_adjustment: { ...row, channel: "专业电商", baseline: period } },
    "MR-05": row,
    "MR-06": { ...study, position: { ...row, question_id: "MR-05" } },
    "CI-05": { purchase_decision: row },
  }[id];
  return { ...target, version: "v1", schema_version: "1.2", generation: "rules",
    analysis_id: "source-" + id, summary: "摘要", gaps: ["不得推断因果。"],
    report: { title: "模拟", focus: "建议核查。", context: "本期",
      findings: [{ label: "主判断", detail, confidence: "observed", evidence_refs: ["E1"] }] },
    follow_ups: ["一", "二", "三"].map(question => ({question, answer: detail, evidence_refs: ["E1"]})),
    provenance: { snapshot_id: "release", weekly_version: id === "CI-05" ? null : "w1",
      evidence: [{ evidence_id: "E1", source: "unit", field_path: "/report/findings/0/detail", excerpt: detail }] } };
}

test("serial replay checks the complete joint request without giving the runner any expected answers", async () => {
  for (const condition of ["full", "omitted", "read-error", "default", "retry", "incomplete"]) {
    let attempts = 0;
    const run = async (...input) => {
      assert.deepEqual(input, [prompt, signal]);
      return dispatch(prompt, signal, {
        modules: condition === "omitted" ? modules("BA-06") : pair,
        read: (_, args) => {
          if (args.view === "diagnosis") return receipt("BA-06");
          if (condition === "read-error") throw Error("missing report");
          if (condition === "retry" && !attempts++) throw Object.assign(Error(), { code: "EPIPE" });
          return receipt("PS-01");
        },
        pick: (_, payload) => {
          if (payload.study === "PS-01") {
            if (condition === "default") return "invalid";
            if (condition === "incomplete") throw Object.assign(Error(), { stage: "length" });
          }
          return "PICK 0 1 1";
        },
      });
    };
    const score = await measure(run, replay, signal);
    assert.equal(replayPassed(score), condition === "full", condition);
    assert.equal(score.status, ["omitted", "read-error"].includes(condition) ? "mismatch" : "matched", condition);
    assert.equal(score.selection, ["default", "incomplete"].includes(condition) ? "default" : "agent");
    assert.equal(score.retried, condition === "retry");
    assert.equal(score.presentationFailure, condition === "incomplete" ? "length" : undefined);
    assert.doesNotMatch(JSON.stringify(score), /source-|XY-618A|保额门槛/);
    if (condition === "full" || condition === "read-error") {
      for (const additional of [undefined, [], [{ question: "PS-01", source: "changed" }],
        [{ question: "PS-01", clarification: "请说明试价渠道" }], [{ question: "MR-05", source: "source-PS-01" }]]) {
        assert.equal((await measure(run, { ...replay, additional }, signal)).status, "mismatch");
      }
    }
  }
});

test("serial replay uses the numbered reply on the original candidate card and checks the whole joint answer", async () => {
  const alias = prompt.replace("样牌 XY-618A", "样牌 618");
  const choice = { number: 2, field: "own", label: "样牌 XY-618A", sku: "A" };
  const row = { ...replay, prompt: alias, selections: [choice] };
  const options = ["B", "A"].map(sku => ({
    sku, version: "v1", brand: "样牌", category_code: "REFRIGERATOR", model: "XY-618" + sku,
  }));
  let calls, attempts;
  const runner = retry => async (text, abort, resume) => {
    calls++;
    assert.equal(text, calls === 1 ? alias : prompt);
    assert.equal(!!resume, calls === 2);
    if (resume) {
      assert.equal(resume.version, "v1");
      assert.equal(resume.studyPicks[0].sku, "A");
    }
    return dispatch(text, abort, { modules: pair, read: (_, args) => {
      if (!resume) {
        if (retry && !attempts++) throw Object.assign(Error(), { code: "EPIPE" });
        return { status: "choose_model", field: "own", options };
      }
      assert.equal(args.version, "v1");
      return receipt(args.view === "diagnosis" ? "BA-06" : "PS-01");
    }, pick: () => "PICK 0 1 1" }, resume);
  };
  for (const retry of [false, true]) {
    calls = attempts = 0;
    const score = await measure(runner(retry), row, signal);
    assert.equal(score.status, "matched");
    assert.equal(calls, 2);
    assert.equal(score.retried, retry);
    assert.equal(replayPassed(score), !retry);
    assert.doesNotMatch(JSON.stringify(score), /source-|XY-618|样牌|专业电商/);
  }
  for (const change of [{ number: 1 }, { number: 0 }, { number: 3 }, { number: "2" },
    { sku: "B" }, { field: "competitor" }, { label: "样牌 XY-618B" }]) {
    calls = 0;
    const score = await measure(runner(false), { ...row, selections: [{ ...choice, ...change }] }, signal);
    assert.equal(score.status, "mismatch");
    assert.ok(calls <= 1);
  }
  for (const change of [{ version: "v2" }, { question: "CI-05" }, { source: undefined },
    { selections: [] }, { selections: [choice, choice, choice] }]) {
    calls = 0;
    assert.equal((await measure(runner(false), { ...row, ...change }, signal)).status, "mismatch");
    assert.ok(calls <= 1);
  }
  for (const change of [{ selections: [choice, choice] }, { source: "wrong" }, { additional: undefined }]) {
    calls = 0;
    assert.equal((await measure(runner(false), { ...row, ...change }, signal)).status, "mismatch");
    assert.equal(calls, 2);
  }
  calls = 0;
  assert.equal((await measure(runner(false), { ...row, selections: undefined }, signal)).status, "clarify");
  assert.equal(calls, 1);
  const stopped = AbortSignal.abort();
  await assert.rejects(measure(runner(false), row, stopped), { name: "AbortError" });
  assert.equal(calls, 1);
});

test("a second selection must resolve the other side without dropping the first one", async () => {
  const row = { id: "pair", question: "PI-02", version: "v1", source: "same-pair",
    prompt: "甲牌512 对照 乙牌526 怎么迭代？先比较卖点。",
    selections: [{ field: "own", number: 2, label: "甲牌 AB-512B", sku: "B" },
      { field: "competitor", number: 1, label: "乙牌 XY-526X", sku: "X" }] };
  for (const fault of ["none", "role", "omitted", "moved", "identity", "subject", "aborted"]) {
    const controller = new AbortController(), received = [];
    const run = async (text, abort, resume) => {
      received.push(text);
      const binding = { id: "trial", via: resume ? "selection" : "rule",
        models: resume?.models ?? ["甲牌512", "乙牌526"], studyPicks: resume?.studyPicks ?? [] };
      const base = { question: "PI-02", actionSource: "agent", report: "比较依据。", action: "核实。",
        text: "比较依据。\n\n核实。", version: "v1", binding, followUps: [], models: [] };
      if (!resume) return { ...base, field: "own", requested: "甲牌512", source: ["A", "B"],
        models: ["甲牌 AB-512A", "甲牌 AB-512B"] };
      if (received.length === 2) {
        if (fault === "aborted") controller.abort();
        if (fault === "identity") binding.id = "other";
        return { ...base, field: fault === "role" ? "own" : "competitor", requested: "乙牌526",
          models: ["乙牌 XY-526X", "乙牌 XY-526Y"], source: fault === "moved" ? ["Y", "X"] : ["X", "Y"] };
      }
      assert.deepEqual(resume.studyPicks.map(s => s.sku), ["B", "X"]);
      return { ...base, subjects: [fault === "subject" ? "AB-512A" : "AB-512B", "XY-526X"], source: "same-pair" };
    };
    const input = fault === "omitted" ? { ...row, selections: row.selections.slice(0, 1) } : row;
    const result = measure(run, input, controller.signal);
    if (fault === "aborted") await assert.rejects(result, { name: "AbortError" });
    else assert.equal(replayPassed(await result), fault === "none", fault);
    const prompts = [row.prompt, "甲牌 AB-512B 对照 乙牌526 怎么迭代？先比较卖点。"];
    if (fault === "none" || fault === "subject") prompts.push("甲牌 AB-512B 对照 乙牌 XY-526X 怎么迭代？先比较卖点。");
    assert.deepEqual(received, prompts, fault);
  }
});

test("a single question only reads its own view; a diagnosis and price trial share one edition and keep each source", async () => {
  const trace = [];
  const ops = { modules: pair,
    read: async (_, args) => {
      trace.push([args.view, args.version, args.own]);
      return receipt(args.view === "diagnosis" ? "BA-06" : "PS-01");
    }, pick: (_, payload) => {
      trace.push(payload.study);
      assert.equal(payload.prompt, prompt);
      return "PICK 0 1 2";
    } };
  const result = await dispatch(prompt, signal, ops);
  assert.deepEqual(trace, [["diagnosis", undefined, model], "BA-06", ["price_adjustment", "v1", model], "PS-01"]);
  assert.deepEqual(result.binding.studies.map(r => r.source), ["source-BA-06", "source-PS-01"]);
  assert.equal(result.question, "BA-06");
  assert.equal(result.followUps[0].answer, labels["BA-06"]);
  assert.match(result.report, /先核市场收缩。[\s\S]*仅为保额门槛。/);
  assert.equal(result.report.match(/不得推断因果。/gu).length, 2);
  assert.doesNotThrow(() => managerCard(result));
  trace.length = 0;
  await dispatch("样牌 XY-618A 专业电商若降5%要多卖多少？", signal,
    { ...ops, modules: modules("PS-01"), pick: () => "PICK 0 1 1" });
  assert.deepEqual(trace, [["price_adjustment", undefined, model]]);
});

function withPurchaseAndTrial(...others) {
  const bundle = modules("CI-05", "PS-01", ...others);
  bundle.get("CI-05").args = ctx => {
    if (ctx.channel || ctx.channels.length || ctx.dates.length || ctx.dimension || /[%％元]/u.test(ctx.prompt))
      throw new Clarify("购买决策无法按此范围筛选");
    return { sku: ctx.models[0], lookup: "model" };
  };
  bundle.get("PS-01").args = ctx => {
    if (!ctx.channel) throw new Clarify("请说明试价渠道");
    return { own: ctx.models[0], channel: ctx.channel, lookup: "model", view: "price_adjustment" };
  };
  return bundle;
}

test("only an expected pre-read clarification can replace a receipt, in the original order", async () => {
  const query = "样牌 XY-618A 的市场位置变了吗？消费者可能因为什么把它列入备选？降 5% 需要多卖多少才保住销额？";
  const additional = [{ question: "CI-05", source: "source-CI-05" },
    { question: "PS-01", clarification: "请说明试价渠道" }];
  const row = { ...replay, prompt: query, question: "MR-05", source: "source-MR-05", additional };
  let reads = 0;
  const answer = await dispatch(query, signal, { modules: withPurchaseAndTrial("MR-05"),
    read: () => receipt(["MR-05", "CI-05"][reads++]), pick: () => "PICK 0 1 1" });
  assert.equal(reads, 2);
  assert.match(answer.report, /试价渠道/);
  assert.ok(replayPassed(await measure(() => answer, row, signal)));
  const wrongVersion = structuredClone(answer);
  wrongVersion.binding.studies[1].version = "v2";
  assert.equal((await measure(() => wrongVersion, row, signal)).status, "mismatch");
  for (const parts of [additional.slice(0, 1), [...additional].reverse(),
    [additional[0], replay.additional[0]], [additional[0], { ...additional[1], clarification: "请确认机型" }],
    [additional[0], { ...additional[1], source: "invented" }]]) {
    assert.equal((await measure(() => answer, { ...row, additional: parts }, signal)).status, "mismatch");
  }
});

function positionAndPurchase() {
  const bundle = modules("CI-05", "MR-05");
  bundle.get("CI-05").match = ({ prompt }) => /为什么选它|为什么买|购买理由/.test(prompt) ? 2 : 0;
  bundle.get("MR-05").match = ({ prompt }) => /销量份额|排第几|市场排名|市场地位/.test(prompt) ? 2 : 0;
  return bundle;
}

test("two separately recognized questions retain their order, original text and graph edition", async () => {
  const bundle = positionAndPurchase();
  for (const [position, purchase] of [["销量份额上升了吗", "消费者为什么买"],
    ["销量份额下降了吗", "消费者为什么买"], ["销量份额涨了吗", "消费者为什么买"],
    ["排第几", "用户为什么选它"], ["市场排名有变化吗", "购买理由是什么"]]) {
    for (const first of ["MR-05", "CI-05"]) {
      const questions = first === "MR-05" ? [position, purchase] : [purchase, position];
      const text = "样牌 XY-618A " + questions.join("？") + "?";
      const order = first === "MR-05" ? ["MR-05", "CI-05"] : ["CI-05", "MR-05"];
      const calls = [];
      const report = await dispatch(text, signal, { modules: bundle,
        read: (tool, args) => {
          calls.push([args.sku, args.version]);
          return receipt(order[calls.length - 1]);
        }, pick: (_, payload) => {
          assert.equal(payload.prompt, text);
          return "PICK 0 1 1";
        } });
      assert.deepEqual(calls, [[model, undefined], [model, "v1"]]);
      assert.deepEqual(report.binding.studies.map(row => row.question), order);
    }
  }
});

test("an observation, ambiguous sentence or excluded objective is not an extra question", async () => {
  const bundle = positionAndPurchase();
  for (const tail of ["销量份额上升了。消费者为什么买？", "为什么选它，和销量份额有关吗？",
    "销量份额上升了吗？不要问为什么选它。", "先不看市场地位如何？用户为什么选它？",
    "如果销量份额上升呢？用户为什么选它？", "市场地位和销量份额有变化吗？为什么选它和销量份额有关？",
    "别查销量份额上升了吗？用户为什么选它？", "销量份额上升了吗？为什么选它？降5%保销额呢？",
    "先不谈排第几。用户为什么买？", "排第几？不必看购买理由。", "目标销量份额如何？为什么选它？",
    "价格降了，销量份额涨了吗？为什么买？", "销量份额涨了5%？为什么买？", "降了5%排第几？为什么买？"]) {
    await assert.rejects(plan("样牌 XY-618A " + tail, undefined, undefined, bundle), Clarify, tail);
  }
  const unclear = positionAndPurchase();
  unclear.get("CI-05").match = () => 2;
  await assert.rejects(plan("样牌 XY-618A 销量份额上升了吗？为什么选它？", undefined, undefined, unclear), Clarify);
});

test("weak sales and a proposed price cut use the installed diagnosis and trial in order", async () => {
  for (const own of ["样牌618", "XY-618A"]) {
    for (const channel of ["专业电商", "平台电商", ""]) {
      for (const [question, rate] of [
        ["卖得少，降价能解决吗？", undefined], ["卖得差，降价能解决问题吗？", undefined],
        ["掉量了，降5%能解决吗？", "5"], ["销量为什么掉了？如果降价3.5%有用吗？", "3.5"],
        ["销量下降了，降价２％能改善吗？", "2"], ["销量为何下滑？降3%有用吗？", "3"],
      ]) {
        const text = own + channel + question;
        const task = await plan(text, () => assert.fail(text));
        assert.deepEqual(task.study?.sequence, ["BA-06", "PS-01"], text);
        assert.deepEqual(task.args, { own, view: "diagnosis", lookup: "model", ...(channel && { channel }) });
        const [supplement] = task.additional;
        if (!channel) {
          assert.equal(supplement.task, undefined);
          assert.match(supplement.missing, /试价渠道/);
        } else {
          assert.equal(supplement.task?.prompt, text);
          assert.deepEqual(supplement.task.args, { view: "price_adjustment", own, lookup: "model", channel,
            ...(rate && { price_step_pct: rate }) });
        }
      }
    }
  }
});

test("a numbered reply keeps the price condition while a new scope cannot authorize a trial", async () => {
  const text = "样牌618专业电商卖得少，降价3%能解决吗？";
  const options = ["XY-618B", model].map((name, i) => ({ model: name, sku: i ? "A" : "B",
    version: "v1", brand: "样牌", category_code: "REFRIGERATOR" }));
  const picker = await dispatch(text, signal, {
    read: () => ({ status: "choose_model", field: "own", options }) });
  const full = text.replace("样牌618", picker.models[1]);
  const resume = continueWith(picker, picker.models[1]);
  const task = await plan(full, undefined, resume);
  assert.equal(task.args.version, "v1");
  assert.deepEqual(task.study.sequence, ["BA-06", "PS-01"]);
  assert.equal(task.additional[0].task.args.own, model);
  assert.equal(task.additional[0].task.args.price_step_pct, "3");
  const changed = await plan(full.replace("3%", "6%"), undefined, resume);
  assert.equal(changed.additional[0].task, undefined);
  assert.match(changed.additional[0].missing, /条件/);
});

test("a restricted weak-sales trial never falls back to an unfiltered performance report", async () => {
  for (const own of ["样牌618", model]) {
    for (const filter of ["只看促销", "不看促销", "只看发券", "不算同门", "排除对手", "竞品降价", "上次降价5%后"]) {
      for (const phrase of ["卖得少，降价能解决吗？", "销量下滑，降5%有用吗？", "销量为什么掉了，降价能解决吗？"]) {
        const text = own + "专业电商" + filter + "，" + phrase;
        let calls = 0;
        const unexpected = () => { calls++; throw Error("unexpected operation"); };
        await assert.rejects(dispatch(text, signal, { read: unexpected, classify: unexpected, pick: unexpected }),
          Clarify, text);
        assert.equal(calls, 0, text);
      }
    }
  }
  const past = await plan("样牌618专业电商降价后销量怎么样？");
  assert.equal(past.question, "BA-05");
});

test("no new trial for a prior change, a refusal, a rival or an unsupported subset", async () => {
  for (const phrase of ["销量下降了，已经降价5%有效吗？", "掉量了，不要降价", "没有掉量，降价能解决吗？",
    "竞品降价对我们有冲击吗？", "掉量了，发券能解决吗？", "卖得少，竞品降价能解决吗？",
    "卖得少，降价后有用吗？", "卖得少，先别降价", "卖得少，降价能解决库存问题吗？"]) {
    const text = "样牌618专业电商" + phrase;
    const task = await plan(text, () => { throw new Clarify("未命中"); }).catch(e => {
      assert.ok(e instanceof Clarify);
    });
    assert.ok(!task?.additional, text);
  }
  for (const filter of ["城南店", "华东", "高端档", "上周", "和平台电商", "仓库", "3000元以内"]) {
    const text = "样牌618专业电商" + filter + "卖得少，降5%能解决吗？";
    await assert.rejects(plan(text), Clarify, text);
  }
  assert.equal((await plan("样牌618专业电商近四周少卖多少台？")).question, "BA-05");
  assert.equal((await plan("样牌618专业电商降5%要多卖多少台保额？")).question, "PS-01");
});

test("a numbered reply keeps both questions and never drops a purchase restriction", async () => {
  const text = "样牌618销量份额上升了吗？用户为什么选它？";
  const bundle = positionAndPurchase();
  const options = ["XY-618B", model].map((name, i) => ({ model: name, sku: i ? "A" : "B",
    version: "v1", brand: "样牌", category_code: "REFRIGERATOR" }));
  const picker = await dispatch(text, signal, { modules: bundle,
    read: () => ({ status: "choose_model", field: "sku", options }) });
  const resume = continueWith(picker, picker.models[1]);
  const full = text.replace("样牌618", picker.models[1]);
  const task = await plan(full, undefined, resume, bundle);
  assert.deepEqual(task.study.sequence, ["MR-05", "CI-05"]);
  assert.equal(task.additional[0].task.study.ctx.prompt, full);
  assert.equal(task.additional[0].task.args.sku, model);
  assert.equal(task.args.version, "v1");
  bundle.get("CI-05").args = withPurchaseAndTrial().get("CI-05").args;
  await assert.rejects(plan("样牌 XY-618A 专业电商用户为什么选它？销量份额上升了吗？",
    undefined, undefined, bundle), error => error instanceof Clarify && error.question === "CI-05");
});

test("a separate sales break-even question does not price-filter the purchase study", async () => {
  const query = "样牌 XY-618A 的市场位置变了吗？消费者可能因为什么把它列入备选？降 5% 需要多卖多少才保住销额？";
  const modules = withPurchaseAndTrial("MR-05");
  const scheduled = await plan(query, undefined, undefined, modules);
  assert.equal(scheduled.question, "MR-05");
  assert.equal(scheduled.additional[0].task?.question, "CI-05");
  assert.match(scheduled.additional[1].missing, /试价渠道/);
  for (const [purchase, trial] of [
    ["样牌 XY-618A 的购买理由是什么？", "专业电商降 5% 需要多卖多少才保住销额？"],
    ["样牌 XY-618A 顾客为什么会把它列入备选？", "若在专业电商下调 3.5%，要多卖多少台才能保住销售额？"],
    ["顾客为什么会选择它？", "样牌 XY-618A 专业电商试降 5%，需要多卖多少台才保住销额？"],
  ]) {
    for (const text of [purchase + trial, trial + purchase]) {
      const order = text.startsWith(purchase) ? ["CI-05", "PS-01"] : ["PS-01", "CI-05"];
      let count = 0;
      const response = await dispatch(text, signal, { modules: withPurchaseAndTrial(),
        read: (_, args) => {
          const id = order[count++];
          if (id === "CI-05") assert.deepEqual(Object.keys(args).sort().filter(s => s !== "version"), ["lookup", "sku"]);
          else assert.equal(args.channel, "专业电商");
          return receipt(id);
        }, pick: (_, payload) => {
          assert.equal(payload.prompt, text);
          return "PICK 0 1 1";
        } });
      assert.deepEqual(response.binding.studies.map(r => r.question), order);
    }
  }
});

test("a separate four-week trial keeps the position window outside static purchase evidence", async () => {
  const bundle = withPurchaseAndTrial("MR-05");
  const ids = ["MR-05", "CI-05", "PS-01"];
  bundle.set("MR-05", (await import("./studies/MR-05.mjs")).default);
  bundle.set("CI-05", (await import("./studies/CI-05.mjs")).default);
  for (const scope of ["最近四周专业电商", "近4周在专业电商", "专业电商过去四周", "最近四周，专业电商"]) {
    const clauses = ["市场位置变了吗", "消费者可能因为什么把它列入备选", scope + "降5%需要多卖多少才保住销额"];
    for (const order of ["012", "021", "102", "120", "201", "210"]) {
      const text = "冰箱样牌618" + [...order].map(i => clauses[i]).join("？") + "？";
      const task = await plan(text, undefined, undefined, bundle);
      const tasks = [task, ...task.additional.map(item => item.task)];
      assert.deepEqual(tasks.map(t => t?.question), [...order].map(i => ids[i]), text);
      assert.ok(tasks.every(t => t.prompt === text && t.models[0] === "样牌618"));
      const [position, purchase, trial] = ids.map(id => tasks.find(t => t.question === id));
      assert.equal(position.args.weeks, 4);
      assert.equal(position.args.channel, "专业电商");
      assert.equal(trial.args.channel, "专业电商");
      assert.equal(trial.study.ctx.prompt, text);
      assert.equal(purchase.study.ctx.originalPrompt, text);
      assert.deepEqual(purchase.study.ctx.dates, []);
      assert.deepEqual(purchase.study.ctx.channels, []);
      assert.doesNotMatch(purchase.study.ctx.prompt, /周|%|电商/);
    }
  }
});

test("explicit purchase filters and unsupported windows are never discarded with a trial", async () => {
  const bundle = withPurchaseAndTrial();
  const purchase = "样牌618购买理由是什么？";
  const trial = "近四周专业电商降5%需要多卖多少才保住销额？";
  for (const prefix of ["近四周", "上周", "近两周", "专业电商", "平台电商", "机身宽不超过60厘米"]) {
    await assert.rejects(plan(prefix + purchase + trial, undefined, undefined, bundle), Clarify, prefix);
  }
  for (const prefix of ["最近三周", "上周", "过去八周", "26W48", "近四周近四周", "昨天", "按原价3000元"])
    await assert.rejects(plan(purchase + trial.replace("近四周", prefix), undefined, undefined, bundle), Clarify, prefix);
  await assert.rejects(plan(purchase.replace("？", "，") + trial, undefined, undefined, bundle), Clarify);
});

test("the same purchase and trial survive substitution of a long complete model", async () => {
  const modules = withPurchaseAndTrial();
  const text = "消费者为什么把样牌618列入备选？专业电商降5%要多卖多少才保住销额？";
  const models = ["XY-618COMPLETE01", "XY-618COMPLETE02"];
  const options = models.map((model, i) => ({ model, sku: "item" + i, brand: "样牌",
    version: "v1", category_code: "REFRIGERATOR" }));
  const first = await dispatch(text, signal, { modules,
    read: () => ({ status: "choose_model", field: "sku", options }) });
  const nextText = text.replace("样牌618", first.models[1]);
  const next = await plan(nextText, undefined, continueWith(first, first.models[1]), modules);
  assert.equal(next.prompt, nextText);
  assert.equal(next.study.ctx.originalPrompt, nextText);
  assert.ok(next.study.ctx.prompt.includes(first.models[1]));
  assert.ok(!next.study.ctx.prompt.includes("降5%"));
  assert.equal(next.args.sku, models[1]);
  assert.equal(next.additional[0].task.args.own, models[1]);
  assert.equal(next.additional[0].task.study.ctx.prompt, nextText);
});

test("a changed trial after selection suppresses only the affected study before any trial read", async () => {
  const bundle = modules("BA-06", "PS-01");
  const trial = bundle.get("PS-01"), original = trial.args;
  trial.args = ctx => ({ ...original(ctx), price_step_pct: ctx.models[0] === model ? 8 : 5 });
  const options = [model, "XY-618B"].map((name, i) => ({ model: name, sku: i ? "B" : "A",
    version: "v1", brand: "样牌", category_code: "REFRIGERATOR" }));
  const picker = await dispatch(prompt.replace("样牌 XY-618A", "样牌618"), signal, { modules: bundle,
    read: () => ({ status: "choose_model", field: "own", options }) });
  const resume = continueWith(picker, picker.models[0]);
  const reads = [];
  const answer = await dispatch(prompt, signal, { modules: bundle,
    read: (_, args) => {
      reads.push(args.view);
      return receipt(args.view === "diagnosis" ? "BA-06" : "PS-01");
    }, pick: () => "PICK 0 1 1" }, resume);
  assert.deepEqual(reads, ["diagnosis"]);
  assert.deepEqual(answer.binding.studies.map(part => part.question), ["BA-06"]);
  assert.match(answer.report, /选款.*条件/);
  assert.ok(!answer.report.includes(labels["PS-01"]));
  assert.equal(replayPassed(await measure(() => answer, replay, signal)), false);
});

test("a previously unavailable supplement must belong to this picker and still pass its own checks", async () => {
  const bundle = modules("BA-06", "PS-01");
  const trial = bundle.get("PS-01"), original = trial.args;
  trial.args = ctx => {
    if (ctx.models[0] !== model) throw new Clarify("请补充完整型号。");
    return { ...original(ctx), price_step_pct: 5 };
  };
  const options = [model, "XY-618B"].map((name, i) => ({ model: name, sku: i ? "B" : "A",
    version: "v1", brand: "样牌", category_code: "REFRIGERATOR" }));
  const select = async () => {
    const picker = await dispatch(prompt.replace("样牌 XY-618A", "样牌618"), signal, { modules: bundle,
      read: () => ({ status: "choose_model", field: "own", options }) });
    return continueWith(picker, picker.models[0]);
  };
  const resume = await select();
  const next = await plan(prompt, undefined, resume, bundle);
  assert.equal(next.additional[0].task.args.price_step_pct, 5);
  for (const bad of [null, "", resume.studyScopes[0], (await select()).studyScopes[1]]) {
    const result = await plan(prompt, undefined, { ...resume, studyScopes: [resume.studyScopes[0], bad] }, bundle);
    assert.equal(result.additional[0].task, undefined);
    assert.match(result.additional[0].missing, /选款.*条件/);
  }
  trial.args = ctx => ({ ...original(ctx), channel: "平台电商" });
  const rejected = await plan(prompt, undefined, resume, bundle);
  assert.match(rejected.additional[0].missing, /渠道/);
});

test("a price trial never erases shared, ambiguous or consumer-specific constraints", async () => {
  for (const condition of ["专业电商", "上周", "宽最多70厘米", "3000元以下", "降价5%后"]) {
    const text = "样牌 XY-618A " + condition + "的购买理由是什么？专业电商降5%要多卖多少才能保住销额？";
    await assert.rejects(plan(text, undefined, undefined, withPurchaseAndTrial()), Clarify, text);
  }
  for (const tail of ["，降 5% 需要多卖多少才能保住销额？", "？按 3000 元降5%要多卖多少才能保住销额？",
    "？专业电商降 5% 后，购买真实增加了吗，能保住销额吗？"]) {
    await assert.rejects(plan("样牌 XY-618A 购买理由是什么" + tail, undefined, undefined, withPurchaseAndTrial()), Clarify);
  }
});

test("three separate goals preserve the static evidence boundary and each independent result", async () => {
  const order = [];
  const ids = ["MR-05", "CI-05", "MR-06"];
  const reply = await dispatch("样牌 XY-618A 市场位置变了吗？顾客因为什么列入备选？达到参考份额还有多少可争取空间？",
    signal, { modules: modules(...[...ids].reverse()), pick: () => "PICK 0 1 1",
      read: (_, args) => {
        assert.equal(args.version, order.length ? "v1" : undefined);
        const id = ids[order.length];
        order.push(id);
        return receipt(id);
      } });
  assert.deepEqual(reply.binding.studies.map(s => s.question), ids);
  assert.doesNotThrow(() => managerCard(reply));
});

test("never join a second SKU, scope, channel, snapshot or week; preserve the independent answer on failure", async () => {
  for (const change of [
    d => d.price_adjustment.product.sku = "different",
    d => d.price_adjustment.scope.project_id = "other",
    d => d.price_adjustment.channel = "平台电商",
    d => d.price_adjustment.baseline.first_week = "26W48",
    d => d.price_adjustment.baseline = null,
    d => d.price_adjustment.baseline.expected_weeks = 2,
    d => d.price_adjustment.baseline.reported_volume_weeks = 1,
    d => d.price_adjustment.baseline.reported_revenue_weeks = 2,
    d => d.price_adjustment.baseline.units = "0",
    d => d.price_adjustment.baseline.revenue = null,
    d => delete d.price_adjustment.baseline.average_cny,
    d => d.price_adjustment.baseline.evidence_ids = ["t1", "t1"],
    d => d.price_adjustment.baseline.evidence_ids = ["t1", "t3"],
    d => d.provenance.weekly_version = "w2",
    d => d.version = "v2",
    d => d.price_adjustment.product.brand = "错牌",
    d => d.status = "choose_model",
    () => { throw Error("connection failed"); },
  ]) {
    let calls = 0;
    const answer = await dispatch(prompt, signal, {modules: pair, read: (_, args) => {
      if (args.view === "diagnosis") return receipt("BA-06");
      const second = receipt("PS-01");
      change(second);
      return second;
    }, pick: () => { calls++; return "PICK 0 1 2"; }});
    assert.equal(calls, 1);
    assert.deepEqual(answer.binding.studies.map(r => r.question), ["BA-06"]);
    assert.ok(answer.report.includes(labels["BA-06"]));
    assert.ok(!answer.report.includes(labels["PS-01"]));
    assert.match(answer.report, /单独复查/);
  }
});

test("only the channel is restricted, with identical sources in different order", async () => {
  for (const order of ["只看专业电商销量下降，先查市场还是自己？降5%要多卖多少台才能保住销额？",
    "只看 专业电商，降5%要多卖多少台才能保住销额？销量下降先查市场还是自己？"]) {
    const result = await dispatch("样牌 XY-618A " + order, signal, { modules: pair, read: (_, args) => {
      if (args.view === "diagnosis") return receipt("BA-06");
      const extra = receipt("PS-01");
      extra.price_adjustment.baseline.evidence_ids.reverse();
      return extra;
    }, pick: () => "PICK 0 1 1" });
    assert.equal(result.binding.studies.length, 2);
    assert.equal(result.question, order.indexOf("降5%") < order.indexOf("销量") ? "PS-01" : "BA-06");
  }
});

test("the secondary study is withdrawn as a whole if its limitations cannot fit", async () => {
  const reply = await dispatch(prompt, signal, { modules: pair, read: (_, args) => {
    if (args.view === "diagnosis") return receipt("BA-06");
    const extra = receipt("PS-01");
    extra.gaps = ["不可省略的限制。".repeat(700)];
    return extra;
  }, pick: () => "PICK 0 1 1" });
  assert.match(reply.report, /请单独查看/);
  assert.ok(!reply.report.includes(labels["PS-01"]));
  assert.equal(reply.binding.studies.length, 1);
  assert.doesNotThrow(() => managerCard(reply));
  assert.equal((await measure(() => reply, replay, signal)).status, "mismatch");
});

test("only intentional combinations are scheduled and a missing constraint never triggers a guessed read", async () => {
  for (const bad of [prompt.replace("降5%", "不问降5%"), prompt.replace("降5%", "已经降了5%"),
    prompt.replace("销量下降", "只看销量下降"), prompt.replace("降5%", "不做降5%"),
    prompt.replace("样牌 XY-618A", "XY-618A 和 ET-517X"), prompt.replace("专业电商", "专业电商和平台电商"),
    "样牌 XY-618A 降价前为什么下滑？"]) {
    await assert.rejects(plan(bad, undefined, undefined, pair), Clarify);
  }
  const withMissing = modules("BA-06", "PS-01");
  withMissing.get("PS-01").args = () => { throw new Clarify("请说明试价依据。"); };
  let reads = 0;
  const result = await dispatch(prompt, signal, { modules: withMissing, read: () => {
    reads++; return receipt("BA-06");
  }, pick: () => "PICK 0 1 2" });
  assert.equal(reads, 1);
  assert.match(result.report, /请说明试价依据/);
});

test("first selection defers the next tool until the original request is resolved; cancellation stops the sequence", async () => {
  const choices = [model, "XY-618B"].map((name, i) => ({
    sku: i ? "B" : "A", version: "v1", brand: "样牌", category_code: "REFRIGERATOR", model: name,
  }));
  let reads = 0;
  const first = await dispatch(prompt.replace("样牌 XY-618A", "样牌618"), signal, {
    modules: pair, read: () => { reads++; return { status: "choose_model", field: "own", options: choices }; },
  });
  assert.equal(reads, 1);
  const resume = continueWith(first, first.models[0]);
  // An updated adapter set must not silently drop a secondary question.
  await assert.rejects(plan(prompt, undefined, resume, modules("BA-06")), Clarify);
  await assert.rejects(plan(prompt, undefined, resume, modules("BA-06", "MR-05")), Clarify);
  const result = await dispatch(prompt, signal, { modules: pair, read: (_, args) => {
    assert.equal(args.version, "v1");
    return receipt(args.view === "diagnosis" ? "BA-06" : "PS-01");
  }, pick: () => "PICK 0 1 1" }, resume);
  assert.equal(result.binding.id, first.binding.id);
  assert.equal(result.binding.studies.length, 2);
  let rejectedReads = 0, rejectedPicks = 0;
  await assert.rejects(dispatch(prompt, signal, { modules: pair, read: (_, args) => {
    rejectedReads++;
    const data = receipt(args.view === "diagnosis" ? "BA-06" : "PS-01");
    // Same visible label, same edition, different inventory key.
    (data.identity ?? data.price_adjustment.product).sku = "not-the-selected-sku";
    return data;
  }, pick: () => { rejectedPicks++; return "PICK 0 1 1"; } }, resume), /inconsistent/);
  assert.equal(rejectedReads, 1);
  assert.equal(rejectedPicks, 0);
  const controller = new AbortController();
  await assert.rejects(dispatch(prompt, controller.signal, { modules: pair, read: (_, args) => {
    if (args.view === "diagnosis") return receipt("BA-06");
    controller.abort();
    return receipt("PS-01");
  }, pick: () => "PICK 0 1 1" }), { name: "AbortError" });
});
