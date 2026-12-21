import { createHash } from "node:crypto";

import { requireInput } from "../study-kit.mjs";
import { brandJoint, brandJointArgs, jointRows } from "./brand-joint.mjs";
import { marketName } from "./market-scope.mjs";

// Use the same vocabulary to route, end the brand span and consume the
// question. A generic 消费群体 must never become a named audience filter.
const groups = /(?:(?:消费者?|用户|客户)?群体|消费人群|消费者|人群|客群|用户|客户|顾客|受众)/u.source;
const directed = /(?:面向|针对|瞄准|主攻|服务|主打|适合|卖给)/u.source;
const audience = new RegExp([
  `(?:${directed}|给|为).{0,6}(?:谁|(?:哪[些类种几]|什么).{0,4}(?:人|家庭|${groups}))`,
  `目标${groups}|${groups}(?:画像|定位|有哪些|是谁|有谁|有何|有什么|的共同)`,
  `(?:哪[些类种几]|什么).{0,5}(?:人|家庭|${groups}).{0,4}(?:适合|用|考虑)`,
  /家庭.{0,28}家庭.{0,12}(?:共同|差异|区别|重叠|不同)/u.source,
].join("|"), "u");
const compoundAudience = new RegExp(`^(?:家庭|住户)${groups}`, "u");
const brandEnd = new RegExp(`主要|到底|究竟|重点|${directed}|都?是给|目标|(?:家庭|住户)?${groups}|[，,：:]`, "u");
const buyerOrPerception = /买家|实际|真实|已购|购买者|购买群体|为什么买|品牌认知|品牌印象|品牌形象|评价|联想|满意度/u;
const adjacent = /洞察地图|市场空间|多大市场|成交规模|布局|竞争品牌|竞争对手|竞品|价值战场|卖点|脚本|促销(?!期)|宣传|传播|文案|新品|迭代|怎么选|这款|这台/u;
const categoryWord = /电热水器|热水器|油烟机|烟机|洗衣机|冰箱|冰柜|冷柜|空调|彩电|电视机?|厨房电器/gu;
const clean = text => text.normalize("NFKC").trim().toLowerCase();
const named = text => typeof text === "string" && !!text.trim();

// Apply only to the extracted subject. An audience name can itself describe
// a product range, and must not be reinterpreted as a filter on the roster.
const subset = [
  /部分|局部|某些|个别|少数|指定|限定|主力|重点|优先|整个|全部|其他|其它|其余|我司|本牌|该牌|单品|单款/u,
  /只|仅|不(?:看|算|含|要|考虑|包括)|排掉|排除|除外|除开|除了|去[掉除]|未(?:归属|归类|分类|分配|识别)/u,
  /最新|月底|年初|年底|以来|至今|同期|截至|过去|期间|春节|[今明昨前去本当上下一近这过半每][个几半一二三四五六七八九十两\d]*[年月周天季]|\d+[年月周]/u,
  /[高中低]端|入门|旗舰|[高中低特]价|价档|价格|以上|以下|以内|高于|低于|[百千万](?:元|档)|元档/u,
  /容量|能效|[一二三四五]级|公斤|开门|超薄|嵌入|风冷|直冷|除菌|[新旧老]款|新上市|进口|内销|出口|(?:带|有).+的|功能/u,
  /线下|平台|京东|天猫|抖音|淘宝|拼多多|商超|超市|店|专柜|卖场|自营|直营|经销|零售|商城|分站|专卖/u,
  /双十[一二]|百亿补贴|促销期|活动期|预售|热销|在售|在卖|下架|上架|现货/u,
  /全国|地区|华[东南西北中]|[东南西北]区|[南北]方|长三角|京津冀|[省市区]内|全省|全市|省份|自治区|[省市县]$/u,
];
const locality = /北京|上海|天津|重庆|河北|山西|内蒙古|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆|香港|澳门|台湾|广州|深圳|杭州|南京|成都|武汉|苏州/u;

