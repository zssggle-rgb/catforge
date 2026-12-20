import { requireInput } from "../study-kit.mjs";

const audience = /(?:面向|针对|瞄准|主攻|服务|主打|适合|卖给|给|为).{0,6}(?:谁|(?:哪[些类种几]|什么).{0,4}(?:人|家庭|用户|客户|客群|消费者))|谁在用|目标(?:人群|客群|用户|客户|顾客|受众)|(?:人群|客群|用户|受众)(?:画像|定位|有哪些|是谁|有谁|有何|有什么|的共同)|(?:哪[些类种几]|什么).{0,5}(?:人|家庭|用户|客户|客群).{0,4}(?:适合|用|考虑)/u;
const adjacent = /洞察地图|市场空间|多大市场|成交规模|布局|竞争品牌|竞争对手|竞品|价值战场|卖点|脚本|促销|宣传|传播|文案|新品|迭代|买家|实际购买|购买者|为什么买|怎么选|品牌认知|评价|联想|满意度|这款|这台/u;
const categoryWord = /电热水器|热水器|油烟机|烟机|洗衣机|冰箱|冰柜|冷柜|空调|彩电|电视机?|厨房电器/gu;
const clean = text => text.normalize("NFKC").trim().toLowerCase();
const named = text => typeof text === "string" && !!text.trim();

function brandFrom(prompt) {
  const text = prompt.replace(/\s+/gu, "")
    .replace(/^(?:专家分析|麻烦|请问|请|帮我|给我|想知道|想了解|我想|分析一下|看一下|看看|说说|聊聊|讲讲|查下|查一下|换成|品牌[为是：:]?|[，,：:])+/u, "");
  const parts = text.split(categoryWord);
  requireInput(parts.length === 2, "请一次指定一个品牌和一个品类。");
  // Bind the entire name next to the category. Never infer ownership or aliases.
  const after = parts[1].replace(/^(?:这块|品类|市场|里|中|方面|品牌|[，,：:])+/u, "");
  const candidate = parts[0] || after.split(/主要|到底|重点|面向|服务|针对|瞄准|适合|都?是给|主打|的?目标|人群|客群|[，,]/u)[0];
  const brand = candidate.replace(/(?:这个)?品牌$/u, "").replace(/^(.{2,})的$/u, "$1");
  requireInput(/^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9-]{1,31}$/u.test(brand) &&
    !/我们|我[方品家]|自家|本品|本品牌|这个|哪些|什么|所有|该品牌|各个|品牌|全体|大家|主要|[和与及跟或]|对比|比较|还有|以及|分别|这款|哪类/u.test(brand) &&
    !/对比|比较|分别|、|以及|还是|另一个品牌|[和与跟].{1,10}(?:都|各自|分别|相比)|[，,？?].{2,8}呢[？?]?$/u.test(prompt),
  "请明确一个登记品牌和品类，例如“容声冰箱重点面向哪些家庭”。");
  return brand;
}

function verify(ok) {
  if (!ok) throw new Error("品牌客群、范围或同题证据不一致，请复核品牌画像回执。");
}

function verifyPage(data, args) {
  const p = data.brand_audience;
  verify(p?.question_id === "CI-01" && p.method_version === "1.0" && p.source_methods?.["CI-04"] === "1.0" &&
    p.basis === "authorized_category_models" && p.buyer_profile_status === "unavailable" &&
    p.scope?.category_code === args.category_code && p.scope.snapshot === data.provenance.snapshot_id &&
    named(p.brand) && clean(p.brand) === clean(args.brand) && p.version === data.version &&
    p.offset === 0 && Number.isSafeInteger(p.total_skus) && p.total_skus > 0);
  const size = Math.min(args.limit, p.total_skus);
  const members = Object.entries(p.members);
  verify(members.length === size && p.next_offset === (size < p.total_skus ? size : null));
  const missing = new Set(p.no_common_audience_skus);
  const counts = new Map();
  const groups = new Map();
  for (const g of p.audiences) {
    const code = g.audience.code;
    verify(named(code) && !groups.has(code) && g.skus.length && new Set(g.skus).size === g.skus.length);
    groups.set(code, g);
    for (const sku of g.skus) {
      verify(named(sku) && !missing.has(sku));
      counts.set(sku, (counts.get(sku) ?? 0) + 1);
    }
    verify(g.cases.every(c => Object.hasOwn(p.members, c.sku) && g.skus.includes(c.sku) &&
      c.audience.tags.some(t => t.code === code) && named(c.question_node)));
  }
  verify(missing.size === p.no_common_audience_skus.length && missing.size + counts.size === p.total_skus &&
    p.no_question_skus.every(s => missing.has(s)) && new Set(p.no_question_skus).size === p.no_question_skus.length);
  for (const [sku, {product}] of members) {
    verify(product.sku === sku && clean(product.brand) === clean(p.brand) && named(product.model) &&
      (counts.has(sku) || missing.has(sku)));
  }
  return { groups, counts };
}

