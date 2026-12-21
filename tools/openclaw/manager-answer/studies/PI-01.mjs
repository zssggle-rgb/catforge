import { isDeepStrictEqual as same } from "node:util";
import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { weekStart } from "./PR-03-verify.mjs";
import { verifyPlan } from "./PI-01-verify.mjs";

const adjacent = /现款迭代|改款|升级|调整卖点|卖点.*(?:怎么|如何|调整|改写)|主卖点|宣传|脚本|文案|产品线|组合布局|组合规划|合并|撤款|淘汰|保留哪些|上市后|销量|销额|下架|放量|新品定价|调价|促销|怎么选|怎么挑|买哪|值得买/u;
const buyer = /购买|买家|已购|下单|实际用户|真实用户|买单|谁(?:会|在|要|愿意)?买|为什么.{0,4}买|买.{0,4}(?:动机|原因|意愿)/u;
const newItem = /下一?[款台代]|新(?:产品|品|款|冰箱|电视|彩电|空调|洗衣机|电热水器|油烟机|冰柜)|(?:新|另|单独)(?:开|做|开发|设计)一款/u;
const designAction = /定义|设计|开发|规划|立项|试制/u;
const define = /定义|设计|开发|规划|要做|想做|该做|先做|再做|做[一哪什啥个]|做不做|怎么做|如何做|做成|单开|另开|优先上|要不要上|立项|试制|新品机会|新品方向|(?:核心|必备)规格|聚焦哪|(?:目标|服务)(?:客群|人群)|定哪个价位/u;
const marketLabel = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const simpleMarket = /(?:基础|细分)市场\s*[是为：:]?\s*([\p{Script=Han}]{1,16})(?=[，,。;；\s]|$)/gu;
const tier = /(?:价带|价格带|价档)\s*[是为：:]?\s*[「“"]([^」”"]+)[」”"]/gu;
const needCode = /(?:需求(?:分组|编码|键)?)?\s*[是为：:]?\s*[「“"]?((?:task|concern):[A-Za-z\d_./-]+)[」”"]?/gu;
const week = /(?:20)?\d{2}W\d{2}/giu;
// Consume a complete open question. A named audience or an existing
// brand's customer profile must not disappear with these design words.
const group = /消费者|消费群体|消费人群|人群|群体|客群|用户|客户|顾客|家庭|受众|人/u.source;
const which = "(?:谁|(?:哪些|哪几类|哪一?类|哪种|哪个|什么样的?|什么)(?:" + group + "))";
const audience = new RegExp([
  "(?:主要|重点)?(?:服务|面向|针对|适合|主攻|卖给|瞄准|给|为)" + which,
  "(?:主要|重点)?目标(?:" + group + ")(?:是|有)?(?:" + which + "|哪些)?",
].join("|"), "gu");
const words = new RegExp([
  /给我出|这回|这次|下一个|下代|一份|出具|写|先考虑|考虑|重点|聚焦|该不该|怎么定(?!义)|定(?=哪)|更|原则|指标|必须|需要|差别|放弃|舍弃/,
  /专家分析|帮我|给我|请问|请|看看|看下|建议|一下|我们|我方|我品|本品|想知道|想了解|应该|应当|适合|可以|优先|值得|需要|是否|要不要|有没有必要|为什么|什么样|哪个|哪些|哪种|哪款|什么|如何|怎么|怎样|咋|啥|做成|做不做|是不是|最先|还是/,
  /下一款|下一台|下一代|下款|一款|一个|一台|新品机会|新品定义书|新产品|新品|产品|新款|机型|新|定义|设计|开发|立项|试制|规划|方向|候选|对标|目标|客群|使用场景|场景|人群|服务谁|解决|问题|用户|需求|核心|价值|卖点|能力|规格|必备|暂缓|差异化|取舍|方案|先做|验证|单独|另开|单开|现款|承接/,
  /冰箱|电视机?|洗衣机|电热水器|冰柜|空调|彩电|油烟机|(?:只看|仅看)?(?:专业|平台)电商|成交渠道|渠道|基础市场|细分市场|市场|最新|业务周|本周数据|末周|截至|本期|当周|价位/,
  /优先|第一|能否|已有|要|该|先|还|再|做|想|应|从|和|或|与|及|把|按|在|看|为|的|了|是|给|吗|呢|上|里|中|[，,。.!?、：:；;（）()\s]/,
].map(x => x.source).join("|"), "gu");

function match({ prompt, models }) {
  const text = prompt.replace(marketName, " ").replace(/\s/gu, "");
  if (adjacent.test(text)) return 0;
  // An explicit new design plus a named model or buyer question needs
  // clarification in args. Do not fall through to a profile of that SKU.
  if ((models.length || buyer.test(text)) && !designAction.test(text)) return 0;
  return newItem.test(text) && define.test(text) ? 2 : 0;
}

function args({ prompt, category, channels = [], channel, models, dimension }) {
  const unquoted = prompt.replace(marketName, " ");
  const plain = unquoted.replace(simpleMarket, " "), simple = [...unquoted.matchAll(simpleMarket)].map(m => m[1]);
  const markets = [...prompt.matchAll(marketName)].map(m => m[1].trim()).concat(simple, plain.match(marketLabel) ?? []);
  requireInput(!models.length, "新品定义按同题证据筛对标，暂不能指定单款。要改现款请明确我品、对标款和成交渠道。");
  requireInput(!buyer.test(plain.replace(/\s/gu, "")),
    "新品定义只能提出待验证的目标客群。机型资料与周成交无法确认实际购买者或购买动机。请分开核实买家调研和新品定义。");
  requireInput(category && markets.length === 1 && markets[0] && channel && channels.length === 1,
    "请指定品类、一个基础市场和一个成交渠道。例如“专业电商，基础市场「多门冰箱」，下款冰箱做什么？”");
  const outside = plain.replace(marketLabel, " ");
  const bands = [...outside.matchAll(tier)].map(m => m[1].trim());
  const rest = outside.replace(tier, " ");
  const needs = [...rest.matchAll(needCode)].map(m => m[1]);
  const text = rest.replace(needCode, " ").normalize("NFKC");
  const periods = (text.match(week) ?? []).map(s => s.toUpperCase());
  requireInput(!/第[一二三四五六七八九十零\d]+周/u.test(text.replace(/\s+/gu, "")) &&
    periods.length <= 1 && periods.every(s => Number.isFinite(weekStart(s))) &&
    !(periods.length && /最新|本期|本周|当周/u.test(text)),
    "新品定义每次只核一个业务周。请给出含年份的完整周码（如 26W03），或明确查询最新一周。");
  const task = text.replace(audience, " ");
  requireInput(!/现有|现款|当前|现在|在售|已有|目前|已经|既有|老款|品牌/u.test(text) || task === text,
    "请把拟议新品的目标家庭和现有品牌或机型的服务对象分开核实。");
  requireInput(text.includes(channel) && !dimension && !simple.some(s => /电商|不含|或|和|以及/.test(s)) &&
    bands.length <= 1 && !bands.includes("") &&
    needs.length <= 1 && !task.replace(week, " ").replace(words, ""),
    "请按完整市场名、一个渠道和单周查询。可另给发布档名（用引号标明）或本版需求键，不能另限品牌、门店、报价或单款。");
  return { category_code: category, view: "new_product", market: markets[0], channel, weeks: 1,
    ...(periods.length && {week: periods[0]}), ...(bands.length && {band: bands[0]}), ...(needs.length && {need: needs[0]}) };
}

function verify(data, ctx) {
  const { version, ...requested } = ctx.args;
  if (!same(args(ctx), requested)) throw Error("新品定义的范围与原问不同。");
  return verifyPlan(data, ctx.args);
}

function present(data) {
  const rows = data.report.findings;
  const optional = rows.filter(row => ["先核现款","先试改款","先补证据"].includes(row.label)).slice(1);
  return { subjects: [], primary: rows.filter(row => !optional.includes(row)), optional,
    actions: ["建议先核同档在售现款和供货情况。", "建议按同任务复测现款与样机，再核成本和制造条件。"] };
}

export default { match, args, verify, present };