function brandQuery(prompt) {
  const text = prompt.replace(/\s+/gu, "")
    .replace(/^(?:专家分析|麻烦|请问|请|帮我|给我|我想知道|我想了解|想知道|想了解|我想|分析一下|看一下|看看|说说|聊聊|讲讲|查下|查一下|换成|品牌[为是：:]?|[，,：:])+/u, "");
  const parts = text.split(categoryWord);
  requireInput(parts.length === 2, "请一次指定一个品牌和一个品类。");
  requireInput(!/限于|仅限|限[单两二三四五六多十]|对开门|[单双两二三四五六多十]门|款式|款型|高端款|入门款|旗舰款/u.test(text),
    "本题按该品牌全部授权机型统计，不能只查指定款型。");
  // Consume the category connector before looking for the brand. In
  // “冰箱里的美的” the first 的 is a connector and the second belongs to the name.
  // Only peel 上 as part of 市场上 or before an explicit separator.
  // An incomplete remainder such as 菱 in 市场上菱 needs clarification.
  const before = parts[0] === "在" ? "" : parts[0];
  const after = parts[1].replace(/^(?:这块|(?:品类|市场)(?:上|里面|里|中)?|里面|里|[中上](?=的|[，,：:])|方面|品牌)?的?[，,：:]*/u, "");
  const candidate = before || after.split(brandEnd, 1)[0];
  // A place can be part of a registered name. Preserve the entire literal
  // in a named slot and leave exact membership to the authorized directory.
  const literal = before.match(/^「([^」]+)」$/u)?.[1];
  const brand = literal ?? candidate.replace(/(?:这个)?品牌$/u, "").replace(/^(.{2,})的$/u, "$1");
  const body = before ? after : after.slice(candidate.length);
  if (!before) {
    // In 上美菱 and 市场中科美菱 both cuts leave possible brand names.
    // A lone character plus 的 before a noun can hide the same ambiguity.
    const unclearPrefix = /^(?:上|(?:市场|品类)中)(?!的|[，,：:])/u.test(parts[1]) && brand.length > 2;
    const unclearSuffix = /^(?:市场|品类)[上中](?!的|[，,：:])/u.test(parts[1]) &&
      /^.的$/u.test(candidate) && /^(?:目标|消费|用户|人群|客群|群体|受众)/u.test(body);
    requireInput(!unclearPrefix && !unclearSuffix, "请把品牌全名放在品类之前，以便区分品牌首字和品类后的连接词。");
    // Leftover text after a possessive may qualify the audience, e.g. 容声的年轻消费者.
    requireInput(!/^.{2,}的./u.test(brand), audienceHint);
  }
  const namedSlot = Boolean(literal) || (!before && /^(?:市场|品类)上的/u.test(parts[1]));
  // Inspect the untrimmed candidate so that 带…的 cannot lose its final 的.
  requireInput(!subset.some(rule => rule.test(candidate)) && (namedSlot || !locality.test(brand)),
    "品牌画像按完整品类的授权款统计，不能限定地区、时期、渠道或部分产品。若登记品牌名含地名，请用品牌「完整名称」加品类提问。");
  requireInput(/^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9-]{1,31}$/u.test(brand) &&
    !/我们|我[方品家]|自家|本品|本品牌|这个|这牌子|哪些|什么|所有|该品牌|各个|品牌|全体|大家|主要|[和与及跟或]|对比|比较|还有|以及|分别|这款|哪类/u.test(brand),
  "请明确一个登记品牌和品类，例如“容声冰箱重点面向哪些家庭”。");
  requireInput(!/^(?:和|跟|与|还有|以及|或|及|、|\/)/u.test(body), "请一次只核对一个品牌的授权机型。");
  return {brand, names: requestedAudiences(body)};
}

