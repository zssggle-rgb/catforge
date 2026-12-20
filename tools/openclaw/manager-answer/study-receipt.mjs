// Bind an MCP Presentation to one scheduled study before the agent may choose
// an optional finding. Never send the adapter's own prose as a research result.
import { isDeepStrictEqual } from "node:util";
import { studyCatalog as studies } from "./study.mjs";
import { verifyParticipants } from "./study-participants.mjs";
import { checkNamedBrands } from "./study-kit.mjs";
import { inspectReceipt } from "./follow-binding.mjs";

const text = value => typeof value === "string" && !!value.trim();
const record = value => !!value && typeof value === "object" && !Array.isArray(value);
const clean = value => value.normalize("NFKC").replace(/\s+/gu, "").toUpperCase();

function check(ok) {
  if (!ok) throw Error("inconsistent study receipt");
}

// These Python reports wrap their study. Other reports inherit the study's
// fields. Do not search recursively: upstream studies carry their own IDs.
const wrapper = {
  "MR-03": "market_map", "PR-06": "benchmark", "CI-05": "purchase_decision",
  "PS-01": "price_adjustment", "CI-03": "consumer_map", "PR-04": "product_layout",
  "CI-01": "brand_audience", "PS-02": "promotion_plan", "PS-03": "pricing_ladder",
  "PI-01": "new_product_plan", "PI-02": "iteration_plan", "PI-03": "portfolio_plan",
  "CS-01": "strategy", "CS-02": "campaign", "CS-03": "content_script",
};

function verifyStudy(task, data) {
  const { question, tool, skill, args, study: { ctx } } = task;
  check(Object.hasOwn(studies, question) && tool === studies[question].tool && skill === studies[question].skill);
  check(record(data) && !data.reply && data.status !== "choose_model" && data.schema_version === "1.2" &&
    ["rules", "fallback"].includes(data.generation) && text(data.version) && text(data.analysis_id) &&
    (!args.version || args.version === data.version) && (!ctx.question || ctx.question === question));
  const key = question === "PS-02" && args.promotion_selection ? "promotion_selection" : wrapper[question];
  const study = key ? data[key] : data;
  check(record(study) && (!Object.hasOwn(data, "question_id") || data.question_id === question));
  check(Object.values(wrapper).every(other => other === key || !data[other]?.question_id));
  // SizingData and PortfolioData omit question_id and share get_market_size.
  if (question === "MR-04") {
    check((args.view ?? "size") === "size" && !args.brand && data.dimension === (args.dimension ?? "market") &&
      record(data.coverage) &&
      Array.isArray(data.channels) && !data.portfolio_coverage);
  } else if (question === "BA-04") {
    check(args.view === "portfolio" && record(data.portfolio_coverage) && record(data.market_coverage) &&
      Array.isArray(data.channels) && Array.isArray(data.members) && !data.dimension);
  } else check(study.question_id === question);

  // Some @property fields used by Writer.finish are not serialized by Pydantic.
  const base = { "MR-06": data.position, "MR-02": data.brand_position,
    "PI-02": study.comparison, "PI-03": study.business }[question] ?? study;
  const upstream = { "MR-06": "MR-05", "MR-02": "MR-01", "PI-02": "CR-06", "PI-03": "BA-04" }[question];
  if (upstream) check(base.question_id === upstream);
  const scope = base.scope;
  check(record(scope) && text(scope.category_code) && text(scope.snapshot) && record(data.provenance) &&
    data.provenance.snapshot_id === scope.snapshot);
  for (const category of [args.category_code, ctx.category, data.category_code]) {
    if (category != null) check(category === scope.category_code);
  }
  for (const row of new Set([data, study, base])) {
    check(row.version === data.version);
    if (row.scope !== undefined) {
      check(record(row.scope) && ["category_code", "snapshot", "project_id", "source_id", "instance", "fact_manifest_hash"]
        .every(key => scope[key] === row.scope[key]));
    }
    if (row.weekly_edition != null) check(text(row.weekly_edition.version) &&
      row.weekly_edition.version === data.provenance.weekly_version);
    if (row.weekly_version != null && data.provenance.weekly_version != null)
      check(row.weekly_version === data.provenance.weekly_version);
  }
  if (question === "MR-03") check((study.weekly_version ?? null) === (data.provenance.weekly_version ?? null));
  if (data.compact) check(question === "BA-06" && data.compact === true && text(data.manager_report));
  verifyFilters(args, study, base);
  return { study, base, scope, participants: verifyParticipants(task, data) };
}

