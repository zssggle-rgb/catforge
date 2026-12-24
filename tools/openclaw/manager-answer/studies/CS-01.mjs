import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { requireInput } from "../study-kit.mjs";

const topics = [
  ["小厨房", /小厨房|窄厨房|小户型(?:的|家庭的?)?厨房|厨房(?:空间)?(?:很小|小|狭小|有限|不大|窄)/],
  ["嵌入", /嵌入|平嵌|零嵌|橱柜齐平/], ["囤货", /囤货|囤菜|集中采购/],
  ["串味", /串味|串气/], ["冷冻", /冷冻|速冻|深冷/], ["容量", /容量|容积/],
  ["保鲜", /保鲜|锁鲜/], ["净味", /净味/], ["能耗", /能效|节能|省电|耗电|能耗/],
  ["分区", /分区/], ["噪声", /静音|噪[音声]|运行声音/], ["外观", /外观|颜值|面板/],
  ["制冰", /制冰/], ["耐用", /耐用/],
];
const audienceTerms = /老人|老年人|长辈|母婴|宝妈|宝爸|有娃|有孩子|单身|租房|租客|养宠|宠物|新婚|三口之家|多口之家|大家庭|年轻人|学生|独居|品质家庭/g;
const actionLabels = { lead: "首位候选", support: "辅助", deemphasize: "弱化", hold: "暂缓" };
const adjacent = /宣传方案|传播方案|宣传计划|投放|物料|脚本|写.{0,6}文案|口播|分镜|讲解稿|迭代|下一代|竞品榜|直接竞品|在投|原来.{0,5}讲|现在.{0,6}在讲/;
const priceOrResult = /调价|改价|降价|涨价|提价|定价|(?:价格|售价|零售价|价位|成交价).{0,8}(?:调|降|涨|换|改)|(?:调|改|换).{0,6}(?:价格|售价|价位|成交价)|(?:调整?|换|修改|改|优化|重排).{0,8}(?:后|以来|效果|有用|有效|提升|带来|转化|销量|销售额)/;
// Require an action question attached to a selling point, not a description of
// the current proposition or a question about changing another business lever.
const change = "(?:重新)?(?:调整?|改|换|更换|替换|重排|优化)(?!价|配置|渠道|包装|型号)";
const decision = new RegExp("(?:要不要|需不需要|该不该|能不能|可不可以|值不值得|有没有必要|有无必要)(?=" + change + ")", "g");
const changeRequest = "(?:怎么|咋|如何|是否|是不是|要|该|需要)" + change;
const adjustPoint = new RegExp([
  "(?:卖点|利益点)(?:的?(?:主次|排序|顺序|先后|表达|说法|优先级))?" +
    "(?:现在|到底|应该|还|该|得|建议|需要|要|是否|是不是){0,3}(?:" + changeRequest + "|调不调|改不改|换不换)",
  changeRequest + "(?:一下|一换)?(?:这款的?)?(?:主|核心|首位)?(?:卖点|利益点)",
].join("|"));

function match({ prompt, models }) {
  const text = prompt.replace(/\s+/g, "");
  if (models.length > 1 || adjacent.test(text) || priceOrResult.test(text)) return 0;
  // Plain speech-writing and meeting questions must stay outside the product workflow.
  if (!models.length && !/卖点|利益点|这款|这台|这件产品/.test(prompt)) return 0;
  if (adjustPoint.test(text.replace(decision, "是否"))) return 2;
  if (models.length && (topics.some(([, cue]) => cue.test(text)) || text.match(audienceTerms)) &&
      /首要卖点|第一卖点|首位卖点|最该讲的卖点/.test(text)) return 2;
  if (/(?:首屏|标题|第一句|首句).{0,8}(?:放|留|说|写|打|先讲).{0,3}(?:啥|什么|哪)|(?:卖点|利益点).{0,10}(?:放最前|打头|先提|往后放|该留|该删)|(?:最该|优先|先)(?:讲|说|打|推|强调|突出)(?:什么|啥|哪[个条项一点])/.test(prompt)) return 2;
  if (/(?:调整|重排|弱化|撤下|删掉|别讲|突出|主推|主讲|先讲|先说|先打|首推|放大).{0,7}(?:卖点|利益点)|(?:卖点|利益点).{0,14}(?:先讲|先说|先打|排在?第[一1]|排前|放在?前|摆在?前|摆在?首位|首位|首推|主推|主打|主次|取舍|突出|弱化|撤下|排序|怎么排|删掉|调整|怎么改|怎么讲)/.test(prompt)) return 2;
  return /(?:(?:最该|应该|该|优先|先|重点)(?:先)?(?:讲|说|打|推|强调|突出)|主讲|最该主打)(?:什么|啥|哪[个条项一点])|(?:哪些|什么).{0,3}(?:别讲|该弱化|该撤下)/.test(prompt)
    && !/先查|先看|怎么选|选哪款/.test(prompt) ? 1 : 0;
}

