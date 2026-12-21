import { requireInput } from "./study-kit.mjs";
import { marketName } from "./studies/market-scope.mjs";

// Every removed span is an explicit goal. Everything else must be accounted
// for by the original brand, category, channel, market and window parsers.
const goals = {
  market: /(?:市场|大盘)(?:的)?(?:变化|变动|波动|收缩|增长|变了)?[，,]?(?:对(?:我们|我方|这个|该|本)?品牌(?:的)?影响(?:有多大|多大|是多少|多少|如何|大吗)|(?:如何|怎么)影响(?:我们|我方|该|本)?品牌)/u,
  performance: /(?:品牌)?(?:销售额|销额|销量|量额|业绩)(?:在|出现)?(?:下跌|下降|下滑|减少|走低|跌|降|掉)(?:了)?(?:\d+(?:\.\d+)?[%％])?/u,
  priority: /(?:哪几?款|哪一款|哪些款|哪些机型|哪个型号|谁)(?:要|该|需要|应该)?(?:优先|先)(?:处理|查|核查|看|关注)|(?:要|该|需要|应该)?(?:优先|先)(?:处理|查|核查|看|关注)(?:哪几?款|哪一款|哪些款|哪些机型|哪个型号|谁)/u,
  stop: /(?:先)?(?:不要|不用|不做|不考虑|别)(?:再|马上)?(?:发券|做活动|做促销|活动|促销)/u,
  order: /(?:做活动|做促销|活动|发券|用券|促销|活动价)?(?:后)?(?:会不会|是否|会|有没有|可能)?(?:破坏|影响|打乱|打破|冲击|扰乱)(?:了)?(?:同门|同品牌|相邻型号|兄弟款)?(?:的)?(?:价序|价格体系|价格梯度)|(?:做活动|活动|发券|促销)(?:后)?(?:同门)?(?:会不会|是否|会)(?:让同门|造成|导致)?(?:价格)?倒挂|同门价序(?:会不会|是否|会)(?:被)?(?:破坏|反转|倒挂)/u,
  action: /(?:要不要|需不需要|是不是要|该不该|是否(?:需要|应该|要)?|该|值得|能否|需要)(?:现在|马上|立即|先|直接)?(?:发券|上券|做活动|做促销|搞促销|促销|做价格促销)|(?:马上|立即)?(?:发券|做活动|做促销)(?:合适|可以|行|有用|有必要)吗/u,
  units: /(?:优先|先)?保(?:住)?(?:销量|量)|按销量/u,
  revenue: /(?:优先|先)?保(?:住)?(?:销售额|销额|额)|按(?:销售额|销额)/u,
  trial: /(?:明确)?(?:试算|模拟|代入)(?:促销|活动|优惠|发券|价序)?/u,
};
const matches = new RegExp(Object.values(goals).map(r => "(?:" + r.source + ")").join("|"), "gu");
const dates = /(?:20)?\d{2}W\d{2}\s*(?:对比|比|对|vs)\s*(?:20)?\d{2}W\d{2}/giu;
const namedImpact = /(?:市场|大盘)(?:变化|变动|波动|收缩)?对([\p{Script=Han}A-Za-z0-9-]{2,20}(?:冰箱|洗衣机|空调|电视|冰柜))(?:品牌)?(?:的)?影响(?:有多大|多大|是多少|多少|如何|大吗)/u;
const duration = /(?:做)?([0-9一二两三四五六七八九十]+)(?:个)?(?:业务)?周(?:的)?(?:活动|促销|发券)/gu;
const activity = term => term.endsWith("发券") ? "发券" : "做活动";
const message = "请明确要复盘的一个事实主品牌和品类，可指定一个成交渠道和业务周。活动需另核参加款、对照款和优惠条件。";

