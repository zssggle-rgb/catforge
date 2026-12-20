import { requireInput } from "../study-kit.mjs";

const motive = /(?:购买|下单)(?:的)?(?:动机|原因|理由|决策|驱动)|入选(?:条件|依据|门槛|理由)|(?:哪些|什么).{0,8}(?:左右|影响|决定).{0,6}(?:入选|购买|下单|最终选择|买不买)/;
const why = /(?:为什么|为啥|为何|凭什么|怎么会|因为什么|啥原因).{0,20}(?:买|下单|入选|选中|挑中|选它|选这|选了|放弃|备选|候选|入围)|(?:顾客|客户|买家|消费者|用户|大家).{0,16}(?:为何|为啥|为什么).{0,8}(?:选|考虑)/;
const intent = /(?:什么|哪些).{0,10}(?:打动|促使|劝退).{0,10}(?:买家|消费者|顾客|下单|购买)|(?:纳入|放进|列为|列入|进入|放入).{0,8}(?:备选|候选)|(?:买|选).{0,16}(?:图什么|图啥|看中什么|看重什么|理由是什么)/;
const direct = /原话|自述|亲述|亲口|真实(?:的)?(?:购买|动机|理由|原因)|买家.{0,5}(?:说|提到)|消费者.{0,6}(?:说过|提到)|实际(?:的)?(?:下单|购买)原因|具名选择|选择记录|支付意愿/;
const tradeoff = /放弃|劝退|最终选择|取舍|最后选|改选|没买|不买/;
const stages = { shortlist: "可能影响入选", compare: "值得比较", other: "其他选购关注" };
const clean = s => s.normalize("NFKC").replace(/\s+/gu, "").toUpperCase();

function check(ok) {
  if (!ok) throw new Error("购买决策的机型、选购关系或引用不一致，请重新核对同版回执。");
}

function sameModel(value, product, category) {
  const key = clean(value), model = clean(product.model), brand = clean(product.brand ?? "");
  if (key === model || key === brand + model) return true;
  if (!brand || !key.startsWith(brand) || category !== "REFRIGERATOR") return false;
  const number = /^([1-9]\d{1,3})(?:L|升)?(?:冰箱)?$/u.exec(key.slice(brand.length));
  return !!number && /^[A-Z]+-(\d+)/u.exec(model)?.[1] === number[1];
}

// Resolve findings by their cited array positions, never by their display order.
function findings(data, d) {
  const refs = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  check(refs.size === data.provenance.evidence.length);
  const index = new Map();
  for (const f of data.report.findings) {
    const e = refs.get(f.evidence_refs[0]);
    check(f.evidence_refs.length === 1 && e?.excerpt === f.detail && !index.has(e.field_path));
    index.set(e.field_path, f);
  }
  function at(path, label, confidence) {
    const f = index.get("/purchase_decision/" + path);
    check(f?.label === label && f.confidence === confidence);
    return f;
  }
  const factors = d.factors.map(({ stage, need, confidence }, i) => {
    const expected = need.role === "核心选购因素" ? "shortlist" : need.role === "重点比较因素" ? "compare" : "other";
    check(stage === expected && confidence === "conditional" && need.node && need.number);
    for (const c of need.criteria) {
      for (const r of c.responses) {
        if (!r.point) continue;
        const p = d.points[r.point.code];
        check(p?.node === r.point.node && p.name === r.point.name && r.quotes.length &&
          r.quotes.every(q => q.evidence_id && q.excerpt));
      }
    }
    const row = at("factors/" + i, stages[stage] + " · " + need.factor, "conditional");
    return { stage, need, row };
  });
  const { sku } = d.product;
  const reasons = d.direct.reasons.map((r, i) => {
    check(r.sku === sku && r.phase === "reason" && r.topic_known > 0 && r.sources.length &&
      r.sources.every(s => s.sku === sku && s.phase === "reason" && s.topic === r.topic &&
        s.confidence === "verified" && ["counter", "support"].includes(s.stance) &&
        s.evidence_id && s.quote && Number.isInteger(s.offset) && s.offset >= 0 &&
        [...s.excerpt].slice(s.offset).join("").startsWith(s.quote)));
    const row = at("direct/reasons/" + i, "消费者自述购买理由", "observed");
    check(row.detail.includes(r.topic) && r.sources.some(s => row.detail.includes(s.quote)));
    return { row, counter: r.counter || r.mixed, topic: r.topic };
  });
  const choices = d.direct.choices.map((c, i) => {
    const pair = [c.own, c.competitor];
    check(c.own && c.competitor && c.own !== c.competitor && pair.includes(sku) && pair.includes(c.chosen) &&
      c.evidence_id && c.choice_quote && c.quote.includes(c.choice_quote) && (!c.reason || c.quote.includes(c.reason)));
    const row = at("direct/choices/" + i, "具名选择记录", "observed");
    const counter = c.chosen !== sku;
    check(row.detail.includes(c.choice_quote) && row.detail.includes(counter ? "选择记录中的另一款" : "选择本款"));
    return { row, counter, topic: c.reason ?? "" };
  });
  const missing = index.has("/purchase_decision/direct") ? at("direct", "实际购买动机待核", "coverage") : null;
  check(!missing || (factors.length && !reasons.length && !choices.length));
  check(index.size === factors.length + reasons.length + choices.length + Number(!!missing) &&
    (d.status === "unavailable") === !index.size);
  return { factors, reasons, choices, missing };
}

