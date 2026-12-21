"""Build a single evidence-bound document before selecting brief or full detail."""
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic_core import to_jsonable_python

from .catalog import canonical_hash
from .public_contract import Citation, Finding, Question, Report, Scope, Section, Sources, Subject, Table


def subject(p, role):
    return Subject(sku=p.sku, model=p.model, brand=p.brand, role=role)


def price(value):
    return "缺报" if value is None else f"{value:,.2f} 元"


def qty(value):
    return "缺报" if value is None else f"{value:,.0f} 台" if value == int(value) else f"{value:,.3f} 台"


def pct(value):
    return "待核" if value is None else f"{value:,.2f}%"


def rounded(value):
    return None if value is None else round(value, 2)


def shares(benchmark):
    if not benchmark:
        return [None] * 3
    return [rounded(x) for x in (benchmark.previous_share_pct, benchmark.current_share_pct, benchmark.latest_share_pct)]


def change(a, b):
    return None if a is None or b is None else a - b


def amount(value):
    return "待核" if value is None else f"{value / Decimal(10000):+,.2f} 万元"


def bounds(period):
    return (period.first_week, period.last_week)


def trading_scope(category, channels, trend, *, signal=()):
    return Scope(category_code=category, channels=tuple(channels), previous=bounds(trend.previous),
                 current=bounds(trend.current), last_week=trend.current.last_week, signal=signal)


@dataclass
class Document:
    title: str
    summary: str
    scope: Scope
    data: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    next_checks: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    sources: list[Citation] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    partial: bool = False

    def cite(self, key, label, evidence):
        self.sources.append(Citation(id=key, label=label,
                                     source_sha256=canonical_hash(to_jsonable_python(evidence))))
        return key

    def add(self, title, text, *refs, confidence="observed"):
        self.findings.append(Finding(title=title, text=text, evidence_refs=refs, confidence=confidence))

    def section(self, title, text, refs, columns=(), rows=()):
        table = Table(columns=columns, rows=rows) if columns and rows else None
        self.sections.append(Section(title=title, body=text, table=table, evidence_refs=refs))

    def ask(self, question, answer, *refs):
        if question not in {q.question for q in self.questions}:
            self.questions.append(Question(question=question, answer=answer, evidence_refs=refs))

    def gap(self, text, *, partial=True):
        if text not in self.gaps:
            self.gaps.append(text)
        self.partial |= partial

    def payload(self, weekly, displayed, *, monitor=False):
        pool = self.questions
        if not monitor:
            # Prefer questions not answered by the workbench's own displayed summary.
            if self.next_checks:
                self.ask("下一步先核对什么？", " ".join(self.next_checks), self.sources[0].id)
            if self.gaps:
                self.ask("目前哪些结论还不能下？", " ".join(self.gaps[:2]), self.sources[0].id)
            for f in self.findings:
                self.ask(f"如何理解「{f.title}」？", f.text, *f.evidence_refs)
            if len(pool) < 3:
                self.ask("本次分析的范围是什么？", self.title + "。依据" + self.sources[0].label + "。", self.sources[0].id)
            if len(pool) < 3:
                self.ask("现有资料能回答到哪一步？", self.summary, self.sources[0].id)
            if len(pool) < 3:
                self.ask("如何核对原始范围？", "按原型号和数据版本展开，核对报告中的样本口径与缺报。", self.sources[0].id)
            if displayed:
                pool = sorted(pool, key=lambda q: q.question in displayed or q.answer in displayed)
        questions = tuple(q.model_copy(update={"key": f"Q{i}"}) for i, q in enumerate(pool[:3], 1))
        return dict(status="partial" if self.partial else "ok", summary=self.summary, scope=self.scope,
                    provenance=Sources(weekly_version=weekly, evidence=self.sources),
                    report=Report(title=self.title, findings=self.findings, next_checks=self.next_checks,
                                  sections=self.sections), gaps=tuple(self.gaps), follow_ups=questions,
                    data=to_jsonable_python({**self.data, **self.details}))
