// Offline acceptance. Gold subjects come from the authorised directory and
// sealed prompts, never from the extractor, its task or an expert answer.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const norm = s => s.normalize("NFKC").toUpperCase();
const fields = ["sku", "category_code", "version", "role"];
const distinct = rows => [...new Map(rows.map(x => [x.sku, x])).values()];

export function expected(prompt, rows) {
  const text = norm(prompt);
  const hits = [];
  for (const item of rows) {
    const key = norm(item.model);
    const pos = text.indexOf(key);
    if (pos < 0 || /[A-Z0-9+_./@-]$/u.test(text.slice(0, pos)) ||
        /^[A-Z0-9+_./@-]/u.test(text.slice(pos + key.length))) continue;
    hits.push({ pos, end: pos + key.length, item });
  }
  const exact = hits.filter(a => !hits.some(b =>
    b.pos <= a.pos && b.end >= a.end && b.end - b.pos > a.end - a.pos));
  assert.ok(exact.length, "unlabelled sealed prompt");
  assert.equal(new Set(exact.map(a => a.pos)).size, exact.length, "annotate ambiguous prompt separately");
  return exact.sort((a, b) => a.pos - b.pos).map(x => x.item);
}

export function score(sample, actual) {
  if (sample.skip) return actual.entered === false;
  if (!actual.entered) return false;
  if (sample.stop) return actual.stop === sample.stop && !actual.task && !actual.subjects?.length;
  if (actual.stop || actual.subjects?.length !== sample.want.length) return false;
  if (!sample.want.every((want, i) => {
    const hit = actual.subjects[i];
    return norm(want.model) === norm(hit.model) && fields.every(k => want[k] && hit[k] === want[k]);
  })) return false;
  if (!actual.task) return ["sealed","control"].includes(sample.group) && !!actual.pending;
  const { models, args } = actual.task;
  return models.length === sample.want.length &&
    sample.want.every(w => models.map(norm).includes(norm(w.model))) &&
    (!sample.channel || [args.channel, args.trade_channel].includes(sample.channel)) &&
    args.category_code === sample.want[0].category_code && args.version === sample.want[0].version;
}

export function suite(rows, own, questions) {
  assert.ok(rows.length && questions.length && Object.keys(own).length);
  const cases = [];
  for (const [sku, model] of Object.entries(own)) {
    const row = rows.find(x => x.sku === sku);
    assert.ok(row && row.role === "own" && row.model === model);
    const ambiguous = rows.filter(x => norm(x.model) === norm(model)).length > 1;
    for (const channel of ["", "专业电商"]) {
      cases.push({ group: channel ? "channel" : "bare", prompt: (channel ? channel + "，" : "") +
        model + " 价格是否需要调整？", want: [row], channel, stop: ambiguous ? "ambiguous" : undefined });
    }
    if (ambiguous) cases.push({ group: "qualified", prompt: row.brand + " " + model + " 价格表现如何？", want: [row] });
  }
  for (const prompt of questions) {
    const want = distinct(expected(prompt, rows));
    cases.push({ group: "sealed", prompt, want, channel: prompt.match(/(?:平台|专业)电商/u)?.[0] });
  }
  const pair = cases.find(c => c.group === "sealed" && c.want.length === 2);
  assert.ok(pair);
  const [a, b] = pair.want;
  const other = rows.find(x => x.category_code !== a.category_code && x.role === "own" &&
    rows.filter(v => norm(v.model) === norm(x.model)).length === 1);
  assert.ok(other);
  const full = a.model.replace(/[!-~]/gu, x => String.fromCharCode(x.charCodeAt(0) + 0xfee0));
  for (const [prompt, want, stop] of [
    [b.model + " 和 " + a.model + " 怎么选？", [b, a]],
    [a.model + " 和 " + a.model + " 最近销量", [a]],
    [full + " 最近销量", [a]],
    [a.model.toLowerCase() + " 最近销量", [a]],
    [a.model + " 最近4周降价5%有用吗？", [a]],
    [a.model + " 和 " + other.model + " 怎么选？", [], "conflict"],
    [other.category + " " + a.model + " 销量", [], "conflict"],
    [a.model + "-NOEXIST7 最近销量", [], "unknown"],
    [a.model + " 和 " + b.model + "/NOEXIST7 怎么选？", [], "unknown"],
    [a.model + " 和 TEST-9099UNKNOWN 怎么选？", [], "unknown"],
  ]) cases.push({ group: "control", prompt: "专家，" + prompt, want, stop });
  for (const prompt of ["订单号 " + a.model + " 何时发货？", "退款 " + a.model, "你好"])
    cases.push({group: "control", prompt, skip: true});
  return cases;
}

