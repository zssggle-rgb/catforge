import { createHash } from "node:crypto";
import { requireInput } from "../study-kit.mjs";
import { marketName as quoted, portfolio } from "./market-scope.mjs";
import { competitionGoals } from "./CR-03-intent.mjs";

const measure = /规模|市场容量|盘子|有多大|增长|增速|涨幅|降幅|销量|销额|销售额|量额|卖了多少|成交量|成交额/;
const other = /市场地位|市场位置|增长空间|机会|风险|竞争|集中度|分散|布局|优势|排名|第几|我品|我们|本品|降价|调价|策略|增长靠|产品结构|组合减量|如何选择|怎么选|先查自己|保住|多卖多少/;
const demand = /需求|消费者|消费群体|消费洞察|客群|人群|场景|关注点|用户任务|任务编码|task:|concern:/iu;
const fieldCode = /\bM\d+-\d+\b/gi;
const doors = /(?:单门与两门|多门|三门|对开门)冰箱/g;
const dimensions = { market: "基础市场", sku: "机型", brand: "品牌", price_band: "价格带" };
const share = /份额|占比|各占|占(?:了)?多少/;
const maxPageSize = 30;

function match({ prompt, models, category }) {
  // Mask only the catalog name. A demand or product qualifier outside it
  // still changes the population, even when the question mentions a market.
  const subject = prompt.replace(quoted, " ");
  if (models.length || portfolio.test(subject)) return 0;
  const goals = competitionGoals(prompt);
  if (goals) return goals.size ? 2 : 0;
  if (other.test(subject) ||
    !(measure.test(subject) || share.test(subject)) || /款数|多少款|机型数|成员数/.test(subject)) return 0;
  if (demand.test(subject) || /价值(?!战场)|共同卖点|通用卖点/.test(subject)) return 0;
  if (/市场|战场|哪块|品类|大盘|价带|价格带|品牌构成|各品牌|各机型|各款|平台电商|专业电商/.test(prompt)) return 2;
  return category && (share.test(prompt) || /规模|盘子/.test(prompt)) ? 2 : 0;
}

const weekWords = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const duration = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/g;
const endWeek = /(?:20)?\d{2}W\d{2}/gi;
function windows(prompt) {
  const lengths = [...prompt.matchAll(duration)];
  const count = token => /^\d+$/.test(token) ? Number(token) : weekWords.indexOf(token.replace("两", "二"));
  const weeks = lengths.length ? count(lengths[0][2]) : 1;
  const ends = (prompt.match(endWeek) ?? []).map(w => w.toUpperCase());
  requireInput(weeks >= 1 && weeks <= 13 && lengths.length <= 2 && lengths[0]?.[1] !== "前" &&
    (lengths.length < 2 || (count(lengths[1][2]) === weeks && (lengths[1][1] === "前" || ends.length === 2))),
    "请说明每期一至十三周的等长窗口，例如最近四周对比前四周。");
  requireInput(ends.length <= 2 && ends.every(label => Number.isFinite(monday(label))) &&
    (ends.length < 2 || /对比|比起|相比|对照|对|比|vs/iu.test(prompt.split(endWeek)[1]))
    && !/同比|上月|本月|去年|上周|本周|季度|昨天|截至今天|(?<!截)至\s*(?:20)?\d{2}W/i.test(prompt),
    "请按业务周指定本期末周、对比期末周和每期周数。");
  if (ends.length === 2) requireInput(monday(ends[0]) - monday(ends[1]) >= weeks * weekMs,
    "请先写本期末周，再写等长且不重叠的上一期末周。");
  return { weeks, ...(ends[0] && { week: ends[0] }), ...(ends[1] && { compare_week: ends[1] }) };
}

