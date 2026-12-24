import { requireInput } from "../study-kit.mjs";
import { monday, weekMs } from "./MR-05-verify.mjs";
import { marketName, portfolio } from "./market-scope.mjs";
import { present, verify } from "./MR-01-verify.mjs";

const focus = /地位|市场位置|排(?:名|位|第几|在第几)|名次|位次|强势|强弱|优势市场|薄弱市场|(?:哪(?:些|个)|各)(?:细分|基础)?(?:市场|渠道).{0,5}(?:强|弱|优势)|主力市场|主阵地|主要市场/u;
const adjacent = /增长空间|可争取|提升空间|增长靠|机会|风险|品牌认知|消费者|核心价值|产品价值|覆盖人群|系列|产品结构|经营表现|贡献来源|促销|策略|布局|定价|集中度|最集中|分散|竞争格局|竞争压力|战场更有优势|短板|产品优势|需求|顾客|客户|重点面向|核心卖点|能力|目标份额|参考份额/u;
const categoryName = /冰箱|洗衣机|空调|电视|彩电|油烟机|电热水器|冰柜|REFRIGERATOR/gu;
const marketOf = /(?:单门与两门|三门|多门|对开门)冰箱/gu;
const fieldLabel = /(?:价值)?战场[为是：:]?[「“"]([^」”"]+)[」”"]/gu;
const bandLabel = /(?:价格带|价带|价档)[为是：:]?[「“"]([^」”"]+)[」”"]/gu;
const fieldCode = /(?:价值)?(?:战场)?(M\d+(?:-\d+)?)/giu;
const week = /(?:20)?\d{2}W\d{2}/giu;
const length = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const periodChange = /变了|变动|变化|上升|下降|升了|降了|落后了|提高了|进步|退步|前移|后退|对比前|上期|上一期|前一期|两期/u;
const channelName = /(?:只看|在)?(?:专业|平台)电商(?:上(?=的|[，,])|里面|里|中(?!档|端|部|科))?的?/gu;
const request = /^(?:专家分析|请问|麻烦|帮我|我?想(?:知道|了解|看一下|看看|看)|给我|请|看看|看下|看一下|看|查一下|查下|分析一下|分析|换成|主品牌|品牌|[，,:：])+/u;

// Check the whole candidate left after consuming supported channels, weeks and
// catalog labels. Removing a modifier here would broaden the requested scope.
const restrictedBrand = new RegExp([
  /^(?:我|咱|本牌|本品|本厂|本公司|自家|自有|自己|人家|该|某|这|那|它|一个|一家|哪个|谁|所有|全部|全体|整体|不同|整个|主要|到底|目前|现在|当前|最近|最新|竞品|竞争|对手|非|另)|同门|单品|[单几一二三四五六七八九十百千万零两\d]+[款台种个]|公司|品牌|各|哪|多少|什么/,
  /[与及跟或]|^.{2,}和|^和.{2,}|^的|^在|^.{2,}的.|对比|比较|还有|分别|指定|限定|特定|部分|局部|授权|全量|其它|其他|其余|只|仅|不|别看|没有|除|去掉|以外|之外/,
  /未(?:归属|归类|分类|分配|识别|入场)|未知|待定|冲突|缺少|归属|市场|系列|战场|大盘|品类|需求|销量|销额|销售|规模|按|市占率|占比|份额|排名|榜单|地位|位置|新品|[新旧]款|样机|产品|机型|增长|重要|家电/,
  /[年月周]|季度|礼拜|本期|前期|上期|期间|当期|同期|截至|昨日|昨天|今天|近日|[一二三四五六七八九十百零两\d]+[天日]|同比|环比/,
  /渠道|电商|平台|全网|网上|线上|线下|京东|天猫|抖音|淘宝|苏宁|拼多多|店|专柜|卖场|自营|经销|仓库|旗舰|直营/,
  /[单双两二三四多]门|十字|对开|开门|法式|日式|嵌入|冷藏|立式|超薄|容量|进口|国产|外资|[高中低][端档]|入门款|同档|价|以上|以下|高于|低于|[一二三四五六七八九十两]千|[一二三四五六七八九十百千万零两\d]+[元升Ll]/,
  /全[国省市]|地区|区域|大区|本地|北上广|京津冀|江浙沪|华[东南西北中]|[东西][南北]|[东南西北][区部方]|中部|[省市区县]内|(?:省|市|自治区).+|北京|上海|天津|重庆|河北|山西|内蒙古|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆|香港|澳门|台湾|广州|深圳|杭州|南京|成都|武汉|苏州/,
].map(r => r.source).join("|"), "u");

export function literalBrand(text) {
  return /^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9-]{1,31}$/u.test(text) && !restrictedBrand.test(text);
}

