"""Read-only T7 and T8 workflows. Computations share T2 knowledge and T5 time series."""

from collections import defaultdict
from typing import Literal

from pydantic import Field

from .brief import Options, Presentation, Writer, answer
from .catalog import Material, Product, ProductScope, Record, Selector, Text, require
from .choices import Alternative
from .comparison import ProductComparison, compare_products
from .conditions import Scenario
from .knowledge import read_t7
from .observations import CopyRevision, Feedback, PriceChoice, Window
from .release import Snapshot
from .retail import Difference, Series, WeeklyEdition, compare_series, monday, series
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
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None = None
    source: Literal["published", "sample"]
    status: Literal["partial", "unavailable"]
    summary: Text
    own: Profile
    other: Profile | None = None
    comparison: ProductComparison | None = None
    differences: tuple[Difference, ...] = ()
    selections: tuple[PriceChoice, ...] = ()
    windows: dict[str, Window] = {}
    alternatives: tuple[Alternative, ...] = ()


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
        for row in pair.rows:
            if row.basis != "shared_axis":
                continue
            left = next(q for q in pair.left.questions if q.question.number == row.left)
            right = next(q for q in pair.right.questions if q.question.number == row.right)
            ltext = f"第 {left.ranks[0]} 项" if left.ranks else "前五项未见直接回应"
            rtext = f"第 {right.ranks[0]} 项" if right.ranks else "前五项未见直接回应"
            if ltext != rtext:
                w.add("同一关注点的表达差异", f"我品关注“{left.question.text}”，{ltext}。"
                      f"竞品关注“{right.question.text}”，{rtext}。", "/comparison", "购买问题与商详位置", "conditional")
                break


def _questions(facts, single, focus):
    if not facts:
        return []
    head = facts[0]
    by_label = {f.label: f for f in reversed(facts)}
    main = by_label.get("渠道分布" if single else "入选条件", head)
    question = "销量变化集中在哪个渠道？" if "比前周" in main.detail and single else "哪些数据值得先看？"
    first = answer(question if single else "两款能进入同一份备选清单吗？",
                   (main.detail + (" 要区分渠道变化和本款独有变化。" if single else
                                    " 还要核对安装余量、实际预算和同日权益。"))[:1100], *main.evidence_refs)
    material = [f for f in facts if f.label.endswith(("的表达", "的主张", "的卖点变化"))]
    if "同一关注点的表达差异" in by_label:
        material = [by_label["同一关注点的表达差异"]]
    if material:
        body = " ".join(f.detail for f in material[:2])
        second = answer("顾客从商品介绍里能看到什么区别？" if len(material) > 1 or not single else "商品介绍先讲了什么？",
                        body[:940] + " 卖点顺序不能直接代表顾客偏好，可对照原评中明确的选购理由。",
                        *(f.evidence_refs[0] for f in material[:2]))
    else:
        second = answer("还缺哪些产品依据？", "补充双方同一时期、相同栏目的厂家资料，再比较购买理由和展示顺序。",
                        *head.evidence_refs)
    rows = [f for f in facts if f.label == ("同门对照" if single else "竞品对照")]
    if rows:
        body = " ".join(f.detail for f in rows[:2])
        third = answer("同门也有类似表现吗？" if single else "销量差能说明谁抢走了订单吗？",
                       body[:940] + (" 同期差距还要对照两款各自的变化。" if single else
                                     " 这些是渠道观察。还要有同一次选购中明确比较两款并作取舍的记录。"),
                       *(f.evidence_refs[0] for f in rows[:2]))
    else:
        third = answer("下一步怎样验证判断？", focus + " 核查多期同渠道成交和顾客取舍记录。", *head.evidence_refs)
    return [first, second, third]


def _result(w, snapshot, query, own, other=None, pair=None, selections=()):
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
    data = ProductData(version=snapshot.version, scope=snapshot.scope, source="sample" if snapshot.sample else "published",
                       status="partial" if facts else "unavailable", summary=summary, own=own, other=other,
                       weekly_edition=snapshot.weekly_edition,
                       differences=differences, comparison=pair, selections=selections, alternatives=alternatives,
                       windows=snapshot.observations.windows if snapshot.observations else {})
    qa = _questions(facts, single, focus)
    snapshot.check_current()
    context = "成交范围 · " + (query.channel or "各可用渠道")
    if snapshot.weekly_edition:
        weeks = snapshot.weekly_edition.weeks
        context += f" · 周成交 {weeks[0]} 至 {weeks[-1]}（图谱已去重）"
        if snapshot.choices:
            context += f" · 选购关系 {snapshot.scope.period}"
    return ProductReport(**data.model_dump(), **w.finish(data, title, context, focus, qa))


def performance(snapshot: Snapshot, query: PerformanceRequest):
    sibling = (query.selector(query.sibling),) if query.sibling else ()
    result = read_t7(snapshot, query.selector(query.own), portfolio=sibling, version=query.version)
    require(len(result.products) == 1 + len(sibling), "请指定不同的同门型号")
    return _result(Writer(), snapshot, query, *(_profile(snapshot, k, query.channel) for k in result.products))


def compare(snapshot: Snapshot, query: PairRequest):
    pair = compare_products(snapshot, query.selector(query.own), query.selector(query.competitor, "competitor"),
                            version=query.version, scenarios=query.scenarios)
    own, other = pair.left.identity.sku, pair.right.identity.sku
    selections = snapshot.observations.choices(own, other) if snapshot.observations else ()
    return _result(Writer(), snapshot, query, _profile(snapshot, own, query.channel),
                   _profile(snapshot, other, query.channel), pair, selections)
