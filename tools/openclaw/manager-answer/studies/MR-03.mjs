import { createHash } from "node:crypto";
import { requireInput } from "../study-kit.mjs";
import { competitionGoals } from "./CR-03-intent.mjs";
import { marketName as quotedMarket } from "./market-scope.mjs";

const neighboring = /市场位置|地位|增长|增速|份额|销量|销售额|销额|成交量|容量有多大|市场容量|规模|排名|排第|竞争格局|竞争强度|集中|分散|领先|优势|弱点|薄弱|强弱|布局|需求地图|消费者洞察|产品价值地图|竞争压力|直接竞品|调价|机会|风险|值得关注|卖得|热销|畅销|值得买|受欢迎/;
const structure = /市场(?:全景)?地图|市场.{0,8}(?:分成|划分|怎么分|如何分|分几|分哪|哪几块|怎么切)|(?:怎么|如何)划分.{0,6}市场|(?:分成|分哪|分几|哪些|哪几|多少个?|几个|参加|同时进).{0,4}(?:细分市场|基础市场|价值战场|市场|战场)/;
const membership = /成员|清单|名单|哪些机型|哪些款|多少款|选购|怎么划|按什么分|交集|并集|差集|重叠|重合|同时|归属|M\d+-\d+/i;
const gaps = [
  ["base_only", /(?:仅有?|只有|只进了?)(?:基础|补充)市场|(?:没有|缺少|暂无)(?:直接)?战场(?:关系|关联)|没(?:有)?进(?:入)?(?:任何)?(?:价值)?战场/],
  ["unassigned", /未归属|未归类|尚未分到市场|没有基础市场归属/],
  ["conflict", /归属(?:有)?冲突|市场冲突/],
];
const code = /\bM\d+-\d+\b/gi;
const doorMarket = /(?:单门与两门|多门|三门|对开门)冰箱/g;

function match({ prompt, models, category }) {
  if (models.length) return 0;
  const goals = competitionGoals(prompt);
  if (goals) return goals.catalog ? 2 : 0;
  const named = prompt.match(quotedMarket) || prompt.match(doorMarket);
  prompt = prompt.replace(quotedMarket, "市场");
  if (neighboring.test(prompt)) return 0;
  // A period's change in sales mix belongs to MR-04. An undated catalog
  // question about the number of models in a market still belongs here.
  if (/占比|各占/.test(prompt) && /周|W\d\d|平台电商|专业电商|成交|升降|上升|下降/i.test(prompt)
    && !/款数|多少款|机型数|成员数/.test(prompt)) return 0;
  if (named && (membership.test(prompt) || /的机型|有哪几款/.test(prompt))) return 2;
  if (structure.test(prompt) || /市场(?:都)?有哪些[？?]?$|(?:一款|一台).{0,6}进好几个场/.test(prompt)
      || (category && /怎么分块/.test(prompt)) || gaps.some(([, pattern]) => pattern.test(prompt))
      || (/市场|战场/.test(prompt) && membership.test(prompt))) return 2;
  return /(?:细分市场|基础市场|价值战场)(?:有哪些|怎么分|都有什么|怎么划分|[？?]?$)|(?:冰箱|洗衣机|彩电|空调|品类).{0,4}分(?:哪|几).{0,3}(?:块|类|档)/.test(prompt) ? 1 : 0;
}

