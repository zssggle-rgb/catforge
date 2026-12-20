import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";

const text = x => typeof x === "string" && !!x.trim();
const clean = x => x.normalize("NFKC").replace(/\s+/gu, "").toUpperCase();
const distinct = xs => xs.every(text) && new Set(xs).size === xs.length;
const fields = ["refrigerator_type", "refrigeration", "tem_control", "ice_maker",
  "energy_level", "power_consumption", "refrigerating_capacity"];
const verdict = { leading: "领先", lagging: "落后", comparable: "相当",
  not_comparable: "不可比", insufficient: "证据不足" };

function check(ok) {
  if (!ok) throw Error("同档能力对照的主体、范围、证据或判断不一致，请重新查询。");
}

function identity(data, args) {
  const { version, summary, benchmark, reference_scope, coverage, number_literals, report, follow_ups, provenance } = data;
  const seen = new Set();
  function canonical(value) {
    if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
    if (!value || typeof value !== "object") return JSON.stringify(value);
    return "{" + Object.keys(value).sort().map(k => {
      let literal;
      if (k === "value" && typeof value[k] === "number" && value.evidence_id) {
        check(Object.hasOwn(number_literals, value.evidence_id));
        literal = number_literals[value.evidence_id];
        check(text(literal) && JSON.parse(literal) === value[k]);
        seen.add(value.evidence_id);
      }
      return JSON.stringify(k) + ":" + (literal ?? canonical(value[k]));
    }).join(",") + "}";
  }
  const query = { sku: benchmark.market.sku, category_code: benchmark.scope.category_code,
    displayed_summary: null, profile_type: "product_benchmark", channel: args.channel,
    conditions: (args.conditions ?? []).map(c => c.maximum == null ? c : { ...c, maximum: String(c.maximum) }) };
  const original = ["suggestions-v1", "BenchmarkData",
    { version, summary, benchmark, reference_scope, coverage, number_literals }, query, report, follow_ups, provenance.evidence];
  check(createHash("sha256").update(canonical(original)).digest("hex") === data.analysis_id &&
    seen.size === Object.keys(number_literals).length);
}

function verifyScope(data, ctx) {
  const { args, category, question } = ctx;
  const { benchmark: b, reference_scope: r, provenance } = data;
  check((!question || question === "PR-06") && args.profile_type === "product_benchmark" && args.lookup === "model" &&
    (!category || category === "REFRIGERATOR") && (!args.category_code || args.category_code === "REFRIGERATOR") &&
    !data.reply && data.schema_version === "1.2" && ["rules", "fallback"].includes(data.generation) &&
    b.question_id === "PR-06" && b.method_version === "1.0" && text(b.version) && data.version === b.version &&
    (!args.version || args.version === b.version) && b.channel === args.channel && text(b.channel) &&
    b.scope.category_code === "REFRIGERATOR" && b.scope.snapshot === provenance.snapshot_id &&
    ["snapshot", "instance", "source_id", "project_id", "fact_manifest_hash"].every(k => text(b.scope[k])) &&
    text(b.market_edition.version) && text(b.market_edition.manifest_sha256));
  const m = b.market, d = b.definition;
  const key = clean(args.sku), brand = clean(m.brand ?? ""), model = clean(m.model);
  const cap = brand && key.startsWith(brand) && /^([1-9]\d{1,3})(?:L|升)?(?:冰箱)?$/u.exec(key.slice(brand.length));
  check(text(m.sku) && text(m.node) && text(model) && (key === model || key === brand + model ||
    cap && /^[A-Z]+-(\d+)/u.exec(model)?.[1] === cap[1]));
  check(["graph", "supplement", "conflict", "unassigned"].includes(m.source) &&
    (["graph", "supplement"].includes(m.source) === text(m.market)) &&
    (m.band == null || text(m.band) && text(m.price_evidence)) &&
    (m.price_evidence == null ? m.price_cny == null : text(m.market) && text(m.price_evidence) && Number(m.price_cny) > 0));
  if (d) check(d.question_id === "PR-05" && d.method_version === "1.0" &&
    d.version === data.version && same(d.scope, b.scope) && same(d.editions.battlefield, b.market_edition) &&
    ["sku", "node", "model", "brand"].every(k => d.product[k] === m[k]));
  if (b.reason === "no_band_table") {
    check(b.status === "unavailable" && !m.band && !m.price_cny && r === null && !provenance.weekly_version &&
      !["peers", "capabilities", "configurations", "band_basis", "price_period", "weekly_version",
        "same_market_without_band"].some(k => Object.hasOwn(b, k)) &&
      !!d === !!args.conditions?.length && Array.isArray(b.checks));
    return false;
  }
  check(d && !b.reason && !b.checks && r.question_id === "MR-03" && r.method_version === "1.0" &&
    ["version", "channel", "weekly_version", "price_period", "band_basis"].every(k => text(b[k]) && r[k] === b[k]) &&
    b.weekly_version === provenance.weekly_version && /^band_basis:[a-f0-9]{64}$/u.test(b.band_basis));
  const members = r.members;
  check(distinct(members.map(x => x.sku)) && distinct(members.map(x => x.node)) &&
    members.every(x => text(m.market) && x.market === m.market && text(x.model) &&
      (x.band == null || text(x.band) && text(x.price_evidence))));
  const target = members.find(x => x.sku === m.sku);
  check(m.market ? target && ["node", "model", "band", "price_evidence", "evidence_id"].every(k => m[k] === target[k])
    : !members.length);
  const peers = members.filter(x => m.band && x.band === m.band && x.sku !== m.sku)
    .map(x => ({ sku: x.sku, model: x.model, price_evidence: x.price_evidence, market_evidence: x.evidence_id }));
  check(same(peers, b.peers) && b.same_market_without_band === members.filter(x => x.band == null).length);
  return true;
}

