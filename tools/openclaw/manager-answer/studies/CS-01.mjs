import { requireInput } from "../study-kit.mjs";

const topics = [
  ["小厨房", /小厨房|窄厨房|小户型|厨房(?:空间)?(?:很小|小|狭小|有限|不大|窄)/],
  ["嵌入", /嵌入|平嵌|零嵌|橱柜齐平/], ["囤货", /囤货|囤菜|集中采购/],
  ["串味", /串味|串气/], ["冷冻", /冷冻|速冻|深冷/], ["容量", /容量|容积/],
  ["保鲜", /保鲜|锁鲜/], ["净味", /净味/], ["能耗", /能效|节能|省电|耗电|能耗/],
  ["分区", /分区/], ["噪声", /静音|噪[音声]|运行声音/], ["外观", /外观|颜值|面板/],
  ["制冰", /制冰/], ["耐用", /耐用/],
];
const actionLabels = { lead: "首位候选", support: "辅助", deemphasize: "弱化", hold: "暂缓" };
const adjacent = /宣传方案|传播方案|投放|物料|脚本|文案|口播|分镜|讲解稿|迭代|下一代|竞品榜|直接竞品|(?:调整|换|修改|改).{0,6}(?:后|以来|效果|有用)/;

function match({ prompt, models }) {
  if (models.length > 1 || adjacent.test(prompt)) return 0;
  if (/(?:调整|重排|弱化|撤下|删掉|别讲|突出|主推|主讲|先讲|先说|先打|首推|放大).{0,7}(?:卖点|利益点)|(?:卖点|利益点).{0,14}(?:先讲|先说|先打|排在?第[一1]|排前|放在?前|摆在?前|摆在?首位|首位|首推|主推|主打|主次|取舍|突出|弱化|撤下|排序|怎么排|删掉|调整|怎么改|怎么讲)/.test(prompt)) return 2;
  return /(?:(?:最该|应该|该|优先|先|重点)(?:先)?(?:讲|说|打|推|强调|突出)|主讲|最该主打)(?:什么|啥|哪[个条项一点])|(?:哪些|什么).{0,3}(?:别讲|该弱化|该撤下)/.test(prompt)
    && !/先查|先看|怎么选|选哪款/.test(prompt) ? 1 : 0;
}

