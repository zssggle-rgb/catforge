import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdtempSync, rmSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { once } from "node:events";
import { managerCard, followCard } from "./card.mjs";
import plugin, { createHandler } from "./index.mjs";
import { askWorker, replyCard } from "./transport.mjs";
import { analyze, createWorker } from "./worker.mjs";

function fixture(models = [], version = "current") {
  const report = "末三周无持续信号。\n\n优先核查 A。去重关联2款我品。末三周（01–03）共4组。\n\n" +
    (models.length ? models.map(x => x + "｜渠道数据。\n\n样品 X 销量 40→36。").join("\n\n")
      : "品牌 502A｜平台电商。\n\n量差缩小，不能归因。");
  const action = "建议复核同链接报价。";
  return { report, text: report + "\n\n" + action, question: "CR-07", models, action,
    followUps: models.length ? [] : [{ question: "怎样核对？", answer: "只对照同渠道的均价。" }],
    source: models.length ? ["x", "y"] : "a", version };
}
const preview = () => fixture(["品牌 502A", "品牌 502B"]);
const cfg = { agentId: "expert", socket: "/unused" };
function setup(ask = async () => fixture(), send) {
  const cards = [], warnings = [], requests = [];
  let time = 0, n = 0;
  const h = createHandler(cfg, { ask: async (_, text) => { requests.push(text); return ask(text); },
    bind: async () => ({ bound: true }),
    follow: async (_, _scope, _card, { number }) => fixture().followUps[number - 1],
    send: send ?? (async (_, id, card) => { cards.push(card); return "om_response_" + id; }),
    now: () => time });
  const call = (text, c = {}, e = {}) => h({
    ctx: { Provider: "feishu", ChatType: "group", SenderId: "alice", To: "chat:qa",
      SessionKey: "agent:expert:feishu:group:qa", CommandBody: text, MessageSid: "om_" + ++n, ...c },
    sendPolicy: "allow", ...e,
  }, { cfg: { channels: { feishu: {} } }, dispatcher: { sendFinalReply: p => warnings.push(p.text) },
    markIdle() {}, recordProcessed() {} });
  return { cards, warnings, requests, call, expire: () => { time = 910000; } };
}
const question = "品牌502价格这么低，有什么影响？";

test("rejected receipt may reread only once with original question and isolated state", async () => {
  const calls = [];
  const rejected = Object.assign(Error("no unique receipt"), { code: 42 });
  const signal = new AbortController().signal;
  const acceptSecond = async (_, args, options) => {
    calls.push([args.at(-1), options.env.OPENCLAW_STATE_DIR, options.env.CATFORGE_RECEIPT_RETRY]);
    if (calls.length === 1) throw rejected;
    return { stdout: JSON.stringify(fixture()) };
  };
  const answer = await analyze(question, signal, acceptSecond);
  assert.equal(answer.retried, true);
  assert.equal(answer.report, fixture().report);
  assert.deepEqual(calls.map(x => x[0]), [question, question]);
  assert.notEqual(calls[0][1], calls[1][1]);
  assert.deepEqual(calls.map(x => x[2]), ["0", "1"]);
  for (const [code, aborted, expected] of [[42, false, 2], [42, true, 1], [1, false, 1]]) {
    let count = 0;
    await assert.rejects(analyze(question, aborted ? AbortSignal.abort() : signal, async () => {
      count++;
      throw Object.assign(Error("no delivery"), {code});
    }));
    assert.equal(count, expected);
  }
});

