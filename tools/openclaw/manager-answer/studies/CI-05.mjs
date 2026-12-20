import { requireInput } from "../study-kit.mjs";
import { sameModel, verifiedRows } from "./CI-05-verify.mjs";

const motive = /(?:购买|下单|放弃|入围|入选)(?:的)?(?:动机|原因|理由|决策|驱动)|入选(?:条件|依据|门槛|理由)|(?:哪些|什么).{0,8}(?:左右|影响|决定).{0,6}(?:入选|购买|下单|最终选择|买不买)/;
const why = /(?:为什么|为啥|为何|凭什么|怎么会|凭啥|因为什么|啥原因).{0,20}(?:买|下单|入选|选择|选中|挑中|选它|选这|选了|没选|未选|不选|选(?=.{1,32}(?:而不是|没选|未选|不选))|放弃|备选|候选|入围)|(?:顾客|客户|买家|消费者|用户|大家).{0,16}(?:为何|为啥|为什么).{0,8}(?:选|考虑)/;
const intent = /(?:什么|哪些).{0,10}(?:打动|促使|劝退).{0,10}(?:买家|消费者|顾客|下单|购买)|(?:纳入|放进|列为|列入|进入|放入).{0,8}(?:备选|候选)|(?:何时|什么情况|什么条件).{0,8}放弃|(?:买|选).{0,16}(?:图什么|图啥|看中什么|看重什么|理由是什么)/;
const direct = /(?:买家|顾客|消费者|客户)(?:自己|的)?(?:原话|原声|怎么说)|原话|自述|亲述|亲口|真实(?:的)?(?:购买|动机|理由|原因)|买家.{0,5}(?:说|提到)|消费者.{0,6}(?:说过|提到)|实际(?:的)?(?:下单|购买)原因|具名选择|选择记录|支付意愿/;
const tradeoff = /放弃|劝退|最终选择|取舍|最后选|改选|没买|不买|没选|未选|不选/;
const rejection = /(?:用户|买家|顾客|客户|消费者).{0,6}(?:放弃|没买|没选|未选).{0,40}(?:原因|理由|是因为什么)/u;
const bought = /(?:买|选|购入|下单).{1,40}的(?:人|买家|顾客|用户|消费者).{0,8}(?:看中|看重|图|在乎|喜欢|相中).{0,8}(?:什么|哪|啥)/u;
// Match the specific task before a shared scene. Synonyms locate existing
// evidence only. An auxiliary concern never changes its graph role.
const topics = [
  /小厨房|小户型|厨房空间|安装|嵌入|零嵌|平嵌|齐平|橱柜|柜位|占地|尺寸|缝隙/,
  /净化|除菌|杀菌|净味|除味|抑菌/, /串味|串臭|独立循环|双系统|冷藏冷冻隔离/, /冷冻力|速冻|冻透|冷冻速度/,
  /分区|收纳|分类存放/, /容量|大空间|囤货/, /节能|省电|电费|耗电|能效|用电/,
  /保鲜|控湿|保湿/, /面板|外观|颜值|配色/, /噪音|噪声|静音|安静/, /耐用|用料/,
  /售后|保修|质保/, /制冰|冰块/, /价格|价钱|预算|便宜|性价比/,
  /独居|单身/, /老人|老年|长辈/, /母婴|婴儿|宝宝/, /租房|租客/, /三代同堂|多代同住/,
];

