import { hasUnresolvedVariant, modelText, requireInput } from "../study-kit.mjs";
import { checkParticipants } from "../study-participants.mjs";
import { marketName } from "./market-scope.mjs";
import { verify } from "./PS-02-verify.mjs";

const clean = s => modelText(s).replace(/\s+/gu, "");
const selection = /选(?:择)?哪(?:几|些|一)?款|哪(?:几|些|一)?款.{0,6}(?:适合|参加|参促|促销)|选款|挑(?:几款|哪款|哪些款)|拿哪款|推哪款|候选|选什么机型/u;
const promotion = /促销|活动方案|参促|试销|发券|叠券|叠加|补贴分摊/u;
const terms = /(?:补贴|券).{0,10}(?:谁(?:来|出|付|承担)|分摊|承担|预算|叠加)|(?:谁出|谁付|谁来承担).{0,8}(?:钱|补贴|券)|活动预算/u;
const objective = [["volume", /冲量|冲销量|保量|拉动销量|提销量|提升销量|销量目标/u],
  ["inventory", /清库存|去库存|清理库存|消化库存|库存周转/u], ["traffic", /获客|拉新|引流/u]];
const weeks = /([1-4一二两三四])个?(?:完整)?(?:业务)?周/gu;
const duration = s => ({一:1, 二:2, 两:2, 三:3, 四:4})[s] ?? Number(s);

