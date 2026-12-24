import { requireInput } from "../study-kit.mjs";
import { monday } from "./BA-04-verify.mjs";
import { marketName, portfolio } from "./market-scope.mjs";
import { verify } from "./BA-01-verify.mjs";

// Mask the prospective signal, not the whole request. An additional
// retrospective question still needs to be resolved by the planner.
const opportunity = /潜在增长|(?:增长|增量)(?:的)?(?:机会|空间|潜力|候选)|增长快[^？?！!。；;]{0,12}份额[^？?！!。；;]{0,3}低/gu;
function match({ prompt, models }) {
  const text = prompt.replace(marketName, "").replace(opportunity, " ");
  if (models.length || portfolio.test(text) ||
      /本品|我品|风险|机会|策略|促销|定价|降价|试算|布局|消费者|需求|竞品|对手|谁吃到|谁受益|跟上|增长往哪走/u.test(text)) return 0;
  const explanation = /(?:增长|下滑|减少|下降|增量|增减|增收|下跌|掉量|少卖|涨|跌)[^？?！!。；;]{0,8}(?:靠|来自|来源|由|原因|怎么来|谁|哪款|大盘|结构)|谁.{0,5}(?:拉动|拖累|带动)|(?:哪几?款|哪些产品|哪些机型|哪个系列).{0,9}(?:拉动|拖累|贡献|对冲)|(?:量额|销量|销额|销售额).{0,8}均价.{0,6}份额|均价.{0,10}(?:结构|同款价)|品牌经营表现|品牌增长分解/u;
  return explanation.test(text) ? 2 : 0;
}

const channels = /(?:只看|仅看|在)?(?:平台电商|专业电商)(?:上|里|中)?的?/gu;
const categoryName = /冰箱|空调|彩电|电视|洗衣机|油烟机|电热水器|冰柜|REFRIGERATOR|FREEZER|WASHER|RANGE_HOOD|ELECTRIC_WATER_HEATER|\bTV\b|\bAC\b/giu;
const door = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const endWeek = /(?:20)?\d{2}W\d{2}/giu;
const length = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const count = token => /^\d+$/u.test(token) ? Number(token) : numbers.indexOf(token.replace("两", "二"));

function periods(text) {
  const dates = (text.match(endWeek) ?? []).map(x => x.toUpperCase());
  const lengths = [...text.replace(endWeek, " ").matchAll(length)];
  const weeks = lengths.length ? count(lengths[0][2]) : dates.length ? 1 : 4;
  requireInput(weeks > 0 && weeks <= 13 && lengths.length <= 2 && lengths[0]?.[1] !== "前" &&
    (lengths.length < 2 || count(lengths[1][2]) === weeks && (lengths[1][1] === "前" || dates.length === 2)) &&
    dates.length <= 2 && dates.every(d => Number.isFinite(monday(d))) &&
    (dates.length !== 2 || /对比|对|比|vs/iu.test(text.split(endWeek)[1]) &&
      monday(dates[0]) - monday(dates[1]) >= weeks * 604800000) &&
    !(dates.length === 1 && /(?:对比|相比|比起|对照|vs)(?:20)?\d{2}W/iu.test(text)),
  "请提供一至十三周的等长窗口。若指定两期，请先给本期末周，再给不重叠的前期末周。");
  return { weeks, ...(dates[0] && { week: dates[0] }), ...(dates[1] && { compare_week: dates[1] }) };
}

const ask = /^(?:请问|请帮我|麻烦|帮我|给我|想知道|想了解|看看|看一下|看下|请|查一下|分析一下|分析|主品牌|品牌|分渠道|按渠道|[，,：:])+/u;
const business = /市场|系列|需求|品类|产品|战场|品牌|增长|下降|下滑|渠道|大盘|份额|均价|销量|销售|销额|量额|增量|经营|拖累|贡献|怎么|多少|哪个|哪些|什么|本款|机型|型号|对手|组合|排名|目前|最近|当前|最新|同款|谁|为何|全体|行业/u;
const constraint = /(?:^我|^咱|^本|^该|^这|^那|^某|^自家|^自己|^所有|^其他|^各|^整体|^全部|^哪|授权|指定|单品|全网|合计|对比|相比|比较|分别|一起|合并|或者|不含|[只仅限除与或及跟]|^.{2,}和|^和.{2,}|^.{2,}的.|^的|^在|量价|利润|门店|渠道|电商|平台|店|仓|站点|分站|卖场|直营|自营|线上|线下|区域|地区|华[东南西北中]|[东南西北]区|[省市区县]|北京|上海|广州|深圳|浙江|江苏|全国|[高中低]端|价|[单双两二三四多]门|开门|款|新品|系列|全系|规格|冷藏|冷冻|容量|以上|以下|[元升]|[年月周季]|同期|本期|上期|近期|同比|环比|最近|^近\d|^M\d)/u;
const terms = new RegExp([
  /请问|看看|看下|分析一下|分析|比较|对照|对比|相比|比起|vs|截至|最新|最近|两期|分渠道|按渠道|各渠道|哪些渠道|哪个渠道|到底|这波|这轮|这次|自己份额|抢了份额|带的|扩张|收缩|销量权重/,
  /品牌|主品牌|行业|品类|渠道|系列|机型|型号|货品|产品|结构|市场|大盘|份额|占比|均价|成交价|同款价格?|同款|销量|量额|销售额|销额|收入|经营表现/,
  /主要|贡献|增长|增量|减少|增减|上涨|下跌|上升|下降|下滑|跌|涨|掉量|少卖|增收|带动|拉动|拖累|对冲|来源|来自|分解|原因|靠|变化|变了|变动|变|影响|怎么来|最大|最多|主力|撑起|带来/,
  /谁|哪几款|哪款|哪些款|哪些|哪个|哪儿|哪里|怎样|什么|怎么|为何|如何|多少|还是|或者|有没有|是不是|是否|以及|各自|分别|看看|看|比较|和|与|及|在|的|是|了|有|由|上|里|或|按|比|对|吗|呢|啥|[，,、。！？?!：:；;（）()]/,
].map(p => p.source).join("|"), "giu");

