"""CR-05. Preserve the two directions of both published relations and rankings."""
import re
from dataclasses import dataclass

from .analysis import Report
from .catalog import Product, normalized
from .categories import RoutingError
from .choices import Alternative
from .impact_report import _price_free
from .manager_brief import name
from .own_competitors import CHOICE_ORDER, OwnCompetitors
from .research import Draft, follow, part


@dataclass(frozen=True)
class Route:
    product: Product
    anchor: Product
    candidate: Product
    edge: Alternative
    path: str
    from_own: bool
    reverse: Alternative | None

    @property
    def channel(self):
        return self.edge.rationale.channel if self.edge.rationale else None

    def same_requirement(self):
        left = self.edge.rationale
        right = self.reverse.rationale if self.reverse else None
        return bool(left and right and left.channel and left.channel == right.channel
                    and left.decision.task == right.decision.task
                    and left.decision.required == right.decision.required)

    def condition(self, field):
        detail = self.edge.rationale
        if not detail:
            return ""
        text = detail.reason if field == "reason" else getattr(detail.decision, field)
        return text if _price_free(text, detail.quote) else ""

    def explain(self):
        task, required, preference = (self.condition(k) for k in ("task", "required", "preference"))
        terms = []
        if task:
            terms.append(f"争的是关注「{task}」的顾客")
        if required:
            terms.append(f"前提是「{required}」")
        if preference:
            terms.append(f"还要比较「{preference}」")
        note = self.condition("reason")
        direction = (f"{self.channel or '渠道未注明'}，{name(self.anchor)}把{name(self.candidate)}"
                     f"列为{'、'.join(self.edge.types)}。")
        limits = []
        if self.edge.rationale:
            for limit in self.edge.rationale.limits:
                limits.append(limit if _price_free(limit, self.edge.rationale.quote) else "还需核对同等购买条件下的价差")
        note = note.rstrip("。").replace("；", "。") if note else "具体取舍需另核，不能据此保证可替换"
        return direction + ("，".join(terms) + "。" if terms else "") + note + "。" + "".join(
            limit.rstrip("。") + "。" for limit in dict.fromkeys(limits))


def _collect(full, forward, subject):
    board = full if isinstance(full, Report) else full.rankings
    routes, ranks, products = [], {}, {}
    ranking_path = "/comparisons" if isinstance(full, Report) else "/rankings"
    choice_path = "/choices" if forward else "/matches"
    choices = full.choices.rows if forward and full.choices else getattr(full, "matches", ())
    boards = (board.rows if forward else board.comparisons) if board else ()
    origin = choice_path + ("/rows" if forward else "")
    for i, row in enumerate(choices):
        product = row.competitor if forward else row.own
        products[product.sku] = product
        for field in ("own_to_competitor", "competitor_to_own"):
            edge = getattr(row, field)
            if edge:
                own = field == "own_to_competitor"
                a, b = (subject, product) if own == forward else (product, subject)
                reverse = row.competitor_to_own if own else row.own_to_competitor
                routes.append(Route(product, a, b, edge, f"{origin}/{i}/{field}", own, reverse))
    for row in boards:
        product = row.competitor if forward else row.own
        products[product.sku] = product
        for own, direction in ((True, row.own_to_competitor), (False, row.competitor_to_own)):
            if direction.status != "matched":
                continue
            a, b = (subject, product) if own == forward else (product, subject)
            pair = direction.pair
            tie = "并列" if (pair.tied or 1) > 1 else ""
            ranks[product.sku, own] = (pair.rank, f"{name(b)}在{name(a)}的榜上{tie}第{pair.rank}。")
    return routes, ranks, products, choice_path, ranking_path


