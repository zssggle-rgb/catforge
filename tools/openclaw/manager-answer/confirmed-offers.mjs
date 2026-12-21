import { isDeepStrictEqual as equal } from "node:util";
import { marketWeek } from "./brand-review-verify.mjs";
import { hash } from "./studies/BA-02-verify.mjs";
import { validateTrial } from "./studies/PS-03-verify.mjs";
import { requireInput } from "./study-kit.mjs";
import { followEvidence } from "./follow-binding.mjs";

const check = ok => requireInput(ok,"活动与核价的两份确认未对齐，请核对起止日、角色、全名单、价格及优惠条件。");
const mechanism = {direct_rebate:"直减",shop_coupon:"店铺券",platform_coupon:"平台券"};
function cents(raw) {
  const parts = /^(\d{1,14})(?:\.(\d{1,2}))?$/u.exec(String(raw));
  check(parts);
  return BigInt(parts[1]+(parts[2] ?? "").padEnd(2,"0"));
}

function day(value) {
  check(typeof value === "string" && /^\d{4}-\d\d-\d\d$/u.test(value));
  const stamp = Date.parse(value);
  check(Number.isFinite(stamp) && new Date(stamp).toISOString().slice(0,10) === value);
  return stamp / 86400000;
}

// Never infer actual campaign dates from a duration, or use one approval to
// construct the other. These two prompts each pass their own roster reread.
function compatible(promotion,pricing) {
  const p = promotion?.request, q = pricing?.request;
  check(p && q && promotion.question === "PS-02" && pricing.question === "PS-03" &&
    [promotion,pricing].every(a=>typeof a.prompt === "string" && a.prompt.includes(p.channel)) &&
    equal(promotion.scope,pricing.scope) && promotion.weekly_version && promotion.weekly_version === pricing.weekly_version &&
    p.version && p.version === q.version && p.channel === q.channel && p.category_code === q.category_code &&
    p.category_code === "REFRIGERATOR" && p.view === "promotion_plan" && p.weeks === 4 &&
    p.promotion_brief?.objective && !p.promotion_selection && q.view === "pricing_ladder" &&
    q.weeks === 1 && q.brand && !q.compare_channel && q.pricing_trial);
  validateTrial(q.pricing_trial);
  const {items, duration_weeks:weeks} = p.promotion_brief, terms = q.pricing_trial.items;
  const {valid_from:start, valid_until:end} = promotion;
  check(Array.isArray(items) && Array.isArray(terms) && items.length && items.length <= 2 &&
    items.length === terms.length && new Set(items.map(x=>x.sku)).size === items.length &&
    Number.isInteger(weeks) && weeks >= 1 && weeks <= 4 && day(end)-day(start)+1 === weeks*7);
  for (const item of items) {
    const term = terms.find(t=>t.sku === item.sku);
    check(term && term.valid_from === start && term.valid_until === end && term.brand === q.brand &&
      term.channel === p.channel && ["upper","lower"].includes(term.role) &&
      cents(item.regular_hand_price_cny) === cents(term.basis_cny) && !term.candidate_cny &&
      item.discounts?.length && item.discounts.length === term.discounts?.length &&
      (term.can_stack ?? null) === (item.can_stack ?? null) && (item.discounts.length === 1 || item.can_stack === true));
    item.discounts.forEach((d,i)=>{
      const t = term.discounts[i];
      check(t.kind === "amount" && t.condition === (d.condition ?? mechanism[d.mechanism]) &&
        (!Object.values(mechanism).includes(t.condition) || t.condition === mechanism[d.mechanism]) &&
        cents(t.value) === cents(d.amount_cny));
    });
  }
}

function portfolios(four,one) {
  const a = four.channels[0], b = one.channels[0];
  check(four.market_edition === one.market_edition && four.market_members_sha256 === one.market_members_sha256 &&
    equal(four.weekly_edition,one.weekly_edition) && equal(four.scope,one.scope) &&
    four.windows.current.at(-1) === one.windows.current[0] && a.channel === b.channel &&
    a.market_week_sha256 && a.market_week_sha256 === b.market_week_sha256);
  // Online cohort depends on window length. Compare the registered facts.
  const roster = new Map(four.roster.map(m=>[m.sku,m]));
  check(roster.size === one.roster.length && one.roster.every(m=>["brand","model","market","series","registered_online_week"]
    .every(k=>m[k] === roster.get(m.sku)?.[k])));
}

