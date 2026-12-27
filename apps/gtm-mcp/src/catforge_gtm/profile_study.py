"""Read PR-05 and CI-04 from the same SKU graph, without merging their evidence."""

import re

from .catalog import known, normalized
from .definition import COOLING_ONLY
from .demand_report import _condition
from .manager_brief import name
from .profile import DemandReport, ProfileReport, _specs
from .research import Draft, follow, part


# Used only to prioritize existing links. No taxonomy, claim or audience is inferred.
_TOPICS = (
    "安装|嵌入|平嵌|零嵌|齐平|凸出|缝隙|橱柜|柜位|占地|能装下|机身宽|尺寸|厚度|超薄",
    "分区|收纳|分开存|分开放|分类放|分类存|囤货|变温|抽屉|搁架|容量",
    "能耗|耗电|节电|省电|能效|节能|电费|功耗", "净化|抑菌|杀菌|除菌|净味|异味|消毒|除味",
    "串味|串臭|双系统|独立制冷|分开制冷|独立循环", "保湿|控湿|湿度|水分",
    "速冻|深冷|冷冻力|冷冻能力|冻透|营养", "颜色|面板|外观|配色|什么色",
    "声音|静音|噪音|噪声|安静|吵不吵", "智能控制|远程|联网|手机控制|app",
    "制冰|冰块", "售后|维修|保修|包换|质保", "清洁|清洗|打理|耐污", "背书|代言|销冠",
)


def _matches(prompt, product):
    text = normalized(prompt).replace(normalized(product.model), "")
    if product.brand:
        text = text.replace(normalized(product.brand), "")
    topics = [pattern for pattern in _TOPICS if re.search(pattern, text)]
    # Also allow a specific component or manufacturer term not in the routing vocabulary.
    terms = set(re.findall(r"[a-z]{3,}(?:\+[a-z]+)?|[0-9]+(?:\.[0-9]+)?(?:mm|cm|kg|°c)", text))
    terms.update(re.findall(r"(?=([\u4e00-\u9fff]{3}))", text))

    def match(values):
        fields = normalized(" ".join(v for v in values if v))
        return any(re.search(p, fields) for p in topics) or any(t in fields for t in terms)

    return match, topics


def _join(items, sep="、"):
    return sep.join(dict.fromkeys(x for x in items if x))


def _sentence(text):
    return text.strip().rstrip("。") + "。"


def _answer(items, title, body, *paths):
    # Avoid cutting off a qualifier to meet a transport limit.
    if len(items) < 3 and body and len(body) <= 1200 and len(title) <= 500 and not any(q.question == title for q in items):
        items.append(follow(title, body, *paths))


def _point_path(code):
    return "/definition/points/" + code.replace("~", "~0").replace("/", "~1")


def _intent(text):
    # State the purpose instead of repeating a guarantee in the manager's summary.
    # The source wording stays in the original graph and attributed quotations.
    return re.sub(r"(?<!\d)0串味|杜绝串味|绝不串味|不串味", "防串味", text)


def _point_detail(point):
    # Keep quantitative tests and superlatives in the attributed original. The
    # first screen only needs the technology unless the claim includes conditions.
    statement = known(point.statement)
    title = _intent(point.name)
    if not statement:
        return title
    effects = r"提高|提升|%|第一|最好|领先|分钟|永久|绝对|不留血水|留存率|0串味|杜绝|十年如新"
    clauses = re.split(r"[，。；]", statement)
    keep = [s for s in clauses if s and not re.search(effects, s)]
    if any(re.search("仅限|条件下|需开启|前提", s) for s in clauses if s not in keep):
        return title + "，标称效果的适用条件需先核对厂家原文"
    detail = _intent("，".join(keep))
    if re.search(r"仅限|条件下|需开启|前提|低至|约|kg/|补冷", detail, re.I):
        return detail
    if not detail or re.search(effects, statement):
        return title
    return detail if title in detail else title + "，" + detail


def _limits(points):
    cautions = [s.caution for p in points for s in p.specifications if s.caution]
    text = " ".join(p.name + (p.statement or "") for p in points)
    if re.search("嵌入|零嵌|平嵌|缝隙|贴墙", text):
        cautions.append("实际安装要核对预留、散热和开门条件。")
    if "营养" in text:
        cautions.append("仅凭标称性能不能确定营养留存率。")
    if re.search("净味|除菌|净化", text):
        cautions.append("净化效果需核对测试条件。")
    if re.search("不串味|0串味|杜绝串味", text):
        cautions.append("防串味的实际效果待验证。")
    return _join(cautions, "")


