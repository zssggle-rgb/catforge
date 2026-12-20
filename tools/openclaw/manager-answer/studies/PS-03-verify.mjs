import { createHash } from "node:crypto";
import { isDeepStrictEqual as equal } from "node:util";
import { requireInput } from "../study-kit.mjs";
import { checkParticipants } from "../study-participants.mjs";
import { monday } from "./CI-03-verify.mjs";

function check(ok) {
  if (!ok) throw Error("价格体系的名单、价序、试算或原始引用不符。");
}
const text = s => typeof s === "string" && !!s.trim() && s.trim() !== "-";
const compare = (a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b));
const sameSet = (a, b) => Array.isArray(a) && equal([...a].sort(compare), [...b].sort(compare)) &&
  new Set(a).size === a.length;

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (!value || typeof value !== "object") return JSON.stringify(value);
  return "{" + Object.keys(value).sort(compare).map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
}

// Writer hashes PricingInput without version or session fields. The second
// check against the authorized request is independent of the report hash.
function identity(data, args) {
  const {summary, pricing_ladder, pricing_review, report, provenance, follow_ups} = data;
  const query = {category_code: args.category_code, channel: args.channel, view: "pricing_ladder",
    displayed_summary: null, market: null, fields: [], operation: "intersection", coverage: "all",
    week: args.week ?? null, weeks: 1, compare_week: null, dimension: "market", offset: 0, limit: 5,
    brand: args.brand ?? null, ...(args.compare_channel && {compare_channel: args.compare_channel}),
    ...(args.pricing_trial && {pricing_trial: args.pricing_trial})};
  const original = ["suggestions-v1", "PricingLadderData", {summary, pricing_ladder, pricing_review},
    query, report, follow_ups, provenance.evidence];
  check(data.schema_version === "1.2" && !data.reply && data.generation === "rules" &&
    equal(data.gaps, pricing_review.limitations) && data.gaps.length &&
    data.analysis_id === createHash("sha256").update(canonical(original)).digest("hex"));
}

function fixed(value, digits = 4) {
  const parts = typeof value === "string" && /^(\d{1,26})(?:\.(\d+))?$/u.exec(value);
  check(parts && (parts[2]?.length ?? 0) <= digits);
  return BigInt(parts[1] + (parts[2] ?? "").padEnd(digits, "0"));
}
const cents = v => fixed(v, 2);
function hand(row, omit) {
  if (row.candidate_cny) return cents(omit === null ? row.basis_cny : row.candidate_cny);
  let amount = cents(row.basis_cny);
  const scale = 100000000n;
  for (const [i, term] of row.discounts.entries()) {
    if (i === omit) continue;
    if (term.kind === "amount") amount -= cents(term.value);
    else {
      const rate = fixed(term.value, 8);
      amount = (amount * (term.kind === "discount" ? rate : scale - rate) + scale / 2n) / scale;
    }
  }
  return amount;
}

export function validateTrial({items}) {
  try {
    check(items.length >= 1 && items.length <= 2);
    for (const row of items) {
      check(row.source.kind === "hypothesis" && !row.valid_from.startsWith("0000-") &&
        !row.valid_until.startsWith("0000-") && (!row.discounts || row.discounts.length <= 3 &&
        new Set(row.discounts.map(d => d.condition)).size === row.discounts.length &&
        row.discounts.every(d => text(d.condition) && [...d.condition].length <= 128)) && hand(row) > 0n);
    }
    if (items.length === 2) {
      const high = items.find(r => r.role === "upper"), low = items.find(r => r.role === "lower");
      check(high.brand === low.brand && high.valid_from === low.valid_from && high.valid_until === low.valid_until &&
        cents(high.basis_cny) > cents(low.basis_cny));
    }
  } catch {
    requireInput(false, "请核对同品牌、相同有效期的试价假设，确认原价序、到手价和可叠加条件。");
  }
}

// An observed price is an exact ratio of ledger values. Compare cross
// products, including for sub-cent gaps. Decimals in the report are displays.
function transaction(row, sku, week, channel, price) {
  if (row === null) {
    check(price === null);
    return null;
  }
  check(channel && row.sku === sku && row.week === week && row.channel === channel &&
    text(row.source) && text(row.evidence_id));
  const n = row.amount === null ? null : fixed(row.amount), d = row.quantity === null ? null : fixed(row.quantity);
  if (!n || !d) {
    check(price === null);
    return null;
  }
  const ratio = {n, d};
  display(price, ratio);
  return ratio;
}

const subtract = (a, b) => ({n: a.n * b.d - b.n * a.d, d: a.d * b.d});
function display(value, exact) {
  if (!exact) return check(value === null);
  const v = Number(exact.n) / Number(exact.d);
  check(text(value) && Number.isFinite(Number(value)) &&
    Math.abs(Number(value) - v) <= Math.abs(v) * 1e-14 && Math.sign(Number(value)) === Math.sign(v));
}

