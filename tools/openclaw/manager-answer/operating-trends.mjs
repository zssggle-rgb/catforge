// Sales observations, not allocations or causes. All windows use pooled numerators
// and denominators, never an average of percentages or of weekly prices.
const round = x => Number.isFinite(x) ? +x.toFixed(2) : null;
const numeric = v => (typeof v==="number" || typeof v==="string" && v.trim()) &&
  Number.isFinite(+v) && +v>=0 ? +v : null;
const sum = xs => xs.every(Number.isFinite) ? xs.reduce((n,x)=>n+x,0) : null;
const share = (x,y) => x!=null && y>0 ? 100*x/y : null;
// Comparisons precede display rounding. Ignore only floating-point noise.
const change = (a,b) => a==null || b==null ? null : Math.abs(b-a)<1e-10 ? 0 : Math.sign(b-a);
const total = (a,b) => a.map((v,i)=>sum([v,b[i]]));
const rates = (a,b) => a.map((x,i)=>share(x,b[i]));
const rate = (a,b,start,end) => share(sum(a.slice(start,end)),sum(b.slice(start,end)));
const excess = (actual,base,pct) => actual!=null && base>0 && pct!=null ? round(actual-base*pct/100) : null;

// Same definition for historical forward checks and the live four-week window.
// Drop a week within its original half. Never move the boundary to fill a gap.
export function recentChange(values,bases,weeks) {
  if ([values,bases,weeks].some(a=>a.length!==4)) throw Error("近期窗口应有四周");
  const weekly=rates(values,bases);
  const early=rate(values,bases,0,2), late=rate(values,bases,2,4);
  const valid=weekly.every(Number.isFinite);
  const direction=valid ? change(early,late) : null;
  const sensitive=[];
  if (direction) {
    for (let i=0;i<4;i++) {
      const after=i<2 ? change(weekly[1-i],late) : change(early,weekly[5-i]);
      if (after!==direction) sensitive.push(weeks[i]);
    }
  }
  const clear=direction && weekly.slice(2).every(y=>weekly.slice(0,2).every(x=>change(x,y)===direction));
  const stability=direction==null ? "unknown" : !direction ? "level" :
    clear ? "separated" : sensitive.length ? "dependent" : "overlap";
  return {early:round(early),late:round(late),weekly:weekly.map(round),direction,stability,sensitive,
    lastStep:change(weekly[2],weekly[3]),equivalent:valid ? excess(sum(values.slice(2)),sum(bases.slice(2)),early) : null};
}

function trajectory(values,bases,weeks) {
  const prior=rate(values,bases,0,4), current=rate(values,bases,4,8);
  const recent=recentChange(values.slice(4),bases.slice(4),weeks.slice(4));
  const position=change(prior,current);
  const endVsPrior=change(prior,rate(values,bases,6,8));
  let phase=recent.stability;
  if (recent.stability==="separated") {
    if (recent.direction>0) phase=position<0 ? "recovering" : "rising";
    else phase=position>0 ? "retreating" : "falling";
  }
  return {prior:round(prior),current:round(current),position,endVsPrior,phase,recent};
}

function lastWeek(values,bases) {
  const delta=xs=>xs[6]!=null && xs[7]!=null ? round(xs[7]-xs[6]) : null;
  const againstEarly=excess(values[7],bases[7],rate(values,bases,4,6));
  const againstPrevious=excess(values[7],bases[7],share(values[6],bases[6]));
  const reading=againstEarly==null || againstPrevious==null ? "unknown" :
    Math.min(againstEarly,againstPrevious)>0 ? "above" :
    Math.max(againstEarly,againstPrevious)<0 ? "below" : "mixed";
  return {delta:delta(values),marketDelta:delta(bases),againstEarly,againstPrevious,reading};
}

