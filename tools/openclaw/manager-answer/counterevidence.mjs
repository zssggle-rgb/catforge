// Stress-test the same authorised fixed cohort without changing its membership when
// dropping a week. The sibling exclusions are separate denominators, never transfers.
const sum = (rows, field) => rows.reduce((n, r) => n + Number(r[field]), 0);
const pct = (n, d) => d > 0 ? n * 100 / d : null;
const price = rows => sum(rows,"units") ? sum(rows,"revenue") / sum(rows,"units") : null;
const round = n => n == null ? null : +n.toFixed(2);
const opposite = (x,y) => x != null && y != null && x * y < 0;
const sign = n => n == null ? null : Math.sign(n);
const delta = ([a,b]) => a == null || b == null ? null : b - a;

function inspect(panel, products, sku, weeks, field) {
  const {channel, comparable, series, totals, included} = panel;
  const split = weeks.length / 2;
  const own = series[sku];
  const missing = weeks.filter((_,i) => !own[i]);
  const metric = field === "units" ? "量" : "额";
  const base = {channel, comparable, missing, metric};
  if (missing.length || !included.includes(sku) || comparable < 2) return {...base, status:"limited"};
  const prior = weeks.map((_,i) => i).slice(0,split);
  const now = prior.map(i => i + split);
  const windows = [prior, now, ...now.map(i => now.filter(j => j !== i))];
  const path = rows => windows.map(w => sum(w.map(i => rows[i]),field));
  const q = path(own), group = path(totals);
  if (!group[0] || !group[1]) return {...base, status:"limited"};
  const shares = den => q.map((n,i) => round(pct(n,den[i])));
  const change = q.map((n,i) => group[i] ? round(n - q[0] * group[i] / group[0]) : null);
  const turns = now.flatMap((index,j) => opposite(change[1],change[j+2]) ? [weeks[index]] : []);
  const siblings = products.filter(p => p.role === "sibling" && included.includes(p.sku));
  const exclude = list => {
    if (!list.length || comparable <= list.length + 1) return null;
    const other = list.map(p => path(series[p.sku]));
    const den = group.map((n,i) => n - other.reduce((v,x) => v + x[i],0));
    return den.slice(0,2).every((n,i) => n > q[i]) ? shares(den).slice(0,2) : null;
  };
  const pairs = [];
  for (const p of products) {
    const rows = series[p.sku];
    if (p.sku === sku || !rows.every(Boolean)) continue;
    const other = path(rows);
    const both = q.map((n,i) => n + other[i]);
    const share = shares(both);
    const gap = w => {
      const a = price(w.map(i => own[i])), b = price(w.map(i => rows[i]));
      return a == null || b == null ? null : round(a-b);
    };
    const gaps = windows.map(gap);
    const byWeek = now.map(i => gap([i]));
    const reversed = opposite(gaps[0],gaps[1]);
    const inGroup = included.includes(p.sku);
    pairs.push({sku:p.sku, role:p.role, model:p.model, rank:p.rank, share, gaps, byWeek,
      other:other.slice(0,2), reversed, lastOpposes:opposite(gaps[1],byWeek.at(-1)),
      fragile:gaps.slice(2).flatMap((v,j) => opposite(gaps[1],v) ? [weeks[now[j]]] : []),
      joint:inGroup ? both.slice(0,2).map((n,i) => round(pct(n,group[i]))) : null,
      without:p.role === "sibling" && inGroup ? exclude([p]) : null});
  }
  return {...base, status:"comparable", weeks:weeks.slice(split), observed:q.slice(0,2),
    weekly:now.map(i => Number(own[i][field])), shares:shares(group).slice(0,2),
    relative:change.slice(1), turns, excluding:exclude(siblings), excluded:siblings.map(p => p.sku), pairs};
}

export function stressTest({products, panels, weeks}, goal) {
  const sku = products.find(p => p.role === "subject").sku;
  const ordered = (items,key) => [...items].sort((a,b) => a[key] < b[key] ? -1 : a[key] > b[key] ? 1 : 0);
  const sorted = ordered(products,"sku");
  const rows = ordered(panels,"channel").map(panel =>
    inspect(panel,sorted,sku,weeks,goal === "销额" ? "revenue" : "units"));
  const directions = rows.map(r => sign(r.relative?.[0]));
  return {sku, split:directions.includes(-1) && directions.includes(1), rows};
}

const fmt = n => n == null ? "未知" : String(n);
const path = ns => ns.map(fmt).join("→");
const compare = n => n == null ? "未知" : n > 0 ? "本款较高" : n < 0 ? "本款较低" : "同价";

function marketText(r, split) {
  const prefix = r.channel + "固定" + r.comparable + "款";
  if (!r.relative) return prefix + (r.missing.length ? "，本款缺报" + r.missing.join("、") : "，无可比基线");
  const unit = r.metric === "量" ? "台" : "元";
  const sample = "，本期各周" + r.weekly.join("、") + unit;
  const delta = "，相对差" + r.relative[0] + unit;
  const drops = r.turns.length ? r.turns.map(w => "去" + w + "后" +
    r.relative[1+r.weeks.indexOf(w)] + unit + "，方向反转").join("；") :
    r.relative.every(n => n != null && sign(n) === sign(r.relative[0])) ?
      "逐一去周方向不变" : "去周有持平或缺少分母";
  const external = r.excluding ? "。剔除其余可比同门后的本款占比" + path(r.excluding) + "%" : "";
  return prefix + "，" + r.metric + "份额" + path(r.shares) + "%" + sample + delta +
    "，" + drops + (split ? "，渠道方向有分化" : "") + external;
}

