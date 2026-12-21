import {explicitModels, hasUnresolvedVariant, modelText, requireInput} from "../study-kit.mjs";
import {checkParticipants} from "../study-participants.mjs";
import {monday} from "./BA-04-verify.mjs";
import {marketName} from "./market-scope.mjs";
import {verify} from "./PI-03-verify.mjs";

const remove = /撤下|撤掉|下架|移除|停卖|撤款|停售|退出|淘汰|单撤|联撤|去掉/u;
const resource = /宣传|推广|投放|渠道分工|物料|展机|样机|素材|授权书|许可|主播|直播|详情页|页面位|安装图|拍摄|预算|档期|排期|脚本|口播|文案/u;
function removesProduct(text, models) {
  if (!remove.test(text)) return false;
  if (/撤款|单撤|联撤|产品线|补位|承接|断档|合并或保留/u.test(text)) return true;
  // A campaign can name the product first, then withdraw a display
  // unit or permission. A distant model is not the object of that verb.
  return modelText(text).split(/[,。;?!]/u).some(part => {
    if (!remove.test(part) || resource.test(part)) return false;
    return /哪款|哪些款|型号|机型|哪些产品|这款|该款|覆盖/u.test(part) ||
      models.some(m=>part.replace(/\s+/gu,"").includes(modelText(m).replace(/\s+/gu,"")));
  });
}
const task = /产品线.{0,10}(?:怎么安排|如何安排|怎样安排|规划|布局|分工|怎么排|如何排|去留|收缩|精简|怎么调整)|(?:型号|系列|机型|各款).{0,6}分工|主销(?:候选|款|型号|[、和与或]|和升级)|负责主销|(?:哪些|哪几|哪一|哪些型号|哪些机型|哪些款|哪|该|要|怎么|如何|是否|可以|需要|应该|先|能|值得).{0,6}(?:补位|合并|保留|替换|退市|换代|上新)|补位.{0,5}(?:方向|方案)|合并或保留|产品组合去留/u;
function match({prompt,models=[]}) {
  const text = prompt.replace(marketName, " ").replace(/(?:价值|需求|战场)(?:名称)?[「“"][^」”"]+[」”"]/gu," ");
  if (/竞品|竞争品牌|对手|价格体系|倒挂|补贴|促销|销量贡献|增长贡献|哪款拖累|新品定义|定义一款|卖点怎么|传播|撤回调价/u.test(text)) return 0;
  if (/主销款/u.test(text) && !/产品线|补位|合并|保留|撤下|分工/u.test(text)) return 0;
  if (removesProduct(text,models)) return 2;
  if (resource.test(text)) return 0;
  if (/产品线.{0,8}撤哪|(?:怎么|怎样|如何)安排产品线/u.test(text)) return 2;
  if (models.length && !/合并|补位|产品线|去留/u.test(text)) return 0;
  if (/配置|功能|卖点|价格|价差|参数|两条渠道|合并渠道|销售额|合并销量/u.test(text) &&
      !/产品线|补位|主销|合并或保留/u.test(text)) return 0;
  return task.test(text) ? 2 : 0;
}

const door = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const duration = /(最近|近|过去|前|各)?(\d+|[零一二两三四五六七八九十]+)(?:个)?(?:业务)?周/gu;
const week = /(?:20)?\d{2}W\d{2}/giu;
const numbers = ["零","一","二","三","四","五","六","七","八","九","十","十一","十二","十三"];
const count = n => /^\d+$/u.test(n) ? Number(n) : numbers.indexOf(n.replace("两","二"));
const compact = value => value.normalize("NFKC").replace(/[「“"][^」”"]*[」”"]|\s+/gu,
  token=>token.trim() ? token : "");

export function periods(text) {
  const spans = [...text.matchAll(duration)];
  const ends = (text.match(week) ?? []).map(w=>w.toUpperCase());
  const weeks = spans.length ? count(spans[0][2]) : ends.length && !/截至|末周/u.test(text) ? 1 : 4;
  requireInput(weeks >= 1 && weeks <= 13 && spans.length <= 2 && spans[0]?.[1] !== "前" &&
    (spans.length < 2 || count(spans[1][2]) === weeks && (spans[1][1] === "前" || ends.length === 2)) &&
    ends.length <= 2 && ends.every(w=>Number.isFinite(monday(w))) &&
    (ends.length < 2 || /对比|比较|对照|相比|对|比/u.test(text.split(week)[1]) &&
      monday(ends[0]) - monday(ends[1]) >= weeks * 604800000) &&
    !/上周|本周|本月|上月|同比|去年|今年|(?<!截)至(?:20)?\d\dW/iu.test(text),
    "请指定一至十三个业务周，按本期、等长对照期的顺序给出不重叠的周窗。");
  return {weeks,...(ends[0] && {week:ends[0]}),...(ends[1] && {compare_week:ends[1]})};
}

const intro = /专家分析|麻烦|请问|我想知道|想知道|帮我|看一下|查一下|看看|看下|查下|查询|检查|核查|核对|梳理|分析|请|看|查|列出|评估|告诉我/u;
const leading = new RegExp("^(?:" + intro.source + "|在|的|专业电商|平台电商|主品牌|品牌)+","u");
const generic = /^(?:全体|全部|所有|全部品牌|本品|自家|我们|我品|同门|我方|授权本品|整个|品类|全品类|本品组合|一个品类的)$/u;
function subject(source, models) {
  const markets = [...source.matchAll(marketName)].map(m => m[1].trim());
  let text = source.replace(marketName," ");
  const brands = [...text.matchAll(/(?:主)?品牌(?:是|为|:)?[「“"]([^」”"]+)[」”"]/gu)].map(m=>m[1].trim());
  text = text.replace(/(?:主)?品牌(?:是|为|:)?[「“"][^」”"]+[」”"]/gu," ");
  // Keep a week-like code inside an identifier intact. A leading period
  // is a filter, not part of the brand in “最近四周容声冰箱”.
  let outside = modelText(text);
  for (const model of models) outside = outside.replaceAll(modelText(model), " ");
  const window = periods(outside);
  if (!models.length) text = text.replace(week," ").replace(duration," ");
  markets.push(...(text.match(door) ?? []));
  text = text.replace(door,"冰箱");
  const message = "请确认一个事实主品牌和目录内的基础市场。不能将店铺、地区、系列或价档条件扩大到整条产品线。";
  text = text.replace(/(?:^|[ ,。;:、]|专业电商|平台电商)([\p{Script=Han}a-zA-Z]+)(?=冰箱|洗衣机|空调|冰柜|电视|彩电|油烟机|电热水器)/gu,
    (all,prefix) => {
      const name = prefix.replace(leading,"");
      if (!name || generic.test(name)) return all;
      requireInput(/^(?:[\p{Script=Han}]{2,8}|[a-zA-Z]{2,14})$/u.test(name) &&
        !/门|渠道|市场|系列|品牌|店|区域|全国|地区|华[东西南北中]|高端|低端|档|价|元|电商|线上|线下|全部|各|只|仅|与|和|或|不|排除|除|别|非|月|周|年|可能|还是|京东|天猫|抖音|自营/u.test(name), message);
      brands.push(name);
      return all.slice(0,-name.length);
    });
  requireInput(!markets.includes("") && new Set(markets).size <= 1 && !brands.includes("") && brands.length <= 1 &&
    !(brands.length && /全体|全部品牌|所有品牌/u.test(text)), message);
  return {text,filters:{...window,...(brands[0] && {brand:brands[0]}),...(markets[0] && {market:markets[0]})}};
}

function named(source, ctx, query) {
  const {models,participants:auth} = ctx;
  const message = "点名移除仅作试算，请先用本次授权全名单确认完整型号、单撤或联撤及渠道，不能直接下架。";
  if (!models.length && !auth) return source;
  requireInput(auth?.question === "PI-03" && auth.version && auth.request?.version === auth.version &&
    auth.request.category_code === ctx.category && auth.members?.length === models.length && models.length &&
    explicitModels(ctx.prompt).length === models.length && !hasUnresolvedVariant(ctx.prompt) &&
    !/取消|撤回|不撤|不要|不下架|不移除|排除|除外|仅看|只看|分别|逐个|依次|改为|换成|合并|保留|实际|执行|立即|马上|直接|或/u.test(source),
    message);
  const joint = auth.request.portfolio_trial;
  const chosen = joint?.remove_skus ?? auth.remove_skus;
  requireInput(Array.isArray(chosen) && Boolean(joint) !== Boolean(auth.remove_skus) &&
    chosen.length === models.length && new Set(chosen).size === models.length && Boolean(joint) === (models.length > 1) &&
    query.weeks === 4 && !query.week && !query.compare_week && auth.roster?.length && auth.weeks?.length === 4,
    message);
  let text = modelText(source);
  requireInput(!text.includes("#"), message);
  for (const m of [...auth.members].sort((a,b)=>b.model.length-a.model.length)) {
    const full = modelText(m.model), brand = modelText(m.brand);
    requireInput(m.role === "own" && full === m.requested && models.includes(full) && chosen.includes(m.sku) &&
      text.split(full).length === 2 &&
      auth.roster.some(r=>r.sku===m.sku && r.brand===m.brand && r.model===m.model), message);
    text = text.replace(brand+full,full).replace(full,"#");
  }
  const group = /(?:一起|同时|联合|一并|一同)?(?:撤下|撤掉|下架|移除|停卖|停售)(?:型号)?#(?:[和与、及,]#)*|#(?:[和与、及,]#)*(?:一起|同时|联合|一并|一同)?(?:撤下|撤掉|下架|移除|停卖|停售)/u;
  const clause = text.match(group)?.[0];
  requireInput(clause && clause.split("#").length === models.length+1 &&
    (!joint || /一起|同时|联合|一并|一同/u.test(clause)) &&
    !remove.test(text.replace(clause,"")), message);
  if (joint) query.portfolio_trial = {remove_skus:[...chosen]};
  return text.replace(clause," ").replace(week," ").replace(duration," ");
}

const words = new RegExp([
  intro,
  /专业电商|平台电商|渠道|冰箱|洗衣机|空调|冰柜|彩电|电视|油烟机|电热水器|REFRIGERATOR|品类|全品类|一个|整个|全体|全部品牌|所有品牌|全部|授权|本品|我品|我方|我们|自家|同门|最新|截至|末周|对比|对照|相比|比较|比|对/,
  /产品线|产品组合|系列|产品|机型|型号|各款|各自|分工|主销|升级|覆盖|布局|补位|合并|保留|上新|换代|替换|退出|淘汰|退市|去留|新增|安排|调整|规划|精简|收缩|方案|候选|优先|方向|顺序|负责|试算|假设|如果|把|考虑/,
  /绝对不能撤|不能撤|能撤|先撤|撤(?=哪)|任务|失掉|少了|缺少|缺|谁来|来|是|将|若|要是|之后|丧失|接替|可否|能否|都会/,
  /价位|价格带|价档|价带|战场|价值|客群|场景|需求|同档|供给|风险|断档|留下|承接|接住|影响|丢掉|丢失|丢|失去|损失|剩下|还能|还有|会不会|可以|适合|是否|应该|值得|打算|如何|怎么|怎样|什么|哪些|哪几|哪个|哪一|哪|谁|需要|应当|现在|目前|先|几|款|有|要|该|还|能|会|的|在|后|和|与|及|或|而|了|吗|呢|里|中|做|排|按|[ ,。!?、:;()]/,
].map(r=>r.source).join("|"),"gu");

function args(ctx) {
  const {category,channel,channels,dimension,prompt} = ctx;
  requireInput(category && !dimension && channel && channels?.length === 1,
    "请明确品类和一个成交渠道，例如专业电商或平台电商。我会按所选本品组合核对分工和去留。");
  const {text,filters} = subject(compact(prompt),ctx.models);
  requireInput(!/不看|排除|剔除|只看|仅看|除了|全渠道|跨渠道|各渠道|指定系列|只算|号店|限定|取消|撤回|执行/u.test(text),
    "请确认实际要看的完整品牌、市场、单一渠道和覆盖条件。");
  const query = {category_code:category,channel,view:"portfolio_plan",...filters};
  const rest = named(text,ctx,query);
  requireInput(!rest.replace(words,""), "请核对产品线的品牌、价档、周窗、市场或点名范围。点名撤款需独立授权。");
  checkParticipants("PI-03",query,ctx);
  return query;
}

function present(data,ctx) {
  const rows = data.report.findings, actions = data.coverage_review.actions;
  const members = ctx.participants?.members ?? [];
  const selected = ctx.participants?.remove_skus?.[0];
  const namedIndex = selected ? actions.findIndex(a=>a.removed[0].sku === selected) : members.length ? 0 : -1;
  const primary = [], optional = [];
  if (namedIndex >= 0) primary.push(rows[namedIndex+2]);
  if (!data.coverage_review.comparable_bands) {
    primary.push(rows[0],rows[1],rows.at(-3),rows.at(-2),rows.at(-1));
    return {subjects:members.map(m=>m.model),primary,optional};
  }
  const one = status => {
    const i = actions.findIndex(a=>a.status === status);
    if (i >= 0 && !primary.includes(rows[i+2])) primary.push(rows[i+2]);
  };
  if (namedIndex < 0) {
    one("protect");
    one("verify");
  }
  primary.push(rows.at(-2));
  if (namedIndex < 0) one("test_swap");
  primary.push(rows[0],rows[1],rows.at(-3),rows.at(-1));
  if (namedIndex < 0) for (const row of rows.slice(2,-3)) {
    if (!primary.includes(row) && optional.length < 9) optional.push(row);
  }
  return {subjects:members.map(m=>m.model),primary,optional};
}

export default {match,args,verify,present};
