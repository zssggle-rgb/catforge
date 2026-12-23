import { studyCatalog } from "../manager-answer/study.mjs";

/** @typedef {{question:string, report:string, action:string, models:string[], followUps:{question:string,answer:string}[]}} Brief */
const titles = {
  ...Object.fromEntries(Object.entries(studyCatalog).map(([id, study]) => [id, study.title])),
  "CR-05": "直接竞品与选购关系", "CR-07": "竞品价格与销量影响",
  "BA-05": "单品经营表现", "CR-06": "双品对比",
  "PR-05": "产品定义与核心价值", "CI-04": "目标客群与需求",
};
const plain = content => ({ tag: "plain_text", content });
const line = (text, style = {}) => ({ tag: "div", text: { ...plain(text), ...style } });
const label = text => line(text, { text_size: "notation", text_color: "grey" });
const block = (elements, color) => ({
  tag: "column_set", flex_mode: "none", background_style: color,
  columns: [{ tag: "column", width: "weighted", weight: 1, padding: "12px", elements }],
});
const panel = (title, elements) => ({
  tag: "collapsible_panel", expanded: false, elements,
  header: {
    title: plain(title), icon: { tag: "standard_icon", token: "down-small-ccm_outlined" },
    icon_position: "right", icon_expanded_angle: -180,
  },
});

function splitLong(text) {
  const lines = [];
  while (text.length > 1600) {
    const stop = Math.max(text.lastIndexOf("。", 1599), text.lastIndexOf("\n", 1599));
    const part = stop > 0 ? text.slice(0, stop + 1) : Array.from(text).slice(0, 800).join("");
    lines.push(part);
    text = text.slice(part.length);
  }
  if (text) lines.push(text);
  return lines;
}

// Retain the exact report text. Only use paragraph boundaries to choose what
// to collapse. A different report format falls back to a single details panel.
export function sections(report, models) {
  let [lead, ...tail] = report.split(/\n+/);
  if (lead.length > 180) {
    const at = lead.indexOf("。");
    if (at > 0 && at < 160) {
      if (lead.slice(at + 1)) tail.unshift(lead.slice(at + 1));
      lead = lead.slice(0, at + 1);
    }
  }
  const groups = [];
  for (const text of tail.filter(Boolean)) {
    const model = models.find(m => text.startsWith(m + "｜"));
    if (model || !groups.length) groups.push({ title: model, lines: [] });
    groups.at(-1).lines.push(text);
  }
  return { lead, groups };
}

export function choices(brief) {
  return brief.models.length ? brief.models : brief.followUps.map(x => x.question);
}

function groupDetails(elements) {
  const groups = [];
  for (const item of elements) {
    const last = groups.at(-1);
    if (item.tag === "collapsible_panel" && last?.tag === "collapsible_panel") {
      groups[groups.length - 1] = panel("展开查看详细依据", [...last.elements, ...item.elements]);
    } else {
      groups.push(item);
    }
  }
  return groups;
}

export function makeCard(title, subtitle, elements, compactDetails = false) {
  const card = {
    schema: "2.0", config: { width_mode: "default", update_multi: true },
    header: { template: "blue", title: plain(title), subtitle: plain(subtitle) },
    body: { elements },
  };
  if (Buffer.byteLength(JSON.stringify(card)) > 28000) {
    // Only structured reports repeat every panel heading in its body.
    if (compactDetails) return makeCard(title, subtitle, groupDetails(elements));
    throw Error("card too large");
  }
  return card;
}

// Excerpt complete facts from competition_brief._channel without doing
// arithmetic, ranking a price or inferring a loss. Always keep the source
// paragraphs available. Unknown formats simply get the original panels.
function highlights(groups, scope, models) {
  const period = scope.match(/成交对比为([^，。]+)，份额依次为前四周、近四周、末周。/u);
  if (!period) return [];
  const items = [], missing = new Set();
  for (const { title, lines } of groups) {
    const option = models.indexOf(title);
    const suffix = option < 0 ? "" : " · 对照第" + (option + 1) + "款";
    for (const text of lines) {
      const row = text.match(/^([^（）｜]+)（选购关联）｜我品(.+?) (销量[\d,]+台→[\d,]+台(?:（-?[\d.]+%）)?)，/u);
      if (row) {
        const [, channel, own, volume] = row;
        const share = text.match(/，我品(量份额[^，。]+)，额份额/u)?.[1];
        const status = text.match(/。(三周连续压力信号|三周未触发连续信号|末三周缺可比量价，无法判定)[，。]/u)?.[1];
        if (!status) continue;
        const fact = share ? volume + "，" + share : volume + "，" + status;
        const priority = scope.includes(channel + " " + own);
        items.push({ priority, text: own + " · " + channel + suffix + "\n" + fact });
      }
      if (title && text.endsWith("缺完整四周对照。")) {
        const [subject, rest] = text.split("对" + title + "，");
        if (subject && rest) missing.add(subject + suffix);
      }
    }
  }
  if (!items.length && !missing.size) return [];
  const shown = items.sort((a, b) => Number(b.priority) - Number(a.priority)).slice(0, 4);
  const heading = "有选购关联的渠道 · " + period[1] +
    (shown.some(r => r.text.includes("量份额")) ? "\n销量份额依次为前四周、近四周、末周" : "");
  const result = shown.length ? [label(heading), ...shown.map(r => line(r.text))] : [];
  if (missing.size) result.push(label("缺完整四周对照\n" + [...missing].slice(0, 4).join("\n")));
  if (items.length > shown.length || missing.size > 4) result.push(label("其余渠道见展开明细"));
  return result;
}

