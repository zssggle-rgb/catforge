import { marketName } from "./studies/market-scope.mjs";
import { AsyncLocalStorage } from "node:async_hooks";

export class Clarify extends Error {}

// Keep the original question verbatim. Normalize only the identifier we compare.
export const modelText = text => text.replace(/[！-～]/gu, c =>
  String.fromCharCode(c.charCodeAt(0) - 0xfee0)).toUpperCase();

// Treat an observed shortfall and an immediately following proposed remedy
// as two goals. No sales decline or price change is assumed to be factual.
const weakSales = /(?:卖得(?:少|差)|卖不动|掉量|销量(?:为什么|为何|为啥)?(?:下降|下滑|掉|跌))了?$/u;
const proposedCut = /^(?:如果|若|试)?(?:降价|(?:降价?|下调)\d+(?:\.\d+)?%)(?:能解决(?:问题)?吗|能改善吗|有用吗)$/u;

export function weakSalesContext(prompt) {
  const text = modelText(prompt).replace(/\s+/gu, "").replace(/[?。!]$/u, "");
  const clauses = text.split(/[,?;。]/u);
  if (clauses.length < 2 || !proposedCut.test(clauses.pop()) || !weakSales.test(clauses.at(-1))) return;
  return clauses.join(",");
}

export function asksIfCutHelps(prompt) {
  const context = weakSalesContext(prompt);
  return context !== undefined && !/未|没|不(?!动)|无需|别|已降|降价|涨价|调价|试价|竞品|对手|促销|优惠|发券|同门|%/u.test(context);
}

// Keep hyphenated identifiers intact. A signed price percentage and a week
// in parentheses are query conditions rather than part of the SKU.
// A token is a lookup candidate, never evidence of a registered product.
// Exclude measurements, business weeks and market identifiers before looking
// for brand/capacity aliases. Never extract just one side of an internal slash.
const token = /[A-Z0-9]+(?:(?:[-+](?!\d+(?:\.\d+)?\s*%)|[._/@])[A-Z0-9]+|\((?!(?:20)?\d{2}W\d{2}\))[A-Z0-9]+\)[A-Z0-9]*)*(?:\+(?!\d))?/gu;
const measurement = /^(?:(?:20)?\d{2}W\d{1,2}|M\d+-\d+|\d+(?:\.\d+)?(?:L|KG|MM|CM|M|DB|KW|W|KWH|HZ|ML|K|D|V|PA))$/u;

// Shared by the planner and its nested study adapters. No catalogue, grants
// or mutable collection pass between concurrent requests.
const directory = new AsyncLocalStorage();
export const withSubjects = (rows, run) => directory.run(rows, run);
export const currentSubjects = () => directory.getStore() ?? [];

// The gateway has no catalogue. Split identifiers (including non-Latin
// words) must reach the worker, without mistaking dates or measurements for SKUs.
export function mayNameProduct(prompt) {
  const words = (modelText(prompt).match(token) ?? []).filter(x => !measurement.test(x));
  return words.some(x => /[A-Z]/u.test(x)) && words.some(x => /\d/u.test(x));
}