def _point_fields(point):
    return (point.name, point.statement, *[s.definition.label for s in point.specifications],
            *[s.caution for s in point.specifications])


def _definition(d, prompt):
    match, explicit = _matches(prompt, d.product)
    publication = bool(re.search("宣传|承诺|直接写|对外|发布|文案|物料|广告", prompt))
    position = bool(re.search("整机定位|整款定位|厂家定位|定位原文", prompt))
    groups = [(i, g) for i, g in enumerate(d.groups)]
    core = [(i, g) for i, g in groups if g.section == "core"]
    # A shared specification or warning is not itself another selling point.
    chosen = [p for p in d.points.values() if match((p.name, p.statement))]
    if not chosen and not any(match((g.benefit,)) for _, g in groups):
        chosen = [p for p in d.points.values() if match(_point_fields(p))]
    selected = {p.code for p in chosen}
    hits = [(i, g) for i, g in groups if match((g.benefit,)) or selected.intersection(g.point_codes)]
    focused = bool(hits or chosen)
    points = list({k: d.points[k] for _, g in hits for k in g.point_codes}.values())
    points += [p for p in chosen if p.code in d.ungrouped]
    if not focused and not explicit:
        points = list(d.points.values())
    issues = _join((s.caution for p in points for s in p.specifications), "")
    sections, options, answers = [], [], []
    subject = name(d.product)
    positioning = _join((_sentence(str(m.value)) for m in d.positioning), "")
    if position and positioning:
        lead = f"{subject} 的厂家定位见原文。"
    elif publication and issues:
        lead = f"{subject} 对外使用前要先核对。{issues}"
    elif explicit and not focused:
        lead = f"{subject} 当前卖点中未找到所问项目的直接依据，不能推定没有这项能力。"
    elif publication:
        lead = f"{subject} 仅凭厂家主张无法确认对外承诺，还需核对适用范围与证明材料。"
    elif focused:
        lead = f"{subject} 有相关厂家主张，实际效果需另核。"
    elif core:
        lead = f"{subject} 主打 {len(core)} 项核心价值。以下为厂家主张，实际效果需另核。"
    else:
        lead = f"{subject} 缺少核心价值分组，暂不推定主次。"

    if d.gaps and d.gaps[0].startswith(COOLING_ONLY):
        sections.append(part("适用范围", d.gaps[0], "/definition/gaps/0"))

    def show_position(detail):
        if positioning:
            sections.append(part("厂家定位原文", positioning, "/definition/positioning",
                                 importance="详情" if detail else None))

    if position:
        show_position(False)
    for i, g in (hits if focused else core):
        members = [d.points[k] for k in g.point_codes]
        refs = (f"/definition/groups/{i}", *(_point_path(k) for k in g.point_codes))
        body = _join((_sentence(_point_detail(p)) for p in members), "")
        specs = _join(s for p in members for s in _specs(p))
        if specs:
            body += "登记配置列明" + specs + "。"
        label = {"core": "", "support": "配套卖点 · ", "endorsement": "品牌背书 · "}[g.section]
        sections.append(part(label + _intent(g.benefit), body + _limits(members), *refs))
    if not focused:
        for section, label in (("support", "配套卖点"), ("endorsement", "品牌背书")):
            names = _join(_intent(g.benefit) for _, g in groups if g.section == section)
            if names:
                sections.append(part(label, _sentence(names), "/definition/groups", importance="详情"))
    others = [p for p in points if p.code in d.ungrouped]
    if others:
        sections.append(part("未分组卖点", _join((_sentence(_point_detail(p)) for p in others), "") +
                             _limits(others), *(_point_path(p.code) for p in others)))
    if not d.points and d.originals:
        facts = _join(str(m.value if known(m.value) is not None else m.label) for m in d.originals)
        sections.append(part("厂家卖点原文", facts, "/definition/originals"))
    if issues and not focused and not publication:
        sections.append(part("资料核对", issues, "/definition/points", importance="详情"))
    if not position:
        show_position(bool(sections))
    if not sections:
        sections.append(part("当前资料", "没有可核对的产品主张。", "/definition/status"))

    if issues and not publication:
        _answer(answers, "哪些资料用于宣传前需要再核对？", issues, "/definition/points")
    for p in points:
        excerpts = _join(("“" + q.excerpt + "”" for q in p.quotes))
        if excerpts:
            _answer(answers, f"「{p.name}」有哪些原文依据？", "厂家资料中写到" + excerpts + "。" +
                    _limits([p]) + "标称效果需对照测试资料。", _point_path(p.code))
        if len(answers) >= 3:
            break
    for p in points:
        if p.specifications and not any(s.caution for s in p.specifications) and p.code not in selected:
            specs = _join(_specs(p))
            if specs and not any(specs in s.body for s in sections):
                options.append(part("配套配置", f"「{p.name}」登记配置列明{specs}。", _point_path(p.code)))
                break
    checks = ("建议对外使用前核对厂家原文、登记范围和测试条件。", "建议核对实际使用环境和功能开启条件。")
    return Draft(headline=lead, subjects=(d.product.model,), focus="claim" if focused or publication else "definition",
                 sections=tuple(sections), options=tuple(options), checks=checks, answers=tuple(answers[:3]))


