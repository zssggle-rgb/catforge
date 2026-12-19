"""Paged ProductLayout in the shared consumer and product evidence endpoint."""

from collections import Counter
from typing import Literal

from .brief import Presentation, Writer, answer
from .catalog import Record, Text
from .categories import RoutingError
from .product_layout import ProductLayout

LayoutSection = Literal["coverage", "members", "overlaps"]
STATUS = {"covered": "本品有同题覆盖", "data_unknown": "本品证据待核",
          "observed_gap": "当前未查到本品同题覆盖", "no_own_in_observed_band": "本期本品无同档记录"}


class LayoutPage(ProductLayout):
    section: LayoutSection
    authorized: int
    totals: dict[LayoutSection, int]
    status_counts: dict[Text, int]
    offset: int
    next_offset: int | None


class LayoutData(Record):
    version: Text
    summary: Text
    product_layout: LayoutPage

    @property
    def scope(self):
        return self.product_layout.scope


class LayoutReport(LayoutData, Presentation):
    pass


def describe_layout(layout: ProductLayout, query) -> LayoutReport:
    parts = {"coverage": layout.coverage, "members": tuple(layout.members), "overlaps": layout.overlaps}
    selected = parts[query.section]
    if query.offset and query.offset >= len(selected):
        raise RoutingError("布局页超出当前范围。")
    stop = query.offset + query.limit
    rows = selected[query.offset:stop]
    page = LayoutPage(
        **layout.model_dump(exclude={"coverage", "members", "overlaps"}),
        coverage=rows if query.section == "coverage" else (),
        members={sku: layout.members[sku] for sku in rows} if query.section == "members" else {},
        overlaps=rows if query.section == "overlaps" else (),
        section=query.section, authorized=len(layout.members), totals={key: len(value) for key, value in parts.items()},
        status_counts=dict(Counter(cell.status for cell in layout.coverage)),
        offset=query.offset, next_offset=stop if stop < len(selected) else None)
    summary = (f"{layout.channel} {layout.week} 的授权范围含 {page.authorized} 款，"
               f"{page.totals['coverage']} 个有同题证据的布局组合。")
    w = Writer()
    for key in STATUS:
        if key in page.status_counts:
            w.add(STATUS[key], f"{page.status_counts[key]} 个组合。", f"/product_layout/status_counts/{key}",
                  "同渠道同档的本品及参考成员", "coverage")
    for i, row in enumerate(page.coverage[:3]):
        name = f"{layout.values[row.value]} · {layout.needs[row.need]}"
        w.add(name, f"{row.market} · {row.band}。{STATUS[row.status]}。本品 {len(row.own)} 款，"
              f"参考 {len(row.market_reference)} 款。", f"/product_layout/coverage/{i}",
              "同款同题与 MR-04 分档", "conditional")
    notes = (f"价带待核 {len(layout.unknown_band)} 款，价值待核 {len(layout.unknown_value)} 款，"
             f"需求待核 {len(layout.unknown_need)} 款。同档本品组合有 {len(layout.overlaps)} 对交集。")
    w.gaps.append(notes)
    w.gaps.append("本期观察档位内的缺项仍需核对产品规格和市场完整覆盖。")
    ref = w.add("覆盖范围", summary, "/product_layout/authorized", "本品名单及授权品类范围")
    gap_ref = w.cite(notes, "/product_layout/unknown_band", "价带和同题证据覆盖")
    overlap = w.cite(f"同档本品组合共有 {len(layout.overlaps)} 对非空交集。", "/product_layout/totals/overlaps", "同档交并集")
    questions = (
        answer("如何核对本期覆盖范围？", summary + "切换到成员页即可逐款核对。", ref),
        answer("资料待核怎样进入布局表？", notes, gap_ref),
        answer("如何查看本品定位重叠？", "切换到重叠页看同档本品组合的证据交集和并集。", overlap),
    )
    data = LayoutData(version=layout.version, summary=summary, product_layout=page)
    meta = w.finish(data, "产品布局与价值覆盖", "按同周、同渠道、同题证据核对布局。", w.gaps[-1], questions, query)
    return LayoutReport(**data.model_dump(), **meta)
