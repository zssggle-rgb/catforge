"""Read-only T7 and T8 workflows. Computations share T2 knowledge and T5 time series."""

from collections import defaultdict
from typing import Literal

from pydantic import Field

from .brief import Options, Presentation, Writer
from .catalog import Material, Product, ProductScope, Record, Selector, Text, require
from .choices import Alternative
from .comparison import Placement, ProductComparison, compare_read, product_side
from .conditions import Scenario
from .knowledge import read_t7, read_t8
from .layer_one import LayerOne, build_layer, offer_sample, present
from .manager_summary import SummaryItem, offer_details, summary_items
from .product_evidence import position
from .observations import CopyRevision, Feedback, PriceChoice, Window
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
    sibling: Text | None = Field(default=None, max_length=256, description="可选的同门我品，使用相同查找方式")


class PairRequest(ProductRequest):
    competitor: Text = Field(max_length=256, description="授权竞品编码或完整型号")
    scenarios: tuple[Scenario, ...] = Field(default=(), max_length=10)


class Profile(Record):
    identity: Product
    highlights: tuple[Material, ...]
    markets: tuple[Membership, ...]
    retail: Series
    revisions: tuple[CopyRevision, ...]
    feedback: tuple[Feedback, ...]


class ProductData(Record):
    layer1: LayerOne | None = None
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None = None
    source: Literal["published", "sample"]
    status: Literal["partial", "unavailable"]
    summary: Text
    summary_items: tuple[SummaryItem, ...] = Field(default=(), max_length=4)
    own: Profile
    other: Profile | None = None
    comparison: ProductComparison | None = None
    differences: tuple[Difference, ...] = ()
    selections: tuple[PriceChoice, ...] = ()
    windows: dict[str, Window] = {}
    alternatives: tuple[Alternative, ...] = ()
    placements: tuple[Placement, ...] = ()


class ProductReport(ProductData, Presentation):
    pass


def _profile(snapshot, sku, channel):
    catalog, extra = snapshot.catalog, snapshot.observations
    profile = snapshot.knowledge.profiles.get(sku)
    material = [m for m in catalog.materials.get(sku, ()) if m.kind in ("selling_point", "positioning")
                and (m.label or m.value)]
    material.sort(key=lambda m: (m.display_rank or 10000, m.slot or 10000, m.evidence_id))
    return Profile(
        identity=catalog.view(sku).model_copy(update={"facts": ()}), highlights=material[:5],
        markets=profile.memberships if profile else (), retail=series(snapshot, sku, channel),
        revisions=sorted((r for r in extra.revisions if r.sku == sku), key=lambda r: r.period) if extra else (),
        feedback=extra.feedback(sku) if extra else ())


def _quantity(q):
    return f"{q:,.0f}" if q == q.to_integral() else f"{q:,}"


