"""Bind expert readings to the exact authorised product extracts. No model calls on the server."""
import hashlib
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import Field

from .benefit_alignment import Proof, _paths, _proof
from .catalog import Digest, Record, Text, canonical_hash, require
from .sku_market import Observation
from .sku_trading import Rival

Kind = Literal["对手", "风险", "需求", "体验", "主推", "守住", "加分", "门槛", "激活", "补强", "组合", "专题", "行动", "定位"]
TOKEN = re.compile(r"P\d+")
PRODUCT = {"对手", "风险", "需求", "体验", "门槛", "补强", "专题", "行动", "定位"}
EDITORIAL = {"定位", "专题", "行动"}
UNSAFE_DEMO = re.compile(r"关窗|密闭|封闭厨房|堵住|封堵|泄[漏露]|明火|干烧|烟雾发生|有毒|易燃|短接|短路|点燃|断开保护|开机即自动|释放燃气|模拟漏气|遮挡风口|拆除保护|徒手触碰|故意过载")


class Entry(Record):
    kind: Kind
    title: Text
    judgment: Text
    action: Text
    refs: tuple[Text, ...] = Field(min_length=1)


class Brief(Record):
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
    return {k: [p.prominence, list(p.features), p.statement, list(dict.fromkeys(p.passages))]
            for k, p in mapping.items()}


def validate_entry(entry, claims):
    refs = set(entry.refs)
    require(refs <= claims.keys(), "引文不存在")
    sides = {ref.split(".")[0] for ref in refs}
    text = "".join((entry.title, entry.judgment, entry.action))
    require(not UNSAFE_DEMO.search(entry.action), "演示需改为核对现有测试证据")
    require(not re.search(r"[\n\r|<>]|P\d+[.]H|用户愿意付|独家|唯一一家|竞品均无|我品没有|我品不具备", text), "越界表述")
    require(set(TOKEN.findall(text)) <= sides, "点名机型缺该款引文")
    if entry.kind in PRODUCT:
        require(sides - {"P0"} and ("P0" in sides or entry.kind == "补强"), "缺少双边引文")
    else:
        require("P0" in sides, "缺少我品引文")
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
        require(any(k.startswith("P0.") and claims[k][0] == "核心" for k in refs), "缺少核心依据")
    return sides


def validate_rows(rows, claims):
    seen = set()
    for e in rows:
        sides = validate_entry(e, claims)
        if e.kind == "对手":
            peer, = sides - {"P0"}
            require(peer not in seen, "重复机型")
            seen.add(peer)
    reviewed = {r.refs for r in rows if r.kind == "专题"}
    featured = {r.refs[0] for r in rows if r.kind == "主推"}
    for row in rows:
        if row.kind in EDITORIAL:
            require(len(row.refs) == 2 and row.refs[0].startswith("P0."), "审阅依据不完整")
            require(any(r.kind in {"需求", "风险", "体验", "对手"} and r.refs[0] == row.refs[0] and
                        row.refs[1] in (r.refs[1:2] if r.kind == "对手" else r.refs[1:]) for r in rows),
                    "审阅未绑定已核对的双边依据")
            if row.kind == "行动":
                require(row.refs in reviewed, "行动缺少对应专题")
            if row.kind == "定位":
                require(row.refs[0] in featured, "定位与主推不一致")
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


def read_brief(key, mapping, context=None):
    # Only an operator-pinned local release can supply prose. No file path comes from the query.
    filename = os.environ.get("CATFORGE_SKU_BRIEFS")
    sha = os.environ.get("CATFORGE_SKU_BRIEFS_SHA256")
    if not filename or not sha:
        return None
    try:
        raw = Path(filename).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == sha, "简报版本不匹配")
        bundle = Bundle.model_validate_json(raw)
        item = bundle.items.get(key)
        if item and item.identity == key:
            if item.method == "choice-brief-v3":
                require(context and item.binding == canonical_hash(context), "产品比较依据已变更")
            else:
                require(not item.binding and not any(e.kind in EDITORIAL for e in item.rows), "旧版不得引入新审阅")
            validate_rows(item.rows, inputs(mapping))
            return item
    except (OSError, ValueError):
        return None
    return None


class Bundle(Record):
    items: dict[Digest, Brief]


class Decision(Record):
    kind: Kind
    title: Text
    judgment: Text
    action: Text
    subjects: tuple[Text, ...]
    evidence: tuple[Text, ...] = Field(min_length=1)
    confidence: Literal["conditional", "coverage"]


class Business(Record):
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
