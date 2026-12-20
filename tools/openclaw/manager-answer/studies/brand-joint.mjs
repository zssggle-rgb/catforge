import { isDeepStrictEqual as equal } from "node:util";
import { requireInput } from "../study-kit.mjs";
import { literalBrand, timing } from "./MR-01.mjs";
import { monday, weekMs } from "./MR-05-verify.mjs";
import { marketName } from "./market-scope.mjs";

const audience = /(?:重点|主要)?(?:服务|面向|针对|适合)(?:的)?(?:谁|哪(?:些|类|种|几类)(?:人群|客群|消费者|用户|家庭|人))/u;
const value = /有?哪些(?:核心)?(?:产品)?价值(?:既有产品又有|有(?:产品(?:和|及|与|、))?)(?:成交|销售额|销额)(?:的)?(?:支撑|支持|证据|依据)?/u;
const markets = /(?:哪些|哪个|哪几个)(?:细分|基础)?市场(?:最|更)?(?:要|应|值得|应该|需要)?(?:先|优先|重点)?(?:关注|看|核查|复核)/u;
const peer = /(?:与|和|跟|同)(?!成交|销额|销售额)([^，,、；;。？?！!]{1,36}?)(?:相比|对比|比较|比一比|比(?=[，,、；;。？?！!]|哪些市场))/gu;
const general = /^(?:主要|头部|核心|重点)?(?:竞争)?(?:对手|竞品|竞争品牌)$/u;
const hint = "请指定一个焦点主品牌和品类，成交可限定一个渠道、基础市场及周窗。对手请给一个不同的登记主品牌全名。";

export function brandJoint({prompt, models}) {
  if (models.length) return false;
  const text = prompt.replace(marketName, " ").replace(/\s+/gu, "");
  if (!value.test(text)) return false;
  if (audience.test(text) || markets.test(text)) return true;
  // A single brand-value question may have an explicit channel, week or
  // comparison added on a subsequent turn. Category-wide PR-03 stays intact.
  const single = text.replace(peer, "").replace(/(?:只看|在)?(?:专业|平台)电商[上里中]?的?/gu, "")
    .replace(periods, "").replace(/[，,、；;。？?！!]/gu, "").trim();
  const brand = single.match(/^([\p{Script=Han}A-Za-z]{2,12})(?:冰箱|电视|洗衣机|空调|油烟机|电热水器|冰柜|彩电)哪些(?:产品)?价值有产品和成交支撑$/u)?.[1];
  return !!brand && literalBrand(brand) && !/^(?:看|请|分析|目前|最近|现在|哪些|所有|整个|各种|各类|家用|近|在)/u.test(brand);
}

const periods = /(?:截至)?(?:20)?\d\dW\d\d(?:(?:对比|比)(?:20)?\d\dW\d\d)?|(?:最近|近|过去)?(?:[一二两三四五六七八九十]{1,2}|\d+)周/giu;

function exactBrand(text) {
  requireInput(/^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z\d-]{1,31}$/u.test(text) &&
    !/对手|竞品|竞争|其他|比较|[和与及或]|顾客|价值|主要|服务|实际|买家|冰箱|行动|用户|增长|成交/u.test(text), hint);
  requireInput(literalBrand(text), hint);

  return text;
}

