import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdtempSync, rmSync } from "node:fs";
import { request } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { dispatch } from "../manager-answer/dispatch.mjs";
import { captureReceipt, resolveFollow } from "../manager-answer/follow-binding.mjs";
import { managerCard } from "./card.mjs";
import { createHandler } from "./index.mjs";
import { askWorker, bindCard, followWorker } from "./transport.mjs";
import { createWorker } from "./worker.mjs";

const prompt = "AB-459XYZ 和 XY-620B 怎么选？";
const signal = new AbortController().signal;
const scope = { session: "a".repeat(64), origin: "om_original" };
const card = "om_card";
const selected = { number: 1, question: "复查范围？" };

// Use the real dispatch and receipt binding. Only the SDK response, model's
// choice and Feishu send are simulated. The worker runs on a private socket.
function receipt() {
  const section = { label: "选择", body: "核实空间。", evidence_refs: ["/comparison"] };
  const category = { category_code: "REFRIGERATOR" };
  return { question_id: "CR-06", ...category, scope: category, method_version: "1.3", compact: true,
    headline: "机型对照", subjects: ["AB-459XYZ", "XY-620B"], focus: "selection", version: "v1",
    analysis_id: "brief", source_analysis_id: "private-study", manager_report: "机型对照\n\n选择　核实空间。",
    sections: [section], options: [], next_checks: ["建议核对开门空间。"],
    record: { scope: category, analysis_id: "private-study", version: "v1", comparison: { name: "private-row" } },
    evidence_paths: { "/comparison": "/record/comparison" },
    follow_ups: [{ question: "怎么查？", answer: "原答甲。", evidence_refs: ["/comparison"] },
      { question: selected.question, answer: "原答乙。", evidence_refs: ["/comparison"] }] };
}

async function start(t, options = {}) {
  const dir = mkdtempSync(join(tmpdir(), "cf-follow-"));
  const socket = join(dir, "w.sock");
  const counts = { reads: 0, picks: 0, resolves: 0 };
  const execute = async (text, abort, resume) => {
    const result = await dispatch(text, abort, {
      modules: options.modules,
      read: (tool, args) => {
        counts.reads++;
        return captureReceipt(tool, args, (options.receipt ?? receipt)(tool, args));
      },
      pick: (_, payload) => { counts.picks++; return options.pick?.(payload) ?? "PICK 0 1 2"; },
    }, resume);
    return options.transform ? options.transform(result) : result;
  };
  execute.follow = (evidence, choice, abort) => {
    counts.resolves++;
    return resolveFollow(evidence, choice, abort);
  };
  const server = createWorker(execute, options);
  t.after(async () => {
    server.close();
    await once(server, "close");
    rmSync(dir, { recursive: true, force: true });
  });
  server.listen(socket);
  await once(server, "listening");
  const ask = (key = scope) => askWorker(socket, prompt, signal, undefined, key);
  const bind = (result, key = scope, message = card) => bindCard(socket, key, message, managerCard(result), signal);
  const follow = (key = scope, message = card, choice = selected) => followWorker(socket, key, message, choice, signal);
  return { ask, bind, follow, socket, counts };
}

function post(socketPath, path, body) {
  return new Promise((resolve, reject) => {
    const req = request({ socketPath, path, method: "POST" }, response => {
      response.resume();
      resolve(response.statusCode);
    });
    req.on("error", reject);
    req.end(JSON.stringify(body));
  });
}

test("only the delivered original card can fetch the selected answer. No evidence or other answers leave the worker", async t => {
  const { ask, bind, follow, counts, socket } = await start(t);
  const first = await ask();
  assert.deepEqual(first.followUps, [{ question: selected.question }, { question: "怎么查？" }]);
  assert.doesNotMatch(JSON.stringify(first), /原答|private-|digest|analysis_id|with_evidence/);
  assert.match((await follow()).clarification, /原分析不可用/);
  assert.equal((await bind(first)).bound, true);
  assert.equal((await bind(first, scope, "om_other")).bound, false);
  for (const [key, message] of [[{ ...scope, session: "b".repeat(64) }, card],
    [{ ...scope, origin: "om_other" }, card], [scope, "om_other"]]) {
    assert.match((await follow(key, message)).clarification, /原分析不可用/);
  }
  assert.equal(counts.resolves, 0);
  for (const patch of [{ evidence: {} }, { tool: "get_market_map" }, { answer: "改写" },
    { args: { ai: true } }, { analysis_id: "brief" }, { prompt }, { number: 0 }, { number: 4 }])
    assert.equal(await post(socket, "/follow", { scope, card, ...selected, ...patch }), 400);
  assert.equal(counts.resolves, 0);
  assert.match((await follow(scope, card, { ...selected, number: 2 })).clarification, /原分析不可用/);
  assert.deepEqual(await follow(scope, card, { ...selected, answer: "替换" }),
    { question: selected.question, answer: "原答乙。" });
  assert.deepEqual(await follow(scope, card, { number: 2, question: "怎么查？" }),
    { question: "怎么查？", answer: "原答甲。" });
  assert.equal(counts.reads, 1);
  assert.equal(counts.picks, 1);
});

