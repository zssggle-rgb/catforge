import { createHash } from "node:crypto";
import { requireInput } from "../study-kit.mjs";
import { monday, weekMs } from "./MR-05-verify.mjs";

function check(ok) {
  if (!ok) throw Error("同档情景的主体、范围、目标、量额或证据不符。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const equal = (a, b) => canonical(a) === canonical(b);
const digest = value => /^[a-f0-9]{64}$/u.test(value);
const count = n => Number.isSafeInteger(n) && n >= 0;
const clean = s => s.normalize("NFKC").replace(/\s/gu, "").toUpperCase();
const positive = n => n !== null && Number.isFinite(Number(n)) && Number(n) > 0;
const percent = n => n !== null && Number.isFinite(Number(n)) && Number(n) >= 0 && Number(n) <= 100;

function verifyIdentity(data, args) {
  const { position: p, selection } = data;
  const fields = ["question_id", "method_version", "position", "price_period", "band_basis", "selection",
    "scenarios", "version", "summary"];
  const payload = Object.fromEntries(fields.map(key => [key, data[key]]));
  const query = { view: args.view, sku: p.product.sku, category_code: args.category_code,
    market: null, fields: [], operation: "intersection", coverage: "all", band: null, offset: 0, limit: 5,
    displayed_summary: null, space_assessment: args.space_assessment, space_metric: args.space_metric,
    channel: args.channel ?? null, weeks: args.weeks, week: args.week ?? null, compare_week: args.compare_week ?? null,
    ...selection };
  check(hash(["suggestions-v1", "SpaceData", payload, query, data.report, data.follow_ups,
    data.provenance.evidence]) === data.analysis_id);
}

function verifyPosition(data, q) {
  const { position: p, selection } = data;
  const { product: item, retail, places } = p;
  const allowed = new Set(["category_code", "lookup", "sku", "view", "space_assessment", "space_metric", "version",
    "week", "compare_week", "weeks", "reference_fields", "target_share_pct", "channel"]);
  check(Object.keys(q).every(k => allowed.has(k)) && q.lookup === "model" && q.view === "space" &&
    q.space_assessment === true && ["units", "revenue"].includes(q.space_metric) &&
    data.question_id === "MR-06" && p.question_id === "MR-05" && p.version === data.version &&
    (!q.version || q.version === p.version) && p.scope.category_code === q.category_code &&
    data.provenance.snapshot_id === p.scope.snapshot && data.provenance.weekly_version === p.weekly_edition.version &&
    p.method_version === "1.0" && data.method_version === "1.0" && ["own", "competitor"].includes(p.role));
  const prefix = clean(item.model).match(/^[A-Z]+-(\d+)/u)?.[1];
  check(item.sku && item.model && data.summary.includes(item.model) && (clean(q.sku) === clean(item.model) ||
    (q.category_code === "REFRIGERATOR" && item.brand && prefix &&
      clean(q.sku).replace(/(?:L|升)$/u, "") === clean(item.brand) + prefix)));
  const fields = q.reference_fields ?? [];
  const requested = q.target_share_pct == null ? null : String(q.target_share_pct);
  check(equal(fields, selection.reference_fields) && fields.length <= 2 && new Set(fields).size === fields.length &&
    fields.every(code => item.fields.some(f => f.code === code)) && selection.target_share_pct === requested &&
    (requested === null || percent(requested)));
  const labels = new Map(p.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size && labels.size === p.weekly_edition.weeks.length && count(q.weeks) &&
    q.weeks >= 1 && q.weeks <= 13);
  const last = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : last - q.weeks * weekMs;
  const range = end => Array.from({ length: q.weeks }, (_, i) => labels.get(end - (q.weeks - 1 - i) * weekMs));
  check(prior <= last - q.weeks * weekMs && range(last).every(Boolean) && equal(range(last), p.windows.current) &&
    (range(prior).every(Boolean) ? equal(range(prior), p.windows.previous) : !q.compare_week && !p.windows.previous.length));
  const expected = item.market ? [null, ...item.fields.map(f => f.code)] : [];
  check(new Set(expected).size === expected.length && (item.market || !item.fields.length) &&
    places.length === expected.length * retail.length && new Set(retail.map(r => r.channel)).size === retail.length &&
    (!q.channel || (retail.length === 1 && retail[0].channel === q.channel)) &&
    data.scenarios.length === (item.market ? retail.length : 0));
  for (const [i, row] of retail.entries()) {
    const own = row.retail;
    check(count(own.reported_volume_weeks) && count(own.reported_revenue_weeks) &&
      Math.max(own.reported_volume_weeks, own.reported_revenue_weeks) <= own.evidence_ids.length &&
      new Set(own.evidence_ids).size === own.evidence_ids.length && monday(own.first_week) === monday(p.windows.current[0]) && monday(own.last_week) === last &&
      own.expected_weeks === q.weeks && own.evidence_ids.length <= q.weeks && own.evidence_ids.every(Boolean) &&
      (own.units !== null) === (own.reported_volume_weeks === q.weeks) &&
      (own.revenue !== null) === (own.reported_revenue_weeks === q.weeks));
    for (const [j, code] of expected.entries()) {
      const place = places[j * retail.length + i];
      check(place.field === code && place.market === item.market && place.size.channel === row.channel &&
        digest(place.size.evidence_sha256) && place.coverage.members > 0);
    }
    if (item.market) verifyScenario(data, data.scenarios[i], row, fields);
  }
  verifyIdentity(data, q);
}

const status = { gap: "有差距", reached: "已达到", unavailable: "基准不足" };
const reasons = { no_basis: "缺同版渠道价带或分界周依据", missing_week: "本款缺周成交记录",
  missing_value: "本款有周销量或销额缺报", nonpositive: "本款有周销量或销额为零", crossed: "本款期内跨档",
  too_few: "逐周有效且同档的参考机型少于两款" };

function verifyScenario(data, row, retail, fields) {
  const { position: p, selection } = data;
  const { assessment: audit, comparable_peers: peers, channel } = row;
  const { retail: own } = retail;
  const skip = Object.values(audit.excluded_peers);
  check(audit.method_version === "1.0" && Object.hasOwn(status, audit.status) && channel === retail.channel &&
    digest(audit.member_sha256) && digest(audit.evidence_sha256) && count(row.selected_members) &&
    row.selected_members > 0 && skip.every(count) && skip.reduce((sum, n) => sum + n, 0) + 1 + peers.length === row.selected_members);
  const base = p.places.find(r => r.field === null && r.size.channel === channel);
  check(row.selected_members <= base.coverage.members);
  if (fields.length < 2) {
    const place = p.places.find(r => r.field === (fields[0] ?? null) && r.size.channel === channel);
    check(place.coverage.members === row.selected_members && place.size.current.units === row.observed_market_units &&
      place.size.evidence_sha256 === audit.evidence_sha256);
  }
  if (!data.band_basis || !p.weekly_edition.weeks.includes(data.price_period)) check(audit.missing_code === "no_basis");
  check(new Set(peers.map(peer => peer.sku)).size === peers.length && peers.every(peer =>
    peer.sku && peer.sku !== p.product.sku && positive(peer.units) && positive(peer.revenue) &&
    peer.evidence_ids.length === p.windows.current.length && peer.evidence_ids.every(Boolean)));
  if (row.price_band !== null) check(positive(own.units) && positive(own.revenue) &&
    audit.excluded_peers.not_evaluated === 0 && data.band_basis && p.weekly_edition.weeks.includes(data.price_period));
  if (audit.status === "unavailable") {
    check(Object.hasOwn(reasons, audit.missing_code) && row.missing === reasons[audit.missing_code] &&
      row.reference_basis === "unavailable" && [row.comparable_units, row.current_share_pct, row.reference_share_pct,
        row.added_units, row.added_revenue, row.price_assumption_cny, audit.target_units, audit.gap_pp].every(x => x === null));
    if (audit.missing_code === "missing_week") check(own.evidence_ids.length < p.windows.current.length);
    if (audit.missing_code === "missing_value") check(own.units === null || own.revenue === null);
    if (audit.missing_code === "crossed") check(positive(own.units) && positive(own.revenue));
    if (audit.missing_code === "too_few") check(row.price_band && peers.length < 2);
    else check(row.price_band === null && !peers.length && audit.excluded_peers.not_evaluated === row.selected_members - 1);
    return;
  }
  const target = selection.target_share_pct;
  check(row.price_band && data.band_basis && peers.length >= 2 && audit.missing_code === null &&
    row.missing === null && positive(own.units) && positive(own.revenue) && positive(row.price_assumption_cny) &&
    positive(row.comparable_units) && Number(row.comparable_units) <= Number(row.observed_market_units) &&
    percent(row.current_share_pct) && percent(row.reference_share_pct) &&
    audit.target_units !== null && Number(audit.target_units) >= 0 && audit.gap_pp !== null &&
    (target === null ? row.reference_basis === "peer_median" :
      row.reference_basis === "user_target" && row.reference_share_pct === target));
  if (audit.status === "gap") check(positive(row.added_units) && positive(row.added_revenue) && positive(audit.gap_pp));
  else check(row.added_units !== null && Number(row.added_units) === 0 &&
    row.added_revenue !== null && Number(row.added_revenue) === 0 && Number(audit.gap_pp) <= 0);
}

const answers = [
  ["参考份额如何选？", "在同渠道选全期逐周有效且与本款同档的其他机型，至少两款。默认取它们的销量份额中位数，指定销量份额也须满足相同门槛。", ["E1", "E2"]],
  ["目标低于当前份额时怎么算？", "有合格同档基准且本款已达到目标时，新增量额为零。缺基准时保留未知，不能据此判断已经达到。", ["E2"]],
  ["两个战场如何统计？", "先对本款直接参与的两个战场取成员并集去重，再按渠道逐周筛同档机型。", ["E1", "E2"]],
];

export function bind(data, { args }) {
  verifyPosition(data, args);
  const { position: p, scenarios, report, provenance } = data;
  const primary = [], optional = [], seen = new Set();
  let i = 0, j = 0;
  function evidence(path, source, excerpt) {
    const ref = provenance.evidence[i++];
    check(ref.evidence_id === "E" + i && ref.field_path === path && ref.source === source &&
      (!excerpt || ref.excerpt === excerpt));
    return ref.evidence_id;
  }
  function take(label, path, source, extra = [], target = primary) {
    const item = report.findings[j++];
    check(item.label === label);
    const ref = evidence(path, source, item.detail);
    const refs = [ref, ...extra];
    target.push(item);
    return { item, ref, refs };
  }
  evidence("/position", "MR-05 授权机型、市场和周窗");
  const fields = data.selection.reference_fields;
  evidence("/selection", "指定战场和销量份额目标", fields.length ?
    fields.join("、") + (fields.length === 2 ? "并集去重" : "") : "基础市场");
  if (!p.retail.length) {
    const { item, refs } = take("市场归属", "/position", "MR-05 授权机型、市场和周窗");
    check(equal(refs, item.evidence_refs));
  }
  for (let k = 0; k < p.retail.length; k++) {
    const path = provenance.evidence[i].field_path;
    const index = Number(path.split("/")[3]);
    const { channel, retail } = p.retail[index];
    check(!seen.has(channel));
    seen.add(channel);
    const own = take(channel + " · 市场现状", "/position/retail/" + index + "/retail", "BA-05 本款成交 " + hash(retail));
    if (p.product.market) {
      const base = p.places[index];
      own.refs.push(evidence("/position/places/" + index, "MR-05 观察位置 " + base.size.evidence_sha256, own.item.detail));
    }
    check(equal(own.refs, own.item.evidence_refs));
    if (!scenarios.length) continue;
    const audit = scenarios[index].assessment;
    const prefix = "/scenarios/" + index;
    const result = take(channel + " · " + status[audit.status], prefix, "逐周同档与成交 " + audit.evidence_sha256,
      ["E1", "E2", own.ref]);
    check(equal(result.refs, result.item.evidence_refs));
    if (Object.entries(audit.excluded_peers).some(([k, n]) => k !== "not_evaluated" && n)) {
      const skip = take(channel + " · 参考排除", prefix + "/assessment/excluded_peers",
        "筛档前成员 " + audit.member_sha256, [], optional);
      check(equal(skip.refs, skip.item.evidence_refs));
    }
  }
  check(i === provenance.evidence.length && j === report.findings.length && data.follow_ups.length === 3 &&
    data.follow_ups.every((a, n) => equal([a.question, a.answer, a.evidence_refs], answers[n])) &&
    equal(data.gaps, scenarios.length ? [] : ["缺少基础市场归属或授权渠道，只保留可核实的本款资料，不能估算同档空间。"]));
  requireInput(primary.length <= 10, "请指定一个渠道查看完整的市场现状、参考条件和增量限制。");
  return { subjects: [p.product.model], primary, optional };
}
