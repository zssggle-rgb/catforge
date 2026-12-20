"""CI-03 / PR-04. Follow one local selection standard before projecting channel sales."""

from collections import Counter, defaultdict
from typing import Literal

from .catalog import Digest, ProductScope, Record, Text, canonical_hash, require
from .categories import RoutingError
from .consumer_insights import AdditionalCoverage, Increment, Reach, _rank, compare_group_coverage
from .consumer_map import NeedLink, NeedTotal, _basis, project_consumer_map
from .demand import Quote, Target
from .layout_findings import Observation, _conditions
from .market_size import Windows, price_basis_available, read_market_study, share
from .product_layout import LayoutProof, _question_groups, _response_proofs
from .product_value import ValueRetailIndex, read_indexed_values, value_map_available
from .retail import WeeklyEdition, price_band
from .value_findings import ScopeSales


class Member(Record):
    role: Literal["own", "competitor"]
    model: Text
    market: Text | None


class Path(NeedLink):
    question: Text
    need: Text
    audience_code: Text
    audience_local: Text
    audience_sources: tuple[Text, ...]
    scene_node: Text
    scene_code: Text
    scene_source: str | None
    task_node: Text | None
    criterion: Text | None
    position: int | None
    standard: Text | None
    allowed: tuple[Text, ...]
    response_index: int | None
    point_code: Text | None
    concerns: tuple[Text, ...]
    benefits: tuple[Text, ...]
    point: Target | None
    quotes: tuple[Quote, ...]
    proofs: tuple[LayoutProof, ...]


class BandCheck(Record):
    market: Text
    band: Text
    value: Text
    own: tuple[Text, ...]
    reference: tuple[Text, ...]
    unresolved: tuple[Text, ...]
    partial: tuple[Text, ...]
    status: Literal["covered", "data_unknown", "no_own_in_observed_band", "observed_gap"]
    investigate: bool


class GroupSales(Record):
    channel: Text
    associated: Observation
    own: Observation
    reference: Observation
    unanswered: Observation
    complete: Observation
    increment: Increment | None
    removed: Text | None
    remaining: Observation
    bands: tuple[BandCheck, ...]


class DemandGroup(Record):
    key: Digest
    audience: Target
    scene: Target
    need: Text
    label: Text
    paths: tuple[Path, ...]
    sales: tuple[GroupSales, ...]


class Intersection(Record):
    left: Digest
    right: Digest
    shared: Observation
    left_only: Observation
    right_only: Observation
    union: Observation
    same_question_skus: tuple[Text, ...]


class Priority(Record):
    group: Digest
    market: Text
    band: Text
    value: Text
    title: Text
    reference: Observation


class ChannelResult(Record):
    channel: Text
    market: Observation
    associated: Observation
    unclassified: Observation
    bands_available: bool
    assigned: dict[Text, Text]
    individual: dict[Text, Observation]
    positive: int
    units_only: int
    leading_count: int
    leaders: tuple[Digest, ...]
    own_example: Digest | None
    reference_only: Digest | None
    priority: tuple[Priority, ...]
    tied_totals: tuple[AdditionalCoverage, ...]
    overlap: Intersection | None


class CoverageScope(Record):
    question_id: Literal["CI-03"] = "CI-03"
    method_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
    version: Text
    scope: ProductScope
    windows: Windows
    weekly_edition: WeeklyEdition
    published_channels: tuple[Text, ...]
    channel: Text | None
    roster: dict[Text, Member]
    missing: dict[Text, tuple[NeedLink, ...]]
    value_evidence: bool
    band_basis: Text | None
    price_period: Text | None
    channels: tuple[ChannelResult, ...]
    total: int
    groups_sha256: Digest


class CoverageStudy(Record):
    header: CoverageScope
    groups: tuple[DemandGroup, ...]


def _contexts(need, key):
    """Only singly anchored relations are attributable. Two independent lists are ambiguous."""
    scenes = {t.code: (t, s) for s in need.scenes for t in s.tags}
    task = next((t for t in need.tasks if any(key == "task:" + tag.code for tag in t.tags)), None)
    for criterion in need.criteria or (None,):
        allowed = criterion.local_audiences if criterion else {}
        people = {t.code: (t, a) for a in need.audiences if not allowed or a.local in allowed for t in a.tags}
        if not people or not scenes or (len(people) > 1 and len(scenes) > 1):
            continue
        for i, response in enumerate((criterion.responses if criterion else ()) or (None,)):
            if not task and not (response and any(key == "concern:" + c.code for c in response.common)):
                continue
            # A scene is a question edge. It has no audience ID to disambiguate a many-to-many join.
            pairs = ((p, next(iter(scenes.values()))) for p in people.values()) if len(scenes) == 1 else (
                (next(iter(people.values())), s) for s in scenes.values())
            for (audience, person), (scene, local_scene) in pairs:
                yield audience, person, scene, local_scene, task, criterion, i if response else None, response