function dynamicsBody(groups, models) {
  const first = groups[0];
  const scope = first && !first.title ? first.lines.shift() : "";
  if (first && !first.lines.length) groups.shift();
  const focus = scope.match(/^优先核查 .+?(?=共\d+款候选|去重关联|$)/u)?.[0];
  const count = scope.match(/去重关联[^。]+。/u)?.[0];
  const signals = scope.match(/末三周（[^。]+。/u)?.[0];
  const front = [];
  if (focus) front.push(line(focus));
  if (count || signals) front.push(label([count, signals].filter(Boolean).join("\n")));
  const numbered = models.length && groups.length === models.length &&
    groups.every((g, i) => g.title === models[i]);
  // Do not associate a channel or a selection number with the wrong suffix.
  if (numbered || !models.length) front.push(...highlights(groups, scope, models));
  const details = [];
  if (scope) details.push(panel("查看统计口径和比较范围", splitLong(scope).map(t => line(t))));
  if (numbered) details.push(label("点开型号看依据 · 回复对应序号单独分析"));
  for (const group of groups) {
    const title = numbered ? (models.indexOf(group.title) + 1) + ". " + group.title
      : group.title || "查看渠道量价与竞争依据";
    details.push(panel(title, group.lines.flatMap(splitLong).map(t => line(t))));
  }
  const subject = !models.length && groups[0]?.lines[0]?.match(/^([^｜（）\n]{1,60})｜/u)?.[1];
  return { front, details, numbered, subject };
}

/** @param {Brief} brief */
export function managerCard(brief) {
  const { question, report, action, models } = brief;
  if (!Object.hasOwn(titles, question) || !report?.trim() || !action?.trim()) throw Error("invalid brief");
  if (brief.sections) {
    const items = brief.sections.map(s => s.label + "　" + s.body);
    if ([brief.headline, ...items].join("\n\n") !== report) throw Error("inconsistent brief");
    const elements = [label(brief.headline)];
    for (const [i, item] of items.entries()) {
      const rows = splitLong(item).map(x => line(x));
      if (brief.sections[i].importance === "详情") elements.push(panel(brief.sections[i].label, rows));
      else if (!i) elements.push(block(rows, "blue-50"));
      else if (!["BA-05", "CR-07"].includes(question) || i < 4 || brief.sections[i].importance === "核查") elements.push(...rows);
      else elements.push(panel(brief.sections[i].label, rows));
    }
    elements.push(block([label("下一步核查"), line(action)], "grey-50"));
    const next = choices(brief);
    if (next.length) elements.push(label("你可能还想问 · 回复序号继续"),
      line(next.map((s, i) => (i + 1) + ". " + s).join("\n")));
    return makeCard(titles[question], "小奥  ·  品牌经理研究", elements, true);
  }
  const { lead, groups } = sections(report, models);
  const elements = [block(splitLong(lead).map(t => line(t, { text_size: "heading-3" })), "blue-50")];
  const next = block([label("下一步核查"), line(action)], "grey-50");
  const dynamics = question === "CR-07" ? dynamicsBody(groups, models) : null;
  if (dynamics) {
    elements.push(...dynamics.front, next, ...dynamics.details);
  } else {
    const rows = groups.flatMap(g => g.lines);
    elements.push(...rows.splice(0, 2).flatMap(splitLong).map(t => line(t)));
    if (rows.length) elements.push(panel("展开研究明细", rows.flatMap(splitLong).map(t => line(t))));
    elements.push(next);
  }
  const options = choices(brief);
  if (options.length && !dynamics?.numbered) {
    const title = models.length ? "回复序号，查看对应型号" : "你可能还想问 · 回复序号继续";
    elements.push(label(title), line(options.map((s, i) => (i + 1) + ". " + s).join("\n")));
  }
  const subtitle = models.length ? (dynamics ? "分款查看，销量不合并" : "选定型号后继续原问题")
    : dynamics?.subject || "品牌经理研究";
  return makeCard(titles[question], "小奥  ·  " + subtitle, elements);
}

export function followCard(item) {
  return makeCard("继续追问", "小奥  ·  沿用上次研究的数据版本",
    [block([line(item.question, { text_size: "heading-3" })], "blue-50"), ...splitLong(item.answer).map(t => line(t))]);
}
