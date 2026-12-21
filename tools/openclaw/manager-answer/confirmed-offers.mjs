import { isDeepStrictEqual as equal } from "node:util";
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
    equal(promotion.scope,pricing.scope) && promotion.weekly_version === pricing.weekly_version &&
    p.version === q.version && p.channel === q.channel && p.category_code === q.category_code &&
    p.promotion_brief && !p.promotion_selection && !q.compare_channel && q.pricing_trial);
  const {items, duration_weeks:weeks} = p.promotion_brief, terms = q.pricing_trial.items;
  const {valid_from:start, valid_until:end} = promotion;
  check(Array.isArray(items) && Array.isArray(terms) && items.length && items.length <= 2 &&
    items.length === terms.length && new Set(items.map(x=>x.sku)).size === items.length &&
    Number.isInteger(weeks) && weeks >= 1 && weeks <= 4 && day(end)-day(start)+1 === weeks*7);
  for (const item of items) {
    const term = terms.find(t=>t.sku === item.sku);
    check(term && term.valid_from === start && term.valid_until === end && term.brand === q.brand &&
      cents(item.regular_hand_price_cny) === cents(term.basis_cny) && !term.candidate_cny &&
      item.discounts?.length && item.discounts.length === term.discounts?.length &&
      (term.can_stack ?? null) === (item.can_stack ?? null) && (item.discounts.length === 1 || item.can_stack === true));
    item.discounts.forEach((d,i)=>{
      const t = term.discounts[i];
      check(t.kind === "amount" && t.condition === (d.condition ?? mechanism[d.mechanism]) &&
        cents(t.value) === cents(d.amount_cny));
    });
  }
}

function reconcile(a,b) {
  const plan = a.promotion_plan, ladder = b.pricing_ladder, review = b.pricing_review;
  check(equal(plan.scope,ladder.scope) && equal(plan.weekly_edition,ladder.weekly_edition) &&
    plan.portfolio_windows.current.at(-1) === ladder.week && plan.channel === ladder.channel &&
    plan.version === ladder.version && a.analysis_id !== b.analysis_id);
  let unresolved = !review.bands_available;
  for (const item of plan.items) {
    const {sku,sibling} = item.offer;
    const t = review.items.find(x=>x.sku === sku);
    check(t && item.model === t.model && cents(item.promotional_hand_price_cny) === cents(t.after_cny));
    const member = ladder.members[sku];
    check(member.in_brand_scope && member.brand === ladder.brand);
    if (!member.band) unresolved = true;
    if (!sibling) continue;
    const peer = ladder.members[sibling];
    check(peer?.in_brand_scope && member.market === peer.market && item.sibling_same_market);
    const pair = review.comparisons.find(x=>x.basis === "trial" &&
      [x.upper_sku,x.lower_sku].includes(sku) && [x.upper_sku,x.lower_sku].includes(sibling));
    if (!pair) unresolved = true;
    else if (pair.status !== "base_tie") check(t.role === (pair.upper_sku === sku ? "upper" : "lower"));
  }
  const stop = review.comparisons.some(x=>x.basis === "trial" && ["tied","reversed"].includes(x.status)) ||
    a.promotion_review.items.some(x=>x.variants.some(v=>["reversed","tied"].includes(v.sibling_order))) ||
    ["over","known_over"].includes(a.promotion_review.budget.status);
  if (stop) return "预算或同门价序触及停止条件，暂停该方案。";
  if (unresolved || !review.comparisons.some(x=>x.basis === "trial"))
    return "缺有效分档、成交参照或完整对照，无法判定活动后价序。";
  return "仅为两份已确认条件下的推演，未核对毛利、权益和可售前暂停。";
}

export async function confirmedOffers(input, signal, ops, promotionDispatch, pricingDispatch) {
  signal.throwIfAborted();
  const {promotion,pricing} = structuredClone(input ?? {});
  compatible(promotion,pricing);
  const execute = async (fn,approval)=>{
    let data;
    const read = async (tool,args,abort)=>{
      const original = await ops.read(tool,args,abort);
      if (args.view === approval.request.view) data = structuredClone(original);
      return original;
    };
    const answer = await fn(approval.prompt,signal,{...ops,read},approval);
    check(data && answer.source === data.analysis_id && followEvidence(answer));
    return {answer,data};
  };
  const {answer:first,data:a} = await execute(promotionDispatch,promotion);
  const {answer:second,data:b} = await execute(pricingDispatch,pricing);
  signal.throwIfAborted();
  const verdict = reconcile(a,b);
  const sections = [
    {label:"活动假设与停止线",importance:"重点",body:verdict+
      "促销按近四周折算。核价按末周与原高低角色，未参促同门的单周参照与四周均价分别核对。不作效果或品牌净结算承诺。"},
    ...first.sections.map(row=>({...row,study:"PS-02"})),
    {label:"单周价序",importance:"核查",body:second.headline},
    ...second.sections.map(row=>({...row,study:"PS-03"}))];
  const report = [first.headline,...sections.map(s=>s.label+"　"+s.body)].join("\n\n");
  check(sections.length <= 24 && Buffer.byteLength(JSON.stringify([report,first.action,first.followUps.map(q=>q.question)])) <= 16500);
  first.binding.studies = [first,second].map(({question,source,version})=>({question,source,version}));
  return {...first,sections,report,text:report+"\n\n"+first.action};
}
