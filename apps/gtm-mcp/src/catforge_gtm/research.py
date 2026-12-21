"""Verifiable, question-specific presentations of existing expert studies."""
from typing import Literal

from pydantic import Field, JsonValue

from .brief import Answer, Presentation
from .catalog import ProductScope, Record, Text, canonical_hash
from .categories import RoutingError
from .manager_decision import Section, selection_hint


class Draft(Record):
    headline: Text
    subjects: tuple[Text, ...] = Field(min_length=1, max_length=2)
    focus: Text
    sections: tuple[Section, ...] = Field(min_length=1)
    options: tuple[Section, ...] = Field(max_length=5)
    checks: tuple[Text, ...] = Field(min_length=1, max_length=3)
    answers: tuple[Answer, ...] = Field(max_length=3)


def part(label, body, *paths, importance=None, timing=None):
    return Section(label=label, body=body, evidence_refs=paths, importance=importance, timing=timing)


def follow(question, answer, *paths):
    return Answer(question=question, answer=answer, evidence_refs=paths)


class ResearchBrief(Record):
    method_version: Literal["1.3"] = "1.3"
    compact: Literal[True] = True
    question_id: Literal["CR-05", "CR-06", "PR-05", "CI-04"]
    scope: ProductScope
    version: Text
    category_code: Text
    analysis_id: Text
    source_analysis_id: Text
    confidence: Literal["conditional"] = "conditional"
    headline: Text
    subjects: tuple[Text, ...]
    focus: Text
    sections: tuple[Section, ...]
    options: tuple[Section, ...]
    next_checks: tuple[Text, ...]
    follow_ups: tuple[Answer, ...]
    reply: Answer | None
    manager_report: Text
    evidence_paths: dict[Text, Text]
    record: dict[str, JsonValue] | None
    selection_hint: str = ""

    def text(self):
        return self.reply.answer if self.reply else self.manager_report + "\n\n" + self.selection_hint


def _trace(record, items):
    paths = {}
    for item in items:
        if not item.evidence_refs:
            raise RoutingError("缺少本题的依据。")
        for path in item.evidence_refs:
            if path in paths:
                continue
            if not path.startswith("/"):
                raise RoutingError("依据路径不正确。")
            value = record
            for token in path[1:].split("/"):
                key = token.replace("~1", "/").replace("~0", "~")
                if isinstance(value, list) and key.isdecimal() and int(key) < len(value):
                    value = value[int(key)]
                elif isinstance(value, dict) and key in value:
                    value = value[key]
                else:
                    raise RoutingError("未能在同款研究中找到引用的依据。")
            paths[path] = "/record" + path
    return paths


def present(full: Presentation, q, question, build, *, category_evidence=None):
    """A follow-up must bind both the original study and the selected focus."""
    draft = build(full, q.prompt)
    record = full.model_dump(mode="json")
    if category_evidence is not None:
        record["category"] = category_evidence
    paths = _trace(record, (*draft.sections, *draft.options, *draft.answers))
    analysis = canonical_hash([question, full.version, full.analysis_id, q.prompt, draft.model_dump(mode="json")])
    reply = None
    if q.follow_up:
        reply = next((a for a in draft.answers if a.question == q.follow_up.question), None)
        if q.version != full.version or q.follow_up.analysis_id != analysis or not reply:
            raise RoutingError("追问须沿用原问、机型、数据版本和分析编号。")
    report = "\n\n".join([draft.headline, *(s.label + "　" + s.body for s in draft.sections)])
    return ResearchBrief(
        question_id=question, scope=full.scope, version=full.version, category_code=full.scope.category_code,
        analysis_id=analysis, source_analysis_id=full.analysis_id, headline=draft.headline, focus=draft.focus,
        subjects=draft.subjects, sections=draft.sections, options=draft.options, next_checks=draft.checks,
        follow_ups=draft.answers, reply=reply, manager_report=report, evidence_paths=paths,
        record=record if q.with_evidence else None,
        selection_hint=selection_hint(draft.options, draft.checks, draft.answers) if q.plan and not reply else "")
