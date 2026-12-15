"""One presentation contract for text-only MCP hosts and structured workbenches."""

from typing import Literal

from pydantic import Field, model_validator

from .catalog import Record, Text, canonical_hash, require


class FollowRequest(Record):
    analysis_id: Text = Field(max_length=80)
    question: Text = Field(max_length=500)


class Options(Record):
    follow_up: FollowRequest | None = None
    ai: bool = Field(default=False, strict=True, description="允许通过当前客户端的 MCP sampling 生成追问")


class Finding(Record):
    label: Text
    detail: Text
    evidence_refs: tuple[Text, ...] = Field(min_length=1)
    confidence: Literal["observed", "conditional", "coverage"] = "observed"


class Brief(Record):
    title: Text
    context: Text
    findings: tuple[Finding, ...]
    focus: Text


class Answer(Record):
    question: Text = Field(max_length=500)
    answer: Text = Field(max_length=1200)
    evidence_refs: tuple[Text, ...] = Field(min_length=1)


class Evidence(Record):
    evidence_id: Text
    field_path: Text
    excerpt: Text
    source: Text


class Provenance(Record):
    snapshot_id: Text
    weekly_version: Text | None = None
    evidence: tuple[Evidence, ...]


class Presentation(Record):
    schema_version: Literal["1.2"] = "1.2"
    analysis_id: Text
    report: Brief
    gaps: tuple[Text, ...]
    follow_ups: tuple[Answer, ...]
    provenance: Provenance
    generation: Literal["rules", "client_ai", "fallback"] = "rules"
    reply: Answer | None = None

    @model_validator(mode="after")
    def grounded(self):
        refs = {e.evidence_id for e in self.provenance.evidence}
        require(len(refs) == len(self.provenance.evidence), "重复证据")
        require(len({q.question for q in self.follow_ups}) == len(self.follow_ups)
                == (3 if self.report.findings else 0), "问答数量不正确")
        for item in (*self.report.findings, *self.follow_ups, self.reply):
            if item:
                require(set(item.evidence_refs) <= refs, "引用了不可见的证据")
        return self

    def text(self) -> str:
        parts = [self.report.title, self.summary]
        if self.reply:
            parts.insert(0, self.reply.answer)
        visible = [f for f in self.report.findings if f.detail != self.summary]
        parts.extend(f"• {f.label}　{f.detail}" for f in visible[:6])
        if len(visible) > 6:
            parts.append(f"还有 {len(visible) - 6} 项，详见结构化报告。")
        if self.report.findings:
            parts.append("下一步　" + self.report.focus)
        parts.extend(self.gaps)
        if self.follow_ups:
            parts.append("可以继续问\n" + "\n".join(f"{i}. {q.question}" for i, q in enumerate(self.follow_ups, 1)))
        parts.append(self.report.context)
        return "\n\n".join(parts)


class Writer:
    def __init__(self):
        self.findings: list[Finding] = []
        self.evidence: list[Evidence] = []
        self.gaps: list[str] = []

    def add(self, label, detail, pointer, source, confidence="observed"):
        ref = f"E{len(self.evidence) + 1}"
        self.evidence.append(Evidence(evidence_id=ref, field_path=pointer, excerpt=detail, source=source))
        self.findings.append(Finding(label=label, detail=detail, evidence_refs=(ref,), confidence=confidence))
        return ref

    def finish(self, data: Record, title, context, focus, questions):
        report = Brief(title=title, context=context, findings=self.findings, focus=focus)
        identity = canonical_hash([data.__class__.__name__, data.model_dump(mode="json"), report.model_dump(mode="json")])
        return dict(analysis_id=identity, report=report, gaps=tuple(dict.fromkeys(self.gaps)),
                    follow_ups=questions if self.findings else (),
                    provenance=Provenance(snapshot_id=data.scope.snapshot, evidence=self.evidence,
                                          weekly_version=getattr(getattr(data, "weekly_edition", None), "version", None)))


def answer(question, body, *refs):
    return Answer(question=question, answer=body, evidence_refs=tuple(dict.fromkeys(refs)))
