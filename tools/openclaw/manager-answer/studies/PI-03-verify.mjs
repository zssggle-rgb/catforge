import {createHash} from "node:crypto";
import {isDeepStrictEqual as equal} from "node:util";
import {verifyParticipants} from "../study-participants.mjs";
import {monday} from "./BA-04-verify.mjs";

const actionNames = {protect:"优先保留", verify:"先核资料", test_swap:"可试换验证", observe:"维持观察", unavailable:"承接待核"};
const digest = s => /^[a-f0-9]{64}$/u.test(s);
const unique = list => new Set(list).size === list.length;
const pairKey = (...values) => JSON.stringify(values);
function check(ok) {
  if (!ok) throw Error("产品线范围、周窗、角色、承接证据或原件引用不符。");
}
function canonical(v) {
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  if (!v || typeof v !== "object") return JSON.stringify(v);
  const keys = Object.keys(v).sort((a,b)=>Buffer.compare(Buffer.from(a),Buffer.from(b)));
  return "{" + keys.map(k=>JSON.stringify(k)+":"+canonical(v[k])).join(",") + "}";
}

function identity(data,args) {
  const {scope,version,summary,portfolio_plan,coverage_review,report,follow_ups,provenance} = data;
  const query = {category_code:args.category_code,channel:args.channel,view:"portfolio_plan",fields:[],
    operation:"intersection",coverage:"all",brand:args.brand??null,market:args.market??null,
    displayed_summary:null,week:args.week??null,compare_week:args.compare_week??null,weeks:args.weeks,
    dimension:"market",offset:0,limit:5,...(args.portfolio_trial && {portfolio_trial:args.portfolio_trial})};
  const raw = ["suggestions-v1","PortfolioPlanData",{scope,version,summary,portfolio_plan,coverage_review},
    query,report,follow_ups,provenance.evidence];
  const gaps = [...coverage_review.limitations];
  if (portfolio_plan.unknown_series.length) gaps.push(portfolio_plan.unknown_series.length+" 款没有确认系列，按型号核查。");
  if (coverage_review.unknown_brand.length) gaps.push(coverage_review.unknown_brand.length+" 款主品牌未知，不能从型号推定。");
  check(data.schema_version==="1.2" && data.generation==="rules" && !data.reply && equal(gaps,data.gaps) &&
    data.analysis_id===createHash("sha256").update(canonical(raw)).digest("hex"));
}

function windows(base, r, args) {
  const weeks = base.weekly_edition.weeks;
  const labels = new Map(weeks.map(w=>[monday(w),w]));
  const n = args.weeks;
  check(Number.isInteger(n) && n>0 && n<=13 && labels.size && labels.size===weeks.length && !labels.has(NaN));
  const end = args.week ? monday(args.week) : Math.max(...labels.keys());
  const prior = args.compare_week ? monday(args.compare_week) : end - n*604800000;
  const window = last => Array.from({length:n},(_,i)=>labels.get(last-(n-1-i)*604800000));
  const before = window(prior);
  check(window(end).every(Boolean) && prior<=end-n*604800000 && (!args.compare_week || before.every(Boolean)) &&
    equal(base.windows,{current:window(end),previous:before.every(Boolean)?before:[]}) &&
    equal(base.windows,r.windows) && r.weekly_version===base.weekly_edition.version &&
    r.price_period===base.price_period && r.band_basis===base.band_basis &&
    typeof r.comparable_bands==="boolean" && (!r.comparable_bands || r.band_basis && weeks.includes(r.price_period)));
}

