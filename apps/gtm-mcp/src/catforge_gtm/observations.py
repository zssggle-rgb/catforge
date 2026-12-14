"""Optional publication inputs. Only pre-attributed, redacted feedback, never accounts or order IDs."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from .catalog import Catalog, ProductScope, Record, Text, Weekly, require
from .retail import monday


class CopyRevision(Record):
    sku: Text
    period: date
    source: Text
    evidence_id: Text
    titles: tuple[Text, ...] = Field(min_length=1, max_length=5)


class Review(Record):
    sku: Text
    event: Text
    topic: Text
    phase: Literal["reason", "experience"]
    stance: Literal["support", "counter", "unknown"]
    evidence_id: Text
    source: Text
    day: date
    excerpt: Text = Field(max_length=500)
    quote: Text
    offset: int = Field(ge=0)
    confidence: Literal["verified", "uncertain"]

    @model_validator(mode="after")
    def quoted(self):
        require(self.excerpt.startswith(self.quote, self.offset), "原评引文位置不符")
        return self


class Selection(Record):
    event: Text
    evidence_id: Text
    source: Text
    own: Text
    competitor: Text
    quote: Text = Field(max_length=500)
    chosen: Text | None = None
    choice_quote: Text | None = None
    reason: Text | None = None
    day: date
    own_cny: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)
    competitor_cny: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)
    comparable: bool = Field(default=False, strict=True)
    terms_evidence: Text | None = None
    stated_delta: Decimal | None = None

    @model_validator(mode="after")
    def justified(self):
        require(self.chosen is None or self.chosen in (self.own, self.competitor), "取舍方向错误")
        if self.chosen:
            require(self.choice_quote and self.choice_quote in self.quote, "缺少选择方向原句")
        require(not self.reason or self.reason in self.quote, "取舍理由无法回查")
        if self.comparable:
            require(self.terms_evidence and self.own_cny and self.competitor_cny, "缺少同时同权益的报价")
        return self


class PriceChoice(Record):
    event: Selection
    chosen_minus_other: Decimal | None
    conflict: bool


class Feedback(Record):
    sku: Text
    topic: Text
    phase: Literal["reason", "experience"]
    denominator: int
    topic_known: int
    support: int
    counter: int
    mixed: int
    unknown: int
    sources: tuple[Review, ...]


class Window(Record):
    start: date
    end: date

    def contains(self, day):
        require(self.start <= day <= self.end, "资料日期超出授权窗口")


class Observations(Record):
    scope: ProductScope
    windows: dict[Literal["weekly", "revisions", "reviews", "selections"], Window]
    weekly: tuple[Weekly, ...] = ()
    revisions: tuple[CopyRevision, ...] = ()
    reviews: tuple[Review, ...] = ()
    selections: tuple[Selection, ...] = ()

    def bind(self, catalog: Catalog, scope: ProductScope):
        require(catalog.grant.evidence and self.scope == ProductScope(**scope.model_dump(
            include=set(ProductScope.model_fields))), "补充资料超出授权版本")
        for key in ("weekly", "revisions", "reviews", "selections"):
            for row in getattr(self, key):
                require(key in self.windows, "缺少资料时间窗口")
                day = monday(row.week) if key == "weekly" else row.period if key == "revisions" else row.day
                self.windows[key].contains(day)
        recorded = [row for group in catalog.retail.values() for row in group]
        seen = {r.evidence_id for r in recorded}
        weeks = {(r.sku, monday(r.week), r.channel) for r in recorded}
        for r in (*self.weekly, *self.revisions, *self.reviews, *self.selections):
            require(r.evidence_id not in seen, "证据编号重复")
            seen.add(r.evidence_id)
            if isinstance(r, Selection):
                require(r.own in catalog.grant.own and r.competitor in catalog.grant.competitors,
                        "比较对象不在清单")
                models = {sku: catalog.view(sku).model for sku in (r.own, r.competitor)}
                require(len(set(models.values())) == 2, "具名选择存在同名歧义")
                alternatives = "|".join(map(re.escape, sorted(models.values(), key=len, reverse=True)))
                pattern = re.compile(r"(?<![A-Za-z0-9_-])(?:" + alternatives + r")(?![A-Za-z0-9_-])")
                require(set(pattern.findall(r.quote)) == set(models.values()), "缺少独立的两款完整型号")
                if r.chosen:
                    require(pattern.findall(r.choice_quote) == [models[r.chosen]], "选择方向原句与型号不符")
            else:
                catalog.view(r.sku)
        require(len({s.event for s in self.selections}) == len(self.selections), "重复取舍事件")
        require(len({(r.sku, r.period, r.source) for r in self.revisions}) == len(self.revisions), "重复厂家版本")
        staged = defaultdict(list)
        for r in self.weekly:
            key = (r.sku, monday(r.week), r.channel)
            require(key not in weeks, "周数据重复，不能叠加")
            weeks.add(key)
            staged[r.sku].append(r)
        for sku, rows in staged.items():
            catalog.retail[sku] = (*catalog.retail.get(sku, ()), *rows)

    def feedback(self, sku: str) -> tuple[Feedback, ...]:
        groups = defaultdict(list)
        reasons = set()
        for row in self.reviews:
            if row.sku == sku:
                groups[row.phase, row.topic].append(row)
                if row.confidence == "verified" and row.phase == "reason" and row.stance != "unknown":
                    reasons.add(row.event)
        counts = []
        for (phase, topic), rows in sorted(groups.items()):
            events = defaultdict(set)
            for r in rows:
                votes = events[r.event]
                if r.confidence == "verified" and r.stance != "unknown":
                    votes.add(r.stance)
            known = sum(bool(v) for v in events.values())
            counts.append(Feedback(sku=sku, topic=topic, phase=phase, sources=rows,
                                   topic_known=known,
                                   denominator=len(reasons) if phase == "reason" else known,
                                   support=sum(v == {"support"} for v in events.values()),
                                   counter=sum(v == {"counter"} for v in events.values()),
                                   mixed=sum(len(v) == 2 for v in events.values()), unknown=len(events) - known))
        return tuple(counts)

    def choices(self, own, competitor):
        results = []
        for row in self.selections:
            if (row.own, row.competitor) != (own, competitor):
                continue
            delta = None
            if row.chosen and row.comparable:
                delta = row.own_cny - row.competitor_cny
                if row.chosen == competitor:
                    delta = -delta
            conflict = delta is not None and row.stated_delta is not None and delta != row.stated_delta
            results.append(PriceChoice(event=row, chosen_minus_other=delta, conflict=conflict))
        return tuple(results)
