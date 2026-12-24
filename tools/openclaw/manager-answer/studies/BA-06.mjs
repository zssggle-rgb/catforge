import { asksIfCutHelps, hasUnresolvedVariant, modelText, requireInput, subjectPrefix } from "../study-kit.mjs";
import { verify } from "./BA-06-verify.mjs";

const decline = /少卖|卖少|卖不动|掉量|掉额|下滑|下降|下跌|走弱|回落|销量.{0,3}[跌掉降减]|销(?:售)?额.{0,3}[跌掉降减]|量额双降/u;
const reason = /为什么|为何|为啥|怎么回事|什么原因|原因|先查|先看哪|出了什么问题|哪里出了问题|谁的问题/u;
const market = /大盘|市场|本款自身|自身问题|自己的问题|自己出|先查自己/u;
const peer = /同门|兄弟款|同品牌款|主要竞品/u;
const trial = /(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*[%％]|调价试算/u;

function tradeoff({ prompt }) {
  return !trial.test(prompt) && /卖点|首屏|宣传页|文案/u.test(prompt) &&
    /调价|降价|涨价|价格|改价/u.test(prompt) &&
    /只能|一件事|取舍|先不动|先做|优先|先改|选一个|二选一|三选一|还是先/u.test(prompt);
}

function match({ prompt, models }) {
  if (/产品组合|产品线|品牌整体|全品牌|品牌大盘|需求组合|客群|人群|顾客|消费者.{0,10}(?:购买|选择|放弃|买|偏好)|购买理由|用户为什么|品牌份额/u.test(prompt)) return 0;
  // The common capacity parser treats 只 as a quantity unit. Never fall back
  // to an unfiltered review if an alias is immediately followed by 只看.
  if (!models.length && !/本款|这款|这台|单款|单品|机型|型号|经营诊断|\d{2,4}只(?:看|算|统计)/u.test(prompt)) return 0;
  if (tradeoff({ prompt }) || asksIfCutHelps(prompt)) return 2;
  if (market.test(prompt) && /掉队|跑输|一起变|销量.{0,6}变|销(?:售)?额.{0,6}变/u.test(prompt) &&
      /还是|为何|为啥|为什么|原因|跟着|一起/u.test(prompt) && !/冲击|威胁|抢走/u.test(prompt)) return 2;
  if (/经营诊断|经营变化与原因|市场问题还是|(?:大盘|市场)还是(?:先查)?(?:我品|自己|本款|自身)|(?:自己|本款|自身)还是(?:先查)?(?:大盘|市场)/u.test(prompt)) return 2;
  if (!trial.test(prompt) && /保(?:住)?(?:销(?:售)?额|额|销量|量).{0,9}(?:先查|先看|怎么排|优先核)/u.test(prompt)) return 2;
  if ((peer.test(prompt) || market.test(prompt)) && /同步|同向|反向|也这样|一起跌|一起掉/u.test(prompt)) return 2;
  if (!decline.test(prompt) || /冲击|抢走|抢量|跟价|威胁|市场(?:位置|地位|排名|排位)|(?:份额|占比|排名|名次)(?:下降|下滑|走弱)/u.test(prompt)) return 0;
  if (trial.test(prompt) && !market.test(prompt) && !/原因|为什么|为何|先查/u.test(prompt)) return 0;
  return reason.test(prompt) || market.test(prompt) && /问题|影响|有关|拖累|怪|因为|一起|跟着|也跌/u.test(prompt) ? 2 : 0;
}

// A list of known locations misses new shops, warehouses and subregions.
// Consume supported wording on both sides of the channel. Ask about any remainder.
const phrases = [
  "两个渠道 两个电商渠道 两渠道 分开 分别看 各自 掉队 变化 变",
  "卖得差 能解决问题吗 能解决吗 能改善吗",
  "请帮我 帮忙 麻烦 劳驾 请问 帮我 我想知道 想知道 想了解 能不能 能否 给我 一下 看看 看下 查下 看一看 查一查 分析 判断 解释 诊断 复盘 拆分 拆解 核对 核查 排查 确认 比较 对照 相比 对比 检查",
  "冰箱 空调 彩电 电视 电热水器 油烟机 冰柜 洗衣机 REFRIGERATOR RANGE_HOOD ELECTRIC_WATER_HEATER WASHER FREEZER TV AC",
  "型号 机型 本品 我品 单品 单款 这款 这台 这一款 这个 本款 该款 主款 自身 自己 自家 我们 咱们 我方 同门 兄弟款 同品牌款 产品 一款 对手 竞争对手 竞品 主要 竞争 消费者",
  "经营 表现 原因 问题 差异 差距 缺口 相对 影响 拖累 有关 导致 造成 责任 关系 关联 贡献 反例 线索 证据 情况 直接 因素 变化 变动 同步 同向 反向 趋势 走势 购买 大盘 基础市场 市场 整体 供货 库存 缺货 在售 活动 权益 成交均价 均价 到手价 价格",
  "销量 台数 成交量 成交额 销售额 销额 量额 双降 量跌 价升 量价 量份额 份额 成交 保住 保持 保量 保额 少卖 卖少 卖不动 多卖 掉量 掉额 下滑 下降 下跌 走弱 回落 减少 增加 增长 回升 恢复 反弹 改善 持续 跟着 一起 缩小 收缩",
  "最近 近期 近来 当前 目前 现在 眼下 本期 前期 这一期 末周 最新一周 本轮 两期 两段 这段时间 基线 过去 优先 分别 怎么排 排序 接下来 怎么办 怎么回事 怎么 哪里 哪儿 为何 为啥 为什么 什么 哪个 哪些 多少 多大",
  "这么 那么 这样 一样 都是 是否 是不是 还是 有没有 有用 需要 应该 可能 到底 特别 明显 突然 连续 同时 另外 还有 以及 顺便 如果 假如 要是 试算 试价 调价 降价 涨价 必须 可以 因为",
  "卖得不好 卖得少 卖得更少 不好卖 发生 哪边 哪一项 哪一个 方向 一致 缘故 哪里出错 反过来 怎么样 怎样 如何 原来 这次 变差 跑输 带下来 一块儿 下来 下去 变弱 疲软 异常 严重 有没有必要 优先级 先后顺序 值得 会 支持 反证 建议 验证",
].join(" ").split(" ").sort((a, b) => b.length - a.length);
const terms = new RegExp(phrases.join("|") +
  "|的(?!\\s*⟐)|[查看保跌掉涨降弱差少多台量额前近先几更最再试若才能该怪谁出让给从按想用请就得做靠跟也都来还又没不在中上里哪把对比是和与或及为有它要了呢吗嘛啊呀吧么,。?!、:;()]", "gu");

function checkScope(text) {
  // Quantities in a reported change and percentages in an independent trial
  // can be retained without treating arbitrary numbers as business periods.
  const rest = text.replace(/(?:只看\s*)?(?:平台电商|专业电商)|按渠道|分渠道|各渠道|哪[个些]渠道|同渠道/gu, " ")
    .replace(/(?:做|来)(?:一?个|一次|一下)(?=\s*(?:经营)?(?:诊断|分析|复盘|对比|比较))/gu, " ")
    .replace(/[四4]周|(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*%/gu, " ")
    .replace(/(?:少卖|多卖|减少|下降|下滑|下跌|增加|增长|掉了|跌了)了?\s*\d+(?:\.\d+)?\s*(?:台|%|万元|元)/gu, " ");
  // The shared receipt verifier checks a leading brand against a full model,
  // including the display name substituted after a numbered choice.
  const remaining = rest.replace(terms, " ").replace(/(?:的|\p{Script=Han}{2,8}|[A-Z]{2,14})?\s*⟐/gu, "").trim();
  requireInput(!remaining && !/店|省|市(?!场)|区|县|仓|站点|价位|以上|以下|排除|剔除|不要看|不含/u.test(rest),
    "诊断只支持已发布成交渠道和本款所在基础市场。请去掉店铺、地点、价位或其他筛选后再查。");
}

function args({ prompt, models, category, channel, channels = [], dates = [], dimension }) {
  requireInput(models.length >= 1 && models.length <= 2 && !hasUnresolvedVariant(prompt),
    "请给出要诊断的本品完整型号，冰箱也可用品牌加容量。可另指定一款同门。");
  const [own, sibling] = models;
  let rest = modelText(prompt);
  if (sibling) {
    const middle = rest.split(modelText(own))[1]?.split(modelText(sibling))[0];
    // An unseparated role can be read as the brand by the common brand
    // check. Disambiguate before the read, without rewriting the question.
    requireInput(!/(?:同门|兄弟款|同品牌款)$/u.test(subjectPrefix(middle.trimEnd(), "")) &&
      !/^(?:同门|兄弟款|同品牌款)/u.test(sibling),
      "请用“同门是”连接第二款完整型号，避免把同门称谓当作品牌。");
    requireInput(/同门|兄弟款|同品牌款/u.test(middle) && !/竞品|对手/u.test(middle) &&
      !/同门|兄弟款|同品牌款/u.test(rest.split(modelText(own))[0]),
      "请先给主款，再说明同门是哪款授权本品。两款竞品对比请另问。");
  }
  requireInput(!rest.includes("⟐"), "请核对原问中的型号和条件。");
  for (const model of models) {
    const value = modelText(model);
    rest = rest.replaceAll(value, value.includes("-") ? "⟐" : "本款");
  }
  const choice = tradeoff({ prompt });
  if (choice) {
    requireInput(!sibling && !/下周.{0,6}(?:销量|成交|数据|价格预测)/u.test(rest), "请给出本款的行动选择，暂不预测下周成交。");
    rest = rest.replace(/下周|只能|只做|只选|一件事|一项|一个|三选一|二选一|取舍|卖点|宣传页|文案|首屏|调整|改价|改|不动|动|维持现状|暂缓|依据|根据|决定|怎么选|验证|我(?!品|们|方)|该怎么做|选/gu, " ");
  }
  const windows = rest.match(/(?:最近|近|过去|前)?(?:\d+|[一二两三四五六七八九十]+)周/gu) ?? [];
  requireInput(dates.every(s => windows.includes(s) || choice && s === "下周") && windows.length <= 2 && windows.every(s => /^(最近|近|过去|前)?[四4]周$/u.test(s)) &&
    !windows[0]?.startsWith("前") && (windows.length < 2 || windows[1].startsWith("前")) &&
    !/同比|[上本下这每当]周|[天月季年]|截至|截止|\d{2}W\d+|前期对|上期|[0-9]日/u.test(rest),
    "经营诊断按最近四周对照前四周，请确认这一时间范围。");
  requireInput(!dimension && channels.length <= 1, "请指定一个已发布成交渠道，或按渠道分别诊断。");
  checkScope(rest);
  return { own, lookup: "model", view: "diagnosis", ...(category && { category_code: category }),
    ...(channel && { channel }), ...(sibling && { sibling }) };
}

function present(data, { prompt = "" } = {}) {
  const diagnosis = prompt.split(/[，,。？?！!；;]/u).filter(s => !trial.test(s) &&
    !/多卖多少|多卖几|试算/u.test(s)).join("");
  const amount = /保(?:住)?销(?:售)?额|保额/u.test(diagnosis) ||
    /销(?:售)?额|掉额|成交额/u.test(diagnosis) && !/销量|少卖|掉量|保量/u.test(diagnosis);
  const rows = data.report.findings;
  const ranking = amount ? data.assessment.revenue_order : data.assessment.units_order;
  const priority = new Set(ranking.flat());
  const byName = new Map(data.channels.map(({ channel }, i) => [channel, rows.slice(3 + 3*i, 6 + 3*i)]));
  const groups = [...new Set([...priority, ...byName.keys()])].map(k => byName.get(k));
  // Keep the independent urgency and all counterexamples out of PICK.
  const primary = [rows[2], ...groups.map(g => g[Number(amount)]), ...groups.map(g => g[2]),
    rows[Number(!amount)], ...groups.map(g => g[Number(!amount)])];
  const complete = data.assessment.channels.some(c => c.units.status !== "incomplete");
  const actions = complete ? [
    "建议核对同渠道相同链接的在售、库存和到手权益，按末周份额复核顺序。",
    "建议对照同门和竞品报送及活动记录，核实反向变化是否持续。",
  ] : ["建议先核对报送与在售记录，量额齐全后重算。"];
  const subjects = [data.own.identity.model, ...(data.sibling ? [data.sibling.model] : [])];
  const tail = rows.slice(3 + 3 * groups.length);
  const start = tail.findIndex(r => r.label === "下周只做一件事");
  if (start >= 0 && data.business_review) {
    const [decision, basis, validate, ...watch] = tail.slice(start);
    if (tradeoff({ prompt })) {
      const focus = watch.filter(r => r.label === data.business_review.channel + "重点跟踪");
      const details = primary.slice(1 + 2 * groups.length);
      return { subjects, headline: decision.detail, primary: [basis, validate, ...focus, ...primary.slice(0, 1 + 2 * groups.length)],
        optional: [...details, ...tail.slice(0, start)].slice(0, 9),
        actions: [["internal", "analysis"].includes(data.business_review.proof_use)
          ? "建议保留原页面，内部核对完成前不投放。" : "建议按原渠道保留对照，核实执行条件后再决定是否扩大。"] };
    }
    const optional = [...primary.splice(1 + 2 * groups.length), ...tail.slice(0, start)].slice(0, 9);
    primary.splice(1 + groups.length, 0, ...watch);
    return { subjects, headline: rows[Number(amount)].detail, primary, optional, actions };
  }
  return { subjects, headline: rows[Number(amount)].detail, primary, optional: start < 0 ? tail : tail.slice(0, start), actions };
}

export default { match, args, verify, present, tradeoff };