const actualChoice = /具名(?:选择|取舍)|选择记录|实际选|选了(?:谁|哪款)/;
const noInference = /(?:只|仅)(?:看|问|要|给|查|讲).{0,8}(?:买家|原话|原评|自述|取舍记录)|不要(?:推断|假设)/;
const rawBuyer = /(?:买家|顾客|消费者|用户).{0,6}(?:原话|原评|自述|亲述|自己说)|(?:原话|原评).{0,5}(?:下单|购买|选择|放弃)/;
const decision = /备选|候选|门槛|入选|入围|可能|图什么|图啥/;
const competitor = /(?:与|跟|和)([\p{Script=Han}A-Za-z0-9()_-]{1,32}?)(?:之间|对比|相比|比较|二选一|比)|对比([\p{Script=Han}A-Za-z0-9()_-]{1,32}?)(?=时|后|而|这款|那款|的(?:原话|记录)|[。；、,;!?]|$)/gu;
const action = /(?:而不是|放弃|舍弃|改选|(?:没有|没|未|不)?(?:选择|选中|选定|(?<![备候挑入海])选(?!购)|购买|买(?!家)))了?/gu;
const actionQuote = /(?:放弃|舍弃|改选|选|买).{0,48}(?:原话|亲述|自述|原评)/u;
const named = /(?:对手|对照(?:款|品牌|对象|机型)?|竞品|对比品牌)(?:的是|为|是|一下|:)?([^,。;!?、]*?)(?=的(?:原话|记录|买家|具名|选择|原因|理由)|(?:相?比|比较|对比)?(?:[,。;!?、]|$))/gu;
// Capture the entire qualifier before interpreting a verb. An unknown
// qualifier must never turn an explicitly restricted question into a general one.
const limited = /(?:只|仅|唯独|专门|限定|专看|单看|针对|在乎|关注|关心|在意|重视|偏好|要求|需要|为了)([^,。;!?]*)/gu;
const command = /^(?:想|需要)?(?:知道|了解|看重|看|问|关心|关注|考虑|在意|在乎|重视|关切|查|限于?|给|讲|认|要)/u;
const attributed = /(?:^|[,。;!?])(?:关于|查一下|查|看)?([^,。;!?]+?)的(?:具名选择|具名取舍|选择记录|买家原话)/gu;
const exclude = /(?:不(?!买|选|是|下单|想买|想选|会买|会选|同|要推断|要假设)|忽略|排除|剔除|除外|无需|没必要|别管|别看)[^,。;!?]*?(?=只|仅|[,。;!?]|$)/gu;
const payment = /支付意愿|愿意多(?:花|付)|愿付|愿意加价/;

function positiveScope(prompt) {
  const full = prompt.normalize("NFKC").replace(/\s+/gu, "");
  requireInput(!/(?:上|下|前|后)半年|半年度?|[一二三四1-4上下本这每]季度?|[今去明前本]年|年初|年底|年末|近[一二三四五六七八九十\d]+[周年天月日]|[上下本这当]个?[月周]|[一二三四五六七八九十\d]+月份?/.test(full),
    "购买决策只支持已授权的完整资料窗口，不能按指定时期筛选，请确认是否查看完整窗口。");
  const positive = full.replace(exclude, "");
  const removed = full.match(exclude) ?? [];
  requireInput(!removed.length || ([...positive.matchAll(limited)].some(m => topics.some(t => t.test(m[1]))) &&
    !topics.some(t => t.test(positive) && removed.some(part => t.test(part)))),
    "请直接说明希望核对的选购任务，暂不支持单独排除或相互矛盾的条件。");
  return positive;
}

function focus(factors, prompt, terms) {
  if (!terms.length) return factors.filter(({ need }) => [need.factor, ...need.tasks.map(t => t.name)]
    .some(name => name.length >= 2 && prompt.includes(name)));
  const ranked = [];
  for (const f of factors) {
    const { need } = f;
    const groups = [
      [need.factor, ...need.tasks.flatMap(t => [t.name, t.meaning])],
      need.criteria.flatMap(c => [c.name, c.standard, ...c.responses.map(r => r.point?.name)]),
      need.scenes.map(s => s.name),
      [...need.audiences.flatMap(a => [a.name, ...a.tags.map(t => t.name)]),
        ...need.criteria.flatMap(c => Object.values(c.local_audiences))],
    ].map(parts => parts.filter(Boolean).join(" "));
    const ranks = terms.map(term => groups.findIndex(text => term.test(text)));
    if (!ranks.includes(-1)) ranked.push({ f, rank: Math.max(...ranks), total: ranks.reduce((a, b) => a + b, 0) });
  }
  requireInput(ranked.length, "这款资料未在同一选购问题下关联所问条件。请分别核对选购任务或补充同题依据。");
  ranked.sort((a, b) => a.rank - b.rank || a.total - b.total);
  const tied = ranked.filter(item => item.rank === ranked[0].rank && item.total === ranked[0].total);
  requireInput(tied.length <= 3, "有多项同样相关的选购问题，请明确最想核对的任务或条件。");
  return tied.map(item => item.f);
}

