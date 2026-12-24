// One neutral record per eligible product, regardless of nomination or question order.
// Never infer competitive advantage from missing text, registration or a shared unit.
export const valueMethod="portfolio-value-v2";

export function valueFacts(row,facts,reader){
  const keys=Object.keys(facts.edges);
  const packet=reader(row,facts,keys);
  const aliases=new Map(Object.entries(facts.members).map(([k,v])=>[v.sku,k]));
  const observations=new Map();
  for(const d of packet.directions){
    for(const side of ["owner","other"]){
      const sku=d[side];
      const recent=d.weekly.slice(-4).map(w=>{
        const v=w[side];
        return [v.units,v.price,v.share];
      });
      observations.set(sku,recent);
    }
  }
  const values={...facts.values};
  for(const p of packet.products){
    const quotes=new Map(p.quotes.map(q=>[q.id,q.value]));
    const reasons=p.reasons.map(r=>[r.id,r.role,r.benefit,
      [...new Set(r.uses.map(u=>u.criterion||u.question).filter(Boolean))],
      r.refs.map(k=>quotes.get(k))]);
    values[aliases.get(p.sku)??p.sku]={model:p.model,recent:observations.get(p.sku),
      parameters:p.parameters.map(v=>[v.label||v.field,v.value,v.boundary??null]),reasons};
  }
  return {...facts,values};
}

const grounds=new Set([
  "比较对象或口径需要区分",
  "发生先后不足以支持归因",
  "同类替代品限制了差异化判断",
  "证据不支持因果或溢价结论",
  "执行条件超出资料范围",
  "价值没有影响具体工作",
  "市场事实足以支持当前安排",
  "产品依据支持有限的分工或比较"
]);

export function parseImpact(p,plan){
  if(!p || !["changes","context","market","thin"].includes(p.effect) ||
    typeof p.hold!=="boolean" || !Array.isArray(p.omit) ||
    !p.omit.every(k=>typeof k==="string" && Object.hasOwn(plan.local,k)) ||
    !grounds.has(p.note))
    throw Error("按要求返回 effect、hold、omit 和原样选取的 note，omit 只能列局部分工键");
  return {hold:p.hold,omit:[...new Set(p.omit)],note:p.note,effect:p.effect};
}