// Verify Decimal comparisons in ten-thousandths of a millimetre, including
// signed differences in centimetres. Never round a boundary to a JS float.
function scaled(value, unit) {
  check(/^-?\d+(?:\.\d{1,4})?$/.test(String(value)) && ["cm", "mm"].includes(unit));
  const [whole, fraction = ""] = String(value).split(".");
  return BigInt(whole + fraction.padEnd(4, "0")) * (unit === "cm" ? 10n : 1n);
}

function verifyCheck(row, condition) {
  check(same(row.condition, condition));
  const drawer = condition.metric === "drawer_removal_90";
  const values = new Set();
  for (const item of row.observations) {
    check(item.evidence_ids.length && item.evidence_ids.every(text) && text(item.excerpt) && !item.offer);
    const quotes = item.excerpt.split(" ｜ ").map(s => s.normalize("NFKC").trim().toLowerCase());
    if (drawer) {
      check(item.unit === "boolean" && typeof item.value === "boolean" && quotes.some(s => {
        const match = /^(?:开门|开门角度)90(?:°|度)(可|不可)(?:完整取出抽屉|取出整个抽屉)$/u.exec(s);
        return match && (match[1] === "可") === item.value;
      }));
      values.add(item.value);
    } else {
      const axis = condition.metric === "body_width" ? /^(?:黄金)?(?:宽度|宽距|宽)(?=$|零嵌|三侧|设计|机身|纯平)/u
        : /^(?:机身深度|机身厚度|整机深度)(?=$|设计|零嵌|纯平)/u;
      const size = scaled(item.value, item.unit);
      check(size > 0n && quotes.some(s => {
        const m = /^(\d{1,5}(?:\.\d{1,3})?)\s*(cm|mm|厘米|毫米)/u.exec(s);
        const unit = m && ({ 厘米: "cm", 毫米: "mm" }[m[2]] ?? m[2]);
        return m && item.unit === unit && axis.test(s.slice(m[0].length)) && scaled(m[1], unit) === size;
      }));
      values.add(size);
    }
  }
  if (values.size !== 1) {
    check(row.status === "unknown" && row.reason === (values.size ? "conflicting" : "missing") && row.excess == null);
  } else if (drawer) {
    const yes = values.has(true);
    check(row.status === (yes ? "pass" : "fail") && row.reason === (yes ? "explicit_yes" : "explicit_no") && row.excess == null);
  } else {
    const excess = [...values][0] - scaled(condition.maximum, condition.unit);
    check(scaled(row.excess, condition.unit) === excess && row.status === (excess > 0n ? "fail" : "pass") &&
      row.reason === (excess > 0n ? "above_limit" : "within_limit"));
  }
}

function verifyCapabilities(b, coverage, expected) {
  const grouped = !!b.market.band, entries = b.capabilities;
  check(coverage.length === (grouped ? expected.length : 0) && entries.length === expected.length);
  entries.forEach((row, i) => {
    verifyCheck(row.target, expected[i]);
    check(same(row.peer_checks.map(p => p.sku), b.peers.map(p => p.sku)));
    const votes = { pass: 0, fail: 0, unknown: 0 };
    for (const { check: item } of row.peer_checks) {
      verifyCheck(item, expected[i]);
      votes[item.status]++;
    }
    const total = row.peer_checks.length, known = votes.pass + votes.fail;
    const threshold = Math.max(3, Math.ceil(total / 2)), margin = Math.abs(votes.pass - votes.fail);
    check(votes.pass === row.passed && votes.fail === row.failed && votes.unknown === row.unknown);
    const comparable = grouped && row.target.status !== "unknown" && known >= threshold;
    const side = comparable && margin ? (votes.pass > votes.fail ? "pass" : "fail") : null;
    const status = !grouped ? "not_comparable" : !comparable ? "insufficient" : !side ? "not_comparable" :
      row.target.status === side ? "comparable" : row.target.status === "pass" ? "leading" : "lagging";
    check(row.benchmark === side && row.status === status && row.confidence === (side ? "conditional" : "insufficient"));
    if (grouped) check(same(coverage[i], { total, known, threshold, margin,
      missing: Math.max(0, threshold - known), sensitive: side ? margin <= row.unknown : null }));
  });
  check(b.status === (!grouped ? "unavailable" : entries.every(x => x.benchmark) ? "ok" : "partial"));
  check(same(b.configurations.map(c => c.field), fields));
  for (const item of b.configurations) {
    check(item.target.every(t => t.label === item.field && t.kind === "parameter" && text(t.evidence_id)));
    const counts = Object.values(item.peer_counts);
    check(Number.isInteger(item.unknown_peers) && item.unknown_peers >= 0 && item.unknown_peers <= b.peers.length);
    if (item.status === "descriptive") {
      check(item.definition?.status === "已确认" && !["energy_level", "power_consumption"].includes(item.field) &&
        (item.field !== "refrigerating_capacity" || text(item.definition.unit) && item.definition.unit.trim() !== "-") &&
        counts.every(v => Number.isInteger(v) && v > 0) && counts.reduce((n, v) => n + v, item.unknown_peers) === b.peers.length);
    } else check(!counts.length && ["insufficient", "not_comparable"].includes(item.status));
  }
}