test("register only the reply hook", () => {
  const names = [];
  plugin.register({ pluginConfig: cfg, on: k => names.push(k) });
  assert.deepEqual(names, ["reply_dispatch"]);
});
test("card preserves data as plain text and separates all model variants", () => {
  const data = preview();
  const card = managerCard(data);
  assert.equal(card.schema, "2.0");
  const panels = card.body.elements.filter(x => x.tag === "collapsible_panel");
  assert.deepEqual(panels.slice(1).map(x => x.header.title.content), ["1. 品牌 502A", "2. 品牌 502B"]);
  assert.ok(panels.every(x => x.header.icon?.token));
  assert.ok(!card.body.elements.some(x => x.text?.content.includes("品牌 502A")));
  assert.ok(panels.every(x => !x.expanded));
  assert.ok(JSON.stringify(card).includes("40→36"));
  assert.ok(JSON.stringify(card).includes("共4组"));
  assert.match(JSON.stringify(followCard(fixture().followUps[0])), /同渠道/);
  for (const q of ["CR-05", "BA-05", "CI-04", "PR-05", "CR-06"]) {
    const version = managerCard({ ...fixture(), question: q, report: "<at id=all>test</at>\n" + "报告".repeat(1200) });
    assert.ok(!JSON.stringify(version).includes('"tag":"markdown"'));
  }
  assert.throws(() => managerCard({ ...data, report: "测".repeat(12000) }), /too large/);
  assert.throws(() => managerCard({ ...data, question: "unknown" }));
});
test("long structured reports keep every fact in order and leave checks visible", () => {
  const sections = Array.from({ length: 78 }, (_, i) => ({
    label: "证据" + i, body: "跨期对照".repeat(10), importance: i === 37 ? "核查" : "详情",
  }));
  const render = rows => managerCard({
    ...fixture(), question: "BA-06", headline: "判断", sections: rows,
    report: ["判断", ...rows.map(s => s.label + "　" + s.body)].join("\n\n"),
  });
  const card = render(sections);
  assert.ok(Buffer.byteLength(JSON.stringify(card)) <= 28000);
  const panels = card.body.elements.filter(x => x.tag === "collapsible_panel");
  assert.equal(panels.length, 2);
  assert.deepEqual(panels.flatMap(p => p.elements.map(x => x.text.content)),
    sections.filter(s => s.importance === "详情").map(s => s.label + "　" + s.body));
  assert.ok(card.body.elements[2].text.content.startsWith("证据37　"));
  assert.equal(render(sections.slice(0, 3)).body.elements[1].header.title.content, "证据0");
  assert.throws(() => render([...sections, ...sections, ...sections]), /too large/);
});

test("front of the card keeps the right period, model index, sales, share and unknowns", () => {
  const data = preview();
  const scope = "优先核查 甲渠道 我方 X 份额下降。共2款候选。去重关联2款我品。" +
    "末三周（01–03）共4组。成交对比为甲期 → 乙期，份额依次为前四周、近四周、末周。";
  const first = "品牌 502A｜报价。\n\n丙渠道 我方 Y对品牌 502A，品牌 502A缺完整四周对照。";
  const second = "品牌 502B｜报价。\n\n甲渠道（选购关联）｜我品我方 X 销量1,000台→900台（-10.00%），" +
    "均价待核。固定15款销量变化待核，我品量份额1%→0.9%→1%，额份额待核。三周未触发连续信号。";
  const lead = "不能确认抢走销量。";
  const front = (...parts) => managerCard({ ...data, report: [lead, scope, ...parts].join("\n\n") })
    .body.elements.filter(x => x.tag === "div").map(x => x.text.content).join("\n");
  const summary = front(first, second);
  assert.match(summary, /甲期 → 乙期/);
  assert.match(summary, /我方 X · 甲渠道 · 对照第2款\n销量1,000台→900台（-10.00%），量份额1%→0.9%→1%/);
  assert.match(summary, /缺完整四周对照\n丙渠道 我方 Y · 对照第1款/);
  assert.doesNotMatch(summary, /品牌 502|销量0台/);
  assert.doesNotMatch(front(second, first), /对照第/);
  assert.match(front(second, first), /1. 品牌 502A\n2. 品牌 502B/);
  assert.doesNotMatch(front(first, second.replace("选购关联", "仅榜单")), /1,000台/);
});

