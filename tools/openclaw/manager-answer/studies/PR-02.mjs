import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { verify } from "./PR-02-verify.mjs";

const adjacent = /市场地位|优势市场|薄弱市场|哪些市场|哪个市场|市场位置|份额|排名|销量|销售额|销额|增长|空间有多大|价值战场|战场|竞争压力|竞争格局|购买|顾客|消费者|服务谁|主打.*价值|价值画像|价值主张|产品定义|价值地图|产品布局|定位重复|迭代|上新|补位|价格体系|促销|降价|涨价|策略|宣传|文案|脚本|卖点调整|竞品名单/u;
const capability = /(?:产品|品牌|哪些|哪项|什么|什么样的|哪种|哪个|安装|同档|哪几项)能力|能力(?:更|相|强|弱|突出|领先|比较|对比|优势|短板)|优势|弱项|劣势|优劣|短板|强项|落后|突出|强在|弱在|谁强|更强|领先|更好|占优|达标|超限|旗舰|同档.+(?:比较|对比)|(?:机身|整机)[的宽深厚]|抽屉|配置覆盖/u;
const attribute = /制冷方式|温控方式|制冰配置|嵌入类型|冷藏容量|能效等级|耗电量/u;
const pair = /和|与|跟|相比|比起|对比|比较|[vV][sS]|同档|同类|比.+强|哪家/u;
function portfolioQuestion(text) {
  // CR-04 compares authorized roles across positions. “同价位” alone is
  // also a valid reference for a named brand and must stay distinguishable.
  if (/产品组合|价值组合|缺(?:少|乏)有力产品|竞争优势与薄弱点/u.test(text)) return true;
  const positions = text.replace(/同(?:一个|一)?(?:价位|价格带|价带)/gu, "");
  if (/我们|我方|我品|本品|自家/u.test(text) && /同档|同价|价带|价格带|价位|价格段|价段|价值/u.test(text)) return true;
  return /对手|竞品|竞争优势|竞争劣势/u.test(text) && /价值|价位|价带|价格带|价格段|价段/u.test(positions);
}
function match({prompt, models}) {
  const text = prompt.replace(marketName, " ");
  if (models.length || adjacent.test(text) || portfolioQuestion(text) || /这款|这台|该款|单款产品|这两款/u.test(text)) return 0;
  if (!capability.test(text) && !(attribute.test(text) && pair.test(text)) &&
    !/哪家强|哪家好|谁更厉害|哪个品牌强|长处和不足|优缺点/.test(text)) return 0;
  if (!/冰箱|品牌|跨系列|多个系列|旗舰|两家|同类产品/u.test(text) && !pair.test(text)) return 0;
  return 2;
}