function verifyRows(data, released, checks) {
  const b = data.benchmark, rows = data.report.findings;
  const refs = new Map(data.provenance.evidence.map(x => [x.evidence_id, x]));
  const used = new Set();
  function take(row, paths, confidence) {
    check(row.confidence === confidence && row.evidence_refs.length === paths.length && distinct(row.evidence_refs));
    row.evidence_refs.forEach((id, i) => {
      const ref = refs.get(id);
      check(ref?.field_path === paths[i] && text(ref.source) && text(ref.excerpt) && (i || ref.excerpt === row.detail));
      used.add(id);
    });
  }
  const scope = ["/benchmark/market", ...(released ? ["/reference_scope", "/benchmark/peers",
    "/benchmark/same_market_without_band"] : ["/benchmark/reason"])];
  take(rows[0], scope, "coverage");
  check(rows[0].label === "参考组" && rows[0].detail.includes(b.channel) &&
    (!released || rows[0].detail.includes(b.price_period)));
  checks.forEach((c, i) => {
    const path = released ? "/benchmark/capabilities/" + i : "/benchmark/checks/" + i;
    const row = rows[1 + i], grouped = !!b.market.band;
    take(row, [path, ...scope, path + (released ? "/target" : "") + "/observations", "/benchmark/definition/product",
      ...(grouped ? [path + "/peer_checks", "/coverage/" + i] : [])], "conditional");
    const name = { body_width: "机身宽度", body_depth: "机身深度", drawer_removal_90: "开门 90°" }[c.condition.metric];
    check(row.label.startsWith(name) && (c.condition.maximum == null || row.label.endsWith(c.condition.maximum + " " + c.condition.unit)));
    if (grouped) {
      const r = b.capabilities[i], stat = data.coverage[i];
      check(row.detail.includes(verdict[r.status]) && (!stat.total ||
        row.detail.includes("可判定 " + stat.known + "/" + stat.total + " 款，满足 " + r.passed +
          "、不满足 " + r.failed + "、待核 " + r.unknown + "。覆盖门槛 " + stat.threshold + " 款。")));
    } else check(row.detail.includes("同档强弱不可比"));
  });
  let i = checks.length + 1;
  if (released) {
    b.configurations.forEach((_, n) => take(rows[i++], ["/benchmark/configurations/" + n], "conditional"));
    if (b.market.fields.some(f => f.questions.length)) take(rows[i++], ["/benchmark/market/fields"], "conditional");
  }
  check(rows.length === i && refs.size === used.size && refs.size === data.provenance.evidence.length);
  const proof = [...new Set(rows.slice(1, checks.length + 1).flatMap(row => row.evidence_refs))];
  check(data.follow_ups.length === 3);
  ["还差多少证据才能比较？", "参考组怎么确定？", "哪些条件影响安装？"].forEach((question, index) => {
    const item = data.follow_ups[index];
    check(item.question === question && text(item.answer) &&
      same(item.evidence_refs, index === 1 || !proof.length ? rows[0].evidence_refs : proof));
  });
}

export function verify(data, ctx) {
  const released = verifyScope(data, ctx);
  const b = data.benchmark;
  const expected = (ctx.args.conditions ?? []).map(c => c.maximum == null ? c : { ...c, maximum: String(c.maximum) });
  if (!expected.length && released) expected.push({ metric: "drawer_removal_90" });
  check(distinct(expected.map(c => c.metric)) && expected.every(c => c.metric === "drawer_removal_90" ||
    (["body_width", "body_depth"].includes(c.metric) && scaled(c.maximum, c.unit) > 0n)));
  if (released) verifyCapabilities(b, data.coverage, expected);
  else {
    check(!data.coverage.length && b.checks.length === expected.length);
    b.checks.forEach((x, i) => verifyCheck(x, expected[i]));
  }
  verifyRows(data, released, released ? b.capabilities.map(c => c.target) : b.checks);
  identity(data, ctx.args);
  return true;
}
