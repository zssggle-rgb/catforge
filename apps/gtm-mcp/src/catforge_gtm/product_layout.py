"""PR-04: observed own-product layout and coverage against same-scope market solutions."""

import argparse
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Literal

from .catalog import Material, ProductScope, Record, Text, known, normalized, require
from .categories import RoutingError
from .consumer_map import ConsumerMap, read_consumer_map
from .market_size import MarketStudy, SizingFilter, channel_sizes
from .market_size import read_market_study
from .product_value import ProductValueMap, read_product_value_map
from .release import Snapshot, load_release
from .retail import price_band


class LayoutCombination(Record):
    value: Text
    need: Text
    question_nodes: tuple[Text, ...]


class LayoutMember(Record):
    sku: Text
    model: Text
    role: Literal["own", "competitor"]
    market: str | None
    band: str | None
    price_evidence: str | None
    series: str | None
    series_sources: tuple[Material, ...]
    values: tuple[Text, ...]
    needs: tuple[Text, ...]
    pairs: tuple[LayoutCombination, ...]


class CoverageCell(Record):
    market: Text
    band: Text
    value: Text
    need: Text
    own: tuple[Text, ...]
    market_reference: tuple[Text, ...]
    own_scope: tuple[Text, ...]
    unresolved: tuple[Text, ...]
    status: Literal["covered", "no_own_in_observed_band", "observed_gap", "data_unknown"]
    observed_units: Decimal | None
    observed_revenue: Decimal | None
    observed_cells: int
    expected_cells: int


class PositionOverlap(Record):
    market: Text
    band: Text
    combinations: tuple[tuple[Text, Text], ...]
    own_skus: tuple[Text, ...]
    confirmed_series: tuple[Text, ...]
    union_count: int
    basis: Literal["same_observed_combinations", "partial_overlap"]


class ProductLayout(Record):
    question_id: Literal["PR-04"] = "PR-04"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    channel: Text
    week: Text
    weekly_version: Text
    price_period: Text | None
    band_basis: Text | None
    source_methods: dict[Text, Text]
    members: dict[Text, LayoutMember]
    values: dict[Text, Text]
    needs: dict[Text, Text]
    coverage: tuple[CoverageCell, ...]
    overlaps: tuple[PositionOverlap, ...]
    unknown_market: tuple[Text, ...]
    unknown_band: tuple[Text, ...]
    unknown_value: tuple[Text, ...]
    unknown_need: tuple[Text, ...]
    unlinked: tuple[Text, ...]

    def text(self):
        lines = [f"{self.scope.category_code} · 产品布局与价值覆盖", "",
                 f"{self.channel} {self.week} 有 {len(self.members)} 款授权机型，"
                         f"其中 {len(self.unknown_band)} 款价位待核。"
                 f"{len(self.unknown_value)} 款价值待核，{len(self.unknown_need)} 款需求待核，"
                 f"{len(self.unlinked)} 款两者有资料但缺乏同题连接。", ""]
        labels = {"covered": "本品有同题覆盖", "no_own_in_observed_band": "本期本品无同档记录",
                  "observed_gap": "当前未查到本品同题覆盖", "data_unknown": "本品证据待核"}
        for item in self.coverage:
            lines.append(f"- {item.market} · {item.band} · {self.values[item.value]} × {self.needs[item.need]}，"
                         f"{labels[item.status]}。本品 {len(item.own)} 款，"
                         f"同档参考 {len(item.market_reference)} 款。")
        exact = sum(o.basis == "same_observed_combinations" for o in self.overlaps)
        lines += ["", f"本品有 {len(self.overlaps)} 对同档组合交集，其中 {exact} 对已证组合完全相同。"
                  "仍需核对系列、技术条件和完整规格。"]
        for item in self.overlaps:
            models = "、".join(self.members[sku].model for sku in item.own_skus)
            lines.append(f"- {models} · {item.market} · {item.band} · "
                         f"共同组合 {len(item.combinations)}/{item.union_count}")
        return "\n".join(lines)


def _series(snapshot, sku):
    rows = tuple(m for m in snapshot.catalog.materials.get(sku, ())
                 if m.kind == "parameter" and m.label == "product_series" and known(m.value) is not None)
    labels = {normalized(m.value.strip()) for m in rows if isinstance(m.value, str)}
    confirmed = snapshot.knowledge.parameters.get("product_series", {}).get("status") == "已确认"
    name = (min(m.value.strip() for m in rows) if confirmed and len(labels) == 1
            and all(isinstance(m.value, str) for m in rows) else None)
    return name, rows


def _overlaps(members, own_scope):
    for (market, band), skus in sorted(own_scope.items()):
        keys = {sku: {(p.value, p.need) for p in members[sku].pairs} for sku in skus}
        for left, right in combinations(skus, 2):
            common = keys[left] & keys[right]
            if not common:
                continue
            union = keys[left] | keys[right]
            series = {members[s].series for s in (left, right) if members[s].series}
            yield PositionOverlap(market=market, band=band, combinations=sorted(common), own_skus=(left, right),
                                  confirmed_series=sorted(series), union_count=len(union),
                                  basis="same_observed_combinations" if common == union else "partial_overlap")