def _paths(consumer, products):
    links, needs = _question_groups(consumer, strict=True)
    paths, labels, missing = defaultdict(list), {}, defaultdict(list)
    answered = set()
    for sku, profile in consumer.members.items():
        direct = defaultdict(list)
        if products:
            for index, proof in _response_proofs(products[sku], profile, links):
                direct[proof.question_node, proof.need, proof.criterion, index].append(proof)
                answered.add(sku)
        for q in profile.needs:
            ref = NeedLink(sku=sku, node=q.node)
            basis, tags = _basis(q)
            if not tags:
                missing["无任务或关注点"].append(ref)
            for code, tag in tags.items():
                key = f"{basis}:{code}"
                matched = False
                for a, person, scene, local, task, c, i, r in _contexts(q, key):
                    triplet = a.code, scene.code, key
                    label = a, scene, tag.name
                    require(labels.setdefault(triplet, label) == label, "同题通用编码的名称或节点不一致")
                    matched = True
                    paths[triplet].append(Path(
                        sku=sku, node=q.node, question=q.question, audience_local=person.local, need=key,
                        audience_code=a.code, scene_code=scene.code, point_code=r.point.code if r and r.point else None,
                        audience_sources=person.source_ids, scene_node=local.node, scene_source=local.source_excerpt,
                        task_node=task.node if task else None, criterion=c.node if c else None,
                        position=c.position if c else None, standard=c.standard if c else None,
                        allowed=sorted(c.local_audiences) if c else (), response_index=i,
                        concerns=[t.code for t in r.common] if r else (), benefits=[t.name for t in c.groups] if c else (),
                        point=r.point if r else None, quotes=r.quotes if r else (),
                        proofs=direct.get((q.node, key, c.node, i), ()) if c else ()))
                if not matched:
                    pending = missing["缺客群、场景或唯一适用关系"]
                    if not pending or pending[-1] != ref:
                        pending.append(ref)
    return paths, labels, dict(missing), needs, answered


def _largest(groups, links, reach, denominators):
    # Collapse identical memberships first. Only pairs co-occurring on a SKU can overlap.
    buckets = defaultdict(list)
    for key, g in groups.items():
        buckets[g.skus].append(key)
    best, size = None, 0
    by_sku = defaultdict(list)
    for skus, keys in sorted(buckets.items(), key=lambda item: -len(item[0])):
        if len(skus) <= size:
            break
        counts = Counter(k for s in skus for k in by_sku[s])
        if counts:
            other, count = counts.most_common(1)[0]
            if count > size:
                best, size = [other, keys[0]], count
        if len(keys) > 1:
            # A pair sharing all its SKUs cannot be beaten by any smaller group.
            # Prefer the already found, wider union for an equal-sized intersection.
            if size < len(skus):
                best = keys[:2]
            break
        for sku in skus:
            by_sku[sku].append(keys[0])
    if best:
        # CI-03 computes the exact same-question intersection and both differences on this pair only.
        def to_reach(skus):
            pool = reach(skus)
            totals = [NeedTotal(**r.model_dump(), volume_share_pct=share(r.current.units, base.current.units),
                                revenue_share_pct=share(r.current.revenue, base.current.revenue))
                      for r, base in zip(pool.channels, denominators, strict=True)]
            return Reach(skus=pool.skus, channels=totals)
        return compare_group_coverage({k: groups[k] for k in best}, links, to_reach, explicit=True)[1]


def _paid(row):
    return bool(row and row.quantity and row.quantity > 0 and row.amount and row.amount > 0)


