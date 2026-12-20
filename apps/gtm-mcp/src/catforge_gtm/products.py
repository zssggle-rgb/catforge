"""Read-only T7 and T8 workflows. Computations share T2 knowledge and T5 time series."""

import re
from collections import defaultdict
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .benchmark import InstallationCondition, read_product_benchmarks
from .brief import Options, Presentation, Writer
from .business_performance import business_report
from .catalog import Material, Product, ProductScope, Record, Selector, Text, normalized, require
from .categories import RoutingError
from .choices import Alternative
from .comparison import ComparisonData, Placement, compare_products, product_side
from .competitive_comparison import competitive_report, read_competitive_comparison
from .iteration_plan import build_iteration_plan, iteration_report
from .knowledge import read_t7
from .observations import CopyRevision, Feedback, PriceChoice, Window
from .price_adjustment import read_price_adjustment
from .price_adjustment_report import price_report
from .product_diagnosis import concise, diagnosis_report, read_diagnosis
from .release import Snapshot
from .recommendations import Suggestions
from .retail import Difference, Series, WeeklyEdition, compare_series, monday, series
from .sales_questions import paired_sales, single_sales
from .semantic import Membership


class ProductRequest(Options):
    own: Text = Field(max_length=256, description="授权我品编码或完整型号")
    lookup: Literal["sku", "model"] = "sku"
    channel: Text | None = Field(default=None, max_length=128, description="只过滤成交周表，不过滤产品资料或链接监测价")
    version: Text | None = None

    def selector(self, value, role="own"):
        return Selector(role=role, value=value, lookup=self.lookup)


class PerformanceRequest(ProductRequest):
    own: Text = Field(max_length=256, description="必填。授权我品编码，或 lookup=model 时传完整型号、冰箱品牌加容量简称")
    compact: bool = Field(False, strict=True, description="仅 diagnosis 可用。智能体优先传 true，返回诊断与引用，省略原始明细。")
    sibling: Text | None = Field(default=None, max_length=256, description="可选的同门我品，使用相同查找方式")
    view: Literal["overview", "business_performance", "diagnosis", "price_adjustment"] = Field(
        default="overview", description="按视图选择单款总览、量价、经营诊断或调价试算")
    competitor: Text | None = Field(default=None, max_length=256, description="调价案的授权竞品")
    price_step_pct: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=20, decimal_places=2,
                                          description="上下调试算的对称幅度，缺省以 5% 进行比较")

    @model_validator(mode="after")
    def price_inputs(self):
        require(not self.compact or self.view == "diagnosis", "compact 仅适用于经营诊断")
        if self.view == "price_adjustment":
            require(self.channel, "调价案需指定已发布成交渠道")
        else:
            require(self.competitor is None and self.price_step_pct is None, "竞品和试算幅度仅用于调价案")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if not self.compact:
            data.pop("compact", None)
        if self.view != "price_adjustment":
            data.pop("competitor", None)
            data.pop("price_step_pct", None)
        return data


class PairInput(ProductRequest):
    competitor: Text = Field(max_length=256, description="授权竞品编码或完整型号")


