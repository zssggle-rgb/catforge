"""Bind expert readings to the exact authorised product extracts. No model calls on the server."""
import hashlib
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import Field

from .benefit_alignment import Proof, _paths, _proof
from .benefit_rules import DENIAL, HYGIENE
from .catalog import Digest, Record, Text, canonical_hash, require
from .sku_desk import Desk
from .sku_market import Observation
from .sku_trading import Rival

Kind = Literal["对手", "风险", "需求", "体验", "主推", "守住", "加分", "门槛", "激活", "补强", "组合", "专题", "行动", "定位", "取舍", "范围", "条件核对"]
TOKEN = re.compile(r"P\d+")
PRODUCT = {"对手", "风险", "需求", "体验", "门槛", "补强", "专题", "行动", "定位", "取舍", "条件核对"}
EDITORIAL = {"定位", "专题", "行动", "取舍"}
UNSAFE_DEMO = re.compile(r"关窗|密闭|封闭厨房|堵住|封堵|泄[漏露]|明火|干烧|烟雾发生|有毒|易燃|短接|短路|点燃|断开保护|开机即自动|释放燃气|模拟漏气|遮挡风口|拆除保护|徒手触碰|故意过载")


class Quote(Record):
    """Aligned with refs/evidence. Index into Proof.passages and Proof.quotes, then offset in characters."""
    passage_index: int = Field(ge=0, strict=True)
    start: int = Field(ge=0, strict=True)
    text: Text = Field(min_length=4)


class Entry(Record):
    kind: Kind
    title: Text
    judgment: Text
    action: Text
    refs: tuple[Text, ...] = Field(min_length=1)
    quotes: tuple[Quote, ...] = ()
    # Historical experience rows may include extra observations from the alignment pass alone.
    paired_experience: bool = Field(default=False, strict=True)


class Brief(Record):
    desk: Desk | None = None
    binding: Digest | None = None
    method: Literal["choice-brief-v2", "choice-brief-v3"] = "choice-brief-v2"
    identity: Digest
    model: Text
    instructions: Digest
    review: Digest
    rows: tuple[Entry, ...] = Field(min_length=1)


def materials(snap, products):
    """Peer order is immaterial. No prices, ranks, account, internal SKU or customer IDs in model input."""
    own, *others = products
    mapping = {}
    for i, p in enumerate([own, *sorted(others, key=lambda item: item.sku)]):
        for h, rank, statement, rows in _paths(snap.category_pack, p.sku):
            mapping[f"P{i}.{h}"] = _proof(p.sku, h, rank, statement, rows, "原句")
    evidence = {key: proof.model_dump(mode="json") for key, proof in mapping.items()}
    identity = canonical_hash(["choice-brief-v2", snap.scope.project_id, snap.scope.source_id,
                               snap.scope.instance, snap.scope.category_code, snap.category_pack.edition,
                               own.sku, sorted(p.sku for p in others), evidence])
    return identity, mapping


def inputs(mapping: dict[str, Proof]):
    # Preserve source positions even when two different slots have identical copy.
    return {k: [p.prominence, list(p.features), p.statement, list(p.passages)]
            for k, p in mapping.items()}


def locate_quote(passages, text):
    """Accept a precise selection, or infer one only for unambiguous legacy string answers."""
    if not isinstance(text, str):
        try:
            quote = Quote.model_validate(text)
        except ValueError:
            raise ValueError("引文字段格式不符") from None
        _quote_scope(passages, quote)
        return quote
    require(len(text.strip()) >= 4, "引文过短")
    found = None
    for i, passage in enumerate(passages):
        start = passage.find(text)
        if start < 0:
            continue
        require(found is None and start == passage.rfind(text), "引文有多个出处，请延长引文")
        found = Quote(passage_index=i, start=start, text=text)
    require(found is not None, "引文错款或改写")
    return found


def compatible_modes(left, right):
    def modes(text):
        return set(re.findall(r"仅(?:在|限)?([^，。；、\s]{1,10}模式)", text))
    a, b = modes(left), modes(right)
    return not (a and b and a.isdisjoint(b))


def _quote_scope(passages, quote):
    require(len(quote.text.strip()) >= 4 and 0 <= quote.passage_index < len(passages), "引文定位不符")
    passage = passages[quote.passage_index]
    require(quote.start >= 0 and passage.startswith(quote.text, quote.start), "引文错款或定位不符")
    # Qualifiers and objects may precede the quoted words. Do not borrow them from a different sentence.
    before = re.split(r"[。；;！？\n]", passage[:quote.start])[-1]
    after = re.split(r"[。；;！？\n]", passage[quote.start + len(quote.text):], maxsplit=1)[0]
    sentence = before + quote.text + after
    require(not DENIAL.search(sentence), "引文含否定、疑问或其他机型")
    return sentence