function subject(text) {
  const plain = text.replace(channels, "").replace(/截至(?=(?:20)?\d{2}W)/giu, "")
    .replace(endWeek, "").replace(length, "").replace(ask, "")
    .replace(/^((?:谁|哪款|哪几款)(?:拖累|拉动|带动)了?)(.+)$/u, "$2$1");
  const parts = plain.split(categoryName);
  requireInput(parts.length === 2, "请指定一个品类和一个事实主品牌。");
  const left = parts[0].replace(/(?:主品牌|品牌|在|[，,])+$/u, "").replace(/^(.{2,})的$/u, "$1");
  const right = parts[1].replace(/^(?:品类|市场)?(?:里面|里|中|内)?[，,：:]*/u, "");
  const after = right.replace(ask, "");
  const brand = left || after.slice(0, 2) + after.slice(2).split(/的|在|近期|最近|品牌|产品|系列|市场|销量|销售|销额|均价|量额|增长|下滑|下降|谁|哪|经营|增量|[，,]/u)[0];
  const body = left ? right : after.slice(brand.length);
  requireInput(/^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9-]{1,31}$/u.test(brand) &&
    !business.test(brand) && !constraint.test(brand) && !/^(?:和|与|及|、|或)/u.test(body),
  "请明确一个事实主品牌和一个品类，例如容声冰箱增长靠什么。");
  requireInput(body && !body.replace(terms, ""), "请保留一个品牌、品类、市场全名、成交渠道和业务周，不附加单品或额外筛选。");
  return brand;
}

function args({ prompt, category, channel, channels: requested = [], models, dimension }) {
  requireInput(category && !models.length && !dimension && requested.length <= 1,
    "请明确一个品类和品牌。两渠道分开核对，不合计。");
  const quoted = [...prompt.matchAll(marketName)].map(m => m[1].trim());
  const raw = prompt.replace(/(?:只看|仅看)(?=(?:基础市场|细分市场|市场)\s*[是为：:]?\s*[「“"]|(?:单门与两门|多门|三门|对开门)冰箱)/gu, "")
    .replace(marketName, " ").replace(/\s+/gu, "");
  const markets = [...quoted, ...(raw.match(door) ?? [])];
  requireInput(markets.length <= 1 && markets.every(Boolean) && (!channel || raw.includes(channel)) &&
    !/战场|价带|档位|门店|只看(?!专业电商|平台电商)|仅看(?!专业电商|平台电商)|合计|跨品类|全渠道|剔除|除外|排除|不要|同比|环比|上周|本周|去年|单款|不含|\bM\d/iu.test(raw),
  "品牌表现可限定一个基础市场和成交渠道，其他边界请另行确认。");
  const time = periods(raw);
  const text = raw.replace(door, (raw.match(categoryName) ?? []).length === 1 ? "冰箱" : "");
  const brand = subject(text);
  return { category_code: category, brand, view: "brand_performance", ...time,
    ...(markets.length && { market: markets[0] }), ...(channel && { channel }) };
}

function present(data, { prompt }) {
  const rows = data.report.findings;
  const order = /均价|产品结构/u.test(prompt) ? [0, 1, 2, 3, 4] : /拖累|拉动|贡献|系列|哪款/u.test(prompt) ?
    [3, 0, 1, 2, 4] : [0, 1, 3, 2, 4];
  requireInput(data.channels.length <= 2, "请指定一个成交渠道查看完整分解。");
  return { subjects: [], primary: order.flatMap(i => data.channels.map((_, j) => rows[j * 5 + i])),
    optional: rows.slice(-1), actions: ["建议先查报送覆盖与份额方向，再核主力和对冲款。",
      "建议按相同名单核成交价和销量结构，下一完整窗口复核。"] };
}

export default { match, args, verify, present };
