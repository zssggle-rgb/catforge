import { explicitModels, hasUnresolvedVariant, modelText, requireInput } from "../study-kit.mjs";
import { verify } from "./PS-01-verify.mjs";

const otherOwner = /跟价|冲击|抢量|威胁|竞争压力|同门倒挂|价格梯度|价格体系|产品组合|发券|优惠券|限时|大促|促销|满减|补贴/u;
const already = /(?:已经?|刚刚?|上周已?经?|之前|上次)(?:把.{1,15})?(?:下调|上调|调价|降价?|涨价?)|(?:下调|上调|调价|降价?|涨价?)(?:了|过|完)|调价后.{0,8}(?:表现|怎么样|效果|如何)|(?:降价?|涨价?).{0,10}后.{0,12}(?:为什么|为何|放弃|购买|下单|效果|有效)/u;
const target = /保(?:持住?|住)?(?:原|现有|当前)?(?:销额|销售额|成交额|收入|利润|毛利|销量|量|额)|持平|不掉(?:销额|销售额)|(?:销额|销售额)不(?:变|降|少)|多卖|少卖(?:几|多少)|销量(?:要|需|得|最多|可以)|门槛|划算|有用吗|值得|试算/u;
const action = /调价|试价|调(?:整)?价格|价格.{0,6}(?:怎么调|调多少|要不要调|怎么定)|(?:要不要|该不该|能不能|是否|需不需要|应该|值得|试着)(?:涨|降|上调|下调)(?:价|几|多少|吗)|(?:降|涨)(?:价)?(?:几|多少)(?:个点|才合适)|(?:涨价|降价|上调|下调).{0,6}(?:合适|怎么试|试不试|行吗)/u;
const trial = /(?:降价?|涨价?|上调|下调|提价|降幅|涨幅|调低|调高|降到|涨到|降至|涨至|调到|调至)(?:约|到|至|为)?(?:[+\-]?(?:\d+(?:\.\d+)?|[一二两三四五六七八九十几]+)(?:%|个?点|元|块)?|多少)|(?:九五|9\.?5)折/u;
const pressure = /(?:竞品|对手)[^,，。?；;]{0,35}(?:降|涨|调价|提价)/u;
const normalize = prompt => modelText(prompt).replace(/\s+/gu, "");
// “要不要调价” is a question. “不要调价” withdraws the trial.
const refusal = /(?:取消|撤[销消回]|放弃|停止|作废|并非|而非|(?<!要|能|需|该|可)不|别)(?:打算|考虑|准备|接受|计划|建议|同意|给我|帮我|试算|假设|把价格|之前|原来|原先|上次|可以|需要|是|要|能|会|按|再|试|做|看|想|算|必|用|的|了|掉){0,5}(?:降|涨|上调|下调|调高|调低|提价|试价|调价|变价|打折)/u;
const withdrawal = /(?:降|涨|调价|下调|上调)[^,。?;]{0,12}(?:取消|撤回|作废|不算|不做|不考虑|不试)|(?:改为|改成|只看|只算|还是|决定|继续|保持|先|仍)(?:维持|保持|按)?(?:原价|现价|价格不变|不变价)/u;
function cancelled(text) {
  // “销额不降” names the goal, not a veto on lowering the price.
  const intent = text.replace(/(?:销售额|销额|成交额|收入|销量|份额|业绩)(?:保持)?不(?:降|涨)(?!价|\d)/gu, "持平");
  return refusal.test(intent) || withdrawal.test(intent);
}

// Only a complete negative clause followed by an explicit opposite trial can
// be removed. Keep the original prompt, models, channel and dates unchanged.
const correction = /(?:不是|不打算|不考虑|不再|不想|不做|不要|不|取消|撤回|放弃|先别)(降价?|涨价?|下调|上调|提价)(?:\d+(?:\.\d+)?(?:%|个点))?(?:的?试算)?[,。;](?:改为|改成|而是|是|只看|只算|考虑)?(?:若|如果|试算|试)?(?=(降价?|涨价?|上调|下调|提价)\d+(?:\.\d+)?(?:%|个点))/u;

function match({ prompt }) {
  const text = normalize(prompt);
  if (otherOwner.test(text) || /为何降价|为什么(?:要)?降价|降价原因/u.test(text)) return 0;
  if (pressure.test(text) && !/(?:我品|本款|我们|本品|这款).{0,25}(?:降|涨|试价|调价)/u.test(text) &&
      !/(?:降|涨|试价|调价).{0,35}(?:竞品|对手)/u.test(text)) return 0;
  const intent = text.replace(/(?:销量|份额|排名|销额|销售额|成交量|成交额|均价|成交价|业绩)(?:下降|上涨|下滑|降|涨)\d+(?:\.\d+)?%/gu, "");
  if (cancelled(intent) && (trial.test(intent) || /调价|试价|降价|涨价|下调|上调/u.test(intent))) return 2;
  if (already.test(text)) return 0;
  if (action.test(intent) || (trial.test(intent) && (target.test(intent) || /如果|假如|打算|考虑|若|试降|试涨|试着|计划/u.test(intent)))) return 2;
  return /(?:降价|涨价|提价|下调|上调|降几个点|涨几个点).{0,14}(?:保额|保住销额|保销额|还得多卖|多卖几台)/u.test(intent) ? 2 : 0;
}