const split = /在|的|主要|市场|品牌|哪个|哪些|表现|主力|排名|名次|位次|有哪|市占率|排第|销售额|销额|销量|份额|占比|相对|优势|薄弱|地位|强势|目前|现在|最近|分渠道|不同渠道|各渠道|[，,：:]/u;
function subject(text) {
  const parts = text.replace(channelName, "").replace(/截至(?=(?:20)?\d{2}W\d{2})/giu, "").replace(week, "").replace(length, "")
    .replace(/\s/gu, "").replace(request, "").split(categoryName);
  if (parts.length !== 2) return {};
  const before = parts[0].replace(/(?:在|这个品牌|主品牌|品牌|[，,])+$/u, "").replace(/^(.{2,})的$/u, "$1");
  const after = parts[1].replace(/^(?:品类|市场)?(?:里面|里|中(?!档|端|部|科)|内(?!蒙古))?的?[，,：:]*/u, "").replace(request, "");
  const brand = before || after.slice(0, 2) + after.slice(2).split(split)[0];
  return { brand, body: before ? parts[1] : after.slice(brand.length) };
}

function match({ prompt, models }) {
  const text = prompt.replace(marketName, "").replace(fieldLabel, "").replace(bandLabel, "");
  if (models.length || adjacent.test(text) || portfolio.test(text) ||
    /各品牌|所有品牌|哪些品牌|品牌构成|谁领先|机型排名|品牌排行/u.test(text)) return 0;
  if (focus.test(text) || /(?:市场|渠道)里?有(?:没有)?优势/u.test(text)) return 2;
  if (!/份额|占比/u.test(text) || /按(?:品牌|机型|价格带|价带)|市场规模|销售规模|各细分市场|战场M\d+/u.test(text)) return 0;
  const { brand } = subject(text.replace(marketOf, ""));
  if (brand && literalBrand(brand)) return 2;
  // A role alone is not a registered name. Ask for the subject when no
  // more specific study claims this market share question.
  return /市场(?:份额|占比)/u.test(text) && /^(?:我|咱|本品牌|竞争对手|竞争品牌)/u.test(brand ?? "") ? 1 : 0;
}

export function timing(text) {
  const lengths = [...text.matchAll(length)];
  const end = (text.match(week) ?? []).map(s => s.toUpperCase());
  const n = token => /^\d+$/u.test(token) ? Number(token) : numbers.indexOf(token.replace("两", "二"));
  const weeks = lengths.length ? n(lengths[0][2]) : 1;
  requireInput(!/上期|上一期|前一期/u.test(text) || /本期|两期|对比|相比|比上|较上|变化|变动|变了|升|降/u.test(text),
    "如只看前期，请指定业务周。比较两期请明确本期和对照期。");
  requireInput(weeks >= 1 && weeks <= 13 && lengths[0]?.[1] !== "前" && lengths.length <= 2 &&
    (lengths.length < 2 || (weeks === n(lengths[1][2]) && (lengths[1][1] === "前" || end.length === 2))) &&
    end.every(x => Number.isFinite(monday(x))) && (end.length < 2 || (end.length === 2 &&
      /对比|相比|对|比|VS/iu.test(text.split(week)[1]) && monday(end[0]) - monday(end[1]) >= weeks * weekMs)),
    "请指定一至十三个完整业务周。两期比较请先写本期末周，再写等长且不重叠的前期。");
  const compare = end.length === 2 || lengths.length === 2 || periodChange.test(text);
  return { weeks, ...(end[0] && { week: end[0] }), ...(end[1] && { compare_week: end[1] }),
    ...(compare && { brand_comparison: true }) };
}

