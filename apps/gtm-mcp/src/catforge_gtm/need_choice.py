"""Wave 6. Trace an existing need through copy, hardware and assortment choices."""

from typing import Literal

from pydantic import Field, model_validator

from .benchmark import InstallationCondition
from .brief import Presentation, Writer, answer
from .campaign import CampaignBrief
from .catalog import Digest, ProductScope, Record, Text, require
from .conditions import Check, Limit
from .content_script import ScriptBrief
from .message_strategy import ClaimReview, MessageFocus
from .observations import CopyRevision
from .portfolio_plan_report import PortfolioPlanData


class Opening(Record):
    axis: Literal["宽", "深"]
    value: Limit
    unit: Literal["cm", "mm"]


class NeedChoice(Record):
    """Trade filters never change the manufacturer's statement or installation test."""
    market: Text | None = None
    brand: Text | None = None
    need: Text | None = Field(None, pattern=r"^(task|concern):[a-zA-Z0-9_./-]+$")
    band: Text | None = None
    week: Text | None = None
    weeks: int = Field(4, ge=1, le=13, strict=True)
    compare_week: Text | None = None
    opening: Opening | None = None
    campaign: CampaignBrief | None = None
    script: ScriptBrief | None = None

    @model_validator(mode="after")
    def consistent(self):
        require(not self.script or self.campaign and len(self.campaign.channels) == 1
                and self.script.channel == self.campaign.channels[0].channel, "脚本与宣传方案须使用同一渠道")
        require(self.market or not (self.brand or self.band or self.week or self.compare_week or self.weeks != 4),
                "请先给出要核全线的基础市场，再核档位、品牌或周次")
        return self


class Briefing(Record):
    choice: NeedChoice
    channel: Text | None
    focus_need: Text | None = None
    focus: MessageFocus | None = None
    conditions: tuple[InstallationCondition, ...] = ()


class Identity(Record):
    sku: Text
    model: Text
    brand: str | None
    node: Text


class CopyAudit(Record):
    revision: CopyRevision
    quoted: tuple[int, ...]
    qualified: tuple[int, ...]


class Current(Record):
    question_id: Literal["CS-01"] = "CS-01"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    product: Identity
    competitor: Identity | None
    claim: ClaimReview | None
    question: Text | None
    standard: Text | None
    prerequisites: tuple[Text, ...]
    task_keys: tuple[Text, ...]
    quotes: tuple[Text, ...]
    copies: tuple[CopyAudit, ...]
    checks: tuple[Check, ...]
    peer_checks: tuple[Check, ...]
    peer_nodes: tuple[Text, ...]
    campaign_binding: Digest | None
    script_binding: Digest | None


class EvidenceStep(Record):
    question_id: Literal["CS-01", "CS-02", "CS-03", "PI-01", "PI-02", "PI-03"]
    analysis_id: Digest | None
    version: Text
    channel: Text | None = None
    period: Text | None = None
    fact: Text
    limitation: Text
    reconsider: Text
    evidence_ids: tuple[Text, ...] = ()


class Trial(Record):
    band: Text
    value: Text
    field: Text
    standard: Text
    prerequisites: tuple[Text, ...]
    skus: tuple[Text, ...] = Field(min_length=2)
    models: tuple[Text, ...] = Field(min_length=2)
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    proof_sha256: Digest


class Supply(Record):
    need: Text
    label: Text
    brand: Text
    market: Text
    channel: Text
    weekly_version: Text
    current: tuple[Text, ...]
    previous: tuple[Text, ...]
    price_period: Text | None
    members: tuple[Text, ...]
    pending: tuple[Text, ...]
    alternatives: tuple[Text, ...]
    union: tuple[Text, ...]
    value_tests: tuple[Trial, ...]
    revenue: str | None
    units: str | None
    comparable: bool


class Decision(Record):
    method_version: Literal["1.0"] = "1.0"
    request: Briefing
    outcome: Literal["verify", "copy", "iterate", "supply", "prototype"]
    supply: Supply | None
    sources: tuple[EvidenceStep, ...]
    gaps: tuple[Text, ...]


class ChoiceData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    strategy: Current
    decision: Decision


class ChoiceReport(ChoiceData, Presentation):
    pass


class LineData(PortfolioPlanData):
    decision: Decision


class LineReport(LineData, Presentation):
    pass


LABEL = {"CS-01": "现款与表达", "PI-02": "改款试验", "PI-03": "其他现款", "PI-01": "新品补位",
         "CS-02": "宣传准备", "CS-03": "脚本核对"}


def report(data):
    writer = Writer()
    decision = data.decision
    refs = []
    for i, item in enumerate(decision.sources):
        detail = item.fact + item.limitation + item.reconsider
        refs.append(writer.add(LABEL[item.question_id], detail, f"/decision/sources/{i}", "本任务同版核对",
                               "conditional" if item.analysis_id else "coverage"))
    writer.gaps.extend(decision.gaps)
    proof = " ".join(x.fact for x in decision.sources[:2])
    missing = " ".join(x.limitation for x in decision.sources)
    reverse = " ".join(x.reconsider for x in decision.sources)
    require(max(map(len, (proof, missing, reverse))) <= 1200, "请缩小任务范围后核对原件")
    questions = (answer("哪里能证明现款能否承接？", proof, *refs[:2]),
                 answer("还缺哪些证据？", missing, *refs),
                 answer("什么条件下改变建议？", reverse, *refs))
    line = isinstance(data, LineData)
    subject = decision.supply.brand if line else data.strategy.product.model
    title = f"{subject} · 同一需求下的产品取舍"
    context = "产品原文不按成交渠道筛选。周成交不能证明在售或实际使用效果。"
    meta = writer.finish(data, title, context, "先复核会推翻首选方案的条件。", questions, decision.request)
    return (LineReport if line else ChoiceReport)(**data.model_dump(), **meta)
