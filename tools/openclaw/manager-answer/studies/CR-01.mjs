import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { weekStart } from "./PR-03-verify.mjs";
import { verify } from "./CR-01-verify.mjs";

const categoryWord = /电热水器|油烟机|洗衣机|冰箱|冰柜|空调|彩电|电视机?/gu;
const adjacent = /单品|这款|这台|我方|我们|我品|本品|自家|哪家|哪个品牌|各品牌|谁在|谁最|谁领|份额|排名|地位|变化|变动|上新|新品|趋势|调价|策略|战略|增长|空间有多大|机会|压力|竞争格局|强度|优势|薄弱|短板|真实|购买者|买家|原因|认知|印象|评价|传播|直接竞品|缺位|需求缺口|重叠|定价|价格体系/u;
const focus = /价位|价带|价格带|价格段|价档|哪一?档|战场|主力款|主销款|主打款/u;
const rival = /竞争品牌|竞争对手|对手|竞品/u;
const layout = /布局|铺[货在哪了款]|主攻|重点放|侧重|重心|主销|主要卖在|主要做|主打/u;
const doors = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const week = /(?:20)?\d{2}W\d{2}/giu;
const duration = /(?:最近|近|过去)([零一二两三四五六七八九十\d]+)周/gu;
const campaign = /活动|大促|预售|返场|促销|假期|节假日|节[前中后]|双(?:十[一二]|1[12])|六一八|(?<!\d)618(?!\d)|年货节|春节|国庆|元旦|五一|端午|中秋|清明|寒暑假/u;
const reference = /[本该这那此][台款机]|上述|前述|刚才/u;
const weekNames = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];

function match({ prompt, models }) {
  const text = prompt.replace(marketName, " ");
  // The shared capacity parser may read “品牌双11” as a model. Keep that
  // ambiguity for clarification only. Actual SKU codes and units stay out.
  const ambiguousDate = models.length === 1 && campaign.test(text.normalize("NFKC")) &&
    /^\p{Script=Han}+(?:双1[12]|618)$/u.test(models[0].normalize("NFKC"));
  if (models.length && !ambiguousDate) return 0;
  // In “空调价带” the middle two characters are not a pricing action.
  if (adjacent.test(text.replace(categoryWord, " "))) return 0;
  if (/产品布局/u.test(text)) return ambiguousDate || namedBrand(subject(text).brand) ? 2 : 0;
  if (rival.test(text) && /定位|画像|人群|客群|布局|铺|价值|主打|主攻/.test(text)) return 2;
  return focus.test(text) && (layout.test(text) || /品牌定位|移去|去掉|拿掉|靠哪|哪款支撑/.test(text)) ? 2 : 0;
}

const request = /^(?:专家分析|麻烦|请问|请|我?想知道|我?想了解|帮我|帮忙|给我|看看|看一下|看下|分析一下|分析下|查一下|查询|分析|说说|讲讲|看|查|展示|列出|梳理|告诉我|介绍一下|说一下|竞争品牌|竞争对手|竞品品牌|竞品|对手|主品牌|品牌[是为：:]?|[，,：:\s])+/u;
const terms = new RegExp([
  /竞争品牌|竞品|竞争对手|对手|主要|主攻|主力款|主销款|主打款|主销|主打|重点|重心|侧重|布局|定位|画像|产品线|品牌|产品|铺货|铺款|铺|放在|放|争取|面向|瞄准|针对|服务|靠|移去|去掉|拿掉|删除|支撑|代表款|稳定|成立|第一|是否|哪些|哪个|哪款|哪几|哪种|哪一|哪|什么|怎么样|怎么|如何|多少|哪里|到底|分别/,
  /基本市场|基础市场|市场|品类|战场|价带|价格带|价位|价档|价格段|价值|系列|技术|方案|档|人群|客群|群体|机型|型号|卖|做|看|款|证据|原文|渠道|最新|业务周|同款|剔除主力|之后|后|分渠道/,
  /的|及|还有|还|在|有哪些|有|里|中|上|按|和|与|以及|各|都|更|几|最|了|是|否|能|吗|呢|一|[\s，,：:、。.!！?？；;]/,
].map(r => r.source).join("|"), "gu");
// Validate the whole candidate before a directory lookup. Keep a refusal intact,
// since removing a constraint could widen the query to the whole brand.
const restricted = new RegExp([
  /^(?:在|的|哪|怎么|有|都|去掉|拿掉|移去|我|你|您|他|她|它|这|那|该|本公司|某|咱|此|各|整个|当前|最新|授权|目前|现在|全部|到底|同门|自有|同品牌|产品|查|看|如何|单一|整体|分渠道|区别|比较|能不能|能讲讲|可以|详细|自己|参考款)/,
  /^(?:范围|档位|同一|不同|已有|已经|本款|成交记录|记录|一下|大盘|行业|厂家|公司|本家|总的|全品|具体|情况|典型|对照|的)+$/,
  /的.|和|与|跟|或|及|等$|产品$|还是|对比|相比|其他|所有|我们|我品|本品|咱们|自家|这家|这个|哪个|什么|某个|主要|重点|各个|主攻|主打|代表款|主力|布局|对手|竞品|竞争/,
  /仅|只|限于|限量|限看|指定|限定|部分|在售|上架|在卖|热销|品牌|除|不要|不含|不算|不看|不考虑|排除|以外|市场|品类|单品|型号|机型|[零一二两三四五六七八九十几双多单数\d][台款件种个]/,
  /最近|近期|此前|当期|前期|本期|上期|同期|截至|过去|季度|[年月周]|[昨今明前近当][日天]|[一二三四五六七八九十两\d]+[天日]/,
  /销售|系列|[一二单双两三四多十]门|对开门|十字门|法式|嵌入|超薄|容量|能效|国补|补贴|促销|进口|国产|外资|[高中低][端档]|同档|入门款|旗舰款|价|以上|以下|高于|低于|元|\d+[升Ll]/,
  /店|平台|专业|电商|线上|线下|京东|天猫|淘宝|抖音|拼多多|渠道|自营|直营|经销|专柜|卖场/,
  /全国|地区|区域|大区|本地|北上广|京津冀|江浙沪|华[东西南北中]|[省市]|[东西][南北]|[东南西北][区部方]|中部/,
  /北京|上海|天津|重庆|河北|山西|内蒙古|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆|香港|澳门|台湾|广州|深圳|杭州|南京|成都|武汉|苏州/,
].map(r => r.source).join("|"), "u");

