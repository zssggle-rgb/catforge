"""PR-05. Project the product side of a verified T2 snapshot, without model calls."""

import re
from collections import defaultdict
from typing import Literal

from .catalog import Material, Product, ProductScope, Record, Selector, Text, known, require
from .knowledge import Knowledge, ParameterInfo, ReadResult, read_products
from .release import Snapshot
from .semantic import Definition, Edition

CORE = "本款价值主张"
SUPPORT = "支撑与配套卖点"
COOLING_ONLY = "本款登记为单冷空调，仅按制冷用途比较。"
HEATING_COPY = re.compile("冷暖|冷[、和与/]?热|暖风|供暖|取暖|制热|暖房|升温供热|辅热|送暖")


class Quote(Record):
    evidence_id: Text
    excerpt: Text


class Specification(Record):
    material: Material
    definition: ParameterInfo
    caution: str | None = None


class SellingPoint(Record):
    code: Text
    node: Text
    name: Text
    statement: str | None
    interpretation: str | None
    evidence_scope: Literal["manufacturer_only", "linked_parameters", "check_parameters"]
    quotes: tuple[Quote, ...]
    specifications: tuple[Specification, ...]


class Benefit(Record):
    code: Text
    node: Text
    role: Literal["本款价值主张", "支撑与配套卖点"]
    section: Literal["core", "support", "endorsement"]
    benefit: Text
    point_codes: tuple[Text, ...]


class ProductDefinition(Record):
    question_id: Literal["PR-05"] = "PR-05"
    profile_type: Literal["product_definition"] = "product_definition"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    editions: dict[str, Edition]
    product: Product
    positioning: tuple[Material, ...]
    groups: tuple[Benefit, ...]
    points: dict[str, SellingPoint]
    ungrouped: tuple[Text, ...]
    originals: tuple[Material, ...]
    gaps: tuple[Text, ...]
    status: Literal["ok", "partial", "unavailable"]


def _order(d: Definition):
    # M2 precedes M10. The original selling point order inside each group is preserved.
    prefix, number = re.fullmatch(r"(.*?)([0-9]*)", d.code, re.S).groups()
    return prefix, int(number or "0"), d.code


def _specification(material, info, title, excerpts=()):
    """Flag scope checks, never decide that a capability is present or absent."""
    value, label = known(material.value), info.label
    caution = None
    if value is None:
        caution = f"「{title}」的关联配置未登记有效值。"
    elif info.status != "已确认" or not label:
        if not label or label.startswith("待核字段"):
            caution = f"「{title}」关联的配置含义和单位待核，仅按厂家描述展示。"
        elif info.boundary and "单位" in info.boundary:
            caution = f"{label}的单位和统计口径待核，暂不换算或比较。"
        else:
            caution = f"「{title}」关联的{label}分类口径待核。"
    elif label == "颜色":
        conflict = next((text for text in (title, *excerpts) if str(value) not in text
                         and re.search("[白灰黑银金蓝红绿粉][^，。；、]{0,4}面板", text)), None)
        if conflict:
            caution = f"厂家写「{conflict}」，登记颜色为「{value}」。需核对面板与整机的颜色口径。"
    elif value in ("无", "否") and len(label) > 2 and label.endswith(("方式", "功能")) and label[:-2] in title:
        caution = f"厂家写「{title}」，{label}登记为「{value}」。需核对功能与配件的登记范围。"
    return Specification(material=material, definition=info, caution=caution)


def _points(k: Knowledge, nodes, gaps):
    materials = {m.evidence_id: m for m in k.materials}
    quotes, specs = defaultdict(dict), defaultdict(dict)
    for edge in k.relations:
        if edge.name not in ("提炼自", "关联本款参数"):
            continue
        point = nodes.get(edge.source)
        material = materials.get(edge.target)
        require(point and material, "本款卖点引用缺少端点")
        if edge.name == "提炼自":
            # T2 verifies each exact quote against the source column before publication.
            if material.kind == "audience_text":
                continue  # A target customer is not a specification or a product promise.
            excerpt = edge.evidence["excerpt"]
            require(material.kind in ("positioning", "selling_point"), "卖点引文来源错误")
            quotes[point.code][edge.target, excerpt] = Quote(evidence_id=edge.target, excerpt=excerpt)
        else:
            field = edge.evidence["field"]
            require(material.kind == "parameter" and material.label == field, "参数引用和登记字段不一致")
            specs[point.code][field] = material
    result = {}
    for d in sorted(nodes.values(), key=_order):
        code, a = d.code, d.attributes
        require(code not in result and quotes[code], "卖点编号不唯一或缺少原文")
        excerpts = tuple(q.excerpt for q in quotes[code].values())
        fields = tuple(_specification(specs[code][f], k.parameters.get(f, ParameterInfo()), a["name"], excerpts)
                       for f in sorted(specs[code]))
        scope = "linked_parameters" if fields else "manufacturer_only"
        for spec in fields:
            if spec.caution:
                scope = "check_parameters"
                gaps.append(spec.caution)
        result[code] = SellingPoint(code=code, node=d.node, name=a["name"], statement=a.get("statement"),
                                    interpretation=a.get("interpretation"), evidence_scope=scope,
                                    quotes=tuple(quotes[code].values()),
                                    specifications=fields)
    return result


