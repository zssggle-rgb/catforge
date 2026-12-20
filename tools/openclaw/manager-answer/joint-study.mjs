import { Clarify } from "./study-kit.mjs";

// Require both an explicit goal and a positive result from each installed
// adapter. These cues distinguish concurrent requests from adjacent readings
// of a single phrase (e.g. "保销额" alone does not ask for a diagnosis).
const goals = new Map([
  ["BA-06", /为什么.{0,10}(?:下滑|下降|少卖|掉量)|(?:少卖|下降|下滑|掉量).{0,15}(?:原因|为什么|先查|市场|自己)|市场问题|经营诊断/u],
  ["MR-05", /市场位置|排第几|排名(?:如何|变|上升|下降)|处在哪个市场/u],
  ["CI-05", /(?:为什么|因为什么|凭什么|为何).{0,16}(?:购买|选中|入选|备选|买它)|购买理由/u],
  ["MR-06", /可争取空间|参考份额|还能多卖/u],
  ["PS-01", /(?:如果|假如|若|试|要是)?(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*[%％]|调价试算/u],
]);

export function jointOrder(matches, ctx) {
  if (ctx.models.length !== 1 || ctx.channels.length > 1 || matches.length < 2 || matches.length > 3 ||
      !/[，,。？?;；]|以及|同时|另外|还有/u.test(ctx.prompt) ||
      /不看|不问|不做|先别|无需|不要|只(?:看|问)(?!\s*(?:专业|平台)电商)|不用|已(?:经)?(?:涨|降)|[涨降]了/u.test(ctx.prompt)) return;
  const ordered = matches.map(row => ({ row, index: ctx.prompt.search(goals.get(row.id) ?? /(?!)/u) }));
  if (ordered.some(({ row, index }) => row.priority !== 2 || index < 0)) return;
  if (matches.some(row => row.id === "PS-01") &&
      !/保(?:住|持|持住)?(?:销额|销售额)|持平|需要多卖|要多卖|试算|要不要降|有用吗/u.test(ctx.prompt)) return;
  return ordered.sort((a, b) => a.index - b.index).map(x => x.row);
}

const fields = ["instance", "source_id", "project_id", "category_code", "snapshot", "fact_manifest_hash"];
const text = s => typeof s === "string" && s.trim().length > 0;
const required = ok => { if (!ok) throw Error("incompatible joint study"); };

// business_performance.Period is computed once by the service. Preserve the
// exact decimals, missing values and evidence multiplicity. Matching dates
// alone cannot establish that two studies used the same observations.
function baselineKey(channel, period) {
  if (!text(channel) || !text(period?.first_week) || !text(period.last_week) ||
      period.expected_weeks !== 4 || !Array.isArray(period.evidence_ids) ||
      !period.evidence_ids.length || !period.evidence_ids.every(text)) return null;
  const counts = [period.reported_volume_weeks, period.reported_revenue_weeks];
  const values = [period.units, period.revenue, period.average_cny];
  if (!counts.every(n => Number.isInteger(n) && n >= 0 && n <= period.expected_weeks) ||
      !values.every(n => n === null || Number.isFinite(n) || text(n))) return null;
  return JSON.stringify([channel, period.first_week, period.last_week, period.expected_weeks,
    ...counts, ...values, [...period.evidence_ids].sort()]);
}

// Keep the exact graph identity private. The report carries analysis IDs,
// never the ledger, credentials or a prompt supplied by the model.
function scopeOf(task, data) {
  const key = task.question;
  const record = key === "CI-05" ? data.purchase_decision : key === "PS-01" ? data.price_adjustment :
    key === "MR-06" ? data.position : data;
  const product = key === "BA-06" ? record.identity ?? record.own?.identity : record.product;
  const scope = record.scope;
  required(fields.every(field => text(scope?.[field])) && [product?.sku, product?.model, product?.brand,
    data.version, data.analysis_id].every(text));
  const weekly = key === "CI-05" ? undefined : data.provenance?.weekly_version;
  if (key !== "CI-05") required(text(weekly));
  // A common edition can still contain different windows. Only combine a
  // channel diagnosis and a price trial with a provably identical baseline.
  let baseline;
  if (key === "BA-06" || key === "PS-01") {
    const channel = task.args.channel;
    const rows = record.channels?.filter(row => row.channel === channel);
    const period = key === "PS-01" ? record.channel === channel && record.baseline :
      rows?.length === 1 && rows[0].own?.current;
    baseline = baselineKey(channel, period);
  }
  return { identity: JSON.stringify([...fields.map(f => scope[f]), product.sku, product.brand, product.model]),
    weekly, baseline, version: data.version, source: data.analysis_id, model: product.model };
}

// Only a validated result can establish scope. Inspect a later result before
// passing it to even the optional Skill ordering step. Never add metrics or
// imply that the studies use the same denominator.
export async function answerJoint(primary, signal, ops, runOne) {
  let locked;
  const receipts = [];
  async function execute(task) {
    const args = locked ? Object.freeze({ ...task.args, version: locked.version }) : task.args;
    const part = { ...task, args, study: { ...task.study, ctx: Object.freeze({ ...task.study.ctx, args }) } };
    let actual;
    const read = async (...params) => {
      const raw = await ops.read(...params);
      signal.throwIfAborted();
      if (raw?.status === "choose_model") {
        required(!locked);
        return raw;
      }
      actual = scopeOf(part, raw);
      if (locked) required(locked.identity === actual.identity && actual.version === locked.version &&
        (!locked.weekly || !actual.weekly || locked.weekly === actual.weekly));
      if (locked?.baseline !== undefined && actual.baseline !== undefined) {
        required(text(actual.baseline) && actual.baseline === locked.baseline);
      }
      return raw;
    };
    const result = await runOne(part, signal, { ...ops, read });
    signal.throwIfAborted();
    if (result.models.length) return result;
    required(actual && result.version === actual.version && result.source === actual.source &&
      result.subjects.length === 1 && result.subjects[0] === actual.model && result.question === part.question);
    locked ??= actual;
    locked.weekly ??= actual.weekly;
    if (locked.baseline === undefined) locked.baseline = actual.baseline;
    return result;
  }

  const first = await execute(primary);
  if (first.models.length) return first;
  const sections = [...first.sections];
  const note = (part, body) => sections.push({ label: part.title, body, importance: "核查" });
  const remember = item => receipts.push({ question: item.question, source: item.source, version: item.version });
  remember(first);
  for (const item of primary.additional) {
    signal.throwIfAborted();
    if (item.missing) {
      note(item, item.missing);
      continue;
    }
    try {
      const result = await execute(item.task);
      const extra = [{ label: item.title, body: result.headline, importance: "重点" },
        ...result.sections, { label: "核查建议", body: result.action, importance: "核查" }];
      // Never truncate an exception, action or condition to make a card fit.
      const bytes = Buffer.byteLength(JSON.stringify([first.headline, first.action, first.followUps.map(q => q.question),
        sections, extra]));
      if (bytes > 17000 || sections.length + extra.length > 24) {
        note(item, "完整结论和限制无法在同一张卡片中展示，请单独查看这项研究。");
        continue;
      }
      sections.push(...extra);
      remember(result);
    } catch (error) {
      signal.throwIfAborted();
      note(item, error instanceof Clarify ? error.message :
        "未取得同款同版的可核对结果，已保留其他独立结论，请单独复查这一项。");
    }
  }
  const report = [first.headline, ...sections.map(s => s.label + "　" + s.body)].join("\n\n");
  // Keep the original binding object. The worker associates authenticated
  // follow-up choices with this object, not a serialized lookalike.
  first.binding.studies = receipts;
  return { ...first, report, text: report + "\n\n" + first.action, sections };
}
