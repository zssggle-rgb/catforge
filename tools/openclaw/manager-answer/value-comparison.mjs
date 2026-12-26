// Internal evidence only. A shared driver authorises reading both claims together,
// never a numerical ranking, exclusive benefit, or explanation of sales.
const ordered = ids => [...new Set(ids)].sort();
const common = (a,b) => a.some(code=>b.includes(code));

// Keep each specialist pair intact, including compare-only passages that must
// never become independent copy. Importance orders questions, not permissions.
export function comparisonOptions(inputs, peer) {
  const own=inputs.products.find(p=>p.role==="subject");
  const other=inputs.products.find(p=>p.sku===peer);
  if (!own || !other || own===other) return [];
  const roles=own.purchase?.reasons ?? {};
  const priority=r=>({核心:0,重要:1,辅助:2}[roles[r.reason]?.role] ?? 3);
  const rows=inputs.comparisons?.[peer] ?? [];
  if (rows.length) return [...rows].sort((a,b)=>priority(a)-priority(b) ||
    "DPR".indexOf(a.basis)-"DPR".indexOf(b.basis) ||
    (a.reason??"").localeCompare(b.reason??"","en",{numeric:true}) || a.topic.localeCompare(b.topic));

  const claims=p=>new Map((p.sources??[]).filter(s=>s.kind==="claim").map(s=>[s.evidence_id,s]));
  const left=claims(own),right=claims(other),reviews=inputs.outcomes?.[peer];
  if (reviews) {
    const excerpt=(ids,book)=>ids.length && ids.every(k=>book.has(k)) ?
      ids.map(k=>book.get(k).value).join("、") : null;
    return reviews.filter(r=>r.match==="D" || r.match==="P").map(r=>({
      basis:r.match,topic:r.axis ? inputs.axes?.[r.axis] : r.questions.join(" / "),
      left:excerpt(r.left,left),right:excerpt(r.right,right),
      left_ids:r.left,right_ids:r.right,reason:r.reasons[0]
    })).filter(r=>r.topic && r.left && r.right).sort((a,b)=>priority(a)-priority(b) ||
      a.basis.localeCompare(b.basis) || a.topic.localeCompare(b.topic));
  }
  // Without a reviewed comparison, the same driver is only a reading lead.
  // Do not promote two passages under a broad label to a shared outcome.
  const group=(side,book)=>{
    const axes=new Map();
    for (const s of book.values()) for (const link of s.links) {
      for (const code of link.axes) {
        if (!inputs.axes?.[code]) continue;
        for (const reason of link.reasons) {
          const item=side.purchase?.reasons[reason];
          if (!item?.uses.some(u=>u.standard===link.standard && u.evidence.includes(s.evidence_id))) continue;
          const rank=({核心:0,重要:1,辅助:2}[item.role] ?? 3);
          const prev=axes.get(code);
          if (!prev || rank<prev.rank || rank===prev.rank && s.evidence_id<prev.s.evidence_id)
            axes.set(code,{s,reason,rank});
        }
      }
    }
    return axes;
  };
  const a=group(own,left),b=group(other,right);
  return [...a.keys()].filter(k=>b.has(k)).sort((x,y)=>a.get(x).rank-a.get(y).rank ||
    b.get(x).rank-b.get(y).rank || x.localeCompare(y)).map(k=>({
      topic:inputs.axes[k],basis:"R",reason:a.get(k).reason,
      left:a.get(k).s.value,right:b.get(k).s.value,
      left_ids:[a.get(k).s.evidence_id],right_ids:[b.get(k).s.evidence_id]
    }));
}

export function pairText(row) {
  const level={D:"双方有据",P:"部分重合",R:"对照线索"}[row.basis];
  return level+"【"+row.topic+"】，本款「"+row.left+"」，对方「"+row.right+"」。";
}