function priority(a, b) {
  const first = x => Math.min(Infinity, ...x.need.criteria.map(c => c.position));
  return first(a) - first(b) || a.need.number.localeCompare(b.need.number, "zh", { numeric: true });
}

// The same choice means both "picked this model" and "rejected the other".
// Resolve every verb against its own object before sorting any records.
function requestedChoice(prompt, main, names, others) {
  const directions = new Set();
  const unclear = "请明确顾客选了哪款、放弃哪款，并注明对应的品牌和完整型号。";
  let pronoun = false;
  for (const verb of prompt.matchAll(action)) {
    const reject = /^(?:放弃|舍弃|而不是|没|未|不)/u.test(verb[0]);
    const tail = prompt.slice(verb.index + verb[0].length);
    const object = tail.split(/[,。;!?、]|而|还是|又(?:放弃|选|买)|改选|因为|为什么|图啥|图什么|看中|看重|的?(?:原因|理由|原话|原评|亲述|自述|记录|人看|买家|消费者|顾客|用户)/u)[0]
      .replace(/^(?:了|的是|对手|竞品|对照款)/u, "").replace(/(?:冰箱|吗|呢|了)$/u, "");
    if (!object) {
      if (reject) {
        requireInput(!names.size, unclear);
        directions.add(true);
      }
      continue;
    }
    if (/^(?:什么|哪些|哪款|谁|条件|动机|门槛|依据|决策|意愿|影响|因素|图啥|图什么|的条件|的依据|的因素|入选|了吗|的差异|记录)/u.test(object)) continue;
    if (object === "它") pronoun = true;
    const self = main(object) || /^(?:本款|这款|本机|这台|它|主查款|这个型号)$/u.test(object);
    if (!self) {
      if (/^(?:另一款|另一个|那款|对方)$/u.test(object)) {
        if (!names.size) {
          requireInput(new Set(others.map(p => p.sku)).size === 1, unclear);
          names.add(others[0].model);
        }
      } else {
        requireInput(others.some(p => [p.brand, p.model, p.brand + p.model].includes(object)), unclear);
        names.add(object);
      }
    }
    directions.add(self ? reject : !reject);
  }
  requireInput(directions.size <= 1 && !(pronoun && names.size), unclear);
  return [...directions][0];
}

