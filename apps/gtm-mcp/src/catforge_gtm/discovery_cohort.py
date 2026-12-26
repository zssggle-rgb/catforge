"""Private discovery input. Never expand the participant list in a diagnosis."""
from types import SimpleNamespace
from typing import Literal

from .catalog import Digest, Record, Text, require
from .decision_inputs import DecisionInputs, Sales, _available, _panel
from .manager_brief import name
from .market_size import MarketSlice, SizingFilter, market_members, read_market_study
from .product_position import position_from_study
from .release import Snapshot


class Benefit(Record):
    reason: Text
    benefit: Text
    evidence: tuple[Text, ...]


class Lead(Record):
    topic: Text
    benefits: list[Benefit]


class Member(Record):
    model: Text
    brand: Text | None
    leads: dict[Text, Lead]
    series: tuple[Sales, ...]


class Cohort(Record):
    project_id: Text
    category_code: Text
    instance: Text
    source_id: Text
    sku: Text
    version: Text
    edition: Digest
    graph_weeks: tuple[Text, ...]
    weeks: tuple[Text, ...]
    channel: Text
    cohort: Digest
    evidence_sha256: Digest
    members: dict[Text, Member]
    confidence: Literal["conditional"] = "conditional"
    review_status: Literal["internal"] = "internal"


def _member(snapshot, sku, series):
    pack = snapshot.category_pack
    product = snapshot.catalog.products[sku]
    fields = pack.cards[sku]["fields"] if _available(pack, sku) else {}
    context = pack.purchase_contexts.get(sku)
    leads = {}
    for key, row in fields.items():
        if row["level"] != "lead" or not pack.topics.get(key):
            continue
        benefits = []
        for code in sorted(row["reasons"]):
            reason = context.reasons.get(code) if context else None
            if reason and reason.role != "待核":
                refs = sorted({ref for use in reason.uses for ref in use.evidence})
                if refs:
                    benefits.append(Benefit(reason=code, benefit=reason.benefit, evidence=refs))
        leads[key] = Lead(topic=pack.topics[key], benefits=benefits)
    return Member(model=name(product), brand=product.brand or None, leads=leads, series=series)


def discovery_cohorts(snapshot: Snapshot, sku: str, inputs: DecisionInputs) -> list[Cohort]:
    """Read the authorised fixed denominator, including untracked members. No inferred competitors."""
    grant, pack, scope = snapshot.catalog.grant, snapshot.category_pack, snapshot.scope
    require(pack and grant.evidence and sku in grant.own and sku in pack.cards and
            [p.sku for p in inputs.products if p.role == "subject"] == [sku] and
            pack.edition == inputs.edition and len(inputs.weeks) == 8, "发现范围不符")
    study = read_market_study(snapshot, SizingFilter(weeks=4, week=inputs.weeks[-1]), version=snapshot.version)
    require((*study.windows.previous, *study.windows.current) == inputs.weeks, "可比周不符")
    position = position_from_study(snapshot, study, sku, channel=None, position_comparison=True)
    site = next(p for p in position.places if p.field is None)
    members = {m.sku for m in market_members(study, MarketSlice(market=site.market))}
    require(sku in members and members <= grant.own | grant.competitors, "成员超出授权")
    results = []
    for ref in inputs.panels:
        panel = _panel(study, SimpleNamespace(channel=ref.channel, market=None), members, members)
        require(panel.cohort == ref.cohort and panel.totals == ref.totals and
                panel.comparable == ref.comparable and panel.members == ref.members and
                all(s in panel.included and panel.series[s] == ref.series[s] for s in ref.included),
                "周表与诊断不一致")
        results.append(Cohort(project_id=scope.project_id, category_code=scope.category_code,
                              instance=scope.instance, source_id=scope.source_id,
                              sku=sku, version=snapshot.version, edition=pack.edition,
                              graph_weeks=pack.weeks, weeks=inputs.weeks, channel=panel.channel,
                              cohort=panel.cohort, evidence_sha256=panel.evidence_sha256,
                              members={s: _member(snapshot, s, panel.series[s]) for s in panel.included}))
    snapshot.check_current()
    return results