export function reviewIntent(ctx) {
  const text = ctx.prompt.replace(marketName, " ").replace(duration, activity);
  if (/客服|话术|怎么回复|什么意思|如何解释|顾客问|客户问|原话|转述|翻译|引用|[「」“”"]|活动效果|已发券|上次活动|上次促销/u.test(text)) return false;
  const impact = goals.market.test(text) || namedImpact.test(text), first = goals.priority.test(text);
  const offer = goals.action.test(text) || goals.order.test(text) || goals.stop.test(text);
  return impact || (first || goals.performance.test(text)) && offer || first && goals.performance.test(text);
}

function parse(ctx, adapter) {
  requireInput(ctx.category && !ctx.models.length && !ctx.dimension, message);
  const quoted = [];
  requireInput(!/[\u0000-\u0008]/u.test(ctx.prompt), message);
  const masked = ctx.prompt.replace(marketName, original => { quoted.push(original); return "\0"; });
  const channels = ctx.channels.filter(c => masked.includes(c));
  const channel = channels[0];
  const objectives = [];
  const durations = [...masked.matchAll(duration)];
  requireInput(durations.length <= 1 && durations.every(d=>/^[1-4一二两三四]$/u.test(d[1]) &&
    !/(?:近|前|过去)$/u.test(masked.slice(0,d.index))), "请分别说明复盘周窗与一次活动的一至四周周期。");
  const normalized = masked.replace(duration,activity).replace(namedImpact,"$1市场变化对品牌影响多大");
  const rest = normalized.replace(matches, raw => {
    const kind = Object.keys(goals).find(k => goals[k].exec(raw)?.[0] === raw);
    objectives.push(kind);
    return " ";
  });
  const has = kind => objectives.includes(kind);
  requireInput(channels.length <= 1 && quoted.length <= 1 && !(has("units") && has("revenue")) &&
    !((has("action") || has("trial") || has("order")) && has("stop")) &&
    !/不看|不要|不用|取消|试价|降价|优惠|券|[折元%％]|活动|促销|对手|发放|战场|预算|渠道合计|额外|门店|仓库|独立|品牌地位|规模|多少|排名|全国|[年月季]|市场份额/u.test(rest),
  "请分开确认经营复盘、独立目标和活动假设，不能忽略额外限制或合计渠道。");
  const datesInFront = rest.match(dates) ?? [];
  const scope = rest.replace(dates, " ").replace(/\0/gu, () => quoted.shift())
    .replace(/[，,。？！!?；;、：:\s]+/gu, "") + datesInFront.join("");
  const args = adapter.args({...ctx, channels, channel, prompt: scope + "，增长靠什么？"});
  const name = args.brand;
  const remainder = rest.replace(dates, " ").replace(/(?:最近|近|过去|前)?(?:\d+|[一二三四五六七八九十两]+)周|(?:20)?\d\dW\d\d/giu, "")
    .replace(/(?:只看|仅看|在)?(?:专业电商|平台电商)/u,"").replace(name, "")
    .replace(/(?:单门与两门|多门|三门|对开门)?冰箱|空调|彩电|电视|洗衣机|油烟机|电热水器|冰柜|REFRIGERATOR|FREEZER|WASHER|RANGE_HOOD|ELECTRIC_WATER_HEATER|\bTV\b|\bAC\b/iu, "")
    .replace(/主品牌|品牌|只看(?=\0)|仅看(?=\0)|对比|相比|截至|按渠道|分渠道|请问|请|帮我|看看|的|在|吗|呢|[，,。？！!?；;、：:\s\0]/gu, "");
  requireInput(!remainder && masked.includes(name) && !/^(?:我方|我们|本品|我品|品牌|我家|咱们|这个|自己|该品牌|所有|全部|发券|活动|促销)/u.test(name) &&
    (!args.market || !/^(?:平台|专业)电商$/u.test(args.market)), message);
  const settle = has("priority") || has("order") || has("action") || has("trial") || has("stop");
  const literal = ctx.prompt.replace(marketName, m=>" ".repeat(m.length));
  const spans = [...literal.matchAll(matches),...literal.matchAll(duration),...ctx.prompt.matchAll(marketName),
    ...literal.matchAll(new RegExp(namedImpact.source,"gu")),
    ...literal.matchAll(/(?:20)?\d\dW\d\d|(?:最近|近|过去|前)?(?:\d+|[一二三四五六七八九十两]+)周|专业电商|平台电商/giu)]
    .map(m=>({at:m.index,raw:m[0]}));
  spans.push({at:literal.indexOf(name),raw:name});
  return { args, market: has("market") && settle, settle, price: has("order") && !has("trial"),
    trial: has("trial"), activity: has("action") || has("order") || has("trial"),
    goal: has("units") ? "units" : "revenue", duration:durations[0]?.[0], spans };
}

export function planReview(ctx, modules, prepare) {
  const primary = modules.get("BA-01");
  requireInput(primary, "当前无法核实品牌经营分解。");
  const intent = parse(ctx, primary);
  const { args, market, price, goal } = intent;
  const make = (id, input) => {
    const adapter = modules.get(id);
    if (adapter) return prepare({ id, adapter: { ...adapter, args: () => ({ ...input }) } });
  };
  const first = make("BA-01", args);
  first.study.sequence = ["BA-01"];
  if (!intent.settle) return first;
  const parts = [];
  function attach(id, input, missing) {
    const task = !missing && make(id, input);
    if (task) first.study.sequence.push(id);
    parts.push({id, task, missing: missing || (!task && "该项研究未就绪，请单独核实。")});
  }
  if (market) {
    const {brand, ...scope} = args;
    attach("BA-03", {...scope, view:"environment"});
  }
  attach("BA-02", {...args, view:"brand_risk", operating_goal:goal});
  if (price) {
    const reason = args.market ? "指定基础市场不能改成整类核价，请另核整类同门价序。" :
      args.category_code !== "REFRIGERATOR" ? "仅冰箱支持整类单周价序核查。" :
      !args.channel ? "请指定一个核价渠道。未合计各渠道或代选价序基准。" : undefined;
    attach("PS-03", {category_code:args.category_code, view:"pricing_ladder", brand:args.brand,
      channel:args.channel, weeks:1, ...(args.week && {week:args.week})}, reason);
  }
  first.review = {intent, parts};
  return first;
}