function selection(prompt) {
  const rest = prompt.replace(quoted, " ");
  const names = [...prompt.matchAll(quoted)].map(m => m[1].trim()).concat(rest.match(doors) ?? []);
  const fields = (rest.match(fieldCode) ?? []).map(code => code.toUpperCase());
  const market = names[0];
  requireInput(!names.includes("") && new Set(names).size <= 1 && fields.length <= 2 &&
    new Set(fields).size === fields.length && (!fields.length || market),
    "请给出目录里的一个基础市场全名和同一市场内的战场编码。");
  const operations = [["intersection", /交集|共同|同时进入|重叠/], ["union", /并集|去重合计|合起来/],
    ["left_only", /仅前者|只进前者/], ["right_only", /仅后者|只进后者/]].filter(([, re]) => re.test(rest));
  requireInput((fields.length === 2 ? operations.length === 1 : !operations.length) &&
    (fields.length || !/战场/.test(rest)), "请指定市场与战场编码。比较两场请说明交集、并集、仅前者或仅后者。");
  const gaps = [["base_only", /仅基础市场|只有基础归属/], ["conflict", /归属冲突/], ["unassigned", /未归属/]]
    .filter(([, re]) => re.test(rest));
  const coverage = gaps[0]?.[0];
  requireInput(gaps.length <= 1 && !(coverage && (fields.length || (market && coverage !== "base_only"))),
    "请单独查看一种归属缺口，未归属与冲突按品类查看。");
  return { ...(market && { market }), ...(fields.length && { fields }),
    ...(operations.length && { operation: operations[0][0] }), ...(coverage && { coverage }) };
}

const mapWords = new RegExp([
  /请问|请你|给我|帮我|麻烦|看看|看一下|看下|想知道|查一下|查询|分析|比较|对照|对比|相比|比起|怎样|怎么样|怎么|如何|哪些|哪个|哪块|什么|多少|多大|谁|请|看|查|对|比|VS/,
  /冰箱|彩电|电视|空调|洗衣机|电热水器|油烟机|冰柜|品类|基础市场|细分市场|市场容量|市场|大盘|盘子|平台电商|专业电商|渠道/,
  /交集|并集|去重合计|合起来|共同|同时进入|重叠|仅前者|仅后者|只进前者|只进后者|价值战场|战场|仅基础市场|只有基础归属|未归属|归属冲突/,
  /规模|构成|组成|结构|份额|占比|占了|占|量额|销量|销售额|销额|成交量|成交额|成交|卖了|主品牌|品牌|价格带|价带|价位|机型|单品|产品|款|按|分/,
  /变化|变动|增长|增速|涨幅|降幅|上升|下降|增加|减少|提升|下滑|变|掉|跌|涨|升|降|最多|最少|最新|最|快|慢|高|低|大|小|情况|分别|整体|全部|总共|本期|对比期|截止到|截至|末周|两期|同款|观察|各/,
  /还是|以及|和|与|及|的|了|有|没|吗|呢|在|里|中|内|从|是|都|[\s，,。！？?！、：:（）()]/,
].map(re => re.source).join("|"), "giu");

// A named market may be the numerator. Filtering the denominator to this
// same market before grouping would turn its share into a tautology.
function namedShare(prompt, scope, dimension) {
  return dimension === "market" && !scope.fields && !scope.coverage && /份额|占/.test(prompt.replace(quoted, " "))
    ? scope.market : undefined;
}

function marketWithinChannel(prompt, channel, market) {
  const text = prompt.replace(/\s/g, "");
  const name = text.indexOf(market.replace(/\s/g, ""));
  const place = text.replace(quoted, label => " ".repeat(label.length)).indexOf(channel);
  if (name < 0 || place < 0) return false;
  // "多门冰箱在专业电商" and "多门冰箱中专业电商" reverse the two roles.
  if (name < place) return text.slice(0, place).endsWith("在");
  // "平台电商近四周多门冰箱" puts the scope first. "平台电商在多门冰箱中"
  // or "平台电商占多门冰箱" asks for the channel itself.
  return !/在|占|份额/.test(text.slice(place + channel.length, name));
}