test("the first acknowledgement is final and two members cannot claim one delivery", async t => {
  const { ask, bind, follow, socket } = await start(t);
  assert.deepEqual((await askWorker(socket, prompt, signal)).followUps, []);
  const first = await ask();
  const swapped = structuredClone(first);
  swapped.followUps.reverse();
  assert.equal((await bind(swapped)).bound, false);
  assert.equal((await bind(first)).bound, false);
  assert.match((await follow()).clarification, /原分析不可用/);
  const other = { ...scope, session: "b".repeat(64) };
  const latest = { ...scope, origin: "om_new" };
  assert.equal((await bind(await ask(latest), latest)).bound, true);
  assert.equal((await bind(await ask(other), other)).bound, false);
  assert.match((await follow(other)).clarification, /原分析不可用/);
  assert.equal((await follow(latest)).answer, "原答乙。");
});

test("new primary, capacity eviction, expiry and worker restart cannot fall back to a cached response", async t => {
  let time = 0;
  const { ask, bind, follow, counts } = await start(t, { now: () => time, limit: 2 });
  const latest = { ...scope, origin: "om_new" };
  const other = { ...scope, session: "b".repeat(64) };
  const last = { ...scope, session: "c".repeat(64) };
  await bind(await ask());
  const next = await ask(latest);
  assert.match((await follow()).clarification, /原分析不可用/);
  assert.equal((await bind(next, latest, "om_newcard")).bound, true);
  await bind(await ask(other), other, "om_second");
  await bind(await ask(last), last, "om_last");
  assert.match((await follow(latest, "om_newcard")).clarification, /原分析不可用/);
  time = 15 * 60_000 - 1;
  assert.equal((await follow(other, "om_second")).answer, "原答乙。");
  time++;
  assert.match((await follow(other, "om_second")).clarification, /原分析不可用/);
  assert.equal(counts.reads, 4);
  const restarted = await start(t);
  assert.match((await restarted.follow(last, "om_last")).clarification, /原分析不可用/);
  assert.equal(restarted.counts.reads, 0);
});

test("copied or rewritten worker answers preserve the independently verified primary only", async t => {
  for (const transform of [structuredClone, result => {
    result.followUps[0].answer = "改写";
    return result;
  }, result => {
    result.binding.followOrder.reverse();
    return result;
  }]) {
    const { ask, bind, follow } = await start(t, { transform });
    const result = await ask();
    assert.equal(result.report, receipt().manager_report);
    assert.deepEqual(result.followUps, []);
    assert.equal((await bind(result)).bound, false);
    assert.match((await follow()).clarification, /原分析不可用/);
  }
});

function gateway(socket, overrides = {}) {
  const sent = [], notices = [];
  let serial = 0;
  const handler = createHandler({ agentId: "expert", socket }, {
    send: async (_, id, content) => { sent.push(content); return id + "_card"; },
    ...overrides,
  });
  const call = (text, extra) => handler({ sendPolicy: "allow", ctx: {
    Provider: "feishu", AccountId: "first", ChatType: "group", SenderId: "alice", To: "chat:qa",
    SessionKey: "agent:expert:feishu:group:qa", MessageThreadId: "thread", CommandBody: text,
    MessageSid: "om_" + ++serial, ...extra,
  } }, { cfg: { channels: { feishu: {} } }, recordProcessed() {}, markIdle() {},
    dispatcher: { sendFinalReply: item => notices.push(item.text) } });
  return { sent, notices, call };
}

test("private and group selections require the same account, conversation, member, thread and original quote", async t => {
  const { socket, counts } = await start(t);
  const { call, sent, notices } = gateway(socket);
  await call(prompt);
  assert.equal(sent.length, 1);
  assert.doesNotMatch(JSON.stringify(sent), /private-|原答|digest/);
  for (const change of [{ SenderId: "bob" }, { ChatType: "direct" }, { AccountId: "second" },
    { To: "chat:another" }, { MessageThreadId: "other" }, { SessionKey: "agent:expert:other" }])
    assert.equal(await call("1", change), undefined);
  await call("1", { ReplyToId: "om_1_card", ReplyToIdFull: "om_stale" });
  assert.equal(notices.length, 1);
  assert.equal(counts.resolves, 0);
  await call("1", { ReplyToIdFull: "om_1_card" });
  await call("怎么查？");
  assert.match(JSON.stringify(sent[1]), /原答乙/);
  assert.match(JSON.stringify(sent[2]), /原答甲/);
  const direct = { ChatType: "direct", MessageThreadId: undefined };
  await call(prompt, direct);
  await call("1", { ...direct, ReplyToId: "om_1_card" });
  assert.equal(notices.length, 2);
  await call("1", direct);
  assert.equal(sent.length, 5);
  assert.deepEqual(counts, { reads: 2, picks: 2, resolves: 3 });
});