def _bands(study, channel, index, roster, products, needs, answered):
    enabled = len(study.windows.current) == 1 and price_basis_available(study, study.market_map.members, channel)
    segments = {s.name: s for s in study.market_map.markets}
    assigned, own, unknown = {}, defaultdict(set), defaultdict(set)
    for sku, member in roster.items():
        segment = segments.get(member.market)
        row = next(iter(index.current.get((channel, sku), ())), None)
        if enabled and _paid(row) and segment and segment.cuts_cny and segment.labels:
            band = price_band(row, segment.cuts_cny, segment.labels)
            if band:
                assigned[sku] = band
        if member.role == "own":
            if sku in assigned:
                own[member.market, assigned[sku]].add(sku)
            else:
                unknown[member.market].add(sku)

    def inspect(paths, key):
        cells = defaultdict(lambda: defaultdict(set))
        for path in paths:
            if path.sku in assigned:
                for p in path.proofs:
                    cell = roster[path.sku].market, assigned[path.sku], p.value
                    cells[cell][path.sku].add(_conditions(p))
        for (market, band, value), matches in sorted(cells.items()):
            cohort = own[market, band]
            ours, others = cohort.intersection(matches), matches.keys() - cohort
            unresolved = (cohort - answered) | unknown[market] | unknown[None]
            partial = {s for s in cohort - ours - unresolved if value in products[s].values or key in needs[s]}
            status = ("covered" if ours else "data_unknown" if unresolved else
                      "no_own_in_observed_band" if not cohort else "observed_gap")
            common = set.intersection(*(matches[s] - {None} for s in others)) if others else set()
            paid = all(any(_paid(r) and r.channel == channel and r.week == study.windows.current[0] and r.sku == s
                           for r in index.current[channel, s]) for s in others)
            yield BandCheck(market=market, band=band, value=value, own=sorted(ours), reference=sorted(others),
                            unresolved=sorted(unresolved), partial=sorted(partial), status=status,
                            investigate=bool(not ours and not unresolved and not partial and common and paid))
    return enabled, assigned, inspect


def _priorities(sales, observe, titles):
    candidates = []
    for key, group in sales.items():
        for b in group.bands:
            if not b.investigate:
                continue
            ref = observe(b.reference)
            if ref.current.units and ref.current.revenue:
                candidates.append(Priority(group=key, market=b.market, band=b.band, value=b.value,
                                           title=titles[b.value], reference=ref))
    maximum = max((p.reference.current.revenue for p in candidates), default=None)
    return tuple(p for p in candidates if p.reference.current.revenue == maximum)


def _channel(i, groups, paths, pair, reach, roster, index, products, needs, answered, titles):
    base = reach(roster).channels[i]
    channel = base.channel
    bands, assigned, inspect = _bands(index.study, channel, index, roster, products, needs, answered)
    cache = {}

    def observe(skus):
        pool = reach(skus)
        if pool.skus not in cache:
            row = pool.channels[i]
            cache[pool.skus] = Observation(skus=pool.skus, current=row.current, evidence_sha256=row.evidence_sha256,
                                           evidence_examples=row.evidence_examples)
        return cache[pool.skus]

    ranked = _rank(groups, i, "revenue", base, reach)
    increments = {r.key: r for r in ranked.order}
    sales, associated = {}, set()
    for key, group in groups.items():
        rows = paths[key]
        members = set(group.skus)
        associated.update(members)
        direct = {p.sku for p in rows if p.proofs}
        own = {s for s in direct if roster[s].role == "own"}
        complete = {p.sku for p in rows if p.task_node and p.concerns and p.benefits}
        amounts = {s: observe([s]).current.revenue for s in group.skus}
        head = max((s for s in group.skus if amounts[s]), key=amounts.get, default=None)
        sales[key] = GroupSales(channel=channel, associated=observe(members), own=observe(own),
                                reference=observe(direct - own), unanswered=observe(members - direct),
                                complete=observe(complete), increment=increments.get(key), removed=head,
                                remaining=observe(members - {head}), bands=tuple(inspect(rows, rows[0].need)))
    # Break display ties by the stable semantic order, never by the digest of a group.
    positive = sorted((k for k in sales if sales[k].associated.current.revenue), key=lambda k: increments[k].rank)
    only = next((k for k in positive if not sales[k].own.skus and sales[k].reference.current.revenue), None)
    ours = next((k for k in positive if sales[k].own.skus), None)
    if not ours:
        # Even with no reported sales the product evidence remains an observable response.
        ours = next((k for k in sales if sales[k].own.skus), None)
    priority = _priorities(sales, observe, titles)
    overlap = Intersection(left=pair.left, right=pair.right, shared=observe(pair.shared.skus),
                           left_only=observe(pair.left_only.skus), right_only=observe(pair.right_only.skus),
                           union=observe(pair.union.skus), same_question_skus=pair.same_question_skus) if pair else None
    volume_only = [k for k, s in sales.items() if s.associated.current.units and s.associated.current.revenue is None]
    leaders = positive[:2] or volume_only[:1]
    return ChannelResult(channel=channel, market=observe(roster), associated=observe(associated),
                         unclassified=observe(roster.keys() - associated), bands_available=bands, assigned=assigned,
                         individual={sku: observe([sku]) for sku in roster},
                         positive=len(positive), units_only=len(volume_only), leaders=leaders, reference_only=only,
                         own_example=ours, leading_count=sum(increments[k].rank == 1 for k in positive),
                         priority=priority, tied_totals=ranked.tied_totals, overlap=overlap), sales