// Check filters where the response echoes them. Domain-specific flags and
// views (including installation and price assumptions) stay with the adapter.
function verifyFilters(args, study, base) {
  const brand = base.brand ?? base.brand_name;
  if (args.brand) check(text(brand) && clean(brand) === clean(args.brand));
  if (args.compare_channel) check(args.compare_channel === study.compare_channel);
  if (study.offset != null) check(study.offset === (args.offset ?? 0));
  if (args.channel) {
    if (study.channel != null) check(args.channel === study.channel);
    if (study.selection && "channel" in study.selection) check(args.channel === study.selection.channel);
    for (const group of [study.channels, study.scenarios, study.concentration, base.retail, base.rows]) {
      if (Array.isArray(group)) check(group.every(x => typeof x === "string" || x?.channel === args.channel));
    }
  }
  const week = value => value?.toUpperCase().replace(/^20(?=\d\dW)/u, "");
  if (args.week && study.week) check(week(study.week) === week(args.week));
  if (base.windows) {
    const { current, previous } = base.windows;
    if (args.weeks) check(current?.length === args.weeks);
    if (args.week) check(week(current?.at(-1)) === week(args.week));
    if (args.compare_week) check(week(previous?.at(-1)) === week(args.compare_week));
  }
}

// Resolve only own JSON fields in the same receipt. Zero, false and an empty
// collection can be evidence of coverage. A dangling path cannot.
export function resolvePointer(data, path) {
  check(text(path) && path.startsWith("/") && !/~(?![01])/u.test(path));
  let item = data;
  for (const part of path.slice(1).split("/")) {
    const key = part.replaceAll("~1", "/").replaceAll("~0", "~");
    check(!["__proto__", "prototype", "constructor"].includes(key) &&
      (record(item) || (Array.isArray(item) && /^(0|[1-9]\d*)$/u.test(key))) && Object.hasOwn(item, key));
    item = item[key];
  }
  check(item != null);
}

function verifyPresentation(data, authorized) {
  const { report, provenance, follow_ups: answers } = data;
  check(text(data.summary) && [report?.title, report?.context, report?.focus].every(text) &&
    Array.isArray(report.findings) && Array.isArray(data.gaps) && data.gaps.every(text) &&
    Array.isArray(provenance.evidence));
  const evidence = new Map();
  for (const row of provenance.evidence) {
    check(text(row?.evidence_id) && !evidence.has(row.evidence_id) && text(row.source) && text(row.excerpt));
    resolvePointer(data, row.field_path);
    evidence.set(row.evidence_id, row.excerpt);
  }
  const traced = item => Array.isArray(item?.evidence_refs) && item.evidence_refs.length &&
    item.evidence_refs.every(id => evidence.has(id));
  const original = new Map();
  for (const row of report.findings) {
    check(traced(row) && text(row.label) && text(row.detail) &&
      ["observed", "conditional", "coverage"].includes(row.confidence) &&
      row.evidence_refs.some(id => evidence.get(id) === row.detail));
    original.set(row, { label: row.label, body: row.detail, confidence: row.confidence,
      evidence_refs: [...row.evidence_refs] });
  }
  const valid = Array.isArray(answers) && answers.length === (report.findings.length ? 3 : 0) &&
    answers.every(item => traced(item) && text(item.question) && text(item.answer) &&
      [...item.question].length <= 500 && [...item.answer].length <= 1200) &&
    new Set(answers.map(x => x.question)).size === answers.length;
  // Keep direct schema checks strict. A separately verified primary can still
  // be delivered when the authorized response has no usable recommendations.
  check(valid || authorized);
  const followUps = valid ? answers.map(({ question, answer }) => ({ question, answer })) : [];
  return { original, followUps };
}

function matches(requested, item, category) {
  if (!text(item?.model) || !text(requested)) return false;
  const name = clean(requested), full = clean(item.model);
  if (name === full) return true;
  if (!text(item.brand) || !name.startsWith(clean(item.brand))) return false;
  const suffix = name.slice(clean(item.brand).length);
  const capacity = suffix.match(/^([1-9]\d{1,3})(?:L|升)?(?:冰箱)?$/u)?.[1];
  return suffix === full || (category === "REFRIGERATOR" && !!capacity && full.match(/^[A-Z]+-(\d+)/u)?.[1] === capacity);
}

function boundModels({ args, models, study: { picks = [] } }, { study, base, scope, participants }) {
  // An empty map is still a checked, deliberately unnamed selection.
  if (participants !== undefined) return participants;
  const roles = {
    sku: base.product ?? study.market ?? (args.sku ? study.members?.[0] : undefined),
    own: study.identity ?? study.own?.identity ?? base.own?.definition?.product ?? study.product,
    sibling: study.sibling, competitor: base.competitor?.definition?.product ?? study.competitor,
  };
  const products = [];
  // The capacity picker only issues refrigerator choices. A later result
  // with the same display name must still match its original SKU and role.
  for (const pick of picks) {
    const item = roles[pick.field];
    check(scope.category_code === "REFRIGERATOR" && item?.sku === pick.sku && text(item.brand) &&
      text(item.model) && clean(item.brand + " " + item.model) === clean(pick.label));
  }
  for (const [role, item] of Object.entries(roles)) {
    if (!args[role]) continue;
    check(matches(args[role], item, scope.category_code));
    products.push(item);
  }
  const expected = new Map();
  for (const value of models) {
    const hits = products.filter(p => matches(value, p, scope.category_code));
    check(hits.length === 1);
    const { model, brand } = hits[0];
    expected.set(model, [brand, model].filter(text).join(" "));
  }
  check(products.length === models.length && expected.size === models.length);
  return expected;
}