def _validate_quotes(entry, claims):
    require(len(entry.refs) == len(entry.quotes) == 2 and entry.refs[0].startswith("P0."), "审阅依据不完整")
    left, right = (_quote_scope(claims[k][3], q) for k, q in zip(entry.refs, entry.quotes, strict=True))
    require(compatible_modes(left, right), "引文适用模式互斥")
    a, b = ({label for label, pattern in HYGIENE if re.search(pattern, s)} for s in (left, right))
    require(not (a and b and a.isdisjoint(b)), "引文作用对象不同")


def comparison_pairs(rows):
    """Only primary rival references and independently paired experiences can support a review."""
    pairs = {}
    for row in rows:
        if row.kind not in {"需求", "风险", "对手"} and not (row.kind == "体验" and row.paired_experience):
            continue
        anchor = row.refs[0]
        for ref in row.refs[1:2] if row.kind == "对手" else row.refs[1:]:
            if anchor.startswith("P0.") and not ref.startswith("P0."):
                pairs.setdefault(anchor, set()).add(ref)
    return {k: sorted(v) for k, v in sorted(pairs.items())}


def review_agenda(rows):
    return {k: next((r.refs[0] for r in rows if r.kind == k and (k != "体验" or r.paired_experience)), None)
            for k in ("主推", "守住", "体验")}


def validate_topic(row, topics):
    if row.kind == "行动":
        require(row.refs in topics, "行动缺少对应专题")
    if row.kind in {"行动", "定位"} and row.refs in topics:
        require(row.quotes == topics[row.refs], "审阅引文与专题不一致")


def validate_review(entry, pairs, agenda, seen):
    a, b = entry.refs
    require(b in pairs.get(a, ()), "未经双读确认的配对")
    if entry.kind == "取舍":
        require(entry.refs not in seen, "重复反例")
        seen.add(entry.refs)
        return
    require(entry.kind != "定位" or a == agenda["主推"], "定位与主推不一致")
    require(a in agenda.values(), "未选中的主题")
    key = (entry.kind, a)
    require(key not in seen and entry.action not in seen and entry.judgment not in seen, "重复观点")
    seen.update((key, entry.action, entry.judgment))


def validate_entry(entry, claims):
    refs = set(entry.refs)
    require(refs <= claims.keys(), "引文不存在")
    require(not entry.paired_experience or entry.kind == "体验", "双读体验标记错位")
    sides = {ref.split(".")[0] for ref in refs}
    text = "".join((entry.title, entry.judgment, entry.action))
    require(not UNSAFE_DEMO.search(entry.action), "演示需改为核对现有测试证据")
    require(not re.search(r"[\n\r|<>]|P\d+[.]H|用户愿意付|独家|唯一一家|竞品均无|我品没有|我品不具备", text), "越界表述")
    require(set(TOKEN.findall(text)) <= sides, "点名机型缺该款引文")
    if entry.kind == "范围":
        require(len(refs) == 1 and not entry.quotes, "范围提示须绑定一条冲突来源")
        return sides
    if entry.kind in PRODUCT:
        require(sides - {"P0"} and ("P0" in sides or entry.kind == "补强"), "缺少双边引文")
    else:
        require("P0" in sides, "缺少我品引文")
    if entry.kind == "条件核对":
        require(entry.refs[0].startswith("P0.") and claims[entry.refs[0]][0] == "仅比较",
                "条件核对须绑定仅供对照的本款材料")
    if entry.kind == "对手":
        require(len(sides) == 2, "一条角色只对一款")
    if entry.kind in ("主推", "守住", "组合", "加分", "激活"):
        require(any(k.startswith("P0.") and claims[k][0] != "仅比较" for k in refs), "仅比较不可主推")
    if entry.kind == "门槛":
        require(len(sides) >= 3, "单个对手不能代表门槛")
    if entry.kind == "组合":
        require(len(sides) == 2, "组合须对照同一款竞品")
    if entry.kind in EDITORIAL:
        require(len(sides) == 2 and not UNSAFE_DEMO.search(text), "专题须逐款且安全")
        require(not re.search(r"\d|销量|售价|均价|支付意愿|转单|独有|全面领先|实测|缺失|均无|未配备|[A-Z]\d",
                              TOKEN.sub("", text)), "业务审阅不得外推或复述数字")
        if entry.kind == "取舍":
            require(claims[entry.refs[0]][0] != "仅比较", "仅比较不得形成选购主张")
        else:
            require(any(k.startswith("P0.") and claims[k][0] == "核心" for k in refs), "缺少核心依据")
        _validate_quotes(entry, claims)
    else:
        require(not entry.quotes, "基础行不得附加审阅引文")
    return sides