function participants(prompt, models) {
  requireInput(models.length >= 1 && models.length <= 3 && !hasUnresolvedVariant(prompt),
    "请提供本款完整型号。如需比较，请标明同门与竞品各一款。");
  const roles = {};
  for (const model of models) {
    const token = normalize(model), prefix = prompt.slice(0, prompt.indexOf(token));
    const flag = prefix.match(/(同门|同品牌款|兄弟款|竞品|对手|我品|本品|本款|主款|这款)(?:的|型号为?|是|为|:)?(?:[\p{Script=Han}]{2,6})?$/u)?.[1];
    const role = ["同门", "同品牌款", "兄弟款"].includes(flag) ? "sibling" :
      ["竞品", "对手"].includes(flag) ? "competitor" : "own";
    requireInput(!roles[role] && !/^(同门|兄弟款|对手|本款|本品)/u.test(token),
      "请分别标明试价本款、同门和竞品，并提供完整型号。");
    roles[role] = model;
  }
  requireInput(roles.own && (!/同门|兄弟款|同品牌款/u.test(prompt) || roles.sibling) &&
    (!/竞品|对手/u.test(prompt) || roles.competitor), "请确认试价本款，并补全所指同门或竞品的型号。");
  return roles;
}

function direction(text) {
  const change = text.match(correction);
  const switched = change && refusal.test(text) && /降|下调/u.test(change[1]) !== /降|下调/u.test(change[2]);
  const active = switched ? text.replace(correction, "") : text;
  requireInput(!cancelled(active),
    "本次不代入已排除的调幅。若维持原价，请确认是否只核对原销量和销额。如要另试，请明确新的方向和幅度。");
  const clean = active.replace(/(?:销量|份额|排名|销额|销售额|成交量|成交额|业绩)(?:下降|上涨|下滑|降|涨)/gu, "");
  const lower = /降价|降幅|降(?=[\d几一二两三四五六七八九十多])|下调|调低|九五折|9\.?5折/u.test(clean);
  const raise = /涨价|涨幅|涨(?=[\d几一二两三四五六七八九十多])|上调|提价|调高/u.test(clean);
  requireInput(!(lower && raise) || /分别|对比|比较|各|三档|还是|或/u.test(clean),
    "请明确要上调还是下调，或比较相同幅度的两个方向。");
  return { side: lower === raise ? "both" : lower ? "lower" : "raise", active, switched };
}

// A price step and an absolute share target can coexist as two independent
// questions. Remove only the share's number from the step parser. The original
// text still governs scope, direction, restrictions and the picker binding.
function priceInput(text) {
  const clauses = text.split(/[。?!;]|同时|以及|另外/u).filter(Boolean);
  if (clauses.length !== 2) return text;
  const i = clauses.findIndex(part => /可争取空间|还能多卖|参考份额/u.test(part));
  if (i < 0 || trial.test(clauses[i]) || action.test(clauses[i])) return text;
  const price = clauses[1 - i];
  if (!/(?:降价?|涨价?|上调|下调)\d+(?:\.\d+)?%/u.test(price) || !target.test(price)) return text;
  const share = /((?:目标(?:销量)?份额|(?:销量)?份额目标)(?:为|是|按|设为|定为|:)?)(\d+(?:\.\d{1,4})?)%/u;
  const found = clauses[i].match(share);
  if (!found || Number(found[2]) > 100 || /(?:销额|销售额|金额|成交额)的?目标份额/u.test(clauses[i])) return text;
  clauses[i] = clauses[i].replace(share, "$1");
  return clauses.join("。");
}