function constraints(prompt, selected, { product, scope }) {
  const terms = topics.filter(t => t.test(prompt));
  const others = selected.map(x => x.other).filter(Boolean);
  const matches = (p, name) => [p.brand, p.model, p.brand + p.model].includes(name);
  const names = new Set();
  const main = name => name === product.brand || sameModel(name, product, scope.category_code);
  const unclear = "没有与指定对手身份、条件一致的具名选择原话。请核对对手完整型号和同次选择记录。";
  for (const [, raw] of prompt.matchAll(named)) {
    const name = raw.replace(/冰箱$/u, "");
    requireInput(name && !main(name), unclear);
    names.add(name);
  }
  for (const match of prompt.matchAll(competitor)) {
    const name = (match[1] ?? match[2]).replace(/^(?:对手|竞品|对照款)[:为是]?/u, "").replace(/冰箱$/u, "");
    if (!name || main(name)) continue;
    names.add(name);
  }
  // An explicit restriction must be accounted for in full. Unrecognized
  // product conditions must occur literally on the same task or buyer row.
  const limits = [...prompt.matchAll(limited)];
  for (const match of prompt.matchAll(attributed)) {
    if (![...match[1].matchAll(limited)].length) limits.push(match);
  }
  for (const [, raw] of limits) {
    const clause = raw.replace(command, "").split(/为什么|为何|为啥|怎么会|下单|购买/u)[0]
      .replace(named, "").replace(competitor, "").replace(/^(?:关于|查一下|查|看)/u, "")
      .replace(/的?(?:消费者|购买理由|买家|真实|顾客|客户|本款|这款|原话|原评|亲述|自述|具名|选择记录|取舍记录|取舍|选择|入选|入围|什么|哪些|吗|呢|:)/gu, "");
    for (let item of clause.split(/和|与|以及|同时|还要|并且|又要|、|及/u).filter(Boolean)) {
      if (main(item)) continue;
      if (others.some(p => matches(p, item))) {
        names.add(item);
        continue;
      }
      for (const term of topics) item = item.replace(term, "");
      item = item.replace(/^的$/u, "");
      if (!item) continue;
      requireInput(!actualChoice.test(raw) && !/对手|对照|竞品/.test(raw), unclear);
      terms.push({ test: text => text.includes(item) });
    }
  }
  const counter = requestedChoice(prompt, main, names, others);
  requireInput(names.size <= 1, "一次只能核实一个对手与本款的同次取舍，请明确对照对象。");
  const [name] = names;
  const targets = new Set(others.filter(p => matches(p, name)).map(p => p.sku));
  requireInput(!name || targets.size === 1, unclear);
  return { terms, target: [...targets][0], counter };
}

function buyerRows({ selected, reviews }, prompt, terms, target, counter) {
  const relevant = x => terms.every(t => t.test(x.topic));
  const order = (a, b) => Number(b.counter) - Number(a.counter) ||
    (b.day ?? "").localeCompare(a.day ?? "") || (a.id ?? "").localeCompare(b.id ?? "");
  const quotesOnly = /原话|原评|自述|亲述|亲口/.test(prompt);
  const choices = selected.filter(x => relevant(x) && (!quotesOnly || x.other) && (!payment.test(prompt) || x.stated) &&
    (!target || x.other?.sku === target) && (counter == null || x.counter === counter)).sort(order);
  if (target) requireInput(choices.length, "没有与指定对手身份、条件一致的具名选择原话。请核对对手完整型号和同次选择记录。");
  if (payment.test(prompt)) requireInput(choices.length, "暂缺同次同权益报价及买家明确表达的支付意愿，不能由成交价差推断。");
  const selectionOnly = target || rejection.test(prompt) || actualChoice.test(prompt) ||
    payment.test(prompt) || (counter != null && !bought.test(prompt));
  const accounts = selectionOnly ? [] : reviews.filter(relevant).sort(order);
  return tradeoff.test(prompt) || target ? [choices, accounts] : [accounts, choices];
}

