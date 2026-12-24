import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { verify } from "./PR-01-verify.mjs";

const categoryWord = /电热水器|油烟机|洗衣机|冰箱|冰柜|空调|彩电|电视机?/gu;
const adjacent = /竞争|价值战场|战场|购买|买家|消费者认知|品牌认知|感知|心智|印象|评价|用户画像|服务谁|人群|客群|定位|品牌资产|品牌估值|哪个品牌|哪家品牌|各品牌|不同品牌|品牌之间|同档|更强|优势|优劣|弱点|短板|薄弱|布局|空缺|空白|新品|改款|文案|脚本|营销|传播|促销|市场份额|价格带|成交|销量|销售额|销额|规模|这款|单品定义|产品定义/;
const repeated = /反复|持续|一直|一贯|多款|多台|共同提供|重复|系列|跨款|核心|品牌产品价值|价值画像|一款支撑/;
const request = /^(?:(?:专家分析|麻烦|请问|请你|给我|帮我|我想知道|想了解|看看|看一下|看下|查一下|查询|分析|列出|说说|讲讲|了解|介绍|请|看|查|品牌[为是：:]?)[，,：:\s]*)+/u;
const code = /价值(?:编码|代码|编号)\s*[为是：:]?\s*([a-z0-9][a-z0-9._-]{0,99})/giu;
const valueTitle = /价值(?:名称)?\s*[是为：:]?\s*(?:「[^」]+」|“[^”]+”|"[^"]+")/gu;
const layout = /价值需求|价值组合|需求缺口|产品缺口|缺位|定位重复/u;
const own = /我方|我们|本品|我品|自家|咱们|自己的产品/u;
const supply = /覆盖|承接|回应|满足|接[得不]?住|缺|没(?:有)?(?:产品|合适|做)/u;
const scopeWord = /专业电商|平台电商|各渠道|渠道|品类|授权|市场|范围|全体|全部|整个|所有|目前|现在|最新|本期|最近|近[零一二两三四五六七八九十\d]+周|只看|仅看|仅限|只查|在|全|[，,：:\s]/gu;
// As in the other brand studies, validate the whole span. Never rewrite a subset as the full brand.
const modifier = /^(?:到底|一般|通常|究竟|都在|各自|分别|当前|不同|所有|整体|全部|主要|目前|现在|最近|最新|想看|反复|核心|持续|多款|一直|提供|主打|如何|怎么|每个|哪些|什么|哪个|这个|那个|同一|一个|今年|去年|产品|价值|品牌|部分|本|近|全|在|该|各)(?:品牌)?$/u;
const restricted = new RegExp([
  // A possessive inside the candidate or a quantity before a name points at a subset.
  // A final 的 may be part of the registered spelling. Inspect only the candidate here.
  /的.|^(?:我|你|您|他|她|它|这|那|此|该|某|其|咱|上述|刚才|前面|前边|前述|本公司|自有|自用|旗下|同门|同款|兄弟款|同品牌|同系列)/u,
  /(?:第?[零一二两三四五六七八九十百千万几多单双数某每各\d]+|指定|任意|任一|同)[台款件种部个只]|型号|机型|单品|样机|样品|指代|同门|自有|自用|本公司/u,
  own, /^(?:到底|目前|究竟|当前|现在|整个|每个|不同|这个|那个|哪个|各个)|我家|我司|咱家|竞品|对手|本牌|我牌|某个|部分|局部|单款|这款|全部|所有|全体|授权|和|与|及|跟|还是|对比|相比|比较|品牌$/u,
  /指定|限定|限于|仅|只|除|不要|不含|不算|不看|不考虑|不包括|剔除|去掉|剩下|以外|在售|在卖|热销|下架|上架|新品|老款|新款|现货/u,
  /最近|近期|[今明昨前去本当上下一近这过半每][个几半一二三四五六七八九十两\d]*[年月周天季]|季度|半年|年初|年底|以来|至今|同期|截至|过去|\d+[年月周]/u,
  /系列|(?:[单双两二三四多十]|十字|对开|双开|法式|左右开)门|嵌入|高端|低端|入门款|旗舰款|品类|市场|高价|低价|中价|价位|价格|价带|价档|以上|以下|高于|低于|千元|元档|\d+(?:元|升|[lL])/u,
  /渠道|电商|京东|天猫|抖音|平台|线上|线下|店|专柜|卖场|自营|直营|经销|零售|商城|分站|站点|仓库|分部|专区|分区|片区|大区/u,
  /全国|地区|区域|华[东南西北中]|[东西][南北]|[南北]方|[东南西北]区|[省市区县]内|(?:省|市|自治区).+|(?:北京|上海|天津|重庆|河北|山西|内蒙古|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆|香港|澳门|台湾|广州|深圳|杭州|南京|成都|武汉|苏州)/,
].map(r => r.source).join("|"), "u");