// Match the specific task before a shared scene. Synonyms locate existing
// evidence only. An auxiliary concern never changes its graph role.
const topics = [
  /小厨房|小户型|厨房空间|安装|嵌入|零嵌|平嵌|齐平|橱柜|柜位|占地|尺寸|缝隙/,
  /净化|除菌|杀菌|净味|除味|抑菌/, /串味|串臭|独立循环|双系统/, /冷冻力|速冻|冻透|冷冻速度/,
  /分区|收纳|分类存放/, /容量|大空间|囤货/, /节能|省电|电费|耗电|能效|用电/,
  /保鲜|控湿|保湿/, /面板|外观|颜值|配色/, /噪音|噪声|静音|安静/, /耐用|用料/,
  /售后|保修|质保/, /制冰|冰块/, /价格|价钱|预算|便宜|性价比/,
  /独居|单身/, /老人|老年|长辈/, /母婴|婴儿|宝宝/, /租房|租客/, /三代同堂|多代同住/,
];

function focus(factors, prompt, terms) {
  const exact = factors.filter(({ need }) => [need.factor, ...need.tasks.map(t => t.name)]
    .some(name => name.length >= 2 && prompt.includes(name)));
  if (!terms.length) return exact;
  const ranked = factors.map(f => {
    const { need } = f;
    const groups = [need.factor, need.tasks.map(t => t.name).join(" "),
      need.criteria.map(c => [c.standard, ...c.responses.map(r => r.point?.name)].join(" ")).join(" "),
      need.scenes.map(s => s.name).join(" "),
      need.audiences.flatMap(a => [a.name, ...a.tags.map(t => t.name)]).join(" ")];
    const ranks = terms.map(term => groups.findIndex(text => term.test(text)));
    return { f, rank: ranks.includes(-1) ? -1 : Math.max(...ranks) };
  }).filter(x => x.rank >= 0);
  requireInput(ranked.length, "这款资料未在同一选购问题下关联所问条件。请分别核对选购任务或补充同题依据。");
  const best = Math.min(...ranked.map(x => x.rank));
  return ranked.filter(x => x.rank === best).map(x => x.f);
}

