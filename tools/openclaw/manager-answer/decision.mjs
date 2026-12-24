import { buildFacts } from "./decision-facts.mjs";
import { reviewDecision } from "./decision-review.mjs";
import { operatingCase } from "./operating-case.mjs";
import { judgeCase, judgmentSections } from "./operating-judgment.mjs";
import { renderPortfolio } from "./portfolio-reader.mjs";
import { weeklyBrief } from "./weekly-brief.mjs";
import { explainValues } from "./value-comparison.mjs";
import { channelFacts } from "./action-options.mjs";
import diagnosis from "./studies/BA-06.mjs";

function priceNote(data, channel) {
  const sale = data.price_adjustment;
  const row = channel?.series[data.price_adjustment.product.sku]?.at(-1);
  if (!row || !(Number(row.units) > 0)) return "末周缺可比成交，不把历史试算当作当前报价。";
  const last = Number(row.revenue) / Number(row.units);
  const lower = sale.price_options.find(p => p.action === "lower");
  const extra = lower && Number(lower.test_price_cny) >= last ?
    "下调情景的价格仍不低于末周均价，不能据此认定今天降了价。" : "";
  return "同渠道末周成交均价" + last.toFixed(2) + "元。" + extra +
    "四周保额门槛不预测销量。先核同链接有效权益和当前官方可调价。";
}

const goals = { "CR-05": "把近期成交压力与长期主榜分开看。", "CR-06": "指定比较保留原对象，另查影响经营的对手。",
  "CS-01": "以下首屏为备选稿，先判断它能否解决选购疑问。未通过同题审核的利益只供内部核查。",
  "BA-06": "市场项按前期份额折算，相对项为本款实际变化扣除市场项。",
  "PS-01": "维持核准价。下方试算仅使用指定对象，历史对照另列。" };

export function breakdown(row, key) {
  const item = row[key];
  const label = row.channel + (key === "units" ? "销量拆分" : "销额拆分");
  const fmt = n => n == null ? "未知" : Number(n).toFixed(2) + item.unit;
  const summary = "本款" + fmt(item.previous) + "→" + fmt(item.current) + "。";
  if (item.status !== "comparable") return [label, summary + "缺少完整可比基线，不归因。"];
  const delta = Number(item.current) - Number(item.previous);
  return [label, summary + "实际变化" + fmt(delta) + "，市场项" +
    fmt(delta - Number(item.relative_delta)) + "，相对项" + fmt(item.relative_delta) + "。"];
}