// Consume the whole question following the brand. An unrecognized modifier
// must never broaden a subset or a second brand into a full-brand query.
const questionWords = [
  /^(?:[，,。！？!?：:、；;]|麻烦|请问|请|帮我|看一下|看看|说说|讲讲|分析一下|了解一下|重点看|想了解|特别是|只关心|聚焦|关注的是)/u,
  new RegExp(`^(?:重点|主要|到底|究竟|${directed}|准备|设计|代表机型|代表款|代表型号|产品|全系|品牌|目标|定位|画像|包括|包含|覆盖|涉及)`, "u"),
  new RegExp(`^(?:哪些|哪几类|哪几种|哪几|哪种|哪类|什么样|什么|何种|几类|几种|${groups}|家庭|住户)`, "u"),
  /^(?:比较|对比|大家|他们|这些|之间|各自|分别|相同|共同|共性|需求|任务|差异|区别|不同|重叠|交集|关注点|特点|特征|偏好|一样|适用|使用)/u,
  /^(?:是否|是不是|有没有|以及|还有|还是|有何|有(?!孩|小孩|老|幼|宠|娃|宝)|[中里的了在跟和与及都也是用看呢吗呀啊给为谁人更最啥])/u,
];
const audienceHint = "请指定一个品牌和品类，范围为全部授权机型。点名客群时请用引号注明一至两个登记全名。";

function requestedAudiences(body) {
  const names = [];
  while (body) {
    // 家庭用户 could name a group. Never consume it as two generic terms.
    requireInput(!compoundAudience.test(body), audienceHint);
    const word = questionWords.find(pattern => pattern.test(body));
    if (word) {
      body = body.replace(word, "");
      continue;
    }
    const quoted = body.match(/^(?:“([^”]{1,48})”|「([^」]{1,48})」|"([^"]{1,48})")/u);
    const name = quoted ?? body.match(/^([^\p{P}和与跟及]{1,24}?(?:家庭|人群|用户|消费者|客群|住户))/u);
    requireInput(name, audienceHint);
    const value = name.slice(1).find(named);
    requireInput(value && names.length < 2 && !names.includes(value) &&
      (quoted || !/哪|什么|面向|目标|主打|重点|比较|适合|服务|包含|针对|品牌|门款|机型/u.test(value)), audienceHint);
    names.push(value);
    body = body.slice(name[0].length);
  }
  return names;
}

function verify(ok) {
  if (!ok) throw new Error("品牌客群、范围或同题证据不一致，请复核品牌画像回执。");
}

// Compare the exact typed records that the server used, including off-page examples.
// The checksum detects edits. The authorized MCP response remains the trust boundary.
function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  const keys = Object.keys(value).sort((a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b)));
  return "{" + keys.map(key => JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
}

const same = (a, b) => canonical(a) === canonical(b);
const unique = a => Array.isArray(a) && a.every(named) && new Set(a).size === a.length;
const sameSet = (a, b) => unique(a) && a.length === b.length && b.every(s => a.includes(s));
const localMatch = c => named(c.audience.local) && named(c.question_node) && named(c.factor) &&
  c.criteria.every(k => !Object.keys(k.local_audiences).length || Object.hasOwn(k.local_audiences, c.audience.local));

// Only the current page carries full CI-04 cases. Check both directions there.
function verifyLinks(group, members, field, targets) {
  const entries = group[field];
  const byCode = new Map(entries.map(t => [t.target.code, t]));
  verify(unique(entries.map(t => t.target.code)) && entries.every(t =>
    unique(t.skus) && t.skus.length && t.skus.every(s => group.skus.includes(s))));
  for (const sku of Object.keys(members)) {
    const links = group.cases.filter(c => c.sku === sku).flatMap(targets);
    verify(links.every(t => same(byCode.get(t.code)?.target, t) && byCode.get(t.code).skus.includes(sku)));
    const expected = new Set(links.map(t => t.code));
    verify(entries.every(t => !t.skus.includes(sku) || expected.has(t.target.code)));
  }
}