def _groups(k: Knowledge, nodes, points):
    roles, members = {}, defaultdict(set)
    for edge in k.relations:
        if edge.source == k.identity.node and edge.name in (CORE, SUPPORT):
            require(edge.target not in roles, "产品分组角色重复")
            roles[edge.target] = (edge.name, edge.evidence["group"])
        elif edge.name == "产品分组卖点":
            target = points.get(edge.target)
            require(target and target.code == edge.evidence["point"], "分组关联了不匹配的卖点")
            members[edge.source].add((edge.evidence["group"], target.code))
    require(roles.keys() == nodes.keys() == members.keys(), "产品分组挂接不完整")
    seen = set()
    for d in sorted(nodes.values(), key=_order):
        a = d.attributes
        require(d.code not in seen and roles[d.node] == (a["角色"], d.code), "分组身份错误")
        seen.add(d.code)
        require(isinstance(a["卖点明细"], list) and a["卖点明细"], "产品分组缺少卖点")
        codes = tuple(dict.fromkeys(a["卖点明细"]))
        require(members[d.node] == {(d.code, code) for code in codes}, "分组明细与直接关系不一致")
        benefit = a["顾客利益"]
        section = "core" if a["角色"] == CORE else "support"
        if section == "support" and re.search("背书|官方合作伙伴|销量冠军|销冠", benefit):
            section = "endorsement"
        yield Benefit(code=d.code, node=d.node, role=a["角色"], section=section,
                      benefit=benefit, point_codes=codes)


def _cooling_only(positions, originals, points, groups):
    """Do not promote family-level heating copy into a registered cooling-only SKU."""
    heat = HEATING_COPY

    def supported(m):
        return not heat.search(f"{m.label or ''} {m.value or ''}")

    positions = tuple(m for m in positions if supported(m))
    originals = tuple(m for m in originals if supported(m))
    allowed = {m.evidence_id for m in (*positions, *originals)}
    kept = {}
    for code, point in points.items():
        if heat.search(" ".join((point.name, point.statement or "", point.interpretation or ""))):
            continue
        quotes = tuple(q for q in point.quotes if q.evidence_id in allowed and not heat.search(q.excerpt))
        if quotes:
            kept[code] = point.model_copy(update={"quotes": quotes})
    groups = tuple(g for g in groups if not heat.search(g.benefit) and set(g.point_codes) <= kept.keys())
    return positions, originals, kept, groups


def _project(data: ReadResult, k: Knowledge) -> ProductDefinition:
    require("evidence_hidden" not in k.gaps, "无产品证据权限")
    positions = tuple(m for m in k.materials if m.kind == "positioning" and known(m.value) is not None)
    originals = tuple(m for m in k.materials if m.kind == "selling_point" and
                      (known(m.label) or known(m.value) is not None))
    point_nodes = {d.node: d for d in k.definitions if d.kind == "sku_parsed_selling_point"}
    group_nodes = {d.node: d for d in k.definitions if d.kind == "sku_product_group"}
    gaps = []
    points = _points(k, point_nodes, gaps)
    groups = tuple(_groups(k, group_nodes, point_nodes))
    if data.scope.category_code == "AC":
        modes = [m for m in k.materials if m.kind == "parameter" and m.label == "temperature" and known(m.value)]
        if modes and all(m.value == "单冷" for m in modes):
            positions, originals, points, groups = _cooling_only(positions, originals, points, groups)
            gaps.insert(0, COOLING_ONLY + "登记依据为 " + modes[0].evidence_id + "。")
    linked = {code for group in groups for code in group.point_codes}
    ungrouped = tuple(code for code in points if code not in linked)
    if not positions:
        gaps.append("未取得厂家整款定位。")
    if not any(g.section == "core" for g in groups):
        gaps.append("当前资料未标明核心价值主张，保留已有内容，不推定主次。")
    if ungrouped and groups:
        gaps.append(f"另有 {len(ungrouped)} 项卖点未归入价值主张。")
    gaps = sorted(set(gaps), key=lambda line: (not line.startswith(COOLING_ONLY),
                                               not line.startswith("厂家写"), line))
    status = "unavailable" if not (points or positions or originals) else "partial" if gaps else "ok"
    return ProductDefinition(version=data.version, scope=data.scope, product=k.identity,
                             editions={d: e for d, e in data.editions.items() if d in ("parsed", "battlefield")},
                             positioning=positions, originals=originals, groups=groups, points=points,
                             ungrouped=ungrouped, gaps=gaps, status=status)


def read_product_definitions(snapshot: Snapshot, selectors: list[Selector], *,
                             version: str | None = None) -> dict[str, ProductDefinition]:
    """For downstream research, including cross-SKU batches. Never parse a rendered report."""
    if not snapshot.catalog.grant.evidence or not snapshot.catalog.grant.own:
        raise PermissionError
    result = read_products(snapshot, selectors, version=version)
    profiles = {sku: _project(result, k) for sku, k in result.products.items()}
    snapshot.check_current()
    return profiles
