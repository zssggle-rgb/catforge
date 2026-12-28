"""Public 1.3 DTOs. One checked report feeds structured and text clients."""
from typing import Generic, Literal, TypeVar

from pydantic import Field, model_validator

from .brief import Options
from .catalog import Record, Text, require
from .categories import CategoryInput, MonitorRequest
from .competition_graph import Dimension, QuestionId
from .impact import ImpactQuery
from .products import PairInput, ProductRequest


class Detail(Record):
    detail: Literal["brief", "full"] = "brief"
    analysis_id: Text | None = Field(None, max_length=80, description="同版展开请同时传 version 和原查询条件")


class Follow(Record):
    analysis_id: Text = Field(max_length=80)
    key: Literal["Q1", "Q2", "Q3"] | None = None
    question: Text | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def one_question(self):
        require(bool(self.key) != bool(self.question), "请选择序号或输入问题")
        return self


class Analysis(Detail, CategoryInput, Options):
    follow_up: Follow | None = None

    @model_validator(mode="after")
    def continuation(self):
        if self.follow_up:
            require(not self.analysis_id or self.analysis_id == self.follow_up.analysis_id, "分析编号不一致")
            require(self.follow_up.key or self.ai, "自由追问需要 ai=true")
        return self


class Monitor(MonitorRequest, Detail):
    weeks: int | None = Field(None, ge=1, le=52, strict=True)
    end_week: Text | None = Field(None, pattern=r"^\d{2}W\d{2}$")

    @model_validator(mode="after")
    def scope(self):
        require(not self.offset or (self.version and not self.product), "翻页需指定版本且不能限单款")
        if not self.category_code:
            require(not (self.product or self.channel or self.offset or self.weeks or self.end_week), "请指定品类")
            require(not self.version or self.analysis_id, "目录版本仅用于展开")
        return self


class Competition(Analysis, ImpactQuery):
    view: Literal["auto", "choices", "rankings", "both", "dynamics", "sku_report", "competition_profile"] = "auto"
    profile_dimension: Dimension | None = Field(None, description="仅取一个竞争业务问题，不与 question_id 同用")
    question_id: QuestionId | None = Field(None, description="仅限 competition_profile，默认 CR-06 完整竞争判断")
    peer_skus: tuple[Text, ...] | None = Field(None, min_length=1, max_length=10,
                                              description="单款竞品报告的指定竞品编码。省略则取授权跟踪榜。")
    channel: Text | None = Field(None, max_length=128)

    @model_validator(mode="after")
    def directions(self):
        require(self.competitor or self.view != "dynamics", "动态分析需要竞品")
        require(not self.channel or self.view in ("dynamics", "sku_report", "competition_profile"), "渠道仅适用于动态和单款竞品报告")
        require(not self.profile_dimension or (self.view == "competition_profile" and not self.question_id),
                "请在竞争画像中选择专家问题或业务维度之一")
        require(self.question_id is None or self.view == "competition_profile", "请在竞争画像中指定专家问题")
        require(self.view not in ("sku_report", "competition_profile") or (self.own and self.channel), "单款竞品报告需要我品与单一渠道")
        require(self.peer_skus is None or (self.view == "sku_report" and
                len(set(self.peer_skus)) == len(self.peer_skus) and all(len(s) <= 256 for s in self.peer_skus)),
                "请仅在单款竞品报告中指定不重复的竞品编码")
        return self


class Single(Analysis, ProductRequest):
    sibling: Text | None = Field(None, max_length=256)
    view: Literal["overview", "business_performance", "diagnosis"] = "overview"

    @model_validator(mode="after")
    def sibling_scope(self):
        require(not self.sibling or self.view != "business_performance", "量价只分析一款")
        return self


class Pair(Analysis, PairInput):
    view: Literal["overview", "competitive_comparison"] = "overview"


class Subject(Record):
    sku: Text
    model: Text
    brand: str | None
    role: Literal["own", "competitor", "sibling"]


class Scope(Record):
    category_code: Text | None
    channels: tuple[Text, ...] = ()
    weeks: tuple[Text, ...] = ()
    previous: tuple[Text, ...] = ()
    current: tuple[Text, ...] = ()
    signal: tuple[Text, ...] = ()
    last_week: Text | None = None


class Citation(Record):
    id: Text
    label: Text
    source_sha256: Text


