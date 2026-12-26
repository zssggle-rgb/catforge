// All three reviewers see the same small, source-bound comparison. A citation
// belongs to one pair, never to all products sharing a category label.
import { compareValues, comparisonOptions, outcomeTexts, pairText } from "./value-comparison.mjs";
import { pairScope, followUp } from "./action-options.mjs";

function evidence(pair, sources) {
  const items = {};
  const counts = {};
  const add = (type, title, refs) => {
    const id = type + (counts[type] = (counts[type] ?? 0) + 1);
    const text = title+"（"+refs.map(k=>sources[k].value).join(" / ")+"）";
    items[id] = {refs,text};
  };
  for (const row of pair.shared) if (row.example) add("C",row.name,row.example);
  for (const {left,right} of pair.fields) {
    if (!left || !right) continue;
    const a = sources[left], b = sources[right];
    add(a.value===b.value ? "S" : "D",a.label,[left,right]);
  }
  for (const [type,side] of [["A",pair.left],["B",pair.right]]) {
    for (const group of side) {
      const ref = [...group.refs].sort((x,y)=>[...sources[y].value].length-[...sources[x].value].length ||
        (sources[x].evidence_id < sources[y].evidence_id ? -1 : sources[x].evidence_id > sources[y].evidence_id ? 1 : 0))[0];
      add(type,group.label,[ref]);
    }
  }
  return items;
}

// A manufacturer may promote a feature that both products have. Surface
// the paired field alongside that statement, including disconfirming matches.
function fieldChecks(items,sources) {
  const fields = new Map();
  for (const [id,item] of Object.entries(items)) {
    if (id.startsWith("S") || id.startsWith("D")) fields.set(sources[item.refs[0]].field,id);
  }
  const links = [];
  for (const [id,item] of Object.entries(items)) {
    if (!/^[AB]/.test(id)) continue;
    const keys = sources[item.refs[0]].links.flatMap(link=>link.parameters);
    for (const key of new Set(keys)) if (fields.has(key)) {
      const field = fields.get(key);
      links.push({claim:id,field,check:field.startsWith("S") ?
        "登记相同，比较实现和维护体验，不能靠有无区分" : "登记不同，核对能否改变顾客选购任务"});
    }
  }
  return links;
}

export function businessQuestion(option, range) {
  const weak = option.trend==="持续弱";
  if (weak && option.premium) return "本款相对走弱，哪些升级利益值得验证，能否解释更大的成交价差？";
  if (option.action==="terms") {
    if (weak && range.without?.[1]<0) return "剔除同门后仍偏弱，怎样恢复本款同时保护组合？";
    return range.joint?.[0]>0 ? "组合份额上升，两款应分别争取哪些购买需求？" :
      "同门内部占比回落，如何分清产品分工与共同压力？";
  }
  return "面对这款外部对手，哪些利益影响选择，压力是否值得优先处理？";
}

export function prepareReview(ctx,inputs) {
  const pairs = {}, comparisons = {}, values = {}, records = {};
  for (const option of Object.values(ctx.options)) {
    const {sku,ref} = option;
    if (sku===ctx.scope.sku || comparisons[ref]) continue;
    if (!Object.hasOwn(pairs,sku)) {
      const pair = compareValues(ctx,sku);
      const items = pair ? evidence(pair,ctx.sources) : {};
      const key = "P"+(Object.keys(pairs).length+1);
      const claims = Object.fromEntries(Object.entries(items).map(([id,v])=>[id,v.text]));
      const readings = comparisonOptions(inputs,sku).slice(0,2).map(pairText);
      values[key] = {partner:ctx.products[sku],fieldChecks:fieldChecks(items,ctx.sources),items:claims,
        ...(readings.length ? {comparisonContext:readings} : {}),
        ...(pair?.outcomes?.length ? {purchaseQuestions:outcomeTexts(pair,ctx.sources).map(r=>r.text)} : {}),
        unresolved:pair?.shared.filter(r=>!r.example).map(r=>r.name) ?? [],
        possibleOverlap:pair?.recheck.map(r=>r.labels.join(" / ")) ?? []};
      pairs[sku] = {key,pair,items};
    }
    const {key,pair,items} = pairs[sku];
    const follow = followUp(inputs,ctx.scope,option);
    const {joint,without} = follow ?? pairScope(inputs,ctx.scope,option);
    const question = businessQuestion(option,{joint,without});
    comparisons[ref] = {channel:option.channel,relationship:ctx.facts[ref].kind,
      pair:key,joint,without,internal:option.shift,priceSpread:option.spread,
      widerPremium:option.premium,trend:option.trend,question};
    records[ref] = {pair,items,follow,question};
  }
  return {comparisons,values,records};
}

// The model selects a common comparison and useful leads. It cannot author
// the quotation, declare uniqueness or infer missing capability from silence.
export function useEvidence(record, basis) {
  const items = record?.items ?? {};
  if (!Array.isArray(basis) || basis.length>5 || new Set(basis).size!==basis.length ||
      !basis.every(id=>typeof id==="string" && Object.hasOwn(items,id)))
    throw Error("basis 只用当前对照的证据编号，最多五项，观察填空数组");
  const common = basis.find(k=>k.startsWith("C"));
  if (items.C1 && !common) throw Error("basis 缺少本对照的共同宣传 C 编号");
  return {basis,quotes:common ? items[common].refs : []};
}

const roles = {C:"双方都谈到",S:"登记相同",D:"登记不同",A:"本款宣传线索",B:"对照宣传线索"};
export function rationale(record,basis) {
  if (!record) return null;
  const evidence = basis.map(id=>({id,...record.items[id]}));
  const text = evidence.map(({id,text})=>roles[id[0]]+" · "+text).join("。");
  return {question:record.question,evidence,
    text:(text || "缺少足够的同题证据，保留待核")+
      "。共同宣传不能单独说明选择优势，单方线索和登记差异仍需核实体验及购买影响。"};
}