function selection(prompt) {
  const names = [...prompt.matchAll(quotedMarket)].map(m => m[1].trim());
  const rest = prompt.replace(quotedMarket, "");
  names.push(...(rest.match(doorMarket) ?? []));
  const [market] = names;
  requireInput(new Set(names).size <= 1 && !names.includes(""), "请指定一个基础市场，或直接查看品类全图。");
  const fields = (rest.match(code) ?? []).map(c => c.toUpperCase());
  const filters = gaps.filter(([, pattern]) => pattern.test(rest));
  requireInput(filters.length <= 1 && !(fields.length && filters.length), "请分别查询战场成员和每种归属缺口。");
  const coverage = filters[0]?.[0];
  requireInput(!market || !coverage || coverage === "base_only", "未归属和冲突机型请按品类查询。");
  requireInput(!fields.length || (market && fields.length <= 2 && fields.length === new Set(fields).size),
    "请按目录给出基础市场全名和同一市场内一至两个不同的战场编码。");
  const args = { ...(market && { market }), ...(coverage && { coverage }), ...(fields.length && { fields }) };
  requireInput(fields.length === 2 || !/交集|并集|差集|仅前者|仅后者/.test(rest),
    "请给出基础市场全名和要比较的两个战场编码。");
  if (fields.length === 2) {
    const operations = [
      ["union", /并集|至少一个|去重合计|合起来/],
      ["intersection", /交集|共同|同时|都进|重叠|重合(?!计)/],
      ["left_only", /仅前者|只有前者|只进前者/],
      ["right_only", /仅后者|只有后者|只进后者/],
    ].filter(([, pattern]) => pattern.test(rest));
    requireInput(operations.length === 1, "请说明查交集、并集、仅前者还是仅后者。");
    args.operation = operations[0][0];
  }
  return args;
}

// Remove only actual request slots and the language used to ask about the map.
// An unconsumed qualifier can be an unknown brand, a longer market name or a
// negation. Dropping any of them could reverse the question or widen its scope.
const mapWords = new RegExp([
  /专家分析|麻烦|请问|帮我|给我|想了解|想知道|想看|看看|看一下|画一张|查一下|查询|梳理|介绍|说明|解释|分析|列出|列一下|给出|展示|请|一下/,
  /冰箱|洗衣机|空调|彩电|电视|电热水器|油烟机|冰柜|品类|全品类|整个|全部|所有|现在|目前|这类/,
  /市场全景地图|市场地图|细分市场|基础市场|价值战场|基础归属|市场|战场|全图|目录|地图|分界|边界|结构|规格组合|规格|价格带|价带|价位|价格|分档/,
  /消费者|顾客|围绕|选购问题|购买问题|选购|比较|涉及|关注|入场依据|入场理由|依据|理由|原因|为什么|哪些|哪几|哪|多少|几个|好几个|几/,
  /同一台|同一款|同一个|同一|同款|一台|一款|一个|一张|产品|机型|型号|成员|名单|清单|款|台|个|种|块|类|档/,
  /仅前者|仅后者|只有前者|只有后者|只进前者|只进后者|交集|并集|差集|去重合计|至少一个|合起来|共同|同时|都进|重叠|重合|去重|多场|多个/,
  /怎么|如何|按什么|什么|划分|分成|分块|归属|分|切|划|最多|一共|具体|不同|可以|可不可以|能不能|能否|能|参加|参与|进入|进|入场|关联|对应|覆盖|有没有|还有|有|是|都|还/,
  /以及|或者|和|与|及|等|按|在|各|里|中|内|的|了|吗|呢|啊|场|[\s，,。.!！、？?：:；;（）()]/,
].map(r => r.source).join("|"), "gu");

// Keep 看 and 含 meaningful in filters. Only a leading request and an
// unambiguous question about the constituents of a market can be elided.
const requestPrefix = /^\s*(?:(?:请你?|麻烦你?|帮我|给我|我想|能否|能不能|可以|再|先)\s*)*(?:打开|查看|看一下|看一看|看看|看下|看)\s*/u;
const composition = /市场(?:里面|里|中|内)?(?:都)?(?:包含|包括|涵盖|含)(?=(?:哪些|哪几(?:个|类|种)?|多少个?|几个)(?:细分市场|基础市场|价值战场|战场|机型|成员))/gu;

function confirmScope(prompt, selected, channel) {
  requireInput(!/排除|剔除|除去|除了|除外|去掉|不看|不要|不含|不包括|以外|之外|非/.test(prompt),
    "暂不支持排除市场，请指定要查看的基础市场全名。");
  let rest = prompt.replace(requestPrefix, "").replace(quotedMarket, " ").replace(doorMarket, " ")
    .replace(code, " ").replace(composition, "市场");
  if (channel) rest = rest.replaceAll(channel, " ");
  if (selected.band) rest = rest.replace(/(?:低于\d+|\d+至低于\d+|\d+及以上)\s*元?/, " ");
  if (selected.coverage) rest = rest.replace(gaps.find(([key]) => key === selected.coverage)[1], " ");
  if (selected.market || selected.coverage) rest = rest.replace(/只看|只查|仅看|仅查|只要|限定为|限于/g, " ");
  requireInput(!rest.replace(mapWords, ""),
    "请用目录中的市场全名（如市场「多门冰箱」）、战场编码或已发布价带标签。品牌、任意规格和指定页暂不支持。");
}