function render(task, data, result, ledger, context, review) {
  const { facts, sources, scope } = context;
  const { final: p, action } = review;
  const sections = [];
  const insert = (label, body, importance = "重点") => sections.push({label, body, importance});
  const trade = task.question === "BA-06" && diagnosis.tradeoff(task);
  const subject = context.model;
  const operating = task.question === "BA-06";
  const headline = operating ? subject + "　" + p.issue :
    task.question === "CS-01" ? "以下为有证据的页面备选，尚未证明能解决当前经营问题。" + result.headline : result.headline;
  const terms = task.question === "PS-01" ? priceNote(data,
    ledger.decision_inputs.panels.find(c => c.channel === task.args.channel)) : "";
  if (!operating) insert("经营重点", p.issue + " " + goals[task.question] + terms);
  if (operating && !trade) {
    insert("计算口径", goals[task.question]);
    for (const row of data.assessment.channels) {
      insert(...breakdown(row,"units"));
      insert(...breakdown(row,"revenue"),"详情");
    }
  }
  insert("本周决定",review.priority+"。"+review.external+"。"+review.focus);
  if (review.reasoning) {
    insert("要解决的问题",review.reasoning.question);
    insert("选购依据",review.reasoning.text);
  }
  const records = ledger.decision_inputs.panels.map(panel=>channelFacts(panel,scope)).filter(Boolean);
  if (records.length) insert("规模与逐周走势",records.join("\n"));
  insert("取舍", p.reason);
  if (review.comparison) insert("备选核查",review.comparison,"详情");
  insert("优先理由（模型意见）",p.whyFirst,"详情");
  insert("复算范围","前后各四周分别保留全期或去掉任一周，交叉比较。结构差按前期双款占比折算，不能当作流失或追回量。","详情");
  const objection = review.limits.find(row => row.id === review.challenge.ref);
  insert("反方核查", objection.text);
  if (review.objectionSource) insert("反方价值依据",
    context.products[facts[review.objectionSource.ref].sku]+" 与本款对照（本款在前）　"+review.objectionSource.text,"详情");
  insert("反方意见（以逐周复算为准）",review.challenge.reason,"详情");
  insert("裁决", review.disposition + "。" + p.response);
  for (const item of review.limits) {
    if (item !== objection) insert(item.anchor ? "程序补充对照" : "适用范围",item.text,"详情");
  }
  const markets = Object.entries(facts).filter(([,f]) => f.kind === "market" || f.kind === "gap");
  const selected = [...new Set([p.support, p.counter, p.peer].filter(Boolean))];
  for (const id of selected) insert(id === p.support ? "依据" : id === p.counter ? "反查" : "对外参照", facts[id].text);
  const value = sources[p.value];
  const pair = review.valueComparison;
  if (pair) for (const [label,body] of explainValues(pair,sources)) insert(label,body,"详情");
  for (const quote of review.quotes)
    insert("内部核对", quote.model+" "+quote.label+"，厂家原文「"+quote.value+"」。不能据此认定独有或购买动因。","详情");
  if (!pair && review.selected.sku!==scope.sku && !review.quotes.length)
    insert("价值边界","未引用双方同题宣传依据，只支持查证。不判定产品缺少某项能力或差价是否合理。","详情");
  const follow = review.follow;
  if (follow) {
    insert("已核事项",follow.checked);
    insert("何时改判",follow.next,"核查");
  }
  insert(follow ? "备选情形，以已核事实为准" : "何时改判",
    [p.ifYes,p.ifNo].join("\n"),follow ? "详情" : "核查");
  // The original single-study checklist must not issue a second operating instruction.
  if (!operating) sections.push(...result.sections);
  else if (!trade) sections.push(...result.sections.filter(s =>
    s.label.endsWith("反例与核查") || s.label.endsWith("重点跟踪") || s.label === "资料与限制"));
  for (const [id, entry] of markets) {
    if (!selected.includes(id)) insert("市场对照", entry.text, "详情");
  }
  insert("判断范围", scope.segment + "，" + scope.weeks[0] + "至" + scope.weeks.at(-1) +
    "，前后各四周。渠道分别统计，份额限连续可比样本。组合变化不证明转单。", "详情");
  const report = [headline, ...sections.map(s => s.label + "　" + s.body)].join("\n\n");
  return { ...result, headline, sections, report, text: report + "\n\n" + action, action, actionSource: "agent",
    decision: { key: context.key, scope, analysis: ledger.analysis_id, ...review,
      market: markets.map(([id,entry]) => ({id,...entry})),
      cited: selected.map(id => ({id,...facts[id]})), evidence: value?.evidence_id, status: "reviewed" } };
}