def _need_details(n):
    yield n.question
    for item in n.scenes:
        yield item.name
    for c in n.criteria:
        yield c.standard
        for r in c.responses:
            if r.point:
                yield r.point.name


def _audience_match(n, terms):
    names = [a.name for a in n.audiences]
    names.extend(t.name for a in n.audiences for t in a.tags)
    names.extend(name for c in n.criteria for name in c.local_audiences.values())
    return any(term in value for term in terms for value in names)


def _response(row):
    claim = _intent(row.point.name) if row.point else None
    limits = [_condition(x) for x in row.prerequisites]
    if row.support:
        for condition in _condition(row.support).split("。"):
            # Omit a tautology only when the very same capability has just been
            # named. An enabling condition, measurement or conflict must survive.
            if claim and condition.startswith("需保持") and condition.endswith("能力") and condition[3:-2] in claim:
                continue
            condition = re.sub(r"^需保持(.+)开启$", r"需开启\1", condition)
            if claim and condition.startswith("本款宣称") and "，" in condition:
                stated, limit = condition.split("，", 1)
                if stated[4:] in claim:
                    condition = limit
            limits.append(condition)
    conditions = _join(limits, "。")
    response = "厂家主打" + claim if claim else "未见直接关联的卖点，能力待核"
    return _sentence(response) + (_sentence(conditions) if conditions else "")


def _criterion(c, people):
    # Every qualification stays with its own response, not all responses to the need.
    local = _join(c.local_audiences.values())
    who = "对" + local + "，" if local and local != people else ""
    replies = _join((_response(r) for r in c.responses), "")
    return who + "选购时看" + _sentence(c.standard) + (replies or "未见本项的直接回应。")


def _need_body(n, target):
    people = _join(a.name for a in n.audiences)
    scene = _join(s.name for s in n.scenes)
    tasks = _join(t.name for t in n.tasks)
    who = "这项涉及" + _sentence(people) if people and people != target else ""
    context = "在" + scene + "，" if scene else ""
    if tasks and (scene or not n.criteria):
        context += "要" + _sentence(tasks)
    criteria = _join((_criterion(c, people) for c in n.criteria), "")
    return who + context + (criteria or "没有关联的选择标准，暂不能判断本款如何回应。")


def _order(need):
    tier = {"核心选购因素": 0, "重点比较因素": 1, "辅助考虑因素": 2}.get(need.role, 3)
    complete = need.criteria and all(c.responses and all(r.point for r in c.responses) for c in need.criteria)
    return tier, not complete


