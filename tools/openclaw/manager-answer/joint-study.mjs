import { asksIfCutHelps, Clarify, modelText } from "./study-kit.mjs";
import { spaceGoal } from "./studies/space-intent.mjs";

// Require both an explicit goal and a positive result from each installed
// adapter. These cues distinguish concurrent requests from adjacent readings
// of a single phrase (e.g. "保销额" alone does not ask for a diagnosis).
const goals = new Map([
  ["BA-06", /为什么.{0,10}(?:下滑|下降|少卖|掉量)|(?:少卖|下降|下滑|掉量).{0,15}(?:原因|为什么|先查|市场|自己)|市场问题|经营诊断/u],
  ["MR-05", /市场位置|排第几|排名(?:如何|变|上升|下降)|处在哪个市场/u],
  ["CI-05", /(?:为什么|凭什么|为何|为啥)[^。？！，,;；!?]{0,16}(?:购买|选中|入选|备选|买|选择|放弃|下单)|(?:购买|放弃)理由/u],
  ["MR-06", spaceGoal],
  ["PS-01", /(?:如果|假如|若|试|要是)?(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*[%％]|调价试算/u],
]);

// Only strip a complete, independent hold-revenue trial from the purchase
// question. Do not strip a customer condition, a prior action, a shared
// channel or a fragment attached to another clause with a comma.
const revenueTrial = /^(?:另外|同时|还有|再)?(?:若|如果|假如|要是)?(?<scope>(?:(?:在?(?:专业|平台)电商|(?:最近|近|过去)(?:四|4)周),?){0,2})(?:试算|试)?(?:降价?|涨价?|下调|上调)\d+(?:\.\d+)?%,?(?:需要|要|需)?多卖多少台?(?:才|才能|能)?保(?:住|持|持住)?(?:销额|销售额)$/u;

// Match goals in the same order irrespective of the length of a chosen SKU.
// The actual prompt and the independently bound model never use this copy.
const intentText = (ctx, prompt) => modelText(prompt).replaceAll(modelText(ctx.models[0]), "本款");

function trialInputs(ctx) {
  const subject = modelText(ctx.models[0]);
  let trial;
  for (const { 0: sentence, index } of ctx.prompt.matchAll(/[^。？?！!；;]+/gu)) {
    // Preserve the literal subject and any preceding qualification, including
    // channels placed before the SKU. Only the entire suffix may be a trial.
    const at = modelText(sentence).indexOf(subject);
    const start = at < 0 ? 0 : at + subject.length;
    const suffix = sentence.slice(start).normalize("NFKC").replace(/\s+/gu, "");
    const match = revenueTrial.exec(suffix);
    if (!match) continue;
    const { scope } = match.groups;
    if (trial || /周.*周|电商.*电商/u.test(scope)) return {};
    trial = { before: ctx.prompt.slice(0, index + start), after: ctx.prompt.slice(index + sentence.length), scope };
  }
  const inputs = {};
  if (!trial) return inputs;
  const { before, after, scope } = trial;
  const prompt = before + after;
  const originalPrompt = ctx.prompt;
  const window = scope.match(/(?:最近|近|过去)(?:四|4)周/u)?.[0];
  // The position still needs the time and channel. Only the arithmetic
  // belongs exclusively to PS-01. Its adapter always receives the full text.
  if (window) inputs["MR-05"] = { originalPrompt, prompt: before + scope + after };
  if (goals.get("CI-05").test(intentText(ctx, prompt))) {
    const channels = Object.freeze(ctx.channels.filter(channel => prompt.includes(channel)));
    // A second date, including a repeated four-week filter on the purchase
    // clause, must still reach CI-05 and trigger its normal clarification.
    const dates = window && ctx.dates.length === 1 && ctx.dates[0] === window && !prompt.includes(window)
      ? Object.freeze([]) : ctx.dates;
    inputs["CI-05"] = { originalPrompt, prompt, channels, channel: channels[0], dates };
  }
  return inputs;
}

// Two explicit questions may use wording known to the individual studies
// but absent from the compact goal cues. Use each adapter for ordering only.
// Never pass these fragments to args(), the reader or the Skill.
function separatePositionAndPurchase(matches, ctx, intent) {
  if (/如果|假如|假设|目标|参考份额|争取空间|试价|调价|降价|涨价|%/u.test(intent)) return;
  const questions = intent.trim().match(/^([^。!?;]+)\?([^。!?;]+)\??$/u);
  if (!questions) return;
  const ordered = [];
  for (const fragment of questions.slice(1)) {
    const clause = Object.freeze({ ...ctx, prompt: fragment.trim() });
    const hits = matches.filter(row => row.adapter.match(clause) === 2);
    if (hits.length !== 1 || ordered.includes(hits[0])) return;
    ordered.push(hits[0]);
  }
  return ordered;
}

export function jointOrder(matches, ctx) {
  if (ctx.models.length !== 1 || ctx.channels.length > 1 || matches.length < 2 || matches.length > 3 ||
      !/[，,。？?;；]|以及|同时|另外|还有/u.test(ctx.prompt) ||
      /不看|不问|不做|先别|无需|不要|只(?:看|问)(?!\s*(?:专业|平台)电商)|不用/u.test(ctx.prompt)) return;
  const intent = intentText(ctx, ctx.prompt);
  if (matches.some(row => row.priority !== 2)) return;
  if (matches.length === 2 && asksIfCutHelps(intent)) {
    const pair = ["BA-06", "PS-01"].map(id => matches.find(row => row.id === id));
    if (pair.every(Boolean)) return pair;
  }
  const pair = matches.length === 2 && matches.every(row => ["MR-05", "CI-05"].includes(row.id));
  if (pair && /别查|别看|不查|不想|不考虑|不谈|不必|忽略|跳过/u.test(intent)) return;
  // “份额下降了吗” is not a past price cut. Keep any other action in the
  // sentence, and never apply this exception to a price trial.
  const actions = pair ? intent.replace(/(?:份额|占比|名次|排名|排位|位次|市场位置)\s*(?:下?降|上?涨)了(?=[吗么呢嘛?;,。!]|$)/gu, "") : ctx.prompt;
  if (/已(?:经)?(?:涨|降)|[涨降]了/u.test(actions)) return;
  const ordered = matches.map(row => ({ row, index: intent.search(goals.get(row.id) ?? /(?!)/u) }));
  if (ordered.some(({ index }) => index < 0)) {
    if (pair) return separatePositionAndPurchase(matches, ctx, intent);
    return;
  }
  const trial = matches.some(row => row.id === "PS-01");
  if (trial && (!/保(?:住|持|持住)?(?:销额|销售额)|持平|需要多卖|要多卖|试算|要不要降|有用吗/u.test(ctx.prompt) ||
    [...ctx.prompt.matchAll(/(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*[%％]/gu)].length > 1)) return;
  const inputs = trial ? trialInputs(ctx) : {};
  return ordered.sort((a, b) => a.index - b.index).map(({ row }) =>
    inputs[row.id] ? { ...row, input: inputs[row.id] } : row);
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
  const remember = item => receipts.push({ question: item.question, source: item.source, version: item.version,
    selection: item.actionSource, retried: item.retried, presentationFailure: item.presentationFailure });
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
  // An unanswered study is not necessarily a legitimate request for input.
  // Preserve the pre-read decision separately from the delivered receipts.
  first.binding.additional = primary.additional.map((item, i) => ({
    question: primary.study.sequence[i + 1], clarification: item.missing,
  }));
  return { ...first, report, text: report + "\n\n" + first.action, sections };
}
