/** Operator-only serial replay. No Feishu credentials, addressing or message delivery.
 * Pipe one JSON object per line: {id,prompt,question,version,source?}.
 * Joint cases also require source and ordered additional entries. Each is
 * {question,source} or {question,clarification} with the exact pre-read prompt.
 * Optional selections are scripted user replies, never inferred by the agent.
 * Pass --live in an isolated unit using the same credentials as the expert worker.
 * Summary only on stdout. The private answers stay in memory.
 */
import { createInterface } from "node:readline";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { managerCard } from "../feishu-expert/card.mjs";
import { createHandler } from "../feishu-expert/index.mjs";
import { loadRuntime, turnTimeoutMs } from "./runtime.mjs";

// Keep candidate identity checks outside the runtime. Only the original
// question and numbered replies enter the same handler used by chat.
async function replaySelections(run, row, signal) {
  const steps = row.selections;
  if (!Array.isArray(steps) || !steps.length || steps.length > 2 ||
      typeof row.source !== "string" || !row.source.trim() ||
      !steps.every(s => Number.isInteger(s?.number) && s.number >= 1 && s.number <= 12 &&
        [s.field, s.label, s.sku].every(v => typeof v === "string" && v.trim()))) return;
  let answer, delivered, retried = false;
  const handle = createHandler({ agentId: "replay" }, {
    ask: async (_, prompt, abort, resume) => {
      answer = await run(prompt, abort, resume);
      retried ||= !!answer.retried;
      return answer;
    },
    send: async (_, id) => { delivered = true; return id + "_card"; },
    bind: () => ({ bound: false }),
    follow: () => { throw Error("unexpected follow-up during selection"); },
  });
  const ctx = { cfg: { channels: { feishu: {} } }, abortSignal: signal, recordProcessed() {}, markIdle() {},
    dispatcher: { sendFinalReply: () => false } };
  for (let i = 0; i <= steps.length; i++) {
    signal.throwIfAborted();
    answer = undefined;
    delivered = false;
    await handle({ sendPolicy: "allow", ctx: {
      Provider: "feishu", ChatType: "direct", SessionKey: "agent:replay:feishu:direct",
      SenderId: "reader", To: "replay", MessageSid: "om_step_" + i,
      CommandBody: i ? String(steps[i - 1].number) : row.prompt,
    } }, ctx);
    signal.throwIfAborted();
    if (!delivered || !answer?.binding || answer.question !== row.question || answer.version !== row.version) return;
    if (i === steps.length) {
      if (!answer.models.length && answer.binding.via === "selection") return { ...answer, retried };
      return;
    }
    const step = steps[i], index = step.number - 1;
    if (answer.field !== step.field || !Array.isArray(answer.source) ||
        answer.models[index] !== step.label || answer.source[index] !== step.sku) return;
  }
}

function matchesAdditional(row, binding) {
  const { studies, additional } = binding;
  if (!studies && !additional) return row.additional === undefined;
  if (!Array.isArray(row.additional) || !row.additional.length || additional?.length !== row.additional.length ||
      !row.source || studies?.[0]?.question !== row.question || studies[0].source !== row.source ||
      studies[0].version !== row.version) return false;
  let index = 1;
  for (const [i, expected] of row.additional.entries()) {
    const planned = additional[i];
    if (!expected?.question || planned.question !== expected.question) return false;
    if (planned.clarification) {
      if (expected.clarification !== planned.clarification || expected.source !== undefined) return false;
      continue;
    }
    const delivered = studies[index++];
    if (expected.clarification !== undefined || !expected.source || delivered?.question !== expected.question ||
        delivered.source !== expected.source || delivered.version !== row.version) return false;
  }
  return studies.length === index;
}

export async function measure(run, row, signal) {
  const started = performance.now();
  const selected = row.selections !== undefined;
  const result = selected ? await replaySelections(run, row, signal) : await run(row.prompt, signal);
  const ms = Math.round(performance.now() - started);
  const score = { id: row.id, ms, peakKiB: process.resourceUsage().maxRSS };
  if (!result) return { ...score, status: "mismatch" };
  if (result.clarification || result.models.length) return { ...score, status: "clarify" };
  if (!selected) managerCard(result); // Selection already rendered every card in the handler.
  const studies = result.binding.studies ?? [];
  const correct = result.question === row.question && result.version === row.version &&
    (!row.source || result.source === row.source) && matchesAdditional(row, result.binding);
  return { ...score, question: result.question, via: result.binding.via, status: correct ? "matched" : "mismatch",
    selection: studies.some(part => part.selection !== "agent") ? "default" : result.actionSource,
    retried: result.retried || studies.some(part => part.retried),
    presentationFailure: result.presentationFailure ?? studies.find(part => part.presentationFailure)?.presentationFailure };
}

export function replayPassed(result) {
  return result.status === "matched" && !result.retried && result.selection === "agent" &&
    !result.presentationFailure;
}

async function replay() {
  if (process.argv[2] !== "--live") throw Error("requires --live and an isolated test unit");
  const token = readFileSync(join(process.env.CREDENTIALS_DIRECTORY, "gtm-token"), "utf8").trim();
  const run = await loadRuntime(process.env.OPENCLAW_CONFIG_PATH, token, "/run/catforge-oc");
  for await (const line of createInterface({ input: process.stdin })) {
    const row = JSON.parse(line);
    if (!/^[a-z0-9_-]{1,48}$/i.test(row.id) || !row.version || !row.question) throw Error("invalid case");
    const free = Number(readFileSync("/proc/meminfo", "utf8").match(/MemAvailable:\s+(\d+)/)?.[1]);
    if (!(free > 2400000) || !readFileSync("/proc/pressure/memory", "utf8").startsWith("some avg10=0.00"))
      throw Error("memory pressure, stopped");
    let result;
    try { result = await measure(run, row, AbortSignal.timeout(turnTimeoutMs + 5000)); }
    catch { result = { id: row.id, status: "failed" }; }
    console.log(JSON.stringify(result));
    if (!replayPassed(result)) process.exitCode = 1;
    await pause(500);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await replay();