def _sales(w, own):
    points = own.retail.totals
    if not points:
        w.gaps.append("所选范围没有本款周成交记录，销量未知。")
        return None
    last = points[-1]
    detail = "、".join(f"{r.week} {_quantity(r.units)} 台" if r.units is not None else f"{r.week} 总量待核"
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
        note = f"{channel} {_quantity(row.units)} 台"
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
    return f"{'增加' if delta > 0 else '减少'} {_quantity(abs(delta))} 台"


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
        w.add(model + " 的市场", markets + "。仅说明图谱归属。授权样本占比不能代表全市场。", f"/{side}/markets", "图谱归属")
    revisions = defaultdict(list)
    for revision in profile.revisions:
        revisions[revision.source].append(revision)
    for records in revisions.values():
        if len(records) >= 2:
            old, new = records[-2:]
            text = f"{old.period} 的前三项为{'、'.join(old.titles[:3])}。{new.period} 为{'、'.join(new.titles[:3])}。"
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
            detail += f"我品比{role}{'多' if delta > 0 else '少'}卖 {_quantity(abs(delta))} 台" if delta else "两款销量相同"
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
    names = {"both": "两款都通过", "left_only": "仅我品通过", "right_only": "仅竞品通过",
             "neither": "两款均未通过", "unknown": "条件不足，不能确定入选范围"}
    for i, scenario in enumerate(pair.scenarios):
        limits = []
        for check in scenario.left.checks:
            cond = check.condition
            if cond.metric == "offer_price":
                limits.append(f"{cond.day} {cond.platform}指定链接预算 {cond.maximum:,} 元")
            elif cond.metric in ("body_width", "body_depth"):
                label = "宽度" if cond.metric == "body_width" else "深度"
                limits.append(f"机身{label}上限 {cond.maximum} {cond.unit}")
            else:
                limits.append("开门 90° 能取出抽屉")
        detail = "、".join(limits) + f"，{names[scenario.eligible]}。"
        for side, screen in (("我品", scenario.left), ("竞品", scenario.right)):
            for check in screen.checks:
                if check.status == "fail" and check.excess is not None:
                    detail += f"{side}超出限制 {check.excess:,} {check.condition.unit}。"
                elif check.status == "unknown":
                    detail += f"{side}有条件待核。"
        w.add("入选条件", detail, f"/comparison/scenarios/{i}", "指定条件与原始观测", "conditional")
    if pair.rows:
        shared = sum(row.basis == "shared_axis" for row in pair.rows)
        detail = f"双方购买问题对齐后共 {len(pair.rows)} 行，{shared} 行有共同关注点。相同关注点仍需核对各自的原话。"
        w.add("购买问题", detail, "/comparison/rows", "产品图谱", "conditional")


def _pair_questions(pool, w, data):
    pair = data.comparison
    for i, scenario in enumerate(pair.scenarios):
        checks = []
        for side, result in (("我品", scenario.left), ("竞品", scenario.right)):
            for check in result.checks:
                metric = {"body_width": "机身宽度", "body_depth": "机身深度",
                          "drawer_removal_90": "开门 90° 取抽屉", "offer_price": "指定报价"}[check.condition.metric]
                if check.status == "unknown":
                    checks.append(f"{side}的{metric}资料{'冲突' if check.reason == 'conflicting' else '缺失'}")
                if check.status == "fail":
                    checks.append(f"{side}的{metric}未通过")
        extra = "。".join(checks) or "两款均满足本次列出的要求，仍须核对未列入的使用条件"
        ref = w.cite(extra, f"/comparison/scenarios/{i}", "逐条筛选依据")
        pool.offer("fit", 0 if checks else 9, f"「{scenario.name}」还要核对哪条要求？",
                   extra + "。缺资料时不能把待核当作不符合。", ref, anchors=("条件", "限制"))
    for i, axis in enumerate(data.layer1.products.axes):
        # Keep both claims on their original paths. Never infer comparable measurements from units alone.
        if axis.own.role.startswith("核心") and axis.other.role.startswith("核心"):
            claims = [next((p.claim for p in topic.paths if p.claim and p.sources), None)
                      for topic in (axis.own, axis.other)]
            if all(claims) and claims[0] != claims[1]:
                detail = (f"我品资料写“{claims[0]}”，竞品资料写“{claims[1]}”。"
                          "两侧都回应了同一选购问题，还要核对测量对象和适用条件，不能直接判定效果或适配性相同。")
                pool.offer("claims", 1, f"两款都讲“{axis.own.factor}”，能直接比较吗？",
                           detail, w.cite(detail, f"/layer1/products/axes/{i}", "同题厂家依据"),
                           anchors=(axis.own.factor,))

        a, b = axis.own, axis.other
        if position(a) == position(b) and a.role == b.role:
            continue
        detail = (f"我品的{a.role}“{a.factor}”见{position(a)}。"
                  f"竞品的{b.role}“{b.factor}”见{position(b)}。")
        pool.offer("placement", 5, f"两款对“{a.factor}”的展示位置有何不同？",
                   detail + "仅对照各自资料期，不能据此判断配置或实际效果相同。",
                   w.cite(detail, f"/layer1/products/axes/{i}", "同一关注点的直接依据"),
                   anchors=("购买问题", a.factor))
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
        by_source = defaultdict(list)
        for revision in profile.revisions:
            by_source[revision.source].append(revision)
        for revisions in by_source.values():
            if len(revisions) < 2:
                continue
            old, new = revisions[-2:]
            if old.period == new.period or old.titles == new.titles:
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
                  if col.display_rank > 1 else "先核实顾客是否明确因这项利益下单，不能用展示顺序代替购买理由。")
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
                       "我品" + first.excerpt + "对照款" + other[0].excerpt + "先核对资料期与实际页面，不能据此推断顾客偏好。",
                       first.evidence_id, other[0].evidence_id, anchors=("卖点", "主张"))
        else:
            headline = data.own.highlights[0]
            topic = str(headline.label or headline.value)[:20]
            pool.offer("placement", 6, f"「{topic}」值得继续主推吗？",
                       first.excerpt + "先核对当前页面和顾客明确提及的购买理由，再决定是否调整展示顺序。",
                       first.evidence_id, anchors=(topic, "卖点"))
    if data.alternatives:
        ref = next(e for e in w.evidence if e.field_path == "/alternatives")
        pool.offer("alternatives", 9, "顾客还可能把哪些型号放在一起看？",
                   ref.excerpt + "这些是本款出发的备选，不能推断实际转单。", ref.evidence_id, anchors=("备选", "竞品"))
    if data.own.markets:
        ref = next(e for e in w.evidence if e.field_path == "/own/markets")
        pool.offer("market", 11, "判断市场表现，应该和哪类产品比？",
                   ref.excerpt + "需限定相同渠道、期间和细分成员，再比较成交份额。", ref.evidence_id)