function totals(row, members) {
  const tx = members.map(m => m.transaction).filter(Boolean);
  check(row.expected_cells === members.length && row.observed_cells === tx.length && row.observed_skus === tx.length);
  for (const [key, field] of [["quantity", "units"], ["amount", "revenue"]]) {
    const observed = tx.filter(t => t[key] !== null);
    check(row[field + "_cells"] === observed.length && (observed.length ?
      fixed(row[field]) === observed.reduce((v, t) => v + fixed(t[key]), 0n) : row[field] === null));
  }
}

function ledger(d, review) {
  const members = Object.values(d.members), own = members.filter(m => m.in_brand_scope);
  const current = new Map(), other = new Map(), missing = {};
  for (const [sku, m] of Object.entries(d.members)) {
    check(m.sku === sku && text(m.model) && ["own", "competitor"].includes(m.role) &&
      m.in_brand_scope === (m.role === "own" && (!d.brand || m.brand === d.brand)) &&
      (!m.series || m.series_evidence_ids.length && m.series_evidence_ids.every(text)) &&
      m.pairs.every(p => p.question_nodes.length && p.question_nodes.every(text)));
    const t = m.transaction;
    const a = transaction(t, sku, d.week, d.channel, m.price_cny);
    const b = transaction(m.compare_transaction, sku, d.week, d.compare_channel, m.compare_price_cny);
    if (a) current.set(sku, a);
    if (b) other.set(sku, b);
    check((m.channel_gap_cny === null) === (!a || !b));
    if (!m.band) missing[sku] = !t || t.quantity === null || t.amount === null ? "missing" :
      !fixed(t.quantity) ? "zero_units" : !fixed(t.amount) ? "zero_revenue" : !m.market ? "unknown_market" : "no_band";
  }
  check(own.length && equal(missing, review.missing_price) && sameSet(d.unknown_band, Object.keys(missing)) &&
    sameSet(d.unknown_market, members.filter(m => !m.market).map(m => m.sku)) &&
    sameSet(d.own_unknown_series, own.filter(m => !m.series).map(m => m.sku)) &&
    sameSet(d.own_unpaired_prices, own.filter(m => m.channel_gap_cny === null).map(m => m.sku)));
  totals(d.market_observed, members);
  totals(d.portfolio_observed, own);
  check(review.bands_available === !!d.tiers.length &&
    sameSet(d.tiers.flatMap(t => t.market_members), members.filter(m => m.band).map(m => m.sku)));
  for (const tier of d.tiers) {
    const group = tier.market_members.map(k => d.members[k]);
    for (const m of group) {
      const p = current.get(m.sku);
      check(m.band === tier.band && m.market === tier.market && p &&
        (tier.lower_cny === null || p.n >= BigInt(tier.lower_cny) * p.d) &&
        (tier.upper_cny === null || p.n < BigInt(tier.upper_cny) * p.d));
    }
    totals(tier.observed_market, group);
    check(sameSet(tier.selected_own, group.filter(m => m.in_brand_scope).map(m => m.sku)));
  }
  check(equal(review.vacancies.map(v => v.tier),
    d.tiers.flatMap((t, i) => t.selected_own.length ? [] : [i])));
  return {current, other, own};
}

function groups(d, {current, own}) {
  const expected = [];
  for (const bySeries of [true, false]) {
    const rows = bySeries ? d.series_ranges : d.brand_market_ranges;
    const pool = own.filter(m => m.band && m.brand && (!bySeries || m.series));
    check(sameSet(rows.flatMap(r => r.priced_skus), pool.map(m => m.sku)));
    const keys = new Set();
    for (const row of rows) {
      const key = JSON.stringify([row.brand, row.market, row.series]);
      check(!keys.has(key) && row.priced_skus.length);
      keys.add(key);
      let prev;
      for (const sku of row.priced_skus) {
        const m = d.members[sku];
        check(m.brand === row.brand && m.market === row.market && (bySeries ? m.series : null) === row.series);
        if (prev) {
          const gap = subtract(current.get(sku), current.get(prev.sku)).n;
          check(gap > 0n || !gap && compare(prev.sku, sku) < 0);
          if (bySeries || !(prev.series && m.series)) expected.push([prev.sku, sku, row.series]);
        }
        prev = m;
      }
      check(row.lowest_observed_cny === d.members[row.priced_skus[0]].price_cny &&
        row.highest_observed_cny === prev.price_cny);
    }
  }
  check(equal(d.adjacent.map(p => [p.lower_sku, p.upper_sku, p.series]), expected));
}