function confirmDenominator(prompt, text, scope, grouping, channel, target) {
  const plain = text.replace(/\s/g, "");
  if (!/份额|占/.test(plain)) return;

  // Every selected battlefield belongs to one market. Grouping the set
  // by market cannot produce its share of the parent or of the category.
  if (grouping === "market") {
    requireInput(!scope.fields, "战场内只有一个基础市场。请指定在该集合内按品牌、机型或价带看份额，或单独查询集合规模。");
    requireInput(!scope.coverage, "请说明要在这组机型内看哪种构成，或按整个品类查看基础市场份额。");
  }
  const within = grouping !== "market" || /哪块|(?:各|按|哪些|哪个)(?:基础|细分)?市场|基础市场|细分市场/.test(plain);
  const byChannel = /(?:按|分|各|不同|每个)渠道|渠道的(?:销量|销额|销售额)?(?:份额|占比)/.test(plain);
  const scaleAndShare = /(?:规模|市场容量|盘子|有多大|卖了多少).{0,6}[和及与、，,]|(?:占比|份额).{0,6}[和及与、，,](?:市场)?规模/.test(plain);
  const channelAsPart = /(?:中|里|内)的?(?:平台|专业)电商的?(?:销量|销额|销售额|量额)?(?:占|份额)|(?:平台|专业)电商在.{0,10}(?:市场|品牌|品类|价带|机型)/.test(plain);
  const answerable = !channel || (target ? marketWithinChannel(prompt, channel, target) : within || scaleAndShare);
  requireInput((!byChannel || within) && answerable && !channelAsPart,
    "请说明要在各渠道内看基础市场、品牌、机型还是价带的份额。渠道本身占整体的份额尚不可核算。");
}

function args({ category, prompt, models, channel, channels = [], dimension }) {
  requireInput(category && !models.length && !dimension, "请给出一个授权品类，单一品牌或型号请另查市场地位。");
  const subject = prompt.replace(quoted, " ");
  requireInput(channels.length <= 1 && !/全渠道|跨渠道|渠道(?:间|占比|份额|构成)|占.{0,5}渠道|两个渠道|合计渠道|各渠道各占/.test(subject),
    "渠道是否可相加尚未确认，请指定一个渠道，或分渠道查看各自的市场份额。");
  requireInput(!/排除|去掉|剔除|除外|除了|以外|非|不含|不看|不要|不限|不包括/.test(subject),
    "暂不支持排除条件，请明确一个正向选择范围。");
  const scope = selection(prompt);
  const time = windows(subject);
  let rest = subject.replace(doors, " ").replace(fieldCode, " ")
    .replace(duration, " ").replace(endWeek, " ");
  const selected = [["brand", /品牌/], ["sku", /机型|单品|各款|产品/], ["price_band", /价带|价格带|价位/]]
    .filter(([, pattern]) => pattern.test(rest));
  requireInput(selected.length <= 1 && !(selected.length && /按(?:细分|基础)?市场|各(?:细分|基础)市场/.test(rest)),
    "请一次选择一种构成维度，按基础市场、品牌、机型或价带查看。");
  const grouping = selected[0]?.[0] ?? "market";
  const target = namedShare(prompt, scope, grouping);
  confirmDenominator(prompt, rest, scope, grouping, channel, target);
  if (target) {
    requireInput(!/只看|仅看|只查|仅查|限定/.test(rest),
      "请明确是看该市场占品类的份额，还是只在该市场内查看品牌、机型或价带构成。");
  } else if (scope.market || scope.coverage) {
    requireInput(!/占(?:了)?(?:整个|品类|冰箱|大盘|市场|基础市场)|(?:冰箱市场|品类|大盘)(?:中|里|内)/.test(rest),
      "指定市场或战场后只计算集合内的构成。请另按品类查看各基础市场份额。");
    rest = rest.replace(/只看|仅看|只查/g, " ");
  }
  requireInput(!rest.replace(mapWords, ""),
    "请用已发布市场全名和业务周说明范围。单品牌、额外规格或自定价档不能替代完整市场分母。");
  const units = /销量|成交量/.test(rest) && !/销额|销售额|成交额|量额/.test(rest);
  return { category_code: category, view: "size", period_comparison: true,
    comparison_metric: units ? "units" : "revenue", dimension: grouping,
    ...(channel && { channel }), ...time, ...(target ? { limit: maxPageSize } : scope) };
}

