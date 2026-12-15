"""Stable first-layer results, independent of which three follow-ups a host displays."""

from typing import Literal

from .brief import Writer
from .catalog import Record
from .competitive_periods import BoardResult, Period, aggregate_period, periods, rivals
from .performance_metrics import (
    ChannelView,
    Sample,
    Split,
    Trajectory,
    channels,
    relative_price,
    sample_view,
    trajectory,
)
from .product_evidence import Understanding, position, understanding
from .retail import monday


class AnswerIndex(Record):
    status: Literal["answered", "partial", "unavailable"]
    result_refs: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    gaps: tuple[str, ...]


class LayerOne(Record):
    questions: dict[str, AnswerIndex]
    weeks: tuple[str, ...]
    channels: tuple[str, ...]
    products: Understanding
    trend: Trajectory | None
    sample: Sample
    own: ChannelView
    other: ChannelView | None
    price_gap: Split | None
    board: BoardResult | None
    pair: tuple[Period, ...]
    aggregate: Period | None


def _product_index(product, put):
    two = product.other is not None
    stories = (product.own, product.other) if two else (product.own,)
    gaps = [f"{s.sku} {g}" for s in stories for g in s.gaps]
    identified = any(s.audiences or s.columns or s.concepts for s in stories)
    put("8A01" if two else "A01", "产品定位、人群与任务", ["products"], identified, gaps + list(product.gaps))
    topics = [t for s in stories for t in s.topics]
    coverage = []
    if any(not s.topics for s in stories):
        coverage.append("缺选购问题")
    if any(t.status in ("incomplete", "no_direct_response") for t in topics):
        coverage.append("部分问题缺直接栏目证据")
    put("8A04" if two else "A11", "核心问题与展示顺序", ["products"], bool(topics), coverage + list(product.gaps))
    if two:
        put(
            "8X03",
            "同题表达与配置边界",
            ["products/axes", "products"],
            bool(product.axes),
            list(product.gaps) + [g for axis in product.axes for g in axis.gaps],
        )


def _sample_index(sample, two, put):
    shares = [p.share_pct for r in sample.reported for p in (r.own, r.other) if p is not None]
    moves = [m and m.direction for r in sample.comparable for m in ((r.own, r.other) if two else (r.own,))]
    gaps = ["部分周、渠道缺销量或分母为零"] if None in shares else []
    valid = any(v is not None for v in shares)
    if not two:
        put("M01", "每周授权实报样本份额", ["sample/reported"], valid, gaps)
    if not moves or not all(moves):
        gaps = gaps + ["部分周无可比共同样本、未报或分母为零"]
    put("8M03" if two else "M02", "同渠道两周共同样本对照", ["sample"], valid if two else any(moves), gaps)


def _period_index(comparison, put):
    put(
        "8A09",
        "按渠道的领先区间",
        ["pair"],
        any(p.leaders for p in comparison),
        ["部分周缺报，连续区间已断开"] if any(len(p.weeks) != len(p.common_units) for p in comparison) else [],
    )
    put(
        "8A10",
        "销量与销额差变化",
        ["pair"],
        any(p.units or p.revenue for p in comparison),
        ["最近两周部分量额不全或不相邻"] if any(not p.units or not p.revenue for p in comparison) else [],
    )


def _board_index(board, put):
    issues = {
        "board_missing": "缺我品出发的原榜",
        "truncated": "榜单不完整",
        "no_visible_match": "授权范围内未找到前十及并列对手",
    }
    for code, title, field in (
        ("X02", "原榜销量差", "own_minus_other_units"),
        ("X03", "原榜成交价差", "other_minus_own_cny"),
        ("X04", "原榜领先区间", "own_minus_other_units"),
    ):
        gaps = [issues[board.status]] if board.status in issues else []
        series = [p for peer in board.peers for p in peer.channels]
        values = [getattr(w, field) for p in series for w in p.weeks]
        if None in values:
            gaps.append("部分对手缺同周可比记录")
        available = any(v is not None for v in values)
        if code == "X04" and any(len(p.common_units) < 2 for p in series):
            gaps.append("部分渠道缺连续周")
        put(code, title, ["board"], available, gaps)


