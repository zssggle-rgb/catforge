"""PR-02: same-condition brand capability evidence from PR-01 and PR-06."""

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from .benchmark import Capability, InstallationCondition, ProductBenchmark, read_product_benchmarks
from .brand_value import BrandProductValue, SeriesRegistration, read_brand_product_value
from .catalog import ProductScope, Record, Selector, Text, normalized, require
from .conditions import Dimension
from .release import Snapshot, load_release


class CapabilityMember(Record):
    sku: Text
    model: Text
    role: Literal["own", "competitor"]
    series: SeriesRegistration
    market: str | None
    band: str | None
    price_evidence: str | None
    reference_count: int
    result: Capability


class SeriesCapability(Record):
    name: Text
    skus: tuple[Text, ...]
    leading: tuple[Text, ...]
    lagging: tuple[Text, ...]
    unknown: tuple[Text, ...]


class BrandCondition(Record):
    condition: InstallationCondition
    members: tuple[CapabilityMember, ...]
    series: tuple[SeriesCapability, ...]
    leading: tuple[Text, ...]
    comparable: tuple[Text, ...]
    lagging: tuple[Text, ...]
    insufficient: tuple[Text, ...]
    not_comparable: tuple[Text, ...]
    declared_failure: tuple[Text, ...]
    series_unknown: tuple[Text, ...]
    leading_scope: Literal["multiple_series_examples", "one_confirmed_series", "series_unresolved",
                           "no_confirmed_leading", "insufficient"]


class BrandCapability(Record):
    question_id: Literal["PR-02"] = "PR-02"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    brand: Text
    channel: Text
    price_period: Text
    weekly_version: Text
    band_basis: Text
    source_methods: dict[Text, Text]
    authorized_skus: tuple[Text, ...]
    unmapped_value_skus: tuple[Text, ...]
    unknown_series_skus: tuple[Text, ...]
    unknown_band_skus: tuple[Text, ...]
    capabilities: tuple[BrandCondition, ...]
    flagship_identification: Literal["unavailable"] = "unavailable"

    def text(self) -> str:
        lines = [f"{self.brand} · {self.scope.category_code} 产品能力对比表", "",
                 f"{self.channel} {self.price_period} 共 {len(self.authorized_skus)} 款授权产品。"
                 f"{len(self.unknown_band_skus)} 款价格带待核，{len(self.unknown_series_skus)} 款系列待核。"]
        names = {"body_width": "机身宽度", "body_depth": "机身深度"}
        scopes = {"multiple_series_examples": "至少两个已确认系列各有领先样例",
                  "one_confirmed_series": "现有领先证据集中在一个已确认系列",
                  "series_unresolved": "有单款领先证据，系列归属待核",
                  "no_confirmed_leading": "有相对判断的样例中暂无领先证据",
                  "insufficient": "当前没有可核定的相对判断"}
        for item in self.capabilities:
            c = item.condition
            label = f"{names[c.metric]}不超过 {c.maximum:f} {c.unit}" if isinstance(c, Dimension) else "开门 90° 取抽屉"
            lines.append(f"- {label} · 领先 {len(item.leading)} 款，相当 {len(item.comparable)} 款，"
                         f"落后 {len(item.lagging)} 款，证据不足 {len(item.insufficient)} 款，"
                         f"不可比 {len(item.not_comparable)} 款。{scopes[item.leading_scope]}。")
            if item.declared_failure:
                models = "、".join(m.model for m in item.members if m.sku in item.declared_failure)
                lines.append(f"  原文明示不满足该条件的机型共 {len(item.declared_failure)} 款。{models}。")
        lines.append("旗舰归属待核。安装原文仅用于限定条件的核查，实际表现需安装资料或同条件实测。")
        return "\n".join(lines)