function check(value) {
  if (!value) throw Error("市场容量的范围、期间、分母或引用不一致。");
}

const weekMs = 7 * 86400000;
function monday(label) {
  const parsed = /^(?:20)?(\d\d)W(\d\d)$/.exec(label);
  if (!parsed) return NaN;
  const year = 2000 + Number(parsed[1]);
  const jan4 = new Date(Date.UTC(year, 0, 4));
  const start = jan4.getTime() - ((jan4.getUTCDay() + 6) % 7) * 86400000 + (Number(parsed[2]) - 1) * weekMs;
  return new Date(start + 3 * 86400000).getUTCFullYear() === year ? start : NaN;
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const equal = (a, b) => canonical(a) === canonical(b);
const count = n => Number.isSafeInteger(n) && n >= 0;
const digest = value => /^[a-f0-9]{64}$/.test(value);
const sameValue = (a, b) => a == null || b == null ? a === b :
  Math.abs(Number(a) - Number(b)) <= 1e-10 * Math.max(1, Math.abs(Number(a)), Math.abs(Number(b)));

// Weekly quantity and amount have at most four decimals. Subtract before
// converting to Number, so a small change on a large base keeps its sign.
function scaled(value) {
  const match = /^(-?)(\d+)(?:\.(\d{1,4}))?$/.exec(value);
  check(match);
  return BigInt(match[1] + match[2] + (match[3] ?? "").padEnd(4, "0"));
}

function checkWindows(data, args) {
  const { current, previous } = data.windows;
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size === data.weekly_edition.weeks.length && labels.size);
  const end = args.week ? monday(args.week) : Math.max(...labels.keys());
  const prior = args.compare_week ? monday(args.compare_week) : end - args.weeks * weekMs;
  const expected = last => Array.from({ length: args.weeks }, (_, i) => labels.get(last - (args.weeks - 1 - i) * weekMs));
  const before = expected(prior);
  check(current.length > 0 && current.every(Boolean) && equal(current, expected(end)) && prior <= end - args.weeks * weekMs
    && (before.every(Boolean) ? equal(previous, before) : !args.compare_week && !previous.length));
}

function checkIdentity(data, args) {
  const keys = ["scope", "version", "method_version", "summary", "edition", "weekly_edition", "band_basis",
    "price_period", "windows", "selection", "coverage", "dimension", "channels"];
  const payload = Object.fromEntries(keys.map(k => [k, data[k]]));
  const query = { ...data.selection, week: args.week ?? null, weeks: args.weeks, compare_week: args.compare_week ?? null,
    channel: args.channel ?? null, category_code: args.category_code, dimension: args.dimension, offset: args.offset ?? 0,
    limit: args.limit ?? 5, period_comparison: true, comparison_metric: args.comparison_metric,
    displayed_summary: args.displayed_summary ?? null };
  check(hash(["suggestions-v1", "SizingData", payload, query, data.report, data.follow_ups,
    data.provenance.evidence]) === data.analysis_id);
}

function verifyChange(page, metric, total, windows) {
  const split = page.comparison[metric];
  const { fixed, current_only, previous_only, incomplete, unseen } = split;
  const parts = [fixed, current_only, previous_only, incomplete, unseen];
  const known = page.current[metric] != null && page.previous[metric] != null;
  check(split.metric === metric && parts.every(p => count(p.members) && digest(p.evidence_sha256))
    && parts.reduce((n, p) => n + p.members, 0) === total && fixed.members === page.growth.matched_skus
    && current_only.previous_cells === 0 && previous_only.current_cells === 0
    && !unseen.current_cells && !unseen.previous_cells);
  for (const phase of ["current", "previous"]) {
    const cells = phase + "_cells";
    check(parts.every(p => count(p[cells]) && p[cells] <= windows[phase].length * p.members &&
        (p[cells] > 0) === (p[phase] != null))
      && parts.reduce((n, p) => n + p[cells], 0) === page[phase][metric + "_cells"]
      && fixed[cells] === fixed.members * windows[phase].length
      && sameValue(parts.some(p => p[cells]) ? parts.reduce((n, p) => n + Number(p[phase] ?? 0), 0) : null,
        page[phase][metric])
      && fixed[phase] === page.growth[phase + "_" + metric]);
  }
  const contribution = p => scaled(p.current ?? 0) - scaled(p.previous ?? 0);
  for (const p of parts) check(known ? scaled(p.contribution) === contribution(p) : p.contribution === null);
  check(fixed.members ? scaled(split.fixed_delta) === contribution(fixed) : split.fixed_delta === null);
  if (known) {
    const delta = scaled(page.current[metric]) - scaled(page.previous[metric]);
    check(scaled(split.observed_delta) === delta && scaled(split.coverage_delta) === delta - contribution(fixed)
      && scaled(split.coverage_delta) === contribution(current_only) + contribution(previous_only) + contribution(incomplete));
  } else check(split.observed_delta === null && split.coverage_delta === null);
  check(split.opposite === (Number(split.observed_delta) * Number(split.fixed_delta) < 0)
    && sameValue(page.growth[metric + "_pct"], Number(fixed.previous) > 0
      ? Number(split.fixed_delta) * 100 / Number(fixed.previous) : null));
}

