import { createHash } from "node:crypto";
import { requireInput } from "../study-kit.mjs";

const stages = { shortlist: "可能影响入选", compare: "值得比较", other: "其他选购关注" };
const text = s => typeof s === "string" && !!s.trim();
const clean = s => s.normalize("NFKC").replace(/\s+/gu, "").toUpperCase();
const pointer = s => s.replaceAll("~", "~0").replaceAll("/", "~1");
const distinct = values => values.every(text) && new Set(values).size === values.length;

function check(ok) {
  if (!ok) throw new Error("购买决策的机型、选购关系、事件或引用不一致，请重新核对同版回执。");
}

export function sameModel(value, product, category) {
  const key = clean(value), model = clean(product.model), brand = clean(product.brand ?? "");
  if (key === model || key === brand + model) return true;
  if (!brand || !key.startsWith(brand) || category !== "REFRIGERATOR") return false;
  const number = /^([1-9]\d{1,3})(?:L|升)?(?:冰箱)?$/u.exec(key.slice(brand.length));
  return !!number && /^[A-Z]+-(\d+)/u.exec(model)?.[1] === number[1];
}

// Mirror brief.Writer.finish for this view only. The number printed by Python
// for a registered material (e.g. 0.0) can lose its spelling in JSON.parse.
function analysisId(data, literals) {
  function canonical(value) {
    if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
    if (!value || typeof value !== "object") return JSON.stringify(value);
    return "{" + Object.keys(value).sort().map(k => JSON.stringify(k) + ":" +
      (k === "value" && literals.has(value) ? literals.get(value) : canonical(value[k]))).join(",") + "}";
  }
  const { version, scope, summary, status, purchase_decision, report, follow_ups, provenance } = data;
  const request = { sku: purchase_decision.product.sku, category_code: scope.category_code,
    displayed_summary: null, profile_type: "purchase_decision" };
  const payload = ["suggestions-v1", "PurchaseDecisionData", { version, scope, summary, status, purchase_decision },
    request, report, follow_ups, provenance.evidence];
  return createHash("sha256").update(canonical(payload)).digest("hex");
}

function within(day, window) {
  return text(day) && /^\d{4}-\d\d-\d\d$/.test(day) && window?.start <= day && day <= window.end &&
    Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0, 10) === day;
}

