import { requireInput } from "../study-kit.mjs";
import { monday, verify } from "./BA-04-verify.mjs";
import { marketName, portfolio } from "./market-scope.mjs";

const change = /贡献|拖累|增减|增量|减量|减额|增额|掉量|起量|放量|走弱|下降|下滑|跌|涨|增长|增加|减少|补回|抵消|对冲|少卖|多卖|拉动|带动|首见|首次有量|缺报|换档|跨档|迁移|经营表现|销量|销额|销售额|量额|替代|蚕食/;
const adjacent = /价格体系|倒挂|降价|调价|试算|保住|促销|补位|去留|合并|保留|撤掉|下架|淘汰|布局|选购|顾客|竞品|对手|风险|增长靠|原因诊断|战场竞争|产品定义/;
// Sales may describe the market served by a combination of needs or audiences.
// Those groups have no implied own-product roster, even with explicit business weeks.
const consumerGroup = /需求|消费群体|消费者|消费洞察|客群|人群|场景|关注点|用户任务|偏好|这组|两组|task:|concern:/iu;
function match({ prompt, models }) {
  const subject = prompt.replace(marketName, " ");
  if (models.length || adjacent.test(subject) || consumerGroup.test(subject) || !change.test(subject)) return 0;
  return portfolio.test(subject) || /我品|本品|自家|我们/.test(subject) &&
    /哪几款|哪些款|哪款|机型|各款|新款|老款|系列|价档/.test(subject) ? 2 : 0;
}

const duration = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const endWeek = /(?:20)?\d{2}W\d{2}/gi;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const count = s => /^\d+$/.test(s) ? Number(s) : numbers.indexOf(s.replace("两", "二"));

function windows(prompt) {
  const spans = [...prompt.matchAll(duration)];
  const ends = (prompt.match(endWeek) ?? []).map(w => w.toUpperCase());
  const weeks = spans.length ? count(spans[0][2]) : ends.length ? 1 : 4;
  requireInput(weeks >= 1 && weeks <= 13 && spans.length <= 2 && spans[0]?.[1] !== "前" &&
    (spans.length < 2 || count(spans[1][2]) === weeks && (spans[1][1] === "前" || ends.length === 2)),
    "请按一至十三周指定两个等长窗口，例如最近四周对比前四周。");
  requireInput(ends.length <= 2 && ends.every(w => Number.isFinite(monday(w))) &&
    !/同比|上月|本月|上周|本周|昨天|季度|去年|今年|前天|上期|(?<!截)至\s*(?:20)?\d{2}W/i.test(prompt) &&
    (ends.length < 2 || /对|比|vs/i.test(prompt.split(endWeek)[1]) &&
      monday(ends[0]) - monday(ends[1]) >= weeks * 7 * 86400000),
    "请先给本期末周，再给等长且不重叠的对比末周。");
  return { weeks, ...(ends[0] && { week: ends[0] }), ...(ends[1] && { compare_week: ends[1] }) };
}

const door = /(?:单门与两门|多门|三门|对开门)冰箱/g;
const categories = /冰箱|空调|彩电|电视|洗衣机|油烟机|电热水器|冰柜|REFRIGERATOR|FREEZER|WASHER|RANGE_HOOD|ELECTRIC_WATER_HEATER|\bTV\b|\bAC\b/gi;
const fillers = new RegExp([
  /请问|帮我|麻烦|我想知道|想知道|看一下|看下|看看|查一下|分析一下|查询|分析|请|查|看|比较|对比|相比|比起|对照|对|比|VS/,
  /平台电商|专业电商|按渠道|各渠道|分渠道|截至|末周|两期|本期|上个窗口|全体|全我品|全本品|我品|本品|自家|我们|全部品牌|全部|所有|授权|主品牌|品牌/,
  /整个组合|产品组合|产品线|组合|同门|新品|老品|新老款|新款|老款|新老|机型|产品|型号|各系列|系列|单品|不同价位|各价位|价位|价档|价带|价格带|档位/,
  /销售额|销量|销额|量额|销售|经营表现|分别|增减|增量|减量|增额|减额|下降|下滑|增长|增加|减少|补回|补量|抵消|对冲|贡献|拖累|拉动|带动|掉量|起量|放量|走弱|少卖|多卖|首次有量|首见|缺报|跨档|换档|迁移|替代|蚕食|跌|涨/,
  /哪些|哪个|怎么样|怎样|怎么|如何|多少|哪几|哪里|哪|谁|主要|出在|集中在|最大|最多|最少|合计|整体|变化|情况|影响|相互|互相|是不是|来自|没有|靠|从|款|台|元|按|分|先|要|看|出|在|里|内|中|都|有|了|和|与|还|吗|呢|能|没|是|这|时|(?<!美)的|[\s，,。？?！!：:（）()、]/,
].map(p => p.source).join("|"), "giu");