def _condition_rows(brand, details, position, condition):
    status = defaultdict(list)
    by_series, series_labels = defaultdict(list), {}
    failures, unknown_series, members = [], [], []
    for sku, profile in details.items():
        entry = brand.members[sku]
        result = profile.capabilities[position]
        status[result.status].append(sku)
        if result.target.status == "fail":
            failures.append(sku)
        if entry.series.name is None:
            unknown_series.append(sku)
        else:
            key = normalized(entry.series.name)
            series_labels[key] = min(series_labels.get(key, entry.series.name), entry.series.name)
            by_series[key].append((sku, result.status))
        members.append(CapabilityMember(sku=sku, model=profile.market.model, role=entry.member.role, series=entry.series,
                                         market=profile.market.market, band=profile.market.band,
                                         price_evidence=profile.market.price_evidence, reference_count=len(profile.peers),
                                         result=result))
    series = [SeriesCapability(name=series_labels[key], skus=[s for s, _ in rows],
                               leading=[s for s, state in rows if state == "leading"],
                               lagging=[s for s, state in rows if state == "lagging"],
                               unknown=[s for s, state in rows if state in ("insufficient", "not_comparable")])
              for key, rows in sorted(by_series.items())]
    count = sum(bool(row.leading) for row in series)
    if count >= 2:
        leading_scope = "multiple_series_examples"
    elif status["leading"]:
        leading_scope = ("series_unresolved" if set(unknown_series) & set(status["leading"])
                         else "one_confirmed_series")
    else:
        leading_scope = "no_confirmed_leading" if status["comparable"] or status["lagging"] else "insufficient"
    return BrandCondition(condition=condition, members=members, series=series, leading=status["leading"],
                          comparable=status["comparable"], lagging=status["lagging"],
                          insufficient=status["insufficient"], not_comparable=status["not_comparable"],
                          declared_failure=failures, series_unknown=unknown_series, leading_scope=leading_scope)


def project_brand_capability(brand: BrandProductValue, profiles: dict[str, ProductBenchmark]) -> BrandCapability:
    require(bool(profiles) and profiles.keys() == brand.members.keys(), "品牌成员与单款对照范围不同")
    profiles = {sku: profiles[sku] for sku in sorted(profiles)}
    reference = next(iter(profiles.values()))
    conditions = tuple(row.target.condition for row in reference.capabilities)
    scope_fields = set(ProductScope.model_fields)
    scope = brand.scope.model_dump(include=scope_fields)
    for sku, profile in profiles.items():
        source = brand.members[sku].member.market
        require(profile.version == brand.version and profile.scope.model_dump(include=scope_fields) == scope
                and profile.market.node == source.node and profile.market.sku == sku
                and profile.channel == reference.channel and profile.price_period == reference.price_period
                and profile.weekly_version == reference.weekly_version and profile.band_basis == reference.band_basis
                and tuple(row.target.condition for row in profile.capabilities) == conditions,
                "品牌成员、数据版本或比较条件不一致")
    return BrandCapability(
        scope=brand.scope, version=brand.version, brand=brand.brand, channel=reference.channel,
        price_period=reference.price_period, weekly_version=reference.weekly_version, band_basis=reference.band_basis,
        source_methods={"PR-01": brand.method_version, "PR-06": reference.method_version},
        authorized_skus=tuple(profiles), unmapped_value_skus=brand.unmapped_skus,
        unknown_series_skus=brand.unknown_series_skus,
        unknown_band_skus=[sku for sku, d in profiles.items() if d.market.band is None],
        capabilities=[_condition_rows(brand, profiles, i, condition) for i, condition in enumerate(conditions)])


def read_brand_capability(snapshot: Snapshot, brand: str, *, channel: str, version: str | None = None,
                          conditions: tuple[InstallationCondition, ...] = ()) -> BrandCapability:
    profile = read_brand_product_value(snapshot, brand, version=version)
    selectors = [Selector(value=sku, role=m.member.role) for sku, m in profile.members.items()]
    result = project_brand_capability(profile, read_product_benchmarks(
        snapshot, selectors, channel=channel, version=profile.version, conditions=conditions))
    snapshot.check_current()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--brand", required=True)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--version")
    parser.add_argument("--conditions", metavar="JSON", default="[]")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    conditions = TypeAdapter(tuple[InstallationCondition, ...]).validate_json(args.conditions)
    result = read_brand_capability(load_release(args.release), args.brand, channel=args.channel, version=args.version,
                                   conditions=conditions)
    print(result.text() if args.report else result.model_dump_json())


if __name__ == "__main__":
    main()