function membership(plan,r,roles) {
  const links = new Map(r.links.map(e=>[pairKey(e.sku,e.value,e.need),e]));
  check(links.size===r.links.length && r.own_count>=roles.size && (plan.business.brand || r.own_count===roles.size));
  for (const [sku,row] of roles) {
    const m = row.market_position, p = row.contribution;
    check(m.market===row.identity.market && (!m.band || r.comparable_bands && m.price_evidence) &&
      p.current.expected_cells===r.windows.current.length && p.previous.expected_cells===r.windows.previous.length);
    for (const pair of m.pairs) {
      const evidence = links.get(pairKey(sku,pair.value,pair.need));
      check(evidence && evidence.evidence_ids.length && equal(evidence.nodes,pair.question_nodes));
    }
    check(r.eligible_skus.includes(sku)===(row.role!=="verify"));
    if (row.role!=="verify") check(p.matched_change && m.band && m.pairs.length && Number(p.current.units)>0);
    if (row.role==="upgrade_candidate") check(roles.get(row.anchor_sku)?.role==="core_sales_candidate");
  }
  check(unique(r.eligible_skus) && r.eligible_skus.every(s=>roles.has(s)));
  for (const c of r.coverage) {
    check(c.skus.length && unique(c.skus));
    for (const sku of c.skus) {
      const m = roles.get(sku).market_position;
      check(m.market===c.market && m.band===c.band);
      if (c.kind==="band") check(!c.value && !c.need && c.label===m.band);
      else {
        const proof = links.get(pairKey(sku,c.value,c.need));
        check(proof && m.pairs.some(p=>p.value===c.value && p.need===c.need) &&
          (c.kind==="combination" || proof[{field:"fields",audience:"audiences",scene:"scenes"}[c.kind]]?.includes(c.label)));
      }
    }
  }
  if (!r.comparable_bands) check(!r.coverage.length && !r.opportunities.length && !r.eligible_skus.length &&
    !plan.replacement_reviews.length && !plan.gaps_to_investigate.length);
  for (const gap of r.opportunities) {
    const refs = gap.competitors.map(m=>m.sku);
    const proof = sku => links.get(pairKey(sku,gap.value_code,gap.need_key));
    const pending = [...gap.unresolved,...gap.partial];
    check(unique([...refs,...gap.other_own.map(m=>m.sku)]) && unique(pending) && pending.every(s=>roles.has(s)) &&
      [...gap.other_own,...gap.competitors].every(m=>!roles.has(m.sku) && proof(m.sku)?.evidence_ids.length &&
        m.evidence_id && Number(m.revenue)>0) &&
      (gap.other_own.length || refs.length && gap.fields.length) &&
      gap.comparable===Boolean(gap.standards.length) &&
      gap.standards.every(s=>s.standard && s.support && s.prerequisites.length && s.evidence_ids.length &&
        refs.every(sku=>proof(sku).evidence_ids.some(id=>s.evidence_ids.includes(id)))) &&
      gap.direction===(gap.other_own.length?"coordinate":pending.length || !gap.comparable?"verify":"test_new"));
    for (const field of gap.fields) check(["competitor_overrepresented","own_not_observed"].includes(field.position) &&
      digest(field.evidence_sha256) && field.question_nodes.length && field.reference_skus.length &&
      field.reference_skus.every(s=>refs.includes(s) && proof(s).fields.includes(field.code) &&
        proof(s).nodes.some(n=>field.question_nodes.includes(n))));
    check(refs.every(s=>gap.fields.some(f=>f.reference_skus.includes(s))));
  }
}

function actions(plan,r,roles,requested) {
  check(equal(r.remove_skus,requested??null) && (requested ? r.actions.length===1 &&
    equal(r.actions[0].removed.map(m=>m.sku),requested) : r.actions.length===roles.size &&
    r.actions.every(a=>a.removed.length===1) && unique(r.actions.map(a=>a.removed[0].sku))));
  for (const a of r.actions) {
    const ids = a.removed.map(m=>m.sku);
    for (const m of a.removed) {
      const role = roles.get(m.sku);
      check(role && m.brand===role.identity.brand && m.model===role.identity.model && m.role===role.role);
    }
    check(Object.hasOwn(actionNames,a.status) && a.unresolved.every(s=>roles.has(s)) &&
      a.overlap_reviews.every(i=>plan.replacement_reviews[i].weak_skus.some(s=>ids.includes(s))));
    if (!r.comparable_bands) {
      check(a.status==="unavailable" && a.lost===null && !a.retained.length && !a.other_bands.length &&
        a.replacement_requirements===null && a.after_assumed_transfer===null);
      continue;
    }
    const cited = [...a.lost,...a.retained.map(s=>s.coverage)];
    check(unique(cited) && cited.every(i=>r.coverage[i]?.skus.some(s=>ids.includes(s))) &&
      a.lost.every(i=>r.coverage[i].skus.every(s=>ids.includes(s))) &&
      equal(a.lost,a.replacement_requirements) && a.after_assumed_transfer.every(i=>a.lost.includes(i)));
    for (const support of a.retained) check(support.skus.length &&
      equal(support.skus,r.coverage[support.coverage].skus.filter(s=>!ids.includes(s))));
    for (const other of a.other_bands) {
      const cell = r.coverage[other.coverage];
      check(a.lost.includes(other.coverage) && cell.kind==="combination" && other.skus.length && other.skus.every(s=>{
        const m = roles.get(s).market_position;
        return !ids.includes(s) && m.band && m.band!==cell.band && m.market===cell.market &&
          m.pairs.some(p=>p.need===cell.need && p.value===cell.value);
      }));
    }
    if (a.lost.length || a.removed.some(m=>m.role==="core_sales_candidate")) check(a.status==="protect");
    if (a.status==="test_swap") check(a.removed.length===1 && a.overlap_reviews.length && !a.unresolved.length &&
      r.windows.current.length>1 && r.windows.previous.length);
  }
}