def project_coverage(snapshot, product, index, consumer, channel=None):
    study = index.study
    channels = (channel,) if channel else study.channels
    if not study.channels:
        raise RoutingError("该版周表没有已发布的成交渠道，暂无法核查关联成交。")
    if not set(channels) <= set(study.channels):
        raise RoutingError("请指定周表已发布的一个成交渠道。")
    market, grant = study.market_map, snapshot.catalog.grant
    catalog = {m.sku: m for m in market.members}
    scope = ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields)))
    require(consumer.scope == scope and consumer.version == snapshot.version == market.version
            and market.scope == snapshot.scope and consumer.windows == study.windows
            and consumer.weekly_edition == study.weekly_edition == snapshot.weekly_edition
            and catalog.keys() == consumer.members.keys() == grant.own | grant.competitors
            and len(catalog) == len(market.members) == market.authorized, "需求与周成交授权或版本不一致")
    products = {m.market.sku: m for m in product.members} if product else {}
    if product:
        require(product.version == consumer.version and product.windows == consumer.windows
                and product.scope.model_dump(include=set(ProductScope.model_fields)) == scope.model_dump()
                and product.weekly_edition == consumer.weekly_edition and product.band_basis == market.band_basis
                and product.price_period == market.price_period and products.keys() == catalog.keys()
                and len(products) == len(product.members), "价值与需求的范围不一致")
    roster = {}
    for sku, m in sorted(catalog.items()):
        p = consumer.members[sku]
        role = "own" if sku in grant.own else "competitor"
        require(p.product.node == m.node and p.product.sku == sku and p.product.model == m.model
                and p.version == consumer.version and p.scope.model_dump(include=set(ProductScope.model_fields))
                == scope.model_dump() and (not product or products[sku].market == m and products[sku].role == role),
                "机型、授权角色或来源不一致")
        roster[sku] = Member(model=m.model, role=role, market=m.market)
    cache = {}

    def reach(skus):
        key = tuple(sorted(set(skus)))
        if key not in cache:
            cache[key] = ScopeSales(skus=key, channels=[r for r in index.channels(key) if r.channel in channels])
        return cache[key]

    require(reach(roster).channels == tuple(c for c in consumer.category_channels if c.channel in channels),
            "需求与周成交分母不符")
    rows, labels, missing, needs, answered = _paths(consumer, products)
    keys = {canonical_hash(k): k for k in sorted(rows)}
    paths = {k: rows[t] for k, t in keys.items()}
    links = {k: {(p.sku, p.node) for p in ps} for k, ps in paths.items()}
    groups = {k: reach(s for s, _ in refs) for k, refs in links.items()}
    pair = _largest(groups, links, reach, reach(roster).channels)
    results, observations = [], []
    titles = {v.definition.code: v.definition.title for v in product.values} if product else {}
    for i in range(len(channels)):
        result, sales = _channel(i, groups, paths, pair, reach, roster, index, products, needs, answered, titles)
        results.append(result)
        observations.append(sales)
    output = []
    for key, t in keys.items():
        a, s, label = labels[t]
        output.append(DemandGroup(key=key, audience=a, scene=s, need=t[2], label=label, paths=paths[key],
                                  sales=[r[key] for r in observations]))
    header = CoverageScope(version=consumer.version, scope=scope, windows=study.windows, weekly_edition=study.weekly_edition,
                           published_channels=study.channels, channel=channel, roster=roster, missing=missing,
                           value_evidence=bool(product), band_basis=market.band_basis, price_period=market.price_period,
                           channels=results, total=len(output), groups_sha256=canonical_hash(list(keys)))
    snapshot.check_current()
    return CoverageStudy(header=header, groups=output)


def read_coverage(snapshot, selection, channel, version):
    if value_map_available(snapshot):
        product, index = read_indexed_values(snapshot, selection, version=version)
    else:
        product = None
        index = ValueRetailIndex(read_market_study(snapshot, selection, version=version))
    return project_coverage(snapshot, product, index, project_consumer_map(snapshot, index.study), channel)