def _scope(full, forward, linked, only):
    board = full if isinstance(full, Report) else full.rankings
    if forward and full.choices and full.choices.anchor_covered:
        scope = f"本次查竞品{full.competitor_count}款，选购图覆盖{full.choices.covered_competitors}款。"
    elif not forward and not isinstance(full, Report) and full.coverage:
        scope = f"本次查我品{full.coverage.own_count}款，选购图覆盖{full.coverage.covered_own}款。"
    else:
        scope = ""
    if scope:
        scope += f"两边查到的型号去重后，{len(linked)}款有选购关联。"
        if only:
            scope += f"另有{len(only)}款仅见榜单关联。"
    else:
        scope = "缺少本款选购关系，无法核实替代条件。"
    if not board:
        scope += "本次缺原榜。"
    else:
        scope += f"原榜只看前{board.top_n}名及并列。"
        if forward:
            missing = board.competitor_to_own_status.get("board_missing", 0)
            absent = board.own_board is None
            gaps = board.own_to_competitor_status.keys() | board.competitor_to_own_status.keys()
        else:
            missing = sum(r.own_to_competitor.status == "board_missing" for r in board.comparisons)
            absent = bool(board.comparisons) and all(
                r.competitor_to_own.status == "board_missing" for r in board.comparisons)
            gaps = {d.status for r in board.comparisons for d in (r.own_to_competitor, r.competitor_to_own)}
        if "truncated" in gaps:
            scope += "部分原榜已截断。"
        if "missing_pair" in gaps:
            scope += "部分型号缺逐对记录。"
        if missing:
            scope += f"{missing}款{'竞品' if forward else '我品'}缺原榜。"
        if absent:
            scope += f"本款{'我品' if forward else '竞品'}缺原榜。"
    return scope + "未查到不能排除竞争。"


def _order(route, prompt, ranks, forward):
    # Compare rank numbers only on the subject's own board. No cross-board score.
    terms = (route.condition(k) for k in ("task", "required", "preference"))
    relevant = any(term[i:i+2] in prompt for term in terms for i in range(len(term) - 1)
                   if not term[i:i+2].isdigit())
    return (not relevant, not route.from_own, not route.same_requirement(), CHOICE_ORDER[route.edge.types[0]],
            ranks.get((route.product.sku, forward), (11,))[0], route.product.sku)


def _match(product, prompt):
    model = re.escape(normalized(product.model))
    return re.search(r"(?<![a-z0-9-])" + model + r"(?![a-z0-9(-])", normalized(prompt))


def _rank_text(ranks, selected, forward):
    # Keep the subject's board together, then show other boards in source order.
    rows = [(own != forward, rank if own == forward else 0, line)
            for (sku, own), (rank, line) in ranks.items() if sku in selected]
    return "".join(r[2] for r in sorted(rows, key=lambda r: r[:2]))


def _other_choices(routes, first):
    # A reverse edge is a different observation even for the same pair.
    lines = []
    for direction, label in ((True, "从我品出发"), (False, "从竞品出发")):
        peers = []
        for r in routes:
            if r.from_own != direction or r.product.sku == first.sku:
                continue
            terms = [r.channel, *r.edge.types, r.condition("task")]
            peers.append(name(r.product) + "（" + "，".join(t for t in terms if t) + "）")
        if peers:
            lines.append(f"{label}还可见" + "、".join(peers) + "。")
    return "\n".join(lines)


