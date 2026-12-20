import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { weekStart } from "./PR-03-verify.mjs";
import { verify } from "./CR-04-verify.mjs";

const excluded = /单品|单款|这款|这台|本款|竞品榜|直接竞品|市场地位|竞争格局|集中度|一家独大|最卷|谁领先|谁领跑|竞争强度|增长空间|品牌定位|核心价值|定价|涨价|降价|调价策略|上新|调价后|促销|改款|迭代|传播|消费者认知|用户画像|购买原因|优势市场|薄弱市场/u;
const target = /战场|价带|价格带|价位|价格段|价段|产品组合|价值组合|哪些位置缺[少乏]有力产品|M\d+(?:-\d+)?/iu;
const sameTier = /(?:相同|同)(?:一个|一|个)?(?:的)?(?:价格?[位带段档]|档位?|价)/gu;
const specificTier = /[高中低]的?(?:价格?[位带段档]|档位?|价)|(?:价格?[位带段档]|档位?)(?:为|是|在|偏)?(?:最|较)?[高低](?!于)/u;
const signal = /优势|劣势|短板|薄弱|强弱|弱点|强项|弱项|吃亏|占优|占便宜|占上风|强势|弱势|缺少有力产品|缺乏有力产品|(?:更|最|偏|较|相对|哪里|哪儿|在哪|场|我们|我方)[强弱]/u;
const sides = /我们|我方|我品|本品|自家|对手|竞品|竞争优势|竞争劣势/u;
const doors = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const fieldCode = /\bM\d+(?:-\d+)?\b/giu;
const category = /电热水器|油烟机|洗衣机|冰箱|冰柜|空调|彩电|电视机?/gu;
const date = /(?:20)?\d\dW\d\d/giu;
const duration = /(?:最近|过去|近)([零一二两三四五六七八九十\d]+)周/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];

function match({ prompt, models }) {
  const text = prompt.replace(marketName, " ");
  if (models.length || excluded.test(text) || !(signal.test(text) || /(?:对照|比较|对比)双方/u.test(text))) return 0;
  // Same-tier comparisons of named brands belong to PR-02. Keep a separately requested battlefield.
  const scope = text.replace(sameTier, " ");
  if (target.test(scope) || sides.test(scope) && /价值|产品组合|竞争优势与薄弱点/u.test(scope)) return 2;
  if (scope !== text && /我们|我方|我品|本品|自家/u.test(text)) return 2;
  return 0;
}

const language = new RegExp([
  /专家分析|请问|请你|请|麻烦|我想知道|想了解|想知道|帮我|给我|看看|看一下|看下|分析一下|查一下|比较|对照|对比|分别|分析|说说|查|看/,
  /平台电商|专业电商|分渠道|各渠道|按渠道|按照|按|双方|渠道|全品类|品类|基础市场|细分市场|市场|同一个|同一|同场|同档|同价位|同价带|同价格带|同价|价值战场|战场|编码|价位|价带|价格带|价格段|价段|档位|档|产品组合|产品|方案|布局|价值|型号|供应|覆盖|组合|成交|销额|份额|销售额|相邻|反向|最新|业务周|截至|截止到|末周/,
  /我们|我方|我品|本品|自家|竞争对手|竞争|对手|竞品|优势|劣势|短板|薄弱点?|强弱|弱点|强项|弱项|吃亏|占优势|占优|占上风|占便宜|强势|弱势|偏|较|相对|明显|强|弱|缺少|缺乏|有力|位置|地方|证据|支撑|资料|同题|原文|表现/,
  /哪些|哪个|哪几块|哪块|哪几个|哪几|哪里|哪儿|哪种|哪|怎么样|如何|怎样|怎么|什么|高|低|比|落后|领先|是否|是不是|有没有|有|更|最|分别|各|每|和|与|或|及|都|还|从|到|而|的|了|是|在|上|里|中|内|下|吗|呢|也|[，,。？?！!、：:；;（）()\s]/,
].map(x => x.source).join("|"), "gu");

function args({ prompt, models, category: kind, channels = [], channel, dimension }) {
  const plain = prompt.replace(marketName, " ");
  const markets = [...prompt.matchAll(marketName)].map(m => m[1].trim()).concat(plain.match(doors) ?? []);
  const fields = (plain.match(fieldCode) ?? []).map(s => s.toUpperCase());
  requireInput(kind && !models.length && !dimension && plain.match(category),
    "请提供一个品类。本题对照战场内全部授权我品与竞品，不限定单款。");
  requireInput(markets.length <= 1 && !markets.includes("") && fields.length <= 1 && (!fields.length || markets.length),
    "指定单场请给出一个基础市场的完整登记名和战场编码。也可以查询品类全部战场。");
  requireInput(channels.length <= 1 && (!channel || plain.includes(channel)) && !/合计|所有渠道|跨渠道|全渠道|两个渠道/.test(plain),
    "请明确一个已发布渠道，或不限定渠道分列核查。");
  const ends = plain.match(date) ?? [], ranges = [...plain.matchAll(duration)];
  const n = ranges[0]?.[1].replace("两", "二");
  const weeks = n ? Number(n) || numbers.indexOf(n) : 1;
  requireInput(ends.length <= 1 && ranges.length <= 1 && (!ends.length || Number.isFinite(weekStart(ends[0]))) &&
    weeks >= 1 && weeks <= 13, "请明确一个完整观察期，最多十三周。");
  const rest = plain.replace(doors, " ").replace(category, " ").replace(fieldCode, " ").replace(date, " ").replace(duration, " ");
  requireInput(!specificTier.test(plain.replace(/\s+/gu, "")),
    "请按全部已发布价带对照双方，当前不能限定某一档位。");
  requireInput(!rest.replace(language, "") && !/只看|仅看|不看|排除|除外|不含|不要|只查|仅查|指定|单独|高端|低端/.test(plain),
    "请核对范围。本题按已发布价带对照双方机型，不指定单一品牌、自定价格段或附加筛选。");
  return { category_code: kind, view: "battlefield_strength", weeks, limit: 15,
    ...(ends.length && { week: ends[0].toUpperCase() }), ...(markets.length && { market: markets[0] }),
    ...(fields.length && { field: fields[0] }), ...(channel && { channel }) };
}

function present(data) {
  const findings = data.report.findings;
  if (!data.position_review) return { subjects: [], primary: findings.slice(0, 5) };
  requireInput(findings.length <= 10, "请指定单一渠道后再比较。");
  return { subjects: [], primary: findings.slice(0, -1), optional: findings.slice(-1) };
}

export default { match, args, verify, present };
