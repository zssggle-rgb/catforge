// Internal evidence only. A shared driver authorises reading both claims together,
// never a numerical ranking, exclusive benefit, or explanation of sales.
const ordered = ids => [...new Set(ids)].sort();
const common = (a,b) => a.some(code=>b.includes(code));
// A compound standard may be displayed for context. It cannot by itself
// establish which of its axes a specific short excerpt supports.
const parts = label => label.normalize("NFKC").toLowerCase();
const terms = s => [...parts(s).matchAll(/(?=([\u3400-\u9fff]{3}))|([a-z]{4,})/gu)].map(m=>m[1]||m[2]);
function codes(row, names) {
  return ordered((row.links ?? []).flatMap(link=>{
    if (link.axes.length===1) return link.axes;
    const matches = link.axes.filter(k=>terms(names[k] ?? "").some(t=>parts(row.value).includes(t)));
    return matches.length===1 ? matches : [];
  }));
}

// A disjoint measurement marker can veto a direct quotation. Agreement on
// spelling alone cannot establish identical test conditions or superiority.
const markers = value=>[...parts(value).matchAll(/\d+(?:\.\d+)?\s*([a-z°%]+|[\u3400-\u9fff]{1,2})/gu)]
  .map(m=>m[1]);
export function comparable(left, right, names={}) {
  const compatible = (x,y)=>!x.length || !y.length || common(x,y);
  return left?.kind==="claim" && right?.kind==="claim" && left.sku!==right.sku &&
    common(codes(left,names),codes(right,names)) && compatible(markers(left.value),markers(right.value));
}

function index(rows, sku) {
  const points = new Map(), axes = new Map(), fields = new Map();
  for (const [id,s] of Object.entries(rows)) {
    if (s.sku!==sku) continue;
    if (s.kind==="parameter" && s.field) {
      // Duplicate definitions are ambiguous. Never pick one based on input order.
      fields.set(s.field,fields.has(s.field) ? null : id);
      continue;
    }
    if (s.kind!=="claim") continue;
    for (const link of s.links ?? []) {
      const group = points.get(link.point) ?? {id:link.point, label:link.label, refs:[], axes:[], fields:[]};
      group.refs.push(id);
      group.axes.push(...link.axes);
      group.fields.push(...link.parameters);
      points.set(link.point,group);
      for (const axis of link.axes) {
        if (!axes.has(axis)) axes.set(axis,new Set());
        axes.get(axis).add(id);
      }
    }
  }
  return {axes,fields,points:[...points.values()].sort((a,b)=>a.id.localeCompare(b.id))};
}

// A shared expression is a reason to recheck different graph labels, not a merge.
function cue(a,b,rows) {
  const body = group => group.refs.map(k=>parts(rows[k].value)).join(" ");
  const left = body(a), right = body(b);
  const labels = new Set(terms(b.label));
  return terms(a.label).some(term=>labels.has(term) && left.includes(term) && right.includes(term));
}

export function compareValues(context, peer) {
  const {sources, axes, scope} = context;
  if (!axes || peer===scope.sku) return null;
  if (!Object.hasOwn(context.products,peer)) throw Error("对照超出授权范围");
  const a = index(sources,scope.sku), b = index(sources,peer);
  const shared = ordered(a.axes.keys()).filter(k=>b.axes.has(k)).map(code=>{
    const left = ordered(a.axes.get(code)), right = ordered(b.axes.get(code));
    const direct = k=>codes(sources[k],axes).includes(code);
    const eligible = left.filter(direct).flatMap(x=>right.filter(direct)
      .filter(y=>comparable(sources[x],sources[y],axes)).map(y=>[x,y]));
    const example = representative(eligible,sources,axes[code]);
    return {code,name:axes[code],left,right,example};
  });
  const separate = (side,other) => side.points.filter(p=>!p.axes.some(k=>other.axes.has(k)))
    .map(p=>({point:p.id,label:p.label,refs:ordered(p.refs)}));
  const fields = ordered([...a.fields.keys(),...b.fields.keys()]).map(field=>({
    field, left:a.fields.get(field) ?? null, right:b.fields.get(field) ?? null,
    linked:[...a.points,...b.points].some(p=>p.fields.includes(field))
  }));
  const recheck = [];
  for (const x of a.points) for (const y of b.points) {
    if (common(x.axes,y.axes)) continue;
    if (cue(x,y,sources)) recheck.push({left:x.id,right:y.id,labels:[x.label,y.label]});
  }
  return {schema:"value-comparison-v1",sku:scope.sku,peer,edition:scope.edition,shared,
    left:separate(a,b),right:separate(b,a),fields,recheck};
}

function representative(pairs,sources,name) {
  // Rank whole pairs, never pick two unrelated winners independently.
  const feature = [...name.matchAll(/(?=([\u3400-\u9fff]{2}))/gu)].map(m=>m[1]);
  return pairs.map(ids=>{
    const [a,b] = ids.map(id=>sources[id].value);
    return {ids,order:ids.map(id=>sources[id].evidence_id).sort().join("|"),
      rank:[common(markers(a),markers(b)),feature.some(t=>a.includes(t) && b.includes(t)),
        terms(a).some(t=>parts(b).includes(t)),a.length+b.length]};
  }).sort((x,y)=>x.rank.map((v,i)=>y.rank[i]-v).find(Boolean) || x.order.localeCompare(y.order))[0]?.ids ?? null;
}

export function explainValues(pair, sources) {
  const rows = pair.shared.filter(g=>g.example).map(g=>g.name+"　"+g.example.map(k=>sources[k].value).join(" / "));
  const pending = pair.shared.filter(g=>!g.example).map(g=>{
    const material = ids=>ordered(ids.map(k=>sources[k].value)).join("、");
    return g.name+"　"+material(g.left)+" / "+material(g.right);
  });
  const both = pair.fields.filter(f=>f.linked && f.left && f.right).map(f=>{
    const a = sources[f.left], b = sources[f.right];
    return a.label+"　"+a.value+" / "+b.value+(a.value===b.value ?
      "（登记相同，不能仅凭此项主张独有）" : "（登记不同，按字段定义核对）");
  });
  const side = groups => groups.map(g=>{
    const claim = ordered(g.refs.map(k=>sources[k].value)).sort((a,b)=>b.length-a.length)[0];
    return g.label+"（"+claim+"）";
  }).join("、") || "资料待核";
  const cues = ordered(pair.recheck.map(r=>r.labels.join(" / ")));
  return [
    ["同题厂家资料", rows.join("\n") || "双方同题依据不足"],
    ...(both.length ? [["相关登记字段",both.join("\n")]] : []),
    ["各自选购线索","本款资料　"+side(pair.left)+"。\n对照资料　"+side(pair.right)+"。仅供研究分工。"],
    ...(cues.length ? [["跨标签反查",cues.join("、")+"，可能回应相同需求，先核对再判断差异。"]] : []),
    ...(pending.length ? [["分项待核","复合标准或测量口径未对齐，仅供回查。\n"+pending.join("\n")]] : []),
    ["比较限制","按本款 / 对照排列。原文及参数只供核查，条件未统一不判高低。不同表述或未提及不能证明独有、缺少、溢价合理或转单。"]
  ];
}
