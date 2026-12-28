"""Validate a separate, channel-specific editorial review of the product and trading evidence."""
import re
from pydantic import Field
from pydantic_core import to_jsonable_python
from .catalog import Digest, Record, Text, canonical_hash, require


OPENING = ("核心判断", "重点风险", "传播取舍", "观察预警", "建议先做")
HEADINGS = (("主要竞品", "竞争角色与影响", "跟踪重点"), ("风险或预警", "对购买选择的影响", "应对措施"),
            ("选购问题", "本款与竞品的回应", "如何取舍"), ("竞争焦点", "双方差异及适用条件", "产品取舍"),
            ("投入顺序", "用户价值与竞争依据", "建议"), ("使用场景", "组合价值与竞品回应", "成立条件"),
            ("经营问题", "成交表现", "量价判断"), ("时点与责任", "行动依据", "行动与触发条件"))


class ImageEvidence(Record):
    """A reviewed product image is separate from the historical graph and weekly sales."""
    sku: Text
    name: Text
    mpc_id: int = Field(gt=0, strict=True)
    image_id: int = Field(gt=0, strict=True)
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    sha256: Digest
    observation: Text
    limit: Text


class ChapterSummary(Record):
    text: Text
    rows: tuple[int, ...] = Field(min_length=1)


class Desk(Record):
    binding: Digest
    instructions: Digest
    claims: Digest
    model: Text
    images: dict[Text, ImageEvidence] = Field(default_factory=dict)
    chapters: dict[Text, tuple[tuple[Text, Text, Text, tuple[Text, ...]], ...]]
    summaries: dict[Text, ChapterSummary] = Field(default_factory=dict)


def binding(study, identity, images=None):
    ledger = to_jsonable_python(study.price_volume_analysis)
    ledger["trades"].sort(key=lambda t: t["sku"])
    names = sorted((p.sku, p.name) for p in study.products)
    scope = to_jsonable_python(study.context)
    if scope:
        # The programme independently reads and displays these after the editorial review.
        scope.pop("growing_range", None)
    parts = [identity, study.graph_version, study.board_version, names, ledger, scope]
    if images:
        parts.append(to_jsonable_python(images))
    return canonical_hash(parts)


def references(study, facts, prepared):
    product, *rivals = study.products
    keys = {f"P{i}": p.sku for i, p in enumerate([product, *sorted(rivals, key=lambda v: v.sku)])}
    if study.context:
        keys.update({f"X{i+1}": a.sku for i, a in enumerate(study.context.alternatives)})
    for ref, proof in facts.items():
        if prepared:
            require(ref.partition(".")[0] in keys, "未知机型")
            keys[ref] = ref
            continue
        require(keys.get(ref.partition(".")[0]) == proof.sku, "引文与审阅机型不符")
        keys[ref] = canonical_hash(to_jsonable_python(proof))[:20]
    return keys


def validate_desk(desk, study, identity, facts, unsafe, *, prepared=False):
    require(desk.binding == binding(study, identity, desk.images), "成交、型号或比较范围已变化")
    from .sku_brief import inputs
    require(desk.claims == canonical_hash(facts if prepared else inputs(facts)), "送审原句与当前证据不同")
    rows = desk.chapters
    require(set(rows) == set("012345678") and all(rows.values()), "业务审阅章节不全")
    require(tuple(r[0] for r in rows["0"]) == OPENING, "首屏决策缺项")
    if desk.summaries:
        require(set(desk.summaries) == set(rows) - {"0"}, "八章小结不全")
        require(len({s.text.strip() for s in desk.summaries.values()}) == 8, "章节小结重复")
        for chapter, summary in desk.summaries.items():
            group = rows[chapter]
            cited = set(summary.rows)
            require(len(cited) == len(summary.rows) and len(cited) >= min(2, len(group))
                    and min(cited) >= 1 and max(cited) <= len(group), "小结须引用本章有效明细")
            require(not any(summary.text.strip() in (a, b, c, a + "　" + b.rstrip("。") + "。" + c)
                            for a, b, c, _ in group), "小结不能照搬单行明细")
            require(not re.search(r"[\n\r<>|]|\bP\d+\.H\d+|用户愿意付|转单率|竞品均无|保证安全", summary.text)
                    and not unsafe.search(summary.text), "章节小结含越界表述")
    keys = references(study, facts, prepared)
    peers = {k for k in keys if k.startswith("P") and k != "P0" and "." not in k}
    products = {p.sku: p.name for p in study.products}
    if study.context:
        products.update({t.sku: t.name for t in study.context.alternatives})
    seen = set()
    for ref, item in desk.images.items():
        owner = ref.partition(".")[0]
        require(ref == f"{owner}.I{item.image_id}" and owner.startswith(("P", "X"))
                and keys.get(owner) == item.sku and products.get(item.sku) == item.name
                and item.image_id not in seen, "补充图片不属于本款或对手")
        seen.add(item.image_id)
        keys[ref] = item.sha256
    tracked = set()
    for chapter, group in rows.items():
        for title, verdict, decision, refs in group:
            text = title + verdict + decision
            require(refs and set(refs) <= keys.keys(), "审阅引用错款或越界")
            require(not re.search(r"[\n\r<>|]|\bP\d+\.H\d+|用户愿意付|转单率|竞品均无|保证安全", text)
                    and not unsafe.search(decision), "审阅含越界表述或风险操作")
            codes = {ref.partition(".")[0] for ref in refs}
            if chapter == "1":
                tracked.update(codes & peers)
            if chapter == "6":
                own = {k for k in refs if k in facts and k.startswith("P0.")
                       and (facts[k][0] if prepared else facts[k].prominence) != "仅比较"}
                partners = {k.partition(".")[0] for k in refs if k in facts and k.partition(".")[0] in peers}
                require(own and partners, "组合缺少本款或对手原句")
    require(tracked == peers, "跟踪对象未覆盖指定对手")
    return keys


def apply_desk(doc, x, desk, keys):
    """The original machine analyses remain available separately, including explicit data gaps."""
    chapters = desk.chapters
    sources = ("G", "T", "C", doc.cite("D", "逐条业务判断及其产品、原句与成交依据", [desk, keys]))
    def prose(line):
        return line[1].rstrip("。") + "。" + line[2]
    doc.summary = prose(chapters["0"][0])
    doc.findings.clear()
    doc.questions.clear()
    for row in chapters["0"][1:]:
        doc.add(row[0], prose(row), *sources, confidence="conditional")
    titles = [s.title for s in doc.sections]
    doc.sections.clear()
    for i, (title, columns) in enumerate(zip(titles, HEADINGS, strict=True), 1):
        group = chapters[str(i)]
        # Keep every comparison in its table, including the first and only row.
        overview = desk.summaries.get(str(i))
        doc.section(title, overview.text if overview else "", sources, columns, [line[:3] for line in group])
    doc.ask("本期要不要跟价？", prose(chapters["7"][0]), *sources)
    doc.ask("应当跟踪哪些变化？", prose(chapters["0"][3]), *sources)
    doc.ask("首屏先演示什么？", prose(chapters["0"][2]), *sources)
    doc.details["sku_report"] = x.model_copy(update={
        "risks": tuple(prose(r) for r in chapters["2"]), "alerts": (prose(chapters["0"][3]),),
        "recommendations": tuple(prose(r) for r in chapters["8"])})