function pickRows(data, rows, prompt) {
  const { factors, missing } = rows;
  const positive = positiveScope(prompt);
  const { terms, target, counter } = constraints(positive, rows.selected, data.purchase_decision);
  const evidence = buyerRows(rows, positive, terms, target, counter);
  const directOnly = !!target || rejection.test(prompt) || bought.test(prompt) ||
    noInference.test(prompt) || actualChoice.test(prompt) || payment.test(prompt) ||
    (rawBuyer.test(prompt) && !/(?:以及|还想|同时|另外|再看|并列|也要)/.test(prompt)) ||
    ((direct.test(prompt) || rawBuyer.test(prompt)) && !decision.test(prompt));
  const needs = !directOnly && factors.length ? focus(factors, positive, terms).sort(priority) : [];
  const first = evidence.map(items => items[0]?.row).filter(Boolean);
  requireInput(!terms.length || needs.length || first.length || data.status === "unavailable" || directOnly,
    "没有与指定条件相符的选购问题或购买证据，请核实资料范围。");
  const more = evidence.flatMap(items => items.slice(1).map(item => item.row));
  const noEvidence = !rows.reviews.length && !rows.selected.some(s => s.other);
  if (directOnly && !first.length && missing && (noEvidence ||
      (actualChoice.test(prompt) && !rows.selected.length))) first.push(missing);
  requireInput(!directOnly || first.length || data.status === "unavailable",
    "未取得符合所问条件的买家原话或具名取舍证据。请补充同次选择的原始记录。");
  const ordered = factors.slice().sort(priority);
  const main = ["shortlist", "compare", "other"].map(stage => ordered.find(x => x.stage === stage)?.row).filter(Boolean);
  const candidates = needs.length ? needs.map(f => f.row) : main.slice(0, 2);
  const lead = directOnly ? first : tradeoff.test(prompt) ? [...first, ...candidates] : [...candidates, ...first];
  if (missing && !directOnly && (direct.test(prompt) || !lead.length)) lead.push(missing);
  const primary = lead.slice(0, 5);
  const rest = directOnly || needs.length ? more : [...ordered.map(f => f.row), ...more];
  const optional = rest.filter(row => !primary.includes(row)).slice(0, 2);
  const selected = ordered.find(x => x.row === primary[0]);
  const installation = selected && topics[0].test(selected.need.factor + selected.need.tasks.map(x => x.name).join(""));
  return { subjects: [data.purchase_decision.product.model], primary, optional,
    headline: selected?.headline ?? (missing && !noEvidence ? data.summary : data.report.title),
    actions: directOnly || !factors.length ? [data.report.focus] : [
      installation ? "建议先量柜位、预留、正面凸出和开门空间，再按安装图核对顾客的必备条件。" :
        "建议先确认顾客的必备条件，资料缺失时保留待核，实测不满足时再排除。",
      "建议提供对照款完整型号，按相同条件比较，再核对顾客实际取舍的原话。",
    ] };
}

export default {
  match({ prompt, models }) {
    if (/竞品榜|备选竞品|哪些备选|哪些竞品|哪些对手|怎么选|选哪款|怎么讲|怎么写|文案|脚本|调价|促销方案|买的人(?:少|多)|销量下滑|体验评价|使用后|用完/.test(prompt)) return 0;
    if (models.length > 1 && !rawBuyer.test(prompt) && !actualChoice.test(prompt)) return 0;
    if (motive.test(prompt) || why.test(prompt) || intent.test(prompt) || rejection.test(prompt) || bought.test(prompt) ||
        rawBuyer.test(prompt) || actionQuote.test(prompt) || payment.test(prompt) ||
        /放弃条件|哪些条件.{0,5}放弃|(?:打动|劝退)(?:他|她|顾客|买家).{0,10}(?:什么|哪)/.test(prompt) ||
        actualChoice.test(prompt) || (direct.test(prompt) && /购买|买它|下单|选择|支付意愿/.test(prompt))) return 2;
    return /(?:顾客|消费者|买家|客户).{0,12}(?:看中|看上|看重|会考虑|图啥|图什么|会放弃)/.test(prompt) ? 1 : 0;
  },

  args({ models, prompt, category, channel, channels = [], dates = [], dimension }) {
    requireInput(models.length === 1, "购买决策按单款查同次选择记录。请先指定主查款的品牌和型号，两款条件比较请单独核对。");
    requireInput(!/(?:放弃|没选|不选|未选)/.test(models[0]),
      "未能分清主查款与选择方向，请把主查款的完整型号放在问句开头。");
    positiveScope(prompt);
    requireInput(!channel && !channels.length && !dates.length && !dimension &&
      !/\d\s*(?:元|块钱|厘米|毫米|cm|mm|%|折)|限定渠道|仅看线上|线下门店|最近[一二三四五六七八九十\d]+[周天月]|京东|天猫|拼多多/i.test(prompt),
      "购买决策画像无法按指定渠道、时期、价格或尺寸筛选。请先核对本款选购条件。");
    return { sku: models[0], lookup: "model", profile_type: "purchase_decision",
      ...(category ? { category_code: category } : {}) };
  },

  verify(data, ctx) {
    verifiedRows(data, ctx);
    return true;
  },

  present(data, ctx) {
    return pickRows(data, verifiedRows(data, ctx), ctx.prompt.normalize("NFKC").replace(/\s+/gu, ""));
  },
};
