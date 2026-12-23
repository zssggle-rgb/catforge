// One comparable situation per channel and target. A larger menu of possible
// actions must not give a situation more votes in the first two rounds.
const rounded = n => Number.isFinite(n) ? +n.toFixed(2) : null;
const share = (x,y) => y>0 && x!=null ? rounded(100*x/y) : null;
const sum = (rows,k) => rows.every(r=>r?.[k]!=null && String(r[k]).trim() && Number.isFinite(+r[k]))
  ? rows.reduce((n,r)=>n+Number(r[k]),0) : null;
const avg = rows => {
  const units=sum(rows,"units"), amount=sum(rows,"revenue");
  return units && amount!=null ? amount/units : null;
};
const periods = rows => [rows.slice(0,4),rows.slice(4)];

function reportedTotals(places, panel, field, fixed) {
  const match=places.filter(p=>p.field===null && p.size?.channel===panel.channel);
  const size=match[0]?.size;
  if (match.length!==1 || size.growth?.matched_skus!==panel.comparable) return null;
  const result=["previous","current"].map((period,i)=>{
    const reported=size[period]?.[field], matched=size.growth[period+"_"+field];
    if (reported==null || matched==null || Math.abs(+matched-fixed[i])>0.005 || +reported<fixed[i])
      return null;
    return +reported>0 ? +reported : null;
  });
  return result.every(Number.isFinite) ? result : null;
}

function channelFacts(places,panel,field,own,usable) {
  const fixed=periods(panel.totals).map(r=>sum(r,field));
  const observed=periods(own).map(r=>sum(r,field));
  const reported=reportedTotals(places,panel,field,fixed);
  const ok=usable && fixed.every(n=>n>0) && observed.every(Number.isFinite);
  const week=i=>{
    const n=sum([own[i]],field), base=sum([panel.totals[i]],field);
    // Each week's denominator can include at most the entire known residual.
    const extra=reported ? Math.max(0,reported[1]-fixed[1]) : null;
    return {own:n,total:base,share:ok?share(n,base):null,
      lower:ok && extra!=null && base>0 ? share(n,base+extra):null};
  };
  const rate=base=>observed.map((n,i)=>share(n,base[i]));
  // Two plausible references for the same last week. Descriptive only.
  const at=(rows,start,end)=>sum(rows.slice(start,end),field);
  const last=week(7), prev=week(6);
  const reference=(a,b)=>{
    const n=at(own,a,b), total=at(panel.totals,a,b);
    return ok && n!=null && total>0 && last.total>0 ? rounded(last.total*n/total) : null;
  };
  const residual=ok && last.total!=null && last.own!=null && last.total>=last.own
    ? share(last.total-last.own,fixed[1]-observed[1]) : null;
  const sensitivity={
    groupLastPct:ok?share(last.total,fixed[1]):null,restLastPct:residual,
    omitLastShare:ok?share(at(own,4,7),at(panel.totals,4,7)):null,
    byEarly:reference(4,6),byPrevious:reference(6,7)
  };
  return {own:observed.map(rounded),relative:ok?rounded(observed[1]-fixed[1]*observed[0]/fixed[0]):null,
    coverage:reported?fixed.map((n,i)=>share(n,reported[i])):null,
    fixedShare:ok?rate(fixed):null,reportedShare:ok && reported?rate(reported):null,
    lastWeight:share(last.own,observed[1]),recent:[prev,last],sensitivity};
}

function pairFacts(a,b,field) {
  const calc=(start,end)=>{
    const x=a.slice(start,end),y=b.slice(start,end);
    const own=sum(x,field), peer=sum(y,field);
    const l=avg(x),r=avg(y);
    return {own:rounded(own),peer:rounded(peer),mix:peer==null?null:share(own,own+peer),
      gap:l==null || r==null ? null : rounded(l-r)};
  };
  return {before:calc(0,4),now:calc(4,8),omitLast:calc(4,7),
    halves:[calc(4,6),calc(6,8)],last:calc(7,8)};
}

export function identifyIssues(ctx,inputs,evidence,work) {
  const {scope}=ctx;
  const field=scope.goal==="销额" ? "revenue" : "units";
  const groups=new Map();
  const links={};
  for (const panel of inputs.panels) {
    const {channel,series}=panel;
    const own=series[scope.sku];
    const usable=panel.included.includes(scope.sku) && panel.comparable>=2 && own.every(Boolean);
    const peers=Object.values(evidence).filter(e=>e.channel===channel && e.kind==="period");
    const assigned=new Set();
    for (const [id,e] of Object.entries(evidence)) {
      if (e.channel!==channel || !["market","pair"].includes(e.kind)) continue;
      const local=e.kind==="market";
      if (!local && !peers.some(p=>p.sku===e.sku)) continue;
      const jobs=Object.keys(work).filter(k=>work[k].channel===channel && work[k].sku===e.sku);
      const facts=local ? channelFacts(ctx.places??[],panel,field,own,usable)
        : {inGroup:panel.included.includes(e.sku),...pairFacts(own,series[e.sku],field)};
      const row={id,channel,...facts};
      if (!groups.has(e.sku)) groups.set(e.sku,{sku:e.sku,
        relation:local ? "本款与市场" : e.relation,observations:[]});
      groups.get(e.sku).observations.push(row);
      for (const k of jobs) {
        if (assigned.has(k)) throw Error("经营工作重复归属");
        links[k]=id;
        assigned.add(k);
      }
    }
  }
  if (!groups.size || Object.keys(links).length!==Object.keys(work).length) throw Error("经营工作缺少问题依据");
  const rows=[...groups.values()].flatMap(g=>g.observations).filter(x=>x.last);
  for(const row of rows) {
    const {shift,delta}=evidence[row.id];
    if (!shift || shift[0]>0 || shift[1]<0 || !delta) continue;
    row.stronger=rows.filter(v=>{
      const e=evidence[v.id];
      return v.channel===row.channel && e.shift && (delta<0
        ? e.delta<delta && e.shift[1]<0 : e.delta>delta && e.shift[0]>0);
    }).map(v=>v.id);
  }
  const catalog=[...groups.values()];
  for (const group of catalog) {
    if (group.sku===scope.sku) continue;
    group.alternatives=recentAlternatives(group,catalog);
  }
  return {groups:catalog,links};
}

// Compare like-for-like windows only. The prompt must still weigh volume and evidence.
function recentAlternatives(group,catalog) {
  const movement=o=>{
    const [a,b]=o.halves;
    return [a.mix,b.mix].every(Number.isFinite) ? rounded(b.mix-a.mix) : null;
  };
  const base=group.observations.filter(o=>movement(o)!=null);
  if (base.length<2) return [];
  const result=[];
  for (const other of catalog) {
    if (other===group || !other.observations[0]?.halves) continue;
    const rows=base.map(o=>other.observations.find(r=>r.channel===o.channel));
    if (rows.some(r=>!r || movement(r)==null)) continue;
    if (rows.every((r,i)=>Math.sign(movement(r))===Math.sign(movement(rows[0])) &&
        Math.abs(movement(r))>Math.abs(movement(base[i]))))
      result.push(rows.map(r=>r.id).sort());
  }
  return result;
}

export function observations(board) {
  return board.issues.groups.flatMap(g=>g.observations);
}
