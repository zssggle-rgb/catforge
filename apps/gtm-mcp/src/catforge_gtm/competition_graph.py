"""Read-only, scoped expert knowledge linked to authorized SKU and evidence nodes."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .catalog import Digest, Record, Text, require

# Labels are part of the product contract. A role edge targets one named SKU.
# Evidence from another product does not by itself imply a substitution edge.
FIELDS = {
    "family": "适用家庭", "conflict": "竞争焦点", "advantage": "主推理由", "loss": "主要失单风险",
    "choice": "本期优先事项", "priority": "优先补强", "defer": "暂缓投入",
    "roles": "对手 竞争角色 关注理由", "switch": "对手 改选条件",
    "risks": "主题 选购问题 本款表现 竞品表现 改选条件",
    "value": "高价值卖点 用户所得 竞争边界", "essential": "门槛卖点 同档共同能力 主推局限",
    "latent": "待激活卖点 用户所得", "gaps": "补强类别 卖点 差距",
    "demonstration": "展示方式", "remedy": "改进建议", "response": "应对措施",
    "weights": "家庭需求 首要购买理由 其次看什么 价值有限的卖点", "topic": "核心问题 竞争判断",
    "reasoning": "比较条件 选择依据", "combination": "组合利益 使用过程和替代选择 组合价值的限制",
    "weekly_pattern": "对手 量价关系 出现周次", "peak_check": "对手 扣除集中成交周后的判断",
    "rivals": "对手 竞争变化", "others": "对手 跟踪理由", "price": "价格取舍 适用条件",
    "actions": "业务重点 下一步行动 何时调整", "watch": "重点预警 观察信号",
}

# A report row can contain a comparison or alert AND a recommendation.
# Keep them linked but let a product expert consume the former without the latter.
ACTION_FOR = {"latent": "demonstration", "gaps": "remedy", "watch": "response"}
LAYERS = {
    "fit": ("family", "weights"),
    "comparison": ("conflict", "advantage", "loss", "roles", "risks", "value", "essential", "latent",
                   "gaps", "topic", "reasoning", "combination", "switch"),
    "market": ("rivals", "others", "price", "weekly_pattern", "peak_check", "watch"),
    "action": ("choice", "priority", "defer", "actions", *ACTION_FOR.values()),
}
LAYER = {kind: layer for layer, kinds in LAYERS.items() for kind in kinds}

Dimension = Literal["landscape", "tradeoffs", "value", "strength", "market", "watch"]
PURPOSE = {
    "landscape": "谁是首要成交对手，谁最能挑战主推理由，分别为什么？",
    "tradeoffs": "哪些具体选购要求会让顾客放弃本款或改选竞品？",
    "value": "哪些卖点值得主推、必须具备、尚未讲清或需要补强？",
    "strength": "不同家庭怎样取舍，哪些组合值得加价，在什么条件下失去优势？",
    "market": "量价变化集中在哪里，哪些成交表现支持或削弱调价理由？",
    "watch": "哪些信号会改变判断，应该先做什么、暂缓什么、何时重评？",
}
DIMENSIONS = {
    "landscape": "conflict roles",
    "tradeoffs": "loss risks",
    "value": "advantage value essential latent demonstration gaps remedy",
    "strength": "family weights topic reasoning combination switch",
    "market": "price weekly_pattern peak_check rivals others",
    "watch": "choice priority defer actions watch response",
}
DIMENSION = {k: d for d, kinds in DIMENSIONS.items() for k in kinds.split()}

QuestionId = Literal["PR-05", "PR-06", "CI-04", "CI-05", "CR-05", "CR-06", "CR-07", "BA-06",
                     "PI-01", "PI-02", "PS-01", "CS-01", "CS-02", "CS-03"]

# Each question consumes just its own inputs. Only CR-06 asks for the whole comparison.
SLICES = {
    "PR-05": "advantage family value combination essential",
    "PR-06": "advantage loss roles switch risks value essential gaps combination",
    "CI-04": "family weights risks value combination",
    "CI-05": "family weights switch risks loss",
    "CR-05": "roles others",
    "CR-06": "conflict family advantage loss choice roles risks value essential latent demonstration gaps remedy "
             "weights topic reasoning combination switch rivals others price weekly_pattern peak_check actions watch response priority defer",
    "CR-07": "watch response roles weekly_pattern peak_check rivals others loss",
    "BA-06": "loss roles switch rivals price weekly_pattern peak_check watch",
    "PI-01": "family risks gaps weights combination",
    "PI-02": "priority defer gaps remedy value essential weights combination",
    "PS-01": "price weekly_pattern peak_check switch topic roles rivals others watch response",
    "CS-01": "value weights essential latent demonstration combination topic",
    "CS-02": "family weights value latent demonstration risks",
    "CS-03": "latent demonstration value family combination essential",
}

ANSWERS = {
    "PR-05": "value", "PR-06": "tradeoffs value", "CI-04": "strength", "CI-05": "tradeoffs strength",
    "CR-05": "landscape", "CR-06": " ".join(PURPOSE), "CR-07": "landscape market watch",
    "BA-06": "landscape market", "PI-01": "tradeoffs strength", "PI-02": "tradeoffs value watch",
    "PS-01": "strength market", "CS-01": "value strength", "CS-02": "strength", "CS-03": "value",
}

LABELS = {
    "PR-05": "主推价值与适用条件", "PR-06": "相对优势与短板", "CI-04": "适用家庭与选购问题",
    "CI-05": "购买理由分析，尚需真实购买反馈", "CR-05": "本次对比中的竞品角色", "CR-06": "核心竞争判断",
    "CR-07": "需要跟踪的竞争变化", "BA-06": "经营变化中需核对的竞争因素", "PI-01": "现有方案的不足",
    "PI-02": "迭代优先级与保留理由", "PS-01": "竞品价格参照与调整条件", "CS-01": "卖点主次与竞争边界",
    "CS-02": "目标家庭与传播内容", "CS-03": "展示重点与承诺边界",
}


class EvidenceLink(Record):
    sku: Text | None  # None denotes the common trading panel.
    digest: Digest


class Element(Record):
    dimension: Dimension
    layer: Literal["fit", "comparison", "market", "action"]
    source_row: Text
    kind: Text
    fields: dict[Text, Text]
    target_sku: Text | None = None
    supported_by: tuple[EvidenceLink, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_links(self):
        require(DIMENSION.get(self.kind) == self.dimension, "判断业务问题不符")
        require(LAYER.get(self.kind) == self.layer, "判断层级不符")
        require(self.kind in FIELDS and set(self.fields) == set(FIELDS[self.kind].split()), "竞争判断字段不符")
        require(bool(self.target_sku) == ("对手" in self.fields), "对手关系未绑定")
        require(not self.target_sku or self.target_sku in {e.sku for e in self.supported_by}, "缺少对手依据")
        return self

    def line(self):
        return "　".join(self.fields[k] for k in FIELDS[self.kind].split())


class Context(Record):
    category_code: Text
    own: Text
    channel: Text
    version: Text
    graph_version: Text
    board_version: Text | None
    weeks: tuple[Text, ...] = Field(min_length=8, max_length=8)
    primary: Text
    challenge: Text
    weekly: Text | None
    peers: tuple[Text, ...]
    alternatives: tuple[Text, ...]
    source: Digest
    decision: Digest

    @model_validator(mode="after")
    def validate_context(self):
        pool = (*self.peers, *self.alternatives)
        require(len(set(self.weeks)) == 8 and len(set(pool)) == len(pool) and self.own not in pool, "竞争范围重复")
        require(self.primary in self.peers and self.challenge in pool and
                (self.weekly is None or self.weekly in self.peers), "参照对象越界")
        return self


class Answer(Record):
    dimension: Dimension
    purpose: Text
    conclusion: Text
    explanation: Text
    supported_by: tuple[EvidenceLink, ...] = Field(min_length=1)


class Chapter(Record):
    title: Text
    body: Text


class Projection(Record):
    context: Context
    question: QuestionId
    answers: tuple[Answer, ...] = ()
    chapters: tuple[Chapter, ...] = ()
    elements: tuple[Element, ...]


class Profile(Record):
    schema_id: Literal["sku-competition-graph-v1"]
    project_id: Text | None
    answers: tuple[Answer, ...]
    context: Context
    elements: tuple[Element, ...]

    @model_validator(mode="after")
    def integrity(self):
        c = self.context
        pool = {c.own, *c.peers, *c.alternatives}
        require([a.dimension for a in self.answers] == list(PURPOSE)
                and all(a.purpose == PURPOSE[a.dimension] for a in self.answers), "竞争画像六项业务问题不完整")
        require(all(e.sku is None or e.sku in pool for row in (*self.elements, *self.answers) for e in row.supported_by),
                "竞争依据超出本次对比范围")
        for kind, skus in (("roles", c.peers), ("switch", c.peers), ("others", c.alternatives)):
            require(sorted(r.target_sku for r in self.elements if r.kind == kind) == sorted(skus), "竞品角色遗漏或重复")
        require(all(r.target_sku in c.peers for r in self.elements if r.kind == "rivals"), "交易对象越界")
        require(all(r.target_sku == c.weekly for r in self.elements if r.kind in {"weekly_pattern", "peak_check"}),
                "周度参照对象错位")
        links = {(r.source_row, r.kind) for r in self.elements}
        require(len(links) == len(self.elements), "重复的判断节点")
        for kind, action in ACTION_FOR.items():
            require({r for r, k in links if k == kind} == {r for r, k in links if k == action}, "行动与判断错位")
        require({r.kind for r in self.elements} >= (FIELDS.keys() - {"essential", "latent", "demonstration",
                                                                   "rivals", "others", "weekly_pattern", "peak_check"}),
                "竞争画像不完整")
        return self

    def select(self, question: QuestionId, dimension: Dimension | None = None) -> Projection:
        topics = DIMENSIONS[dimension] if dimension else SLICES[question]
        groups = {name: [] for name in topics.split()}
        for row in self.elements:
            if row.kind in groups:
                groups[row.kind].append(row)
        dimensions = {dimension} if dimension else ANSWERS[question].split()
        return Projection(context=self.context, question=question,
                          answers=tuple(a for a in self.answers if a.dimension in dimensions),
                          elements=tuple(row for group in groups.values() for row in group))


class Publication(Record):
    profile: Profile
    chapters: tuple[Chapter, ...] = Field(min_length=6, max_length=6)


class Entry(Record):
    category_code: Text
    own: Text
    channel: Text
    sha256: Digest

    def key(self):
        return self.category_code, self.own, self.channel


class Registry(Record):
    schema_id: Literal["sku-competition-index-v1"]
    project_id: Text
    entries: tuple[Entry, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique(self):
        require(len({r.key() for r in self.entries}) == len(self.entries), "同一款同渠道只能发布一个版本")
        return self


def lookup(snap, own, channel, question: QuestionId, dimension: Dimension | None = None):
    """No fallback to another channel, panel, tenant or older release."""
    from .category_pack import _pin
    from .release import checked

    grant, pack = snap.catalog.grant, snap.category_pack
    if not (pack and snap.weekly_edition and grant.evidence and own in grant.own and channel):
        return None
    pin = _pin("CATFORGE_COMPETITION_INDEX")
    if not pin:
        return None
    index = Registry.model_validate_json(checked(pin.path, pin.sha256))
    if index.project_id != snap.scope.project_id:
        return None
    key = snap.scope.category_code, own, channel
    entry = next((r for r in index.entries if r.key() == key), None)
    if not entry:
        return None
    item = Publication.model_validate_json(checked(pin.path.parent / (entry.sha256 + ".json"), entry.sha256))
    profile = item.profile
    c = profile.context
    if (profile.project_id != index.project_id or (c.category_code, c.own, c.channel) != key
            or c.version != snap.version or c.graph_version != pack.edition or c.board_version != pack.board_digest
            or c.weeks != tuple(snap.weekly_edition.weeks[-8:]) or own not in pack.cards
            or not set(c.peers + c.alternatives) <= grant.competitors & pack.cards.keys()):
        return None
    snap.check_current()
    result = profile.select(question, dimension)
    if question == "CR-06" and not dimension:
        return result.model_copy(update={"chapters": item.chapters})
    return result