test("recovery, market share and pressure questions enter the same channel as sales", async () => {
  const t = setup();
  for (const text of ["样牌 BCD-400A 最后一周恢复了吗，还用查吗？", "样牌 300 份额怎么样？",
    "对手 401 在抢量吗？", "样牌 405 少卖了多少台？"]) {
    assert.ok((await t.call(text)).handled);
  }
  assert.equal(t.cards.length, 4);
});

test("native scope and deduplication", async () => {
  const t = setup();
  for (const c of [{ Provider: "other" }, { Surface: "webchat" }, { SessionKey: "agent:other:x" }])
    assert.equal(await t.call(question, c), undefined);
  for (const e of [{ sendPolicy: "deny" }, { suppressUserDelivery: true }, { isTailDispatch: true }])
    assert.equal(await t.call(question, {}, e), undefined);
  assert.equal(await t.call("天气怎样？"), undefined);
  assert.equal(await t.call("/new"), undefined);
  const c = { MessageSid: "om_same", ChatType: "direct" };
  assert.equal((await t.call(question, c)).counts.final, 1);
  assert.equal((await t.call(question, c)).counts.final, 0);
  assert.equal(t.cards.length, 1);
  assert.deepEqual(t.requests, [question]);
});
test("group replies never cross a sender, chat, thread, quote or expiry", async () => {
  const t = setup();
  await t.call(question);
  for (const c of [{ SenderId: "bob" }, { To: "chat:other" }, { MessageThreadId: "other" }])
    assert.equal(await t.call("1", c), undefined);
  await t.call("1", { ReplyToId: "om_stale" });
  assert.equal(t.warnings.length, 1);
  await t.call("1");
  await t.call("怎样核对？");
  assert.equal(t.cards.length, 3);
  assert.equal(t.requests.length, 1);
  t.expire();
  assert.equal(await t.call("1"), undefined);
});
test("candidate selection re-queries a full model, rejects changed versions or wrong suffix", async () => {
  for (const answer of [fixture(), fixture([], "new"), preview()]) {
    const t = setup(x => x === question ? preview() : answer);
    await t.call(question);
    await t.call("第1款");
    assert.match(t.requests[1], /品牌 502A/);
    if (t.cards.length === 2) assert.match(t.cards[1].header.subtitle.content, /品牌 502A/);
    assert.equal(t.cards.length, answer.version === "current" && !answer.models.length ? 2 : 1);
  }
  const t = setup(x => x === question ? preview() : fixture());
  await t.call(question);
  await t.call("2");
  assert.equal(t.cards.length, 1);
});
test("a choice only replaces the requested model, including the original channel and condition", async () => {
  for (const [code, field, prompt] of [
    ["CR-05", "competitor", "样牌 502 在平台电商跟谁争顾客？"],
    ["PR-05", "sku", "样牌 502 的嵌入主张能写进宣传册吗？"],
    ["CI-04", "sku", "样牌 502 为哪些家庭解决收纳问题？"],
    ["CR-06", "competitor", "甲牌 BCD-503X 和样牌 502 怎么选？机身宽度上限75 cm。"],
    ["BA-05", "own", "样牌 502 只看专业电商，末周恢复了吗？"],
    ["CR-07", "competitor", "样牌 502 的低价对我品销量有影响吗？"],
  ]) {
    const resolved = prompt.replace("样牌 502", "样牌 BCD-502Y");
    const t = setup(p => p === prompt
      ? { ...fixture(["样牌 BCD-502X", "样牌 BCD-502Y"]), field, requested: "样牌502", question: code }
      : { ...fixture(), question: code, subjects: ["BCD-502Y"] });
    await t.call(prompt);
    await t.call("第2款");
    await t.call("1");
    assert.deepEqual(t.requests, [prompt, resolved]);
    assert.equal(t.cards.length, 3);
    assert.equal(t.cards[1].header.title.content, t.cards[0].header.title.content);
    assert.match(JSON.stringify(t.cards[2]), /只对照同渠道/);
  }
});

