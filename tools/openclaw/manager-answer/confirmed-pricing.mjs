import { randomUUID } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { inspectReceipt } from "./follow-binding.mjs";
import { explicitModels, modelText, requireInput } from "./study-kit.mjs";
import { verify as verifyPortfolio } from "./studies/BA-04-verify.mjs";

// Only the internal scheduler supplies business confirmation. Never decode it
// from chat, a card action, an adapter, a previous answer or a model choice.
const pending = new WeakMap();
const text = value => typeof value === "string" && value.trim() && value.trim() !== "-";
const check = ok => requireInput(ok, "请重新确认试价的原问、完整型号、渠道、版本及业务条件。");
const parameters = new Set(["view", "version", "category_code", "brand", "week", "weeks", "channel",
  "compare_channel", "pricing_trial"]);

function freeze(value) {
  if (!value || typeof value !== "object" || Object.isFrozen(value)) return value;
  Object.freeze(value);
  for (const child of Object.values(value)) freeze(child);
  return value;
}

export async function pricingTicket(prompt, signal, read, confirmation) {
  signal.throwIfAborted();
  const input = structuredClone(confirmation);
  check(input?.question === "PS-03" && text(prompt) && prompt.length <= 1800 && input.prompt === prompt);
  const { scope, request, weekly_version } = input;
  const { category_code, channel, version, week, pricing_trial } = request ?? {};
  check(request?.view === "pricing_ladder" && Object.keys(request).every(k => parameters.has(k)) &&
    category_code === "REFRIGERATOR" && request.weeks === 1 &&
    category_code === scope?.category_code && text(version) && text(weekly_version) &&
    ["平台电商", "专业电商"].includes(channel) && prompt.includes(channel) &&
    (!Object.hasOwn(request, "week") || typeof week === "string" && /^(?:20)?\d\dW\d\d$/u.test(week)));
  const items = pricing_trial?.items, models = explicitModels(prompt);
  check(Array.isArray(items) && [1, 2].includes(items.length) && models.length === items.length && items.every(row =>
    row?.source?.kind === "hypothesis" && row.channel === channel && text(row.sku) &&
    text(row.brand) && row.brand === items[0].brand && text(row.model) && models.includes(modelText(row.model))));

  // An unfiltered BA-04 portfolio is scoped to grant.own. Never use the
  // pricing_ladder response to establish the identities it must prove.
  const args = { view: "portfolio", portfolio_focus: "overview", category_code, channel, version,
    weeks: 1, ...(week && { week }) };
  const task = { id: randomUUID(), tool: "get_market_size", question: "BA-04", args };
  const receipt = await read(task.tool, structuredClone(args), signal);
  signal.throwIfAborted();
  const { data, authorized, verify } = inspectReceipt(task, receipt);
  check(authorized && verify() && same(data.scope, scope) && data.weekly_edition?.version === weekly_version);
  verifyPortfolio(data, { args });
  const markets = new Set();
  const members = items.map(({ sku, model, brand }) => {
    const matches = data.roster.filter(row => text(row.model) && modelText(row.model) === modelText(model));
    check(matches.length === 1 && matches[0].sku === sku && matches[0].brand === brand && matches[0].model === model);
    check(text(matches[0].market));
    markets.add(matches[0].market);
    return { sku, model, brand, role: "own", requested: modelText(model) };
  });
  check(markets.size === 1);
  const ticket = Object.freeze({});
  pending.set(ticket, freeze({ prompt, participants: { question: "PS-03", version, weekly_version,
    scope, request, members } }));
  return ticket;
}

export function consumePricingTicket(ticket, prompt) {
  const entry = pending.get(ticket);
  pending.delete(ticket);
  check(entry && entry.prompt === prompt);
  return entry.participants;
}