def validate_rows(rows, claims):
    seen = set()
    topics = {r.refs: r.quotes for r in rows if r.kind == "专题"}
    pairs = comparison_pairs(rows)
    agenda = review_agenda(rows)
    reviewed = set()
    for e in rows:
        validate_topic(e, topics)
        sides = validate_entry(e, claims)
        if e.kind == "对手":
            peer, = sides - {"P0"}
            require(peer not in seen, "重复机型")
            seen.add(peer)
        if e.kind in EDITORIAL:
            validate_review(e, pairs, agenda, reviewed)
    return seen


def direct_pairs(study, item, matches, origin, target):
    """Link only supported outcomes to their anonymous purchase reasons."""
    proof = study.evidence_index
    pairs = set()
    for unit, match in zip(item.core, matches, strict=True):
        if unit.level != "结果" or match.state not in ("主打", "具备"):
            continue
        for left in unit.evidence:
            for right in match.evidence:
                a, b = proof[left], proof[right]
                if b.basis in ("原句", "图谱解释") and set(a.conditions) <= set(b.conditions):
                    pairs.add((origin + "." + a.reason, target + "." + b.reason, unit.label))
    return sorted(pairs)


def product_context(study):
    """Product comparisons only. No commercial indicators, IDs or ranks."""
    own, *others = study.products
    links = {r.sku: r for r in study.competitor_roles}
    result = {}
    for i, p in enumerate([own, *sorted(others, key=lambda item: item.sku)]):
        specs = study.context.specifications.get(p.sku, ()) if study.context else ()
        specs = [s for s in specs if not re.search(r"型号|品牌|条码|价格|售价|单价|销售额|销量|sku|model|brand|price",
                                                s.field + s.label, re.I)]
        data = {"参数": [[s.label, s.display(), s.boundary] for s in specs],
                "操作": [o.label for o in p.operations],
                "核心": [[c.label, list(c.conditions)] for c in p.core]}
        if i:
            link = links[p.sku]
            data["本款已回应"] = direct_pairs(study, p, link.reverse, f"P{i}", "P0")
            data["竞品已回应"] = direct_pairs(study, own, link.forward, "P0", f"P{i}")
            for name, path in (("正向", link.forward), ("反向", link.reverse)):
                data[name] = [[m.label, m.state, list(m.conditions)] for m in path]
        result[f"P{i}"] = data
    return result


class Bundle(Record):
    items: dict[Digest, Brief]

    def resolve(self, key, mapping, context=None):
        item = self.items.get(key)
        require(item and item.identity == key, "指定专家包未命中当前产品组")
        if item.method == "choice-brief-v3":
            require(context and item.binding == canonical_hash(context), "产品比较依据已变更")
        else:
            require(not item.desk and not item.binding and not any(e.kind in EDITORIAL for e in item.rows), "旧版不得引入新审阅")
        validate_rows(item.rows, inputs(mapping))
        return item


def pinned_bundle():
    """Only a completely unconfigured process is a no-bundle replay."""
    filename = os.environ.get("CATFORGE_SKU_BRIEFS")
    sha = os.environ.get("CATFORGE_SKU_BRIEFS_SHA256")
    if filename is None and sha is None:
        return None
    require(filename and sha, "指定专家包需同时配置文件与摘要")
    try:
        raw = Path(filename).read_bytes()
    except OSError:
        raise ValueError("指定专家包不可读") from None
    require(hashlib.sha256(raw).hexdigest() == sha, "简报版本不匹配")
    try:
        return Bundle.model_validate_json(raw)
    except ValueError:
        raise ValueError("指定专家包格式不符") from None


def read_brief(key, mapping, context=None):
    # The public report may fall back to facts. Offline acceptance pins and resolves separately.
    try:
        bundle = pinned_bundle()
        return bundle.resolve(key, mapping, context) if bundle else None
    except ValueError:
        return None


class Decision(Record):
    kind: Kind
    title: Text
    judgment: Text
    action: Text
    subjects: tuple[Text, ...]
    evidence: tuple[Text, ...] = Field(min_length=1)
    quotes: tuple[Quote, ...] = ()
    paired_experience: bool = Field(default=False, strict=True)
    confidence: Literal["conditional", "coverage"]


class Business(Record):
    desk: Desk | None = None
    desk_references: dict[Text, Text] | None = None
    rivals: tuple[Rival, ...] = ()
    method: Literal["sku-business-v2", "sku-business-v3"] = "sku-business-v2"
    identity: Digest
    model: Text | None
    instructions: Digest | None
    review: Digest | None
    assessment: dict[Text, Literal["有依据", "局部", "缺依据"]]
    decisions: tuple[Decision, ...]
    market: tuple[Observation, ...]
    price_action: Text
    trading: Text