function match({prompt}) {
  const text = clean(prompt).replace(marketName, "").replace(/价值(?:名称)?(?:为|是|:)?[「“"][^」”"]+[」”"]/gu, "");
  if (/价格体系|价格梯度|价序|倒挂|历史报价|历史最低价|店铺最低价|上次活动|促销效果|复盘|实际核销|促销后销量/u.test(text)) return 0;
  return terms.test(text) || promotion.test(text) && (selection.test(text) ||
    /促销方案|做促销|促销怎么做|怎么促销|参加|参促|试算|叠加|叠券|活动预算|店铺券|平台券|优惠力度|补贴|试销|促销.{0,8}周/u.test(text)) ? 2 : 0;
}

const phrases = new RegExp([
  /专家分析|请问|想知道|怎么做|怎么样|怎么|如何|帮我|试一下|查一下|看看|看下|分析|请|看|的|在|按|用|做|目标|为|是|这次|本次|计划|我们|想|以|要|准备|考虑|一下/,
  /冰箱|洗衣机|电视|彩电|空调|油烟机|冰柜|电热水器|专业电商|平台电商|渠道|品牌|本品|我品|授权|自家/,
  /促销方案|活动方案|促销|活动|试销|方案|简报|已确认|试算|测算|代入|选款|候选|选择|选|挑|推|拿|哪些|哪几|哪个|哪一|几|哪|款|产品|机型|适合|参加|参促|推荐|谁|可不可以|能不能|是否|能|可以|值得|优先|先/,
  /补贴|由|谁|出钱|来|承担|分摊|出|付|钱|保额|要卖|多少|台|销量|条件|门槛|停止|停券|吗|呢|和|与|及|[ ,。!?、:;「」“”"]/,
  ...objective.map(([, re]) => re),
].map(p => p.source).join("|"), "gu");

function roles(text, auth, brief) {
  const error = "请逐款确认完整型号、参加款与同门对照方向，并按原活动简报提供条件。";
  const seats = auth.members.map(m => ({...m, code:clean(m.model)}));
  const labels = new Map(seats.map((m,i) => [m.sku, "#" + i]));
  requireInput(!text.includes("#") && !hasUnresolvedVariant(text), error);
  for (const m of seats.sort((a,b) => b.code.length - a.code.length)) {
    requireInput(m.code && text.includes(m.code) && m.code === clean(m.requested), error);
    text = text.replaceAll(m.code, labels.get(m.sku));
  }
  const expected = new Map(brief.items.map(row => [labels.get(row.sku), row.sibling ? labels.get(row.sibling) : null]));
  const found = new Map();
  const named = /(#\d+(?:[、和与及]#\d+)*)(?:一起|共同|都)?(?:参促|参加)(?:促销|活动)?(?:[,、]?(?:以|用|与|和)?(?:同门)?(#\d+)(?:作|做|作为|为)?(?:同门)?对照|[,、]?互为对照)?/gu;
  text = text.replace(named, (clause, group, sibling) => {
    const models = group.match(/#\d+/gu);
    const mutual = clause.endsWith("互为对照");
    requireInput(!mutual || models.length === 2, error);
    for (const id of models) {
      requireInput(!found.has(id), error);
      found.set(id, mutual ? models.find(v => v !== id) : sibling ?? null);
    }
    return " ";
  });
  if (!found.size && seats.length === 1 && (text.match(/#0/gu) ?? []).length === 1) {
    found.set("#0", null);
    text = text.replace("#0", " ");
  }
  requireInput(found.size === expected.size && [...found].every(([id, peer]) => expected.get(id) === peer), error);
  return text;
}

function conditions(text, brief) {
  const spans = [...text.matchAll(weeks)];
  requireInput(spans.length === 1 && duration(spans[0][1]) === (brief.duration_weeks ?? 1) &&
    !/最近|过去|日历|上周|前[一二两三四1-4]/u.test(text), "请按已确认简报指定一至四个完整促销周，历史统一使用最新四周。");
  const amount = (label, value) => {
    requireInput(value != null, "请先确认逐券金额与预算。");
    const literal = label + String(value) + "元";
    requireInput(text.includes(literal), "金额与原确认条件不符，请重新核对。");
    text = text.replace(literal, " ");
  };
  if (text.includes("预算")) amount(text.includes("商家预算") ? "商家预算" : "预算", brief.seller_budget_cny);
  // A free-standing number is unambiguous for one participant only. Multiple
  // offers require an independent confirmed brief, never a bag of amounts.
  if (brief.items.length === 1) {
    const row = brief.items[0];
    if (text.includes("常规到手价")) amount("常规到手价", row.regular_hand_price_cny);
    if (text.includes("标价")) amount("标价", row.page_price_cny);
    for (const term of row.discounts ?? []) {
      const label = {direct_rebate:"直减", shop_coupon:"店铺券", platform_coupon:"平台券"}[term.mechanism];
      if (text.includes(label)) amount(label, term.amount_cny);
    }
    if (/互斥|可叠加|不可叠加|不能叠加/u.test(text)) {
      const mode = text.match(/互斥|不可叠加|不能叠加|可叠加/u)[0];
      requireInput(row.can_stack === (mode === "可叠加"), "叠加条件变更后请重新确认简报。");
      text = text.replace(mode, " ");
    }
  }
  return text.replace(weeks, " ");
}

function args(ctx) {
  const {prompt, models, category, channel, channels, dimension, participants:auth} = ctx;
  let text = clean(prompt);
  const goals = objective.filter(([, re]) => re.test(text)).map(([goal]) => goal);
  requireInput(category && !dimension && channel && channels.length === 1 && !/跨渠道|各渠道|全渠道|按渠道/u.test(text),
    "请确认促销品类、一个成交渠道和目标（冲量、清库存或获客）。");
  const picking = selection.test(text) && !models.length;
  requireInput(goals.length <= 1 && (!picking || goals.length === 1),
    "请明确一个促销目标，冲量、清库存或获客。");
  requireInput(!/取消|撤销|不参加|不做|改成|改为|不要|排除|只看|仅看|除了|不含|维持原价/u.test(text) &&
    !hasUnresolvedVariant(prompt), "促销对象或条件发生变化，请提供完整型号和重新确认的简报。");
  const request = auth?.request;
  requireInput(auth?.question === "PS-02" && auth.version && request?.version === auth.version &&
    request.category_code === category && request.weeks === 4 && request.channel === channel && auth.weeks?.length === 4,
    picking ? "请先核实本次授权的主品牌本品完整名单，再按目标选款。选中不代表批准参加。" :
    "试算需独立核实完整型号、参加与对照款、目标、促销周数和优惠简报。请先确认本次授权。");
  const query = {category_code:category, view:"promotion_plan", weeks:4, channel};
  if (picking) {
    const input = request.promotion_selection;
    requireInput(input?.brand && input.objective === goals[0] && auth.roster?.length && !auth.members.length &&
      text.includes(clean(input.brand)), "请确认本次选款品牌、目标和完整授权名单。");
    text = text.replace(clean(input.brand), " ");
    query.promotion_selection = {brand:input.brand, objective:goals[0]};
  } else {
    const brief = request.promotion_brief;
    requireInput(models.length && brief?.objective && (!goals.length || goals[0] === brief.objective) &&
      /参加|参促|试算|测算|按已确认/u.test(text), "请确认参加款、对照款、促销目标和已核准的简报。");
    const brands = new Set(auth.members.map(m => clean(m.brand)));
    if (brands.size === 1) {
      const [brand] = brands;
      if (text.includes(brand)) text = text.replace(brand, " ");
    }
    text = conditions(roles(text, auth, brief), brief);
    query.promotion_brief = structuredClone(brief);
  }
  requireInput(!text.replace(phrases, ""), "请核对是否另限店铺、市场、价档、期间、承担方或优惠。条件变化须重新确认。");
  checkParticipants("PS-02", query, ctx);
  return query;
}

function present(data, ctx) {
  const primary = data.report.findings.filter(r => r.label !== "其他未选原因");
  return {subjects:ctx.participants.members.map(m => m.model), primary,
    optional:data.report.findings.filter(r => r.label === "其他未选原因")};
}

export default {match, args, present, verify};
