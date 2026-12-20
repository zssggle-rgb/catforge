import { requireInput } from "../study-kit.mjs";
import { monday } from "./CI-03-verify.mjs";
import { verify } from "./PR-04-verify.mjs";
import { wantsCoverage } from "./demand-coverage.mjs";

const adjacent = /合并|保留|淘汰|撤掉|移除|停售|退市|下架|上新|新品|新款|补位|改款|开发|策略|涨价|调价|定价|价格体系|倒挂|份额|战场|优势|短板|竞争力|传播|为什么买|谁在买|贡献|拖累|增长|下降|增量|卖点调整/u;
const market = /(?:基础市场|细分市场|市场)\s*[是为：:]?\s*[「“"][^」”"]+[」”"]/gu;
const own = /我方|我品|本品|我们|自家|咱们|自己的产品/u;
const supply = /布局|缺位|空缺|缺口|空白|覆盖|承接|接[得不]?住|回应|满足|缺(?:哪些|哪类|什么)?产品|没(?:有)?(?:产品|合适|做)/u;
const overlap = /定位.{0,5}(?:重叠|重复|重合|相同|一样|撞车)|(?:重合|重复|重叠).{0,3}定位|同档.{0,8}(?:重叠|重复|重合|独有)|(?:本品|我品|自家|我们|我方|咱们).{0,9}(?:重叠|重复|重合)/u;

function match({prompt, models}) {
  const topic = prompt.replace(market, " ");
  if (models.length || adjacent.test(topic) || wantsCoverage(prompt)) return 0;
  if (overlap.test(topic) || /产品布局|布局表|价值覆盖与空缺|同档本品|本品同档|各(?:系列|价位|价带).{0,8}价值组合/u.test(topic)) return 2;
  if (/需求/u.test(topic) && /(?:只有|仅有?)竞品|竞品有.{0,5}(?:我们|我方|本品|自家)没|缺合适的?产品/u.test(topic)) return 2;
  if (supply.test(topic) && (own.test(topic) || /价值需求|需求缺口|产品缺口|产品空缺|没有产品覆盖|竞品有|仅竞品/u.test(topic))) return 2;
  return 0;
}

const week = /(?:20)?\d{2}W\d{2}/giu;
const words = new RegExp([
  /专家分析|麻烦|请问|请|帮我|我想知道|想知道|看一下|查一下|看看|看下|查询|展示|列出|梳理|分析|比较|对照|查|看|告诉我/,
  /冰箱|冰柜|空调|洗衣机|电视|彩电|电热水器|油烟机|品类|全品类|整个|全部|所有|授权|范围|专业电商|平台电商|渠道|最新|业务周|最近一周|近一周|近1周|一周|本期|目前|现在|当周|截至/,
  /我方|我们|咱们|自家|自己的产品|本品|我品|同档|参考款|竞品|竞争对手|对手|同价位|各系列|系列|各价位|价位|价带|价格带|档位|同一|不同|已有|已经|只有|仅有|仅|市场|本款|各自|在售|在卖|有卖|成交记录|记录/,
  /产品线|产品|价值|需求|方案|技术|选择标准|组合|布局表|布局|定位|人群|客群|选购问题|同题|直接|覆盖表|覆盖|承接|接住|回应|满足|提供|支持|缺口|缺位|空缺|空白|薄弱|合适|适合|不足|缺失|缺|重复|重合|重叠|撞车|一样|相同|独有|共同|还有|做|能不能/,
  /优先|核查|待核|补证|先查|资料|数据|原文|证据|登记|确认|不全|部分|清单|成员|机型|型号|对比|情况|明细|分别|销售额|销额|销量|去重|成交额|成交量|成交|生意|规模|对应|有多大|多大|多少/,
  /接得住|接不住|接|存在|互相|一个|一款|不了|到|哪款|需要补|逐款/,
  /哪些|哪个|哪里|哪几|哪类|什么|几种|几款|几|款|怎样|如何|怎么样|怎么|是否|还是|以及|没有|没|还|未|有|了|在|从|与|和|及|上|中|的|里|各|而|但|能|要|只|是|都|让|按|吗|呢|下|[\s,。.!?、:;()]/,
].map(p => p.source).join("|"), "gu");

function args({prompt, models, category, channel, channels = [], dimension}) {
  requireInput(category && !models.length, "请明确产品布局的品类和一个成交渠道。");
  requireInput(channel && channels.length === 1 && !/各渠道|分渠道|所有渠道|跨渠道|全渠道|两渠道|合计渠道/u.test(prompt),
    "请指定一个成交渠道，例如专业电商或平台电商。两条渠道须分别核查。");
  const text = prompt.normalize("NFKC");
  const periods = (text.match(week) ?? []).map(s => s.toUpperCase());
  requireInput(periods.length <= 1 && periods.every(p => Number.isFinite(monday(p))) &&
    !/上周|本周|去年|今年|本月|月度|季度|同比|环比|上期|对比期|每周|过去|多周|连续/u.test(text) &&
    !(periods.length && /最新|最近|近[一1]周|一周|本期|当周/u.test(text)),
    "产品布局一次只核一个业务周，请指定单周，例如 26W50，或使用最新周。");
  const tail = text.replace(week, "").replace(words, "");
  requireInput(!dimension && !tail && !/排除|只看|仅看|不含|除了|只算|按品牌|型号为|周对比|合计|排名|排行/u.test(text),
    "此处按完整授权品类核查本品。不能另限品牌、市场、某档、系列、具体需求或规格，请确认查询范围。");
  const section = overlap.test(text) && !/缺位|空缺|缺口|未覆盖/u.test(text) ? "overlaps" :
    /成员|清单|登记|原文|各系列|各价位|逐款/u.test(text) ? "members" : "coverage";
  return {category_code: category, view: "layout", layout_insights: true, channel, section,
    ...(periods.length && {week: periods[0]})};
}

function present(data, ctx) {
  const rows = data.report.findings, section = ctx.args.section;
  const names = ["同档判断", "逐款去重的成交", "优先核查", "可能改判", "先补哪些资料",
    "已有回应", "未分档本品", "未分档实例", "待查的选购问题", "本品定位对照"];
  if (section === "overlaps") names.unshift("本品定位对照");
  if (section === "members") names.unshift("成员明细");
  const primary = [], optional = [];
  const bytes = items => Buffer.byteLength(JSON.stringify(items.map(row => [row.label, row.detail])));
  for (const label of new Set(names)) {
    const row = rows.find(r => r.label === label);
    if (row && primary.length < 9 && bytes([...primary, row]) < 14000) primary.push(row);
  }
  for (const row of rows) {
    if (!primary.includes(row) && optional.length < 5 && bytes([row]) < 1500) optional.push(row);
  }
  return {subjects: [], primary, optional,
    actions: [data.report.focus, "建议核对同一选择标准下的厂家原文，补齐资料后再判断覆盖。"]};
}

export default {match, args, verify, present};
