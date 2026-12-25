// Recalculate from weekly receipts. Missing values never enter the denominator as zero.
import { createHash } from "node:crypto";
import { verify } from "./studies/BA-06-verify.mjs";
import { stressTest } from "./counterevidence.mjs";
import { actionOptions } from "./action-options.mjs";
import { prepareReview } from "./operating-brief.mjs";

const digest = data => createHash("sha256").update(JSON.stringify(data)).digest("hex");
const sum = (rows, field = "units") => rows.reduce((n, r) => n + Number(r[field]), 0);
const avg = rows => sum(rows) ? sum(rows, "revenue") / sum(rows) : null;
const pct = (a, b) => b > 0 ? 100 * a / b : null;
const fmt = n => Number.isFinite(n) ? String(+n.toFixed(2)) : "未知";
const path = (...numbers) => numbers.map(fmt).join("→");
const direction = (left, right) => left == null || right == null ? "未知" :
  left === right ? "持平" : right > left ? "上升" : "下降";
const priceOrder = d => d == null ? "未知" : Number(d.toFixed(2)) === 0 ? "同价" : d > 0 ? "本款较高" : "本款较低";
const diff = (a, b) => a == null || b == null ? null : a - b;
const halves = rows => [rows.slice(0, 4), rows.slice(4)];
const check = ok => { if (!ok) throw Error("经营事实与诊断不一致"); };
const valid = x => x != null && /^\d+(\.\d+)?$/.test(String(x)) && Number.isFinite(Number(x));

function market(panel, sku, row, add) {
  const own = panel.series[sku];
  const scope = panel.channel + "固定" + panel.comparable + "/" + panel.members + "款";
  if (!row.market || !panel.included.includes(sku)) {
    add("gap", scope + "，本款缺完整可比基线。", sku);
    return;
  }
  check(row.market.cohort_sha256 === panel.cohort && row.market.comparable_other_skus + 1 === panel.comparable);
  const [a, b] = halves(own), [p, t] = halves(panel.totals);
  const prior = pct(sum(a), sum(p)), now = pct(sum(b), sum(t));
  for (const [value, benchmark] of [[prior, row.market.units.previous_share_pct],
    [now, row.market.units.current_share_pct]]) {
    check(value === null ? benchmark == null : benchmark != null && Math.abs(value - Number(benchmark)) < 1e-6);
  }
  const tail = b.slice(-1);
  add("market", scope + "，全组" + path(sum(p), sum(t)) + "台，本款" + path(sum(a), sum(b)) +
    "台，量份额" + path(prior, now) + "%，额份额" +
    path(pct(sum(a,"revenue"), sum(p,"revenue")), pct(sum(b,"revenue"), sum(t,"revenue"))) +
    "%，按原份额相对差" + fmt(prior == null ? null : sum(b) - prior * sum(t) / 100) +
    "台。成交均价前期、本期、末周" + path(avg(a), avg(b), avg(tail)) + "元。本款销量" +
    direction(sum(a),sum(b)) + "，量份额" + direction(prior, now) + "。", sku);
  add("sensitivity", panel.channel + "末周占四周销量，本款" + fmt(pct(sum(tail), sum(b))) +
    "%，全组" + fmt(pct(sum(t.slice(-1)), sum(t))) + "%。依次去掉本期各周后，本款量份额相对前期分别变化" +
    b.map((_, i) => fmt(diff(pct(sum(b) - Number(b[i].units), sum(t) - Number(t[i].units)), prior))).join("、") +
    "个百分点。", sku);
}