function checkEvents(d) {
  // Older 1.0 receipts did not distinguish a redacted selection from no selection.
  const direct = d.direct;
  requireInput(direct && ["reasons", "choices", "directions"].every(k =>
    Object.hasOwn(direct, k) && Array.isArray(direct[k])) && Object.hasOwn(direct, "participants") &&
    direct.participants && typeof direct.participants === "object" && !Array.isArray(direct.participants),
    "购买决策回执为旧版或证据字段不完整，无法核实原评、双方身份及选择方向。请重新获取同版资料。");
  const { reasons, review_window, selection_window, choices, participants, directions } = d.direct;
  const { sku } = d.product;
  const denominator = new Set();
  const ids = [];
  check(distinct(reasons.map(r => r.topic)));
  for (const r of reasons) {
    const votes = new Map();
    check(r.sku === sku && r.phase === "reason" && r.sources.length);
    for (const s of r.sources) {
      check(s.sku === sku && s.phase === "reason" && s.topic === r.topic && s.confidence === "verified" &&
        ["counter", "support"].includes(s.stance) && text(s.event) && text(s.quote) && text(s.source) &&
        Number.isInteger(s.offset) && s.offset >= 0 && [...s.excerpt].slice(s.offset).join("").startsWith(s.quote) &&
        within(s.day, review_window));
      ids.push(s.evidence_id);
      denominator.add(s.event);
      if (!votes.has(s.event)) votes.set(s.event, new Set());
      votes.get(s.event).add(s.stance);
    }
    const buckets = { support: 0, counter: 0, mixed: 0 };
    for (const seen of votes.values()) buckets[seen.size === 2 ? "mixed" : [...seen][0]]++;
    check(r.topic_known === votes.size && Number.isInteger(r.unknown) && r.unknown >= 0 &&
      Object.entries(buckets).every(([key, count]) => r[key] === count));
  }
  check(reasons.every(r => r.denominator === denominator.size));
  const selections = [...choices, ...directions];
  check(distinct(selections.map(c => c.event)) && selections.every(c => within(c.day, selection_window)));
  check(distinct([...ids, ...selections.map(c => c.evidence_id)]));
  check(directions.every(c => typeof c.chose_target === "boolean" &&
    Object.keys(c).every(k => ["event", "day", "evidence_id", "chose_target"].includes(k))));
  const seen = new Set();
  for (const c of choices) {
    const pair = [c.own, c.competitor];
    check(distinct(pair) && pair.includes(sku) && pair.includes(c.chosen) && text(c.source) &&
      text(c.choice_quote) && c.quote.includes(c.choice_quote) &&
      (c.reason == null || (text(c.reason) && c.quote.includes(c.reason))) &&
      (!c.comparable || (text(c.terms_evidence) && c.own_cny > 0 && c.competitor_cny > 0)));
    for (const key of pair) {
      const p = participants[key];
      check(Object.hasOwn(participants, key) && p.sku === key && [p.node, p.brand, p.model].every(text) &&
        p.role === (key === c.own ? "own" : "competitor"));
      if (key === sku) check(["model", "brand", "node"].every(k => p[k] === d.product[k]));
      seen.add(key);
    }
    const names = pair.map(key => participants[key].model);
    check(distinct(names));
    const words = names.sort((a, b) => b.length - a.length).map(s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const models = new RegExp("(?<![A-Za-z0-9_-])(?:" + words.join("|") + ")(?![A-Za-z0-9_-])", "gu");
    const selected = c.choice_quote.match(models);
    check(new Set(c.quote.match(models)).size === 2 && selected?.length === 1 &&
      selected[0] === participants[c.chosen].model);
  }
  check(Object.keys(participants).length === seen.size);
}

function checkFindings(data, d) {
  const refs = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  check(refs.size === data.provenance.evidence.length);
  const literals = new WeakMap();
  const used = new Set();
  let i = 0;
  function take(path, excerpt, source, id) {
    const e = refs.get(id);
    check(e?.field_path === "/purchase_decision/" + path && e.source === source && e.excerpt === excerpt && text(excerpt));
    used.add(id);
  }
  function row(path, label, source, confidence = "observed") {
    const f = data.report.findings[i++];
    check(f?.label === label && f.confidence === confidence && distinct(f.evidence_refs));
    take(path, f.detail, source, f.evidence_refs[0]);
    return f;
  }
  check(distinct(d.factors.map(f => f.need.node)) && distinct(d.factors.map(f => f.need.number)));
  const pointKeys = new Set();
  const factors = [];
  for (const [stage, label] of Object.entries(stages)) {
    d.factors.forEach((factor, n) => {
      const { need } = factor;
      const expected = need.role === "核心选购因素" ? "shortlist" : need.role === "重点比较因素" ? "compare" : "other";
      check(expected === factor.stage && factor.confidence === "conditional");
      if (stage !== expected) return;
      const path = "factors/" + n;
      const f = row(path, label + " · " + need.factor, "同题选购 · " + need.number, "conditional");
      let r = 1;
      const specs = new Set(), standards = new Set();
      need.criteria.forEach((c, j) => {
        const key = JSON.stringify([c.position, c.code]);
        check(!standards.has(key) && text(c.node) && text(c.code) && Number.isInteger(c.position));
        standards.add(key);
        const base = path + "/need/criteria/" + j;
        take(base, c.standard, "本款选择标准", f.evidence_refs[r++]);
        c.responses.forEach((response, k) => {
          if (!response.point) return;
          const code = response.point.code;
          const point = d.points[code];
          pointKeys.add(code);
          check(Object.hasOwn(d.points, code) && point.code === code && point.node === response.point.node &&
            point.name === response.point.name && response.quotes.length && f.detail.includes(point.name));
          response.quotes.forEach((quote, q) => {
            check(text(quote.evidence_id) && point.quotes.some(x =>
              x.evidence_id === quote.evidence_id && x.excerpt === quote.excerpt));
            take(base + "/responses/" + k + "/quotes/" + q, quote.excerpt, "同题厂家引文", f.evidence_refs[r++]);
          });
          point.specifications.forEach(({ material }, m) => {
            const key = "points/" + pointer(code) + "/specifications/" + m;
            if (specs.has(key)) return;
            specs.add(key);
            const id = f.evidence_refs[r++];
            const literal = refs.get(id)?.excerpt;
            take(key, literal, "本款登记值与适用边界", id);
            check(text(material.evidence_id) && JSON.parse(literal) === material.value);
            if (typeof material.value === "number") literals.set(material, literal);
          });
        });
      });
      check(r === f.evidence_refs.length);
      const lead = row(path + "/need", "选购判断", "选购角色 · " + need.number, "conditional");
      check(lead.evidence_refs.length === 1 && lead.detail.includes(need.factor) && lead.detail.includes(d.product.model));
      factors.push({ stage, need, row: f, headline: lead.detail });
    });
  }
  check(pointKeys.size === Object.keys(d.points).length);
  const { reasons, choices, directions, participants } = d.direct;
  const empty = !factors.length && !reasons.length && !choices.length && !directions.length;
  check(d.status === (empty ? "unavailable" : d.gaps.length ? "partial" : "ok"));
  let missing;
  if (!empty && (!reasons.length || !choices.length)) {
    missing = row("direct", "直接证据覆盖", "授权原评及选择记录覆盖", "coverage");
    check(missing.detail === data.summary && missing.evidence_refs.length === 1);
  }
  const reviews = reasons.map((reason, n) => {
    const path = "direct/reasons/" + n;
    const f = row(path, "消费者自述购买理由", "购买理由去重事件");
    const stances = new Set();
    for (const id of f.evidence_refs.slice(1)) {
      const index = Number(refs.get(id)?.field_path.split("/").at(-1));
      const s = reason.sources[index];
      check(s && f.detail.includes(s.quote) && f.detail.includes(s.evidence_id));
      take(path + "/sources/" + index, s.quote, "已核购买原话", id);
      stances.add(s.stance);
    }
    check(stances.size === new Set(reason.sources.map(s => s.stance)).size && f.detail.includes(reason.topic));
    return { row: f, counter: !!(reason.counter || reason.mixed), topic: reason.topic };
  });
  const selected = choices.map((choice, n) => {
    const f = row("direct/choices/" + n, "具名选择记录", "同次比较的选择原句");
    const counter = choice.chosen !== d.product.sku;
    check(f.evidence_refs.length === 3 && f.detail.includes(choice.quote) &&
      f.detail.includes(counter ? "选择记录中的另一款" : "选择本款"));
    [choice.own, choice.competitor].forEach((key, j) =>
      take("direct/participants/" + pointer(key), participants[key].model, "授权型号", f.evidence_refs[j + 1]));
    return { row: f, counter, topic: choice.reason ?? "", day: choice.day, id: choice.evidence_id,
      stated: choice.comparable && choice.stated_delta != null && /愿意多(?:花|付)|愿付|愿意加价/.test(choice.quote),
      other: participants[choice.own === d.product.sku ? choice.competitor : choice.own] };
  });
  directions.forEach((direction, n) => {
    const f = row("direct/directions/" + n, "仅核实选择方向", "同次选择方向");
    check(f.detail.includes(direction.day) && f.detail.includes(direction.chose_target ? "选择本款" : "选择记录中的另一款"));
    selected.push({ row: f, counter: !direction.chose_target, topic: "", day: direction.day, id: direction.evidence_id });
  });
  check(i === data.report.findings.length && data.follow_ups.length === (empty ? 0 : 3));
  data.follow_ups.forEach((a, j) => {
    check(a.evidence_refs.length === 1);
    take(["direct/reasons", "direct/choices", "direct"][j], a.answer, a.question, a.evidence_refs[0]);
  });
  check(used.size === refs.size && analysisId(data, literals) === data.analysis_id);
  return { factors, reviews, selected, missing };
}

export function verifiedRows(data, { args, category, question }) {
  const d = data.purchase_decision;
  check(args.profile_type === "purchase_decision" && args.lookup === "model" && (!question || question === "CI-05") &&
    !data.reply && data.schema_version === "1.2" && ["rules", "fallback"].includes(data.generation) &&
    d?.question_id === "CI-05" && d.method_version === "1.0" && d.source_methods?.["CI-04"] === "1.0" &&
    d.source_methods["PR-05"] === "1.0" && d.version === data.version && d.status === data.status &&
    text(d.version) && text(d.product?.sku) && text(d.product.node) && text(d.product.model) &&
    ["project_id", "instance", "category_code", "source_id", "snapshot", "fact_manifest_hash"]
      .every(k => text(d.scope[k]) && d.scope[k] === data.scope[k]) &&
    d.scope.snapshot === data.provenance.snapshot_id &&
    JSON.stringify([...new Set(d.gaps)]) === JSON.stringify(data.gaps) &&
    (!args.version || d.version === args.version) && (!category || d.scope.category_code === category) &&
    (!args.category_code || d.scope.category_code === args.category_code) &&
    sameModel(args.sku, d.product, d.scope.category_code));
  checkEvents(d);
  return checkFindings(data, d);
}
