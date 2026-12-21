import { randomUUID } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { inspectReceipt } from "./follow-binding.mjs";
import { checkNamedBrands, explicitModels, hasUnresolvedVariant, modelText, requireInput } from "./study-kit.mjs";
import { verify as verifyPortfolio } from "./studies/BA-04-verify.mjs";

// Only the internal scheduler supplies business confirmation. Never decode it
// from chat, a card action, an adapter, a previous answer or a model choice.
const pending = new WeakMap();
const text = value => typeof value === "string" && value.trim() && value.trim() !== "-";
const check = ok => requireInput(ok, "请重新确认试算或选款的原问、对象、渠道、版本及业务条件。");
const parameters = new Set(["view", "version", "category_code", "brand", "week", "weeks", "channel",
  "compare_channel", "pricing_trial"]);

function freeze(value) {
  if (!value || typeof value !== "object" || Object.isFrozen(value)) return value;
  Object.freeze(value);
  for (const child of Object.values(value)) freeze(child);
  return value;
}

async function portfolio(prompt, signal, read, input) {
  const { scope, request, weekly_version } = input;
  const { category_code, channel, version, week, weeks } = request;
  check(text(prompt) && prompt.length <= 1800 && input.prompt === prompt && text(category_code) &&
    category_code === scope?.category_code && text(version) && text(weekly_version) &&
    ["平台电商", "专业电商"].includes(channel) && prompt.includes(channel));

  // An unfiltered BA-04 portfolio is scoped to grant.own. Never use the
  // downstream response to establish the identities it must prove.
  const args = { view: "portfolio", portfolio_focus: "overview", category_code, channel, version,
    weeks, ...(week && { week }) };
  const task = { id: randomUUID(), tool: "get_market_size", question: "BA-04", args };
  const receipt = await read(task.tool, structuredClone(args), signal);
  signal.throwIfAborted();
  const { data, authorized, verify } = inspectReceipt(task, receipt);
  check(authorized && verify() && same(data.scope, scope) && data.weekly_edition?.version === weekly_version);
  verifyPortfolio(data, { args });
  return data;
}

function issue(input, selection) {
  const { prompt, scope, question, request, weekly_version } = input;
  const ticket = Object.freeze({});
  pending.set(ticket, freeze({ prompt, participants: { question, version: request.version, weekly_version,
    scope, request, ...selection } }));
  return ticket;
}

export async function pricingTicket(prompt, signal, read, confirmation) {
  signal.throwIfAborted();
  const input = structuredClone(confirmation);
  check(input?.question === "PS-03" && input.request?.view === "pricing_ladder" && text(prompt) && prompt.length <= 1800);
  const { request } = input, { week, channel } = request;
  check(Object.keys(request).every(k => parameters.has(k)) &&
    request.category_code === "REFRIGERATOR" && request.weeks === 1 &&
    (!Object.hasOwn(request, "week") || typeof week === "string" && /^(?:20)?\d\dW\d\d$/u.test(week)));
  const items = request.pricing_trial?.items, models = explicitModels(prompt);
  check(Array.isArray(items) && [1, 2].includes(items.length) && models.length === items.length && items.every(row =>
    row?.source?.kind === "hypothesis" && row.channel === channel && text(row.sku) &&
    text(row.brand) && row.brand === items[0].brand && text(row.model) && models.includes(modelText(row.model))));
  const data = await portfolio(prompt, signal, read, input);
  const markets = new Set();
  const members = items.map(({ sku, model, brand }) => {
    const matches = data.roster.filter(row => text(row.model) && modelText(row.model) === modelText(model));
    check(matches.length === 1 && matches[0].sku === sku && matches[0].brand === brand && matches[0].model === model);
    check(text(matches[0].market));
    markets.add(matches[0].market);
    return { sku, model, brand, role: "own", requested: modelText(model) };
  });
  check(markets.size === 1);
  return issue(input, { members });
}

