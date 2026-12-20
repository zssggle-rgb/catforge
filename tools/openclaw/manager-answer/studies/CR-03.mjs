import { requireInput } from "../study-kit.mjs";
import { monday, verify } from "./CR-03-verify.mjs";

const quoted = /(?:基础市场|细分市场|市场)\s*[为是:：]?\s*[「“"]([^」”"]+)[」”"]/gu;
const doors = /(?:单门与两门|多门|三门|对开门)冰箱/g;
const field = /\bM\d+(?:-\d+)?\b/gi;
const other = /单品|这款|这台|我方|我品|本品|我们|我司|强弱|薄弱|优势|弱点|短板|产品力|直接竞品|威胁|布局|增长空间|需求组|消费者|价格策略|降价|调价|市场地位|市场位置|规模|销量增速|市场容量/;
const strength = /竞争(?:格局|强度|压力|.{0,5}(?:激烈|加剧|更强|变强|变弱|激化|缓和|趋缓|激不激烈))|集中|分散|一家独大|一枝独秀|头部差距|冠亚差|(?:追|咬)得最?[近紧]|接近.{0,5}(?:品牌|对手)|对手.{0,5}接近|HHI/i;

function match({ prompt, models }) {
  const text = prompt.replace(quoted, " ");
  if (models.length || other.test(text)) return 0;
  const arena = /战场|哪块|哪一块|哪几块|\bM\d+(?:-\d+)?\b/i.test(text);
  const signals = strength.test(text) || /领先|领跑|第一|头名|龙头|最卷/.test(text);
  if (arena && signals) return 2;
  return /一家独大|一枝独秀|竞争格局|竞争强度|竞争.{0,4}加剧|竞争.{0,3}集中|HHI/i.test(text) ? 2 : 0;
}

const periods = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/g;
const dates = /(?:20)?\d{2}W\d{2}/ig;
const word = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
function windows(text) {
  const ends = (text.match(dates) ?? []).map(w => w.toUpperCase());
  const lengths = [...text.replace(dates, " ").matchAll(periods)];
  const count = token => /^\d+$/.test(token) ? Number(token) : word.indexOf(token.replace("两", "二"));
  const weeks = lengths.length ? count(lengths[0][2]) : 1;
  requireInput(weeks > 0 && weeks <= 13 && lengths.length <= 2 && lengths[0]?.[1] !== "前" &&
    (lengths.length < 2 || (count(lengths[1][2]) === weeks && (lengths[1][1] === "前" || ends.length === 2))),
  "请指定一至十三周的等长窗口，例如最近四周对比前四周。");
  requireInput(ends.length <= 2 && ends.every(w => Number.isFinite(monday(w))) &&
    (ends.length < 2 || (/对比|对照|比起|相比|对|比|vs/iu.test(text.split(dates)[1]) &&
      monday(ends[0]) - monday(ends[1]) >= weeks * 604800000)), "请先写本期末周，再写等长且不重叠的对比期末周。");
  return { weeks, ...(ends[0] && { week: ends[0] }), ...(ends[1] && { compare_week: ends[1] }) };
}

const language = new RegExp([
  /请问|请你|帮我|给我|麻烦|了解|想知道|看看|看一下|看下|查一下|查询|分析|比较|对照|对比|相比|比起|请|看|查|对手|对|比|vs/,
  /平台电商|专业电商|按渠道|分渠道|各渠道|冰箱|品类|市场|全品类|(?:价值)?战场上?|编码|品牌|销额|销售额|成交额|份额|同款/,
  /竞争|集中度|集中|分散|激不激烈|激烈|加剧|激化|变强|变弱|趋缓|缓和|格局|强度|压力|一家独大|一枝独秀|HHI|接近|对手|实力|紧随|(?:追|咬)得最?[近紧]|领先|领跑|第一|头名|龙头|头部|冠亚差|差距|拉大|扩大|缩小|变化|变动|高|低|强/,
  /哪几块|哪一块|哪一个|哪块|哪些|哪个|哪家|哪几家|几个|几家|多少|每个|每一|什么|怎么样|怎么|怎样|如何|谁|家|场|各个?|按|分别|整体|全部|最新|最近|最卷|最多|最|更|本期|对比期|截至|截止到|末周|两期/,
  /有没有|是否|是不是|还是|以及|和|与|及|的|了|有|吗|呢|在|里|中|内|是|都|[\s，,。？?！!、：:（）()]/,
].map(x => x.source).join("|"), "giu");

function args({ category, prompt, models, dimension, channel, channels = [] }) {
  requireInput(category === "REFRIGERATOR" && !models.length && !dimension, "请指定冰箱品类和战场范围，不限定单款。");
  const plain = prompt.replace(quoted, " ");
  const names = [...prompt.matchAll(quoted)].map(m => m[1].trim()).concat(plain.match(doors) ?? []);
  const market = names[0];
  const fields = (plain.match(field) ?? []).map(x => x.toUpperCase());
  requireInput(!names.includes("") && new Set(names).size <= 1 && fields.length <= 1 && (!fields.length || market),
    "指定单场请给出目录里的一个基础市场全名和战场编码，或直接查看冰箱全部战场。");
  requireInput(/冰箱/.test(plain) || market?.endsWith("冰箱"), "请在市场原名以外明确指定冰箱品类。");
  requireInput(channels.length <= 1 && (!channel || plain.includes(channel)) &&
    !/合计|合并|全渠道|跨渠道|所有渠道|两个渠道/.test(plain),
    "渠道需分别计算，请指定一个渠道，或按渠道分别查看。");
  requireInput(!/销量|成交量|单价|台数|价带|价格|%|％|阈值|排除|去掉|剔除|除外|除了|不含|不要/.test(plain),
    "本题按完整战场内的观察销额份额比较，接近门槛固定为领先者的八成。");
  const time = windows(plain);
  const rest = plain.replace(doors, " ").replace(field, " ").replace(dates, " ").replace(periods, " ");
  requireInput(!rest.replace(language, ""), "请按授权市场全名、战场编码、渠道或业务周说明范围，不附加品牌或规格筛选。");
  return { category_code: category, view: "competition", limit: 30,
    ...(market && { market }), ...(fields.length && { fields }), ...(channel && { channel }), ...time };
}

function present(data) {
  const size = data.method_version === "1.0" ? 5 : data.channel_extremes.length + 2;
  requireInput(size <= 10, "渠道较多，请指定一个渠道分别查看。");
  const findings = data.report.findings;
  return { subjects: [], primary: findings.slice(0, size), optional: findings.slice(size, size + 9),
    actions: ["建议核对同款覆盖和缺报，再看下一完整周领先者与接近名单的变化。"] };
}

export default { match, args, verify, present };
