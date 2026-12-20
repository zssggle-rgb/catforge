// Use the typed result of the actual tool invocation. Never parse chat text as a report.
import { createHash } from "node:crypto";

import { experts, explicitModels } from "./task.mjs";
export { explicitModels };

const research = new Set(["CR-05", "CR-06", "PR-05", "CI-04"]);
const fields = { "CR-05": ["own", "competitor"], "CR-06": ["own", "competitor"],
  "CI-04": ["sku"], "PR-05": ["sku"], "BA-05": ["own"], "CR-07": ["competitor"] };

export function candidateKey(text) {
  return createHash("sha256").update(text.trim()).digest("hex");
}

function fromMessage(message) {
  if (!message || message.role !== "toolResult" || message.isError) return;
  const wrapped = message.toolName === "dispatch_action";
  const details = wrapped ? message.details?.result?.details : message.details;
  const data = details?.structuredContent;
  if (details?.isError || message.details?.result?.isError || details?.mcpServer !== "catforge" || !data || data.reply) return;
  const preview = data.status === "choose_model";
  const question = data.question_id ?? (preview && data.field === "competitor" ? "CR-07" : null);
  if (preview && !fields[question]?.includes(data.field)) return;
  const tool = Object.hasOwn(experts, question) && experts[question][0];
  if (!tool || details.mcpTool !== tool) return;
  const expected = "catforge__" + tool;
  if (wrapped ? message.details?.tool?.id !== "mcp:catforge:" + expected : message.toolName !== expected) return;
  return verifyBrief(tool, data);
}

// Both the native MCP plugin and the task runner must pass identical checks.
export function verifyBrief(tool, data) {
  if (!data || data.reply) return;
  const preview = data.status === "choose_model";
  const question = data.question_id ?? (preview && data.field === "competitor" ? "CR-07" : null);
  if (!Object.hasOwn(experts, question) || experts[question][0] !== tool ||
      (preview && !fields[question].includes(data.field))) return;
  const { manager_report: report, next_checks: choices } = data;
  if (typeof report !== "string" || !report.trim() || !Array.isArray(choices) || !choices.length ||
      !choices.every(s => typeof s === "string" && s.startsWith("建议") && !/[\r\n]/.test(s))) return;
  let version = data.version;
  let source = data.analysis_id;
  if (preview) {
    const items = data.options;
    if (!Array.isArray(items) || items.length < 2 || items.length > 12 || !items[0]?.category_code ||
        new Set(items.map(x => x?.sku)).size !== items.length) return;
    version = items[0]?.version;
    if (!items.every(x => x?.version === version && x?.sku && x.category_code === items[0].category_code)) return;
    source = items.map(x => x.sku);
  } else if (data.compact !== true || !source) return;
  if (typeof version !== 'string' || !version.trim()) return;
  // Only take follow-up text from the same structured result. No evidence payloads
  // or model-authored questions are forwarded to the chat adapter.
  const followUps = Array.isArray(data.follow_ups) ? data.follow_ups.slice(0, 3)
    .filter(x => typeof x?.question === "string" && typeof x.answer === "string")
    .map(({ question, answer }) => ({ question, answer })) : [];
  const models = preview ? data.options.map(x => [x.brand, x.model].filter(Boolean).join(" ")) : [];
  const base = { question, source, version, report, choices, followUps, models };
  if (preview) {
    if (data.requested && (!itemsValid(data.options) || typeof data.requested !== "string")) return;
    return { ...base, field: data.field, requested: data.requested };
  }
  if (data.method_version !== "1.3") return !data.method_version || data.method_version === "1.2" ? base : undefined;
  const { sections, options, headline, focus, subjects, evidence_paths: refs } = data;
  const study = research.has(question);
  const validPath = id => study
    ? typeof id === "string" && id.startsWith("/") && refs[id] === "/record" + id
    : /^\/(records\/\d+|events)$/.test(refs[id]);
  const traced = x => Array.isArray(x?.evidence_refs) && x.evidence_refs.length &&
    x.evidence_refs.every(id => Object.hasOwn(refs ?? {}, id) && validPath(id));
  if (!Array.isArray(subjects) || !subjects.length ||
      (study && (!data.source_analysis_id || !focus || !data.category_code ||
        data.scope?.category_code !== data.category_code ||
        (question === "CR-06" ? subjects.length !== 2 : subjects.length > (question === "CR-05" ? 2 : 1)))) ||
      !subjects.every(s => typeof s === "string" && s.length) ||
      !Array.isArray(sections) || !sections.length || !Array.isArray(options) || !headline ||
      ![...sections, ...options].every(s => s?.label && s.body && traced(s)) ||
      !Array.isArray(data.follow_ups) || !data.follow_ups.every(traced) ||
      [headline, ...sections.map(s => s.label + "　" + s.body)].join("\n\n") !== report) return;
  return { ...base, sections, options, focus, headline, subjects };
}