def build(full, prompt: str) -> Draft:
    forward = isinstance(full, OwnCompetitors)
    subject = full.own if forward else full.competitor
    if not subject:
        raise RoutingError("请先确认完整型号和我品、竞品身份。")
    routes, ranks, products, choice_path, rank_path = _collect(full, forward, subject)
    mentioned = {sku for sku, product in products.items() if _match(product, prompt)}
    if len({normalized(products[k].model) for k in mentioned}) != len(mentioned):
        raise RoutingError("指定型号对应多款，请补充所比较的 SKU。")
    if len(mentioned) > 1:
        raise RoutingError("请每次指定一对完整型号。")
    linked = {r.product.sku for r in routes}
    ranked = {sku for sku, _ in ranks}
    only = ranked - linked
    scope = _scope(full, forward, linked, only)
    refs = ("/comparisons", "/top_n") if isinstance(full, Report) else (
        ("/choices", "/rankings", "/competitor_count") if forward else ("/coverage", "/matches", "/rankings"))
    channels = {c for c in ("平台电商", "专业电商") if c in prompt}
    direct = bool(re.search("直接竞品|直接竞争|直接对手", prompt))
    focus = ("coverage" if re.search("覆盖|排除|缺榜|查全(?!部)", prompt) else
             "rankings" if re.search("榜|名次|排名|排第|排在", prompt) else "relations")
    if mentioned:
        routes = [r for r in routes if r.product.sku in mentioned]
    if channels:
        routes = [r for r in routes if r.channel in channels]
    if direct:
        routes = [r for r in routes if "直接竞品" in r.edge.types]
    routes.sort(key=lambda r: _order(r, prompt, ranks, forward))
    selected = mentioned or ranked
    board_text = _rank_text(ranks, selected, forward)
    subjects = (subject.model, *(products[k].model for k in sorted(mentioned)))
    sections, options, answers = [], [], []
    initial = routes[0] if routes else None
    if focus == "coverage":
        sections.append(part("查询范围", scope, *refs))
    if focus == "rankings" or (not initial and not (channels or direct)):
        label = "本次原榜" if not channels else "原榜另列，不能代替渠道依据"
        if board_text:
            sections.append(part(label, board_text, rank_path))
        elif focus == "rankings":
            sections.append(part(label, "所查范围未见上榜记录，不能据此排除竞争。", rank_path))
    if initial:
        first = initial.product
        ranked_line = _rank_text(ranks, {first.sku}, forward) if focus != "rankings" else ""
        first_refs = (initial.path, rank_path) if ranked_line else (initial.path,)
        sections.append(part("先看" + name(first), initial.explain() + ranked_line, *first_refs))
        other = next((r for r in routes if r.product.sku == first.sku and r != initial), None)
        if other:
            sections.append(part("反向选购", other.explain(), other.path))
        elif not initial.reverse:
            sections.append(part("反向选购", f"未见{name(initial.candidate)}把{name(initial.anchor)}列为备选的依据。",
                                 choice_path))
        gain, cost = initial.condition("gain"), initial.condition("tradeoff")
        if gain and cost:
            question = f"从{initial.anchor.model}换到{initial.candidate.model}，要权衡什么？"
            answer = f"可能得到「{gain}」，需要核实的取舍是「{cost}」。未明示的能力不能当作没有，也不能据此确认转单。"
            if len(answer) <= 1200:
                answers.append(follow(question, answer, initial.path))
        next_route = next((r for r in routes if r.product.sku != first.sku), None)
        if next_route:
            options.append(part(name(next_route.product) + "的选购条件", next_route.explain(), next_route.path))
    else:
        limit = "、".join(sorted(channels)) + ("直接竞品" if direct else "选购关系")
        sections.insert(0 if focus == "relations" else 1, part("选购依据",
            f"本次未查到符合要求的{limit}。不能从名次推断替代条件。", *refs))
    if focus != "coverage":
        sections.append(part("整体范围", scope, *refs))
    if initial:
        rest = _other_choices(routes, initial.product)
        if rest:
            sections.append(part("其他选购关联", rest, choice_path, importance="详情"))
    if board_text and initial and focus != "rankings":
        others = _rank_text(ranks, only & selected, forward)
        if others and len(others) <= 1200:
            answers.insert(0, follow(f"只在榜单里发现的{len(only & selected)}款分别是谁？", others, rank_path))
        if len(selected) > 1:
            sections.append(part("原榜名次", board_text, rank_path, importance="详情"))
    if not mentioned and linked:
        incoming = sum(bool(r.own_to_competitor) for r in (full.choices.rows if forward else full.matches))
        outgoing = sum(bool(r.competitor_to_own) for r in (full.choices.rows if forward else full.matches))
        mutual = incoming + outgoing - len(linked)
        text = (f"从我品出发{incoming}款，从竞品出发{outgoing}款，其中双向{mutual}款。"
                "两边的任务和渠道可能不同，需分开核实。")
        answers.append(follow("从两个方向看，选购关系有什么不同？", text, choice_path))
    if not options:
        options.append(part("名次的含义", "不同榜单各自排列备选款，不能跨榜比较名次或推断销量影响。", *refs))
    if len(answers) < 3:
        answers.append(follow("能据此认定销量受到了冲击吗？",
                              "还不能。需逐款核对同渠道的多周成交价、销量及市场份额，不能从选购关系或名次推断转单。",
                              *refs))
    return Draft(headline="与".join([name(subject), *(name(products[k]) for k in sorted(mentioned))])
                 + f" · {full.scope.period} 选购关系与原榜", subjects=subjects, focus=focus, sections=tuple(sections),
                 options=tuple(options), answers=tuple(answers[:3]), checks=(
                     "建议按选购条件逐款核实能否替代，同一款在不同渠道分开判断。",
                     "建议先核对缺失的榜单和选购依据，再确定对照范围。"))