function checkActions(actions) {
  check(Array.isArray(actions) && actions.length >= 1 && actions.length <= 3 &&
    actions.every(s => text(s) && /^建议\S/u.test(s) && s.length <= 120 &&
      !/[\p{N}\r\n\u2028\u2029%％]|保证|必然|一定|承诺(?:销量|收益|利润|增长)|导致|造成|因为|所以|已经|确保|就能|必将/u.test(s)));
  return [...actions];
}

export function acceptStudy(task, input) {
  const { data, verify, authorized } = inspectReceipt(task, input);
  const identity = verifyStudy(task, data);
  const expected = boundModels(task, identity);
  checkNamedBrands(task.prompt, expected);
  const { original, followUps } = verifyPresentation(data, authorized);
  const { summary, manager_report, report: { title, context, focus }, version, analysis_id: source } = data;
  const gaps = [...data.gaps];
  const { study } = identity;
  const paged = Boolean(task.args.offset || study.next_offset ||
    (Array.isArray(study.channels) && study.channels.some(row => row?.next_offset)));
  const { adapter, ctx } = task.study;
  const contextSnapshot = structuredClone(ctx);
  // The common schema can prove reachability, not membership in a particular
  // market or period. Domain checks must finish before choosing any wording.
  if (adapter.verify !== undefined) {
    check(typeof adapter.verify === "function");
    const verified = adapter.verify(data, ctx);
    // A verifier is synchronous. Consume a rejected promise before rejecting
    // the adapter contract so a plugin mistake cannot crash the host.
    if (verified instanceof Promise) verified.catch(() => {});
    check(verified === true);
    check(isDeepStrictEqual(ctx, contextSnapshot));
    verify();
  }
  const { subjects, primary, optional = [], headline = summary, actions } = adapter.present(data, ctx);
  check(isDeepStrictEqual(ctx, contextSnapshot));
  if (!verify()) followUps.length = 0;
  check(Array.isArray(subjects) && subjects.length === expected.size && new Set(subjects).size === expected.size &&
    subjects.every(model => expected.has(model)));
  check(Array.isArray(primary) && Array.isArray(optional) && optional.length <= 9 &&
    (!original.size || primary.length) && text(headline) &&
    [summary, title, context, data.compact && manager_report, ...Array.from(original.values(), s => s.body)].includes(headline));

  // Compare by reference and project from the verified copy. Neither copied nor
  // mutated findings, invented headlines or additional evidence data may pass.
  function section(row, importance) {
    const saved = original.get(row);
    check(saved && original.delete(row) && row.label === saved.label && row.detail === saved.body &&
      row.confidence === saved.confidence && JSON.stringify(row.evidence_refs) === JSON.stringify(saved.evidence_refs));
    return { ...saved, importance };
  }
  const sections = primary.map((row, i) => section(row, i < 3 ? "重点" : "详情"));
  const options = optional.map(row => section(row, "详情"));
  const choices = actions === undefined ? [focus] : checkActions(actions);
  if (!sections.length) sections.push({ label: "资料覆盖", body: "暂无可核对的研究发现。", importance: "核查" });
  if (subjects.some(model => !headline.includes(model))) {
    sections.unshift({ label: "研究对象", body: subjects.map(m => expected.get(m)).join("、"), importance: "重点" });
  }
  const notes = [title, context].filter(s => s !== headline);
  if (headline !== summary && !headline.includes(summary)) notes.unshift(summary);
  if (paged && ![headline, ...notes].some(s => /本页|当页|翻页|分页/u.test(s))) {
    notes.push("明细已分页，当前只展示其中一页。");
  }
  if (notes.length) sections.push({ label: "研究口径", body: notes.join("\n"), importance: "详情" });
  if (gaps.length) sections.push({ label: "资料与限制", body: gaps.join("\n"), importance: "核查" });
  const report = [headline, ...sections.map(s => s.label + "　" + s.body)].join("\n\n");
  // Leave room under the 28KB card limit for the largest possible PICK and
  // card markup. Never clip a conclusion, a condition or an exception.
  const bytes = x => Buffer.byteLength(JSON.stringify(x));
  check(sections.length <= 12 && bytes([report, ...followUps.map(x => x.question)]) +
    Math.max(0, ...options.map(x => bytes([x.label, x.body]))) + Math.max(...choices.map(bytes)) <= 18000);
  return { headline, sections, options, focus, subjects: [...subjects], choices, followUps, models: [],
    version, source, question: task.question, report };
}