function verifyPage(data, args) {
  const p = data.brand_audience;
  verify(args.profile_type === "consumer_audience" && (!args.version || args.version === data.version) &&
    p?.question_id === "CI-01" && p.method_version === "1.0" && p.source_methods?.["CI-04"] === "1.0" &&
    p.basis === "authorized_category_models" && p.buyer_profile_status === "unavailable" &&
    p.scope?.category_code === args.category_code && p.scope.snapshot === data.provenance.snapshot_id &&
    named(p.brand) && clean(p.brand) === clean(args.brand) && p.version === data.version &&
    p.offset === (args.offset ?? 0) && (!p.offset || args.version) &&
    Number.isSafeInteger(p.total_skus) && p.total_skus > p.offset);
  const size = Math.min(args.limit ?? 5, p.total_skus - p.offset);
  const members = Object.entries(p.members);
  verify(members.length === size && p.next_offset === (p.offset + size < p.total_skus ? p.offset + size : null));
  const missing = new Set(p.no_common_audience_skus);
  const counts = new Map();
  const groups = new Map();
  for (const g of p.audiences) {
    const code = g.audience.code;
    verify(named(code) && !groups.has(code) && g.skus.length && unique(g.skus));
    groups.set(code, g);
    for (const sku of g.skus) {
      verify(!missing.has(sku));
      counts.set(sku, (counts.get(sku) ?? 0) + 1);
    }
    verify(g.cases.every(c => Object.hasOwn(p.members, c.sku) && g.skus.includes(c.sku) &&
      c.audience.tags.some(t => same(t, g.audience)) && localMatch(c)));
    verify(g.skus.every(s => !Object.hasOwn(p.members, s) || g.cases.some(c => c.sku === s)));
    verifyLinks(g, p.members, "tasks", c => c.tasks.flatMap(t => t.tags));
    verifyLinks(g, p.members, "concerns", c => c.criteria.flatMap(k => k.responses.flatMap(r => r.common)));
  }
  verify(unique(p.no_common_audience_skus) && missing.size + counts.size === p.total_skus &&
    unique(p.no_question_skus) && p.no_question_skus.every(s => missing.has(s)));
  verify(p.local_audiences.every(c => Object.hasOwn(p.members, c.sku) && named(c.question_node) && named(c.local)) &&
    Number.isSafeInteger(p.total_local_audiences) && p.total_local_audiences >= p.local_audiences.length &&
    (size !== p.total_skus || p.total_local_audiences === p.local_audiences.length));
  for (const [sku, {product, role}] of members) {
    verify(product.sku === sku && clean(product.brand) === clean(p.brand) && named(product.model) &&
      ["own", "competitor"].includes(role) && (counts.has(sku) || missing.has(sku)));
  }
  return { groups, counts };
}

function verifyExample(page, group, example) {
  const {case: c, original, model, task_node: taskNode, task_tag: tag} = example;
  verify(group.skus.includes(c.sku) && named(model) && localMatch(c) &&
    c.audience.tags.some(t => same(t, group.audience)));
  const task = c.tasks.find(t => t.node === taskNode);
  verify(taskNode === null ? !c.tasks.length && tag === null : task &&
    (tag === null ? !task.tags.length : task.tags.some(t => t.code === tag) &&
      group.tasks.some(t => t.target.code === tag && t.skus.includes(c.sku))));
  if (original !== null) {
    verify(original.kind === "audience_text" && named(original.value) && original.value.trim() !== "-" &&
      c.audience.source_ids.includes(original.evidence_id));
  }
  if (Object.hasOwn(page.members, c.sku)) {
    const member = page.members[c.sku];
    verify(member.product.model === model && group.cases.some(item => same(c, item)) &&
      (!original || member.originals.some(item => same(item, original))));
  }
}

