import { requireInput } from "../study-kit.mjs";

const neighboring = /市场位置|地位|增长|增速|份额|销量|销售额|销额|成交量|容量有多大|市场容量|规模|排名|排第|竞争格局|竞争强度|集中|分散|领先|优势|弱点|薄弱|强弱|布局|需求地图|消费者洞察|产品价值地图|竞争压力|直接竞品|调价|机会|风险|值得关注/;
const structure = /市场(?:全景)?地图|市场.{0,8}(?:分成|划分|怎么分|如何分|分几|分哪|哪几块|怎么切)|(?:怎么|如何)划分.{0,6}市场|(?:分成|分哪|分几|哪些|哪几|多少个?|几个|参加|同时进).{0,4}(?:细分市场|基础市场|价值战场|市场|战场)/;
const membership = /成员|清单|名单|哪些机型|哪些款|多少款|选购|怎么划|按什么分|交集|并集|差集|重叠|重合|同时|归属|M\d+-\d+/i;
const gaps = [
  ["base_only", /(?:仅有?|只有|只进了?)(?:基础|补充)市场|(?:没有|缺少|暂无)(?:直接)?战场(?:关系|关联)|没(?:有)?进(?:入)?(?:任何)?(?:价值)?战场/],
  ["unassigned", /未归属|未归类|尚未分到市场|没有基础市场归属/],
  ["conflict", /归属(?:有)?冲突|市场冲突/],
];
const code = /\bM\d+-\d+\b/gi;
const quotedMarket = /(?:基础市场|细分市场|市场)\s*[为是]?\s*[「“"]([^」”"]+)[」”"]/gu;
const doorMarket = /(?:单门与两门|多门|三门|对开门)冰箱/g;

function match({ prompt, models }) {
  if (models.length || neighboring.test(prompt)) return 0;
  if (structure.test(prompt) || gaps.some(([, pattern]) => pattern.test(prompt))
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
  // A market name or field code goes to the catalog verbatim. Never expand a
  // constrained request (brand, capacity, informal field name) to the category.
  const rest = prompt.replace(quotedMarket, "").replace(doorMarket, "").replace(code, "")
    .replace(bands[0] ?? "", "").replace(/平台电商|专业电商/g, "");
  const scope = rest.replace(/专家分析|麻烦|请问|帮我|看看|看一下|给我|画一张|查一下|查询|梳理|介绍|整个|一下|所有|现在|目前|这类|一张|分析|怎么|如何|划分|按价格|按规格|只看|只查|仅看|请|的|\s/g, "");
  requireInput(!/[\d%％]|品牌|本品|我品|限定|排除|剔除|除了|不含|去掉|以上|以下|以内|[「“"]|第.页|下一页|风冷|嵌入|保鲜|净味|除菌|节能|对开门|多门|双门|三门|低端|高端|中端|大容量/.test(rest)
    && !/[\p{L}]{2,}(?:冰箱|洗衣机|彩电|电视|空调|油烟机|冰柜|热水器)/u.test(scope)
    && !/(?:只看|只查|仅看|只要).{1,8}(?:战场|市场|机型)/.test(rest.replace(/(?:只看|只查|仅看|只要)(?:基础市场|价值战场|战场|市场)/g, "")),
    "请用目录中的市场全名（如市场「多门冰箱」）、战场编码或已发布价带标签。品牌、任意规格和指定页暂不支持。");
  return { category_code: category, ...(channel && { channel }), ...selected };
}

function check(condition) {
  if (!condition) throw new Error("市场地图的范围、成员或引用与本次请求不一致。");
}

const number = n => Number.isSafeInteger(n) && n >= 0;

function verifyCounts(page, counts) {
  const { markets, selection: q, matches } = page;
  check([counts.with_fields, counts.multiple, counts.max_fields, counts.links, counts.missing_questions,
    counts.supplement, counts.graph_only_base, counts.unassigned, counts.conflicts].every(number)
    && counts.multiple <= counts.with_fields && counts.missing_questions <= counts.links
    && counts.links >= counts.with_fields + counts.multiple && counts.links <= counts.with_fields * counts.max_fields
    && (counts.max_fields > 1) === (counts.multiple > 0)
    && counts.max_fields <= Math.max(0, ...markets.map(m => m.fields.length))
    && counts.with_fields + counts.supplement + counts.graph_only_base + counts.unassigned + counts.conflicts === matches
    && (q.coverage !== "base_only" || counts.supplement + counts.graph_only_base === matches));
  if (q.coverage === "all" && !q.fields.length && !q.band) {
    const groups = markets.filter(m => !q.market || q.market === m.name);
    check(counts.with_fields === groups.reduce((n, g) => n + g.with_fields, 0)
      && counts.links === groups.flatMap(m => m.fields).reduce((n, f) => n + f.count, 0)
      && counts.unassigned === (q.market ? 0 : page.unassigned)
      && counts.conflicts === (q.market ? 0 : page.conflicts));
  }
}

function verifyPage(data, args) {
  const page = data.market_map;
  const q = page?.selection;
  check(page?.question_id === "MR-03" && page.method_version === "1.0" && page.coverage === "authorized_subset"
    && page.scope?.category_code === args.category_code && page.version && page.version === data.version
    && page.scope.snapshot === data.provenance?.snapshot_id && q && !q.sku && q.lookup === "sku"
    && q.coverage === (args.coverage ?? "all") && q.operation === (args.operation ?? "intersection")
    && ["channel", "market", "band"].every(key => (q[key] ?? undefined) === args[key])
    && Array.isArray(q.fields) && JSON.stringify(q.fields) === JSON.stringify(args.fields ?? []));
  const { markets, members, matches, authorized, unassigned, conflicts, participation: counts } = page;
  check(Array.isArray(markets) && Array.isArray(members)
    && [matches, authorized, unassigned, conflicts].every(number) && matches <= authorized
    && page.offset === 0 && members.length === Math.min(args.limit ?? 5, matches)
    && page.next_offset === (matches > members.length ? members.length : null)
    && new Set(members.map(m => m.sku)).size === members.length
    && new Set(markets.map(m => m.name)).size === markets.length
    && markets.every(m => m.name && number(m.count) && number(m.with_fields) && m.with_fields <= m.count
      && Array.isArray(m.fields) && m.fields.every(f => f.code && f.name && number(f.count) && f.count <= m.with_fields))
    && markets.reduce((n, m) => n + m.count, unassigned + conflicts) === authorized);
  const market = markets.find(m => m.name === q.market);
  check(!q.market || (market && q.fields.every(c => market.fields.some(f => f.code === c))
    && (!q.band || market.labels?.includes(q.band))));
  check(!q.channel || (page.channels.includes(q.channel) && page.price_period && page.band_basis));
  if (q.fields.length === 2) {
    const overlap = page.overlap;
    check(overlap?.[q.operation] === matches && [overlap.intersection, overlap.union, overlap.left_only,
      overlap.right_only].every(number) && overlap.union <= market.count
      && overlap.union === overlap.intersection + overlap.left_only + overlap.right_only);
  } else check(!page.overlap);
  if (q.coverage === "all" && !q.fields.length && !q.band) check(matches === (market?.count ?? authorized));
  if (q.coverage === "base_only" && !q.band) {
    check(matches === (market ? [market] : markets).reduce((n, m) => n + m.count - m.with_fields, 0));
  }
  if (q.coverage === "unassigned") check(matches === unassigned);
  if (q.coverage === "conflict") check(matches === conflicts);
  if (counts) verifyCounts(page, counts);
  for (const m of members) {
    const group = markets.find(g => g.name === m.market);
    check(m.sku && m.model && (!market || m.market === q.market) && (!q.band || m.band === q.band)
      && (group ? ["graph", "supplement"].includes(m.source) : !m.market && ["unassigned", "conflict"].includes(m.source))
      && Array.isArray(m.fields) && (m.source === "graph" || !m.fields.length)
      && new Set(m.fields.map(f => f.code)).size === m.fields.length
      && m.fields.every(f => group.fields.some(g => g.code === f.code && g.node === f.node))
      && (q.coverage === "all" || (q.coverage === "base_only" ? group && !m.fields.length : m.source === q.coverage)));
    const [a, b] = q.fields.map(c => m.fields.some(f => f.code === c));
    if (q.fields.length) check(({ intersection: a && (q.fields.length === 1 || b), union: a || b,
      left_only: a && !b, right_only: b && !a })[q.operation]);
  }
  return page;
}

function present(data, { args, prompt }) {
  const page = verifyPage(data, args);
  const paths = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  const byPath = new Map();
  for (const f of data.report.findings) {
    const e = paths.get(f.evidence_refs[0]);
    check(f.evidence_refs.length === 1 && e && e.excerpt === f.detail
      && /^\/market_map(?:\/|$)/.test(e.field_path) && !byPath.has(e.field_path));
    byPath.set(e.field_path, f);
  }
  const take = path => byPath.get("/market_map" + path);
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
      else if (all && (!take("/markets") || /规格|价[位格带]|划分/.test(prompt))) optional.push(take(path));
      if (!q.band && details.length) {
        if (q.fields.length === 1) primary.push(...details);
        else optional.push(...details);
      }
    }
  }
  return { subjects: [], primary, optional: optional.slice(0, 4),
    actions: [page.next_offset ? "建议沿用本次版本和筛选条件翻完机型清单，再按机型编码核对归属。"
      : "建议先核对归属缺口，再按同版机型清单查看选购依据。"] };
}

export default { match, args, present };
