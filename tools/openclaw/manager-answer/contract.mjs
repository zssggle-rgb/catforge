// Use the typed result of the actual tool invocation. Never parse chat text as a report.
import { createHash } from "node:crypto";

const tools = new Map([
  ["CR-05", "analyze_new_competitor_impact"], ["CR-07", "analyze_new_competitor_impact"],
  ["PR-05", "get_sku_profile"], ["CI-04", "get_sku_profile"],
  ["BA-05", "analyze_key_product_performance"], ["CR-06", "compare_products"],
]);

export function candidateKey(text) {
  return createHash("sha256").update(text.trim()).digest("hex");
}

function fromMessage(message) {
  if (!message || message.role !== "toolResult" || message.isError) return;
  const wrapped = message.toolName === "dispatch_action";
  const details = wrapped ? message.details?.result?.details : message.details;
  const data = details?.structuredContent;
  if (details?.isError || message.details?.result?.isError || details?.mcpServer !== "catforge" || !data || data.reply) return;
  const preview = data.status === "choose_model" && data.field === "competitor";
  const question = preview ? "CR-07" : data.question_id;
  const tool = tools.get(question);
  if (!tool || details.mcpTool !== tool) return;
  const expected = "catforge__" + tool;
  if (wrapped ? message.details?.tool?.id !== "mcp:catforge:" + expected : message.toolName !== expected) return;
  const { manager_report: report, next_checks: choices } = data;
  if (typeof report !== "string" || !report.trim() || !Array.isArray(choices) || !choices.length ||
      !choices.every(s => typeof s === "string" && s.startsWith("建议") && !/[\r\n]/.test(s))) return;
  let version = data.version;
  let source = data.analysis_id;
  if (preview) {
    const items = data.options;
    if (!Array.isArray(items) || items.length < 2 || items.length > 5 || !items[0]?.category_code ||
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
  return { question, source, version, report, choices, followUps, models };
}

export function bindAnswer(event) {
  const messages = event.messages;
  if (!Array.isArray(messages)) return;
  const start = messages.findLastIndex(x => x?.role === "user");
  if (start < 0) return;
  const reports = messages.slice(start + 1).map(fromMessage).filter(Boolean);
  if (!reports.length || new Set(reports.map(x => x.version)).size > 1) return;
  // Never guess the target if a turn carries distinct results.
  const primary = reports.filter(x => x.question === "CR-07");
  const eligible = primary.length ? primary : reports;
  if (new Set(eligible.map(x => JSON.stringify(x))).size !== 1) return;
  return eligible[0];
}

export function renderAnswer(bound, draft) {
  const selected = bound.choices.find(s => draft.trim().endsWith(s));
  const action = selected ?? bound.choices[0];
  const text = bound.report + "\n\n" + action;
  const clean = s => s.replace(/\s+/gu, "");
  return {
    text, report: bound.report, followUps: bound.followUps, models: bound.models,
    action, actionSource: selected ? "agent" : "default",
    exact: clean(text) === clean(draft),
    question: bound.question, source: bound.source, version: bound.version,
  };
}