function step(text) {
  const message = "请给一个相对本款近四周成交均价的调幅，范围为 0.01% 到 20%，最多两位小数。";
  requireInput(!/元|块钱|(?:降|涨|调)(?:价)?[至到]\d|标价|吊牌价|挂牌价|到手价为|建议零售价|按原价|百分点|百分之|[+\-]\d|(?:至|到)\d+%/u.test(text), message);
  if (text.includes("折")) {
    requireInput(/(?:成交均价|成交价).*?(?:九五|9\.?5)折/u.test(text) && /长期|常规|常态/u.test(text) &&
      !/%|点/u.test(text) && text.split("折").length === 2, "请确认是长期按本款成交均价打九五折，还是限时活动。");
    return "5";
  }
  const rates = [...text.matchAll(/(\d+(?:\.\d+)?|[一二两三四五六七八九十]+)(%|个?点)/gu)];
  requireInput(rates.length <= 1 && !/[\d.]+[~～至到、或-]\d|(?:降|涨|调)(?:价|低|高)?\d+(?:\.\d+)?(?![\d.%个点])/u.test(text), message);
  if (!rates.length) {
    requireInput(!/%|(?:降|涨|调)[一二三四五六七八九十两]+/u.test(text), message);
    return;
  }
  const [raw, token] = rates[0];
  const before = text.slice(0, rates[0].index);
  requireInput(/(?:降价?|涨价?|调价|上调|下调|提价|试价|试算|调幅|降幅|涨幅|调低|调高|价格)(?:幅度|为|按|各|试算|试|约|分别|了|:)?$/u.test(before)
    && text.replace(raw, "").indexOf("%") < 0, message);
  const number = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"].indexOf(token);
  const value = number >= 0 ? String(number) : token === "两" ? "2" : token;
  requireInput(/^\d{1,2}(?:\.\d{1,2})?$/u.test(value) && Number(value) >= 0.01 && Number(value) <= 20, message);
  return String(Number(value));
}

const outlet = /店|门市|专柜|卖场|商场|商城|超市|分销商|经销商|分站|站点|分部|专区|分区|片区|大区|[东南西北][站区]|华[东南西北中]|地区|省份/u;
const priceBand = /价格?带|价格?段|价位|价档|档位|价格(?:区间|范围)|[高低中](?:价|档|端)/u;
const priceRange = /[\d百千万K](?:元|块)?(?:这?一?档|及?以[上下内]|左右|[~～—–至到-](?:低于)?[一二两三四五六七八九十\d])|(?:低于|高于|超过|不到)\d{3,}(?![\d台%])/u;

function args({ models, prompt, channel, channels = [], dates = [], dimension }) {
  const text = normalize(prompt);
  const { active } = direction(text);
  requireInput(!already.test(text), "请先核实已发生调价的时间和对照条件，不能用试算判断效果。");
  requireInput(!/利润|毛利|保(?:住|持)?(?:销量|量)|预测|销量会|会多卖|弹性/u.test(text),
    "本题只能试算销额持平门槛。保利润需成本与毛利口径，销量预测需试行或弹性证据。");
  // Keep unlabelled ranges visible even if a price resembles a capacity.
  // A hyphen inside a full model code is never a price separator.
  const scope = explicitModels(prompt).reduce((rest, code) => rest.replaceAll(code, "本款"), text);
  requireInput(!outlet.test(scope.replace(/(?:专业|平台)电商/gu, " ")) && !priceBand.test(scope) && !priceRange.test(scope),
    "试价只支持一个完整渠道，无法限定具体店铺、地区或自定价档。请确认是否按整个专业电商或平台电商试算。");
  requireInput(channel && channels.length === 1 && !/全渠道|线上|线下|直播|京东|天猫|自营|其他渠道/u.test(text),
    "请指定一个试价渠道，专业电商或平台电商。");
  requireInput(!dimension && dates.every(d => /^(?:最近|近|过去)(?:4|四)周$/u.test(d)) &&
    !/本周|上周|本月|上月|今年|去年|季度|月度|同期|前四周|前4周|上个|过去一个月|同比|环比|(?:[一二三五六七八九十]|\d+)周(?!后)/u.test(text.replace(/(?:最近|近|过去)?4周/gu, "")),
    "试价只用同渠道最近四个完整业务周，请确认这个口径。");
  const roles = participants(text, models);
  const masked = models.reduce((rest, model) => rest.replaceAll(normalize(model), "本款"), active);
  const rate = step(priceInput(masked));
  return { view: "price_adjustment", ...roles, lookup: "model", channel, ...(rate && { price_step_pct: rate }) };
}

function present(data, ctx) {
  const p = data.price_adjustment;
  const rows = new Map(data.report.findings.map(f => [f.label, f]));
  const { side, switched } = direction(normalize(ctx.prompt));
  const both = side === "both";
  const [requested, alternate] = side === "raise" ? ["上调试算", "下调试算"] : ["下调试算", "上调试算"];
  const anchor = rows.get("计算锚点") ?? rows.get("基线缺口");
  const primary = [anchor, rows.get("试行与撤回"), rows.get("同门与竞品")];
  const optional = [rows.get("本款市场位置")];
  if (both) primary.push(rows.get(requested), rows.get(alternate));
  else if (!switched) optional.push(rows.get(alternate));
  primary.push(rows.get("维持对照"));
  return { subjects: [p.product, p.sibling, p.competitor].filter(Boolean).map(row => row.model),
    headline: (!both && rows.get(requested)?.detail) || rows.get("基线缺口")?.detail || data.summary,
    primary: primary.filter(Boolean), optional: optional.filter(Boolean) };
}

export default { match, args, verify, present };