function verifyComparison(data, args, groups, counts) {
  const {brand_audience: page, coverage_comparison: table} = data;
  const {members, ...header} = page;
  const payload = [data.analysis_id, data.summary, header, table, data.report, data.gaps,
    data.provenance, data.follow_ups, ...(data.joint ? [data.joint] : [])];
  verify(createHash("sha256").update(canonical(payload)).digest("hex") === data.presentation_digest);
  verify(table.method_version === "1.1" && table.groups.length === groups.size &&
    table.total === page.total_skus && table.classified === counts.size &&
    table.unclassified === page.no_common_audience_skus.length &&
    sameSet(table.roster, [...counts.keys(), ...page.no_common_audience_skus]) &&
    sameSet(Object.keys(members), table.roster.slice(page.offset, page.offset + Object.keys(members).length)) &&
    sameSet(Object.keys(table.missing_models), page.no_common_audience_skus));
  for (const [sku, model] of Object.entries(table.missing_models)) {
    verify(named(model) && (!Object.hasOwn(members, sku) || members[sku].product.model === model));
  }
  const buckets = Object.entries(table.tag_buckets);
  verify(buckets.every(([n, skus]) => skus.length && skus.every(s => String(counts.get(s)) === n)) &&
    sameSet(buckets.flatMap(([, skus]) => skus), [...counts.keys()]));
  const leader = groups.get(table.groups[0]?.code);
  verify(unique(table.groups.map(row => row.code)));
  for (const [i, r] of table.groups.entries()) {
    const group = groups.get(r.code);
    const prev = table.groups[i - 1];
    verify(group && page.audiences[r.group_index] === group && group.audience.name === r.name &&
      group.skus.length === r.coverage && (!prev || prev.coverage >= r.coverage) &&
      r.rank === (prev?.coverage === r.coverage ? prev.rank : i + 1) &&
      r.remaining_support === r.coverage - 1 && r.remaining_total === table.total - 1 &&
      r.breadth === (r.remaining_support >= 2 && 2 * r.remaining_support > r.remaining_total ?
        "broad" : r.coverage === 1 ? "single" : "repeated") &&
      sameSet(r.exclusive_skus, group.skus.filter(s => counts.get(s) === 1)) &&
      sameSet(r.overlap_with_leader, group.skus.filter(s => leader.skus.includes(s))));
    verifyExample(page, group, r.example);
  }
  const ceiling = (table.groups[1]?.coverage ?? 0) + table.unclassified;
  verify(table.challenger_ceiling === (leader ? ceiling : null) &&
    table.lead_at_risk === (leader ? ceiling >= leader.skus.length : null));
  verify(unique(table.focus) && table.focus.length === Math.min(2, groups.size) &&
    table.focus.every(code => groups.has(code)));
  const names = args.audience_names ?? [];
  for (const [i, name] of names.entries()) {
    const matched = table.groups.filter(g => name === g.code || name === g.name);
    verify(matched.length === 1 && matched[0].code === table.focus[i]);
  }
  if (!names.length) verify(table.focus[0] === table.groups[0]?.code);
  const pair = table.pair;
  if (groups.size < 2) return verify(pair === null);
  verify(pair && same(table.focus, [pair.left, pair.right]));
  const left = groups.get(pair.left), right = groups.get(pair.right);
  verify(sameSet(pair.overlap_skus, left.skus.filter(s => right.skus.includes(s))) &&
    unique(pair.same_question_skus) && pair.same_question_skus.every(s => pair.overlap_skus.includes(s)));
  for (const sku of Object.keys(members)) {
    const sameQuestion = left.cases.some(c => c.sku === sku &&
      right.cases.some(d => d.sku === sku && c.question_node === d.question_node));
    verify(pair.same_question_skus.includes(sku) === sameQuestion);
  }
  for (const field of ["tasks", "concerns"]) {
    const a = left[field].map(t => t.target.code), b = right[field].map(t => t.target.code);
    const choice = pair[field];
    for (const [code, possible] of [[choice.shared, a.filter(t => b.includes(t))],
      [choice.left_only, a.filter(t => !b.includes(t))], [choice.right_only, b.filter(t => !a.includes(t))]]) {
      verify(possible.length ? possible.includes(code) : code === null);
    }
  }
}