export default {
  match({ prompt, models }) {
    if (models.length > 1 || /竞品榜|备选竞品|哪些备选|哪些竞品|哪些对手|怎么选|选哪款|怎么讲|怎么写|文案|脚本|调价|促销方案|买的人(?:少|多)|销量下滑/.test(prompt)) return 0;
    if (motive.test(prompt) || why.test(prompt) || intent.test(prompt) ||
        (direct.test(prompt) && /购买|买它|下单|选择|支付意愿/.test(prompt))) return 2;
    return /(?:顾客|消费者|买家|客户).{0,12}(?:看中|看上|看重|会考虑|图啥|图什么|会放弃)/.test(prompt) ? 1 : 0;
  },

  args({ models, prompt, category, channel, channels = [], dates = [], dimension }) {
    requireInput(models.length === 1, "请指定一款产品的品牌和型号，比较两款时请分别提供完整型号。");
    requireInput(!/排除|不看|不考虑|剔除|不含|除外/.test(prompt), "请直接说明希望核对的选购任务，暂不支持排除条件。");
    requireInput(!channel && !channels.length && !dates.length && !dimension &&
      !/\d\s*(?:元|块钱|厘米|毫米|cm|mm|%|折)|限定渠道|仅看线上|线下门店/i.test(prompt),
      "购买决策画像无法按指定渠道、时期、价格或尺寸筛选。请先核对本款选购条件。");
    return { sku: models[0], lookup: "model", profile_type: "purchase_decision",
      ...(category ? { category_code: category } : {}) };
  },

  present(data, { args, prompt }) {
    const d = data.purchase_decision;
    check(d?.question_id === "CI-05" && d.method_version === "1.0" && d.source_methods?.["CI-04"] === "1.0" &&
      d.source_methods["PR-05"] === "1.0" && d.version === data.version && d.status === data.status &&
      ["ok", "partial", "unavailable"].includes(d.status) && d.product?.sku && d.product.node &&
      ["project_id", "instance", "category_code", "source_id", "snapshot", "fact_manifest_hash"]
        .every(k => d.scope[k] && d.scope[k] === data.scope[k]) &&
      d.scope.snapshot === data.provenance.snapshot_id && d.gaps.every(g => data.gaps.includes(g)) &&
      (!args.category_code || d.scope.category_code === args.category_code) &&
      sameModel(args.sku, d.product, d.scope.category_code));
    const { factors, reasons, choices, missing } = findings(data, d);
    const terms = topics.filter(t => t.test(prompt));
    const evidence = (tradeoff.test(prompt) ? [choices, reasons] : [reasons, choices])
      .map(items => items.filter(x => terms.every(t => t.test(x.topic)))
        .sort((a, b) => Number(!!b.counter) - Number(!!a.counter)));
    const first = evidence.map(items => items[0]?.row).filter(Boolean);
    const more = evidence.flatMap(items => items.slice(1).map(x => x.row));
    const actual = direct.test(prompt) && !/入选|备选|候选|门槛/.test(prompt);
    if (actual && missing) first.push(missing);
    requireInput(!actual || first.length || d.status === "unavailable",
      "现有消费者自述与选择理由没有匹配所问条件，请补充同一条件下的原话。");
    const selected = actual || !factors.length ? [] : focus(factors, prompt, terms);
    const order = tradeoff.test(prompt) ? ["compare", "shortlist", "other"] : ["shortlist", "compare", "other"];
    const main = order.map(stage => factors.find(x => x.stage === stage)?.row).filter(Boolean);
    const relevant = selected.map(f => f.row);
    const lead = actual ? first : [...(relevant.length ? relevant : main).slice(0, 2), ...first];
    const primary = lead.slice(0, 4);
    const rest = actual ? more : [...(relevant.length ? relevant : factors.map(f => f.row)), ...more];
    const optional = rest.filter(row => !primary.includes(row)).slice(0, 2);
    return { subjects: [d.product.model], primary, optional,
      ...(actual || relevant.length ? { headline: data.report.title } : {}),
      actions: actual || !factors.length ? [data.report.focus] : [
        "建议先确认顾客的必备条件，资料缺失时保留待核，实测不满足时再排除。",
        "建议提供对照款完整型号，按相同条件比较，再核对顾客实际取舍的原话。",
      ] };
  },
};