function renderJudgment(task, data, result, ledger, board, review) {
  const sections=judgmentSections(board,review);
  const issue=review.audit.flags.includes("default-unconfirmed")?review.plan:review.final.issue;
  const headline=task.question==="BA-06" ? board.subject+"　"+issue :
    (task.question==="CS-01" ? "以下首屏为备选稿，尚未证明能解决当前经营问题。" : "")+result.headline;
  if (task.question!=="BA-06") {
    const terms=task.question==="PS-01" ? priceNote(data,
      ledger.decision_inputs.panels.find(c=>c.channel===task.args.channel)) : "";
    sections.unshift({label:"经营重点",body:issue+" "+goals[task.question]+terms,importance:"重点"});
    sections.push(...result.sections);
  } else if (!diagnosis.tradeoff(task)) {
    for (const row of ledger.assessment.channels)
      for (const key of ["units","revenue"]) {
        const [label,body]=breakdown(row,key);
        sections.push({label,body,importance:"详情"});
      }
    sections.push(...result.sections.filter(s=>s.label.endsWith("反例与核查") ||
      s.label.endsWith("重点跟踪") || s.label==="资料与限制"));
  }
  const report=[headline,...sections.map(v=>v.label+"　"+v.body)].join("\n\n");
  return {...result,headline,report,sections,action:review.action,actionSource:"agent",
    text:report+"\n\n"+review.action,decision:{...review,status:"reviewed",analysis:ledger.analysis_id}};
}

function limited(task, result, error) {
  const headline = diagnosis.tradeoff(task) && task.question === "BA-06" ?
    "经营优先项待复核。先维持当前方案。" : result.headline;
  const action = "统一经营审查未完成。先复核同渠道、同名单及权益，暂不据此改价或投放。";
  const sections = task.question === "BA-06" && diagnosis.tradeoff(task)
    ? result.sections.filter(x => x.label.endsWith("重点跟踪") || x.label === "研究对象") : result.sections;
  const report = [headline, ...sections.map(s => s.label + "　" + s.body)].join("\n\n");
  return { ...result, headline, sections, report, action, text: report + "\n\n" + action,
    actionSource: "default", decision: { status: "limited", stage: error.stage || "verification" } };
}

// A cache belongs to exactly one authorised runtime. Re-read and validate before every reuse.
// Never cache incomplete output, user prompts or a requested price scenario.
export function createDecisionReader(read, complete, receipts=new Map(), portfolio=null) {
  const cache = new Map();
  return async function apply(task, data, result, signal) {
    if (!Object.hasOwn(goals,task.question) || result.models.length || !result.subjects?.length) return result;
    const resolved = data.record?.category;
    if (task.question === "CR-05" && (resolved?.subject_role
        ? resolved.subject_role !== "own" : !task.args.own)) return result;
    const model = result.subjects[0];
    const category = data.scope?.category_code ?? data.category_code ?? task.args.category_code;
    if (!category) return result;
    const args = { view: "diagnosis", own: model, category_code: category, version: result.version, lookup: "model" };
    const goal = task.question === "BA-06" && /保住?销(?:售)?额|保额/u.test(task.prompt) ? "销额" : "销量及市场份额";
    try {
      const primary = task.question === "BA-06" && !task.args.channel && !task.args.sibling;
      const ledger = primary ? data : await read("analyze_key_product_performance",args,signal);
      const context = buildFacts(ledger,primary ? task.args : args,model,goal);
      if (!context) return task.weekly ? limited(task,result,{stage:"inputs"}) : result;
      if (context.scope.version !== result.version || context.scope.category_code !== category ||
          (resolved?.sku && resolved.sku !== context.scope.sku) ||
          (resolved?.edition && resolved.edition !== context.scope.edition))
        throw Error("决策版本变化");
      if(primary && task.weekly) return weeklyBrief(result,ledger);
      if(primary && portfolio) return renderPortfolio(result,ledger,portfolio(ledger,goal));
      const board = ledger.decision_inputs.products.some(p => p.purchase)
        ? operatingCase(context, ledger.decision_inputs, receipts) : null;
      const key = board?.key ?? context.key;
      let review = cache.get(key);
      if (!review) {
        review = board ? await judgeCase(board, context.sources, complete, signal)
          : await reviewDecision(context, complete, signal);
        if (cache.size >= 64) cache.delete(cache.keys().next().value);
        cache.set(key, structuredClone(review));
      }
      return board ? renderJudgment(task, data, result, ledger, board, structuredClone(review))
        : render(task, data, result, ledger, context, structuredClone(review));
    } catch (error) {
      signal.throwIfAborted();
      return limited(task,result,error);
    }
  };
}