function scope(prompt) {
  const markets = [...prompt.matchAll(marketName)].map(m => m[1].trim());
  let rest = prompt.replace(marketName, " ");
  markets.push(...(rest.match(door) ?? []));
  const market = markets[0];
  requireInput(!markets.includes("") && new Set(markets).size <= 1 && !/战场|排除|不要|去掉|剔除|以外|不含|除外|除去|除了|仅限|不看|只看|非我品|非本品|某品牌|这个品牌|一个品牌|多品牌|各品牌|各个品牌|两个品牌|品牌间/.test(rest),
    "请明确一个主品牌或全体授权本品，可指定一个目录内的基础市场。战场与排除条件请分开查询。");
  rest = rest.replace(door, "冰箱").replace(duration, " ").replace(endWeek, " ")
    .replace(/平台电商|专业电商|按渠道|分渠道|各渠道/g, " ");
  requireInput(!/电商|渠道|京东|天猫|抖音|线上|线下|平台|专业|市场|以上|以下|低于|高于|千元|[0-9%％]|月|周|季度|年|昨天|元档|高价|低价|中价/.test(rest),
    "请明确业务周及一个已发布渠道。不能略过平台、日期、市场或自定义价档。");
  // Preserve the requested brand exactly, including the last character in 美的.
  const brand = rest.replace(categories, " ").replace(fillers, " ").trim();
  if (brand) {
    requireInput(/^(?:\p{Script=Han}{2,8}|[A-Za-z]{1,14})$/u.test(brand) &&
      !/或|以及|多门|单门|三门|各|每|全|高端|低端|近期|指定|限定/.test(brand)
      && !/全体|全部品牌|所有品牌/.test(rest) && rest.includes(brand),
      "请给出一个事实主品牌原名，或直接问全部授权本品。额外机型、系列或价档限制请单独说明。");
  }
  return { ...(brand && { brand }), ...(market && { market }) };
}

const axes = [
  ["turn", /新老|新款|老款|新品|老品|首见|首次有量|替代|蚕食/],
  ["series", /系列/],
  ["band", /换档|跨档|价档|价带|价格带|价位|档位|迁移/],
];

function focus(prompt) {
  const axis = axes.find(([, pattern]) => pattern.test(prompt));
  if (axis) return axis[0];
  // 增量 and 减量 specify direction. An explicit 销售额 still sorts by money.
  const revenue = /销额|销售额|增额|减额|元/.test(prompt) && !/销量|掉量|台/.test(prompt.replaceAll("平台电商", " "));
  const down = /拖累|减量|减额|下降|减少|下滑|跌|少卖|掉量|抵消|对冲/.test(prompt);
  const up = /增量|增额|增长|增加|涨|多卖|拉动|带动|补回/.test(prompt);
  return !down && !up && !revenue ? "overview" : (revenue ? "revenue" : "units") + (down || !up ? "_down" : "_up");
}

function args({ prompt, category, channel, channels = [], models, dimension }) {
  const subject = prompt.replace(marketName, " ");
  requireInput(category && !models.length && !dimension, "请指定一个品类。单款请另查该型号的经营表现。");
  requireInput(channels.length <= 1 && !/跨渠道|全渠道|合并渠道|两个渠道|所有渠道合计/.test(subject),
    "请指定一个已发布渠道，或分渠道查看组合，渠道之间不能直接相加。");
  return { category_code: category, view: "portfolio", portfolio_focus: focus(subject),
    ...(channel && { channel }), ...windows(subject), ...scope(prompt) };
}

function present(data, { prompt = "" } = {}) {
  const rows = data.report.findings;
  const groups = data.channels.map((_, i) => rows.slice(1 + i * 8, 9 + i * 8));
  const axis = { turn: 5, series: 6, band: 7 }[data.portfolio_focus];
  const subject = prompt.replace(marketName, " ");
  const selected = axes.flatMap(([, pattern], i) => pattern.test(subject) ? [5 + i] : []);
  if (!selected.length) selected.push(axis ?? 5);
  const primary = [...groups.map(group => group[0]), ...selected.flatMap(i => groups.map(group => group[i])), rows[0]];
  const optional = groups.flatMap(group => [
    ...group.slice(data.portfolio_focus.startsWith("revenue") ? 1 : 3, data.portfolio_focus.startsWith("revenue") ? 3 : 5),
    ...group.slice(5).filter(row => !primary.includes(row)),
  ]);
  const actions = ["建议先查缺报和主要减量款的可售、库存与权益，再核对下一完整周。",
    "建议对照同档机型的覆盖和其他周窗，核实同门增减能否持续。"];
  return { subjects: [], primary, optional: optional.slice(0, 9), actions };
}

export default { match, args, verify, present };
