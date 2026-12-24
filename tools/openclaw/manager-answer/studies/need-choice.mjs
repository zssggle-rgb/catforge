import { isDeepStrictEqual as same } from "node:util";
import { requireInput, requireKnownScope, scopeText } from "../study-kit.mjs";
import { isChannelList, marketName } from "./market-scope.mjs";
import strategy from "./CS-01.mjs";
import campaign from "./CS-02.mjs";
import script from "./CS-03.mjs";
import { roles } from "./PI-02.mjs";
import portfolio, { periods } from "./PI-03.mjs";
import { verifyChoice } from "./need-choice-verify.mjs";

const express = /(?:改|调|换|调整|重排|优化)(?:一下|主|核心)?卖点|卖点(?:怎么|如何|该|要不要)?(?:改|调|换)|换(?:一)?种讲法|改(?:表达|话术|说法)|怎么讲/u;
const iterate = /迭代(?:现款|产品|机型)?|改款|改(?:造|进)?(?:现款|产品|机型|设计|结构)|换代/u;
const add = /补(?:一款|个|一台)?(?:新款|产品|新品|机型)|补位|(?:上|做|开|开发|定义|推|加)(?:一款|个)?新品/u;
const current = /(?:已有产品|现款|现有产品|本款|这款|现有机型).{0,8}(?:承接|解决|满足|够用)/u;
const line = /全线|全品牌|整个品牌|产品线|全系列|全体本品|所有本品/u;
const switchCue = /还是|或者|需要|应|该|要不要|要改|该改|优先|怎么选|如何取舍|能否|能不能|够不够|是否要/u;
const writing = /分镜|脚本|口播|话术稿|讲解稿/u;
const planning = /宣传方案|传播方案|宣传计划|怎么宣传/u;

// An alternative between actions for the same task, not a collection of
// independent questions and not a lookup of an existing positioning.
export function needChoice(ctx, modules) {
  const text = ctx.prompt.replace(marketName, " ").replace(/\s/gu, "");
  if (!switchCue.test(text) || /竞品策略|竞争品牌|竞争对手策略|近期变化|销量|销售额|市占率|降价|涨价|促销|调价|改款后|调整后|复盘|效果如何/u.test(text)) return;
  const goals = [express, iterate, add, current].filter(re => re.test(text));
  if (goals.length < 2 || !/还是|或者|取舍|同一|能否|能不能|现款|优先|有没有必要/u.test(text)) return;
  if (!goals.includes(express) && !goals.includes(current) && !/还是|或者|取舍|同一|同题/u.test(text)) return;
  const whole = !ctx.models.length && line.test(text);
  const id = whole ? "PI-03" : "CS-01";
  if (modules.get(id) !== (whole ? portfolio : strategy)) return;
  const outside = ctx.prompt.replace(marketName," ").replace(label," ").replace(band," ");
  const choiceChannels = Object.freeze(ctx.channels.filter(channel => outside.includes(channel)));
  return { id, adapter, priority: 2, choiceChannels };
}

