// One decision per channel, with multiple possible reference products. An
// observed shift does not grant a new comparison study or trial permission.
import {recentChange} from "./operating-trends.mjs";

function portfolio(channel, own, weeks) {
  const roster=[own,...channel.pairs.filter(p=>p.role==="sibling").map(p=>p.sku)];
  const members=roster.filter(k=>channel.products[k].result);
  const result={roster,members,recent:null};
  if (!members.includes(own)) return result;
  const amounts=channel.fixed.map((total,i)=>{
    const parts=members.map(k=>channel.products[k].values[i]);
    if (parts.some(v=>v==null) || total==null) return null;
    const sum=parts.reduce((a,b)=>a+b,0);
    if (sum>total+1e-6) throw Error("组合超出固定组");
    return sum;
  });
  result.recent=recentChange(amounts.slice(-4),channel.fixed.slice(-4),weeks.slice(-4));
  return result;
}

export function weeklyChoices(trends,issues) {
  const {sku:own,weeks}=trends.scope;
  return trends.channels.map(panel=>{
    const {channel}=panel;
    const refs=new Map(issues.groups.flatMap(g=>g.observations
      .filter(o=>o.channel===channel).map(o=>[g.sku,o.id])));
    if (!refs.has(own)) throw Error("缺少本款市场问题");
    const choice={channel,market:refs.get(own),portfolio:portfolio(panel,own,weeks),
      internal:[],external:[],references:[]};
    for (const p of panel.pairs) {
      const id=refs.get(p.sku);
      if (!p.joint) {
        if (id) choice.references.push(id);
        continue;
      }
      if (!id && (!panel.fixed.slice(0,4).some(Boolean) || !panel.fixed.slice(4).some(Boolean))) continue;
      if (!id) throw Error("同组竞争比较遗漏");
      choice[p.role==="sibling" ? "internal" : "external"].push(id);
    }
    return choice;
  });
}

// Check a structured observation, not arbitrary prose. The last two changes
// need three known observations. A future window cannot already have occurred.
export function movementState(board,{id,metric,direction,after=null}) {
  const e=board.evidence[id];
  const choice=board.choices.find(c=>c.channel===e?.channel);
  const panel=board.trends.channels.find(c=>c.channel===choice?.channel);
  const pair=panel?.pairs.find(p=>p.sku===e?.sku);
  const weeks=board.scope.weeks.slice(-4);
  if (!choice || ![choice.market,...choice.internal,...choice.external].includes(id) ||
      !["up","down"].includes(direction) || after!==null && !weeks.includes(after)) return "unknown";
  const sources={share:panel.products[e.sku].result?.market, mix:pair?.mix,
    joint:pair?.joint?.market, portfolio:choice.portfolio};
  const recent=sources[metric]?.recent;
  if (!recent || recent.weekly.slice(-3).some(v=>!Number.isFinite(v))) return "unknown";
  if (after!==null && weeks.indexOf(after)>1) return "pending";
  const [a,b,c]=recent.weekly.slice(-3);
  return (direction==="up" ? a<b && b<c : a>b && b>c) ? "met" : "unmet";
}

const span=r=>r && [r.early,r.late];
function summary(r) {
  if (!r) return null;
  return {share:span(r),weekly:r.weekly,stability:r.stability,omit:r.sensitive,equivalent:r.equivalent};
}

// The LLM sees each channel baseline once, and only comparable observations
// for its alternatives. The full ledger stays available to the verifier.
export function choiceView(board) {
  return board.choices.map(({channel,market,portfolio,internal,external,references})=>{
    const ch=board.trends.channels.find(c=>c.channel===channel);
    const view=id=>{
      const sku=board.evidence[id].sku;
      const {result,values}=ch.products[sku];
      if (!result) return null;
      const recent=result.market.recent;
      const scope=result.disagreement.includes("recent") ? "近期口径分歧" :
        result.observed?.recent.direction==null || recent.direction==null ? "口径对照待核" : "近期两种口径方向一致";
      return {...summary(recent),scope,observed:span(result.observed?.recent),
        actual:values.slice(-4),last:result.last};
    };
    const pair=id=>{
      const sku=board.evidence[id].sku;
      const p=ch.pairs.find(v=>v.sku===sku);
      return {id,product:board.products[sku],signal:p.signal,other:view(id),mix:p.mix.recent.weekly,
        joint:span(p.joint.market.recent),gap:p.gap.slice(-4)};
    };
    return {channel,market,subject:view(market),coverage:[portfolio.members.length,portfolio.roster.length],
      portfolio:summary(portfolio.recent),internal:internal.map(pair),external:external.map(pair),references};
  });
}

export function reviewWindow(board,watch) {
  if (watch===null) return null;
  const {id,metric,direction}=watch??{};
  const metrics={share:"固定组份额",mix:"本款在双款内占比",joint:"两款合计份额",portfolio:"本品牌组合份额"};
  const ref=board.evidence[id];
  if (!ref || !["up","down"].includes(direction) || !Object.hasOwn(metrics,metric) ||
      !board.choices.some(c=>metric==="portfolio" ? c.market===id :
        (metric==="share" && c.market===id) || c.internal.includes(id) || c.external.includes(id)))
    throw Error("watch 选同组问题，组合用市场编号，双款用对照编号，缺依据填 null");
  const through=board.scope.weeks.at(-1);
  const state=movementState(board,{id,metric,direction});
  const own=board.products[board.scope.sku], other=board.products[ref.sku];
  const product={share:other,portfolio:"授权同品牌组合",mix:own+"（对照"+other+"）",joint:own+"与"+other}[metric];
  return {id,channel:ref.channel,product,metric:metrics[metric],through,
    direction:direction==="up"?"连续两周上升":"连续两周下降",state};
}
