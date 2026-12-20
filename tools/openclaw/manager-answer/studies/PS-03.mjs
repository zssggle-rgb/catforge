import { hasUnresolvedVariant, modelText, requireInput } from "../study-kit.mjs";
import { checkParticipants } from "../study-participants.mjs";
import { monday } from "./CI-03-verify.mjs";
import { marketName } from "./market-scope.mjs";
import { namedPrice, validateTrial, verify } from "./PS-03-verify.mjs";

const normalize = s => modelText(s).replace(/\s+/gu, "");
const week = /(?:20)?\d\dW\d\d/gu;
const topic = /价格体系|价(?:格)?梯度|价序|价格(?:关系|结构|冲突)|价带衔接|(?:同门|同品牌|相邻|系列|渠道).{0,15}(?:倒挂|价差|价域|价格档位|价(?:格|位|带)(?:区间)?.{0,6}(?:重叠|相接|重合|交叉))|(?:常规价|日常价).{0,10}活动价|活动价.{0,10}(?:常规价|日常价)|(?:价格|促销|活动价)(?:会不会|是否|会|有没有)?倒挂/u;
function match({prompt}) {
  const text = normalize(prompt).replace(marketName, " ").replace(/价值(?:名称)?(?:为|是|:)?[「“"][^」”"]+[」”"]/gu, " ");
  if (/保额|保住销额|多卖|促销选款|谁承担|分摊|过去.{0,4}周.*价差|历史价差|价差走势/u.test(text)) return 0;
  return topic.test(text) || /倒挂|价格反转|活动价越档/u.test(text) && /冰箱|对照|专业电商|平台电商/u.test(text) ? 2 : 0;
}

function direction(text, channels) {
  const message = "请明确要核价的成交渠道。比较两个渠道时，请说明以专业电商还是平台电商为基准。";
  requireInput(channels.length && channels.length <= 2 && !/全渠道|各渠道|分渠道|所有渠道|除外|排除|不要|别看|不看/u.test(text), message);
  const bases = [...text.matchAll(/(?:以|按|用)?(专业电商|平台电商)(?:作为?|为|是|做|当作)(?:主渠道|基准|参照)|(?:主渠道|基准渠道|基准)(?:为|是|:)?(专业电商|平台电商)/gu)]
    .map(x => x[1] ?? x[2]);
  const targets = [...text.matchAll(/(?:对照(?:渠道)?|对比渠道)(?:为|是|:)?(专业电商|平台电商)|(专业电商|平台电商)(?:作为?|为|是|做|当作)对照/gu)]
    .map(x => x[1] ?? x[2]);
  if (channels.length === 1) {
    requireInput(!/两(?:个|条)?渠道|跨渠道|另一渠道|对照渠道|渠道之间/u.test(text) && !targets.length, message);
    return {channel: channels[0]};
  }
  const channel = bases[0], compare_channel = channels.find(c => c !== channel);
  requireInput(channel && channels.includes(channel) && bases.every(c => c === channel) &&
    targets.every(c => c === compare_channel), message);
  return {channel, compare_channel};
}

const generic = /^(?:所有|全部|本品|我们|我品|自家|授权|全体|本品组合|全品类|全体本品|授权本品|整个|品类|同门|同品牌|各系列|各品牌)$/u;
const requests = /专家分析|我想知道|想知道|请问|请|帮我|麻烦|看一下|看下|看看|查一下|查下|查询|查看|对照|比较|对比|分析|核对|核查|核价|检查|梳理|告诉我|查|看|列出|评估|判断/;
const lead = new RegExp("^(?:先?(?:" + requests.source + ")|专业电商|平台电商|的|在)+", "u");
function brandScope(text) {
  const explicit = [...text.matchAll(/(?:主)?品牌(?:为|是|:)?[「“"]([^」”"]+)[」”"]/gu)];
  let rest = text.replace(/(?:主)?品牌(?:为|是|:)?[「“"][^」”"]+[」”"]/gu, " ");
  const brands = explicit.map(m => m[1]);
  // Only a name directly modifying the category or a quoted brand may narrow the roster.
  rest = rest.replace(/(?:^|[,。;:、 ]|专业电商|平台电商)([\p{Script=Han}A-Z]+)(?=冰箱)/gu,
    (all, prefix) => {
      const name = prefix.replace(lead, "");
      if (!name || generic.test(name)) return all;
      requireInput(/^(?:[\p{Script=Han}]{2,8}|[A-Z]{2,14})$/u.test(name) &&
        !/^(?:别|除|不|非|勿|未|无|想|要|是否|可能|也许|大概|好像|取消|忽略|排除|去掉|跳过|改|换|再|给我|下|询|来|把|等|还是|除了|哪|谁|有没|应该|但)/u.test(name) &&
        !/(?:市场|渠道|系列|电商|店|平台|地区|京东|天猫|抖音|线上|线下|自营|旗舰|直播|门|台|容积|价|档|高端|低端|仅|只|和|跟|与|或|除了|国内|全国|月|周|年)/u.test(name),
        "请给一个主品牌原名，不能把店铺、市场、系列或规格当成品牌。");
      brands.push(name);
      return all.slice(0, -name.length);
    });
  requireInput(brands.length <= 1 && !/全体|全部|所有品牌/u.test(brands.length ? text : ""),
    "请明确一个主品牌，或按全体授权本品核价。");
  return {brand: brands[0], rest};
}

const words = new RegExp([
  requests, /先/,
  /冰箱|REFRIGERATOR|全品类|品类|整个|同周|最新|业务周|当周|本期|目前|最近一周|近一周|近1周|截至|专业电商|平台电商|两个渠道|两渠道|跨渠道|主渠道|基准|参照|渠道|作为|作|当作|以|为|用|按|之间|对/,
  /全体|全部|所有|授权|本品|我品|自家|我们|同门|同品牌|相邻|系列|机型|型号|同款|各款|两款|产品|品牌|各|不同|低档|高档|价格|价位|体系|档位|梯度|价序|价差|价域|价带|成交|均价|关系|结构|冲突|倒挂|反转|同价|重合|重叠|接近|合理|过近|收窄|拉开|缺档|空档|保留|风险|哪些|哪两|哪个|哪几|哪|款/,
  /日常价|常规价|活动价|促销|衔接|定价|安排|区间|常规|活动|价值|功能|差异|对应|值得|留出|多提供|才|多少|重排|划分|划|定|有没有|会不会|有无|没|有|是否|如何|怎么|怎样|什么|会|要|没有|存在|了|是|还|与|和|以及|及|跟|从|在|里|的|吗|呢|下|中|[ ,。!?、:;()]/,
  /两个系列|各个系列|相接|交叉|挤压|相互|档/,
].map(p => p.source).join("|"), "gu");

function named(text, ctx) {
  const {models, participants: auth} = ctx;
  const trial = auth?.request?.pricing_trial;
  const action = /活动后|促销后|(?:活动价|促销).{0,15}(?:倒挂|反转|冲突|越档)/u.test(text);
  const requested = action || /试算|代入|按已确认|假设|如果|候选|直减|优惠|叠加|用券|撤券|撤回|折扣|到手价|\d+(?:元|折|%)/u.test(text);
  requireInput(!models.length && !requested && !auth || models.length && auth?.members?.length &&
    auth.request?.version === auth.version && auth.request.category_code === ctx.category &&
    !!trial === requested && !hasUnresolvedVariant(ctx.prompt),
    "点名或代入活动前，请用本次授权本品名单确认完整型号、原价序、优惠和有效期。");
  if (!auth) return text;
  requireInput(models.length <= 2 && (!trial || (action || /试算|代入|按已确认|假设/u.test(text)) &&
    trial.items.length === models.length && !/不试|取消|撤销|放弃|作废|改用|换成/u.test(text)),
    "请确认是否仍代入这份活动方案。");
  if (trial) validateTrial(trial);
  for (const m of auth.members) {
    const name = normalize(m.requested), term = trial?.items.find(row => row.sku === m.sku);
    requireInput(name && text.split(name).length === 2, "请逐一确认原问中的点名款。");
    const [before, after] = text.split(name);
    const role = before.match(/(高档|低档|高价款|低价款|上档|下档)(?:款|型号|为|是|:)*$/u);
    if (role) requireInput(term && term.role === (/高|上/u.test(role[1]) ? "upper" : "lower"),
      "高低角色与本次确认的原价序不符。");
    const prefix = before.slice(0, before.length - (role?.[0].length ?? 0));
    let suffix = after;
    // Verbatim numeric terms must be attached to that model. Never collect
    // all numbers and compare them as a bag across two different products.
    if (term) {
      const take = literal => {
        if (suffix.startsWith(literal) && !/^\d/u.test(suffix.slice(literal.length))) suffix = suffix.slice(literal.length);
      };
      take("原价" + term.basis_cny + "元");
      if (term.candidate_cny) take("到手价" + term.candidate_cny + "元");
      else for (const d of term.discounts) if (d.kind === "amount") take(normalize(d.condition) + d.value + "元");
    }
    text = prefix + " " + suffix;
  }
  requireInput(!/(?:高档|低档|上档|下档|高价款|低价款|低价|高价|另算|不叠加|互斥|撤回)/u.test(text),
    "请确认高低角色及优惠适用条件。");
  return trial ? text.replace(/按已确认(?:的)?(?:活动)?方案|代入|假设|试算|活动后|促销后/gu, "") : text;
}

function args(ctx) {
  const {category, channels, dimension} = ctx, text = normalize(ctx.prompt);
  requireInput(category === "REFRIGERATOR" && !dimension, "请明确冰箱品类。价格体系不按单项尺寸筛选。");
  const scope = direction(text, channels);
  const weeks = text.match(week) ?? [];
  requireInput(weeks.length <= 1 && weeks.every(v => Number.isFinite(monday(v))) &&
    !(weeks.length && /最新|近[一1]周|当周|本期/u.test(text)), "价格体系只核对一个业务周，例如 26W50。");
  const {brand, rest} = brandScope(named(text.replace(week, " "), ctx));
  requireInput(!rest.replace(words, "") && !/只看|仅看|除去|不含|各品牌|一部分|高档|低档/u.test(rest),
    "请按单周、完整品牌和指定渠道核价。店铺、系列、价档或另加优惠需要单独确认。");
  const auth = ctx.participants;
  const query = {category_code: category, view: "pricing_ladder", weeks: 1, ...scope,
    ...(weeks.length && {week: weeks[0]}), ...(brand && {brand}),
    ...(auth?.request.pricing_trial && {pricing_trial: structuredClone(auth.request.pricing_trial)})};
  checkParticipants("PS-03", query, ctx);
  return query;
}

function present(data, ctx) {
  const picks = ctx.participants?.members ?? [];
  const rows = data.report.findings;
  const primary = ctx.args.pricing_trial ? [] : picks.map(m => namedPrice(data, m.sku));
  const optional = [];
  for (const row of rows) {
    if (row.label === "本品成交" || row.label === "核价条件") continue;
    if (row.label === "观察缺档" && primary.length >= 7) optional.push(row);
    else primary.push(row);
  }
  return {subjects: picks.map(row => row.model), primary, optional};
}

export default {match, args, verify, present};