function namedBrand(brand) {
  return brand && /^[\p{L}][\p{N}\p{L}·-]{1,31}$/u.test(brand) && !restricted.test(brand) && !brand.includes("同款");
}

function subject(text) {
  // A named door market may itself supply the category, or follow a separate 冰箱.
  const outside = text.replace(doors, " ");
  const category = outside.includes("冰箱") ? outside : text.replace(doors, "冰箱");
  const plain = category.replace(week, " ").replace(duration, " ")
    .replace(/在?(?:专业|平台)电商的?/gu, " ").replace(/截至(?=\s)/gu, " ").trim().replace(request, "");
  const parts = plain.split(categoryWord);
  if (parts.length !== 2) return {};
  const before = parts[0].trim().replace(/[，,:：]$/u, "").trim().replace(/^(.{2,})的$/u, "$1");
  const tail = parts[1].trim().replace(request, "");
  if (before && before !== "在") return { brand: before, rest: tail };
  const brand = tail.match(/^([\p{L}][\p{N}\p{L}·-]{1,31}?)(?=的|在|主要|主攻|产品布局|布局|重点|主打|定位|画像|铺|靠|[，,：:\s])/u)?.[1];
  return { brand, rest: tail.slice(brand?.length ?? 0) };
}

function args({ prompt, category, models, channel, channels = [], dimension }) {
  const names = [...prompt.matchAll(marketName)].map(m => m[1].trim());
  const text = prompt.replace(marketName, " ");
  requireInput(!campaign.test(text.normalize("NFKC")) && !reference.test(text),
    "请明确登记品牌全名和一至十三个业务周。活动、节假日或单款指代不能代替品牌和观察期。");
  requireInput(category && !models.length && !dimension && channels.length <= 1,
    "请指定一个品类和竞争品牌，可指定一个已发布渠道，或不限定渠道分列查看。");
  const markets = [...names, ...(text.match(doors) ?? [])];
  const ends = text.match(week) ?? [], ranges = [...text.matchAll(duration)];
  const count = ranges[0]?.[1].replace("两", "二");
  const weeks = count ? Number(count) || weekNames.indexOf(count) : 1;
  requireInput(markets.length <= 1 && !markets.includes("") && ends.length <= 1 && ranges.length <= 1 &&
    weeks >= 1 && weeks <= 13 && (!ends.length || Number.isFinite(weekStart(ends[0]))) &&
    !/除外|除了|排除|只看|只要|仅看|限定|仅限|不看|不含|不要|前一|上周|同比|环比|合计|所有渠道|跨渠道|全渠道|M\d+-\d+/iu.test(text),
  "请核对一个完整市场原名和一至十三周的观察期。暂不支持点名单场、价格段、渠道合计或排除条件。");
  const { brand, rest } = subject(text);
  requireInput(namedBrand(brand) && rest && !rest.replace(terms, "") && !/^(?:和|跟|与|或|、|以及)/.test(rest),
  "请明确一个授权竞争品牌的登记全名。可以问“美菱冰箱在哪些价带和战场重点布局”。");
  return { category_code: category, view: "competitor_profile", brand, weeks, ...(channel && { channel }),
    ...(markets.length && { market: markets[0] }), ...(ends.length && { week: ends[0].toUpperCase() }) };
}

function present(data, { prompt }) {
  const rows = data.report.findings;
  if (!data.layout_version) return { subjects: [], primary: rows, optional: [] };
  const n = data.layouts.length;
  const primary = rows.slice(0, n);
  if (/人群|客群|画像|系列|定位/.test(prompt)) primary.unshift(rows[n]);
  else primary.push(rows[n]);
  return { subjects: [], primary, optional: rows.slice(n + 1) };
}

export default { match, args, present, verify };