class Sources(Record):
    weekly_version: Text | None
    evidence: tuple[Citation, ...]


class Grounded(Record):
    evidence_refs: tuple[Text, ...] = Field(min_length=1)


class Finding(Grounded):
    title: Text
    text: Text
    confidence: Literal["observed", "conditional", "coverage"] = "observed"


class Table(Record):
    columns: tuple[Text, ...] = Field(min_length=1)
    rows: tuple[tuple[str, ...], ...]

    @model_validator(mode="after")
    def column_count(self):
        require(all(len(row) == len(self.columns) for row in self.rows), "表格列数不符")
        return self


class Section(Grounded):
    title: Text
    body: Text | Literal[""]
    table: Table | None = None

    @model_validator(mode="after")
    def require_content(self):
        require(self.body or (self.table and any(cell.strip() for r in self.table.rows for cell in r)),
                "章节须有正文或表格内容")
        return self


class Question(Grounded):
    key: Literal["Q1", "Q2", "Q3"] | None = None
    question: Text
    answer: Text


class Report(Record):
    title: Text
    findings: tuple[Finding, ...]
    next_checks: tuple[Text, ...]
    sections: tuple[Section, ...] | None = None


Payload = TypeVar("Payload")


class Result(Record, Generic[Payload]):
    schema_version: Literal["1.3"] = "1.3"
    status: Literal["ok", "partial", "choose_model", "unavailable", "unsupported_view", "stale_analysis"]
    view: Text
    detail: Literal["brief", "full"]
    summary: Text
    version: Text | None = None
    category_code: Text | None = None
    field: Text | None = None
    requested: Text | None = None
    options: tuple[Subject, ...] | None = None
    analysis_id: Text | None = None
    subjects: tuple[Subject, ...] | None = None
    scope: Scope | None = None
    report: Report | None = None
    provenance: Sources | None = None
    data: Payload | None = None
    gaps: tuple[Text, ...] = ()
    follow_ups: tuple[Question, ...] = ()
    reply: Question | None = None
    generation: Literal["rules", "client_ai", "fallback"] | None = None

    @model_validator(mode="after")
    def grounded(self):
        if self.status not in ("ok", "partial"):
            require(not (self.report or self.data or self.reply or self.follow_ups), "非报告状态不得返回分析")
            return self
        require(self.report and self.provenance and self.scope and self.analysis_id, "缺少报告来源")
        refs = {e.id for e in self.provenance.evidence}
        require(len(refs) == len(self.provenance.evidence) and refs, "证据编号不完整")
        require((self.report.sections is not None) == (self.detail == "full"), "报告详略不一致")
        if self.follow_ups:
            require([q.key for q in self.follow_ups] == ["Q1", "Q2", "Q3"]
                    and len({q.question for q in self.follow_ups}) == 3, "追问不完整")
        for item in (*self.report.findings, *(self.report.sections or ()), *self.follow_ups, self.reply):
            if item:
                require(set(item.evidence_refs) <= refs, "未登记证据")
        return self

    def text(self):
        lines = [self.summary]
        if self.reply:
            lines.insert(0, self.reply.answer)
        if self.options:
            lines.extend(f"- {s.brand or ''} {s.model}（{s.sku}）" for s in self.options)
        if self.report:
            lines.insert(0, "## " + self.report.title)
            if self.scope.previous and self.scope.current:
                lines.append("成交对比　" + "–".join(self.scope.previous) + " → " + "–".join(self.scope.current))
            lines.extend(f"**{f.title}**　{f.text}" for f in self.report.findings if f.text not in self.summary)
            for s in self.report.sections or ():
                lines.append("### " + s.title)
                if s.body:
                    lines.append(s.body)
                if s.table:
                    def row(values):
                        return "| " + " | ".join(x.replace("|", r"\|").replace("\n", " ") for x in values) + " |"
                    lines.append("\n".join([row(s.table.columns), row(["---"] * len(s.table.columns)),
                                            *(row(r) for r in s.table.rows)]))
            lines.extend(self.gaps)
            if self.report.next_checks:
                lines.append("**下一步**　" + " ".join(self.report.next_checks))
        if self.follow_ups:
            lines.append("### 你可能还想问\n" + "\n".join(
                f"{i}. {q.question}" for i, q in enumerate(self.follow_ups, 1)))
        return "\n\n".join(lines)