def _questions(w, data, query):
    pool = Suggestions(query.displayed_summary or data.summary)
    offer_details(pool, data)
    end = data.weekly_edition.weeks[-1] if data.weekly_edition else None
    if not data.comparison:
        single_sales(pool, w, data.own.retail, end)
    else:
        _pair_questions(pool, w, data)
    if data.other:
        paired_sales(pool, w, data.own.retail, data.other.retail, data.differences, end, not data.comparison)
    _product_questions(pool, w, data)
    offer_sample(pool, w, data.layer1)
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
    if data.comparison and not data.comparison.scenarios:
        pool.offer("limits", 18, "哪些条件可能让两款无法互相替代？",
                   "本次未指定硬条件。先核对机身宽深、使用要求和同日预算，再判断能否替代。",
                   w.cite("本次未指定筛选条件。", "/comparison", "比较范围"))
    pool.offer("purchase", 24, "怎么判断顾客看重的购买理由？",
               scope + "核对同款原评中明确说明购买原因的原句，把购买理由和用后体验分开，另列反例。", *identities)
    pool.offer("scope", 25, "这份对照能代表整个市场吗？" if data.other else "能据此判断这款的市场份额吗？",
               scope + "计算市场份额还需要同周、同渠道、同一细分范围的完整销量分母。", *identities)
    pool.offer("test", 26, "改卖点之前，怎样验证实际效果？",
               f"先核对 {data.own.identity.model} 的现有页面，在价格与权益相同的条件下测试两种表达，分别比较加购与成交。", scope_ref)
    return pool.choose()