export function performance(values,fixed,reported,weeks) {
  const market=trajectory(values,fixed,weeks);
  const observed=reported ? trajectory(values,reported,weeks) : null;
  const conflict=observed && ["position","recent"].filter(k=>{
    const a=k==="position" ? market.position : market.recent.direction;
    const b=k==="position" ? observed.position : observed.recent.direction;
    return a!=null && b!=null && a!==b;
  });
  return {market,observed,disagreement:conflict || [],last:lastWeek(values,fixed)};
}

function direction(result) {
  if (result.market.recent.stability!=="separated" || result.disagreement.includes("recent")) return 0;
  return result.market.recent.direction;
}

// A pair can gain share together even if its internal mix changes. Keep both
// observations. A reference outside the segment cannot define its market.
function competition(own,other,mix) {
  if (!own || !other) return "reference";
  if (own.disagreement.includes("recent") || other.disagreement.includes("recent")) return "scope_conflict";
  const a=direction(own), b=direction(other);
  if (a && b && a===b) return a>0 ? "both_up" : "both_down";
  if (a && b && mix.recent.stability==="separated" && mix.recent.direction===a)
    return a>0 ? "relative_gain" : "relative_pressure";
  if (a) return a>0 ? "subject_up" : "subject_down";
  if (b) return b>0 ? "other_up" : "other_down";
  return "unsettled";
}

function product(rows,field) {
  const values=rows.map(c=>numeric(c?.[field]));
  const prices=rows.map(c=>numeric(c?.units)>0 && numeric(c?.revenue)!=null ? +c.revenue/+c.units : null);
  return {values,prices};
}

function channel(panel,inputs,scope,field) {
  const {sku,weeks}=scope;
  const fixed=panel.totals.map(t=>numeric(t?.[field]));
  const reported=panel.reported?.map(t=>numeric(t?.[field])) ?? null;
  if (reported && (reported.length!==8 || reported.some((n,i)=>n==null ? panel.comparable>0 :
    n+1e-7<fixed[i] || !(panel.reported[i].observed_skus>=panel.comparable &&
      panel.reported[i].observed_skus<=panel.members)))) throw Error("已报市场与固定组不符");
  const items=inputs.products.slice().sort((a,b)=>a.sku<b.sku ? -1 : a.sku>b.sku ? 1 : 0);
  const series=Object.fromEntries(items.map(p=>[p.sku,product(panel.series[p.sku],field)]));
  const products=Object.fromEntries(items.map(p=>{
    const {values,prices}=series[p.sku];
    const eligible=panel.comparable>=2 && panel.included.includes(p.sku);
    const result=eligible ? performance(values,fixed,reported,weeks) : null;
    return [p.sku,{values,prices:prices.map(round),result}];
  }));
  const own=products[sku];
  const pairs=items.filter(p=>p.sku!==sku).map(p=>{
    const other=products[p.sku], combined=total(own.values,other.values);
    const mix=trajectory(own.values,combined,weeks);
    const joint=own.result && other.result ? performance(combined,fixed,reported,weeks) : null;
    const gap=series[sku].prices.map((a,i)=>{
      const b=series[p.sku].prices[i];
      return a!=null && b!=null ? round(a-b) : null;
    });
    return {sku:p.sku,role:p.role,mix,joint,gap,signal:competition(own.result,other.result,mix)};
  });
  return {channel:panel.channel,cohort:panel.cohort,evidence:panel.evidence_sha256,
    members:panel.members,comparable:panel.comparable,fixed,reported,
    counts:panel.reported?.map(r=>r?.observed_skus ?? null) ?? null,products,pairs};
}

// The ledger is separate from the model request. It never creates a price
// experiment or relaxes the permissions attached to the purchase studies.
export function trendFacts(inputs,scope) {
  const field=scope.goal==="销额" ? "revenue" : "units";
  if (scope.weeks.length!==8 || new Set(scope.weeks).size!==8 ||
      inputs.weeks.some((w,i)=>scope.weeks[i]!==w) || inputs.weeks.length!==8)
    throw Error("经营趋势期间不一致");
  const channels=inputs.panels.map(p=>channel(p,inputs,scope,field));
  return {method:"operating-trends-v1",field,scope,confidence:"conditional",review_status:"internal",channels};
}