def _demand(d, prompt):
    target = _join(str(m.value).strip("。") for m in d.originals)
    match, explicit = _matches(prompt, d.product)
    rows = sorted(enumerate(d.needs), key=lambda x: _order(x[1]))
    # Merge only identical readable paths including the task, standard, audience and limitations.
    rendered = {}
    for i, n in rows:
        rendered.setdefault((n.factor, _need_body(n, target)), []).append(i)
    paths = [(label, text, tuple(f"/demand/needs/{i}" for i in indexes), d.needs[indexes[0]])
             for (label, text), indexes in rendered.items()]
    # Prefer a task about storage over an unrelated warranty criterion that
    # merely mentions a shelf. Resolve each named concern on its own so that
    # a second condition expressed only in a criterion is still visible.
    topics = []
    for pattern in explicit or [None]:
        def select(values):
            return re.search(pattern, normalized(" ".join(values))) if pattern else match(values)

        primary = [row for row in paths if select((row[3].factor, *(t.name for t in row[3].tasks)))]
        relevant = primary or [row for row in paths if select(_need_details(row[3]))]
        topics.extend(row for row in relevant if row not in topics)
    # A configuration such as a 'mother and baby' drawer cannot identify the
    # household. Only the people linked to this question can support a match.
    segments = re.findall("独居|单身|新婚|母婴|宝妈|婴幼儿|有娃|老人|老年|银发|三口|多口|租房|租客|上班族", prompt)
    selected = ([row for row in (topics if explicit or topics else paths) if _audience_match(row[3], segments)]
                if segments else topics)
    focused = bool(selected)
    sections, answers, options = [], [], []
    subject = name(d.product)
    actual = re.search("真实买家|实际买家|实际购买|满意|评价|买得最多|占比|下单", prompt)
    intro = f"{subject} 面向{target}。" if target else f"{subject} 缺少厂家目标人群原文。"
    if actual:
        intro = f"{subject} 的画像仅说明设计目标，实际买家构成、购买动因和评价需要消费者证据。"
    elif segments and not selected:
        intro = f"{subject} 的选购问题没有单列所问人群与要求的对应关系，以下仅说明本款的整体目标。"
    elif explicit and not selected:
        intro = f"{subject} 暂未找到直接对应这个要求的选购问题。"
    elif focused:
        intro = f"{subject} 先看" + _join(n[0] for n in selected) + "。"
    elif d.needs:
        intro += f"本款有 {len(d.needs)} 个选购问题，展示次序不代表买家偏好排名。"

    visible = selected or paths[:3]
    for label, text, refs, n in visible:
        sections.append(part(label, text, *refs))
    if not paths:
        sections.append(part("选购依据", "当前缺少本款选购问题，不能将其他款的卖点作为本款回应。", "/demand/needs"))
    if (focused or actual or explicit or segments) and target:
        sections.append(part("厂家目标人群", _sentence(target) + "实际买家构成需另行核实。", "/demand/originals"))
    rest = [row for row in paths if row not in visible]
    if rest:
        rows_text = "\n".join(f"{label}　{body}" for label, body, _, _ in rest)
        sections.append(part("其他选购问题", rows_text, *(p for row in rest for p in row[2]), importance="详情"))

    for label, text, refs, n in rest:
        _answer(answers, f"关注「{label}」时，本款如何回应？", text, *refs)
        if len(answers) == 3:
            break
    for label, _, refs, n in visible:
        excerpts = _join("“" + q.excerpt + "”" for c in n.criteria for r in c.responses if r.point for q in r.quotes)
        if excerpts:
            _answer(answers, f"「{label}」有哪些厂家原文依据？",
                    "厂家资料提到" + excerpts + "。实际效果还要核对使用条件和实测。", *refs)
        if len(answers) >= 3:
            break
    if not actual and len(answers) < 3 and (paths or target):
        _answer(answers, "能据此判断实际购买原因吗？", "画像只说明产品的目标和回应，购买动因还需要消费者自述或选择记录。",
                "/demand/originals", "/demand/needs")
    if d.needs and not any(n.scenes for n in d.needs):
        options.append(part("场景范围", "现有选购问题均未单列使用场景，不能据此推断家庭生活阶段。", "/demand/needs"))
    checks = ("建议按所关心的选购标准核对本款配置和使用条件。", "建议用用户访谈或实际反馈核验购买原因与体验。")
    if actual:
        checks = checks[::-1]
    return Draft(headline=intro, subjects=(d.product.model,), focus="need" if selected else "demand",
                 sections=tuple(sections), options=tuple(options), checks=checks, answers=tuple(answers))


def build(full: ProfileReport | DemandReport, prompt: str) -> Draft:
    """Use the current turn's focus; a prior turn can supply identity, never a new claim."""
    current = prompt.rsplit("本次问题为「", 1)[-1]
    if isinstance(full, DemandReport):
        return _demand(full.demand, current)
    return _definition(full.definition, current)
