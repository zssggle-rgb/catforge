"""CI-03. Summarize same-question demand links with MR-04 channel denominators."""

from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations
from typing import Literal

from .catalog import MAX_OWN, ProductScope, Record, Selector, Text, require
from .demand import ConsumerDemand, Need, Target, read_consumer_demands
from .market_size import ChannelSize, MarketStudy, SizingFilter, Windows, channel_sizes, read_market_study, share
from .release import Snapshot
from .retail import WeeklyEdition
from .semantic import Edition


class NeedLink(Record):
    sku: Text
    node: Text


class NeedTotal(ChannelSize):
    volume_share_pct: Decimal | None
    revenue_share_pct: Decimal | None


class NeedGroup(Record):
    key: Text
    basis: Literal["task", "concern"]
    label: Text
    skus: tuple[Text, ...]
    links: tuple[NeedLink, ...]
    audiences: tuple[Target, ...]
    scenes: tuple[Target, ...]
    concerns: tuple[Target, ...]
    product_values: tuple[Text, ...]
    channels: tuple[NeedTotal, ...]


class Intersection(Record):
    left: Text
    right: Text
    skus: tuple[Text, ...]


class ConsumerMap(Record):
    question_id: Literal["CI-03"] = "CI-03"
    method_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
    scope: ProductScope
    version: Text
    editions: dict[str, Edition]
    source_methods: dict[Text, Text]
    weekly_edition: WeeklyEdition
    windows: Windows
    members: dict[Text, ConsumerDemand]
    groups: tuple[NeedGroup, ...]
    intersections: tuple[Intersection, ...]
    category_channels: tuple[ChannelSize, ...]
    ungrouped_channels: tuple[ChannelSize, ...]
    no_questions: tuple[Text, ...]
    ungrouped: tuple[Text, ...]
    multiple_groups: tuple[Text, ...]
    missing_common_by_dimension: dict[Text, int]


def _concerns(need: Need):
    return (tag for criterion in need.criteria for response in criterion.responses for tag in response.common)


def _basis(need):
    tasks = {tag.code: tag for task in need.tasks for tag in task.tags}
    if tasks:
        return "task", tasks
    return "concern", {tag.code: tag for tag in _concerns(need)}


def _same_entities(rows):
    return tuple(sorted({tag.code: tag for tag in rows}.values(), key=lambda tag: tag.code))


def _market_size(study, market_members, category, skus):
    for channel in channel_sizes(study, tuple(market_members[sku] for sku in skus)):
        denominator = category[channel.channel].current
        units = share(channel.current.units, denominator.units)
        revenue = share(channel.current.revenue, denominator.revenue)
        yield NeedTotal(**channel.model_dump(), volume_share_pct=units, revenue_share_pct=revenue)


def read_consumer_map(snapshot: Snapshot, selection: SizingFilter = SizingFilter(), *,
                      version: str | None = None) -> ConsumerMap:
    study = read_market_study(snapshot, selection, version=version)
    return project_consumer_map(snapshot, study)


def project_consumer_map(snapshot: Snapshot, study: MarketStudy) -> ConsumerMap:
    """Share exactly one authorized MR-04 window between the map and later set comparisons."""
    scope = ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields)))
    require(study.market_map.version == snapshot.version and study.market_map.scope == snapshot.scope
            and study.weekly_edition == snapshot.weekly_edition, "消费者地图与市场周版不一致")
    catalog = {m.sku: m for m in study.market_map.members}
    require(catalog.keys() == snapshot.catalog.grant.own | snapshot.catalog.grant.competitors,
            "市场与消费者画像的授权范围不一致")
    selectors = [Selector(value=sku, role="own" if sku in snapshot.catalog.grant.own else "competitor")
                 for sku in catalog]
    profiles = {}
    for start in range(0, len(selectors), MAX_OWN):
        profiles.update(read_consumer_demands(snapshot, selectors[start:start + MAX_OWN], version=study.market_map.version))

    require(profiles.keys() == catalog.keys(), "消费者画像缺少授权成员")
    classes, names, counts = defaultdict(list), {}, Counter()
    gaps = Counter(dict.fromkeys(("audience", "scene", "task", "concern", "value"), 0))
    for sku, profile in profiles.items():
        require(profile.product.node == catalog[sku].node and profile.product.sku == sku
                and profile.version == study.market_map.version
                and profile.scope.model_dump(include=set(ProductScope.model_fields)) == scope.model_dump(),
                "消费者画像与市场成员的机型或版本不一致")
        require(len({n.node for n in profile.needs}) == len(profile.needs), "同款选购问题重复")
        for need in profile.needs:
            basis, tags = _basis(need)
            for code, tag in tags.items():
                key = f"{basis}:{code}"
                names[key] = (basis, tag.name)
                classes[key].append((sku, need))
            gaps["audience"] += not any(a.tags for a in need.audiences)
            gaps["scene"] += not any(s.tags for s in need.scenes)
            gaps["task"] += not any(t.tags for t in need.tasks)
            gaps["concern"] += not any(_concerns(need))
            gaps["value"] += not any(c.groups for c in need.criteria)

    totals = channel_sizes(study, tuple(catalog.values()))
    denominators = {c.channel: c for c in totals}
    groups, memberships = [], defaultdict(list)
    for key, details in sorted(classes.items()):
        basis, name = names[key]
        skus = tuple(sorted({sku for sku, _ in details}))
        counts.update(skus)
        for sku in skus:
            memberships[sku].append(key)
        groups.append(NeedGroup(
            key=key, basis=basis, label=name, skus=skus,
            links=[NeedLink(sku=sku, node=n.node) for sku, n in details],
            audiences=_same_entities(tag for _, n in details for a in n.audiences for tag in a.tags),
            scenes=_same_entities(tag for _, n in details for s in n.scenes for tag in s.tags),
            concerns=_same_entities(tag for _, n in details for tag in _concerns(n)),
            product_values=sorted({g.name for _, n in details for c in n.criteria for g in c.groups}),
            channels=tuple(_market_size(study, catalog, denominators, skus)),
        ))
    overlaps = defaultdict(list)
    for sku, keys in sorted(memberships.items()):
        for left, right in combinations(keys, 2):
            overlaps[left, right].append(sku)
    unknown = tuple(sorted(set(catalog) - counts.keys()))
    first = next(iter(profiles.values()), None)
    snapshot.check_current()
    return ConsumerMap(
        scope=scope, version=study.market_map.version, editions=first.editions if first else {},
        source_methods={"CI-04": first.method_version if first else "1.0", study.question_id: study.method_version},
        weekly_edition=study.weekly_edition, windows=study.windows, members=profiles, groups=groups,
        intersections=[Intersection(left=left, right=right, skus=skus) for (left, right), skus in sorted(overlaps.items())],
        category_channels=totals, ungrouped_channels=channel_sizes(study, tuple(catalog[sku] for sku in unknown)),
        no_questions=sorted(sku for sku, profile in profiles.items() if not profile.needs),
        ungrouped=unknown, multiple_groups=sorted(sku for sku, n in counts.items() if n > 1),
        missing_common_by_dimension=dict(gaps),
    )
