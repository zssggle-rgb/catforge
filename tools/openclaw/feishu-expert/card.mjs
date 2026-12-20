/** @typedef {{question:string, report:string, action:string, models:string[], followUps:{question:string,answer:string}[]}} Brief */
const titles = {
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
  tag: "collapsible_panel", expanded: false, header: { title: plain(title) }, elements,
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

export function makeCard(title, subtitle, elements) {
  const card = {
    schema: "2.0", config: { width_mode: "default", update_multi: true },
    header: { template: "blue", title: plain(title), subtitle: plain(subtitle) },
    body: { elements },
  };
  if (Buffer.byteLength(JSON.stringify(card)) > 28000) throw Error("card too large");
  return card;
}

/** @param {Brief} brief */
export function managerCard(brief) {
  const { question, report, action, models } = brief;
  if (!Object.hasOwn(titles, question) || !report?.trim() || !action?.trim()) throw Error("invalid brief");
  const { lead, groups } = sections(report, models);
  const elements = [block(splitLong(lead).map(t => line(t, { text_size: "heading-3" })), "blue-50")];
  const dynamics = question === "CR-07";
  const first = groups[0];
  if (first && !first.title) {
    // For dynamics, preserve the actual version's scope and priority in full.
    const visible = dynamics ? 1 : 2;
    const rows = first.lines.splice(0, visible);
    for (const row of rows) {
      if (dynamics) {
        const [focus, ...scope] = row.split(/(?=共\d+款候选|去重关联|末三周（|成交对比为)/u);
        elements.push(...splitLong(focus).map(t => line(t)));
        if (scope.length) elements.push(label(scope.join("\n")));
      } else elements.push(...splitLong(row).map(t => line(t)));
    }
    if (!first.lines.length) groups.shift();
  }
  for (const group of groups) {
    const rows = group.lines.flatMap(splitLong).map(t => line(t));
    elements.push(panel(group.title || (dynamics ? "渠道量价与竞争依据" : "展开研究明细"), rows));
  }
  elements.push(block([label("下一步核查"), line(action)], "grey-50"));
  const options = choices(brief);
  if (options.length) {
    const title = models.length ? "回复序号，查看对应型号" : "你可能还想问 · 回复序号继续";
    elements.push(label(title), line(options.map((s, i) => (i + 1) + ". " + s).join("\n")));
  }
  return makeCard(titles[question], models.length ? "小奥  ·  分款查看，销量不合并" : "小奥  ·  品牌经理研究", elements);
}

export function followCard(item) {
  return makeCard("继续追问", "小奥  ·  沿用上次研究的数据版本",
    [block([line(item.question, { text_size: "heading-3" })], "blue-50"), ...splitLong(item.answer).map(t => line(t))]);
}