function args({ prompt, models, category, channel, channels = [], dates = [], dimension }) {
  requireInput(category && !models.length, "请指定一个品类查询市场地图，单款请另查市场位置。");
  requireInput(!dates.length && channels.length <= 1 && !dimension && !/本周|这周|季度|同比|环比|在售|动销/.test(prompt),
    "市场归属取当前发布版，分档只能按一个渠道的已发布周查询。");
  const selected = selection(prompt);
  const bands = prompt.match(/(?:低于\d+|\d+至低于\d+|\d+及以上)/g) ?? [];
  if (bands.length) {
    requireInput(bands.length === 1 && selected.market && channel, "请给出一个基础市场、渠道及目录中的单个价带标签。");
    selected.band = bands[0];
  }
  confirmScope(prompt, selected, channel);
  return { category_code: category, include_membership_summary: true, ...(channel && { channel }), ...selected };
}

function check(condition) {
  if (!condition) throw new Error("市场地图的范围、成员或引用与本次请求不一致。");
}

const number = n => Number.isSafeInteger(n) && n >= 0;

const shortName = (name, market) => name.startsWith(market + " · ") ? name.slice(market.length + 3) : name;

// Reproduce Writer.finish on the unmodified MCP report. The identity covers the
// page, original ordered questions, answers and evidence, not the rendered card.
function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") {
    return "{" + Object.keys(value).sort().map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  }
  return JSON.stringify(value);
}

function verifyIdentity(data, args) {
  const { version, summary, market_map: page, report, follow_ups, provenance, analysis_id } = data;
  const { lookup, ...selection } = page.selection;
  const query = { ...selection, category_code: args.category_code, offset: page.offset, limit: args.limit ?? 5,
    displayed_summary: args.displayed_summary ?? null };
  const original = ["suggestions-v1", "MarketData", { version, summary, market_map: page }, query,
    report, follow_ups, provenance.evidence];
  check(!data.reply && lookup === "sku" && follow_ups.length === 3
    && createHash("sha256").update(canonical(original)).digest("hex") === analysis_id);
}

function verifyExample(page, counts) {
  const x = counts.example;
  if (!counts.with_fields) return check(x === null);
  const group = page.markets.find(g => g.name === x?.market);
  check(group && x.sku && x.node && x.market_node && x.model && (!page.selection.market || page.selection.market === x.market)
    && x.field_codes.length === counts.max_fields && new Set(x.field_codes).size === counts.max_fields
    && x.field_codes.every(code => group.fields.some(f => f.code === code))
    && x.proofs.length <= Math.min(counts.max_fields, 2) && new Set(x.proofs.map(p => p.code)).size === x.proofs.length
    && x.proofs.length >= Math.min(2, counts.max_fields - counts.missing_questions));
  const row = page.members.find(r => r.sku === x.sku);
  if (!page.next_offset && !page.offset) check(row && page.members.find(r => r.fields.length === counts.max_fields) === row);
  if (row) check(row.model === x.model && row.market === x.market && row.node === x.node && row.market_node === x.market_node
    && canonical(row.fields.map(f => f.code)) === canonical(x.field_codes));
  for (const p of x.proofs) {
    const field = group.fields.find(f => f.code === p.code);
    check(x.field_codes.includes(p.code) && p.sku === x.sku && p.relation === "购买问题支持入场"
      && field.node === p.source && field.name === p.name && p.question_number && p.target && p.target === p.question.node
      && p.question.role && p.question.factor && p.question.question);
    if (row) check(row.fields.some(f => f.code === p.code && f.role === p.role
      && f.questions.some(q => canonical(q) === canonical(p.question))));
  }
}