function evidence(data,plan,r) {
  const refs = new Map(data.provenance.evidence.map(e=>[e.evidence_id,e]));
  const rows = data.report.findings;
  const indices = new Map(plan.roles.map((m,i)=>[m.identity.sku,i]));
  const paths = (row,label,expected) => {
    const bindings = row.evidence_refs.map(id=>refs.get(id));
    check(row.label===label && bindings.every(e=>e.source===label && e.excerpt===row.detail) &&
      equal(bindings.map(e=>e.field_path),expected));
  };
  check(rows.length===r.actions.length+5 && refs.size===data.provenance.evidence.length);
  paths(rows[0],"分工依据",["/portfolio_plan/roles","/coverage_review/eligible_skus","/coverage_review/comparable_bands"]);
  paths(rows[1],"组合成交",["/portfolio_plan/business/channels/0","/coverage_review/contribution_analysis_id"]);
  check(rows[1].detail.includes(r.contribution_analysis_id));
  for (const [i,a] of r.actions.entries()) {
    paths(rows[i+2],actionNames[a.status],["/coverage_review/actions/"+i,"/coverage_review/coverage",
      ...a.removed.map(m=>"/portfolio_plan/roles/"+indices.get(m.sku))]);
    check(a.removed.slice(0,3).every(m=>rows[i+2].detail.includes(m.model)));
  }
  paths(rows.at(-3),"合并复核",["/portfolio_plan/replacement_reviews","/coverage_review/comparable_bands"]);
  const gaps = ["/coverage_review/opportunities"];
  for (const direction of ["coordinate","verify","test_new"]) {
    const i = r.opportunities.findIndex(g=>g.direction===direction);
    if (i>=0) gaps.push("/coverage_review/opportunities/"+i);
  }
  paths(rows.at(-2),"补位顺序",gaps);
  paths(rows.at(-1),"试换条件",["/portfolio_plan/gates","/coverage_review/limitations"]);
  check(data.follow_ups.length===3 && equal(data.follow_ups[0].evidence_refs.map(id=>refs.get(id).field_path),
    ["/coverage_review/actions","/coverage_review/coverage"]));
  for (const i of [-1,-2]) check(data.follow_ups.at(i).answer===rows.at(i).detail &&
    equal(data.follow_ups.at(i).evidence_refs,rows.at(i).evidence_refs));
}

export function verify(data,ctx) {
  const {args,participants:auth} = ctx;
  const {portfolio_plan:plan,coverage_review:r} = data, base = plan.business;
  check(args.view==="portfolio_plan" && plan.method_version==="1.0" && r.method_version==="1.0" &&
    equal(plan.source_methods,{"BA-04":"1.0","CR-04":"1.0","PR-04":"1.0"}) &&
    data.version===r.version && equal(data.scope,base.scope) && r.channel===args.channel &&
    plan.price_period===r.price_period && digest(r.contribution_analysis_id) &&
    equal(base.selection,{market:args.market??null,fields:[],operation:"intersection",coverage:"all"}) &&
    plan.roles.length===base.portfolio_coverage.members);
  verifyParticipants({question:"PI-03",args,models:ctx.models,tool:"get_market_size",study:{ctx}},data);
  windows(base,r,args);
  const roles = new Map(plan.roles.map(m=>[m.identity.sku,m]));
  if (auth || ctx.models.length || args.portfolio_trial) {
    check(auth && equal(auth.request,args) && equal(auth.windows,base.windows) && auth.roster.length===roles.size &&
      auth.roster.every(m=>roles.get(m.sku)?.identity.model===m.model && roles.get(m.sku)?.identity.brand===m.brand));
  }
  membership(plan,r,roles);
  actions(plan,r,roles,args.portfolio_trial?.remove_skus);
  evidence(data,plan,r);
  identity(data,args);
  return true;
}