// A price test may turn on a second issue. Prefer a different question with
// evidence across the peer set, never a second fragment of the same quotation.
export function priceAlternative(inputs, peer, first) {
  if (!first) return;
  const question=r=>r.reason || r.topic;
  const breadth=r=>Object.values(inputs.comparisons??{}).filter(items=>
    items.some(x=>question(x)===question(r))).length;
  return (inputs.comparisons?.[peer]??[]).filter(r=>question(r)!==question(first) &&
    r.topic!==first.topic && !common(r.left_ids,first.left_ids) && !common(r.right_ids,first.right_ids))
    .sort((a,b)=>breadth(b)-breadth(a) || question(a).localeCompare(question(b),"en",{numeric:true}))[0];
}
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
export function comparable(left, right, names={}, reviewed) {
  if (reviewed) {
    return left?.kind==="claim" && right?.kind==="claim" && left.sku!==right.sku &&
      reviewed.some(r=>r.match==="D" && r.left.length===1 && r.right.length===1 &&
        r.left[0]===left.evidence_id && r.right[0]===right.evidence_id);
  }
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
  const reviewed = context.outcomes?.[peer];
  const outcomes = [];
  if (reviewed) {
    const ids = sku=>new Map(Object.entries(sources).filter(([,s])=>s.sku===sku && s.kind==="claim")
      .map(([id,s])=>[s.evidence_id,id]));
    const left = ids(scope.sku), right = ids(peer);
    for (const row of reviewed) {
      if (row.axis || row.match==="S") continue;
      const x = row.left.map(id=>left.get(id)), y = row.right.map(id=>right.get(id));
      // A reduced grant may omit evidence. Never replace it with a near match.
      if (!x.length || !y.length || ![...x,...y].every(Boolean)) continue;
      outcomes.push({left:x,right:y,match:row.match,questions:row.questions,reasons:row.reasons});
    }
  }
  const shared = ordered(a.axes.keys()).filter(k=>b.axes.has(k)).map(code=>{
    const left = ordered(a.axes.get(code)), right = ordered(b.axes.get(code));
    if (reviewed) {
      const row = reviewed.find(r=>r.axis===code);
      const cite = (side,refs)=>side.find(id=>refs?.length===1 && sources[id].evidence_id===refs[0]);
      const pair = [cite(left,row?.left),cite(right,row?.right)];
      if (!row || row.match==="S" || row.match==="U" || !pair.every(Boolean)) return null;
      return {code,name:(row.match==="P"?"仅部分重合 · ":"核对原文 · ")+axes[code],
        left,right,example:pair,match:row.match};
    }
    const direct = k=>codes(sources[k],axes).includes(code);
    const eligible = left.filter(direct).flatMap(x=>right.filter(direct)
      .filter(y=>comparable(sources[x],sources[y],axes)).map(y=>[x,y]));
    const example = representative(eligible,sources,axes[code]);
    return {code,name:axes[code],left,right,example};
  }).filter(Boolean);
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
    ...(reviewed ? {outcomes} : {}),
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

export function outcomeTexts(pair,sources) {
  return (pair.outcomes??[]).map(row=>{
    const side = ids=>ids.map(i=>sources[i].value).join("、");
    const level = {D:"同题核对",P:"限共同部分",U:"待核，不能认定共同"}[row.match];
    return {level:row.match,refs:[...row.left,...row.right],
      text:level+" · "+row.questions.join(" / ")+"　"+side(row.left)+" / "+side(row.right)};
  });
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
    ...(pair.outcomes?.length ? [["逐项核对购买理由",outcomeTexts(pair,sources).map(x=>x.text).join("\n")]] : []),
    ["同题厂家资料", rows.join("\n") || "双方同题依据不足"],
    ...(both.length ? [["相关登记字段",both.join("\n")]] : []),
    ["各自选购线索","本款资料　"+side(pair.left)+"。\n对照资料　"+side(pair.right)+"。仅供研究分工。"],
    ...(cues.length ? [["跨标签反查",cues.join("、")+"，可能回应相同需求，先核对再判断差异。"]] : []),
    ...(pending.length ? [["分项待核","复合标准或测量口径未对齐，仅供回查。\n"+pending.join("\n")]] : []),
    ["比较限制","按本款 / 对照排列。原文及参数只供核查，条件未统一不判高低。不同表述或未提及不能证明独有、缺少、溢价合理或转单。"]
  ];
}