test("a joint card keeps the first study's original answer after independent PICK and identical questions", async t => {
  const product = { model: "XY-618A", brand: "样牌", sku: "A" };
  const scope = { category_code: "REFRIGERATOR", instance: "i", source_id: "s", project_id: "p",
    snapshot: "snap", fact_manifest_hash: "hash" };
  const trace = [], prompts = [];
  const modules = new Map(["CI-05", "MR-05"].map(id => [id, {
    match: () => 2,
    args: ({ models }) => ({ lookup: "model", sku: models[0] }),
    present: data => ({ subjects: [product.model], primary: data.report.findings }),
  }]));
  const { socket, counts } = await start(t, {
    modules,
    receipt(tool, args) {
      if (args.sku === "样牌618") return { status: "choose_model", field: "sku",
        options: [{ ...product, model: "XY-618B", sku: "B" }, product].map(row => ({
          ...row, category_code: "REFRIGERATOR", version: "v1",
        })) };
      assert.equal(args.sku, product.model);
      const market = tool === "get_market_map";
      const id = market ? "MR-05" : "CI-05";
      trace.push([id, args.version]);
      const row = { question_id: id, scope, version: "v1", product };
      const detail = market ? "市场位置结论。" : "购买理由结论。";
      return { ...(market ? row : { purchase_decision: row }), version: "v1", schema_version: "1.2",
        generation: "rules", analysis_id: id + "-study", summary: detail, gaps: [],
        report: { title: "研究", focus: "建议核查。", context: "同款",
          findings: [{ label: "判断", detail, confidence: "observed", evidence_refs: ["E1"] }] },
        follow_ups: ["范围", "理由", "依据"].map(question => ({
          question, answer: id + " 的" + question, evidence_refs: ["E1"],
        })),
        provenance: { snapshot_id: "snap", weekly_version: market ? "w1" : null,
          evidence: [{ evidence_id: "E1", source: "unit", field_path: "/report/findings/0", excerpt: detail }] } };
    },
    pick: payload => {
      prompts.push(payload.prompt);
      return payload.study === "MR-05" ? "PICK 0 1 3" : "PICK 0 1 2";
    },
  });
  const { call, sent, notices } = gateway(socket);
  await call("样牌 XY-618A 市场位置变了吗？另外想了解购买理由。");
  await call("1", { ReplyToId: "om_1_card" });
  assert.match(JSON.stringify(sent[0]), /市场位置结论/);
  assert.match(JSON.stringify(sent[0]), /购买理由结论/);
  assert.match(JSON.stringify(sent[1]), /MR-05 的依据/);
  assert.doesNotMatch(JSON.stringify(sent[1]), /CI-05/);
  await call("样牌 XY-618A 购买理由是什么？同时看看市场位置。");
  await call("1", { ReplyToId: "om_3_card" });
  assert.match(JSON.stringify(sent[3]), /CI-05 的理由/);
  assert.doesNotMatch(JSON.stringify(sent[3]), /MR-05/);
  assert.deepEqual(trace, [["MR-05", undefined], ["CI-05", "v1"], ["CI-05", undefined], ["MR-05", "v1"]]);
  assert.deepEqual(counts, { reads: 4, picks: 4, resolves: 2 });
  await call("样牌618 购买理由是什么？同时看看市场位置。");
  assert.match(JSON.stringify(sent[4]), /XY-618B/);
  assert.deepEqual(counts, { reads: 5, picks: 4, resolves: 2 });
  await call("2", { ReplyToId: "om_5_card" });
  assert.match(JSON.stringify(sent[5]), /购买理由结论/);
  assert.match(JSON.stringify(sent[5]), /市场位置结论/);
  assert.doesNotMatch(JSON.stringify(sent[5]), /CI-05 的理由|MR-05 的依据|studyPicks/);
  assert.deepEqual(prompts.slice(-2), Array(2).fill("样牌 XY-618A 购买理由是什么？同时看看市场位置。"));
  assert.deepEqual(trace.slice(-2), [["CI-05", "v1"], ["MR-05", "v1"]]);
  await call("1", { ReplyToId: "om_6_card" });
  assert.match(JSON.stringify(sent[6]), /CI-05 的理由/);
  assert.doesNotMatch(JSON.stringify(sent[6]), /MR-05/);
  assert.deepEqual(counts, { reads: 7, picks: 6, resolves: 3 });
  assert.deepEqual(notices, []);
});

test("a failed acknowledgement, worker error or mismatched reply never sends the old cached answer", async () => {
  for (const patch of [{ bind: async () => ({ bound: false }) }, { bind: async () => { throw Error("timeout"); } },
    { follow: async () => ({ question: "别的问题", answer: "错答" }) },
    { follow: async () => { throw Error("unavailable"); } }]) {
    const { sent, notices, call } = gateway("/unused", {
      ask: async () => ({ question: "CR-06", report: "有效主答", action: "建议核实。",
        text: "有效主答\n\n建议核实。", version: "v1", source: "copied", models: [],
        followUps: [{ question: selected.question, answer: "旧答案" }] }),
      bind: async () => ({ bound: true }), follow: async () => assert.fail("unbound"), ...patch,
    });
    await call(prompt);
    await call("1");
    assert.equal(sent.length, 1);
    assert.doesNotMatch(JSON.stringify(sent), /旧答案|错答/);
    assert.match(notices[0], /原分析不可用/);
  }
});