export function brandJointArgs(ctx) {
  const {prompt, models, category, channels, channel, dimension} = ctx;
  requireInput(!models.length && category && !dimension && channels.length <= 1, hint);
  const names = [...prompt.matchAll(marketName)].map(m => m[1].trim());
  const core = prompt.replace(marketName, "，").replace(/\s+/gu, "");
  const peers = [...core.matchAll(peer)];
  const who = peers[0]?.[1];
  const rival = who && !general.test(who) ?
    exactBrand(who.replace(/^(?:主要|核心|重点)?(?:竞争对手|竞品|对手|竞争品牌)/u, "")) : undefined;
  requireInput(peers.length <= 1 && names.length <= 1 && names.every(Boolean) &&
    !/只看(?!平台电商|专业电商)|不看|仅看|只要|仅限|除了|排除|否定|实际|真实|买家|意图|策略|配置|价格|价带|同档|补贴|份额|未归|认知|为啥|为什么|投放|销量|别看/u.test(core), hint);
  // Each recognized clause is consumed once. An unconsumed restriction,
  // second brand or second request cannot turn into an unfiltered query.
  const scope = core.replace(peer, "，").replace(audience, "，").replace(value, "，").replace(markets, "，")
    .replace(/(?:只看|在)?(?:专业|平台)电商(?:上|里|中)?的?/gu, "，")
    .replace(periods, "，")
    .replace(/^(?:请问|请|帮我|看看|看下|分析一下|[，,、；;。？?！!])+/u, "")
    .replace(/[，,、；;。？?！!]+/gu, "，").replace(/，$/u, "");
  const match = scope.match(/^(?:在)?(冰箱|空调|彩电|电视|电热水器|油烟机|冰柜|洗衣机)(?:品类|市场)?(?:中|里|内)?，?([^，]+)$/u)
    ?? scope.match(/^([^，]+?)(?:在)?(冰箱|空调|彩电|电视|电热水器|油烟机|冰柜|洗衣机)(?:品类|市场)?(?:中|里|内)?$/u);
  requireInput(match && (core.match(/(?:专业|平台)电商/gu) ?? []).length <= 1, hint);
  const focus = /^(?:在)?(?:冰箱|空调|彩电|电视|电热水器|油烟机|冰柜|洗衣机)/u.test(scope) ? match[2] : match[1];
  const brand = exactBrand(focus.replace(/^(.{2,})的$/u, "$1"));
  requireInput(!rival || rival.normalize("NFKC").toLowerCase() !== brand.normalize("NFKC").toLowerCase(), hint);
  const parsed = timing((core.match(periods) ?? []).join("，"));

  return {category_code: category, brand, profile_type: "consumer_audience", limit: 5, joint: true,
    weeks: parsed.weeks, ...(parsed.week && {week: parsed.week}), ...(parsed.compare_week && {compare_week: parsed.compare_week}),
    ...(channel && {channel}), ...(names.length && {market: names[0]}), ...(rival && {compare_brand: rival})};
}

// A literal reply is accepted only after a delivered joint card in this chat.
// Re-plan the entire prompt. Never concatenate a new name with the old focus.
export function continueBrand(prior, text, change) {
  if (prior?.question !== "CI-01" || prior.models.length || !brandJoint({prompt: prior.prompt, models: []})) return;
  const update = text.match(/^(?:比较|对比|竞争)?(?:对手|竞品)(?:是|为|换成|改为|[:：])\s*([\p{Script=Han}A-Za-z\d-]{2,32})[。？?]?$/u);
  if (!change && !update) return;
  const original = prior.prompt.replace(/\s+/gu, "");
  const transform = s => {
    if (change) return s.replace(/(?:只看|在)?(?:专业|平台)电商(?:上|里|中)?的?/gu, "，");
    return s.replace(peer, "，");
  };
  let from = 0, body = "";
  for (const m of original.matchAll(marketName)) {
    body += transform(original.slice(from, m.index)) + m[0];
    from = m.index + m[0].length;
  }
  body += transform(original.slice(from));
  return (change ? "只看" + change[1] : "与" + update[1] + "相比") + "，" + body;
}

const check = ok => { if (!ok) throw Error("品牌联合回执的对象、期间、分母或引用不一致。"); };
const named = s => typeof s === "string" && s.trim();
const digest = s => /^[a-f0-9]{64}$/u.test(s);
const subset = (list, roster) => new Set(list).size === list.length && list.every(s => roster.has(s));
const pct = (value, total) => value == null || !(+total > 0) ? null : 100 * Number(value) / Number(total);
const near = (value, expected) => expected === null ? value === null :
  value !== null && Number.isFinite(+value) && Math.abs(+value - expected) < 1e-8;