def _result(w, snapshot, query, own, other=None, pair=None, selections=(), placements=(), *, products):
    single = isinstance(query, PerformanceRequest)
    role = "同门" if single else "竞品"
    differences = compare_series(own.retail, other.retail) if other else ()
    if pair:
        _comparison(w, pair)
    if single:
        _sales(w, own)
    layer = build_layer(w, snapshot, query, products, own.retail, other.retail if pair else None, pair)
    headline = present(w, layer)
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
    if not single and not pair.scenarios:
        w.gaps.append("未指定安装或预算限制，本次不判断能否入选。")
    if any(not any(item.topic_known for item in p.feedback) or any(item.unknown for item in p.feedback)
           for p in (own, other) if p):
        w.gaps.append("用户原声覆盖不足，不能从厂家资料推断顾客偏好。")
    if single and len({r.source for r in own.revisions}) == len(own.revisions):
        w.gaps.append("缺少两期可比的厂家资料，尚不能判断卖点变化。")
    if "battlefield" not in snapshot.knowledge.versions:
        w.gaps.append("未绑定选购问题图，市场归属和共同购买问题待核。")
    if selections:
        chosen = sum(s.event.chosen is not None for s in selections)
        priced = sum(s.chosen_minus_other is not None and not s.conflict and bool(s.event.reason) for s in selections)
        w.add("明确取舍", f"具名对照 {len(selections)} 次，明确选择 {chosen} 次，价格与理由可核对 {priced} 次。",
              "/selections", "同次决策原话")
    a = f"{own.identity.brand or ''} {own.identity.model}".strip()
    title = f"{a} 最近表现如何？" if single else f"{a} 和 {other.identity.brand or ''} {other.identity.model} 差在哪里？"
    focus = ("先核查可比渠道的变化，再对照同门和产品动作。" if single else
             "先核对顾客的硬性条件，再对照双方卖点和实际成交。")
    facts = w.findings
    summary = facts[0].detail if facts else "当前可用资料不足，尚无法形成分析。"
    if pair and not pair.scenarios and differences:
        last = differences[-1]
        if not snapshot.weekly_edition or last.week == snapshot.weekly_edition.weeks[-1]:
            latest = {f"/differences/{i}" for i, row in enumerate(differences) if row.week == last.week}
            summary = "".join(e.excerpt for e in w.evidence if e.field_path in latest) or summary
    if pair and not pair.scenarios and layer.aggregate and layer.aggregate.units:
        summary = "".join(f.detail for f in facts if f.label in ("同渠道合计", "均价分解"))
        if not layer.products.axes:
            summary += "".join(f.detail for f in facts if f.label=="竞品对照" and layer.weeks[-1] in f.detail)
    items = summary_items(w, layer, own.retail)
    if items:
        summary = "\n".join(item.detail for item in items)
    elif headline and headline != summary:
        summary = headline + summary
    data = ProductData(layer1=layer, version=snapshot.version, scope=snapshot.scope,
                       summary_items=items,
                       source="sample" if snapshot.sample else "published",
                       status="partial" if facts else "unavailable", summary=summary, own=own, other=other,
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
    return ProductReport(**data.model_dump(), **w.finish(data, title, context, focus, qa, query))


def performance(snapshot: Snapshot, query: PerformanceRequest):
    sibling = (query.selector(query.sibling),) if query.sibling else ()
    result = read_t7(snapshot, query.selector(query.own), portfolio=sibling, version=query.version)
    require(len(result.products) == 1 + len(sibling), "请指定不同的同门型号")
    own = next(iter(result.products.values()))
    side, _ = product_side(own)
    return _result(Writer(), snapshot, query, *(_profile(snapshot, k, query.channel) for k in result.products),
                   placements=side.questions, products=(own,))


def compare(snapshot: Snapshot, query: PairRequest):
    result = read_t8(snapshot, query.selector(query.own), query.selector(query.competitor, "competitor"),
                     version=query.version)
    pair = compare_read(snapshot, result, "competitor", query.scenarios)
    own, other = pair.left.identity.sku, pair.right.identity.sku
    selections = snapshot.observations.choices(own, other) if snapshot.observations else ()
    return _result(Writer(), snapshot, query, _profile(snapshot, own, query.channel),
                   _profile(snapshot, other, query.channel), pair, selections,
                   products=tuple(result.products.values()))