function verifyRow(data, page, row) {
  const { key, label, current, previous } = row;
  check(label && (current || previous) && row.evidence_sha256 === hash([page.channel, data.dimension, [key, label],
    data.windows, previous?.evidence_sha256 ?? null, current?.evidence_sha256 ?? null]));
  if (data.dimension === "price_band" && !page.comparison.price_basis_available) check(key === null && label === "未分档");
  for (const phase of ["current", "previous"]) {
    const p = row[phase];
    if (!p) continue;
    check(data.windows[phase].length && digest(p.evidence_sha256) && p.fixed.members <= page.growth.matched_skus
      && ["units", "revenue"].every(m => count(p[m + "_cells"]) && p[m + "_cells"] <= p.observed.observed_cells
        && (p[m + "_cells"] > 0) === (p.observed[m] != null))
      && p.fixed.members <= p.observed.members && p.observed.members <= data.coverage.members);
    for (const scope of ["observed", "fixed"]) {
      const group = p[scope];
      check(group.key === key && group.label === label && count(group.members)
        && count(group.observed_cells) && group.observed_cells <= group.members * data.windows[phase].length);
      for (const m of ["units", "revenue"]) {
        const denominator = scope === "observed" ? page[phase][m] : page.growth[phase + "_" + m];
        const value = group[m];
        check((value == null || (denominator != null && Number(value) >= 0 && Number(value) <= Number(denominator)))
          && sameValue(group[m + "_share_pct"], value != null && Number(denominator) > 0
            ? Number(value) * 100 / Number(denominator) : null));
      }
    }
  }
  for (const scope of ["observed", "fixed"]) {
    for (const m of ["units", "revenue"]) {
      const a = current?.[scope][m + "_share_pct"], b = previous?.[scope][m + "_share_pct"];
      check(sameValue(row[(scope === "fixed" ? "fixed_" : "") + m + "_pp"],
        a == null || b == null ? null : Number(a) - Number(b)));
    }
  }
}