// The released 1.0 report predates presentation_digest. Accept only its
// exact rule sentences, grounded in the live group, rather than a matching prefix.
function legacyDetail(page, group) {
  let detail = "涉及 " + group.skus.length + " 款。";
  for (const [field, common, uniquePrefix] of [
    ["tasks", "与其他已归类人群共同涉及", "本次仅在此人群关联中记录"],
    ["concerns", "共同关注点包括", "当前资料中单独关联"],
  ]) {
    const shared = [], distinct = [];
    for (const {target} of group[field]) {
      const owners = page.audiences.filter(g => g[field].some(t => t.target.code === target.code))
        .map(g => g.audience.code);
      const linked = page["shared_" + field][target.code];
      verify(owners.length > 1 ? sameSet(linked, owners) : linked === undefined);
      (linked ? shared : distinct).push(target.name);
    }
    if (shared.length) detail += common + shared.join("、") + "。";
    if (distinct.length) detail += uniquePrefix + distinct.join("、") + "。";
    if (field === "tasks" && !group.tasks.length) detail += "通用任务关系待补。";
  }
  return detail;
}

function legacyQuestions(data, paths, coverage) {
  const expected = [
    ["哪些型号缺少可归类的客群依据？", coverage.detail + "可按页核对这些完整型号及已有原文。",
      "/brand_audience/no_common_audience_skus"],
    ["能把各客群覆盖的机型数相加吗？", "同一款可以关联多个人群。看合计时按授权机型去重。",
      "/brand_audience/audiences"],
    ["这些客群可以代表实际买家吗？", "当前只有产品面向的人群资料，实际买家构成待独立调查。",
      "/brand_audience/buyer_profile_status"],
  ];
  verify(data.follow_ups.length === expected.length);
  for (const [i, [question, answer, path]] of expected.entries()) {
    const row = data.follow_ups[i];
    verify(row.question === question && row.answer === answer && row.evidence_refs.length === 1 &&
      paths.get(row.evidence_refs[0])?.field_path === path);
  }
}

