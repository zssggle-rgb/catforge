import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { weekStart } from "./PR-03-verify.mjs";
import { verify } from "./CR-02-verify.mjs";

const staticOrOther = /市场地位|竞争格局|集中度|排名|份额|增长机会|市场空间|经营表现|贡献|我方|我品|本品|我们|咱们|应该|建议|怎么定|如何定|定价建议|试价|跟价|促销方案|竞品名单|威胁|冲击|影响|压力|这款|该款|这台|单品|单款|哪个型号|消费者|人群|品牌认知|价格体系|脚本/u;
const movement = /策略|战略|重心|经营重点|主推方向|上新|新品|新款|改款|换代|推高价款|调价|提价|涨价|降价|调整卖点|卖点调整|换卖点/u;
const change = /近期|最近|过去|近来|变化|改变|变动|变了|变没|转移|转向|调整|一直|持续|连续|动作|趋势|转了|有没有|是否|开始|变吗|有变|周|W\d\d/iu;
const categoryWord = /电热水器|油烟机|洗衣机|冰箱|冰柜|空调|彩电|电视机?/gu;
const doors = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const week = /(?:20)?\d\dW\d\d/giu;
const conjunctions = /还是|以及|或者|[和与及或跟、]/gu;
const channelList = /^(?:(?:平台|专业)电商)+$/u;
const latestFinding = new RegExp("最新(?=" + movement.source +
  "|变化|改变|变动|趋势|动作|产品|价格|均价|报价|卖点|文案|情况|布局|销售|经营|成交)", "gu");
const duration = /(?:每个?窗口?|每期|每段|最近|过去|近)([零一二两三四五六七八九十\d]+)周内?/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const request = /^(?:专家分析|请问|麻烦|请你|请|帮我|给我|想了解|我想知道|分析一下|分析|看看|看一下|查一下|查下|看下|说说|主品牌|品牌|竞争品牌|竞争对手|对手|竞品|近期|最近|近来|[，,、：:\s])+/u;
const unsupported = /排除|除了|除外|不要|不含|只看|只查|仅看|限定|只限|全系|部分|指定|以上|以下|所有渠道|跨渠道|合计|促销|假期|活动|双十一|双十二|618|国庆|春节|本周|上周|去年|同比|环比|上个月|季度/u;
const banned = new RegExp([
  /^(?:某|该|那|这|它|一个|一家|一线|二线|谁|对方|现在|目前|主要|所有|国内|全部|其他|哪个|哪些|本|自家|你|他|我|行业|厂家|新款|主力|上新|调价|上架|销售|渠道|地区|情况|帮|查|看|有无|有没)/,
  /还是|或者|以及|的.|与|和|跟|或|及|对比|相比|比较|市场|产品|型号|竞品|对手|竞争|品牌|经营|策略|变动|变化|大盘|整体|厂商|旗下|上架|已售|在售|上市|热销|新品|销量|销售/,
  /剔除|除去|包含|只|仅|限|[一二三四五六七八九十两几\d]+(?:台|个)|款|系列|[一单双两二三四多]门|十字门|开门|嵌入|法式|超薄|容量|冷藏|升|[高中低]端|档|价|国补|补贴|国产|进口|外资/,
  /促销|大促|活动|旗舰|线上|线下|全网|平台|专业|电商|京东|天猫|淘宝|抖音|渠道|苏宁|拼多多|店|卖场|自营|直营|经销|专柜|仓库/,
  /地区|省|市|全国|区域|大区|本地|华[东南西北中]|[东西][南北]|[东南西北][区部方]|北京|上海|天津|重庆|河北|山西|内蒙|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆|香港|澳门|台湾|广州|深圳|杭州|南京|成都|武汉|苏州/,
  /时间|近期|过去|近来|最近|当期|上期|上一期|前期|同期|[年月周日季]|截止|截至|[一二三四五六七八九十两几\d]+天/,
].map(r => r.source).join("|"), "u");

function match({ prompt, models }) {
  const text = prompt.replace(marketName, " ");
  if (models.length || staticOrOther.test(text)) return 0;
  if (/竞争品牌策略与变化|对手持续在哪些方向/u.test(text)) return 2;
  if (!change.test(text)) return 0;
  return movement.test(text) || /产品结构|产品布局|文案|卖点|报价|均价|销售重心/u.test(text) &&
    /变动|变了|趋势|转移|调整|变化|转向|换了/u.test(text) ? 2 : 0;
}

const terms = new RegExp([
  /最近|近期|过去|近来|一直|持续|连续|三期|三段|三个窗口|分渠道|各渠道|按渠道|渠道|目前|现在|品牌|竞争|对手|竞品|市场|主推方向|主推|方向|产品组合|产品线|产品|结构|布局|销售|成交|销量|价格|均价|报价|经营|重点|重心|变化|变动|改变|策略|战略|移到|转移|转向|转了|上新|改款|换代|调价|降价|提价|涨价|推高价款|调整|卖点|文案|动作|趋势|上市|登记|渠道|最新|业务周/,
  /想知道|相比|以前|有何|没有|是否|还是|是不是|哪些|哪几|哪里|哪个|怎么样|怎样|如何|怎么|什么|是不是|真的|到底|情况|发生|开始|明显|反映|有没有|以下|过|吗|呢|了|变|没|有|的|是|做|把|在|上|下|和|与|跟|及|或|都|又|还|换|新|对|看|[，,。？?！!、：:；;（）()\s]/,
].map(x => x.source).join("|"), "gu");