function verifyCounts(page, counts) {
  const { markets, selection: q, matches } = page;
  const bins = counts.distribution;
  const total = fn => bins.reduce((n, b) => n + b.members * fn(b.fields), 0);
  check(counts.method_version === "1.0" && Array.isArray(bins)
    && bins.every(({ fields, members }, i) => number(fields) && number(members) && members > 0
      && (!i || bins[i - 1].fields < fields))
    && total(() => 1) === matches && total(k => k > 0) === counts.with_fields
    && total(k => k > 1) === counts.multiple && total(k => k) === counts.links
    && (bins.at(-1)?.fields || null) === counts.max_fields
    && counts.tied === (counts.with_fields ? bins.at(-1).members : 0)
    && number(counts.overlapping_pairs) && (counts.overlapping_pairs > 0) === (counts.multiple > 0)
    && counts.overlapping_pairs <= total(k => k * (k - 1) / 2)
    && [counts.missing_questions, counts.supplement, counts.graph_only_base, counts.unassigned, counts.conflicts].every(number)
    && counts.missing_questions <= counts.links && counts.max_fields <= Math.max(0, ...markets.map(m => m.fields.length))
    && counts.with_fields + counts.supplement + counts.graph_only_base + counts.unassigned + counts.conflicts === matches
    && (q.coverage !== "base_only" || counts.supplement + counts.graph_only_base === matches));
  if (q.coverage === "all" && !q.fields.length && !q.band) {
    const groups = markets.filter(m => !q.market || q.market === m.name);
    check(counts.with_fields === groups.reduce((n, g) => n + g.with_fields, 0)
      && counts.supplement === groups.reduce((n, g) => n + g.supplement, 0)
      && counts.links === groups.flatMap(m => m.fields).reduce((n, f) => n + f.count, 0)
      && counts.unassigned === (q.market ? 0 : page.unassigned)
      && counts.conflicts === (q.market ? 0 : page.conflicts));
  }
  for (const m of page.members) {
    const bin = bins.find(b => b.fields === m.fields.length);
    check(bin && bin.members >= page.members.filter(r => r.fields.length === m.fields.length).length);
  }
  verifyExample(page, counts);
}