// Only the public entry and planner interfaces of the target are invoked.
// Stop before business data access, model calls or delivery.
async function observe(target, prompt, lookup) {
  const { createHandler, plan, explicitModels, weeklySubject, confirmSubjects, planConfirmed } = target;
  let text;
  const stop = () => assert.fail("external transport");
  const gateway = createHandler({agentId: "qa"}, {
    ask: async (_, p) => { text = p; return { clarification: "offline" }; },
    send: stop, bind: stop, follow: stop,
  });
  await gateway({ctx: {Provider: "feishu", SessionKey: "agent:qa:offline", ChatType: "direct",
    SenderId: "test", To: "test", RawBody: prompt, MessageSid: "om_private"}, sendPolicy: "allow"},
  {dispatcher: {sendFinalReply: () => true}, recordProcessed() {}, markIdle() {}});
  const out = {entered: !!text};
  if (!text) return out;
  const classify = () => { throw new Error("classifier"); };
  try {
    if (confirmSubjects) {
      out.subjects = await confirmSubjects(text, lookup);
      out.task = await planConfirmed(text, out.subjects, classify);
    } else {
      const weekly = weeklySubject(text);
      out.literals = weekly ? [weekly] : explicitModels(text);
      out.task = await plan(text, classify);
    }
  } catch (error) {
    if (error.identity) out.stop = error.identity;
    else if (error.message === "classifier" || error instanceof target.Clarify) out.pending = error.message;
    else throw error;
  }
  return out;
}

export async function audit(target, cases, lookup) {
  const results = [];
  for (const sample of cases) {
    const x = await observe(target, sample.prompt, lookup);
    const models = x.task?.models ?? x.literals ?? x.subjects?.map(s => s.model) ?? [];
    results.push({ group: sample.group, prompt: sample.prompt, channel: sample.channel, entered: x.entered,
      expected: sample.want?.map(s => s.sku), stop: x.stop, expectedStop: sample.stop,
      actual: x.subjects?.map(s => s.sku), models, pending: x.pending, question: x.task?.question,
      complete: !!sample.want?.length && JSON.stringify(models.map(norm)) === JSON.stringify(sample.want.map(s => norm(s.model))),
      pass: score(sample, x) });
  }
  return results;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [root, folder] = process.argv.slice(2);
  const file = name => JSON.parse(readFileSync(resolve(folder, name + ".json"), "utf8"));
  const rows = file("catalog");
  const cases = suite(rows, file("sample"), file("questions"));
  const load = name => import(pathToFileURL(resolve(root, "tools/openclaw", name + ".mjs")));
  const target = { ...await load("feishu-expert/index"), ...await load("manager-answer/study-kit"),
    ...await load("manager-answer/task") };
  const lookup = async prompt => ({
    matches: rows.filter(x => norm(prompt).includes(norm(x.model))),
    brands: [...new Set(rows.map(x => x.brand).filter(Boolean))],
  });
  const results = await audit(target, cases, lookup);
  console.log(JSON.stringify(results));
  if (target.confirmSubjects && results.some(x => !x.pass)) process.exitCode = 1;
}
