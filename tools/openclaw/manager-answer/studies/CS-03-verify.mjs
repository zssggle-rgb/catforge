import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";

function check(value) {
  if (!value) throw Error("请重查脚本的原始机型、同题依据、素材许可和追问。");
}

const digest = value => /^[0-9a-f]{64}$/.test(value);
const normalize = s => s.normalize("NFKC").toUpperCase().replace(/\s/g, "");
const hasText = s => typeof s === "string" && !!s.trim() && s.trim() !== "-";
const headings = {
  short_video: ["开场分镜", "产品演示", "证据字幕", "结尾口播"],
  livestream: ["开场提问", "现场演示", "资料核对", "互动收尾"],
  product_page: ["首屏文案", "卖点图文", "证据与条件", "选购提示"],
  store: ["导购开场", "陈列示意", "资料页说明", "选购核对"],
};

// Reconstruct Writer.finish using the resolved SKU and category. JSON.parse
// loses the original spelling of numeric cells (notably 0.0).
function verifyOriginal(data, req) {
  const { scope, version, summary, status, content_script, number_literals, report, follow_ups, provenance } = data;
  const seen = new Set();
  function canonical(row) {
    if (Array.isArray(row)) return "[" + row.map(canonical).join(",") + "]";
    if (!row || typeof row !== "object") return JSON.stringify(row);
    return "{" + Object.keys(row).sort().map(key => {
      let value = canonical(row[key]);
      if (key === "value" && Object.hasOwn(number_literals, row.evidence_id)) {
        const raw = number_literals[row.evidence_id];
        check(typeof row.value === "number" && hasText(raw) && JSON.parse(raw) === row.value);
        seen.add(row.evidence_id);
        value = raw;
      }
      return JSON.stringify(key) + ":" + value;
    }).join(",") + "}";
  }
  const { lookup, version: requested, ...query } = req;
  const wire = ["suggestions-v1", "ContentScriptData", { version, scope, summary, status, content_script, number_literals },
    { ...query, sku: content_script.product.sku, category_code: scope.category_code, displayed_summary: null },
    report, follow_ups, provenance.evidence];
  check(lookup === "model" && (!requested || requested === version) &&
    createHash("sha256").update(canonical(wire)).digest("hex") === data.analysis_id &&
    seen.size === Object.keys(number_literals).length);
}

function verifyRoute(script) {
  const { review, message, sources, selection } = script;
  const lead = review.lead;
  if (!message) {
    check(!lead && ["choose", "missing"].includes(review.selection) &&
      !Object.keys(sources).length && !script.scenes.length && !script.audiences.length);
    return;
  }
  const { route, point } = message;
  const people = Object.keys(route.local_audiences).length ? Object.entries(route.local_audiences) :
    route.audiences.map(a => [a.local, a.name]);
  const ids = [...new Set([...point.quotes.map(q => q.evidence_id), ...route.audiences.flatMap(a => a.source_ids)])];
  check(lead && digest(lead.binding) && review.selection === "selected" && lead.suggestion === message.angle &&
    lead.product_node === script.product.node && lead.point_node === point.node && lead.need_node === route.need_node &&
    lead.criterion_node === route.criterion_node && (!script.focus_need || script.focus_need === route.need_number) &&
    route.benefits.some(b => b.section !== "endorsement" && b.point_codes.includes(point.code)) &&
    same(lead.scene_nodes, route.scenes.map(s => s.node)) && same(lead.source_ids, ids) &&
    same(Object.keys(sources).sort(), [...ids].sort()) && same(lead.audience_ids, people.map(([code]) => code)) &&
    same(script.audiences, people.map(([code, label]) => ({code, label}))) &&
    same(script.scenes, route.scenes.map(({code, name}) => ({code, label: name}))));
  for (const [key, items] of [["audience", script.audiences], ["scene", script.scenes]]) {
    const chosen = script.brief[key] ?? (items.length === 1 ? items[0].code : null);
    check(selection[key] === chosen && (!chosen || items.filter(i => i.code === chosen).length === 1));
  }
  check(route.audiences.every(a => a.source_ids.every(id => sources[id].kind === "audience_text")));
  for (const q of point.quotes) {
    const s = sources[q.evidence_id];
    check(s?.evidence_id === q.evidence_id && ["selling_point", "positioning"].includes(s.kind) &&
      hasText(q.excerpt) && [s.label, s.value, s.tag].some(raw => typeof raw === "string" && raw.includes(q.excerpt)));
  }
}