function pairText(r,p) {
  const lead = r.channel + "对" + p.model + "，本款占双方销" + r.metric + "比重" + path(p.share.slice(0,2)) + "%";
  const drops = [...new Set([...r.turns,r.weeks.at(-1)])].map(w =>
    "，去" + w + "后" + fmt(p.share[2+r.weeks.indexOf(w)]) + "%").join("");
  const baseline = p.without ? "，固定组仅剔除该款后本款占比" + path(p.without) + "%" : "";
  const prices = "。本款减该款成交均价" + path(p.gaps.slice(0,2)) + "元（" +
    compare(p.gaps[0]) + "→" + compare(p.gaps[1]) + "）";
  const caveat = p.fragile.map(w => "，去" + w + "后" + fmt(p.gaps[2+r.weeks.indexOf(w)]) + "元").join("");
  const group = p.joint ? "。在同一固定组中，本款占比" + path(r.shares) +
    "%，两款合计占比" + path(p.joint) + "%" : "";
  return lead + drops + group + baseline + prices + caveat +
    (p.lastOpposes ? "，末周" + fmt(p.byWeek.at(-1)) + "元，与本期相反" : "");
}

// A changing market direction can coexist with a persistent local signal.
// Select by the absolute difference from the earlier pair split, in units or
// revenue, not by the largest percentage change in a tiny pair.
function reference(row) {
  const {pairs,turns,weeks,observed,relative} = row;
  if (turns.length) {
    const stable = pairs.filter(p => delta(p.share)*relative[0] > 0 && turns.every(w => {
      const left = p.share[2+weeks.indexOf(w)];
      return left != null && (left-p.share[0])*relative[0] > 0;
    }));
    const impact = p => Math.abs(observed[1]*p.other[0] - observed[0]*p.other[1]) /
      (observed[0]+p.other[0]);
    if (stable.length) return stable.sort((a,b)=>impact(b)-impact(a))[0];
  }
  return pairs.filter(p=>p.role === "peer" && p.other[1] > 0 && p.other[0] > 0)
    .sort((a,b)=>a.rank-b.rank)[0];
}

// Bind checks to the referenced comparison in every channel. Keep direct market
// evidence even when a proposal only cites a pair. Do not score the action here.
export function counterChecks(stress, facts, proposal) {
  const ids = [proposal.support,proposal.counter,proposal.peer].filter(Boolean);
  const selected = new Set(ids.map(id => facts[id].sku));
  // Test a blanket claim against a counter-partner as well as the named one.
  // Tie breaks use the stable SKU order. Don't nominate an action by volume.
  const extra = new Set(), references = new Map();
  for (const row of stress.rows) {
    if (!row.relative) continue;
    const anchor = reference(row);
    if (anchor) {
      references.set(row.channel,anchor);
      extra.add(anchor.sku);
    }
    const peers = row.pairs.filter(p => p.role === "peer").sort((a,b) => a.rank-b.rank);
    if (peers.length) extra.add(peers[0].sku);
    const alternative = row.pairs.filter(p => !selected.has(p.sku) && p !== peers[0] && p.other[1] > 0 &&
      (opposite(delta(p.share),row.relative[0]) ||
       row.pairs.some(q => selected.has(q.sku) && q.role === p.role &&
         opposite(p.gaps[0]*p.gaps[1], q.gaps[0]*q.gaps[1]))))
      .sort((a,b) => b.other[1]-a.other[1])[0];
    if (alternative) extra.add(alternative.sku);
  }
  for (const sku of extra) selected.add(sku);
  const result = {};
  for (const r of stress.rows) {
    const entries = Object.entries(facts).filter(([,f]) => f.channel === r.channel);
    const add = (sku, kind, text, anchor = false) => {
      const pair = entries.find(([,f]) => f.sku === sku && f.kind !== "sensitivity");
      if (!pair) throw Error("缺少反查出处");
      const [id] = pair;
      result[id] = {kind, text, sku, channel:r.channel, anchor};
    };
    const status = !r.relative ? "missing" : r.turns.length ? "reversal" : stress.split ? "split" : "baseline";
    add(stress.sku,status,marketText(r,stress.split));
    if (!r.relative) continue;
    const focus = r.pairs.filter(p => selected.has(p.sku));
    for (const p of focus) {
      const kind = p.lastOpposes || p.fragile.length ? "timing" : "comparison";
      const anchor = references.get(r.channel) === p;
      const note = !anchor ? "" : r.turns.length ? "。整体去周反向，针对该款的局部变化仍成立" :
        "。这是主榜中有连续记录及两期成交的首位对照";
      add(p.sku,kind,pairText(r,p)+note,anchor);
    }
    for (const [, fact] of entries) {
      if (selected.has(fact.sku) && fact.kind === "incomplete") add(fact.sku,"missing",fact.text);
    }
  }
  return result;
}