test("a channel change inherits the business question. A new topic keeps only the original subject", async () => {
  const t = setup(() => ({ ...fixture(), question: "BA-05", binding: { models: ["AB-605X"] } }));
  await t.call("AB-605X 平台电商少卖多少台？");
  await t.call("只看专业电商");
  await t.call("它面向哪些家庭？");
  assert.equal(t.requests.length, 3);
  assert.match(t.requests[1], /专业电商.*AB-605X.*少卖多少台/u);
  assert.doesNotMatch(t.requests[1], /平台电商/);
  assert.equal(t.requests[2], "AB-605X，它面向哪些家庭？");
});


test("both ambiguous sides can be selected separately, with final question and subjects checked", async () => {
  const q = "本牌515 和 他牌502 怎么选？";
  const own = { ...fixture(["本牌 BCD-515A", "本牌 BCD-515B"]), requested: "本牌515", field: "own" };
  const other = { ...fixture(["他牌 BCD-502X", "他牌 BCD-502Y"]), requested: "他牌502", field: "competitor" };
  for (const [answer, ok] of [[{ subjects: ["BCD-515B", "BCD-502X"] }, true],
    [{ subjects: ["BCD-515A", "BCD-502X"] }, false], [{ question: "CR-07" }, false],
    [{ subjects: ["BCD-515B", "BCD-502X"], version: "changed" }, false]]) {
    const queue = [{ ...own, question: "CR-06" }, { ...other, question: "CR-06" },
      { ...fixture(), question: "CR-06", ...answer }];
    const t = setup(() => queue.shift());
    await t.call(q);
    await t.call("2");
    await t.call("1");
    assert.deepEqual(t.requests, [q, "本牌 BCD-515B 和 他牌502 怎么选？", "本牌 BCD-515B 和 他牌 BCD-502X 怎么选？"]);
    assert.equal(t.cards.length, ok ? 3 : 2);
    assert.equal(t.warnings.length, ok ? 0 : 1);
  }
});
test("failure never delivers drafts or falls through to ordinary generation", async () => {
  for (const bad of [() => ({ ...fixture(), text: "抢走销量" }), () => { throw Error("busy"); }]) {
    const t = setup(bad);
    assert.equal((await t.call(question)).handled, true);
    assert.equal(t.cards.length, 0);
    assert.equal(t.warnings.length, 1);
    assert.equal(await t.call("1"), undefined);
  }
  const t = setup(undefined, () => { throw Error("card rejected 123"); });
  await t.call(question);
  assert.equal(t.warnings.length, 1);
});
test("Feishu reply uses only the host message, deterministic UUID and fixed API paths", async () => {
  const config = { appId: "test", appSecret: "fixture" }, calls = [];
  const send = async (path, data) => {
    calls.push({ path, data });
    return { code: 0, data: { message_id: "om_reply" }, tenant_access_token: "test" };
  };
  for (let i = 0; i < 2; i++)
    assert.equal(await replyCard(config, "om_origin", managerCard(fixture()), true, undefined, send), "om_reply");
  assert.equal(calls[1].path, "im/v1/messages/om_origin/reply");
  assert.equal(calls[1].data.uuid, calls[3].data.uuid);
  assert.equal(calls[1].data.msg_type, "interactive");
  assert.equal(calls[1].data.reply_in_thread, true);
  await assert.rejects(replyCard(config, "om_../../other", {}, false, undefined, send));
  await assert.rejects(replyCard(config, "om_x", {}, false, undefined, async () => ({ code: 1 })));
});
test("local-only worker protocol rejects oversized input and propagates failure", async () => {
  const dir = mkdtempSync(join(tmpdir(), "cf-test-"));
  const socket = join(dir, "test.sock");
  const server = createWorker(async prompt => {
    if (prompt === "bad") throw Error("private error");
    return fixture();
  });
  try {
    server.listen(socket);
    await once(server, "listening");
    assert.deepEqual(await askWorker(socket, question), fixture());
    await assert.rejects(askWorker(socket, "bad"), /unavailable/);
    await assert.rejects(askWorker(socket, "x".repeat(8200)), /unavailable/);
  } finally {
    server.close();
    rmSync(dir, { recursive: true, force: true });
  }
});