function support(row, roster, weeks) {
  const t = row.totals;
  check(subset(row.skus, roster) && digest(row.evidence_sha256) && t.expected_cells === row.skus.length * weeks &&
    t.expected_cells >= t.observed_cells && t.observed_cells >= t.revenue_cells && t.observed_cells >= t.units_cells &&
    (t.revenue === null) === !t.revenue_cells && (t.units === null) === !t.units_cells &&
    row.reported <= row.skus.length && row.reported <= t.revenue_cells && row.positive <= row.reported &&
    !!row.positive === (+t.revenue > 0));
  return new Set(row.skus);
}

function verifyRange(range, data, roster) {
  const weeks = data.joint.windows.current.length;
  const allowed = support(range.brand, roster, weeks);
  const union = support(range.union, allowed, weeks);
  const members = new Set();
  const codes = new Set();
  const top = data.coverage_comparison.groups[0];
  const group = data.brand_audience.audiences[top?.group_index];
  for (const row of range.values) {
    check(!codes.has(row.code) && named(row.title));
    codes.add(row.code);
    const related = support(row.related, allowed, weeks);
    for (const sku of related) members.add(sku);
    const linked = support(row.same_question, related, weeks);
    check(related.size && near(row.structure_pct, pct(row.related.totals.revenue, range.brand.totals.revenue)));
    const ex = row.example;
    check(!!linked.size === !!ex);
    if (!ex) continue;
    check(linked.has(ex.sku) && ex.audience === top.code && [...linked].every(s => group.skus.includes(s)) &&
      ex.audience_sources.length && [ex.question_node, ex.point_node, ex.value_source, ex.quote, ex.solution].every(named));
    if (Object.hasOwn(data.brand_audience.members, ex.sku)) {
      check(data.brand_audience.members[ex.sku].product.model === ex.model && group.cases.some(c =>
        c.sku === ex.sku && c.question_node === ex.question_node && equal(c.audience.source_ids, ex.audience_sources)));
    }
  }
  check(equal(union, members) && range.revenue_leaders.every(c => codes.has(c)));
  for (const t of range.trials) {
    check(allowed.has(t.removed) && (!t.first_code || codes.has(t.first_code)) &&
      near(t.structure_pct, pct(t.revenue, t.brand_revenue)) &&
      t.remaining === range.values[0].related.skus.filter(s => s !== t.removed).length);
  }
}

function verifyOriginals(j, args) {
  const keys = ["CI-01"];
  if (j.mapped !== null) keys.push("PR-01");
  if (j.channels.length) keys.push("MR-01", "MR-02");
  if (j.peer_status === "available") keys.push("CR-01", "MR-01");
  check(equal(j.sources.map(s => s.question), keys));
  for (const [i, s] of j.sources.entries()) {
    const a = s.arguments;
    check(digest(s.analysis_id) && a.brand === (i >= 4 ? j.compare_brand : j.brand) &&
      a.category_code === args.category_code && a.version === j.version);
    if (i === 0) check(s.tool === "get_brand_profile" && !a.joint && s.path === "/coverage_comparison" &&
      a.offset === (args.offset ?? 0) && a.limit === (args.limit ?? 5));
    else {
      check(a.weeks === args.weeks && a.week === (args.week ?? null) && a.compare_week === (args.compare_week ?? null));
      if (s.question === "PR-01") check(s.tool === "get_product_value_map" && a.view === "solutions" && s.path === "/value_breadth");
      else check(s.tool === "get_market_size" && a.market === j.market && a.channel === j.channel &&
        (s.question === "MR-01" ? a.brand_landscape && a.brand_comparison && s.path === "/landscape/lines" :
          s.question === "CR-01" ? a.view === "competitor_profile" && s.path === "/layout_comparison" :
          a.view === "opportunity" && a.opportunity_review && s.path === "/review/entries"));
    }
  }
}