class PairRequest(PairInput):
    view: Literal["overview", "competitive_comparison", "iteration_plan"] = "overview"
    conditions: tuple[InstallationCondition, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def iteration_conditions(self):
        if self.view == "iteration_plan":
            require(self.channel is not None, "产品迭代需指定同档对照渠道")
            require(len({c.metric for c in self.conditions}) == len(self.conditions), "同一安装条件重复")
        else:
            require(not self.conditions, "安装条件仅用于产品迭代")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.view != "iteration_plan":
            data.pop("conditions", None)
        return data


class Profile(Record):
    identity: Product
    highlights: tuple[Material, ...]
    markets: tuple[Membership, ...]
    retail: Series
    revisions: tuple[CopyRevision, ...]
    selling_point_change: Literal["assumed_unchanged", "unchanged", "changed"] | None = Field(
        description="无同源两期资料时沿用现有卖点，记为 assumed_unchanged。无卖点时为空。")
    feedback: tuple[Feedback, ...]


class ProductData(Record):
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None = None
    source: Literal["published", "sample"]
    status: Literal["ok", "partial", "unavailable"]
    summary: Text
    own: Profile
    other: Profile | None = None
    comparison: ComparisonData | None = None
    differences: tuple[Difference, ...] = ()
    selections: tuple[PriceChoice, ...] = ()
    windows: dict[str, Window] = {}
    alternatives: tuple[Alternative, ...] = ()
    placements: tuple[Placement, ...] = ()


class ProductReport(ProductData, Presentation):
    pass


def _revision_pairs(revisions: tuple[CopyRevision, ...]):
    """The observation binding guarantees one revision per source and date."""
    by_source = defaultdict(list)
    for row in revisions:
        by_source[row.source].append(row)
    return [(rows[-2], rows[-1]) for rows in by_source.values() if len(rows) >= 2]


def _profile(snapshot, sku, channel):
    catalog, extra = snapshot.catalog, snapshot.observations
    profile = snapshot.knowledge.profiles.get(sku)
    material = [m for m in catalog.materials.get(sku, ()) if m.kind in ("selling_point", "positioning")
                and (m.label or m.value)]
    material.sort(key=lambda m: (m.display_rank or 10000, m.slot or 10000, m.evidence_id))
    revisions = tuple(sorted((r for r in extra.revisions if r.sku == sku), key=lambda r: r.period)) if extra else ()
    pairs = _revision_pairs(revisions)
    change = None
    if pairs:
        change = "changed" if any(a.titles != b.titles for a, b in pairs) else "unchanged"
    elif revisions or any(m.kind == "selling_point" for m in material):
        change = "assumed_unchanged"
    return Profile(
        identity=catalog.view(sku).model_copy(update={"facts": ()}), highlights=material[:5],
        markets=profile.memberships if profile else (), retail=series(snapshot, sku, channel),
        revisions=revisions, selling_point_change=change,
        feedback=extra.feedback(sku) if extra else ())


def _sales(w, own):
    points = own.retail.totals
    if not points:
        w.gaps.append("所选范围没有本款周成交记录，销量未知。")
        return None
    last = points[-1]
    detail = "、".join(f"{r.week} {r.units:,} 台" if r.units is not None else f"{r.week} 总量待核"
                      for r in points[-3:])
    if last.change_units is not None:
        detail += f"。{last.week} 比前周{_change(last.change_units)}，{_growth(last.growth_rate)}"
    if last.average_cny is not None:
        detail += f"。{last.week} 成交均价 {last.average_cny:,.2f} 元"
    if len(points) < 2 or last.change_units is None:
        w.gaps.append("缺少相邻两周的完整可比销量，暂不判断环比。")
    if last.missing_channels:
        w.gaps.append("当周缺报渠道包括" + "、".join(last.missing_channels) + "，缺报未按零处理。")
    ref = w.add("本款表现", detail + "。", "/own/retail/totals", "周成交")
    parts = []
    for channel, rows in own.retail.channels.items():
        row = rows[-1]
        if monday(row.week) != monday(last.week) or row.units is None:
            continue
        note = f"{channel} {row.units:,} 台"
        if row.change_units is not None:
            note += "，比前周" + _change(row.change_units) + "，" + _growth(row.growth_rate)
        parts.append(note)
    if parts:
        w.add("渠道分布", last.week + " " + "。".join(parts) + "。", "/own/retail/channels", "渠道周表")
    if len(points) >= 26 and all(p.change_units is not None for p in points[-25:]):
        recent = sum(p.units for p in points[-13:]) / 13
        previous = sum(p.units for p in points[-26:-13]) / 13
        w.add("半年趋势", f"最近十三周周均 {recent:,.1f} 台，前十三周周均 {previous:,.1f} 台。",
              "/own/retail/totals", "连续二十六周")
    return ref


def _growth(rate):
    if rate is None:
        return "前周为零，不计算增长率"
    return f"销量环比 {rate:+.2f}%" if rate else "销量环比 0.00%"


def _change(delta):
    if not delta:
        return "持平"
    return f"{'增加' if delta > 0 else '减少'} {abs(delta):,} 台"


def _product(w, profile, side):
    model = profile.identity.model
    main = [m for m in profile.highlights if m.kind == "selling_point" and m.display_rank and 1 <= m.display_rank <= 3]
    if main:
        labels = "、".join(f"第 {m.display_rank} 项“{str(m.label or m.value)[:55]}”" for m in main)
        if main[0].period:
            labels = f"{main[0].period} 资料，" + labels
        w.add(model + " 的表达", labels + "。", f"/{side}/highlights", "厂家资料顺序")
    elif profile.highlights:
        col = profile.highlights[0]
        w.add(model + " 的主张", str(col.label or col.value)[:120], f"/{side}/highlights", "厂家资料")
    if profile.markets:
        markets = "、".join(dict.fromkeys(m.name or m.market for m in profile.markets[:3]))
        w.add(model + " 的市场", markets + "。仅说明图谱归属，未计算市场份额。", f"/{side}/markets", "图谱归属")
    for old, new in _revision_pairs(profile.revisions):
        if old.titles != new.titles:
            text = f"{old.period} 的卖点为{'、'.join(old.titles)}。{new.period} 为{'、'.join(new.titles)}。"
            w.add(model + " 的卖点变化", text + "资料日期不能代替上线时间。", f"/{side}/revisions", new.source)
    for i, item in enumerate(profile.feedback):
        if item.topic_known:
            stage = "全款明确购买理由" if item.phase == "reason" else "该主题可判断体验"
            text = (f"{model} 的{stage}共 {item.denominator} 个事件。其中“{item.topic}”已核 {item.topic_known} 个，"
                    f"支持 {item.support}、反例 {item.counter}、混合 {item.mixed}。另有 {item.unknown} 个待核。")
            w.add("用户原声", text, f"/{side}/feedback/{i}", "去重的已核原评")


def _difference(w, differences, role):
    if not differences:
        w.gaps.append("两款缺少同周同渠道成交，不能对照量价。")
        return
    for i in range(len(differences) - 1, max(-1, len(differences) - 4), -1):
        row = differences[i]
        delta, price = row.own_minus_other_units, row.other_minus_own_cny
        detail = f"{row.week} {row.channel}，"
        if delta is not None:
            detail += f"我品比{role}{'多' if delta > 0 else '少'}卖 {abs(delta):,} 台" if delta else "两款销量相同"
        else:
            detail += "销量差未知"
        if price is not None:
            detail += f"，{role}均价比我品{'高' if price > 0 else '低'} {abs(price):,.2f} 元" if price else "，均价相同"
        else:
            detail += "，均价差未知"
        for name, rate in (("我品", row.own_growth_rate), (role, row.other_growth_rate)):
            detail += f"，{name}" + (_growth(rate) if rate is not None else "缺可比基数，不计算增长率")
        w.add(role + "对照", detail + "。", f"/differences/{i}", "同渠道同周成交")


def _comparison(w, pair):
    if pair.rows:
        shared = sum(row.basis == "shared_axis" for row in pair.rows)
        detail = f"双方购买问题对齐后共 {len(pair.rows)} 行，{shared} 行有共同关注点。相同关注点仍需核对各自的原话。"
        w.add("购买问题", detail, "/comparison/rows", "产品图谱", "conditional")
        for row in pair.rows:
            if row.basis != "shared_axis":
                continue
            left = next(q for q in pair.left.questions if q.question.number == row.left)
            right = next(q for q in pair.right.questions if q.question.number == row.right)
            ltext = _placement(left)
            rtext = _placement(right)
            if ltext != rtext:
                w.add("同一关注点的表达差异", f"我品关注“{left.question.text}”，{ltext}。"
                      f"竞品关注“{right.question.text}”，{rtext}。", "/comparison", "购买问题与商详位置", "conditional")
                break


def _placement(item):
    if item.confidence == "incomplete":
        return "栏目映射不完整"
    return f"第 {item.ranks[0]} 项" if item.ranks else "尚未定位直接回应的卖点位置"


def _pair_questions(pool, w, data):
    pair = data.comparison
    left = {x.question.number: x for x in pair.left.questions}
    right = {x.question.number: x for x in pair.right.questions}
    for row in pair.rows:
        if row.basis != "shared_axis":
            continue
        a, b = left[row.left], right[row.right]
        if _placement(a) == _placement(b) and a.question.role == b.question.role:
            continue
        detail = (f"我品的{a.question.role}问题“{a.question.text}”，{_placement(a)}。"
                  f"竞品的{b.question.role}问题“{b.question.text}”，{_placement(b)}。")
        pool.offer("placement", 6, "两款分别把哪些购买问题放在前面讲？",
                   detail + "先核对资料日期和当前页面。共同关注不等于条件相同，未定位也不能判断功能缺失。",
                   w.cite(detail, "/comparison", "双方原始购买问题与展示位置"), anchors=("购买问题", "关注点"))
    for i, item in enumerate(data.selections):
        event = item.event
        if not event.chosen or not event.choice_quote:
            continue
        side = "我品" if event.chosen == data.own.identity.sku else "竞品"
        detail = f"有一条明确选择{side}的记录，原话是“{event.choice_quote}”。"
        if event.reason:
            detail += f"提到的理由是“{event.reason}”。"
        if item.conflict:
            detail += "价格证据冲突，不能判断实际价差。"
        elif item.chosen_minus_other is not None:
            detail += f"同条件下所选款减另一款的报价为 {item.chosen_minus_other:+,.2f} 元。"
        pool.offer("choice", 2, "有顾客明确在这两款之间做过取舍吗？", detail + "单条记录不能代表全部买家。",
                   w.cite(detail, f"/selections/{i}", "同次取舍原话"), anchors=("取舍", "顾客"))


def _product_questions(pool, w, data):
    for side, profile in (("own", data.own), ("other", data.other)):
        if not profile:
            continue
        name = profile.identity.model
        for i, item in enumerate(profile.feedback):
            if not item.topic_known:
                continue
            phase = "购买理由" if item.phase == "reason" else "用后体验"
            detail = (f"{name} 的{phase}样本共 {item.denominator} 个事件，“{item.topic}”已核 {item.topic_known} 个，"
                      f"支持 {item.support}、反例 {item.counter}、混合 {item.mixed}，另有 {item.unknown} 个待核。")
            pool.offer("feedback", 4 if item.counter else 8, f"顾客谈到「{item.topic}」时，有没有不同的{phase}？",
                       detail + "仅限这批已核记录。", w.cite(detail, f"/{side}/feedback/{i}", "原评去重事件"),
                       anchors=(item.topic, "体验", "顾客"))
        for old, new in _revision_pairs(profile.revisions):
            if old.titles == new.titles:
                continue
            pos = next(i for i in range(max(len(old.titles), len(new.titles)))
                       if old.titles[i:i+1] != new.titles[i:i+1])
            before, after = (x.titles[pos] if pos < len(x.titles) else "本次资料未列" for x in (old, new))
            detail = f"{name} 的{new.source}第 {pos+1} 项，{old.period} 为“{before}”，{new.period} 为“{after}”。"
            pool.offer("revision", 5, f"{name} 最近改了哪条卖点？", detail + "资料变化不能证明产品配置调整或销量变化的原因。",
                       w.cite(detail, f"/{side}/revisions", "同源两期资料"), anchors=("卖点", "调整"))

    for i, entry in enumerate(data.placements):
        if entry.confidence != "direct" or not entry.ranks:
            continue
        col = next((c for c in data.own.highlights if c.evidence_id in entry.columns
                    and c.display_rank == entry.ranks[0] and c.kind == "selling_point"), None)
        if not col:
            continue
        detail = (f"{col.period or '本次'}资料第 {col.display_rank} 项“{col.label or col.value}”"
                  f"回应了{entry.question.role}问题“{entry.question.text}”。")
        action = ("先核对当前页面，再在价格和权益相同的条件下测试前置展示，比较加购与成交。"
                  if col.display_rank > 1 else "可将首位卖点与同一细分市场的竞品对照，检查表达差异。")
        pool.offer("placement", 5, f"「{entry.question.factor}」在页面上够醒目吗？", detail + action,
                   w.cite(detail, f"/placements/{i}", "购买问题关联"),
                   w.cite(str(col.label or col.value), "/own/highlights", "厂家原始栏目"),
                   anchors=(entry.question.factor, "卖点"))

    main = [e for e in w.evidence if e.field_path == "/own/highlights"]
    other = [e for e in w.evidence if e.field_path == "/other/highlights"]
    if main:
        first = main[0]
        if other:
            pool.offer("placement", 8, "两款各自把什么卖点放在前面？",
                       "我品" + first.excerpt + "对照款" + other[0].excerpt + "可进一步对照两款的配置和展示顺序。",
                       first.evidence_id, other[0].evidence_id, anchors=("卖点", "主张"))
        else:
            headline = data.own.highlights[0]
            topic = str(headline.label or headline.value)[:20]
            pool.offer("placement", 6, f"「{topic}」在厂家资料里怎样呈现？",
                       first.excerpt,
                       first.evidence_id, anchors=(topic, "卖点"))
    if data.alternatives:
        ref = next(e for e in w.evidence if e.field_path == "/alternatives")
        pool.offer("alternatives", 9, "这款有哪些可比较的竞品？",
                   ref.excerpt + "这些是本款出发的备选，不能推断实际转单。", ref.evidence_id, anchors=("备选", "竞品"))
    if data.own.markets:
        ref = next(e for e in w.evidence if e.field_path == "/own/markets")
        pool.offer("market", 11, "判断市场表现，应该和哪类产品比？",
                   ref.excerpt + "需限定相同渠道、期间和细分成员，再比较成交份额。", ref.evidence_id)


def _questions(w, data, query):
    pool = Suggestions(query.displayed_summary or data.summary)
    end = data.weekly_edition.weeks[-1] if data.weekly_edition else None
    if not data.comparison:
        single_sales(pool, w, data.own.retail, end)
    else:
        _pair_questions(pool, w, data)
    if data.other:
        paired_sales(pool, w, data.own.retail, data.other.retail, data.differences, end, not data.comparison)
    _product_questions(pool, w, data)
    scope = f"本次分析{data.own.identity.model}" + (f"与{data.other.identity.model}" if data.other else "") + "。"
    scope_ref = w.cite(scope, "/own/identity", "分析对象")
    identities = [scope_ref]
    if data.other:
        identities.append(w.cite(data.other.identity.model, "/other/identity", "对照型号"))
    if data.own.retail.totals and not data.comparison:
        ref = next(e.evidence_id for e in w.evidence if e.field_path == "/own/retail/totals")
        last = data.own.retail.totals[-1]
        if last.average_cny is not None:
            pool.offer("price_action", 20, "成交均价能当成顾客看到的标价吗？",
                       f"{last.week} 的成交均价为 {last.average_cny:,.2f} 元。核对标价要另看同店同日报价及权益。", ref)
        pool.offer("trend", 23, "这次表现能延续吗？",
                   f"以 {last.week} 为观察点，下一周继续对照相同渠道的销量和成交均价，再判断变化是否延续。", ref)
    pool.offer("identity", 24, "这次对照的是哪些型号？" if data.other else "这次分析的是哪个型号？",
               scope, *identities)
    pool.offer("scope", 25, "这份对照能代表整个市场吗？" if data.other else "能据此判断这款的市场份额吗？",
               scope + "计算市场份额还需要同周、同渠道、同一细分范围的完整销量分母。", *identities)
    pool.offer("test", 26, "改卖点之前，怎样验证实际效果？",
               f"先核对 {data.own.identity.model} 的现有页面，在价格与权益相同的条件下测试两种表达，分别比较加购与成交。", scope_ref)
    return pool.choose()


def _result(w, snapshot, query, own, other=None, pair=None, selections=(), placements=()):
    single = isinstance(query, PerformanceRequest)
    role = "同门" if single else "竞品"
    differences = compare_series(own.retail, other.retail) if other else ()
    if pair:
        _comparison(w, pair)
    if single:
        _sales(w, own)
    if snapshot.weekly_edition:
        end = snapshot.weekly_edition.weeks[-1]
        for label, profile in (("我品", own), (role, other)):
            if profile and (not profile.retail.totals or profile.retail.totals[-1].week != end):
                w.gaps.append(f"{label}在所选渠道缺少 {end} 成交，不能判断该周变化。")
    _product(w, own, "own")
    if other:
        _product(w, other, "other")
        _difference(w, differences, role)
    alternatives = ()
    if single and snapshot.choices:
        alternatives = tuple(edge for (anchor, peer), edge in snapshot.choices.edges.items()
                             if anchor == own.identity.sku and peer in snapshot.catalog.grant.competitors)
        if alternatives:
            names = "、".join(snapshot.catalog.view(x.peer).model for x in alternatives[:3])
            w.add("外部竞争", f"授权范围有 {len(alternatives)} 款替代选择，包括 {names}。未按威胁排序。",
                  "/alternatives", "我品出发的选购关系", "conditional")
    if selections:
        chosen = sum(s.event.chosen is not None for s in selections)
        priced = sum(s.chosen_minus_other is not None and not s.conflict and bool(s.event.reason) for s in selections)
        w.add("明确取舍", f"具名对照 {len(selections)} 次，明确选择 {chosen} 次，价格与理由可核对 {priced} 次。",
              "/selections", "同次决策原话")
    a = f"{own.identity.brand or ''} {own.identity.model}".strip()
    title = f"{a} 最近表现如何？" if single else f"{a} 和 {other.identity.brand or ''} {other.identity.model} 差在哪里？"
    focus = ("先核查可比渠道的变化，再对照同门和产品动作。" if single else
             "对照双方卖点与配置，再比较同周同渠道的销量和成交均价。")
    facts = w.findings
    summary = facts[0].detail if facts else "当前可用资料不足，尚无法形成分析。"
    if pair and differences:
        last = differences[-1]
        if not snapshot.weekly_edition or last.week == snapshot.weekly_edition.weeks[-1]:
            latest = {f"/differences/{i}" for i, row in enumerate(differences) if row.week == last.week}
            summary = "".join(e.excerpt for e in w.evidence if e.field_path in latest) or summary
    data = ProductData(version=snapshot.version, scope=snapshot.scope, source="sample" if snapshot.sample else "published",
                       status=("partial" if w.gaps else "ok") if facts else "unavailable",
                       summary=summary, own=own, other=other,
                       weekly_edition=snapshot.weekly_edition,
                       differences=differences, comparison=pair, selections=selections, alternatives=alternatives,
                       windows=snapshot.observations.windows if snapshot.observations else {}, placements=placements)
    qa = _questions(w, data, query) if facts else []
    snapshot.check_current()
    context = "成交范围 · " + (query.channel or "各可用渠道")
    if snapshot.weekly_edition:
        weeks = snapshot.weekly_edition.weeks
        context += f" · 周成交 {weeks[0]} 至 {weeks[-1]}（图谱已去重）"
        if snapshot.choices:
            context += f" · 选购关系 {snapshot.scope.period}"
    # Keep overview continuation IDs compatible with the original T7 request.
    # The sibling identity is already in the report, as it was before view routing.
    original_query = ProductRequest(**query.model_dump(exclude={"view", "sibling"})) if single else query
    return ProductReport(**data.model_dump(), **w.finish(data, title, context, focus, qa, original_query))


def resolve_short_name(snapshots, query: PerformanceRequest):
    """Only expand an authorized refrigerator's brand + numeric model prefix."""
    code = getattr(query, "category_code", None)
    if code not in (None, "REFRIGERATOR") or "REFRIGERATOR" not in snapshots:
        return query
    selected = [s for k, s in snapshots.items() if not code or code == k]
    if any(s.catalog.matching(query.selector(query.own)) for s in selected):
        return query
    name = re.sub(r"\s+", "", normalized(query.own))
    catalog = snapshots["REFRIGERATOR"].catalog
    options = [catalog.products[s] for s in sorted(catalog.grant.own)]
    hits = []
    for product in options:
        brand = normalized(product.brand or "").strip()
        if not brand or not name.startswith(brand):
            continue
        suffix = name[len(brand):].removesuffix("冰箱")
        model = normalized(product.model)
        number = re.fullmatch(r"([1-9]\d{1,3})(?:l|升)?", suffix)
        if suffix == model or (number and re.match(rf"^[a-z]+-{number[1]}(?!\d)", model)):
            hits.append(product)
    if not hits:
        return query
    if len(hits) > 1:
        choices = "、".join(f"{p.model}（{p.sku}）" for p in hits[:8])
        raise RoutingError(f"简称对应多款授权冰箱，请确认完整型号或 SKU 后再查询。候选有 {choices}")
    target = hits[0]
    update = {"own": target.model if query.lookup == "model" else target.sku}
    if hasattr(query, "category_code"):
        update["category_code"] = "REFRIGERATOR"
    return query.model_copy(update=update)


def performance(snapshot: Snapshot, query: PerformanceRequest):
    if query.version and query.version != snapshot.version:
        raise RoutingError("请使用原结果顶层 version，不能用周表版本或 analysis_id 代替。版本切换后重新查询。")
    query = resolve_short_name({snapshot.scope.category_code: snapshot}, query)
    if query.view == "price_adjustment":
        peer = query.selector(query.competitor, "competitor") if query.competitor else None
        sibling = query.selector(query.sibling) if query.sibling else None
        plan = read_price_adjustment(snapshot, query.selector(query.own), channel=query.channel,
                                     step_pct=query.price_step_pct or Decimal(5), competitor=peer,
                                     sibling=sibling, version=query.version)
        return price_report(plan, query)
    if query.view == "business_performance":
        require(query.sibling is None, "单品量价视图只接受一款型号")
        return business_report(snapshot, query.selector(query.own), query, channel=query.channel, version=query.version)
    if query.view == "diagnosis":
        sibling = query.selector(query.sibling) if query.sibling else None
        data = read_diagnosis(snapshot, query.selector(query.own), sibling, channel=query.channel, version=query.version)
        report = diagnosis_report(data, query.model_copy(update={"compact": False}))
        return concise(report) if query.compact else report
    sibling = (query.selector(query.sibling),) if query.sibling else ()
    result = read_t7(snapshot, query.selector(query.own), portfolio=sibling, version=query.version)
    require(len(result.products) == 1 + len(sibling), "请指定不同的同门型号")
    own = next(iter(result.products.values()))
    side, _ = product_side(own)
    return _result(Writer(), snapshot, query, *(_profile(snapshot, k, query.channel) for k in result.products),
                   placements=side.questions)


def compare(snapshot: Snapshot, query: PairRequest):
    pair = compare_products(snapshot, query.selector(query.own), query.selector(query.competitor, "competitor"),
                            version=query.version)
    if query.view == "competitive_comparison":
        return competitive_report(read_competitive_comparison(snapshot, pair, channel=query.channel), query)
    if query.view == "iteration_plan":
        benchmark, = read_product_benchmarks(snapshot, [query.selector(query.own)], channel=query.channel,
                                             version=pair.version, conditions=query.conditions).values()
        comparison = read_competitive_comparison(snapshot, pair, channel=query.channel)
        return iteration_report(build_iteration_plan(benchmark, comparison), query)
    own, other = pair.left.identity.sku, pair.right.identity.sku
    selections = snapshot.observations.choices(own, other) if snapshot.observations else ()
    baseline = PairInput.model_validate(query.model_dump(exclude={"view"}))
    return _result(Writer(), snapshot, baseline, _profile(snapshot, own, query.channel),
                   _profile(snapshot, other, query.channel), pair, selections)