def build_layer(w: Writer, snap, query, products, own, other, pair):
    two = pair is not None
    series = [own, other] if two else [own]
    weeks = (
        snap.weekly_edition.weeks
        if snap.weekly_edition
        else tuple(sorted({p.week for s in series for p in s.totals}, key=monday))
    )
    sample = sample_view(snap, weeks, query.channel, own.sku, other.sku if two else None)
    expected = (
        (query.channel,)
        if query.channel
        else tuple(
            sorted(
                {r.channel for r in sample.reported}
                if snap.weekly_edition
                else {c for s in series for c in s.channels}
            )
        )
    )
    info = understanding(products, pair)
    left = channels(own, weeks, expected)
    right = channels(other, weeks, expected) if two else None
    gap = relative_price(own, other, weeks, expected) if two else None
    history = None if two else trajectory(own, weeks)
    board = None if two else rivals(snap, own, weeks, query.channel, expected)
    comparison = periods(own, other, weeks, expected) if two else ()
    total = aggregate_period(own, other, weeks, expected) if two else None
    index = {}

    def put(code, title, paths, available, gaps):
        pointers = tuple("/layer1/" + p for p in paths)
        notes = tuple(dict.fromkeys(gaps))
        if not available and not notes:
            notes = ("本次缺可核验的" + title + "依据",)
        refs = tuple(w.cite(title, p, "第一层 " + code) for p in pointers) if available else ()
        index[code] = AnswerIndex(
            status="unavailable" if not available else "partial" if notes else "answered",
            result_refs=pointers if available else (),
            evidence_refs=refs,
            gaps=notes,
        )

    _product_index(info, put)
    _sample_index(sample, two, put)
    sides = (left, right) if two else (left,)
    rows = [r for s in sides for r in s.distribution]
    gaps = []
    if len(expected) < 2:
        gaps.append("单一渠道不能判断集中度")
    elif not all(s.largest for s in sides):
        gaps.append("渠道覆盖不足或合计销量为零")
    if two and any(r.change_units is None for r in rows):
        gaps.append("部分渠道缺相邻周")
    put(
        "8C01" if two else "C01",
        "渠道销量与占比",
        ["own", "other", "pair"] if two else ["own"],
        any(r.units is not None for r in rows),
        gaps,
    )
    if two:
        _period_index(comparison, put)
        put(
            "8C04",
            "两侧均价与渠道构成分解",
            ["price_gap", "own", "other"] if gap else ["own", "other"],
            bool(gap or left.split or right.split),
            [] if gap and gap.mix is not None else ["分解需相邻两周相同的多渠道，各渠道销量为正且销额齐全"],
        )
    else:
        enough = len(history.points) >= 3 and all(
            r.change_units is not None and r.change_cny is not None for r in history.points[-2:]
        )
        put(
            "A06",
            "量价转折与连续周数",
            ["trend"],
            bool(history.units or history.prices),
            [] if enough else ["末三周量价不连续，仅列可核对的变化"],
        )
        _board_index(board, put)
    return LayerOne(
        questions=index,
        weeks=weeks,
        channels=expected,
        products=info,
        trend=history,
        sample=sample,
        own=left,
        other=right,
        price_gap=gap,
        board=board,
        pair=comparison,
        aggregate=total,
    )


def _qty(value):
    return format(value.quantize(1), ",") if value == value.to_integral() else format(value, ",f")


def _move(value):
    return ("增加 " if value > 0 else "减少 ") + _qty(abs(value)) + " 台" if value else "持平"


def _lead(value):
    return ("领先 " if value > 0 else "落后 ") + _qty(abs(value)) + " 台" if value else "持平"