const terms = new RegExp([
  /请问|看看|看下|看一下|查一下|主要|目前|当前|现在|到底|最新|完整周|最近|本期|上期|上一期|前一期|两期|截至|末周|截止到|对比|相比|比较|较上期|较上一期|比|对|VS/,
  /主品牌|品牌|分渠道|按渠道|各渠道|不同渠道|哪个渠道|哪些渠道|行业|品类|各基础市场|各细分市场|各个?市场|基础市场|细分市场|市场|主力|主阵地|大盘|强势|弱势|有优势|优势|薄弱|相对|比较强|强弱|偏弱|偏强|强|弱|地位|位置|份额|市占率|占比|排在第几|排第几|第几|排名|排位|名次|位次|靠前|靠后|较高|较低|最高|最低|销量|销售额|销额|量额|规模/,
  /变了(?:没有)?|变动|变化|上升|下降|升了|降了|落后了|提高了|进步|退步|前移|后退|怎么样|怎样|如何|有没有|是否|还是|分别|哪些|哪几块|哪个|哪里|多少|什么|水平|各多少|怎么|哪|中|里|上|在|有|的|和|与|及|是|按|看|更|最|了|第|名|吗|呢|[，,。！？?!、:：；;（）()]/,
].map(x => x.source).join("|"), "giu");

function args({ prompt, category, models, channels = [], channel, dimension }) {
  requireInput(category && !models.length && !dimension && channels.length <= 1,
    "请指定一个主品牌和品类，按单一渠道或分渠道查看。");
  const names = regex => [...prompt.matchAll(regex)].map(m => m[1].trim());
  const quoted = names(marketName);
  const plain = prompt.replace(marketName, "").replace(fieldLabel, "").replace(bandLabel, "");
  const doors = plain.match(marketOf) ?? [];
  requireInput(!/市场\s*[Mm]\d/u.test(plain), "基础市场请给全名，战场请标明战场编码。");
  const markets = [...quoted, ...doors];
  const fields = [...names(fieldLabel), ...[...plain.matchAll(fieldCode)].map(m => m[1].toUpperCase())];
  const bands = names(bandLabel);
  requireInput(markets.length <= 1 && fields.length + bands.length <= 1 && (!bands.length || markets.length) &&
    [...markets, ...fields, ...bands].every(Boolean), "请指定一个基础市场。战场请给一个编码或全名，价带请同时给市场及已发布价带全名。");
  const dimensions = [...plain.matchAll(/(?:各个?|不同|按|分)(价格带|价带|价档|价值战场|战场)(?:(?:和|、|及)渠道)?|(?:各渠道|不同渠道)(?:和|、|及)(价格带|价带|价档|价值战场|战场)/gu)];
  requireInput(dimensions.length <= 1 && (!dimensions.length || (!fields.length && !bands.length)),
    "请分别核对各价带或各战场，点名时只给一个登记全名。");
  const group = dimensions[0];
  const breakdown = group && ((group[1] ?? group[2]).endsWith("战场") ? "field" : "price_band");
  const bodyText = group ? plain.replace(group[0], "") : plain;
  const text = bodyText.replace(marketOf, (plain.match(categoryName) ?? []).length === 1 ? "冰箱" : "")
    .replace(fieldCode, "").replace(/\s+/gu, "");
  const { brand, body } = subject(text);
  requireInput(brand && literalBrand(brand) && !/^(?:和|与|跟|及|或|、)/u.test(body),
    "请明确一个登记主品牌和品类，例如“容声冰箱主要在哪些市场有地位”。");
  requireInput(!/渠道的?(?:销量|销额|销售额)?(?:占比|份额)|(?:中|里面|里|内)的?(?:专业|平台)电商|全渠道|按店|门店|不含|排除|额外|不要|同比|上周|本周|本月|季度|日均/u.test(text) &&
    !body.replace(terms, ""), "请核对单一品牌、渠道、时间和已发布市场名。不能把渠道占整体的比例当作品牌份额。");
  return { view: "size", category_code: category, brand, brand_landscape: true, ...timing(text),
    ...(channel && { channel }), ...(markets.length && { market: markets[0] }),
    ...(breakdown && { brand_breakdown: breakdown }),
    ...(fields.length && { brand_field: fields[0] }), ...(bands.length && { brand_band: bands[0] }) };
}

export default { match, args, present, verify };