const cash = n => ({n, d: 100n});
const key = (low, high) => JSON.stringify([low, high]);
function verifyPair(pair, before, after, d) {
  const {lower_sku: low, upper_sku: high} = pair;
  const gap = subtract(before.get(high), before.get(low));
  const next = after.has(high) && after.has(low) ? subtract(after.get(high), after.get(low)) : null;
  display(pair.before_gap_cny, gap);
  display(pair.after_gap_cny, next);
  const delta = next && subtract(next, gap).n;
  check(gap.n >= 0n && pair.status === (!gap.n ? "base_tie" : !next ? "unknown" : next.n < 0n ? "reversed" :
    !next.n ? "tied" : delta < 0n ? "narrowed" : !delta ? "unchanged" : "widened"));
  const a = d.members[low], b = d.members[high];
  check(fixed(pair.revenue_cny) === fixed(a.transaction.amount) + fixed(b.transaction.amount));
  const links = m => new Set(m.pairs.map(p => JSON.stringify([p.value, p.need])));
  const left = links(a), right = links(b);
  check(sameSet(pair.shared.map(p => JSON.stringify(p)), [...right].filter(p => left.has(p))) &&
    sameSet(pair.upper_only.map(p => JSON.stringify(p)), left.size ? [...right].filter(p => !left.has(p)) : []));
}

function pricing(d, r, args, {own, current}) {
  const items = args.pricing_trial?.items ?? [];
  check(sameSet(r.items.map(m => m.sku), items.map(m => m.sku)));
  const rows = r.comparisons.filter(row => row.basis === "trial");
  if (!items.length) return check(!rows.length && !r.withdrawals.length);
  validateTrial(args.pricing_trial);
  const market = d.members[items[0].sku].market;
  for (const item of items) {
    const m = d.members[item.sku];
    const {before_cny, after_cny, ...echo} = r.items.find(row => row.sku === item.sku);
    check(m.in_brand_scope && m.brand === item.brand && m.model === item.model && market && m.market === market &&
      equal(echo, item) && cents(before_cny) === cents(item.basis_cny) && cents(after_cny) === hand(item));
  }
  if (items.some(m => !d.members[m.sku].band)) return check(!rows.length && !r.withdrawals.length);
  const pool = own.filter(m => m.band && m.brand === items[0].brand && m.market === market);
  const before = new Map(pool.map(m => [m.sku, current.get(m.sku)]));
  const expected = new Set();
  for (const m of items) before.set(m.sku, cash(cents(m.basis_cny)));
  for (const item of items) {
    let supported = false;
    for (const [sku, value] of before) {
      if (sku === item.sku) continue;
      const gap = subtract(before.get(item.sku), value).n;
      if (item.role === "upper" ? gap > 0n : gap < 0n) supported = true;
      expected.add(gap > 0n || !gap && compare(sku, item.sku) < 0 ? key(sku, item.sku) : key(item.sku, sku));
    }
    check(supported);
  }
  function audit(comparisons, removed) {
    const after = new Map(before);
    if (removed) check(sameSet(Object.keys(removed.prices_cny), items.map(m => m.sku)));
    for (const m of items) {
      const amount = hand(m, m.sku === removed?.removed_sku ? removed.removed_term : undefined);
      if (removed) check(amount === cents(removed.prices_cny[m.sku]));
      after.set(m.sku, cash(amount));
    }
    check(sameSet(comparisons.map(p => key(p.lower_sku, p.upper_sku)), expected));
    for (const row of comparisons) {
      check(row.basis === "trial" && row.adjacent_index === null);
      verifyPair(row, before, after, d);
    }
  }
  audit(rows);
  const steps = items.flatMap(m => m.discounts?.map((_, i) => key(m.sku, i)) ?? [key(m.sku, null)]);
  check(sameSet(r.withdrawals.map(s => key(s.removed_sku, s.removed_term)), steps));
  for (const step of r.withdrawals) audit(step.comparisons, step);
}

function risks(d, r, book) {
  const indexes = new Set(d.adjacent.keys()), skus = new Set();
  const statuses = ["reversed", "tied", "narrowed", "base_tie", "unknown", "unchanged", "widened"];
  let last = -1, revenue;
  for (const pair of r.comparisons) {
    const index = statuses.indexOf(pair.status);
    const rank = (index > 2 ? 40 : index === 2 ? 20 : 0) + (pair.basis === "trial" ? 0 : 10) + index;
    check(index >= 0 && rank >= last && (rank !== last || fixed(pair.revenue_cny) <= revenue));
    last = rank;
    revenue = fixed(pair.revenue_cny);
    if (pair.basis !== "trial") {
      check(pair.basis === "channel" && indexes.delete(pair.adjacent_index));
      const p = d.adjacent[pair.adjacent_index];
      check(pair.lower_sku === p.lower_sku && pair.upper_sku === p.upper_sku);
      verifyPair(pair, book.current, book.other, d);
    }
    if (index <= 2) skus.add(pair.lower_sku).add(pair.upper_sku);
  }
  check(!indexes.size && sameSet(r.risk_skus, skus) && (skus.size ?
    fixed(r.risk_revenue_cny) === [...skus].reduce((v, k) => v + fixed(d.members[k].transaction.amount), 0n) :
    r.risk_revenue_cny === null));
}