function verifyChannel(data, args, page) {
  const c = page.comparison, total = data.coverage.members;
  check(typeof c?.price_basis_available === "boolean" && (!c.price_basis_available ||
    data.band_basis && data.weekly_edition.weeks.includes(data.price_period)));
  check(c?.method_version === "1.0" && c.metric === args.comparison_metric && digest(c.members_sha256)
    && digest(page.evidence_sha256) && digest(c.evidence_sha256) && c.component_count === page.component_count
    && count(c.component_count) && c.offset === (args.offset ?? 0) && (!c.offset || args.version && c.offset < c.component_count)
    && c.rows.length === Math.min(args.limit ?? 5, c.component_count - c.offset)
    && c.next_offset === page.next_offset && c.next_offset === (c.offset + c.rows.length < c.component_count
      ? c.offset + c.rows.length : null) && equal(page.components, c.rows.flatMap(r => r.current ? [r.current.observed] : [])));
  for (const phase of ["current", "previous"]) {
    const t = page[phase];
    check(t.expected_cells === total * data.windows[phase].length && t.observed_skus <= total &&
      t.observed_cells <= t.expected_cells && t.units_cells <= t.observed_cells && t.revenue_cells <= t.observed_cells &&
      (t.units_cells > 0) === (t.units != null) && (t.revenue_cells > 0) === (t.revenue != null));
  }
  verifyChange(page, "units", total, data.windows);
  verifyChange(page, "revenue", total, data.windows);
  const key = r => canonical([r.key, r.label]);
  const indexed = new Map(c.rows.map(r => [key(r), r]));
  check(indexed.size === c.rows.length && c.leaders.length <= 2);
  for (const row of [...c.rows, ...c.leaders]) verifyRow(data, page, row);
  const change = r => Number(r["fixed_" + c.metric + "_pp"]);
  const bySign = new Map();
  for (const leader of c.leaders) {
    const sign = Math.sign(change(leader));
    check(leader.key != null && sign && !bySign.has(sign));
    bySign.set(sign, leader);
    if (indexed.has(key(leader)) || c.rows.length === c.component_count) check(equal(leader, indexed.get(key(leader))));
  }
  for (const row of c.rows) {
    if (row.key == null || !change(row)) continue;
    const winner = bySign.get(Math.sign(change(row)));
    check(winner && Math.abs(change(winner)) >= Math.abs(change(row)));
  }
  if (c.rows.length === c.component_count) {
    for (const phase of ["current", "previous"]) {
      const groups = c.rows.map(r => r[phase]).filter(Boolean);
      for (const m of ["units", "revenue"]) {
        check(groups.reduce((n, group) => n + group[m + "_cells"], 0) === page[phase][m + "_cells"]);
        for (const scope of ["observed", "fixed"]) {
          const amounts = groups.map(group => group[scope][m]).filter(x => x != null);
          const total = scope === "observed" ? page[phase][m] : page.growth[phase + "_" + m];
          check(sameValue(amounts.length ? amounts.reduce((n, x) => n + Number(x), 0) : null, total));
        }
      }
    }
    check(c.evidence_sha256 === hash([data.version, data.weekly_edition.version, c.members_sha256, page.channel,
      page.evidence_sha256, data.dimension, c.rows.map(r => r.evidence_sha256)]));
  }
}

const questions = [
  ["市场增速怎样保持可比？", "同渠道比较等长窗口，只取两期每周量额齐全的同款。基期为零不报增速。", "/windows"],
  ["哪些变化可能来自覆盖？", "仅单期可见或两期量额不全的机型会影响观察差，不能据此判断上新或退市。", "/coverage"],
  ["两个战场合起来怎么算？", "两场限定同一基础市场，取并集后每款每周每渠道只计一次。", "/coverage"],
];

