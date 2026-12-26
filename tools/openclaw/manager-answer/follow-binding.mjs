import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { experts } from "./task.mjs";
import { studyCatalog } from "./study.mjs";

// Private to the worker. The SDK object, adapter and card never own this copy.
// Entries expire with their request, not with a global analysis_id cache.
const originals = new WeakMap();
const bindings = new WeakMap();
const answers = new WeakMap();

function check(ok) {
  if (!ok) throw Error("inconsistent study receipt");
}

function checkTool(question, tool) {
  check(tool && tool === (studyCatalog[question]?.tool ?? experts[question]?.[0]));
}

// Call at the authorized transport boundary, before asynchronous teardown.
export function captureReceipt(tool, args, data, cohorts) {
  check(data && typeof data === "object" && !Array.isArray(data));
  const original = originals.get(data);
  if (original) {
    check(original.tool === tool && same(original.args, args));
    return data;
  }
  // Supplementary context belongs to this read, outside the signed diagnosis.
  originals.set(data, structuredClone({ tool, args, data, cohorts }));
  return data;
}

function primary({ follow_ups, ...body }) {
  return body;
}

// A direct, synchronous schema check on an unmarked object confers no authority
// to answer a later question. Reuse of a serialized result goes through restoreReceipt.
export function inspectReceipt(task, input) {
  const owner = originals.get(input);
  if (owner) {
    check(owner.tool === task.tool && same(owner.args, task.args));
    owner.request ??= { id: task.id, question: task.question };
    check(owner.request.question === task.question && owner.request.id === task.id);
  }
  const baseline = owner?.data ?? input;
  const data = structuredClone(baseline);
  let intact = true;
  function verify(candidate = data) {
    check(same(primary(candidate), primary(baseline)));
    if (!same(candidate.follow_ups, baseline.follow_ups)) {
      intact = false;
      if (candidate === data) data.follow_ups = structuredClone(baseline.follow_ups);
    }
    return intact;
  }
  if (owner) verify(input);
  return { data, verify, authorized: !!owner, cohorts: structuredClone(owner?.cohorts) };
}

async function reread(read, tool, query, signal) {
  const fresh = await read(tool, structuredClone(query), signal);
  signal.throwIfAborted();
  const original = originals.get(fresh);
  check(original && original.tool === tool && same(original.args, query) && same(original.data, fresh));
  return original.data;
}

// A page cache is not an MCP reader. The caller retains the task and pin
// separately from the untrusted copy. A single read checks the entire page.
export async function restoreReceipt(task, copy, pin, read, signal) {
  signal.throwIfAborted();
  const { tool } = task;
  checkTool(task.question, tool);
  const args = structuredClone(task.args);
  check(pin.version && pin.analysis_id && pin.version === copy.version && pin.analysis_id === copy.analysis_id &&
    (!args.version || args.version === pin.version) && !args.follow_up && !args.ai);
  if (!originals.has(copy)) {
    const query = { ...args, version: pin.version, ai: false };
    const data = await reread(read, tool, query, signal);
    check(!data.reply && same(primary(copy), primary(data)));
    originals.set(copy, { tool, args, data });
  }
  inspectReceipt(task, copy);
  return copy;
}

// Compare the complete page including the records behind each pointer. Native
// briefs omit their PICK hint on a reply. JSON object order has no meaning.
function fingerprint(request, { reply, selection_hint, ...data }) {
  // An initial sampling fallback retains the rule-based list. A matched
  // follow-up with sampling disabled must itself be a rules response.
  if (data.generation === "fallback") data.generation = "rules";
  return createHash("sha256").update(JSON.stringify([request, data], (_, value) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return value;
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]]));
  })).digest("hex");
}

const project = ({ question, answer }) => ({ question, answer });

// renderAnswer moves one existing item to the front. Bind its original position
// by identity, never by a possibly repeated label or the selected display number.
export function bindFollowUps(task, input, bound, result) {
  if (!result.followUps.length || result.models.length) return result;
  const original = originals.get(input);
  // Legacy schema-only callers retain their presentation API, but a naked
  // object (including a serialized copy) cannot mint a worker binding.
  if (!original) return result;
  check(original.request.question === task.question && original.request.id === task.id &&
    original.tool === task.tool && same(original.args, task.args));
  const { data } = original;
  const rows = data.follow_ups;
  const order = result.followUps.map(item => bound.followUps.indexOf(item) + 1);
  check(same(bound.followUps, rows.map(project)) &&
    same(order, [order[0], ...rows.map((_, i) => i + 1).filter(n => n !== order[0])]));
  const request = structuredClone({ id: task.id, tool: task.tool, args: task.args, question: task.question,
    version: data.version, analysis_id: data.analysis_id, order, questions: rows.map(row => row.question) });
  const evidence = { ...request, digest: fingerprint(request, data) };
  result.binding.followOrder = [...order];
  bindings.set(result.binding, evidence);
  // Retain only the original triples once the request and its full page expire.
  answers.set(evidence, { saved: structuredClone(evidence), rows });
  return result;
}

// Keep this descriptor in the worker's authorized session store, separately
// from card state. It contains query arguments and must not be sent to a model.
export function followEvidence(result) {
  const evidence = bindings.get(result.binding);
  if (!evidence) return;
  const { saved: request, rows } = answers.get(evidence);
  if (same(request, evidence) && result.binding.id === request.id && result.binding.tool === request.tool &&
    result.question === request.question && result.version === request.version &&
    result.source === request.analysis_id && same(result.binding.followOrder, request.order) &&
    same(result.followUps, request.order.map(n => project(rows[n - 1])))) return evidence;
}

// The card supplies only its one-based display number and verbatim question.
// Evidence is worker-owned. Never accept a new tool, query or answer from a card.
export async function resolveFollow(evidence, selection, signal, read) {
  signal.throwIfAborted();
  try {
    const { number, question } = selection;
    const { digest, ...request } = structuredClone(evidence);
    const { tool, args, version, analysis_id, order, questions } = request;
    const index = order[number - 1] - 1;
    check(Number.isInteger(number) && Number.isInteger(index) && index >= 0 &&
      typeof question === "string" && question && questions[index] === question);
    const local = answers.get(evidence);
    if (local) {
      check(same(evidence, local.saved));
      return project(local.rows[index]);
    }
    checkTool(request.question, tool);
    check(version && analysis_id && !args.ai && !args.follow_up && (!args.version || args.version === version));
    const query = { ...args, version, ai: false, follow_up: { analysis_id, question } };
    const data = await reread(read, tool, query, signal);
    const item = data.follow_ups?.[index];
    check(data.version === version && data.analysis_id === analysis_id &&
      (Object.hasOwn(experts, request.question) ? data.question_id === request.question : data.generation === "rules") &&
      fingerprint(request, data) === digest && item?.question === question && same(data.reply, item));
    const saved = { ...request, digest };
    check(same(evidence, saved));
    answers.set(evidence, { saved, rows: data.follow_ups });
    return project(item);
  } catch {
    signal.throwIfAborted();
    return { clarification: "原分析不可用，请重新查询原问题。" };
  }
}