function reconcile(a,b,four,one) {
  const plan = a.promotion_plan, ladder = b.pricing_ladder, review = b.pricing_review;
  check(equal(plan.scope,ladder.scope) && equal(plan.weekly_edition,ladder.weekly_edition) &&
    equal(four.weekly_edition,plan.weekly_edition) && equal(four.windows,plan.portfolio_windows) &&
    one.channels[0].market_week_sha256 === marketWeek(ladder) &&
    equal(one.channels[0].market.current,ladder.market_observed) &&
    plan.portfolio_windows.current.at(-1) === ladder.week && plan.channel === ladder.channel &&
    plan.version === ladder.version && a.analysis_id !== b.analysis_id);
  const ledger = new Map(four.channels[0].order.map(m=>[m.sku,m.product_sha256]));
  const own = Object.values(ladder.members).filter(m=>m.role === "own");
  check(own.length === four.roster.length && four.roster.every(r=>{
    const m = ladder.members[r.sku];
    return m?.role === "own" && m.brand === r.brand && m.model === r.model && m.market === r.market;
  }));
  function reference(member,base) {
    const row = member.transaction;
    if (row) check(base.evidence_ids.at(-1) === row.evidence_id);
    else check(base.evidence_ids.length < plan.portfolio_windows.current.length);
  }
  let unresolved = !review.bands_available;
  for (const item of plan.items) {
    const {sku,sibling} = item.offer;
    const t = review.items.find(x=>x.sku === sku);
    check(t && item.model === t.model && cents(item.promotional_hand_price_cny) === cents(t.after_cny));
    const member = ladder.members[sku];
    check(member.in_brand_scope && member.brand === ladder.brand && hash(item.portfolio_sku) === ledger.get(sku));
    reference(member,item.baseline.baseline);
    if (!member.band) unresolved = true;
    if (!sibling) continue;
    const peer = ladder.members[sibling];
    check(peer?.in_brand_scope && member.market === peer.market && item.sibling_same_market);
    reference(peer,item.baseline.sibling_baseline);
    const pair = review.comparisons.find(x=>x.basis === "trial" &&
      [x.upper_sku,x.lower_sku].includes(sku) && [x.upper_sku,x.lower_sku].includes(sibling));
    if (!pair) unresolved = true;
    else if (pair.status !== "base_tie") check(t.role === (pair.upper_sku === sku ? "upper" : "lower"));
  }
  const reasons = [];
  if (["over","known_over"].includes(a.promotion_review.budget.status)) reasons.push("商家预算超支");
  if (a.promotion_review.items.some(x=>x.variants.some(v=>["reversed","tied"].includes(v.sibling_order))))
    reasons.push("促销方案对照出现同价或反转");
  if (review.comparisons.some(x=>x.basis === "trial" && ["tied","reversed"].includes(x.status)))
    reasons.push("末周参照下试价出现同价或反转");
  const gap = unresolved || !review.comparisons.some(x=>x.basis === "trial") ?
    "缺有效分档、成交参照或完整对照，无法判定活动后价序。" : "";
  if (reasons.length) return reasons.join("，")+"，暂停该方案。"+gap;
  if (gap) return gap;
  return "仅为两份已确认条件下的推演，未核对毛利、权益和可售前暂停。";
}

export async function confirmedOffers(input, signal, ops, promotionDispatch, pricingDispatch) {
  signal.throwIfAborted();
  const {promotion,pricing} = structuredClone(input ?? {});
  compatible(promotion,pricing);
  const execute = async (fn,approval,four)=>{
    let data, portfolio;
    const read = async (tool,args,abort)=>{
      const {view} = args;
      // The ticket issuer has checked this BA-04 original before the trial.
      if (four && view === "pricing_ladder") portfolios(four,portfolio);
      const original = await ops.read(tool,args,abort);
      if (view === "portfolio") portfolio = structuredClone(original);
      if (view === approval.request.view) data = structuredClone(original);
      return original;
    };
    const answer = await fn(approval.prompt,signal,{...ops,read},approval);
    check(data && portfolio && answer.source === data.analysis_id && followEvidence(answer));
    return {answer,data,portfolio};
  };
  const {answer:first,data:a,portfolio:four} = await execute(promotionDispatch,promotion);
  const {answer:second,data:b,portfolio:one} = await execute(pricingDispatch,pricing,four);
  signal.throwIfAborted();
  const verdict = reconcile(a,b,four,one);
  const sections = [
    {label:"活动假设与停止线",importance:"重点",body:verdict+
      `活动假设为${promotion.valid_from}至${promotion.valid_until}。促销按${four.windows.current.join("、")}折算。`+
      `核价按${b.pricing_ladder.week}与原高低角色，未参促同门的单周参照与四周均价分别核对。不作效果或品牌净结算承诺。`,
      citations:[first,second].map(r=>({study:r.question,evidence_refs:r.sections.flatMap(s=>s.evidence_refs ?? [])}))},
    ...first.sections.map(row=>({...row,study:"PS-02"})),
    {label:"单周价序",importance:"核查",body:second.headline,study:"PS-03"},
    ...second.sections.map(row=>({...row,study:"PS-03"}))];
  const report = [first.headline,...sections.map(s=>s.label+"　"+s.body)].join("\n\n");
  check(sections.length <= 24 && Buffer.byteLength(JSON.stringify([report,first.action,first.followUps.map(q=>q.question)])) <= 16500);
  first.binding.studies = [first,second].map(({question,source,version},i)=>{
    const base = i ? one : four;
    const report = i ? b.pricing_ladder : a.promotion_plan;
    return {question,source,version,portfolio:base.analysis_id,weekly:base.weekly_edition.version,
      method:report.method_version,schema:i ? b.schema_version : a.schema_version,
      revision:i ? b.pricing_review.method_version : a.promotion_review.method_version,
      market:base.market_edition,windows:i ? {current:[report.week]} : report.portfolio_windows,channel:report.channel};
  });
  return {...first,sections,report,text:report+"\n\n"+first.action};
}