def project_product_layout(snapshot: Snapshot, study: MarketStudy, product: ProductValueMap,
                           consumer: ConsumerMap, channel: str) -> ProductLayout:
    version = snapshot.version
    scope = snapshot.scope.model_dump(include=set(ProductScope.model_fields))
    require(study.windows.current and len(study.windows.current) == 1, "产品布局按单一业务周价带计算")
    require(study.market_map.version == product.version == consumer.version == version and
            all(data.scope.model_dump(include=set(ProductScope.model_fields)) == scope
                for data in (product, consumer, study.market_map)) and study.windows == product.windows == consumer.windows
            and study.weekly_edition == product.weekly_edition == consumer.weekly_edition, "价值图、需求图和成交周表版本不一致")
    if channel not in study.channels or channel not in study.market_map.channels:
        raise RoutingError("请指定具备已发布价带分界的成交渠道。")
    market = {m.sku: m for m in study.market_map.members}
    require(market.keys() == consumer.members.keys() == {m.market.sku for m in product.members},
            "需求图、价值图和市场成员不一致")
    week, = study.windows.current
    records = {r.sku: r for r in study.observations if (r.week, r.channel) == (week, channel)}
    segments = {s.name: s for s in study.market_map.markets}
    needs, by_question = defaultdict(set), defaultdict(set)
    for group in consumer.groups:
        for link in group.links:
            needs[link.sku].add(group.key)
            by_question[link.sku, link.node].add(group.key)
    cells, own_scope, unknown_price = defaultdict(list), defaultdict(list), defaultdict(set)
    members = {}
    for m in product.members:
        sku, market_name = m.market.sku, m.market.market
        require(m.market.node == consumer.members[sku].product.node == market[sku].node, "同款节点归属不同")
        segment = segments.get(market_name)
        row = records.get(sku)
        band = price_band(row, segment.cuts_cny, segment.labels) if row and segment and segment.cuts_cny else None
        pairs = defaultdict(set)
        for value, proofs in m.values.items():
            for proof in proofs:
                for solution in proof.solutions:
                    for node in solution.question_nodes:
                        for need in by_question[sku, node]:
                            pairs[value, need].add(node)
        series, series_sources = _series(snapshot, sku)
        members[sku] = LayoutMember(
            sku=sku, model=m.market.model, market=market_name, band=band, role=m.role,
            price_evidence=row.evidence_id if row else None, series=series, series_sources=series_sources,
            values=sorted(m.values), needs=sorted(needs[sku]),
            pairs=[LayoutCombination(value=v, need=n, question_nodes=sorted(nodes))
                   for (v, n), nodes in sorted(pairs.items())])
        if band:
            for pair in pairs:
                cells[market_name, band, pair].append(sku)
            if m.role == "own":
                own_scope[market_name, band].append(sku)
        elif m.role == "own":
            unknown_price[market_name].add(sku)
    coverage = []
    for (market_name, band, (value, need)), matched in sorted(cells.items()):
        cohort = own_scope[market_name, band]
        own = [sku for sku in matched if members[sku].role == "own"]
        other = [sku for sku in matched if members[sku].role != "own"]
        unresolved = {sku for sku in cohort if not members[sku].pairs} | unknown_price[market_name] | unknown_price[None]
        status = ("covered" if own else "data_unknown" if unresolved else
                  "no_own_in_observed_band" if not cohort else "observed_gap")
        size = next(s for s in channel_sizes(study, tuple(market[sku] for sku in matched)) if s.channel == channel).current
        coverage.append(CoverageCell(
            market=market_name, band=band, value=value, need=need, own=own, market_reference=other,
            own_scope=cohort, unresolved=sorted(unresolved), status=status,
            observed_units=size.units, observed_revenue=size.revenue,
            observed_cells=size.observed_cells, expected_cells=size.expected_cells))
    snapshot.check_current()
    return ProductLayout(
        version=version, scope=scope, channel=channel, week=week, weekly_version=study.weekly_edition.version,
        price_period=study.market_map.price_period, band_basis=study.market_map.band_basis,
        source_methods={"PR-03": product.method_version, "CI-03": consumer.method_version, "MR-04": study.method_version},
        members=members, values={v.definition.code: v.definition.title for v in product.values},
        needs={g.key: g.label for g in consumer.groups}, coverage=coverage, overlaps=tuple(_overlaps(members, own_scope)),
        unknown_market=[s for s, m in members.items() if not m.market],
        unknown_band=[s for s, m in members.items() if not m.band], unknown_value=[s for s, m in members.items() if not m.values],
        unknown_need=[s for s, m in members.items() if not m.needs],
        unlinked=[s for s, m in members.items() if m.values and m.needs and not m.pairs])


def read_product_layout(snapshot: Snapshot, channel: str, *, week: str | None = None,
                        version: str | None = None) -> ProductLayout:
    selection = SizingFilter(week=week)
    study = read_market_study(snapshot, selection, version=version)
    product = read_product_value_map(snapshot, selection, version=version)
    consumer = read_consumer_map(snapshot, selection, version=version)
    return project_product_layout(snapshot, study, product, consumer, channel)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--week")
    parser.add_argument("--version")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    result = read_product_layout(load_release(args.release), args.channel, week=args.week, version=args.version)
    print(result.text() if args.report else result.model_dump_json())


if __name__ == "__main__":
    main()