function verifyPage(data, args) {
  const page = data.market_map;
  const q = page?.selection;
  check(page?.question_id === "MR-03" && page.method_version === "1.0" && page.coverage === "authorized_subset"
    && page.scope?.category_code === args.category_code && page.version && page.version === data.version
    && (!args.version || data.version === args.version) && page.weekly_version === data.provenance?.weekly_version
    && page.scope.snapshot === data.provenance?.snapshot_id && q && !q.sku && q.lookup === "sku"
    && q.coverage === (args.coverage ?? "all") && q.operation === (args.operation ?? "intersection")
    && ["channel", "market", "band"].every(key => (q[key] ?? undefined) === args[key])
    && Array.isArray(q.fields) && JSON.stringify(q.fields) === JSON.stringify(args.fields ?? []));
  const { markets, members, matches, authorized, unassigned, conflicts, participation: counts } = page;
  check(Array.isArray(markets) && Array.isArray(members)
    && [matches, authorized, unassigned, conflicts].every(number) && matches <= authorized
    && page.offset === (args.offset ?? 0) && (!page.offset || (args.version && page.offset < matches))
    && members.length === Math.min(args.limit ?? 5, matches - page.offset)
    && page.next_offset === (matches > page.offset + members.length ? page.offset + members.length : null)
    && new Set(members.map(m => m.sku)).size === members.length
    && new Set(markets.map(m => m.name)).size === markets.length
    && markets.every(m => m.name && number(m.count) && number(m.with_fields) && m.with_fields <= m.count
      && number(m.supplement) && m.supplement <= m.count - m.with_fields
      && Array.isArray(m.fields) && new Set(m.fields.map(f => f.code)).size === m.fields.length
      && m.fields.every(f => f.code && f.name && f.node && number(f.count) && f.count <= m.with_fields)));
  check(markets.every(m => Array.isArray(m.specs) && m.specs.every(row => row.length === m.spec_fields.length)
      && (!m.cuts_cny || (page.band_basis && page.price_period && m.labels.length === m.cuts_cny.length + 1
        && m.cuts_cny.every((cut, i) => number(cut) && (!i || cut > m.cuts_cny[i - 1])))))
    && markets.reduce((n, m) => n + m.count, unassigned + conflicts) === authorized);
  const market = markets.find(m => m.name === q.market);
  check(!q.market || (market && q.fields.every(c => market.fields.some(f => f.code === c))
    && (!q.band || market.labels?.includes(q.band))));
  check(!q.channel || (page.channels.includes(q.channel) && page.price_period && page.band_basis && page.weekly_version));
  if (q.fields.length === 2) {
    const overlap = page.overlap;
    check(overlap?.[q.operation] === matches && [overlap.intersection, overlap.union, overlap.left_only,
      overlap.right_only].every(number) && overlap.union <= market.count
      && overlap.union === overlap.intersection + overlap.left_only + overlap.right_only);
    if (!q.band) {
      const [a, b] = q.fields.map(c => market.fields.find(f => f.code === c).count);
      check(a === overlap.intersection + overlap.left_only && b === overlap.intersection + overlap.right_only);
    }
  } else check(!page.overlap);
  if (q.coverage === "all" && !q.fields.length && !q.band) check(matches === (market?.count ?? authorized));
  if (q.coverage === "base_only" && !q.band) {
    check(matches === (market ? [market] : markets).reduce((n, m) => n + m.count - m.with_fields, 0));
  }
  if (q.coverage === "unassigned") check(matches === unassigned);
  if (q.coverage === "conflict") check(matches === conflicts);
  if (args.include_membership_summary) check(counts);
  for (const m of members) {
    const group = markets.find(g => g.name === m.market);
    check(m.sku && m.model && (!market || m.market === q.market) && (!q.band || m.band === q.band)
      && (group ? ["graph", "supplement"].includes(m.source) : !m.market && ["unassigned", "conflict"].includes(m.source))
      && Array.isArray(m.fields) && (m.source === "graph" || !m.fields.length)
      && new Set(m.fields.map(f => f.code)).size === m.fields.length
      && m.fields.every(f => group.fields.some(g => g.code === f.code && g.node === f.node && g.name === f.name))
      && (q.coverage === "all" || (q.coverage === "base_only" ? group && !m.fields.length : m.source === q.coverage)));
    const [a, b] = q.fields.map(c => m.fields.some(f => f.code === c));
    if (q.fields.length) check(({ intersection: a && (q.fields.length === 1 || b), union: a || b,
      left_only: a && !b, right_only: b && !a })[q.operation]);
  }
  if (counts) verifyCounts(page, counts);
  return page;
}

function verifySegment(page, market, finding) {
  const q = page.selection;
  check(!q.market || q.market === market.name);
  let detail = `共 ${market.count} 款，其中 ${market.with_fields} 款关联 ${market.fields.length} 个战场，` +
    `${market.count - market.with_fields} 款仅有基础市场归属。`;
  if (market.specs.length) {
    const values = market.specs.map(row => row.map((value, i) =>
      page.participation ? market.spec_fields[i] + "为" + value : value).join("＋"));
    detail += "规格组合为" + values.join("、") + "。";
  }
  if (page.participation && !q.fields.length && q.coverage === "all" && market.fields.length) {
    detail += "战场包括" + market.fields.map(f => f.code + " " + shortName(f.name, market.name)).join("、") + "。";
  }
  if (market.cuts_cny?.length) detail += "价格带（元）为" + market.labels.join("、") + "。";
  if (market.priced !== null) {
    check(q.channel && number(market.priced) && market.priced <= market.count);
    detail += `${q.channel}同期可计算均价 ${market.priced} 款，缺有效均价 ${market.count - market.priced} 款。`;
  }
  check(finding.label === market.name + "（全部授权机型）" && finding.detail === detail && finding.confidence === "coverage");
}