function audienceRows(data, args) {
  verify(!!data.joint === !!args.joint);
  const {groups, counts} = verifyPage(data, args);
  const {coverage_comparison: table, brand_audience: page, report, provenance} = data;
  const paths = new Map(provenance.evidence.map(e => [e.evidence_id, e]));
  verify(paths.size === provenance.evidence.length);
  let index = 0;
  function finding(label, path) {
    const row = report.findings[index++];
    const evidence = paths.get(row?.evidence_refs?.[0]);
    verify(row?.label === label && row.evidence_refs.length === 1 && evidence?.field_path === path &&
      named(row.detail) && evidence.excerpt === row.detail);
    return row;
  }
  if (table === undefined) {
    // Only the released 1.0 contract has these paths. Never synthesize an off-page example.
    verify(!args.audience_names?.length && !data.presentation_digest && !data.audience_focus &&
      report.findings.length === groups.size + 1);
    const coverage = finding("资料覆盖", "/brand_audience/no_common_audience_skus");
    const missing = page.no_common_audience_skus.length;
    verify(coverage.detail === missing + " 款缺通用客群依据，" + page.no_question_skus.length + " 款缺选购问题。" &&
      data.summary === page.brand + "在本品类有 " + page.total_skus + " 款授权机型，" +
        (page.total_skus - missing) + " 款有通用客群依据。");
    legacyQuestions(data, paths, coverage);
    const rows = page.audiences.map((g, i) => {
      const row = finding(g.audience.name, "/brand_audience/audiences/" + i);
      verify(row.detail === legacyDetail(page, g));
      return {n: g.skus.length, row};
    }).sort((a, b) => b.n - a.n).map(r => r.row);
    return {primary: [coverage, ...rows.slice(0, 2)], optional: rows.slice(2, 4)};
  }
  verifyComparison(data, args, groups, counts);
  if (args.joint) return jointRows(data, args, paths);
  const overlapPaths = ["/coverage_comparison/tag_buckets"];
  if (table.pair) overlapPaths.push("/coverage_comparison/pair");
  const expectedPaths = [overlapPaths, ["/coverage_comparison/missing_models"],
    ["/brand_audience/buyer_profile_status"]];
  verify(data.follow_ups.length === 3 && data.follow_ups.every((q, i) =>
    same(q.evidence_refs.map(id => paths.get(id)?.field_path), expectedPaths[i])));
  const primary = [finding("资料覆盖", "/coverage_comparison")];
  const rows = new Map(table.groups.map((r, i) => [r.code, {r, i}]));
  function groupFinding({r, i}) {
    const label = table.groups.some(g => g.name === r.name && g.code !== r.code) ? r.name + "（" + r.code + "）" : r.name;
    return finding(label, "/coverage_comparison/groups/" + i);
  }
  for (const [i, code] of table.focus.entries()) {
    primary.push(groupFinding(rows.get(code)));
    rows.delete(code);
    if (i === 0 && table.pair) primary.push(finding("两组需求", "/coverage_comparison/pair"));
  }
  const optional = [];
  if (groups.size && table.unclassified) {
    optional.push(finding("补齐会改判吗", "/coverage_comparison/challenger_ceiling"));
  }
  const extras = Array.from(rows.values(), groupFinding);
  verify(report.findings.length === index);
  return {primary, optional: [...optional, ...extras.slice(0, 2)]};
}


export default {
  brandJoint,
  match({prompt, models}) {
    if (brandJoint({prompt, models})) return 2;
    // A catalog name can contain “谁” after the market marker “为”.
    // Mask it only for intent. All filters still reach args verbatim.
    const subject = prompt.replace(marketName, " ");
    return !models.length && !adjacent.test(subject) && !buyerOrPerception.test(subject) && audience.test(subject) ? 2 : 0;
  },
  args(ctx) {
    if (brandJoint(ctx)) return brandJointArgs(ctx);
    const {prompt, models, category, channel, channels, dates, dimension} = ctx;
    requireInput(!models.length && category, "请给出要查看服务人群的一个品牌和品类。");
    requireInput(!channel && !channels.length && !dates.length && !dimension && !buyerOrPerception.test(prompt) &&
      !/渠道|电商|线上|门店|价位|价带|系列|跨品类|各品类|多品类|最近|去年|今年|上半年|下半年|季度|只看|仅看|排除|剔除|[0-9０-９]+(?:元|升|[Ll]|款|周)|占比|比例|销量|成交/u.test(prompt),
    "品牌画像仅统计同版授权品类下的产品覆盖，无法按时间、渠道或部分机型筛选，也无法推算买家构成。");
    const {brand, names} = brandQuery(prompt);
    return {category_code: category, brand, profile_type: "consumer_audience", limit: 5,
      ...(names.length ? {audience_names: names} : {})};
  },
  verify(data, {args}) {
    audienceRows(data, args);
    return true;
  },
  present(data, {args}) {
    const rows = audienceRows(data, args);
    if (args.joint) return {subjects: [], ...rows};
    return {
      subjects: [], ...rows,
      actions: [data.brand_audience.no_common_audience_skus.length
        ? "建议先补查未归类机型的选购问题和厂家人群原文，再核实覆盖顺序。"
        : "建议按代表机型回查同一选购问题中的目标人群、任务和选择标准。"],
    };
  },
};
