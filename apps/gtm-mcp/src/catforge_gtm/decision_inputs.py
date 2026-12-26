"""Same-snapshot evidence for a decision. No ranking of interventions here."""

from decimal import Decimal
from typing import Literal

from .catalog import Digest, Record, Text, canonical_hash, known, require
from .decision_evidence import ValueSource, sources
from .evidence_scope import available
from .purchase_context import PurchaseContext
from .purchase_outcomes import Outcome, PairMaterial, pair_materials
from .manager_brief import name
from .market_size import MarketSlice, comparable_skus, market_members


class Participant(Record):
    sku: Text
    model: Text
    role: Literal["subject", "sibling", "peer"]
    rank: int | None
    sources: tuple[ValueSource, ...]
    purchase: PurchaseContext | None = None


class Sales(Record):
    units: Decimal
    revenue: Decimal


class ReportedSales(Sales):
    observed_skus: int


class ChannelPanel(Record):
    channel: Text
    members: int
    comparable: int
    cohort: Digest
    totals: tuple[Sales, ...]
    series: dict[Text, tuple[Sales | None, ...]]
    included: tuple[Text, ...]
    evidence_sha256: Digest
    reported: tuple[ReportedSales | None, ...] | None = None


class DecisionInputs(Record):
    edition: Digest
    market: Text
    weeks: tuple[Text, ...]
    products: tuple[Participant, ...]
    axes: dict[Text, Text] | None = None
    outcomes: dict[Text, tuple[Outcome, ...]] | None = None
    comparisons: dict[Text, tuple[PairMaterial, ...]] | None = None
    panels: tuple[ChannelPanel, ...]
    confidence: Literal["conditional"] = "conditional"
    review_status: Literal["internal"] = "internal"


def _available(pack, sku):
    card = pack.cards.get(sku)
    return bool(card) and available(card)


def _sources(snapshot, sku):
    pack = snapshot.category_pack
    if not _available(pack, sku):
        return
    if sku in pack.decision_sources:
        yield from pack.decision_sources[sku]
    elif "evidence_scope" not in pack.cards[sku]:
        yield from sources(snapshot.catalog.materials.get(sku, ()), snapshot.knowledge.parameters, ())


def reported_sales(cells, members, weeks):
    """Include only actual observations, even for models outside the fixed cohort."""
    result = []
    for week in weeks:
        rows = [cells[s, week] for s in members if (s, week) in cells]
        result.append(ReportedSales(units=sum(r.units for r in rows), revenue=sum(r.revenue for r in rows),
                                    observed_skus=len(rows)) if rows else None)
    return tuple(result)


def _panel(study, channel, members, selected):
    windows = study.windows
    weeks = (*windows.previous, *windows.current)
    rows = [r for r in study.observations if r.channel == channel.channel and r.week in weeks
            and (r.sku in members or r.sku in selected)]
    in_market = [r for r in rows if r.sku in members]
    fixed = comparable_skus([r for r in in_market if r.week in windows.current],
                            [r for r in in_market if r.week in windows.previous], windows)
    cohort = canonical_hash(sorted(fixed))
    if channel.market:
        require(channel.market.cohort_sha256 == cohort, "经营判断可比范围变化")
    cells = {(r.sku, r.week): Sales(units=r.quantity, revenue=r.amount) for r in rows
             if r.quantity is not None and r.amount is not None}
    require(len(rows) == len({(r.sku, r.week) for r in rows}), "重复经营周")
    totals = [Sales(units=sum(cells[s, w].units for s in fixed),
                    revenue=sum(cells[s, w].revenue for s in fixed)) for w in weeks]
    return ChannelPanel(channel=channel.channel, members=len(members), comparable=len(fixed), cohort=cohort,
                        totals=totals, reported=reported_sales(cells, members, weeks), included=sorted(selected & fixed),
                        series={sku: [cells.get((sku, w)) for w in weeks] for sku in sorted(selected)},
                        evidence_sha256=canonical_hash(sorted(r.evidence_id for r in rows)))


def named_axes(participants, drivers):
    used = {k for p in participants for s in p.sources for path in s.links for k in path.axes}
    return {key: drivers[key] for key in sorted(used)}


def decision_inputs(snapshot, subject, position, study, channels):
    pack, grant = snapshot.category_pack, snapshot.catalog.grant
    sku = subject.identity.sku
    if not (pack and grant.evidence and sku in grant.own and sku in pack.cards and position and study
            and study.windows.previous and len(study.windows.previous) == len(study.windows.current) == 4):
        return None
    card = pack.cards[sku]
    site = next((p for p in position.places if p.field is None), None)
    if not site or not card.get("market"):
        return None
    members = {m.sku for m in market_members(study, MarketSlice(market=site.market))}
    require(sku in members and members <= grant.own | grant.competitors, "经营判断范围越界")
    products = snapshot.catalog.products
    siblings = {s for s in (members & grant.own) - {sku} if known(subject.identity.brand)
                and products[s].brand == subject.identity.brand}
    peers = grant.competitors & card["tracking"].keys()
    selected = siblings | peers | {sku}
    participants = [Participant(sku=s, model=name(products[s]),
                                role="peer" if s in peers else "subject" if s == sku else "sibling",
                                rank=card["tracking"][s]["rank"] if s in peers else None,
                                sources=tuple(_sources(snapshot, s)),
                                purchase=pack.purchase_contexts.get(s) if _available(pack, s) else None)
                    for s in sorted(selected)]
    return DecisionInputs(edition=pack.edition, market=card["market"], products=participants,
                          axes=named_axes(participants, pack.drivers),
                          comparisons={t: pairs for t in sorted(peers)
                                       if (pairs := tuple(pair_materials(pack, sku, t)))} or None,
                          outcomes={t: rows for (s, t), rows in getattr(pack, "outcomes", {}).items()
                                    if s == sku and t in selected} or None,
                          weeks=(*study.windows.previous, *study.windows.current),
                          panels=[_panel(study, c, members, selected) for c in channels])