function verifyAnswers(data, references, byPath) {
  const page = data.market_map;
  const root = byPath.get("/market_map");
  const known = new Map([
    ["还有多少款没有确定市场归属？", root.detail + "待核机型单列，不分摊到市场。"],
    ["跨战场的机型怎么统计？", "以机型为单位，同款可参与多个战场。看合计时取并集去重。"],
    ["能从机型数判断市场份额吗？", "还需要同渠道、同业务期的成交量额及可比市场分母。"],
  ]);
  for (const item of data.follow_ups) {
    const e = references.get(item.evidence_refs[0]);
    check(e && item.evidence_refs.length === 1);
    if (e.field_path === "/market_map") {
      check(known.get(item.question) === item.answer && e.excerpt === root.detail);
    } else if (e.field_path === "/market_map/overlap") {
      check(page.overlap && item.question === "两个战场各有多少款独有机型？"
        && item.answer === e.excerpt + "查看对应的单侧清单可逐款核对，仅比较这两个战场。");
    } else {
      const match = /^\/market_map\/markets\/(0|[1-9]\d*)\/(fields|supplement)$/.exec(e.field_path);
      const m = match && page.markets[Number(match[1])];
      check(m && (!page.selection.market || m.name === page.selection.market));
      if (match[2] === "supplement") {
        check(m.supplement > 0 && e.excerpt === String(m.supplement)
          && item.question === m.name + "有多少款只有补充市场资料？"
          && item.answer === m.supplement + " 款。仅计入基础市场，不推断其参与的战场。");
      } else {
        const high = Math.max(...m.fields.map(f => f.count));
        const leaders = m.fields.filter(f => f.count === high).map(f => "「" + shortName(f.name, m.name) + "」");
        const lead = leaders.join("、") + (leaders.length > 1 ? "并列，各关联" : "关联") + " " + high + " 款。";
        check(leaders.length && item.question === m.name + "中，哪个选购方向关联的机型最多？"
          && e.excerpt === lead && item.answer === lead + "机型覆盖数不能代表消费者偏好强弱。");
      }
    }
  }
}

function verifyTotals(page, take) {
  const q = page.selection, c = page.participation;
  if (page.overlap) {
    const group = page.markets.find(m => m.name === q.market);
    const [a, b] = q.fields.map(code => shortName(group.fields.find(f => f.code === code).name, q.market));
    const o = page.overlap;
    check(take("/overlap")?.detail === `共同 ${o.intersection} 款，去重合计 ${o.union} 款。` +
      `仅关联「${a}」${o.left_only} 款，仅关联「${b}」${o.right_only} 款。`);
  }
  if (!c) return;
  if (!q.market && q.coverage === "all" && page.markets.length) {
    const directory = take("/markets");
    check(directory?.label === "基础市场" && page.markets.every(m => directory.detail.includes(m.name + " " + m.count + " 款")));
  }
  const finding = take("/participation");
  check(Boolean(finding) === Boolean(page.matches));
  if (finding) {
    check(finding.label === "战场覆盖" && finding.confidence === "coverage" &&
      finding.detail.startsWith(`本次命中 ${page.matches} 款，${c.with_fields} 款有直接战场关系，其中 ${c.multiple} 款参与多个战场。`));
    if (c.max_fields) check(finding.detail.includes(`单款最多参与 ${c.max_fields} 个战场，达到这一数量的有 ${c.tied} 款。` +
      `共 ${c.links} 条入场关系，${c.overlapping_pairs} 对战场有共同机型。`));
    else check(!finding.detail.includes("单款最多"));
  }
}