function verifyMaterial(s) {
  const { review, channels } = s;
  const [declaration] = review.campaign_brief.channels;
  check(review.campaign_brief.channels.length === 1 && declaration.channel === s.brief.channel);
  if (declaration.availability === "unavailable") {
    check(!channels.length && !s.selection.channel && !s.sections.length && !s.preview_sections.length);
    return;
  }
  const [c] = channels, { task } = c;
  check(channels.length === 1 && c.channel === declaration.channel && c.channel === s.selection.channel &&
    c.origin === "brief" && c.availability === declaration.availability &&
    same(task.withdrawn, declaration.withdrawn ?? []) &&
    same(c.resources, declaration.resources.filter(key => !task.withdrawn.includes(key))) &&
    task.claim_binding === (review.lead?.binding ?? null) &&
    task.required.includes("素材许可") && same(task.missing, task.required.filter(k => !c.resources.includes(k))));
  const active = c.availability === "available" && !task.missing.length && !!review.campaign_brief.goal && !!review.lead;
  check(active === ["prepare", "trial"].includes(task.status));
  if (task.demonstration) {
    check(active && c.channel !== "product_page" && c.resources.includes(c.channel === "store" ? "同款展机" : "同款样机"));
  }
  const ready = !!s.sections.length && active;
  check(review.mode === (ready ? task.demonstration ? "physical" : "documents" : "preview"));
}

function verifySections(s, data) {
  const { review, selection, sections, preview_sections, closing_options } = s;
  const goal = review.campaign_brief.goal;
  const lines = goal ? sections : preview_sections;
  check((s.state === "draft") === (review.mode !== "preview") && !(goal ? preview_sections : sections).length &&
    review.fact_count === review.claims.length && review.claims.length === (lines.length ? 1 : 0) &&
    same(Object.keys(closing_options).sort(), preview_sections.length ? ["comparison","qualified_inquiry","recall"] : []));
  const expected = [s.message ? "message/route" : "gaps/0"];
  if (lines.length) {
    check(lines.length === (goal ? 4 : 3) && s.message && selection.audience && selection.scene && selection.channel);
    const [claim] = review.claims;
    const source = s.sources[claim.evidence_id];
    check(claim.section === 3 && claim.sentence === 1 && claim.kind === "manufacturer" &&
      claim.scene === selection.scene && ["label","value","tag"].includes(claim.field) &&
      source[claim.field].includes(claim.excerpt) && same(claim.prerequisites, s.message.route.prerequisites) &&
      s.message.point.quotes.some(q => q.excerpt === claim.excerpt && q.evidence_id === claim.evidence_id) &&
      lines[2].wording.startsWith("厂家资料写的是「" + claim.excerpt + "」") &&
      claim.prerequisites.every(p => lines[2].editorial.includes(p)));
    for (const [i, line] of lines.entries()) {
      check(line.label === headings[selection.channel][i] && hasText(line.wording) && hasText(line.editorial) &&
        same(line.references, i === 2 ? [claim.evidence_id] : []) &&
        same(line.resources, review.mode === "preview" ? [] : s.channels[0].task.required));
      const row = data.report.findings[expected.length];
      const credit = i === 2 ? "\n出处　" + claim.evidence_id + " · " + claim.field : "";
      check(row.label === line.label && row.detail === line.wording + "\n制作说明　" + line.editorial + credit);
      expected.push((goal ? "sections/" : "preview_sections/") + i);
    }
    if (!goal) expected.push("closing_options");
    expected.push("review/lead/limits");
  }
  expected.push("review");
  const rows = data.report.findings, refs = data.provenance.evidence;
  check(rows.length === expected.length && refs.length === expected.length);
  expected.forEach((path, i) => {
    const id = "E" + (i + 1);
    check(refs[i].field_path === "/content_script/" + path && refs[i].evidence_id === id &&
      same(rows[i].evidence_refs, [id]) && refs[i].excerpt === rows[i].detail);
  });
  check(same(data.follow_ups.map(q => q.evidence_refs), [["E1"], [lines.length ? "E4" : "E1"], ["E" + rows.length]]));
}

export function verifyScript(data, ctx) {
  const s = data.content_script, req = ctx.args;
  check((!ctx.question || ctx.question === "CS-03") && req.profile_type === "content_script" &&
    s?.question_id === "CS-03" && s.method_version === "1.1" && digest(s.review?.campaign_binding) &&
    same(s.source_methods, { "CS-01": "1.1", "CS-02": "1.1" }) && same(s.scope, data.scope) &&
    s.version === data.version && s.scope.snapshot === data.provenance.snapshot_id && same(s.gaps, data.gaps) &&
    s.state === data.status && s.focus_need === (req.focus_need ?? null) && same(s.brief, req.script_brief) &&
    same(s.review.message_focus, req.message_focus) && same(s.review.campaign_brief, req.campaign_brief));
  const code = normalize(s.product.model), name = normalize(req.sku), brand = normalize(s.product.brand ?? "");
  const capacity = code.match(/^[A-Z]+-(\d+)/)?.[1];
  check(code === name || brand + code === name || s.scope.category_code === "REFRIGERATOR" &&
    brand && capacity && brand + capacity === name.replace(/(?:L|升)?(?:冰箱)?$/, ""));
  verifyOriginal(data, req);
  verifyRoute(s);
  verifyMaterial(s);
  verifySections(s, data);
  return true;
}