const member = sku => "/pricing_ladder/members/" + sku.replaceAll("~", "~0").replaceAll("/", "~1");
export function namedPrice(data, sku) {
  const path = member(sku);
  const receipt = data.provenance.evidence.find(e => e.source === "本品成交" && e.field_path === path);
  return data.report.findings.find(row => row.label === "本品成交" && equal(row.evidence_refs, [receipt?.evidence_id]));
}

function evidence(data, r) {
  const receipts = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  const summary = data.report.findings.filter(row => row.label !== "本品成交");
  const labels = new Map(summary.map(row => [row.label, row]));
  for (const row of data.report.findings) {
    const refs = row.evidence_refs.map(k => receipts.get(k));
    check(refs.length && refs.every(e => e.source === row.label && e.excerpt === row.detail));
    const includes = p => refs.some(e => e.field_path === p);
    if (["优先核价", "另一组对照"].includes(row.label)) {
      const i = row.label === "优先核价" ? 0 : r.comparisons.findIndex(p => p.status !== r.comparisons[0].status);
      const p = r.comparisons[i];
      check(includes("/pricing_review/comparisons/" + i) && includes(member(p.lower_sku)) &&
        includes(member(p.upper_sku)) && includes(p.basis === "trial" ? "/pricing_review/items" :
          "/pricing_ladder/adjacent/" + p.adjacent_index));
    }
    if (row.label === "撤回试算") check(includes("/pricing_review/withdrawals") &&
      includes("/pricing_review/items") && r.items.every(i => includes(member(i.sku))));
  }
  check(labels.size === summary.length && labels.has("核价覆盖") &&
    labels.has("优先核价") === !!r.comparisons.length && labels.has("撤回试算") === !!r.items.length);
  const expected = [r.comparisons.length ? "优先核价" : "核价条件", "价值依据", r.items.length ? "撤回试算" : "核价条件"];
  check(data.follow_ups.length === expected.length && data.follow_ups.every((q, i) => {
    const row = labels.get(expected[i]);
    const short = row.label === "撤回试算" && [...row.detail].length > 1200 && q.answer.startsWith("仅列首项撤回。");
    return (row.detail === q.answer || short) && equal(row.evidence_refs, q.evidence_refs);
  }));
}

export function verify(data, ctx) {
  const {args, participants: auth} = ctx, {pricing_ladder: d, pricing_review: r} = data;
  check(args.view === "pricing_ladder" && args.category_code === "REFRIGERATOR" && args.weeks === 1 &&
    d.question_id === "PS-03" && d.method_version === "1.0" && r.method_version === "1.0" &&
    equal(d.source_methods, {"MR-04": "1.0", "BA-04": "1.0", "PR-04": "1.0"}) &&
    d.scope.category_code === args.category_code && d.scope.snapshot === data.provenance.snapshot_id &&
    data.version === d.version && d.version === r.version && (!args.version || args.version === data.version) &&
    r.weekly_version === d.weekly_edition.version && data.provenance.weekly_version === r.weekly_version &&
    d.brand === (args.brand ?? null) && d.channel === args.channel && r.channel === args.channel &&
    d.compare_channel === (args.compare_channel ?? null) && r.compare_channel === d.compare_channel);
  const weeks = d.weekly_edition.weeks.map(monday);
  check(weeks.every(Number.isFinite) && weeks.length === new Set(weeks).size &&
    d.weekly_edition.weeks.includes(d.week) && d.week === r.week &&
    monday(d.week) === (args.week ? monday(args.week) : Math.max(...weeks)));
  if (auth || args.pricing_trial || ctx.models?.length) {
    check(auth && auth.version === args.version && auth.weekly_version === r.weekly_version && equal(auth.scope, d.scope));
    checkParticipants("PS-03", args, ctx);
    for (const m of auth.members) {
      const member = d.members[m.sku];
      check(member.in_brand_scope && member.brand === m.brand && member.model === m.model &&
        (args.pricing_trial || namedPrice(data, m.sku)?.detail.includes(member.model)));
    }
  }
  const book = ledger(d, r);
  groups(d, book);
  pricing(d, r, args, book);
  risks(d, r, book);
  evidence(data, r);
  identity(data, args);
  return true;
}