function verifiedFindings(data, { args }) {
  const page = verifyPage(data, args);
  const evidence = data.provenance.evidence;
  const paths = new Map(evidence.map(e => [e.evidence_id, e]));
  check(paths.size === evidence.length);
  const byPath = new Map();
  for (const f of data.report.findings) {
    const e = paths.get(f.evidence_refs[0]);
    check(f.evidence_refs.length === 1 && e && e.excerpt === f.detail
      && /^\/market_map(?:\/|$)/.test(e.field_path) && !byPath.has(e.field_path));
    byPath.set(e.field_path, f);
  }
  const take = path => byPath.get("/market_map" + path);
  check(take("")?.detail === `本品类授权 ${page.authorized} 款，未归属 ${page.unassigned} 款，归属冲突 ${page.conflicts} 款。`);
  verifyTotals(page, take);
  for (const [i, m] of page.markets.entries()) {
    if (page.selection.market && page.selection.market !== m.name) continue;
    const path = "/markets/" + i;
    check(take(path));
    verifySegment(page, m, take(path));
    for (const [j, field] of m.fields.entries()) {
      const item = take(path + "/fields/" + j);
      if (!item) continue;
      check(item.label === shortName(field.name, m.name) && item.detail.includes(" " + field.count + " 款")
        && (!page.participation || item.detail.startsWith(field.code + " 在" + m.name + "全部授权机型中关联 "))
        && (!field.example || (field.example_sku && item.detail.includes(field.example.question)
          && (!page.participation || item.detail.includes("机型 " + field.example_sku + " 的选购问题")))));
    }
  }
  if (page.matches) {
    const list = take("/members");
    check(list?.label === `第 ${page.offset + 1} 至 ${page.offset + page.members.length} 款`
      && list.detail.trim() === page.members.map(m => (m.brand || "") + " " + m.model).join("、").trim());
  }
  const x = page.participation?.example;
  const sample = take("/participation/example");
  check(Boolean(sample) === (x?.proofs.length === 2));
  if (sample) check(sample.detail.includes(x.market + "的 " + x.model) && x.proofs.every(p =>
    sample.detail.includes("「" + shortName(p.name, x.market) + "」依据“" + p.question.question + "”（" +
      (p.role || p.question.role) + "）")));
  verifyAnswers(data, paths, byPath);
  verifyIdentity(data, args);
  return { page, take };
}

function verify(data, ctx) {
  verifiedFindings(data, ctx);
  return true;
}

function present(data, ctx) {
  const { prompt } = ctx;
  const { page, take } = verifiedFindings(data, ctx);
  const primary = [], optional = [];
  const q = page.selection;
  const all = !q.market && q.coverage === "all";
  const segment = page.markets.findIndex(m => m.name === q.market);
  check(take("") && Boolean(take("/members")) === Boolean(page.matches)
    && Boolean(take("/participation")) === Boolean(page.participation && page.matches));
  requireInput(page.participation || !/同时|最多|多个战场|多战场/.test(prompt),
    "该版本没有全量战场覆盖统计，无法从单页判断多战场归属。请按同版完整清单核对。");
  if (all && page.markets.length && page.participation) check(take("/markets"));
  if (q.fields.length === 2) {
    check(take("/overlap"));
    primary.push(take("/overlap"));
  }
  if (all && take("/markets")) primary.push(take("/markets"));
  if (take("/participation")) primary.push(take("/participation"));
  if (take("/participation/example")) optional.push(take("/participation/example"));
  if (!page.participation || !page.matches || q.coverage !== "all") primary.push(take(""));
  if (page.matches && (q.coverage !== "all" || q.fields.length || q.band || /名单|清单|哪些机型/.test(prompt))) {
    primary.push(take("/members"));
  }
  if (q.coverage === "all" && page.matches) {
    for (const [i, m] of page.markets.entries()) {
      if (!all && i !== segment) continue;
      const path = "/markets/" + i;
      check(take(path));
      const details = m.fields.flatMap((f, j) => (!q.fields.length || q.fields.includes(f.code))
        ? [take(path + "/fields/" + j)].filter(Boolean) : []);
      if (q.fields.length) check(details.length === q.fields.length);
      if (q.market && !q.fields.length && !q.band) primary.push(take(path));
      else if (all) optional.push(take(path));
      if (!q.band && details.length) {
        if (q.fields.length === 1) primary.push(...details);
        else optional.push(...details);
      }
    }
  }
  return { subjects: [], primary, optional: optional.slice(0, 9),
    actions: [page.next_offset ? "建议沿用本次版本和筛选条件翻完机型清单，再按机型编码核对归属。"
      : "建议先核对归属缺口，再按同版机型清单查看选购依据。"] };
}

export default { match, args, verify, present };
