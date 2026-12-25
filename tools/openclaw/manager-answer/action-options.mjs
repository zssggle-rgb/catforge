import { comparable } from "./value-comparison.mjs";
// A candidate licenses one investigation, never a causal conclusion.
// Repeat the comparison with each week removed on either side. A range
// crossing zero is a limitation, not a probability or a reason to rerun.
const sum = (cells, key) => cells.reduce((s,c) => s + Number(c[key]), 0);
const round = n => n == null ? null : +n.toFixed(2);
const ratio = (a,b) => b > 0 ? a / b : null;
const windows = cells => [cells, ...cells.map((_,i) => cells.filter((_,j) => i !== j))];
const bounds = list => list.some(n => n == null) ? null : [Math.min(...list), Math.max(...list)];
const movement = (a,b) => a && b ? [round(b[0]-a[1]), round(b[1]-a[0])] : null;
const weak = range => range && range[1] < 0;
const rising = range => range && range[0] > 0;

export function compare(own, other, metric) {
  const half = start => {
    const a = windows(own.slice(start,start+4)), b = windows(other.slice(start,start+4));
    const mean = w => ratio(sum(w,"revenue"),sum(w,"units"));
    const x = sum(a[0],metric), y = sum(b[0],metric);
    const shares = a.map((row,i) => {
      const n = sum(row,metric);
      return ratio(100*n,n + sum(b[i],metric));
    });
    const gaps = a.map((row,i) => {
      const l = mean(row), r = mean(b[i]);
      return l == null || r == null ? null : l-r;
    });
    return {x,y,share:bounds(shares),gap:bounds(gaps)};
  };
  const a = half(0), b = half(4);
  const shift = movement(a.share,b.share);
  const spread = movement(a.gap,b.gap);
  const delta = ratio(b.x*a.y - a.x*b.y, a.x+a.y);
  return {shift,spread,delta:round(delta),premium:!!(rising(spread) && round(b.gap[0]) > 0),
    opposed:b.x<a.x && b.y>a.y};
}

export function actionOptions(inputs, facts, goal) {
  const field = goal === "销额" ? "revenue" : "units";
  const own = inputs.products.find(p => p.role === "subject").sku;
  const options = {};
  for (const panel of inputs.panels) {
    const {channel,series,totals,included} = panel;
    const entries = Object.entries(facts).filter(([,f]) => f.channel === channel);
    const [market] = entries.find(([,f]) => ["market","gap"].includes(f.kind));
    const rows = series[own];
    const add = (action,ref,info) => {
      options[action+"-"+ref] = {action,ref,market,channel,sku:facts[ref].sku,...info};
    };
    if (!included.includes(own) || panel.comparable < 2 || !rows.every(Boolean)) {
      add("sample",market,{trend:"缺基线"});
      continue;
    }
    const rest = totals.map((r,i) => ({units:Number(r.units)-Number(rows[i].units),
      revenue:Number(r.revenue)-Number(rows[i].revenue)}));
    const {shift} = compare(rows,rest,field);
    const trend = weak(shift) ? "持续弱" : rising(shift) ? "持续强" :
      !shift ? "缺分母" : shift[0]===0 && shift[1]===0 ? "持平" : "方向不稳";
    const tail = a => round(ratio(Number(a.at(-1).units)*100,sum(a.slice(4),"units")));
    const info = {trend,shift,ownLast:tail(rows),restLast:tail(rest)};
    add("observe",market,info);
    if (!shift || trend === "方向不稳") add("sample",market,info);
    // Missing reports are not zero. A break in recorded sales only warrants
    // checking availability if the rest of the market kept trading.
    const breaks = rows.flatMap((r,i) => i>=4 && +r.units===0 && rest[i].units>0 ? [inputs.weeks[i]] : []);
    if (breaks.length && rows.slice(0,4).every(r => +r.units>0))
      add("supply",market,{...info,breaks});
    for (const [ref,f] of entries) {
      if (!["peer","sibling"].includes(f.kind)) continue;
      const comparison = compare(rows,series[f.sku],field);
      if (!weak(comparison.shift)) continue;
      const pair = {trend,...comparison};
      add(f.kind==="peer" ? "rival" : "terms",ref,pair);
      // A price or copy experiment requires adverse market AND external
      // evidence. Internal mix alone is never enough.
      if (weak(shift) && f.kind==="peer" && comparison.opposed && included.includes(f.sku)) {
        if (comparison.premium) add("price",ref,pair);
        const claims = sku => inputs.products.find(p=>p.sku===sku)?.sources.filter(v=>v.kind==="claim") ?? [];
        const right = claims(f.sku);
        if (claims(own).some(x=>right.some(y=>!inputs.axes ||
          comparable({...x,sku:own},{...y,sku:f.sku},inputs.axes,inputs.outcomes?.[f.sku])))) add("message",ref,pair);
      }
    }
  }
  return options;
}