export function jointRows(data, args, paths) {
  const j = data.joint;
  check(args.joint === true && j.method_version === "1.0" && j.brand === data.brand_audience.brand &&
    j.version === data.version && j.market === (args.market ?? null) && j.channel === (args.channel ?? null) &&
    j.compare_brand === (args.compare_brand ?? null) && (j.peer_status === "unspecified") === !args.compare_brand &&
    (j.weekly_edition?.version ?? null) === data.provenance.weekly_version);
  verifyOriginals(j, args);
  if (j.windows) {
    const {current, previous} = j.windows;
    const end = args.week ? monday(args.week) : Math.max(...j.weekly_edition.weeks.map(monday));
    const prior = args.compare_week ? monday(args.compare_week) : end - args.weeks * weekMs;
    const valid = (list, stop) => list.length === args.weeks && list.every((w, i) =>
      j.weekly_edition.weeks.includes(w) && monday(w) === stop - (list.length - i - 1) * weekMs);
    check(valid(current, end) && ((!previous.length && !args.compare_week) || valid(previous, prior)));
  } else check(!j.channels.length && !j.weekly_edition);
  check(new Set(j.channels.map(c => c.channel)).size === j.channels.length);
  const roster = new Set(data.coverage_comparison.roster);
  check(equal(j.top_codes, j.leaders.map(v => v.code)) &&
    j.leaders.every(v => named(v.title) && subset(v.skus, roster) && v.skus.length <= j.mapped));
  for (const d of j.channels) {
    check(!j.channel || d.channel === j.channel);
    if (j.market) check(d.category === null);
    else {
      verifyRange(d.category, data, roster);
      check(d.category.brand.skus.length === roster.size);
      for (const v of j.leaders) {
        const item = d.category.values.find(row => row.code === v.code);
        check(item?.title === v.title && equal(new Set(item.related.skus), new Set(v.skus)));
      }
    }
    if (d.entry) {
      const p = d.entry.row.position;
      check(p.channel === d.channel && (!j.market || p.market === j.market) && digest(d.entry.members_sha256));
      verifyRange(d.scope, data, roster);
      check(d.scope.brand.totals.revenue === (p.brand?.revenue ?? null) &&
        d.scope.brand.totals.units === (p.brand?.units ?? null) &&
        (!p.brand || near(p.brand.revenue_share_pct, pct(p.brand.revenue, p.denominator.revenue))));
    } else check(d.scope === null && d.priority === null);
    if (d.peer_position) {
      const a = d.focus_position, b = d.peer_position;
      check(j.peer_status === "available" && b.brand.key === j.compare_brand && a.brand.key === j.brand &&
        a.channel === d.channel && a.channel === b.channel && a.market === b.market && a.field === b.field &&
        a.weekly_evidence_sha256 === b.weekly_evidence_sha256 && equal(a.denominator, b.denominator) &&
        near(d.advantage_pp, a.brand.revenue_share_pct - b.brand.revenue_share_pct));
    } else check(d.advantage_pp === null && d.focus_position === null);
  }
  const findings = data.report.findings;
  function cite(row, label, path, body) {
    const e = paths.get(row.evidence_refs[0]);
    check((row.label ?? row.question) === label && row.evidence_refs.length === 1 &&
      e?.field_path === path && e.excerpt === body);
  }
  const start = j.leaders.length ? 2 : 1;
  check(findings.length === start + 2 * j.channels.length && data.summary.startsWith(findings[0].detail));
  if (start === 2) {
    cite(findings[1], "价值覆盖", "/joint", findings[1].detail);
    check(data.summary === findings[0].detail + findings[1].detail);
  }
  cite(findings[0], "品牌覆盖", "/coverage_comparison", findings[0].detail);
  for (const [i, d] of j.channels.entries()) {
    for (const [offset, suffix] of [[start, ""], [start + j.channels.length, "反查"]]) {
      const f = findings[offset + i];
      cite(f, d.channel + suffix, "/joint/channels/" + i, f.detail);
    }
  }
  check(data.follow_ups.length === 3);
  ["为什么先核这些市场？", "哪些款同时支持客群、价值和成交？", "去掉主力款或放宽覆盖会改判吗？"]
    .forEach((q, i) => cite(data.follow_ups[i], q, "/joint/channels", data.follow_ups[i].answer));
  return {primary: findings.length > start ? findings.slice(start) : findings, optional: []};
}
