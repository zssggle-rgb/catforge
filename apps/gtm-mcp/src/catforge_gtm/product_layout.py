"""PR-04: observed own-product layout and coverage against same-scope market solutions."""

import argparse
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Literal

from .catalog import Material, ProductScope, Record, Text, known, normalized, require
from .categories import RoutingError
from .consumer_map import ConsumerMap, _basis, project_consumer_map
from .market_size import MarketStudy, SizingFilter, price_basis_available
from .product_value import ProductValueMap, ValueRetailIndex, read_indexed_values
from .release import Snapshot, load_release
from .retail import price_band


class LayoutCombination(Record):
    value: Text
    need: Text
    question_nodes: tuple[Text, ...]


class LayoutProof(Record):
    sku: Text
    model: Text
    value: Text
    need: Text
    question_node: Text
    question: Text
    criterion: Text
    position: int
    standard: Text
    point_node: Text
    solution_id: Text
    solution: Text
    support: str | None
    prerequisites: tuple[Text, ...]
    evidence_scope: Text
    evidence_id: Text
    value_quote: Text
    quote: Text
    audiences: tuple[Text, ...]
    scenes: tuple[Text, ...]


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
        if len(self.unknown_band) == len(self.members):
            lines.append("没有可核的同档范围，不能据此判断缺位或定位重合。")
            return "\n".join(lines)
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


def _question_groups(consumer, strict):
    links, needs = defaultdict(set), defaultdict(set)
    for group in consumer.groups:
        require(group.key.startswith(group.basis + ":") and len(set(group.skus)) == len(group.skus)
                and set(group.skus) == {link.sku for link in group.links}, "需求分组成员不一致")
        for link in group.links:
            require(link.sku in consumer.members and group.key not in links[link.sku, link.node],
                    "需求链接重复或越界")
            links[link.sku, link.node].add(group.key)
            needs[link.sku].add(group.key)
    if strict:
        expected = {}
        for sku, profile in consumer.members.items():
            for need in profile.needs:
                basis, tags = _basis(need)
                if tags:
                    expected[sku, need.node] = {f"{basis}:{code}" for code in tags}
        require(expected == links and len({g.key for g in consumer.groups}) == len(consumer.groups),
                "同题分组链接缺失或错位")
    return links, needs


def _direct_proofs(member, profile, links):
    for _, proof in _response_proofs(member, profile, links):
        yield proof


def _response_proofs(member, profile, links):
    """Join at the direct response, not at the SKU or a neighbouring criterion."""
    sku = member.market.sku
    points = defaultdict(list)
    for value, sources in member.values.items():
        for source in sources:
            for point in source.solutions:
                for node in point.question_nodes:
                    points[node, point.point_node].append((value, source, point))
    for question in profile.needs:
        groups = links.get((sku, question.node), ())
        if not groups:
            continue
        for criterion in question.criteria:
            for index, response in enumerate(criterion.responses):
                if not response.point:
                    continue
                quotes = {(q.evidence_id, q.excerpt) for q in response.quotes}
                for value, source, point in points.get((question.node, response.point.node), ()):
                    evidence = source.source.evidence_id
                    if point.point_code != response.point.code or (evidence, point.quote) not in quotes:
                        continue
                    for key in sorted(groups):
                        if key.startswith("concern:") and not any(key == "concern:" + c.code for c in response.common):
                            continue
                        yield index, LayoutProof(
                            sku=sku, model=member.market.model, value=value, need=key, question_node=question.node,
                            question=question.question, criterion=criterion.node, position=criterion.position,
                            standard=criterion.standard, point_node=point.point_node, solution_id=point.solution_id,
                            solution=point.name, support=response.support, prerequisites=response.prerequisites,
                            evidence_scope=point.evidence_scope, evidence_id=evidence, value_quote=source.quote,
                            quote=point.quote,
                            audiences=sorted({t.name for a in question.audiences for t in a.tags
                                              if not criterion.local_audiences or a.local in criterion.local_audiences}),
                            scenes=sorted({t.name for scene in question.scenes for t in scene.tags}))


def project_product_layout(snapshot: Snapshot, study: MarketStudy, product: ProductValueMap,
                           consumer: ConsumerMap, channel: str, *, index: ValueRetailIndex | None = None,
                           proofs: dict | None = None) -> ProductLayout:
    version = snapshot.version
    scope = snapshot.scope.model_dump(include=set(ProductScope.model_fields))
    require(study.windows.current and len(study.windows.current) == 1, "产品布局按单一业务周价带计算")
    require(study.market_map.version == product.version == consumer.version == version and
            all(data.scope.model_dump(include=set(ProductScope.model_fields)) == scope
                for data in (product, consumer, study.market_map)) and study.windows == product.windows == consumer.windows
            and study.weekly_edition == product.weekly_edition == consumer.weekly_edition, "价值图、需求图和成交周表版本不一致")
    if channel not in study.channels:
        raise RoutingError("请指定周表已发布的一个成交渠道。")
    market = {m.sku: m for m in study.market_map.members}
    grant = snapshot.catalog.grant
    require(market.keys() == consumer.members.keys() == {m.market.sku for m in product.members}
            == grant.own | grant.competitors and len(product.members) == len(market) == study.market_map.authorized
            == len(study.market_map.members) and study.weekly_edition == snapshot.weekly_edition
            and product.band_basis == study.market_map.band_basis and product.price_period == study.market_map.price_period,
            "需求图、价值图和市场成员不一致")
    index = index or ValueRetailIndex(study)
    require(index.study is study, "成交索引与布局范围不一致")
    bands = price_basis_available(study, study.market_map.members, channel)
    week, = study.windows.current
    segments = {s.name: s for s in study.market_map.markets}
    by_question, needs = _question_groups(consumer, proofs is not None)
    cells, own_scope, unknown_price = defaultdict(list), defaultdict(list), defaultdict(set)
    members = {}
    for m in product.members:
        sku, market_name = m.market.sku, m.market.market
        profile = consumer.members[sku]
        require(m.market == market[sku] and m.market.node == profile.product.node and sku == profile.product.sku
                and profile.product.model == m.market.model and (m.role == "own") == (sku in grant.own)
                and profile.version == version and profile.scope.model_dump(include=set(ProductScope.model_fields)) == scope,
                "同款节点、角色或版本归属不同")
        segment = segments.get(market_name)
        row = next(iter(index.current.get((channel, sku), ())), None)
        band = (price_band(row, segment.cuts_cny, segment.labels)
                if bands and row and segment and segment.cuts_cny and segment.labels else None)
        pairs = defaultdict(set)
        for proof in _direct_proofs(m, profile, by_question):
            pairs[proof.value, proof.need].add(proof.question_node)
            if proofs is not None:
                proofs.setdefault((sku, proof.value, proof.need), []).append(proof)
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
        size = next(s for s in index.channels(matched) if s.channel == channel).current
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
    product, index = read_indexed_values(snapshot, selection, version=version)
    consumer = project_consumer_map(snapshot, index.study)
    return project_product_layout(snapshot, index.study, product, consumer, channel, index=index)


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
