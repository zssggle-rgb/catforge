import { requireInput } from "../study-kit.mjs";
import { marketName } from "./market-scope.mjs";
import { monday } from "./CR-03-verify.mjs";
import { verify } from "./BA-03-verify.mjs";

function match({ prompt, models }) {
  if (models.length) return 0;
  const environment = /(?:经营|市场)环境/u.test(prompt) && /变|转|增长|趋势|如何|怎样|怎么样/u.test(prompt);
  const mixed = /市场|大盘|战场/u.test(prompt) && /需求|消费者/u.test(prompt) &&
    /竞争|对手|受益|谁吃到/u.test(prompt) && /变|转|扩|增长|趋势|跟上|如何|怎样|怎么/u.test(prompt);
  const progress = /增长|增量|扩张/u.test(prompt) && /往哪|转向|流向|在哪|去了哪|到哪|跑哪|哪[些个].*扩大/u.test(prompt)
    && /吃到|吃掉|拿到|受益|跟上|跟没跟|赶上|细分市场.{0,6}战场/u.test(prompt);
  return environment || mixed || progress ? 2 : 0;
}

const weeksPattern = /(最近|过去|近|前)?\s*(\d+|[零一二两三四五六七八九十]+)\s*周/gu;
const datePattern = /(?:20)?\d{2}W\d{2}/giu;
const doors = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const fieldPattern = /\bM\d+(?:-\d+)?\b/giu;
const numerals = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const count = w => /^\d+$/u.test(w) ? Number(w) : numerals.indexOf(w.replace("两", "二"));

function periods(text) {
  const ends = (text.match(datePattern) ?? []).map(w => w.toUpperCase());
  const lengths = [...text.replace(datePattern, " ").matchAll(weeksPattern)];
  const weeks = lengths.length ? count(lengths[0][2]) : ends.length ? 1 : 4;
  requireInput(weeks > 0 && weeks <= 13 && lengths.length <= 2 && lengths[0]?.[1] !== "前" &&
    (lengths.length < 2 || (count(lengths[1][2]) === weeks && (lengths[1][1] === "前" || ends.length === 2))),
  "请说明一至十三周的等长观察期，例如最近四周对比前四周。");
  requireInput(ends.length <= 2 && ends.every(w => Number.isFinite(monday(w))) &&
    (ends.length < 2 || (/对|比|vs/iu.test(text.split(datePattern)[1]) &&
     monday(ends[0]) - monday(ends[1]) >= weeks * 604800000)) &&
    !(ends.length === 1 && /(?:对比|相比|对照|比起|vs)\s*(?:20)?\d{2}W/iu.test(text)),
  "请先写本期末周，再写对照期末周，两期需等长且不重叠。");
  return { weeks, ...(ends[0] && { week: ends[0] }), ...(ends[1] && { compare_week: ends[1] }) };
}

// Only consume supported scope words. A shop, brand or price filter must never disappear.
const language = new RegExp([
  /请问|请你|帮我|给我|麻烦|想了解|想知道|看看|看一下|看下|查一下|查询|分析|比较|对照|对比|相比|比起|请|看|查|vs/,
  /平台电商|专业电商|按渠道|分渠道|各渠道|冰箱|全品类|品类|大盘|(?:基础|细分)?市场|(?:价值)?战场|编码|经营|环境/,
  /需求|消费者|关联|产品|货品|竞争|格局|对手|竞品|我方|我们|本品|我品|同款|销额|销售额|份额/,
  /增量|增长|扩大|扩张|转向|流向|发生|变化|变动|变了|改变|受益|吃到|吃掉|拿到|跟上|跟没跟上|赶上|趋势|变/,
  /去了哪|往哪|到哪|跑哪|哪几块|哪块|哪些|哪个|哪家|几家|什么|怎么样|怎么|怎样|如何|谁|哪里|哪儿|哪|走|去|跑|转|向|里|儿/,
  /分别|整体|全部|最新|最近|近期|本期|截至|截止到|末周|两期|有没有|是否|是不是|还是|以及|和|与|及|的|了|有|吗|呢|没|在|中|内|是|都|对|比|些|啥|[\s，,。？?！!、：:；;（）()]/,
].map(p => p.source).join("|"), "giu");

// Remove 只看 only from a clause that maps in full to the filters below.
// In particular, words like 本品 and 末周 may describe the question but
// cannot narrow the authorized roster or change the comparison period.
function scopedPrompt(prompt) {
  const scope = prompt.replace(marketName, "◇").replace(doors, "◇")
    .replace(/(?:价值战场|战场)?\s*\bM\d+(?:-\d+)?\b/giu, "◇")
    .replace(weeksPattern, "◇").replace(/(?:平台|专业)电商/gu, "◇");
  for (const part of scope.split(/只看|仅看/gu).slice(1)) {
    requireInput(/^(?:\s*◇)+\s*(?:$|[，,。？！?!；;]|(?:的)?(?:市场、需求|大盘、需求|经营环境|增长往哪))/u.test(part),
      "请把限定范围写成渠道、市场原名、战场编号或明确周数。本题不能只查单方、同款或末周。");
  }
  return prompt.replace(marketName, " ").replace(/只看|仅看/gu, " ");
}

function args({ prompt, category, models, channel, channels = [], dimension }) {
  requireInput(category && !models.length && !dimension, "请明确品类，本题按授权范围看环境变化。");
  const plain = scopedPrompt(prompt);
  const names = [...prompt.matchAll(marketName)].map(m => m[1].trim()).concat(plain.match(doors) ?? []);
  const market = names[0];
  const fields = (plain.match(fieldPattern) ?? []).map(f => f.toUpperCase());
  requireInput(!names.includes("") && new Set(names).size <= 1 && (!fields.length || (fields.length === 1 && market)) &&
    (/冰箱|空调|彩电|电视|电热水器|油烟机|冰柜|洗衣机/u.test(plain) || market?.endsWith("冰箱") ||
      plain.toUpperCase().includes(category)), "请写明品类。限定战场请同时提供一个基础市场原名和战场编号。");
  requireInput(channels.length <= 1 && (!channel || plain.includes(channel)),
    "请指定一个渠道，或不限定渠道并分别查看。");
  const time = periods(plain);
  const rest = plain.replace(doors, " ").replace(fieldPattern, " ").replace(datePattern, " ").replace(weeksPattern, " ")
    .replace(/空调|彩电|电视|电热水器|油烟机|冰柜|洗衣机/gu, " ").toUpperCase().replaceAll(category, " ");
  requireInput(!rest.replace(language, ""), "请按市场原名、战场编号、渠道和业务周说明范围，不能另加品牌、门店或价格条件。");
  return { category_code: category, view: "environment", ...time, ...(channel && { channel }),
    ...(market && { market }), ...(fields.length && { fields }) };
}

function present(data, { prompt }) {
  const findings = data.report.findings;
  const focus = data.selection.fields.length ? "battlefield" : data.selection.market ? "market" :
    /^(?:哪些)?需求/u.test(prompt.split(/冰箱/u).at(-1)) ? "need" : "scope";
  const order = [...new Set([focus, "scope", "market", "battlefield", "need"])];
  const primary = order.flatMap(kind => data.reviews.flatMap((r, i) => r.kind === kind ? [findings[i]] : []));
  requireInput(primary.length <= 10, "渠道较多，请指定一个成交渠道分别查看。");
  return { subjects: [], primary, optional: findings.slice(primary.length),
    actions: ["建议先核对报送差异和共同名单，再复核本品与同组对手。",
      "建议用下一完整等长窗口复核短期方向，另查同群同问的需求证据。"] };
}

export default { match, args, verify, present };