function bind(data, { args: q, prompt }) {
  const { selection: s, coverage, channels, provenance } = data;
  const target = prompt && namedShare(prompt, selection(prompt), q.dimension);
  if (target) check(!q.market && !q.fields && !q.coverage && !q.offset && q.limit === maxPageSize);
  check(q.view === "size" && q.period_comparison === true && !q.brand && !data.brand && !data.question_id &&
    !data.reply && data.method_version === "1.0" && data.dimension === q.dimension && data.version &&
    (!q.version || q.version === data.version) && data.scope.category_code === q.category_code &&
    data.scope.snapshot === provenance.snapshot_id && data.weekly_edition.version === provenance.weekly_version &&
    equal(s, { market: q.market ?? null, fields: q.fields ?? [], operation: q.operation ?? "intersection", coverage: q.coverage ?? "all" })
    && coverage.members === coverage.with_fields + coverage.base_only + coverage.unassigned + coverage.conflicts
    && Array.isArray(channels) && new Set(channels.map(c => c.channel)).size === channels.length
    && (!q.channel || (channels.length === 1 && channels[0].channel === q.channel)));
  checkWindows(data, q);
  const refs = new Map(provenance.evidence.map(e => [e.evidence_id, e]));
  check(refs.size === provenance.evidence.length);
  const primary = [], optional = [];
  let index = 0;
  function take(label, path, source) {
    const item = data.report.findings[index++];
    const evidence = refs.get(item?.evidence_refs[0]);
    check(item?.label === label && item.evidence_refs.length === 1 && evidence?.field_path === path
      && evidence.excerpt === item.detail && evidence.source === source);
    return item;
  }
  for (const [i, page] of channels.entries()) {
    verifyChannel(data, q, page);
    const c = page.comparison, name = page.channel, path = "/channels/" + i;
    check(name && c.members_sha256 === channels[0].comparison.members_sha256);
    if (target) requireInput(c.rows.length === c.component_count &&
      c.rows.filter(r => r.key === target && r.label === target).length === 1,
      "当前页无法在完整品类中核对这个市场，请确认授权目录中的基础市场全名和份额分母。");
    primary.push(take(name + "规模与覆盖", path, "授权同渠道周成交 " + page.evidence_sha256));
    primary.push(take(name + "同款与覆盖贡献", path + "/comparison", "同款及逐指标分组 " + c.evidence_sha256));
    const metric = c.metric === "units" ? "销量" : "销额";
    for (const [j, row] of c.leaders.entries()) {
      const direction = Number(row["fixed_" + c.metric + "_pp"]) > 0 ? "升幅" : "降幅";
      primary.push(take(name + "同款" + metric + "份额" + direction + "最大 · " + row.label,
        path + "/comparison/leaders/" + j, "全量已归类组比较 " + row.evidence_sha256));
    }
    for (const [j, row] of c.rows.entries()) {
      const item = take(name + dimensions[q.dimension] + "明细 · " + row.label,
        path + "/comparison/rows/" + j, "按组两期成交 " + row.evidence_sha256);
      if (!c.leaders.some(r => r.evidence_sha256 === row.evidence_sha256))
        (target && row.key === target ? primary : optional).push(item);
    }
  }
  const roster = take("授权成员", "/coverage", "MR-03 冻结成员");
  (primary.length ? optional : primary).push(roster);
  check(index === data.report.findings.length && data.follow_ups.length === questions.length && refs.size === index + 1);
  const expectedGaps = [];
  if (!channels.length) expectedGaps.push("正式周表内暂无授权渠道观察。");
  if (!data.windows.previous.length) expectedGaps.push("周表未覆盖完整对比期，只有本期观察，无法判断升降。");
  if (q.dimension === "price_band") {
    for (const page of channels) if (!page.comparison.price_basis_available)
      expectedGaps.push(page.channel + "所选范围无同版价格带分界或缺对应周，只保留未分档成交，不能判断各档份额变化。");
    if (channels.some(c => c.comparison.price_basis_available))
      expectedGaps.push("采用 " + data.price_period + " 发布的固定分界，按每周同渠道正量额分档。缺分档依据单列。同款可跨档，不能相加各档款数。");
  }
  check(equal(data.gaps, expectedGaps));
  const window = weeks => !weeks.length ? "未覆盖" : weeks.length === 1 ? weeks[0] : weeks[0] + "至" + weeks.at(-1);
  const time = "本期 " + window(data.windows.current) + "，对比期 " + window(data.windows.previous) + "。";
  check(data.summary.endsWith(time));
  for (const [i, [question, answer, path]] of questions.entries()) {
    const entry = data.follow_ups[i];
    const ref = refs.get(entry.evidence_refs[0]);
    check(entry.question === question && entry.answer === answer && entry.evidence_refs.length === 1 &&
      ref?.field_path === path && (path === "/windows" ? ref.source === "同版周表窗口" && ref.excerpt === time
        : entry.evidence_refs[0] === roster.evidence_refs[0]));
  }
  checkIdentity(data, q);
  requireInput(primary.length <= 10, "请指定一个渠道分别查看两期的完整覆盖和份额变化。");
  return { subjects: [], primary, optional: optional.slice(0, 9),
    actions: ["建议先核对缺报和单期可见的记录，再按同款份额变化查看对应机型。"] };
}

function verify(data, ctx) {
  bind(data, ctx);
  return true;
}

export default { match, args, verify, present: bind };