export function* modelSpans(text) {
  const hits = [];
  for (const row of currentSubjects()) {
    const value = modelText(row.model);
    for (let index = text.indexOf(value); index !== -1; index = text.indexOf(value, index + value.length))
      hits.push({value, index, end:index + value.length, known:true});
  }
  for (const {0: value, index} of text.matchAll(token)) {
    if (value.length < 4 || !/[A-Z]/u.test(value) || !/\d/u.test(value) || measurement.test(value) ||
        /^\d+\(|^\d+K-\d+K$/u.test(value) || /编码\s*$/u.test(text.slice(0,index))) continue;
    if (!hits.some(x => index >= x.index && index + value.length <= x.end))
      hits.push({value, index, end:index + value.length});
  }
  let cursor = 0;
  for (const hit of hits.sort((a,b) => a.index - b.index || b.end - a.end)) {
    if (hit.index < cursor) continue;
    yield hit;
    cursor = hit.end;
  }
}

// Only remove the attached, authorised name from the scope check. A second
// mention of a shop elsewhere must still constrain the original request.
export function outsideProducts(prompt) {
  let text = modelText(prompt);
  for (const span of [...modelSpans(text)].reverse()) {
    if (!span.known) continue;
    const row = currentSubjects().find(x => modelText(x.model) === span.value);
    const brand = modelText(row.brand ?? "");
    let left = text.slice(0, span.index).trimEnd();
    if (brand && left.endsWith(brand)) left = left.slice(0, -brand.length);
    text = left + " " + text.slice(span.end);
  }
  return text;
}

export function explicitModels(text) {
  return Array.from(modelSpans(modelText(text)), x => x.value);
}

function afterModel(suffix) {
  return suffix.trimStart()
    .replace(/^(?:(?:的|冰箱|空调|洗衣机|彩电|电视|冰柜|油烟机|电热水器)\s*){1,3}/u, "");
}

// Code and capacity lookups must both consume the whole model. A supported
// parenthesized suffix is already part of the token; a second marker is not.
function unresolved(tail) {
  const qualifier = /^(?:VS\.?(?![A-Z0-9])|(?:\(|【|\[)?\s*(?:[+\-−]?\s*\d+(?:\.\d+)?\s*(?:%|°|度|元|台|折|周|毫米|厘米|CM|MM)|(?:20)?\d{2}W\d{2}))/u;
  if (qualifier.test(tail) || /^(?:\/\s*)?[A-Z]{2,}-\d{2,}/u.test(tail)) return false;
  const rest = tail.replace(/^(?:[+‐‑–—_·/-]|[([【])\s*/u, "");
  if (tail.startsWith("+") || (rest !== tail &&
      /^(?:\p{Script=Han}{1,6}款|版|升级|旗舰|增强|经典|尊享|定制|限量|标准|新版|纪念|改进|高配|低配|顶配|豪华)/u.test(rest))) return true;
  return /^(?:[A-Z0-9]|(?!的|是|有|哪)\p{Script=Han}{1,6}版|(?:升级|标准|旗舰|纪念|经典|改进|新)款)/u.test(rest);
}

// Only take a whole token from a bare weekly request. The authorised catalogue
// resolves the literal model and the study receipt must confirm the same model.
// The Feishu admission filter and the worker must agree before either one
// takes a single-model operating question away from a specialist route.
export function weeklySubject(prompt) {
  const codes = explicitModels(prompt);
  if (codes.length !== 1) return;
  const topic=modelText(prompt).replace(codes[0],"").replace(/[\s,!?。]/gu,"");
  if (/^(?:请|帮我)?(?:看一下|分析一下)?(?:我的产品|这款|的)?(?:经营五问|经营诊断|最近经营得怎么样|哪些竞(?:品|争对手)正在对我产生威胁|与竞品相比有什么优势和不足|卖点是否需要调整|价格是否需要调整(?:为什么)?)$/u.test(topic))
    return codes[0];
}

export function hasUnresolvedVariant(prompt) {
  if (weeklySubject(prompt)) return false;
  const text = modelText(prompt);
  for (const {value, end, known} of modelSpans(text)) {
    if (!known && (/[+\/]/u.test(value) || /^\d+(?:L?[(-]|[A-Z]$)/u.test(value))) return true;
    if (unresolved(afterModel(text.slice(end)))) return true;
  }
  for (const mention of capacityMentions(prompt)) {
    if (mention.variant) return true;
  }
  return false;
}

// Shared by the six original questions and the study adapters. Classify
// numerical constraints before looking for a suffix, never the other way round.
export function* capacityMentions(prompt) {
  const text = modelText(prompt);
  const codes = [...modelSpans(text)];
  const spans = /(\p{Script=Han}{2,30})\s*([1-9]\d{1,3})(?!\d)(?:L|升(?!级))?/gu;
  for (const match of text.matchAll(spans)) {
    const end = match.index + match[0].length;
    if (codes.some(code => code.index < end && code.end > end - match[2].length)) continue;
    // Only an explicit door angle is equivalent to °. A capacity label
    // (e.g. 对开门505升) and a separate brand + number remain candidates.
    if (match[1].endsWith("开门") && match[0].endsWith(match[2]) && /^\s*度/u.test(text.slice(end))) continue;
    // Catalog bands may omit 元. Leave the exact label for the market
    // adapter and skip only its endpoints, never a separate SKU in the text.
    if (match[1].endsWith("低于") || (/(?:价带|价位|价格|档位|电商|市场)$/u.test(match[1]) &&
        /^(?:至低于\d+|及以上)/u.test(text.slice(end)))) continue;
    const tail = afterModel(text.slice(end));
    // 505只 is a count, while 505只看专业电商 scopes a product lookup.
    const unit = /^(?:[%元台款个名件套年周月日天万千百折倍点°]|只(?!看\s*(?:专业|平台)电商)|毫米|厘米|(?:MM|CM|KG)(?![A-Z0-9版])|\.\d)/u;
    const range = /^[-~–—至]\s*\d+(?:\.\d+)?\s*(?:元|台|款|周|档|毫米|厘米|MM|CM)/u;
    if (unit.test(tail) || range.test(tail) ||
        (/^(?:\d{2}|20\d\d)$/u.test(match[2]) && /^W\d{1,2}(?!\d)/u.test(tail))) continue;
    yield { prefix: match[1], index: match.index, end, variant: unresolved(tail) };
  }
}

// The market total in “市场规模10000元以上” is not a unit price. Only a
// confirmed MR-02 lower bound can account for it. Keep decimal precision,
// and leave every other amount, outlet and region for the ordinary checks.
function channelText(text, study) {
  const args = study?.args;
  if (study?.question !== "MR-02" || study.tool !== "get_market_size" || study.models?.length !== 0 ||
      args?.view !== "opportunity" || args.opportunity_review !== true ||
      typeof args.brand !== "string" || !args.brand.trim() ||
      !args.channel || args.channel !== text.match(/只看((?:专业|平台)电商)/u)?.[1]) return text;
  return text.replace(/市场(?:规模|容量|销额|销售额)(\d+(?:\.\d+)?)元以上/u, (phrase, value) => {
    const [whole, fraction = ""] = value.split(".");
    const amount = [whole.replace(/^0+(?=\d)/u, ""), fraction.replace(/0+$/u, "")].filter(Boolean).join(".");
    return amount !== "0" && amount === args.rules?.min_market_revenue ? " " : phrase;
  });
}

// A published channel does not authorize a claim about an individual shop
// or a user-defined price segment. Preserve 同价位 and 同档 reference groups.
export function checkChannelScope(prompt, study) {
  const text = channelText(modelText(prompt).replace(/\s+/gu, ""), study).replace(/(?:专业|平台)电商/gu, " ");
  const outlet = /店|分站|站点|分部|商场|商城|专柜|卖场|专区|门市|分区|片区|大区|[东南西北]站|[东南西北]区|华[东南西北中]|地区|省份/u;
  const tier = /[高中低]端|[高中低]价(?:位|带|档|段|区|产品|机型)|(?:价格|价)(?:区间|段)|[这那]档|(?<!同)一档|[一二两三四五六七八九十][百千万](?:元|到|至|档)|\d+元?(?:以上|以下|以内|档|价位)|\d{3,}元?(?:到|至|~|[-–—])\d{3,}/u;
  requireInput(!outlet.test(text) && !tier.test(text),
    "当前只能核对已发布的成交渠道，不能把指定店铺、地区或自定价格段当成整个渠道。");
}

// Check syntax on a copy only. A full code can follow a literal brand, which
// checkNamedBrands must still verify against the receipt for that model.
export function scopeText(prompt, models) {
  let text = modelText(prompt).replace(/\s+/gu, "");
  requireInput(!text.includes("\0"), "请核对提问中的型号。");
  for (const name of [...models].sort((a, b) => b.length - a.length)) {
    const key = modelText(name).replace(/\s+/gu, "");
    text = text.replaceAll(key, /^[A-Z]{2,}-/u.test(key) ? "\0" : " ");
  }
  return text;
}

export function requireKnownScope(text, words) {
  const understood = part => !part.replace(words, "").trim();
  const parts = text.split("\0");
  const known = parts.every((part, index) => {
    if (understood(part)) return true;
    if (index === parts.length - 1) return false;
    // A brand can end in a grammatical particle (e.g. 美的). Check a
    // contiguous suffix before the code instead of deleting particles first.
    for (let size = 2; size <= Math.min(14, part.length); size++) {
      const label = part.slice(-size);
      if (/^(?:\p{Script=Han}{2,8}|[A-Z]{2,14})$/u.test(label) &&
          !/省|市|区|县|仓|店|站|价|门|限|仅|只|排除/u.test(label) && understood(part.slice(0, -size))) return true;
    }
    return false;
  });
  requireInput(known, "请确认是否查整个成交渠道。店铺、地区、仓库、价档或商品筛选不能直接按全渠道回答。");
}

// Only an explicitly narrowed channel needs this extra check. Do not
// interpret arbitrary text between the channel and the question as filler.
const channelWords = new RegExp([
  /请帮我|我想知道|帮我|麻烦|请问|想知道|想了解|能不能|查一下|看一下|看看|请|核查|判断|拆解|检查|复盘|解释|请教|原因|同比|环比/,
  /专业电商|平台电商|成交渠道|渠道|冰箱|冰柜|空调|洗衣机|电视|彩电|油烟机|电热水器|型号|机型|SKU/,
  /(?:最近|过去|近|前)?(?:[一二两三四五六七八九十]+|\d+)周|(?:20)?\d{2}W\d{2}|最近|近期|现在|当前|本期|末周|前期|最新|完整周|上期|截至/,
  /销量|销售额|销额|量额|量价|成交量|成交额|成交价|均价|量份额|额份额|份额|占比|单价|价格|报价|表现|经营|诊断|原因|影响|变化|问题|市场|大盘|整体|自身|自己|本款|这款|这台|我品|本品|同门|竞品|对手|竞争|冲击|压力|威胁|抢走|抢量/,
  /上涨|下跌|上升|下降|下滑|跌幅|降幅|变动|下调|上调|调价|降价|涨价|试算|保住|保持|保额|持平|恢复|反弹|增长|变差|掉量|掉额|少卖|多卖|增加|减少|放量|回升|走弱|回落|双降|持续|变|涨|跌|升|降|掉|保/,
  /同(?:一)?(?:价位|价格带|档位|档)|参考份额|目标份额|中位数|可争取空间|拿到|达到|做到|优势|短板|排名|名次|位置|排第几|属于|所在|基础市场|细分市场|处在哪个|如果|假如|假设|要是|若|预计|需要|要|应该|先查|先看|建议|核对|分析|对比|相比|比较|对照/,
  /\d+(?:\.\d+)?(?:%|台)|为什么|为何|为啥|怎么回事|怎么样|怎么|如何|多少|哪个|哪些|什么|是不是|是否|还有|还是|有没有|没有|能否|才|能|已|还|就|也|与|跟|比|和|及|在|的|是|有|吗|了|呢|嘛|么|它|台|[,.!?、。:;()]/,
].map(word => word.source).join("|"), "gu");

export function confirmChannelRequest(prompt, { models, question, args, tool }) {
  const brandJoint = question === "CI-01" && tool === "get_brand_profile" && args?.joint === true && !models.length;
  const outside = brandJoint || ["MR-02", "BA-03", "BA-01", "BA-02"].includes(question) ? prompt.replace(marketName, " ") : prompt;
  const only = outside.match(/只看\s*((?:平台|专业)电商)/u);
  if (!only) return;
  if (brandJoint && args.channel === only[1] && args.brand && args.category_code) return;
  const scopedMarket = tool === "get_market_size" && !models.length && args?.channel === only[1] &&
    new Set(outside.match(/(?:平台|专业)电商/gu)).size === 1;
  if (["BA-01", "BA-02", "BA-03"].includes(question)) {
    // These studies consume every qualifier, including market and window.
    // Verify their scope instead of applying the SKU vocabulary.
    const subject = question === "BA-03" ? args?.view === "environment" :
      args?.view === (question === "BA-01" ? "brand_performance" : "brand_risk") && typeof args.brand === "string" &&
      args.brand.trim() && outside.includes(args.brand);
    requireInput(scopedMarket && subject && args.category_code &&
      Number.isInteger(args.weeks) && args.weeks > 0 && args.weeks <= 13,
    "请确认品类、成交渠道和业务周，不能缩小到个别机型。");
    return;
  }
  // The CI-03 joint view consumes the complete category question, including
  // the one named channel. Keep the general outlet and price checks above it.
  if (question === "CI-03" && tool === "get_consumer_map" && args?.view === "demand_coverage" &&
      !models.length && args.category_code && args.channel === only[1] &&
      outside.match(/(?:平台|专业)电商/gu)?.length === 1) return;
  // Both brand studies validate the entire scope with the MR-01 parser.
  const landscape = question === "MR-01" && args?.view === "size" && args.brand_landscape === true;
  const opportunity = question === "MR-02" && args?.view === "opportunity" && args.opportunity_review === true;
  if ((landscape || opportunity) && scopedMarket && typeof args.brand === "string" && args.brand.trim()) return;
  // These studies consume the complete scope themselves, including
  // comparison roles, dimensions, explicit battlefields and price groups.
  if (["MR-05", "MR-06", "PR-06", "PI-02"].includes(question)) return;
  const parts = scopeText(prompt, models).split(/只看(?:专业|平台)电商/u);
  requireInput(parts.length === 2, "请确认一个完整成交渠道。");
  requireKnownScope(parts.join(" "), channelWords);
}

// The gateway replaces the exact alias with the selected brand and code.
// Use the same grammatical boundary before and after that substitution.
export function subjectPrefix(prefix, tail) {
  // Treat a sibling label as a role only at a participant boundary. Keep
  // any following brand intact for the same check after SKU resolution.
  const sibling = /(?:^|[\s,。?!、]|冰箱|电商|比较|对比|参照|对照|以及|和|与|跟|看|查)(?:同门|同品牌款|兄弟款)(?:型号为?|是|为|的(?=\p{Script=Han}{2}))?/u;
  prefix = prefix.split(sibling).at(-1);
  // The removal verb is not the brand. Keep the name after the verb so
  // “撤下乙牌 XA-305Z” still has to match that exact product.
  prefix = prefix.split(/(?:^|[\s,。?!、]|电商|冰箱|如果|假设|同时|一起|一同|一并|联合|分别|再|试着|请)(?:撤下|撤掉|下架|移除|停卖|停售)/u).at(-1);
  // 以 and 拿 may be part of the brand. Only strip a leading preposition
  // when the other half of the comparison immediately follows this SKU.
  if (/^\s*(?:作为|用作|当作|为|做|作|当)(?:对标|对照|参考|参照|竞品|对手|标杆)/u.test(tail)) {
    const pair = prefix.match(/(?:^|[\s,。?!、]|电商|冰箱|请)(?:以|拿)(\p{Script=Han}{2,8}|[A-Z]{2,14})$/u);
    if (pair) prefix = pair[1];
  }
  const role = /(?:(?:参考|对标|对照|参照|对手|竞品)(?:款|机型)?|现款|本品|我品|我方)(?:的(?=\p{Script=Han}{2}))?/u;
  return prefix.split(role).at(-1).split(/放弃了?|(?:选择|选|买)了|升级|改造|改进/u).at(-1);
}

// The market tool looks up a bare model, so a successful lookup alone does
// not prove the brand in the original question. Check every occurrence,
// including two conflicting mentions of the same model, against its own row.
export function checkNamedBrands(prompt, products) {
  const text = modelText(prompt);
  const names = new Map([...products].map(([code, label]) => [modelText(code), modelText(label)]));
  for (const match of modelSpans(text)) {
    const code = match.value;
    if (!names.has(code)) continue;
    // Peel off only the syntactic suffix attached to this particular model.
    // Splitting on spaces first would discard the brand in “品牌乙 型号：AB-301X”.
    const before = text.slice(0, match.index).trimEnd()
      .replace(/[,、]?\s*(?:型号|款号|机型|SKU)\s*[为是]?\s*[:(【\[]?\s*$/u, "")
      .trimEnd()
      .replace(/(?:(?:[:(【\[]|冰箱|空调|洗衣机|彩电|电视|冰柜|油烟机|电热水器|这款|这台|上周|本周|下周|近期|最近)\s*){1,6}$/u, "")
      .trimEnd();
    const prefix = subjectPrefix(before, text.slice(match.index + code.length));
    const token = prefix.split(/(?:请问|知道|了解|帮我|分析|看看|比较|对比|换成|关于|查下|一下|顾客|选择|购买|买|给|与|跟|把|查|看|和|对|比|用|或|选|让|为|问|是|从|将|到|竞品|我品|本品|平台电商|专业电商|冰箱|空调|洗衣机|彩电|电视|冰柜|油烟机|电热水器|\bVS\.?\b|[\s，,。？?、])/u).at(-1);
    if (!/^(?:\p{Script=Han}{2,8}|[A-Z]{2,14})$/u.test(token) ||
        /^(?:消费者|用户|产品|冰柜|油烟机|电热水器|市场|单品|品牌|系列|重点产品|SKU|REFRIGERATOR|AC|TV|WASHER|FREEZER)$/u.test(token)) continue;
    const actual = names.get(code);
    requireInput(actual === token + " " + code || (token.endsWith("的") && actual === token.slice(0, -1) + " " + code),
      "请核对您指定的品牌与完整型号，二者未能在同一款产品上确认。");
  }
}

/** Resolve an incomplete business request before a tool call, without inventing missing inputs. */
export function requireInput(condition, message) {
  if (!condition) throw new Clarify(message);
}