function messageFocus(text) {
  const selected = topics.filter(([, cue]) => cue.test(text)).map(([name]) => name);
  requireInput(selected.length <= 5 && !/除了?|排除|不考虑|不要讲|不谈|不看|不针对|不面向|只字不提/.test(text),
    "请明确本次要保留的场景与关注点，暂不按排除条件调整卖点。");
  const people = text.match(/老人|老年人|长辈|母婴|宝妈|宝爸|有娃|有孩子|单身|租房|租客|养宠|宠物|新婚|三口之家|多口之家|大家庭|年轻人|学生|独居|品质家庭/g) ?? [];
  const targets = [...new Set(people)];
  requireInput(targets.length <= 1 && !/(?:分别|各自|还是|或者)/.test(text),
    "请先选一个客群和一组同时成立的选购条件。");
  // An unrecognised restriction must not turn into the SKU-wide default.
  const marked = topics.reduce((s, [, cue]) => s.replace(cue, "#"), text.replaceAll("#", ""))
    .replace(targets[0] ?? "#", "#").replace(/(?:的|家庭|用户|消费者|顾客|客群|人群|场景|经常|喜欢|爱|怕|防|有|和|及|这款|冰箱)/g, "");
  const unknown = /(?:面向|面对|针对|聚焦|主攻|围绕|侧重|只讲|只看|专门为|关注|重视|在意|担心)(?!#|(?:关注|重视|在意|担心)#)/;
  requireInput(!unknown.test(marked) && (selected.length || targets.length ||
    !/(?:家庭|人群|客群|场景|给.{1,12}(?:讲|推|说))/.test(text.replace("给我", ""))),
    "请说明具体客群或选购条件，例如小厨房、囤货或串味，也可以提供本款选购问题编号。");
  return { topics: selected, audience: targets[0] ?? null };
}

function args({ prompt, models, category, channels = [], dates = [], dimension }) {
  requireInput(models.length === 1, "请指定一款要调整卖点的产品。");
  requireInput(!channels.length && !dates.length && !dimension &&
    !/预算|价格|销量|转化率|销售额|同比|环比|直播间|门店|短视频|详情页|\d\s*(?:mm|cm|毫米|厘米|元|%|％)/i.test(prompt),
    "卖点顺序依据本款产品资料，不能按成交、渠道、时间或具体安装门槛筛选。请先指定选购场景。");
  const withoutModel = prompt.toUpperCase().replace(models[0].toUpperCase(), "");
  const needs = [...new Set(withoutModel.match(/Q\d+(?![A-Z\d])/g) ?? [])];
  requireInput(needs.length <= 1, "请一次指定一个本款选购问题编号。");
  const text = withoutModel.replace(needs[0] ?? "", "").replace(/\s/g, "");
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

function present(data, { args: request }) {
  const s = data.strategy, rows = data.report.findings;
  check(s?.question_id === "CS-01" && s.method_version === "1.1" && s.version === data.version &&
    s.review_status === "pending" && ["draft", "partial", "unavailable"].includes(s.status) &&
    s.status === data.status && s.product?.model && s.scope?.project_id && s.scope.category_code &&
    s.scope.snapshot && s.scope.snapshot === data.provenance.snapshot_id &&
    matchesProduct(s.product, request.sku, s.scope.category_code) &&
    Object.keys(s.scope).every(k => s.scope[k] === data.scope[k]) &&
    (!request.category_code || request.category_code === s.scope.category_code) &&
    s.focus_need === (request.focus_need ?? null) && s.message_focus?.audience === request.message_focus.audience &&
    JSON.stringify(s.message_focus.topics) === JSON.stringify(request.message_focus.topics));
  const refs = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  const messages = s.messages;
  check(refs.size === data.provenance.evidence.length &&
    (!rows.length || data.provenance.evidence.some(e => e.field_path === "/summary" && e.excerpt === data.summary)) &&
    rows.length === messages.length + s.unmapped_originals.length &&
    new Set(messages.map(m => m.point.node)).size === messages.length &&
    messages.filter(m => m.action === "lead").length === Number(s.status === "draft"));
  rows.forEach((row, i) => {
    const m = messages[i], ref = refs.get(row.evidence_refs[0]);
    check(row.evidence_refs.length === 1 && ref?.excerpt === row.detail);
    if (!m) {
      const key = s.unmapped_originals[i - messages.length], material = s.sources[key];
      check(material?.evidence_id === key && row.label === "待核厂家原文" &&
        row.detail === (material.value || material.label) &&
        ref.field_path === "/strategy/sources/" + key.replaceAll("~", "~0").replaceAll("/", "~1"));
      return;
    }
    const { point, action, routes } = m;
    check(ref.field_path === "/strategy/messages/" + i && m.order === i + 1 && Object.hasOwn(actionLabels, action) &&
      row.label === actionLabels[action] + " · " + point.name && row.detail.includes(point.statement || point.name));
    for (const q of point.quotes) {
      const src = s.sources[q.evidence_id];
      check(src?.evidence_id === q.evidence_id && ["positioning", "selling_point"].includes(src.kind) &&
        q.excerpt && [src.label, src.value, src.tag].some(v => typeof v === "string" && v.includes(q.excerpt)));
    }
    check(!point.quotes.length || row.detail.includes(point.quotes[0].excerpt));
    check(!s.focus_need || routes.every(r => r.need_number === s.focus_need));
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
        row.detail.includes(m.proposed_angle) && data.summary.includes(r.concern));
    }
  });
  const first = (action, direct = false) => rows[messages.findIndex(m => m.action === action && (!direct || m.routes.length))];
  const lead = first("lead"), support = first("support"), hold = first("hold", true), weak = first("deemphasize");
  const primary = [lead, support, hold, (!hold || lead || support) && weak].filter(Boolean);
  if (!primary.length && s.unmapped_originals.length) primary.push(rows[messages.length]);
  const optional = rows.filter((row, i) => !primary.includes(row) && messages[i]?.routes.length).slice(0, 2);
  return { subjects: [s.product.model], primary, optional, actions: [
    lead ? "建议拿当前物料核对首位候选、厂家原文和适用条件。" : "建议先补齐同题客群、场景和产品依据，再定主卖点。",
    "建议在同一渠道向同类受众比较原稿和调整稿的理解情况。",
  ] };
}

export default { match, args, present };