const label = /(?:主)?品牌\s*[是为：:]?\s*[「“"]([^」”"]+)[」”"]/gu;
const door = /(?:单门与两门|多门|三门|对开门)冰箱/gu;
const task = /(?:需求键|任务键|需求编码)?\s*[「“"]?((?:task|concern):[a-zA-Z0-9_./-]+)[」”"]?/gu;
const band = /(?:价带|价格带|价档)\s*[是为：:]?\s*[「“"]([^」”"]+)[」”"]/gu;
const windowWords = /(?<![A-Z0-9-])(?:20)?\d\dW\d\d(?![A-Z0-9-])|(?:最近|近|过去|前|各)?(?:[零一二两三四五六七八九十]+|\d+)(?:个)?(?:业务)?周/giu;
const dimensions = /(机身|整机|柜位|橱柜|柜体|预留位?|开口)的?净?([宽深厚])度?(不超过|不能超过|不得超过|最多|最大为?|上限为?|≤|为|仅|只有)?(\d+(?:\.\d+)?)(厘米|毫米|mm|cm)(以内|以下)?/giu;
const drawer = /(?:开门)?90(?:度|°)(?:开门)?(?:时|能|可|要|须|需|可以|要求)*(?:完整|全部|整只|整个)(?:取出|拿出|抽出|拉出)抽屉/gu;
const words = new RegExp([
  /请问|请|专家分析|麻烦|帮我|看看|核查|核对|要不要|是否|针对|面向|面对|聚焦|围绕|解决|需求|条件|同一项?|消费|已有|现有|够不够|满足|承接|够用|能否|能不能|适合|担心|选购问题|问题|编号|Q[1-9]\d*/,
  /专业电商|平台电商|成交渠道|渠道|品类|冰箱|产品线|全线|全品牌|整个品牌|全系列|全体|所有|产品|布局|本品|我品|我方|我司|自家|我们|本款|这款|这台|现款|机型|型号|竞品|对标款?|对手|参考|对照|比较|相比|对比|作为|跟|同档|截至|末周|最新/,
  /调整|换一种讲法|换种讲法|改进|改造|改款|迭代|换代|卖点|核心|主|利益点|表达|话术|说法|设计|结构|讲法|补位|新品|新款|开发|验证|已有|方案|同门|优先|应该|需要|应|该|建议|要|还是|或者|如何|怎么|什么|取舍|一个|一款|一台|一项|先|是否|有|必须|想|看|比|补|改|换|调|上|做|开|推|加|讲|个|在|也|是|与|和|及|把|对|拿|按|给|为|能|的|了|吗|呢|[，,。.!?、：:；;（）()\s]/,
  /家庭|场景|用户|客群|消费者|关心|关注|齐平|嵌装|防|希望|不想|怕|经常|对于|食材|不同|之间|相互|互相|易|要求|同时|时|能|需|要|须|实际/,
].map(r => r.source).join("|"),"gu");

function filters(ctx) {
  let text = ctx.prompt;
  if (writing.test(text) || planning.test(text)) {
    for (const clause of text.split(/[，,。！？!?；;]/u)) {
      if (!/许可|授权|使用权|权属|素材|用途|拍摄|实拍|投放/u.test(clause)) continue;
      requireInput(!/专业电商|平台电商|基础市场|品牌「|价带「|需求键|任务键|\d{2}W\d{2}/iu.test(clause),
        "请把成交范围和物料许可分开说明。不能把限渠道的物料当作已获通用许可。");
    }
  }
  function take(pattern, column = 1) {
    const matches = [...text.matchAll(pattern)];
    requireInput(matches.length <= 1, "请只核对一个品牌、市场、价带和共用任务。");
    text = text.replace(pattern," ");
    return matches[0]?.[column].trim();
  }
  const named = take(marketName), brand = take(label), tier = take(band);
  const simple = take(door, 0), need = take(task);
  requireInput([named,brand,tier].every(name=>name===undefined || name && !isChannelList(name)),
    "请核对完整登记名。成交渠道请单独指定，不能用作市场、品牌或价档。");
  requireInput(!(named && simple) && ctx.channels.length <= 1 && !/除外|排除|只做|不做新品|不考虑|不用改|撤款|撤掉机型|试算|移除|淘汰|下架产品|华[南北东西中]|旗舰店|专营店|全渠道|其他渠道|预算|高端|元以内/u.test(text),
    "请保留一项需求和一个交易范围。联合判断不能代为撤款或排除其他现款。");
  const market = named ?? simple;
  // A week-like sequence in the selected model or a registered label
  // must not set a sales window. A span is distinct from an ordinal week.
  const outside = scopeText(text,ctx.models);
  requireInput(!/第[零一二两三四五六七八九十\d]+(?:个)?(?:业务)?周|(?<!\d)W\d{1,2}/u.test(outside) &&
    !(/最新|本期|当周/u.test(outside) && /\d\dW\d\d/u.test(outside)),
    "请给出含年份的完整业务周码（如 26W03），或单独查询最新一周。");
  requireInput(!(brand || tier || outside.match(windowWords)) || market, "品牌、周窗和价带须与一个基础市场一起指定。");
  requireInput(!market || ctx.channel, "请指定专业电商或平台电商，按同渠道复核全线。");
  const window = periods(outside);
  text = text.replace(windowWords," ").replace(/(?:专业|平台)电商/gu," ");
  const choice = { ...window, ...(brand && { brand }), ...(market && {market}),
    ...(tier && {band:tier}), ...(need && {need}) };
  return { text, choice };
}

function measure(request, choice) {
  const conditions = [];
  const rest = request.replace(dimensions, (_,subject,axis,limit,value,u,after) => {
    const unit = /cm|厘米/iu.test(u) ? "cm" : "mm";
    requireInput(Number(value) > 0 && !choice.opening && !conditions.length, "请给出一个正数尺寸及其量法。");
    if (/机身|整机/u.test(subject)) {
      requireInput((limit || after) && !/^(?:为|仅|只有)$/u.test(limit ?? ""),
        "请明确机身上限和单位，不能把名义尺寸当作上限。");
      conditions.push({ metric:axis === "宽" ? "body_width" : "body_depth", maximum:value, unit });
    } else {
      requireInput(axis !== "厚", "请说明柜位净宽或净深。");
      choice.opening = {axis,value,unit};
    }
    return " ";
  }).replace(drawer, () => {
    requireInput(!conditions.some(c => c.metric === "drawer_removal_90"),"请只核对一个取屉条件。");
    conditions.push({metric:"drawer_removal_90"});
    return " ";
  });
  requireInput(!/柜位|机身|橱柜(?!齐平)|厘米|毫米|取屉|门体|开门|抽屉|散热|角度|开口|净宽|净深/u.test(rest),
    "请区分柜位净宽、机身上限和开门取屉要求。例如机身宽不超过70厘米，或开门90°完整取出抽屉。");
  return {rest, conditions};
}

// Remove only self-contained research clauses. Never extract a positive
// licence token from a sentence or discard the text after a grant.
function mediaRequest(request, pair) {
  const decision = new RegExp([express,iterate,add].map(x=>x.source).join("|"),"gu");
  return request.split(/([，,。！？!?；;])/u).map(part=>{
    if (/^冰箱$/u.test(part)) return "";
    if (pair.competitor && part.includes(pair.competitor) &&
      /^(?:参考|对标款?|竞品|对手|做对标款?|做对照)$/u.test(part.replace(pair.competitor,""))) return "";
    if ([express,iterate,add].some(x=>x.test(part)) &&
        !part.replace(decision,"").replace(/应该|要不要|优先|应|要|该|、|还是|或者|\s/gu,"")) return "";
    return part.replace(/^另(?=写|拟|出|做|给)/u,"");
  }).join("");
}

function args(ctx) {
  const {models,category,channel} = ctx;
  if (ctx.question === "CS-01") requireInput(models.length > 0 && models.length <= 2,
    "要验证哪种使用条件，现有哪款产品？请给出品类和型号。我先核现款。若看全线，请补品牌、基础市场、需求键和成交渠道。");
  const {text,choice} = filters(ctx);
  if (ctx.question === "PI-03") {
    requireInput(category && choice.brand && choice.need && choice.market && channel && !ctx.dimension,
      "全线请给出品类、品牌「登记名」、基础市场「登记名」、本版需求键和一个成交渠道。单款题号不能代表全线。");
    requireInput(!/Q\d/iu.test(text),"请用通用需求键，不能用单款题号核全线。");
    requireKnownScope(scopeText(text, []), words);
    const {need,band,...scope} = choice;
    return {view:"portfolio_plan",category_code:category,channel,...scope,line_need:need,...(band && {line_band:band})};
  }
  requireInput(!category || category === "REFRIGERATOR","本次联合判断先核冰箱。");
  const peers = text.match(/对标|参考|竞品|对手/gu) ?? [];
  requireInput(!peers.length || peers.length === 1 && models.length === 2,
    "请分别点名一款现款和一款对标款。只核现款时可省去对标。");
  requireInput(models.length === 1 || /对标|参考|竞品|对手|对照|我品|本品|与.+比|跟.+比/u.test(text),
    "请分别指明现款与对标款，不根据排列顺序猜角色。");
  const pair = models.length === 2 ? roles(text,models) : {own:models[0]};
  const {rest,conditions} = measure(text.replace(/\s/gu,""), choice);
  const action = rest.replace(/(?:针对)?同一项?(?:消费)?需求|已有产品能否解决/gu," ")
    .replace(/(?:想|希望)?让冰箱(?:和|与)(?=橱柜齐平)/gu,"");
  const use = writing.test(rest) ? script : planning.test(rest) ? campaign : strategy;
  const prompt = use === strategy ? action.replace(/(?:还是|或者)(?=应|要|该|改|调|补|换|迭代|上|做|开发|推|加)/gu," ") :
    mediaRequest(action,pair);
  const scoped = use.args({ ...ctx, prompt, models:[pair.own], channels:[], dates:[], dimension:undefined });
  const focus = scoped.message_focus;
  requireInput(scoped.focus_need || choice.need || focus.topics.length || conditions.length || choice.opening,
    "请给出同一任务或本款选购问题编号，例如小厨房齐平嵌装、食材串味或 Q1。");
  if (scoped.campaign_brief) choice.campaign = scoped.campaign_brief;
  if (scoped.script_brief) choice.script = scoped.script_brief;
  let checked = scopeText(rest,models).replace(/让冰箱(?:和|与)(?=橱柜齐平)|齐平嵌装/gu," ");
  for (const term of [...focus.terms,focus.audience].filter(Boolean)) checked = checked.replaceAll(term," ");
  if (use !== strategy) {
    // Check the entire residual clause. A channel word cannot shield a
    // second audience, region or unsupported hard constraint.
    if (choice.script) checked = checked.replace(/[AU][1-9]\d*/gu," ");
    if (choice.campaign?.channels.some(c=>c.availability === "unknown"))
      checked = checked.replace(/(?:还|尚)?(?:待|未)确认/gu," ");
    checked = checked.replace(/宣传|传播|计划|另|附|写|拟|出|短视频|商品详情页|详情页|门店|导购|口播|脚本|分镜|直播间?|旁白|讲解稿|许可|授权|样机|展机|同款|安装图|素材|资料|核对表|目标|完成|记住|复述|带条件咨询|有效咨询|合格咨询|可用|可使用|但|已|暂时|未|没有|不能使用|不能用|撤回|撤下|撤走|过期|失效|待定|待核|审批|确认|批准/gu," ");
  }
  requireKnownScope(checked,words);
  return {sku:pair.own, lookup:"model", profile_type:"message_strategy", ...category && {category_code:category},
    ...channel && {channel}, ...pair.competitor && {competitor:pair.competitor}, ...conditions.length && {conditions},
    ...scoped.focus_need && {focus_need:scoped.focus_need}, message_focus:focus, need_choice:choice};
}

function verify(data, ctx) {
  const {version,...request} = ctx.args;
  if (!same(args(ctx),request)) throw Error("原问的对象或任务与回执不一致。");
  return verifyChoice(data,ctx.args);
}

function present(data) {
  const s = data.strategy;
  return {subjects:s ? [s.product.model,...s.competitor ? [s.competitor.model] : []] : [],
    primary:data.report.findings,
    actions:["建议先核现款及同任务下的替代款。","建议在改款前复测限制和原有任务。"]};
}

const adapter = {args,verify,present};