export async function promotionTicket(prompt, signal, read, confirmation) {
  signal.throwIfAborted();
  const input = structuredClone(confirmation);
  check(input?.question === "PS-02" && input.request?.view === "promotion_plan" && text(prompt) && prompt.length <= 1800);
  const { request } = input;
  const selection = Object.hasOwn(request, "promotion_selection");
  const field = selection ? "promotion_selection" : "promotion_brief";
  check(request.weeks === 4 && Object.keys(request).every(key =>
    ["view", "category_code", "channel", "version", "weeks", field].includes(key)));
  const models = new Set(explicitModels(prompt));
  if (selection) {
    const { brand, objective } = request.promotion_selection ?? {};
    check(!models.size && text(brand) && prompt.includes(brand) && ["traffic", "inventory", "volume"].includes(objective));
    const data = await portfolio(prompt, signal, read, input);
    const roster = data.roster.filter(row => row.brand === brand).map(({ sku, model, brand }) => ({ sku, model, brand }));
    check(roster.length);
    return issue(input, { roster, weeks: data.windows.current, members: [] });
  }

  const items = request.promotion_brief?.items;
  check(Array.isArray(items) && items.length >= 1 && items.length <= 5);
  const skus = new Set(items.flatMap(row => row?.sibling == null ? [row?.sku] : [row.sku, row.sibling]));
  check(models.size === skus.size && [...skus].every(text));
  const data = await portfolio(prompt, signal, read, input);
  const members = [...skus].map(sku => {
    const row = data.roster.find(m => m.sku === sku);
    check(row && text(row.model) && text(row.brand) && models.has(modelText(row.model)));
    const requested = modelText(row.model);
    check(data.roster.filter(m => text(m.model) && modelText(m.model) === requested).length === 1);
    return { sku, model: row.model, brand: row.brand, role: "own", requested };
  });
  return issue(input, { members, weeks: data.windows.current });
}

// A single removal selects one row from the complete review locally. A
// simultaneous removal has its own request and must never be split up.
export async function portfolioTicket(prompt, signal, read, confirmation) {
  signal.throwIfAborted();
  const input = structuredClone(confirmation);
  check(input?.question === "PI-03" && input.request?.view === "portfolio_plan" &&
    Object.getPrototypeOf(input) === Object.prototype && Object.getPrototypeOf(input.request) === Object.prototype &&
    text(prompt) && prompt.length <= 1800 && !hasUnresolvedVariant(prompt));
  const { request } = input;
  const joint = Object.hasOwn(request, "portfolio_trial");
  check(Object.hasOwn(input, "remove_skus") !== joint && Object.keys(input).every(key =>
    ["question", "prompt", "scope", "weekly_version", "request", "remove_skus"].includes(key)));
  check(request.weeks === 4 && Object.keys(request).every(key =>
    ["category_code", "version", "view", "channel", "weeks", "brand", "market", "portfolio_trial"].includes(key)));
  for (const key of ["brand", "market"]) {
    if (Object.hasOwn(request, key)) check(text(request[key]) && prompt.includes(request[key]));
  }
  if (joint) check(request.portfolio_trial && Object.getPrototypeOf(request.portfolio_trial) === Object.prototype &&
    Object.keys(request.portfolio_trial).length === 1);
  const skus = joint ? request.portfolio_trial.remove_skus : input.remove_skus;
  const models = explicitModels(prompt);
  check(Array.isArray(skus) && (joint ? skus.length >= 2 : skus.length === 1) &&
    models.length === skus.length && new Set(models).size === models.length &&
    new Set(skus).size === skus.length && Object.keys(skus).length === skus.length && [...skus].every(text));

  const data = await portfolio(prompt, signal, read, input);
  const roster = data.roster.filter(row => (!request.brand || row.brand === request.brand) &&
    (!request.market || row.market === request.market));
  const members = models.map(requested => {
    // Resolve before narrowing. A scope filter must not hide a duplicate.
    const matches = data.roster.filter(row => text(row.model) && modelText(row.model) === requested);
    check(matches.length === 1 && roster.includes(matches[0]));
    const { sku, model, brand } = matches[0];
    check(skus.includes(sku) && text(brand));
    return { sku, model, brand, role: "own", requested };
  });
  checkNamedBrands(prompt, new Map(members.map(m => [m.model, m.brand + " " + m.model])));
  return issue(input, { members, roster, windows: data.windows, weeks: data.windows.current,
    ...(!joint && { remove_skus: skus }) });
}

export function consumePricingTicket(ticket, prompt) {
  const entry = pending.get(ticket);
  pending.delete(ticket);
  check(entry && entry.prompt === prompt);
  return entry.participants;
}
