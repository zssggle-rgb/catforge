import { requireInput } from "../study-kit.mjs";
import { monday, verify as verifyDemand } from "./CI-03-verify.mjs";
import { wantsCoverage } from "./demand-coverage.mjs";
import { verifyCoverage } from "./demand-coverage-verify.mjs";

const adjacent = /这款|这台|单款|单品|我品|我方|自家|我们|本品|布局|补位|空缺|缺口|机会|竞品|对手|竞争|战场|价带|产品价值地图|宣传|文案|脚本|为什么买|购买原因|满意度|用户评价|新品|应该开发/u;
const map = /消费者洞察|消费者地图|需求地图|需求图谱|需求组合|消费洞察地图|消费需求地图|需求分组|需求组|客群地图|场景地图/u;
const demand = /需求|消费群体|消费人群|客群|人群|场景|关注点|用户任务|这组|两组|task:|concern:/u;
const business = /规模|市场空间|多大|多[少大]生意|销量|销额|销售额|量额|成交|卖了多少|谁在满足|哪些品牌|重叠|重合|交集|并集|去重|多覆盖|新增覆盖|偏好|关注哪些|谁在覆盖/u;
const marketName = /(?:基础市场|细分市场|市场)\s*[是为：:]?\s*[「“"][^」”"]+[」”"]/gu;

function match({ prompt, models }) {
  const topic = prompt.replace(marketName, " ");
  if (!models.length && wantsCoverage(prompt)) return 2;
  if (models.length || adjacent.test(topic)) return 0;
  return map.test(topic) || (demand.test(topic) && business.test(topic)) ? 2 : 0;
}

const weeksRE = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const endRE = /(?:20)?\d{2}W\d{2}/giu;
const weekNames = "零 一 二 三 四 五 六 七 八 九 十 十一 十二 十三".split(" ");
function period(text) {
  const spans = [...text.matchAll(weeksRE)];
  const number = word => /^\d+$/u.test(word) ? Number(word) : weekNames.indexOf(word.replace("两", "二"));
  const weeks = spans.length ? number(spans[0][2]) : 1;
  const ends = (text.match(endRE) ?? []).map(w => w.toUpperCase());
  requireInput(weeks >= 1 && weeks <= 13 && spans.length <= 2 && spans[0]?.[1] !== "前" &&
    (spans.length < 2 || (number(spans[1][2]) === weeks && (spans[1][1] === "前" || ends.length === 2))) &&
    ends.length <= 2 && ends.every(w => Number.isFinite(monday(w))) &&
    (ends.length !== 2 || (/对比|相比|比较|对照|vs/iu.test(text.split(endRE)[1]) &&
      monday(ends[0]) - monday(ends[1]) >= weeks * 604800000)),
  "请给出一至十三个业务周。本期末周在前，对比期等长且不重叠。");
  return {weeks, ...(ends[0] && {week: ends[0]}), ...(ends[1] && {compare_week: ends[1]})};
}

const words = new RegExp([
  /专家分析|请问|麻烦|帮我|给我|我想|先看|重点看|想知道|了解|看一下|看看|看下|查询|查一下|梳理|展示|列出|分析|介绍|说明|比较|对照|对比|截至|最新|现在|目前|一下|请|看/,
  /电热水器|油烟机|洗衣机|冰箱|冰柜|空调|彩电|电视|品类|全图|全品类|全量|整个|所有|全部|分渠道|各渠道|分列/,
  /消费者|消费|顾客|用户|客户|家庭|客群|人群|群体|洞察|地图|图谱|选购问题|问题|场景|使用|任务|组合|需求|组别|分组|组|关注点|关注|因素|偏好|价值|回应|品牌|产品|机型|型号/,
  /市场空间|市场|空间|生意|盘子|规模|销量|销额|销售额|量额|成交量|成交额|成交|份额|占比|占多少|卖了多少|金额|数量|排名|排行|排序|最大|最多|最高|首位|第一|靠前|优先|领先|高|大/,
  /重叠|重合|交集|并集|共同|独有|去重后?|合在一起|合起来|新增覆盖|多覆盖|合计|有哪些|包含|涉及|产生|形成|达到|对应|关联|满足|覆盖|支持|支撑|提供|解决|承接|分别|各自|不同|同一|之间|相比|vs|VS/,
  /哪些|哪几|哪类|什么样|什么|多少|多大|怎样|如何|怎么|哪个|哪|几个|几|种|类|款|个|一张|两|两个|各|谁|它们|这些|这些组|一起|已经|来|已|有|还|在|里|中|下|跟|和|与|及|对|上|按|的|了|吗|呢|都|是|能|看|做|到|也|[，,。.!！、？?：:；;（）()\s]/,
].map(r => r.source).join("|"), "gu");

const dimension = {场景: "scene", 客群: "audience", 人群: "audience", 消费群体: "audience", 关注点: "concern", 价值: "value"};
const slot = /(?:需求组|分组|任务|场景|客群|人群|消费群体|关注点|价值)?[为是：:]?[“「"]([^”」"]{1,128})[”」"]/gu;
const scopeHint = "请指定一个品类。点名时用引号标出一至两个需求组、或注明场景和客群全名。不能按品牌或部分机型筛选。";

function ranking(text, restricted) {
  const axes = new Set([...text.matchAll(/客群|人群|消费群体|场景|关注点/gu)].map(m => dimension[m[0]]));
  if (!axes.size) return;
  const explicit = /(?:按|哪些|哪类|哪个|哪种|各|每个|不同)(?:消费)?(?:客群|人群|群体|场景|关注点)|(?:客群|人群|群体|场景|关注点)的?(?:成交|量额|销量|销额|销售额|排行|排名)/u.test(text);
  if (/需求|选购问题|任务/u.test(text) && (!explicit || /产生什么需求|关注哪些因素/u.test(text))) return;
  requireInput(axes.size === 1 && !restricted && !/哪些需求|哪类需求|各需求|哪种需求/u.test(text),
    "请分别按客群、场景或关注点中的一项看排名。要查同一选购问题下的组合，请用引号标出具体条件。");
  return [...axes][0];
}

function args({prompt, category, channels = [], channel, models, dimension: size}) {
  requireInput(category && !models.length && !size, scopeHint);
  if (wantsCoverage(prompt)) {
    const text = prompt.normalize("NFKC").replace(/\s+/gu, "");
    const time = period(text);
    const named = text.match(/专业电商|平台电商/gu) ?? [];
    const rest = text.replace(endRE, " ").replace(weeksRE, " ")
      .replace(/(?:只看|仅看)?(?:专业电商|平台电商)(?:渠道)?|按渠道分别|分渠道|各渠道|按渠道|本期|当周/gu, " ")
      .replace(/我们(?:的)?|我品|我方|本品|自家|对方|竞争对手|对手|竞品|被|由|占据|占了|占着|接住|承接|已在卖|在卖|只有|仅有|有了/gu, " ");
    requireInput(named.length <= 1 && channels.length === named.length && channel === named[0] &&
      !(channel && /分渠道|各渠道|按渠道/u.test(text)) &&
      !/合计|汇总|相加|合起来|加起来|全渠道|跨渠道|对比|比较|相比|份额|占比|按销量|按成交量|按品牌|只看(?!专业电商|平台电商)/u.test(text)
      && !time.compare_week && (text.match(weeksRE) ?? []).length <= 1 && !rest.replace(words, ""),
    "请按完整品类看同题需求，渠道分列或只点名一个，不能合计或另限品牌、市场、价带和机型。");
    return {category_code: category, view: "demand_coverage", limit: 5, ...time, ...(channel && {channel})};
  }
  requireInput(!channel && !channels.length && !/全渠道|跨渠道|合并渠道|电商|门店|线上|线下/u.test(prompt) &&
    !(/渠道/u.test(prompt) && /合计|合起来|总计|汇总|相加/u.test(prompt)),
    "需求地图按已发布的渠道分列，不合计。请确认是否按各渠道分别查看。");
  requireInput(!/排除|剔除|不看|不要|除了|以外|仅限|限于|品牌\s*[为是：:]?\s*[“「"]/u.test(prompt) &&
    prompt.replace(marketName, "") === prompt, scopeHint);
  const groups = [], filters = {};
  let text = prompt.replace(/\s+/gu, "").replace(slot, (token, name) => {
    const field = Object.keys(dimension).find(label => token.startsWith(label));
    if (field) {
      requireInput(!filters[dimension[field]], scopeHint);
      filters[dimension[field]] = name;
    } else {
      requireInput(!Object.keys(filters).length || /^(?:需求组|分组|任务)/u.test(token), scopeHint);
      groups.push(name);
    }
    return " ";
  });
  const time = period(text);
  text = text.replace(endRE, " ").replace(weeksRE, " ");
  const plain = text.match(/(?:冰箱|洗衣机|冰柜|空调|彩电|电视|电热水器|油烟机|品类|，|,|^)(?:的|里|中)?(?:请看|看看|看)?([\p{Script=Han}]{2,16})这组/u);
  if (plain) {
    requireInput(!/排除|剔除|不看|不要|除了|只看|仅看|与|和|及|的|对比|限定|渠道|品牌|上周|去年/u.test(plain[1]), scopeHint);
    groups.push(plain[1]);
    text = text.replace(plain[1] + "这组", " ");
  }
  requireInput(!text.replace(words, "") && groups.length <= 2 && new Set(groups).size === groups.length &&
    (!/合计|合起来|合在一起|多覆盖|新增覆盖/u.test(text) || groups.length === 2) &&
    (!/两组|这两|两者|前者|后者/u.test(text) || groups.length === 2 || /哪两组/u.test(text)), scopeHint);
  const units = /销量|成交量|量额|卖了多少/u.test(text);
  const amount = /销额|销售额|成交额|金额|量额/u.test(text);
  const metric = units === amount ? "both" : units ? "units" : "revenue";
  const first = groups[0];
  const axis = ranking(text, first || Object.keys(filters).length);
  const selection = first ? (/^(?:task|concern):.+/u.test(first) ? {group: first} : {group_name: first}) : {};
  return {category_code: category, view: "demand", limit: 5, ...time, ...(metric !== "both" && {metric}), ...selection,
    ...(axis && {rank_dimension: axis}), ...(groups[1] && {compare_group: groups[1]}),
    ...(Object.keys(filters).length && {path_filter: filters})};
}

function verify(data, ctx) {
  return ctx.args.view === "demand_coverage" ? verifyCoverage(data, ctx.args) : verifyDemand(data, ctx);
}

function present(data, ctx) {
  verify(data, ctx);
  const rows = data.report.findings;
  if (ctx.args.view === "demand_coverage") {
    const count = data.consumer_map.channels.length;
    return {subjects: [], primary: [...rows.slice(0, count + 1), rows.at(-1)], optional: [rows[count + 1]],
      actions: ["建议先核对主力款同一选购问题的客群、场景和厂家引文。",
        "建议先补本品缺失的成交记录和价带依据，再判断同档覆盖。"]};
  }
  if (!data.insights) return {subjects: [], primary: rows.slice(0, 3), optional: rows.slice(3, 6)};
  const hasExample = ctx.args.rank_dimension ? data.insights.dimension_focus :
    data.insights.path_coverage.some(t => t.example);
  const must = hasExample ? 4 : 3;
  const extras = rows.slice(must);
  const named = ctx.args.group || ctx.args.group_name || ctx.args.path_filter;
  return {subjects: [], primary: [...rows.slice(1, must), ...(named ? extras : [])],
    optional: named ? [] : extras.slice(0, 3),
    actions: ["建议从代表机型回看同一选购问题的客群、场景、选择标准和直接回应。",
      "建议先核对重叠款和未归组记录，再比较各渠道新增覆盖。"]};
}

export default { match, args, verify, present };