function subject(text) {
  const outside = text.replace(doors, " ");
  const scope = outside.includes("冰箱") ? outside : text.replace(doors, "冰箱");
  const plain = scope.replace(week, " ").replace(duration, " ").replace(/截至(?=\s)|截止到(?=\s)/gu, " ")
    .replace(/在?(?:专业|平台)电商的?/gu, " ").trim().replace(request, "");
  const parts = plain.split(categoryWord);
  if (parts.length !== 2) return {};
  const before = parts[0].trim().replace(/[，,:：]$/u, "").trim().replace(/^(.{2,})的$/u, "$1");
  const tail = parts[1].trim().replace(request, "");
  if (before) return { brand: before, rest: tail };
  const brand = tail.match(/^([\p{L}][\p{L}\p{N}·-]{1,31}?)(?=的|在|最近|近期|近来|产品|价格|策略|经营|有没|是否|一直|持续|上新|改款|调价|[，,：:\s])/u)?.[1];
  return { brand, rest: tail.slice(brand?.length ?? 0) };
}

function args({ prompt, category, models, channel, channels = [], dimension }) {
  const text = prompt.replace(marketName, " ");
  // A request for instructions can match this study alone. Do not rely on a
  // competing SKU action matcher to distinguish it from a retrospective.
  const intent = text.replace(/\s+/gu, "").replace(
    /(?:变化|变动|趋势|情况|动作)如何(?=$|[，,。！？?!])|(?:怎么|如何)(?:变化|变动|变了)/gu, " ");
  requireInput(!/如何|怎么|要不要|该不该|试算|试价|打算|准备|建议|如果|假如|计划|下一步|下周|未来/u.test(intent),
    "请明确是查该品牌已经发生的变化，还是询问下一步怎样调整。");
  // A new registration or the removal of a leader is an observation, not a roster filter.
  const scope = text.replace(/(?:有没有|有无|是否有)(?:推[出过]?|上[市过]?)?(?:新品|新款)(?:上市|登记)?(?:吗|呢)?[。！？?!\s]*$/u, "上新");
  requireInput(!/主力款|主销款|新品|新款/u.test(scope.replace(/\s+/gu, "")),
    "当前按完整品牌或指定基础市场核查，不能只查新品、新款、主销款或主力款。请明确是否查看整个范围。");
  const markets = [...prompt.matchAll(marketName)].map(m => m[1].trim()).concat(text.match(doors) ?? []);
  // A quoted list of channels is not a registered market, even if a channel
  // is repeated outside the quotes. Never normalize the name sent to MCP.
  requireInput(!markets.some(name => channelList.test(name.replace(/[\p{P}\p{S}\s]/gu, "").replace(conjunctions, ""))),
    "请核对完整的登记市场名称，渠道请在市场名之外单独指定。");
  requireInput(category && !dimension && !models.length && !unsupported.test(text.normalize("NFKC")) &&
    markets.length <= 1 && !markets.includes("") && channels.length <= 1 && (!channel || text.includes(channel)),
  "请给出一个品类和登记品牌，可加一个基础市场和一个成交渠道。暂不按单品、活动、排除条件或合计渠道推断策略。");
  const dates = text.match(week) ?? [], spans = [...text.matchAll(duration)];
  // "截至26W49的最新变化" describes the findings, not a second end week.
  const periods = text.replace(/[\s的,，]/gu, "").replace(week, "指定周").replace(conjunctions, "和");
  requireInput(!dates.length || (!periods.includes("指定周和最新") && !periods.replace(latestFinding, "").includes("最新")),
    "请确认按指定周还是按最新业务周核对竞争品牌的变化。");
  const n = spans[0]?.[1].replace("两", "二");
  const weeks = n ? Number(n) || numbers.indexOf(n) : 4;
  requireInput(dates.length <= 1 && spans.length <= 1 && weeks >= 1 && weeks <= 13 &&
    (!dates.length || Number.isFinite(weekStart(dates[0]))), "请明确一个观察末周，每期一至十三周。");
  const { brand, rest } = subject(scope);
  requireInput(brand && /^[\p{L}][\p{L}\p{N}·-]{1,31}$/u.test(brand) && !banned.test(brand) &&
    rest && !rest.replace(terms, "") && !/^(?:和|跟|与|或|、|以及)/u.test(rest),
  "请明确一个竞争品牌的登记全名，例如“美菱冰箱近期的产品和价格策略变了吗”。不能将样本子集当成全品牌。");
  return { category_code: category, view: "competitor_strategy", brand, weeks, ...(channel && { channel }),
    ...(markets.length && { market: markets[0] }), ...(dates.length && { week: dates[0].toUpperCase() }) };
}

function present(data) {
  const rows = data.report.findings;
  if (!data.strategy_checks) return { subjects: [], primary: rows.slice(0, 5) };
  const size = data.channels.length + 1;
  return { subjects: [], primary: rows.slice(0, size), optional: rows.slice(size) };
}

export default { match, args, verify, present };