function messageFocus(text) {
  const hits = topics.filter(([, cue]) => cue.test(text));
  const selected = hits.map(([name]) => name);
  const terms = hits.map(([, cue]) => text.match(cue)[0]);
  // The MCP focus can express only positive requirements. An excluded topic must
  // neither become a filter nor disappear into a whole-product query.
  const polarity = text.replace(decision, "").replace(/厨房(?:空间)?不大/g, "小厨房")
    .replace(/(?:希望|最好|要求)?(?:不想|不能|不会|不再|不)串味/g, "防串味");
  const exclusion = /除了?|排除|不(?:需|要|用|考虑|谈|看|针对|面向|讲|说|提|在意|关心|关注|是|含|打算|想要|想讲|希望|支持|建议|适合|接受|喜欢|想用)|别(?:提|讲|说|用)|忽略|只字不提|无需|没必要|并非|放弃|不感兴趣/;
  const negated = /(?:不(?!同|仅|锈钢)|没|无(?!缝|霜|障碍)|非(?!常)|(?<!特)别)[^，。！？,;；#]{0,8}#/;
  const markedTopics = terms.reduce((s, term) => s.replaceAll(term, "#"), polarity.replaceAll("#", ""));
  requireInput(selected.length <= 5 && !exclusion.test(polarity) &&
    !negated.test(markedTopics) && !/#(?:功能)?(?:取消|去掉|删掉|别讲|不讲|就算了)/.test(markedTopics),
    "请明确本次要保留的场景与关注点，暂不按排除条件调整卖点。");
  const people = text.match(audienceTerms) ?? [];
  const targets = [...new Set(people)];
  for (const target of targets) {
    const markedPeople = polarity.replaceAll("#", "").replaceAll(target, "#");
    requireInput(!negated.test(markedPeople) && !/#(?:家庭|用户)?(?:除外|不算|排除)/.test(markedPeople),
      "请说明本次要面向的客群，不能把排除的人群作为目标。");
  }
  requireInput(targets.length <= 1 && !/(?:分别|各自|还是|或|二选一)/.test(text),
    "请先选一个客群和一组同时成立的选购条件。");
  // An unrecognised restriction must not turn into the SKU-wide default.
  const marked = topics.reduce((s, [, cue]) => s.replace(cue, "#"), text.replaceAll("#", "")
    .replace(/不同食材(?:之间|互相)?(?=串味|串气)/g, ""))
    .replace(targets[0] ?? "#", "#").replace(/(?:的|家庭|用户|消费者|顾客|客群|人群|场景|经常|喜欢|爱|怕|防|有|这款|冰箱)/g, "");
  const unknown = /(?:面向|面对|针对|聚焦|主攻|围绕|侧重|只讲|只看|专门为|关注|关心|重视|在意|担心|主推给|讲给)(?!#|(?:关注|关心|重视|在意|担心)#)|#(?:和|跟|及|以及|同时|还要|又要|也要|、)(?!#)|(?:和|及|、)#|露营|杀菌|小户型|大厨房|净宽|开孔|机身宽|散热|取抽屉|开门角度/;
  const leftovers = marked.replace(/#(?:和|跟|及|以及|同时|还要|又要|也要|、)(?=#)/g, "#");
  requireInput(!unknown.test(leftovers) && (selected.length || targets.length ||
    !/(?:家庭|人群|客群|场景|给.{1,12}(?:讲|推|说))/.test(text.replace("给我", ""))),
    "请说明具体客群或选购条件，例如小厨房、囤货或串味，也可以提供本款选购问题编号。");
  return { topics: selected, terms, audience: targets[0] ?? null };
}

function args({ prompt, models, category, channels = [], dates = [], dimension }) {
  requireInput(models.length === 1, "请指定一款要调整卖点的产品。");
  requireInput(!channels.length && !dates.length && !dimension &&
    !/预算|价格|销量|转化率|销售额|同比|环比|直播间|门店|短视频|详情页|\d\s*(?:mm|cm|毫米|厘米|元|%|％)/i.test(prompt),
    "卖点顺序依据本款产品资料，不能按成交、渠道、时间或具体安装门槛筛选。请先指定选购场景。");
  const clean = s => s.normalize("NFKC").toUpperCase().replace(/\s/g, "");
  const normalized = clean(prompt), model = clean(models[0]);
  const spans = normalized.split(model);
  requireInput(!spans.slice(1).some(s => /^(?:[-‐‑–—_]\s*[A-Z0-9]|\([A-Z0-9]|(?:升级|旗舰|标准|青春|增强|高配|低配)版)/.test(s)),
    "请提供包含后缀的完整型号，再核对本款选购问题。");
  const withoutModel = spans.join("");
  const needs = [...new Set(withoutModel.match(/(?<![A-Z\d])Q[1-9]\d*(?![A-Z\d])/g) ?? [])];
  const text = needs.length ? withoutModel.replace(/(?:只看|针对|面向|围绕|聚焦|只讲)(?=Q\d)/g, "")
    .replaceAll(needs[0], "") : withoutModel;
  requireInput(needs.length <= 1 && !/Q\d|第[一二三四五六七八九十\d]+(?:道|个)?选购问题|选购问题(?:编号)?[一二三四五六七八九十\d]/.test(text),
    "请一次指定一个本款选购问题编号，例如 Q1。");
  return { sku: models[0], lookup: "model", profile_type: "message_strategy",
    ...(category ? { category_code: category } : {}), ...(needs.length ? { focus_need: needs[0] } : {}),
    message_focus: messageFocus(text) };
}

function check(ok) {
  if (!ok) throw new Error("卖点调整回执的机型、条件或引文不一致。");
}

function matchesProduct(product, request, category) {
  const clean = s => s.normalize("NFKC").replace(/\s/g, "").toUpperCase();
  const requested = clean(request), model = clean(product.model), brand = clean(product.brand ?? "");
  if (requested === model || requested === brand + model) return true;
  const capacity = model.match(/^[A-Z]+-(\d+)/)?.[1];
  return category === "REFRIGERATOR" && brand && capacity &&
    requested.replace(/(?:L|升)?(?:冰箱)?$/, "") === brand + capacity;
}

// Same text-only projection as compose_claim_review. The digest detects a swapped path
// or stale material. The authorized original is still required for replay.
function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object")
    return "{" + Object.keys(value).sort().map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}

function verifyReview(s, i, detail) {
  const message = s.messages[i], { point, routes, action } = message, r = routes[0];
  const { binding, ...claim } = s.reviews[i];
  const { facts, ...product } = s.product;
  const specs = point.specifications.map(item => [item.material.evidence_id, item.caution]);
  const projected = { ...message, point: { ...point, specifications: specs } };
  const ids = [...new Set([...point.quotes.map(q => q.evidence_id), ...(r?.audiences ?? []).flatMap(a => a.source_ids)])];
  const locals = Object.keys(r?.local_audiences ?? {});
  // Object keys resembling integer indices may be reordered in transit.
  const audiences = locals.length ? locals : (r?.audiences ?? []).map(a => a.local);
  check(claim.product_node === product.node && claim.point_node === point.node &&
    claim.need_node === (r?.need_node ?? null) && claim.criterion_node === (r?.criterion_node ?? null) &&
    same([...claim.audience_ids].sort(), [...audiences].sort()) &&
    same(claim.scene_nodes, (r?.scenes ?? []).map(x => x.node)) && same(claim.source_ids, ids) &&
    detail.includes(message.reason) && claim.limits.every(x => detail.includes(x)));
  const active = action === "lead" || action === "support";
  const eligible = active && audiences.length && r.scenes.length && r.benefits.length;
  for (const path of routes) {
    if (path.anchors == null && path.use == null) continue;
    check(["analysis", "internal", "draft"].includes(path.use) && Array.isArray(path.anchors));
    const linked = new Set(path.anchors.flatMap(a => a.reasons));
    check(path.anchors.every(a => a.ref && point.quotes.some(q =>
      q.evidence_id === a.evidence_id && q.excerpt === a.excerpt)));
    if (path.use !== "analysis") {
      check(path.scenes.length && path.benefits.length && path.benefits.every(b => linked.has(b.code)) &&
        point.evidence_scope !== "check_parameters" && !specs.some(([, caution]) => caution));
      if (path.use === "draft") check(Object.keys(path.local_audiences).length || path.audiences.length);
      else check(detail.includes("仅供内部样机核验") && detail.includes(path.concern));
    }
    if (path === r && path.use !== "draft") check(!claim.suggestion && action !== "lead");
  }
  check(eligible ? claim.suggestion && detail.includes(claim.suggestion) : claim.suggestion === null);
  if (active) check(!specs.some(([, caution]) => caution) && !/不支持|单位待核|参数待核|配置待核|证据不足|不成立|冲突/.test(r.upstream_support));
  const payload = [s.version, s.scope, product, s.focus_need, s.message_focus, s.selection, claim, projected,
    ids.map(key => s.sources[key]), detail];
  check(createHash("sha256").update(canonical(payload)).digest("hex") === binding);
}

function verifyQuestions(data, refs) {
  const { strategy: s, report: { findings }, follow_ups: questions } = data;
  check(questions?.length === (findings.length ? 3 : 0));
  if (!findings.length) return;
  const ref = i => "E" + (findings.length + i);
  const cite = (id, path, excerpt) => check(refs.get(id)?.field_path === path && refs.get(id).excerpt === excerpt);
  const answer = (i, question, body, ids) => check(questions[i].question === question &&
    questions[i].answer === [...body].slice(0, 1200).join("") && same(questions[i].evidence_refs, ids));
  cite(ref(1), "/summary", data.summary);
  answer(0, "这款的首位卖点怎么选？", data.summary, [ref(1), "E1"]);
  const selected = s.selection === "selected";
  if (!selected) {
    cite(ref(2), "/strategy/gaps/0", s.gaps[0]);
    answer(1, "还缺什么才能决定？", s.gaps[0], [ref(2)]);
  } else if (s.messages.length > 1) {
    const support = s.messages.findIndex(m => m.action === "support");
    const index = support < 0 ? 1 : support, other = s.messages[index];
    answer(1, "为什么不先讲另一项？", "「" + other.point.name + "」" + other.reason, ["E1", "E" + (index + 1)]);
  } else {
    answer(1, "发布前要核对什么？", s.reviews[0].limits.at(-1), ["E1"]);
  }
  const method = ref(selected ? 2 : 3);
  const index = s.gaps.findIndex(g => g.includes("正确复述人数") && g.includes("分母为零"));
  check(index >= 0);
  cite(method, "/strategy/gaps/" + index, s.gaps[index]);
  answer(2, "怎么验证卖点调整？", s.gaps[index], [method]);
}

function verify(data, { args: request, question, prompt, models }) {
  const s = data.strategy, rows = data.report.findings;
  check((!question || question === "CS-01") && request.profile_type === "message_strategy" &&
    request.lookup === "model" && (!request.version || request.version === data.version) && data.analysis_id &&
    same(s?.message_focus, request.message_focus) && same(s?.gaps, data.gaps) &&
    ["selected", "missing", "choose"].includes(s?.selection) && (s.selection === "selected") === (s.status === "draft"));
  if (prompt && models) {
    const original = args({ prompt, models });
    check(same(original.message_focus, s.message_focus) && (original.focus_need ?? null) === s.focus_need);
  }
  check(s?.question_id === "CS-01" && s.method_version === "1.1" && s.version === data.version &&
    s.review_status === "pending" && ["draft", "partial", "unavailable"].includes(s.status) &&
    s.status === data.status && s.product?.model && s.scope?.project_id && s.scope.category_code &&
    s.product.node && s.product.sku && s.scope.snapshot && s.scope.snapshot === data.provenance.snapshot_id &&
    matchesProduct(s.product, request.sku, s.scope.category_code) &&
    same(s.scope, data.scope) &&
    (!request.category_code || request.category_code === s.scope.category_code) &&
    s.focus_need === (request.focus_need ?? null));
  const refs = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  const messages = s.messages;
  check(refs.size === data.provenance.evidence.length &&
    (!rows.length || data.provenance.evidence.some(e => e.field_path === "/summary" && e.excerpt === data.summary)) &&
    rows.length === messages.length + s.unmapped_originals.length && messages.length === s.reviews.length &&
    (s.status === "unavailable") === !rows.length && (!s.focus_need || s.selection !== "choose") &&
    new Set(messages.map(m => m.point.node)).size === messages.length &&
    messages.filter(m => m.action === "lead").length === Number(s.status === "draft"));
  rows.forEach((row, i) => {
    const m = messages[i], ref = refs.get(row.evidence_refs[0]);
    check(row.evidence_refs.length === 1 && ref?.evidence_id === "E" + (i + 1) && ref.excerpt === row.detail);
    if (!m) {
      const key = s.unmapped_originals[i - messages.length], material = s.sources[key];
      check(material?.evidence_id === key && row.label === "待核厂家原文" &&
        row.detail === (material.value || material.label) &&
        ref.field_path === "/strategy/sources/" + key.replaceAll("~", "~0").replaceAll("/", "~1"));
      return;
    }
    const { point, action, routes } = m;
    verifyReview(s, i, row.detail);
    check(ref.field_path === "/strategy/messages/" + i && m.order === i + 1 && Object.hasOwn(actionLabels, action) &&
      row.confidence === (m.confidence === "conditional" ? "conditional" : "coverage") &&
      row.label === actionLabels[action] + " · " + point.name && row.detail.includes(point.statement || point.name));
    for (const q of point.quotes) {
      const src = s.sources[q.evidence_id];
      check(src?.evidence_id === q.evidence_id && ["positioning", "selling_point"].includes(src.kind) &&
        q.excerpt && [src.label, src.value, src.tag].some(v => typeof v === "string" && v.includes(q.excerpt)));
    }
    check(point.quotes.every(q => row.detail.includes(q.excerpt)));
    check(routes.every(r => r.need_node && r.criterion_node && (!s.focus_need || r.need_number === s.focus_need)));
    if (action === "lead" || action === "support") {
      check(routes.length && point.quotes.length && ["linked_parameters", "manufacturer_only"].includes(point.evidence_scope) &&
        ["conditional", "limited"].includes(m.confidence) && routes[0].prerequisites.every(p => row.detail.includes(p)));
      for (const a of routes[0].audiences) {
        check(a.source_ids.every(id => s.sources[id]?.evidence_id === id && s.sources[id].kind === "audience_text"));
      }
    }
    if (action === "lead") {
      const r = routes[0];
      const audience = Object.values(r.local_audiences).length ? Object.values(r.local_audiences) : r.audiences.map(a => a.name);
      check(i === 0 && r.scenes.length && r.scenes.every(item => row.detail.includes(item.name)) &&
        audience.length && audience.every(name => row.detail.includes(name)) &&
        (!s.message_focus.audience || audience.some(name => name.includes(s.message_focus.audience))) &&
        r.benefits.some(b => b.section !== "endorsement" && b.point_codes.includes(point.code) && b.benefit === m.proposed_angle) &&
        row.detail.includes(m.proposed_angle) && data.summary === "建议先讲" + r.concern + "。" +
        s.reviews[i].suggestion + " " + m.reason);
    }
  });
  if (s.selection !== "selected") {
    const expected = s.selection === "choose" ? "暂不合并不同场景的卖点。" + s.gaps[0] :
      messages.some(m => m.routes.length) ? "暂不推荐首位卖点，先补齐同题客群、场景、产品利益和适用条件。" :
        "在所选条件下暂不推荐首位卖点。" + s.gaps[0];
    check(data.summary === expected && s.reviews.every(r => r.suggestion === null));
  }
  verifyQuestions(data, refs);
  return true;
}

function present(data, ctx) {
  verify(data, ctx);
  const s = data.strategy, rows = data.report.findings, messages = s.messages;
  const first = (action, direct = false) => rows[messages.findIndex(m => m.action === action && (!direct || m.routes.length))];
  const lead = first("lead"), support = first("support"), hold = first("hold", true), weak = first("deemphasize");
  // Keep supported alternatives visible even when the model chooses no extra section.
  const core = messages.flatMap((m, i) => m.routes.some(r => ["internal", "draft"].includes(r.use) &&
    r.benefits.some(b => b.section === "core")) && rows[i] !== lead ? [rows[i]] : []);
  const primary = [...new Set([lead, ...core.slice(0, 3), hold ?? first("hold"), support, weak].filter(Boolean))];
  if (!primary.length && s.unmapped_originals.length) primary.push(rows[messages.length]);
  const optional = rows.filter((row, i) => !primary.includes(row) && messages[i]?.routes.length).slice(0, 2);
  return { subjects: [s.product.model], primary, optional, actions: [
    lead ? "建议拿当前物料核对首位候选、厂家原文和适用条件。" : "建议先补齐同题客群、场景和产品依据，再定主卖点。",
    lead ? "建议先审核首位候选，内部核验项不参与对外投放。" : "建议保留现有页面，先核对厂家原文及适用条件。",
  ] };
}

export default { match, args, verify, present };