function audienceRows(data, args) {
  const { groups, counts } = verifyPage(data, args);
  const { audience_focus: focus, brand_audience: page, report, provenance } = data;
  const paths = new Map(provenance.evidence.map(e => [e.evidence_id, e]));
  function finding(index, label, path) {
    const row = report.findings[index];
    const evidence = paths.get(row?.evidence_refs?.[0]);
    verify(row?.label === label && row.evidence_refs.length === 1 && evidence?.field_path === path &&
      named(row.detail) && evidence.excerpt === row.detail);
    return row;
  }
  verify(report.findings.length === groups.size + 1);
  if (focus === undefined) {
    // Original 1.0 pages contain full SKU lists but no representative model outside the page.
    const coverage = finding(0, "资料覆盖", "/brand_audience/no_common_audience_skus");
    const ordered = page.audiences.map((g, i) => ({
      n: g.skus.length, row: finding(i + 1, g.audience.name, "/brand_audience/audiences/" + i),
    })).sort((a, b) => b.n - a.n);
    return [coverage, ...ordered.map(g => g.row)];
  }
  const overlap = [...counts].filter(([, n]) => n > 1).map(([s]) => s);
  verify(focus.method_version === "1.1" && focus.groups.length === groups.size &&
    overlap.length === focus.overlap_skus.length && overlap.every(s => focus.overlap_skus.includes(s)));
  const coverage = finding(0, "资料覆盖", "/brand_audience");
  const rows = focus.groups.map((r, i) => {
    const g = groups.get(r.code);
    verify(g && g.audience.name === r.name && g.skus.length === r.coverage &&
      (!i || focus.groups[i - 1].coverage >= r.coverage) && g.skus.includes(r.sku) &&
      named(r.model) && named(r.question_node) && named(r.factor));
    groups.delete(r.code);
    if (Object.hasOwn(page.members, r.sku)) {
      verify(page.members[r.sku].product.model === r.model && g.cases.some(c =>
        c.sku === r.sku && c.question_node === r.question_node && c.audience.local === r.local_audience &&
        c.factor === r.factor && (r.task === null ? !c.tasks.length : c.tasks.some(t => t.name === r.task))));
    }
    return finding(i + 1, r.name, "/audience_focus/groups/" + i);
  });
  return [coverage, ...rows];
}

export default {
  match({prompt, models}) {
    return !models.length && !adjacent.test(prompt) && audience.test(prompt) ? 2 : 0;
  },
  args({prompt, models, category, channel, channels, dates, dimension}) {
    requireInput(!models.length && category, "请给出要查看服务人群的一个品牌和品类。");
    requireInput(!channel && !channels.length && !dates.length && !dimension &&
      !/渠道|电商|线上|门店|价位|价带|系列|跨品类|各品类|多品类|最近|去年|今年|上半年|下半年|季度|只看|仅看|排除|剔除|[0-9０-９]+(?:元|升|[Ll]|款|周)|占比|比例|买家|实际购买|销量|成交/u.test(prompt),
    "品牌画像仅统计同版授权品类下的产品覆盖，无法按时间、渠道或部分机型筛选，也无法推算买家构成。");
    return {category_code: category, brand: brandFrom(prompt), profile_type: "consumer_audience", limit: 5};
  },
  present(data, {args}) {
    const rows = audienceRows(data, args);
    return {
      subjects: [], primary: rows.slice(0, 3), optional: rows.slice(3, 5),
      actions: [data.brand_audience.no_common_audience_skus.length
        ? "建议先补查未归类机型的选购问题和厂家人群原文，再核实覆盖顺序。"
        : "建议按代表机型回查同一选购问题中的目标人群、任务和选择标准。"],
    };
  },
};