def _headline(info):
    sides = [info.own, info.other] if info.other else [info.own]
    periods = "、".join(" / ".join(s.periods) or "待核" for s in sides)
    if info.other:
        axes = sorted(info.axes, key=lambda a: (a.own.role == a.other.role, a.own.ranks == a.other.ranks))
        if not axes:
            return ""
        lines = []
        for a in axes[:2]:
            if a.own.ranks and a.other.ranks:
                lines.append(
                    f"围绕“{a.own.factor}”，我品列为{a.own.role}，商详第 {a.own.ranks[0]} 项。"
                    f"竞品列为{a.other.role}，商详第 {a.other.ranks[0]} 项。"
                )
            else:
                lines.append(f"围绕“{a.own.factor}”，我品见{position(a.own)}，竞品见{position(a.other)}。")
        joint = next(
            (
                a
                for a in axes
                if a.own.ranks and a.own.ranks == a.other.ranks and a.own.ranks[0] <= 3 and a not in axes[:2]
            ),
            None,
        )
        if joint:
            lines.append(f"双方都在商详第 {joint.own.ranks[0]} 项讲到“{joint.own.factor}”。")
        return f"双方资料期依次为 {periods}，仅比较所见版本。" + "".join(lines)
    story = info.own
    core = [t for t in story.topics if t.role.startswith("核心")]
    first = sorted(
        (c for c in story.columns if c.role == "商详卖点" and c.display_rank and c.display_rank <= 3 and c.label),
        key=lambda c: c.display_rank,
    )
    if not core:
        return ""
    names = "、".join(t.factor + "（" + position(t) + "）" for t in core[:2])
    claims = [p.claim for t in core[:2] for p in t.paths if p.claim and p.sources]
    claim = f"。厂家写明“{claims[0]}”" if claims else ""
    lead = "。商详前列依次写着" + "、".join(f"“{c.label}”" for c in first) if first else ""
    return f"{periods} 资料中，核心选购问题为{names}{claim}{lead}。"