function compare(panel, own, other, add) {
  const left = panel.series[own.sku], right = panel.series[other.sku];
  const prefix = panel.channel + (other.role === "peer" ? "主榜第" + other.rank + "位 " : "同门 ") + other.model;
  if ([...left, ...right].some(x => !x)) {
    add("incomplete", prefix + "，本款或对方报送不齐。对方近四周有报" + right.slice(4).filter(Boolean).length +
      "周，不能推断转单。", other.sku);
    return;
  }
  const [a,b] = halves(left), [c,d] = halves(right);
  const pair = (x,y) => pct(sum(x), sum(x) + sum(y));
  const gap = (x,y) => diff(avg(x), avg(y));
  const [p,t] = halves(panel.totals);
  const together = [own,other].every(x => panel.included.includes(x.sku));
  const combo = together ? "，双方合计占固定组" +
    path(pct(sum(a)+sum(c),sum(p)), pct(sum(b)+sum(d),sum(t))) + "%" : "";
  const gaps = [gap(a,c),gap(b,d),gap(b.slice(-2,-1),d.slice(-2,-1)),gap(b.slice(-1),d.slice(-1))];
  add(other.role, prefix + "，对方" + path(sum(c),sum(d)) + "台（销量" + direction(sum(c),sum(d)) +
    "）。本款占双方销量" +
    path(pair(a,c),pair(b,d)) + "%" + combo + "。本款减对方均价（元），前期、本期" +
    path(...gaps.slice(0,2)) + "，末两周依次" + path(...gaps.slice(2)) +
    "。成交均价对比，前期、本期、倒数第二周、末周依次为" + gaps.map(priceOrder).join("、") + "。", other.sku);
}

export function buildFacts(data, args, model, goal) {
  verify(data, { args });
  return assembleFacts(data, model, goal);
}

export function assembleFacts(data, model, goal) {
  const inputs = data.decision_inputs;
  if (!inputs) return;
  const { products, panels, weeks, edition, market: segment } = inputs;
  const own = products.find(p => p.role === "subject");
  check(own?.sku === data.own.identity.sku && model === data.own.identity.model &&
    products.filter(p => p.role === "subject").length === 1 && new Set(products.map(p => p.sku)).size === products.length &&
    panels.length === data.channels.length && weeks.length === 8 &&
    weeks.every((w,i) => w === data.weekly_edition.weeks.at(i-8)));
  const facts = {}, sources = {};
  for (const [i, panel] of panels.entries()) {
    const row = data.channels[i];
    check(row.channel === panel.channel && panel.totals.length === 8 &&
      panel.totals.every(Boolean) && panel.comparable <= panel.members);
    for (const product of products) check(panel.series[product.sku]?.length === 8);
    for (const cell of [panel.totals, ...Object.values(panel.series)].flat()) {
      check(cell === null || valid(cell.units) && valid(cell.revenue));
    }
    for (const sku of panel.included) check(panel.series[sku]?.every(Boolean));
    for (const [j, cells] of halves(panel.series[own.sku]).entries()) {
      const period = j ? row.own.current : row.own.previous;
      if (cells.every(Boolean)) check(period.units != null && period.revenue != null &&
        Math.abs(Number(period.units) - sum(cells)) < 0.00001 &&
        Math.abs(Number(period.revenue) - sum(cells,"revenue")) < 0.00001);
    }
    const add = (kind, text, sku) => {
      facts["F" + (Object.keys(facts).length + 1)] = { kind, text, sku, channel: row.channel };
    };
    market(panel, own.sku, row, add);
    for (const other of products) if (other !== own) compare(panel, own, other, add);
  }
  for (const product of products) {
    for (const source of product.sources) {
      sources["V" + (Object.keys(sources).length + 1)] = { ...source, sku: product.sku, model: product.model };
    }
  }
  const scope = { ...data.scope, sku: own.sku, version: data.version, edition, weeks, goal, segment };
  const context = { key: digest(["action-review-v4",scope,inputs]), scope, facts, sources,
    axes:inputs.axes, outcomes:inputs.outcomes, places:data.position?.places?.filter(p=>p.market===segment) ?? [],
    options:actionOptions(inputs,facts,goal), products:Object.fromEntries(products.map(p=>[p.sku,p.model])),
    stress:stressTest(inputs,goal), model: own.model };
  context.brief = prepareReview(context,inputs);
  return context;
}

// Only the typed references, not raw metadata or user prompts, go to the model.
export function researchView({ scope, model, facts, brief }) {
  return { subject: model, market: scope.segment, objective: scope.goal, weeks: scope.weeks,
    facts: Object.fromEntries(Object.entries(facts).map(([k,v]) => [k,v.text])),
    comparisons:brief?.comparisons ?? {}, values:brief?.values ?? {} };
}
