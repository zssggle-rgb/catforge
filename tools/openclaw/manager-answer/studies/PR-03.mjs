import { requireInput } from "../study-kit.mjs";
import { verify, weekStart } from "./PR-03-verify.mjs";

const adjacent = /价值战场|竞争格局|市场份额|竞争压力|哪些战场|薄弱|优势|短板|空白|空缺|缺位|布局|我方|我品|本品|我们|品牌画像|品牌定位|品牌产品|反复提供|核心产品价值|谁在买|谁买|购买原因|消费者|用户画像|人群|客群|需求地图|需求组合|新品|改款|宣传|传播|脚本|卖点调整/;
const value = /(?:产品|提供|主要|主打|对应|共同|不同|哪些|什么|各种|每种|每个|每项|同一种|同一|哪种|各项|各个|各|每类)价值|价值(?:地图|图谱|对应|覆盖|方案|编码|编号|代码|\s*[是为：:]?\s*[「“"]|名称|有哪些(?:技术|产品)?方案)|通用卖点|共同卖点/;
const intent = /地图|图谱|目录|哪些|什么|多少|多大|最多|最大|最广|规模|覆盖|量额|销量|销额|销售额|成交|生意|变化|增长|增速|增量|增幅|技术|方案|做法|机型|原文|证据|重合|重叠|交集|并集|独有|合起来|去重|新增|比较|对比/;
const code = /(?:价值|方案)(?:编码|代码|编号)\s*(?:为|是|:)?\s*([a-z0-9][a-z0-9._-]{0,99})/giu;
const title = /价值(?:名称)?\s*(?:为|是|:)?\s*(?:「([^」]+)」|“([^”]+)”|"([^"]+)")/gu;
const marketName = /(?:基础市场|细分市场|市场)\s*[是为：:]?\s*[「“"][^」”"]+[」”"]/gu;
const week = /(?:20)?\d{2}W\d{2}/giu;
const duration = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const count = n => /^\d+$/.test(n) ? Number(n) : numbers.indexOf(n.replace("两", "二"));

function match({ prompt, models }) {
  // Match outside MR-04's quoted names. Keep the original scope for args.
  const topic = prompt.replace(marketName, " ");
  if (models.length || adjacent.test(topic)) return 0;
  return value.test(topic) && intent.test(topic) ? 2 : 0;
}

function period(text) {
  const spans = [...text.matchAll(duration)];
  const ends = (text.match(week) ?? []).map(w => w.toUpperCase());
  const weeks = spans.length ? count(spans[0][2]) : 1;
  requireInput(weeks >= 1 && weeks <= 13 && spans.length <= 2 && spans[0]?.[1] !== "前" &&
    (!spans[1] || (count(spans[1][2]) === weeks && (spans[1][1] === "前" || ends.length === 2))) &&
    ends.length <= 2 && ends.every(w => Number.isFinite(weekStart(w))) &&
    (ends.length < 2 || (/比|对|vs/iu.test(text.split(week)[1]) &&
      weekStart(ends[0]) - weekStart(ends[1]) >= weeks * 604800000)),
  "请先写本期末周，对比期需在本期之前且不重叠，每期一至十三周。");
  return { weeks, ...(ends[0] && { week: ends[0] }), ...(ends[1] && { compare_week: ends[1] }) };
}

// Consume only known question language after removing the actual identifiers.
// An extra brand, selected market or unsupported time span cannot widen the query.
const words = new RegExp([
  /到底|卖得|卖(?!点)|多少钱|多少台|多少款|台数|更多|在用|是否受缺报影响|销售量/,
  /专家分析|麻烦|帮我|给我|请问|想知道|了解|查询|查一下|看一下|看看|看下|分析|说明|列出|梳理|比较|对比|对照|相比|对应|请|看|查|说说|回答|对|比|vs/,
  /冰箱|彩电|电视|空调|洗衣机|电热水器|油烟机|冰柜|品类|产品|现在|主要|目前|实际|最新|授权|提供|主打|有哪些|哪些|什么|哪种|哪项|哪个|哪类|每种|每项|每个|每类|各自|各个|各项|各种|各|分别|同一种|同一|不同|一种|共同/,
  /价值|通用卖点|卖点|地图|图谱|目录|证据|原文|来源|厂家|成员|代表款|机型数|机型|技术|方案|表述|实现|支撑|做法|方式|对应|变动|变化|增长|增速|去重|重合|重叠|交集|并集|独有|合起来|新增|怎么|如何|还能|多大|多少|多卖|哪个|几款|最多|最大|最广|最高|排[名序]?|覆盖|款数|供给|广度/,
  /观察|规模|生意|市场空间|成交量|成交额|销售额|销量|销额|量额|成交|卖了|价位|价格带|价带|分渠道|各渠道|渠道|同款|本期|两期|截至|末周|合计|计算|一共|共|全部|所有|每|整体|按|从|与|和|还是|以及|及|的|在|是|里|中|有|了|吗|呢|都|能|这|[\s,。.!?、:;()]/,
].map(x => x.source).join("|"), "giu");

function ranking(plain) {
  const change = /增量|增幅|增速|增长|净增|新增(?:销售|销量|销额|成交|台数)|变化|变动|上涨|涨幅|涨得|跌幅|下降|下滑|降幅/;
  const order = /排|榜|最(?!近|新)|第|领先|更快|更多|更大|前[\d一二三四五六七八九十]|从高到低|从低到高|按/;
  requireInput(!change.test(plain) || !order.test(plain.replace(duration, " ")),
    "可按本期销额、销量或覆盖款数排序，并列出可比同款的两期变化。暂不提供增长量、增速或涨跌幅排行，请选本期排序口径。");
  const metric = /按(?:本期)?(销量|销售量|成交量|台数|销额|销售额|成交额|覆盖款数|款数|机型数|供给广度)/.exec(plain)?.[1];
  const target = metric ?? plain;
  if (/销额|销售额|成交额|多少钱/.test(target)) return "revenue";
  if (/销量|销售量|成交量|台数|多少台/.test(target)) return "units";
  if (/款数|机型数|最广|几款|多少款|供给广度|覆盖[了的到]*(?:更多|最多|多少)?机型/.test(target) &&
      !/生意|规模/.test(target)) return "members";
  return "revenue";
}

function args({ prompt, models, category, channels = [], channel, dimension }) {
  requireInput(category && !models.length, "请给出要查产品价值地图的品类。");
  requireInput(!channel && !channels.length && !dimension,
    "产品价值地图按授权品类分渠道展示，不能只算指定渠道或套用机身限制。");
  const text = prompt.normalize("NFKC");
  const codes = [...text.matchAll(code)];
  const names = [...text.matchAll(title)].map(m => (m[1] ?? m[2] ?? m[3]).trim());
  const keys = codes.filter(m => m[0].startsWith("价值")).map(m => m[1]);
  const solutions = codes.filter(m => m[0].startsWith("方案")).map(m => m[1]);
  const plain = text.replace(code, " ").replace(title, " ");
  const members = /原文|成员|证据/.test(plain);
  const pair = solutions.length ? solutions : keys.length === 2 ? keys : [];
  requireInput(names.length <= 1 && !names.includes("") && keys.length <= 2 && !(names.length && keys.length) &&
    (!solutions.length || (solutions.length === 2 && keys.length + names.length === 1)) &&
    (!pair.length || (!members && pair.length === 2 && new Set(pair).size === 2)) &&
    (pair.length || !/合起来|独有|这两/.test(plain)),
  "请提供一个价值目录原名或编码。指定交并时请给出两个价值编码，或在一个价值下给出两个方案编号。");
  const windows = period(plain);
  const rank_by = ranking(plain);
  const tail = plain.replace(week, " ").replace(duration, " ").replace(words, "");
  requireInput(!tail && !/市场份额|同比|上个月|本月|上周|排除|除了|只看|不算|全渠道/.test(plain),
    "请按完整品类查询，不附加品牌、市场、价格或排除条件。指定价值请用价值编码或价值「目录原名」。");
  return { category_code: category, view: members ? "members" : "solutions", rank_by, ...windows,
    ...(keys.length === 1 && { value_code: keys[0] }), ...(names.length && { value_title: names[0] }),
    ...(pair.length && { compare_codes: pair }) };
}

function present(data, ctx) {
  const rows = data.report.findings;
  const pair = rows.filter(r => r.label === "交并与双向新增");
  const focus = rows.filter(r => /^覆盖与期间$|重点$|指定组$/.test(r.label));
  const primary = ctx.args.compare_codes?.length ? [...pair, ...focus] : [...focus, ...pair];
  const detail = rows.filter(r => /(反向变化|全部价值|全部方案|前 \d+ 项)$/.test(r.label));
  if (ctx.args.view === "members") {
    const models = new Set(data.members.map(m => m.market.model));
    detail.unshift(...rows.filter(r => models.has(r.label)).slice(0, 2));
  }
  const size = items => Buffer.byteLength(JSON.stringify(items.map(r => [r.label, r.detail])));
  for (const item of detail) {
    if (!primary.includes(item) && primary.length < 9 && size([...primary, item]) < 14500) primary.push(item);
  }
  const optional = rows.filter(r => !primary.includes(r) && r.label.endsWith("当页明细") && size([r]) < 1600);
  return { subjects: [], primary, optional: optional.slice(0, 4),
    actions: [data.report.focus, "建议先核对同一机型的厂家原文和关联参数，再判断相似方案能否合并。"] };
}

export default { match, args, present, verify };