function itemsValid(items) {
  return items.every(x => typeof x.model === "string" && x.model.trim()) &&
    new Set(items.map(x => x.model)).size === items.length;
}

export function bindAnswer(event) {
  const messages = event.messages;
  if (!Array.isArray(messages)) return;
  const start = messages.findLastIndex(x => x?.role === "user");
  if (start < 0) return;
  const reports = messages.slice(start + 1).map(fromMessage).filter(Boolean);
  if (!reports.length || new Set(reports.map(x => x.version)).size > 1) return;
  if (reports.some(r => r.sections || r.models.length)) {
    if (new Set(reports.map(r => JSON.stringify(r))).size !== 1) return;
    const input = messages[start]?.content;
    const prompt = typeof input === "string" ? input : Array.isArray(input) ? input.map(p => p.text ?? "").join(" ") : "";
    if (reports[0].models.length) return reports[0];
    const explicit = explicitModels(prompt);
    const models = reports[0].subjects.map(s => s.toUpperCase());
    if (explicit.some(m => !models.includes(m))) return;
    if (explicit.length && (reports[0].question === "BA-05" || new Set(explicit).size > 1) &&
        models.some(m => !explicit.includes(m))) return;
    return reports[0];
  }
  // Never guess the target if a turn carries distinct results.
  const primary = reports.filter(x => x.question === "CR-07");
  const eligible = primary.length ? primary : reports;
  if (new Set(eligible.map(x => JSON.stringify(x))).size !== 1) return;
  return eligible[0];
}

export function renderAnswer(bound, draft) {
  if (bound.sections) {
    const pick = /^PICK\s+(\d)\s+(\d)\s+(\d)$/u.exec(draft.trim());
    const valid = !!pick && +pick[1] <= bound.options.length && !!bound.choices[pick[2]-1] &&
      (bound.followUps.length ? !!bound.followUps[pick[3]-1] : +pick[3] === 0);
    const extra = valid && bound.options[pick[1]-1];
    const action = valid ? bound.choices[pick[2]-1] : bound.choices[0];
    const followUps = [...bound.followUps];
    if (valid && followUps.length) followUps.unshift(...followUps.splice(pick[3]-1, 1));
    const sections = extra ? [...bound.sections, extra] : bound.sections;
    const report = [bound.headline, ...sections.map(s => s.label + "　" + s.body)].join("\n\n");
    return { text: report + "\n\n" + action, report, sections, headline: bound.headline,
      focus: bound.focus, subjects: bound.subjects, followUps, models: [], action, actionSource: valid ? "agent" : "default",
      exact: valid, question: bound.question, source: bound.source, version: bound.version };
  }
  const selected = bound.choices.find(s => draft.trim().endsWith(s));
  const action = selected ?? bound.choices[0];
  const text = bound.report + "\n\n" + action;
  const clean = s => s.replace(/\s+/gu, "");
  return {
    text, report: bound.report, followUps: bound.followUps, models: bound.models,
    field: bound.field, requested: bound.requested,
    action, actionSource: selected ? "agent" : "default",
    exact: clean(text) === clean(draft),
    question: bound.question, source: bound.source, version: bound.version,
  };
}