function pieces(prompt) {
  const plain = prompt.replace(request, "").trim();
  const parts = plain.split(categoryWord);
  if (parts.length !== 2) return {};
  const before = parts[0].trim().replace(/^(.{2,})的$/u, "$1").replace(/^(.{2,})品牌$/u, "$1");
  const after = parts[1].trim().replace(/^[，,：:\s]+/u, "").replace(/^(?:这个)?品牌[为是：:]\s*/u, "");
  if (before) return { brand: before, topic: after };
  if (/^(?:的|哪|同一|每个|各个|各款|有哪|所有|什么|多少|提供|共同|主要|多款|反复|核心|产品|价值|品牌产品)/u.test(after))
    return { topic: after };
  const split = after.match(/^(.{2,40}?)(?=的|主要|到底|反复|持续|一直|一贯|多款|共同|重复|提供|主打|核心|品牌产品|产品价值|价值画像|有哪些|哪些|有哪|[，,：:])/u);
  return { brand: split?.[1], topic: after.slice(split?.[1].length ?? 0) };
}

function match({ prompt, models }) {
  const text = prompt.replace(marketName, " ").replace(valueTitle, " ");
  if (models.length || adjacent.test(text) || !/价值/.test(text) || /价值地图|价值图谱|价值目录/.test(text)) return 0;
  if (layout.test(text) || (own.test(text) && supply.test(text))) return 0;
  const { brand } = pieces(text);
  // A channel may precede or follow the category, including after a clarification.
  if (brand && !brand.replace(scopeWord, "")) return 0;
  if (repeated.test(text)) return 2;
  return brand && !/^(?:哪些|什么|整个|各个|各类|全|最近|不同|这个|一个|同一|每个|所有)/.test(brand)
    && /(?:产品|主打|提供|什么|哪些)价值/.test(text) ? 2 : 0;
}

const words = new RegExp([
  /分别|主要|最常|不同机型上|反复|持续|一直|一贯|常见|重复|出现|提供|体现|讲|传递|主打|围绕|核心|真正|共有|共同|相同|不同|同一|多款|多台|跨款|跨系列|系列|历代|消费者|品牌|产品|价值|画像/,
  /各自|哪些|哪几类|几类|哪几款|哪几项|哪种|哪个|哪项|什么|是否|怎么|如何|多少|任意|任一|一款|单款|机型|型号|名单|代表款|旗舰|技术|配置|厂家|方案|做法|原文|对应|具体|例子|举例|举个|例外|证据|实现|支撑|支持|覆盖|成立|特例|例外|通过|去掉|删掉|移除|移去|以后|之后|仅靠|只靠|只见|靠/,
  /有没有|还有|有|无|由|为|向|各|最|都|能|这|些|其|分别|在|的|是|了|吗|呢|还|只|和|以及|与|及|用|给|后|[\s，,。.!！？?、：:；;（）()]/,
].map(r => r.source).join("|"), "gu");

function args({ prompt, category, models, channel, channels = [], dates = [], dimension }) {
  requireInput(category && !models.length && !channel && !channels.length && !dates.length && !dimension,
    "请指定一个品牌和品类。当前按同版全部授权款核对，不能限定型号、渠道、日期或尺寸。");
  const { brand, topic } = pieces(prompt);
  requireInput(brand && /^[\p{L}][\p{L}\p{N}·-]{1,31}$/u.test(brand) && !modifier.test(brand) && !restricted.test(brand),
  "请写明一个品类及登记主品牌全名，例如“容声冰箱反复提供的核心产品价值是什么”。");
  const codes = [...topic.matchAll(code)].map(m => m[1]);
  const rest = topic.replace(code, " ");
  requireInput(codes.length <= 1 && !/不含|不要|不看|特定|限定|仅限|只看|排除|近.{0,5}[年月周]/.test(rest) && !rest.replace(words, ""),
    "请给出产品价值总览或一个已核实的价值编码。指定技术、系列或附加筛选时不能从标题推定原方案。");
  const members = /机型|型号|名单|哪几款/.test(rest);
  return { category_code: category, brand, view: members ? "members" : "solutions", limit: 15,
    ...(codes.length && { value_code: codes[0] }) };
}

function present(data) {
  const rows = data.report.findings;
  if (data.method_version === "1.0") return { subjects: [], primary: rows.slice(0, 4), optional: rows.slice(4, 10) };
  const count = data.value_breadth.rows.length;
  const base = (count ? 3 + Math.min(count, 2) : 2) + Number(data.members.length > 0);
  const memberStart = base + Math.max(0, Math.min(count, 8) - 2);
  const members = rows.slice(memberStart);
  const primary = rows.slice(0, base);
  return { subjects: [], primary, optional: [...members, ...rows.slice(base, memberStart)].slice(0, 9),
    actions: ["建议先核对缺资料机型的厂家原文，再补系列登记和历代产品记录。"] };
}

export default { match, args, verify, present };