def present(w, layer):
    """Keep the strongest product and transaction evidence visible to plain-text clients."""
    info = layer.products
    headline = _headline(info)
    if headline:
        w.add("产品表达", headline, "/layer1/products", "同版选购问题和厂家原文", "conditional")
    if info.own.audiences or (info.other and info.other.audiences):
        lines = []
        for label, story in (("我品", info.own), ("竞品", info.other)):
            if story and story.audiences:
                item = story.audiences[0]
                quote = str(item.value or item.label or "").rstrip("。")
                if quote:
                    lines.append(f"{label}面向“{quote}”")
        if lines:
            w.add("产品人群", "。".join(lines) + "。", "/layer1/products", "厂家目标人群原文")
    if layer.aggregate and layer.aggregate.units:
        row = layer.aggregate
        change = row.units
        text = (
            f"{' 至 '.join(row.comparison_weeks)}，我品从{_lead(change.before)}变为{_lead(change.after)}。"
            f"我品销量{_move(change.own_change)}，竞品销量{_move(change.other_change)}。"
        )
        if row.revenue:
            text += f"销额差变化 {row.revenue.net_change:+,.2f} 元。"
        w.add("同渠道合计", text, "/layer1/aggregate", "共同周成交")
    if layer.own.largest and not layer.other:
        values = "、".join(f"{r.channel}占 {r.share_pct:.2f}%" for r in layer.own.distribution)
        if layer.own.change_units and all(
            r.change_units * layer.own.change_units >= 0 for r in layer.own.distribution
        ):
            top = max(layer.own.distribution, key=lambda r: abs(r.change_units))
            name = "增量" if layer.own.change_units > 0 else "减量"
            values += f"。{top.channel}占本周{name}的 {top.net_contribution_pct:.2f}%"
        w.add("当周销量构成", f"{layer.weeks[-1]} {values}。", "/layer1/own", "同范围销量")
    split = layer.price_gap if layer.other else layer.own.split
    if split and split.mix is not None:
        label = "竞品减我品的成交均价差" if layer.other else "本款成交均价"
        msg = (
            f"{' 至 '.join(layer.own.weeks)}，{label}从 {split.previous_cny:,.2f} 元变为 {split.current_cny:,.2f} 元，变化 {split.change_cny:+,.2f} 元，"
            f"其中渠道内价格贡献 {split.within:+,.2f} 元，渠道构成贡献 {split.mix:+,.2f} 元。"
        )
        w.add("均价分解", msg, "/layer1/price_gap" if layer.other else "/layer1/own/split", "周量价分解")
    if layer.weeks:
        recent = [s for s in layer.sample.reported if s.week == layer.weeks[-1] and s.own.share_pct is not None]
        if recent:
            brief = []
            for s in recent:
                item = f"{s.channel}实报 {s.reported}/{s.authorized} 款，共 {_qty(s.sample_units)} 台，我品占 {s.own.share_pct}%"
                if s.other and s.other.share_pct is not None:
                    item += f"，竞品占 {s.other.share_pct}%"
                brief.append(item)
            w.add(
                "授权样本",
                layer.weeks[-1] + " " + "。".join(brief) + "。仅限本周实报范围。",
                "/layer1/sample/reported",
                "授权周成交",
            )
    if layer.board and layer.board.status != "available":
        w.gaps.append(layer.questions["X02"].gaps[0] + "，不以替代选择代替原榜。")
    if layer.board and layer.board.peers and layer.weeks and layer.channels:
        count = len(layer.board.peers)
        complete = sum(
            all(len(p.common_units) == len(layer.weeks) for p in item.channels) for item in layer.board.peers
        )
        detail = (
            f"按本款原榜前十含并列，授权范围内有 {count} 款。"
            f"其中 {complete} 款在所选 {len(layer.channels)} 个渠道、{len(layer.weeks)} 周均有可比销量。"
        )
        w.add("外部竞争覆盖", detail, "/layer1/board", "原榜及逐周成交")
    return headline


def offer_sample(pool, w, layer):
    for r in layer.sample.comparable:
        if (
            r.weeks[-1] != layer.weeks[-1]
            or not r.own
            or not r.own.direction
            or not (r.previous_only or r.current_only)
        ):
            continue
        a, b = r.sample_units
        rows = [s for s in layer.sample.reported if s.week in r.weeks and s.channel == r.channel]
        if len(rows) != 2:
            continue
        y, z = (s.sample_units for s in rows)
        own = r.own.units
        msg = (
            f"{r.channel} {r.weeks[0]} 至 {r.weeks[1]}，授权样本按各周实报为 {_qty(y)} 和 {_qty(z)} 台。"
            f"固定两周都有记录的 {r.members} 款，销量从 {_qty(a)} 变为 {_qty(b)} 台，"
            f"我品从 {_qty(own[0])} 变为 {_qty(own[1])} 台。仅代表该样本。"
        )
        # Prefer material coverage effects over re-asking the visible summary.
        different = abs((z - y) - (b - a)) > abs(z - y)
        fixed_visible = pool.contains(f"{r.channel} {r.members} 款合计{_move(b-a)}")
        question = f"{r.channel}换成两周都有记录的型号，销量如何变化？"
        if fixed_visible:
            question = f"{r.channel}若按各周全部实报型号统计，销量变化会差多少？"
            msg += f"两种口径的销量变化相差 {_qty(abs((z-y)-(b-a)))} 台。"
        pool.offer(
            "sample",
            5 if layer.other and pool.contains("价差收窄") and pool.contains("价差扩大") else 1 if different else 5,
            question,
            msg,
            w.cite(msg, "/layer1/sample", "授权范围和共同实报分母"),
            anchors=("样本", r.channel),
        )