export const labels = {
  observe:"跟踪下一完整周", sample:"确认可比范围", supply:"核查成交中断期间的可售条件",
  terms:"核对同门选购分工", rival:"核对外部竞争压力",
  message:"评估单项卖点对照", price:"评估小范围试价",
};

export function channelFacts(panel, scope) {
  const rows = panel.series[scope.sku].slice(4);
  if (!panel.included.includes(scope.sku) || !rows.every(Boolean)) return null;
  const bySales = scope.goal==="销额";
  const key = bySales ? "revenue" : "units";
  const totals = panel.totals.slice(4);
  const shares = rows.map((r,i)=>round(ratio(100*Number(r[key]),Number(totals[i][key]))));
  const sequence = shares.includes(null) ? "部分周无分母" :
    shares.every((n,i)=>!i || n>shares[i-1]) ? "逐周上升" :
    shares.every((n,i)=>!i || n<shares[i-1]) ? "逐周下降" : "未呈单向连续变化";
  const unit = bySales ? "元" : "台";
  return panel.channel+"本期本款"+round(sum(rows,key))+unit+"，固定组"+round(sum(totals,key))+unit+
    "，各周份额"+shares.map(n=>n??"未知").join("→")+"%，"+sequence+"。";
}

// Use the same cohort and aligned weeks. Removing a partner changes the
// denominator only. It cannot simulate where their orders would have gone.
export function pairScope(inputs, scope, {channel,sku}) {
  const {included,series,totals} = inputs.panels.find(p=>p.channel===channel);
  const metric = scope.goal==="销额" ? "revenue" : "units";
  if (!included.includes(sku) || !included.includes(scope.sku)) return {joint:null,without:null};
  const cells = totals.map((r,i)=>({own:+series[scope.sku][i][metric], other:+series[sku][i][metric], total:+r[metric]}));
  const range = fn => {
    const period = start => bounds(windows(cells.slice(start,start+4)).map(w=>
      fn(sum(w,"own"),sum(w,"other"),sum(w,"total"))));
    return movement(period(0),period(4));
  };
  return {joint:range((a,b,t)=>ratio(100*(a+b),t)),without:range((a,b,t)=>ratio(100*a,t-b))};
}

export function followUp(inputs, scope, selected) {
  const {action,premium} = selected;
  if (!["terms","rival"].includes(action)) return null;
  const {joint,without} = pairScope(inputs,scope,selected);
  const checked = "本期已复算双款内部占比及价差。" + (joint ?
    "两款合计占固定组的份额变化"+joint.join("至")+"个百分点。" : "无共同可比口径，不合并份额。") +
    (without ? "仅从分母剔除对照后，本款份额变化"+without.join("至")+"个百分点。" : "");
  const next = "下一完整周，" + (premium ?
    "若同条件价差收窄而相对位置仍弱，转查升级利益是否清晰。若同步改善，再评估价格对照，不能据此归因。" :
    "若相对弱势延续，核对相同成交条件下的选购理由。若相对位置恢复，降低这项核查的优先级。") +
    (action==="terms" && joint ? "同时跟踪两款合计份额，避免只追求内部占比。" : "");
  return {joint,without,checked,next};
}

export function describe(option, model, goal) {
  const {action,channel,trend,shift,spread,delta,premium,ownLast,restLast,breaks} = option;
  const lead = channel + " · " + (model ? model+" · " : "") + labels[action];
  const span = x => x ? x.join("至") : "未知";
  const show = n => n == null ? "未知" : n+"%";
  if (spread !== undefined)
    return lead + "。固定组" + trend + "，双款内部占比变化" + span(shift) + "个百分点，结构差" +
      delta + (goal==="销额" ? "元" : "台") + "，均价差变化" + span(spread) + "元。" +
      (premium ? "溢价扩大稳定，核对升级利益能否支撑差价。" : "不能据此认定持续溢价扩大。");
  return lead+"。固定组"+trend+(shift===undefined ? "" :
    "，份额变化"+span(shift)+"个百分点，末周销量占比本款"+show(ownLast)+"、组内其余款"+show(restLast))+
    (breaks ? "，本款有报零成交且其余款有成交："+breaks.join("、") : "")+"。";
}