const unavailable = "请给出一个或两个完整主品牌登记名。这里只核对授权冰箱，不能另限系列、机型、市场、地区或指定价带。";
const unsupported = /(?:除去|除了|不含|不包括|剔除|排除|仅看|只看|仅限|限定|只算|只比较|光看|指定|在售|在卖|线上|线下|市场|价位段|价带为|渠道合计|全部渠道|各渠道|所有渠道|全渠道|自营|京东|天猫|抖音|零售|商场|专卖店|官方店|门店|旗舰店|系列为|型号|[上下新]市|老款|高端|低端|[单双多三四二十]门|对开门|十字门|法式|以上|至少|不低于|低于|大于|小于|[<>≥]|[一二三四五六七八九十\d]+[千万元]|本周|上期|去年|今年|上月|本月|上季度|季度|近期|最近|过去|去年|近.+周|截至|区域|地区|华[东南西北中]|[东西][南北]|北京|上海|广东|广州|全国|直营|省内|区域|系列「|系列“)/u;
const modifier = /^(?:这|那|本品|本款|我|自家|咱|该|单品|部分|所有|各|哪个|哪些|全部|目前|当前|两家|两个|其他|同档|同类|对手|竞品|不同|品牌|产品|品类|同价|谁|比较|系列|主品牌|什么|全线|旗舰)|的.|(?:品牌|系列|条件|渠道|电商|产品|冰箱|能力|机型|对手|哪家|限定|例外|同类|同档|缺点|优势|短板|对比|相比|相比之下|内部|专柜|网店|产地|主力|机身|以上|应该|如果|所有|我们|能否|分别|有没有|只|仅|跟|和|比|与|及|、|或|还是|年|月|周)/u;
const names = /^([「“"][^」”"]{1,40}[」”"]|[\p{Script=Han}a-zA-Z]{2,24}?)(?=$|[，,。？！?!:：、]|的?(?:冰箱|品牌|产品|同档|全系|全线|各系列|跨系列|哪|有哪|能力|有没有|有何|有什么|优劣|优缺点|强项|短板|优势|系列|表现|相对|更|谁|怎么|机身|整机|配置|在|是不是|是否|分别|相比|比较|对比|比起来|比|和|与|跟|及|VS|vs|旗舰|制冷方式|开门))/u;
// Consume a whole request verb before its shorter forms. Apply the same
// grammar to both operands so “查询海尔” never becomes a brand “询海尔”.
const prefix = /^(?:专家分析|帮我|帮忙|请问|请你|麻烦|我?想知道|想了解|我想|给我|请|[先再](?=看|查|核|检|确|比|对|分)|(?:看看|看一看|看|查查|查询|查阅|查看|查一查|查|询问|核查|核实|检查|确认|核对|对照|比较|对比|分析|了解|列出|说说|讲讲|比一比|问)(?:一下|下)?|对一下|把|将|冰箱|主?品牌[是为:]?|[，,、:])+/u;
const excluded = /不(?:看|选|查|核|要|比|对比|比较|考虑|算|用|带|含|问|包括|包含|计|限|是|做|管|取|指定)|别(?:看|选|查|算|比|用|考虑)|(?:剔|排|去|删)除|去掉|删掉|忽略|以外|之外|除外|除去|除了|除开|不在|仅限|只选|只考虑|只查|只取|仅查|仅比较|仅看/u;
// These change the requested population. Reject the span rather than
// removing the restriction to find a known brand inside it.
const invalidName = new RegExp([
  /^(?:非|不|别|除|去掉|先|再|核|检|查|询|看|确认|取|需|想|选|无|仅|只|排|如果|最近|上周|昨天|今天|上个|样例|某|全|整机|帮|请|麻烦|对手|目标|同门|同款|本公司|其他)/,
  /国产|进口|原装|合资|外资|国内|国外|海外|本土|本地|外地|内销|外销|出口|国货|自主品牌|贴牌|代工|生产地|产地|[日德韩美欧]系|中国|日本|韩国|德国|美国|欧洲/,
  /头部|腰部|尾部|长尾|龙头|领先|中小|一线|二线|三线|前[一二三四五六七八九十两几]+|[高中低]价|[高中低]档|[高中低]端|平价|大众款|入门|高配|低配|顶配|主销|畅销|热卖|热销|热门|畅卖|活跃|新款|新品|上架|下架|现货|库存|全系|授权/,
  /[一二三四五六七八九十两几单双多每各]款|样机|机型|单款|柜位|门店|店铺|网店|专柜|专营|经销|直营|零售|渠道|代理|商城|平台|网络|地区|区域|[省市区县]内|苏宁|淘宝|拼多多|天猫|京东|以外|之外|除外|为主|外$|限定|排除|样本|自营/,
].map(r => r.source).join("|"), "u");
const join = /^(?:和|跟|与|对比|相比于|(?:相比|比较)(?![，,。?!]|之下|一下|起来)|比起(?!来)|比(?!较|起来)|及|、|vs)/iu;
const qualifier = /^(?:同档|同价位|同类|同行|其他产品|同一档|所有|全体|哪些|优劣|优势|短板|机身|整机|少数|旗舰|能力|有什么|谁|全系|在哪|有何)/u;

function subjects(text) {
  function take(s) {
    s = s.replace(prefix, "");
    const hit = s.match(names);
    requireInput(hit, unavailable);
    const raw = hit[1], brand = raw.replace(/^[「“"]|[」”"]$/gu, "");
    requireInput(!modifier.test(brand) && !unsupported.test(brand) && !invalidName.test(brand), unavailable);
    const tail = s.slice(raw.length).replace(/^的?(?:品牌)?(?:冰箱)?(?:品牌)?/u, "");
    return [brand, tail];
  }
  const [brand, tail] = take(text);
  const after = tail.replace(/^[,，]?/u, "");
  const link = after.match(join);
  if (!link || qualifier.test(after.slice(link[0].length))) return {brand, rest: tail};
  const [compare_brand, rest] = take(after.slice(link[0].length));
  requireInput(brand.toLowerCase() !== compare_brand.toLowerCase(), "请给出两个不同的主品牌。");
  return {brand, compare_brand, rest};
}

const wording = new RegExp([
  /同(?:一个|一)?(?:档位|价格带|价带|价位|档|类)|同类型|类似|其他|全体|同行|同类产品|产品|品牌|冰箱|两家|两者|哪家|哪个|比较|相比|比一比|对比|比起来|对照|差距|差异|差别|放一起|各自|分别|表现|更好|好在哪里/,
  /跨系列|多个系列|各系列|不同系列|系列|普遍|稳定|只是|只集中|集中|少数|个别|旗舰款|旗舰|支撑|撑起|看到|特例|全系|全线|能力|配置|登记|优势|短板|优劣势?|优缺点|劣势|强项|弱项|弱点|长处|强弱|不足|强在|弱在|突出|占优|领先|落后|相当|更强|谁强|哪边|厉害|薄弱|强|弱|好|差|反例|可比|证据|达标率|覆盖率|覆盖|更高|更广|对手|参考款|参考组/,
  /核对|看一下|看|算不算|符合条件|符合要求|符合|满足|达标|超限|不符|限制|比较条件|条件|安装|上限|多少|要求|能不能|行不行|能过|通过|哪几项|哪些|哪项|哪种|哪款|有何|什么|是不是|是|有|能否|有没有|是否|谁|哪里|地方|方面|怎么|怎么样|怎样|如何|哪|几|款|多|更|较|最|主要|相对|都|还|在|只|已经|也|里|上|下|从|的|中|与|和|跟|及|并|而|比|把|时|要|能|了|吗|呢|吧|看|[,.!?、。:;()]/,
].map(r => r.source).join("|"), "gu");
const configurations = {制冷方式:"refrigeration", 温控方式:"tem_control", 嵌入类型:"refrigerator_type",
  制冰配置:"ice_maker", 能效等级:"energy_level", 耗电量:"power_consumption", 冷藏容量:"refrigerating_capacity"};

function args({category, models, prompt, channels = [], channel, dates = [], dimension}) {
  requireInput(!models.length && category === "REFRIGERATOR", "请指定冰箱品类和完整授权主品牌，按统一条件核查。");
  requireInput(channel && channels.length === 1, "请指定一个成交渠道，例如专业电商或平台电商。核对机身宽、深请给上限和单位，另可核开门 90° 取整只抽屉。");
  const text = prompt.normalize("NFKC").replace(/\s+/gu, "");
  requireInput(!dates.length && !unsupported.test(text) && !excluded.test(text.replaceAll("是不是", "")) &&
    !/(?:只|仅)(?:有|要|算|比|考虑|对比|查|限)?(?:少数)?(?:某|个别|系列)|某系列(?:对比|相比|和|与|跟|之间)/u.test(text), unavailable);
  // Concentration is a question about the full cohort. A request limited to
  // flagship models would require a separate, confirmed roster.
  const outside = text.replace(/(?:集中(?:在|于)?(?:少数|个别|几款)?旗舰款?|(?:少数|个别|几款)?旗舰款?(?:支撑|撑起)|只有少数旗舰款?才有|全系领先还是少数旗舰款?占优)/gu, "");
  requireInput(!/旗舰|哪(?:一个|个|些|种|几款)系列|系列(?:之间|互比|对比|相比|比一比)|(?:只|仅)(?:有|是)?(?:少数|个别|几)款/u.test(outside),
    "没有确认的旗舰名单，不能筛出旗舰或指定系列比较。可核全品牌各系列的领先样例和反例。");
  requireInput(!/能耗|节能|静音|保鲜|噪声|噪音|温差|实测|除菌|杀菌|冷冻力|净味|体验/u.test(text),
    "这些性能表现需要同标准检测证据，不能用配置或安装条件替代。");
  const {brand, compare_brand, rest} = subjects(text.replace(/在?(?:专业电商|平台电商)(?:渠道)?/gu, ",")
    .replace(/^,的/u, ","));
  requireInput(compare_brand || !/两家|两者|另一家|两品牌|对手|谁强|谁更|哪家|哪个品牌|谁的|相比于|跟谁/u.test(text),
    "请给出要比较的两个主品牌，或说明与同档全体其他款对照。");
  const conditions = [];
  let topic = rest.replace(/只有少数旗舰款?才有/u, "只集中在少数旗舰款");
  if (dimension) {
    const {object, axis, value, unit, limit} = dimension;
    requireInput(["机身","整机"].includes(object) && !/柜位|柜体|橱柜|开口|预留|空间|门体|面板|把手/u.test(text) &&
      /^(?:不超过|最多|不能超过|上限为?|最大为?|限制在|不得超过|≤|以内|以下)$/u.test(limit) &&
      /^\d{1,13}(?:\.\d{1,3})?$/u.test(value) && Number(value)>0, "请明确机身宽度或深度的正上限，柜位尺寸需另查安装预留。");
    topic = topic.replace(/(?:机身|整机)的?[宽深厚]度?(?:不超过|最多|不能超过|上限为?|最大为?|限制在|不得超过|≤)?\d+(?:\.\d+)?(?:厘米|毫米|cm|mm)(?:以内|以下)?/iu, "");
    conditions.push({metric:axis === "宽" ? "body_width" : "body_depth", maximum:value.replace(/^0+(?=\d)/u, ""),
      unit:({厘米:"cm",毫米:"mm"})[unit] ?? unit.toLowerCase()});
  }
  requireInput(!/宽|深|厚|柜位|柜体|橱柜|开口|预留|机身高|整机高|高度/u.test(topic),
    "机身条件请明确一个含边界的宽度或深度上限及单位。");
  if (/开门|抽屉|\d(?:度|°)/u.test(topic)) {
    requireInput(/90(?:度|°)/u.test(topic) && /抽屉/u.test(topic) && /取|拿|抽出|拉出/u.test(topic),
      "请确认核对的是开门 90° 完整取出抽屉。");
    topic = topic.replace(/90(?:度|°)/u, "").replace(/开门|完整|整只|整个|抽屉|拿出|取出?|抽出|拉出/gu, "");
    conditions.push({metric:"drawer_removal_90"});
  }
  const config = topic.match(attribute)?.[0];
  if (config) topic = topic.replace(config, "");
  requireInput(!topic.replace(wording, ""), unavailable);
  return {category_code:category, brand, ...(compare_brand && {compare_brand}), view:"capabilities",
    capability_insights:true, channel, ...(conditions.length && {conditions}),
    ...(config && {configuration:configurations[config]})};
}

function present(data, ctx) {
  const rows = data.report.findings;
  const config = ctx.args.configuration;
  const primary = rows.filter(x => x.label !== "本页机型" && x.label !== "配置登记");
  const other = rows.filter(x => !primary.includes(x));
  if (config) primary.splice(1, 0, other.shift());
  return {subjects:[], primary, optional:other,
    actions:[data.report.focus, "建议核对同一条件的反向样例和缺证款，再决定表述范围。"]};
}

export default {match, args, verify, present};
