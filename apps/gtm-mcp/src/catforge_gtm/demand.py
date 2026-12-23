"""CI-04. Keep each T2 buying question and its own links as one unit of research."""

import json
from collections import defaultdict
from typing import Literal

from .catalog import Material, Product, ProductScope, Record, Selector, Text, known, require
from .definition import Quote
from .knowledge import Knowledge, ReadResult, read_products
from .release import Snapshot
from .semantic import Edition


class Target(Record):
    code: Text
    node: Text
    name: Text


class Audience(Record):
    local: Text
    name: Text
    tags: tuple[Target, ...]
    source_ids: tuple[Text, ...]


class ContextItem(Target):
    meaning: str | None
    source_kind: str | None
    source_excerpt: str | None
    tags: tuple[Target, ...]


class Anchor(Quote):
    ref: Text
    reasons: tuple[Text, ...]


class Response(Record):
    anchors: tuple[Anchor, ...] | None = None
    point: Target | None
    statement: str | None
    common: tuple[Target, ...]
    common_codes: tuple[Text, ...]
    prerequisites: tuple[Text, ...]
    support: str | None
    quotes: tuple[Quote, ...]


class Criterion(Target):
    position: int
    standard: Text
    local_audiences: dict[Text, Text]
    groups: tuple[Target, ...]
    responses: tuple[Response, ...]


class Need(Record):
    node: Text
    number: Text
    role: Text
    factor: Text
    question: Text
    audiences: tuple[Audience, ...]
    scenes: tuple[ContextItem, ...]
    tasks: tuple[ContextItem, ...]
    criteria: tuple[Criterion, ...]
    gaps: tuple[Text, ...]


class ConsumerDemand(Record):
    question_id: Literal["CI-04"] = "CI-04"
    profile_type: Literal["consumer_demand"] = "consumer_demand"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    editions: dict[str, Edition]
    product: Product
    originals: tuple[Material, ...]
    needs: tuple[Need, ...]
    gaps: tuple[Text, ...]
    status: Literal["ok", "partial", "unavailable"]


def _target(d, name=None):
    return Target(code=d.code, node=d.node, name=name or d.attributes.get("name") or d.title)


def _local_audiences(native):
    # The local mapping belongs to one standard. It does not create a common audience edge.
    values = native.get("本款客群")
    if isinstance(values, str):
        try:
            values = json.loads(values)
        except ValueError:
            return {}
    if not isinstance(values, dict):
        return {}
    return {k: v for k, v in values.items() if known(k) and isinstance(v, str) and known(v)}


class _Links:
    """Never join on a shared label, order, similar wording or a code from another SKU."""

    def __init__(self, k: Knowledge):
        self.sku = k.identity.sku
        self.anchor = k.identity.node
        self.nodes = {d.node: d for d in k.definitions}
        self.materials = {m.evidence_id: m for m in k.materials}
        self.edges = defaultdict(list)
        for edge in k.relations:
            self.edges[edge.source, edge.name].append(edge)

    def targets(self, source, relation, kind, **where):
        for edge in self.edges[source, relation]:
            if "question" in where:
                require(edge.evidence.get("question") == where["question"], "同题关系引用了其他问题")
            if any(edge.evidence.get(key) != value for key, value in where.items()):
                continue
            d = self.nodes.get(edge.target)
            require(d and d.kind == kind, "本款需求关系端点错误")
            yield d, edge.evidence

    def audiences(self, q):
        grouped, names, ids = defaultdict(dict), {}, defaultdict(dict)
        for tag, ev in self.targets(q.node, "同题目标客群", "common_audience", question=q.number):
            local = ev["local"]
            # One local audience can have several taxonomy labels. Keep it one audience.
            for edge in self.edges[self.anchor, "面向目标客群"]:
                a = edge.evidence
                if edge.target != tag.node or a.get("audience_id") != local:
                    continue
                require(a["code"] == tag.code, "目标客群编号错误")
                name = known(a.get("audience"))
                if name:
                    require(names.setdefault(local, name) == name, "本款客群名称不一致")
                for ref in a.get("source_ids") or ():
                    m = self.materials.get(ref)
                    require(m is not None, "目标客群缺少原文")
                    if m.kind == "audience_text" and known(m.value) is not None:
                        ids[local][ref] = None
                grouped[local][tag.code] = _target(tag)
        return tuple(Audience(local=code, name=names[code], tags=tuple(tags.values()),
                              source_ids=tuple(ids[code]))
                     for code, tags in sorted(grouped.items()) if code in names)

    def context(self, q, task):
        label, key, meaning = ("任务", "task", "任务含义") if task else ("场景", "scene", "含义")
        relation = "用户任务" if task else "使用场景"
        result = {}
        for d, ev in self.targets(q.node, relation, "sku_parsed_" + key, question=q.number):
            require(ev["local"] == d.code, "同题场景或任务编号不符")
            attrs = d.attributes
            tags = [_target(t) for t, _ in self.targets(d.node, "归入通用" + label, "common_" + key)]
            result[d.node] = ContextItem(code=d.code, node=d.node, name=attrs["本款" + label],
                                         meaning=attrs.get(meaning), source_kind=attrs.get("来源性质"),
                                         source_excerpt=attrs.get("厂家" + label + "引文"), tags=tags)
        return tuple(sorted(result.values(), key=lambda x: (len(x.code), x.code)))

    def response(self, q, key, path, tags):
        point, statement, quotes, anchors = None, None, [], None
        if path.point:
            matches = list(self.targets(q.node, "直接回应购买问题", "sku_parsed_selling_point",
                                        **key, point=path.point))
            require(len(matches) == 1, "本题直接卖点缺失或重复")
            d, relation = matches[0]
            anchors = relation.get("anchors")
            require(d.code == path.point and d.attributes["name"] == path.response, "直接卖点不匹配")
            point, statement = _target(d, path.response), d.attributes.get("statement")
            for edge in self.edges[d.node, "提炼自"]:
                require(edge.evidence["evidence_id"] in path.evidence_ids, "本题原文引用不符")
                m = self.materials.get(edge.target)
                require(m is not None, "本题原文缺少端点")
                if m.kind in ("positioning", "selling_point"):
                    quotes.append(Quote(evidence_id=m.evidence_id, excerpt=edge.evidence["excerpt"]))
            require(quotes, "直接回应缺少产品原文")
        return Response(point=point, statement=statement, quotes=quotes, support=path.support, anchors=anchors,
                        prerequisites=path.prerequisites, common_codes=path.common,
                        common=[tags[c] for c in path.common if c in tags])

    def criteria(self, q):
        paths = defaultdict(list)
        for path in q.paths:
            paths[path.position, path.criterion].append(path)
        for (position, code), rows in sorted(paths.items()):
            key = dict(question=q.number, position=position, criterion=code)
            matched = list(self.targets(q.node, "采用本款选择标准", "sku_purchase_standard", **key))
            require(len(matched) == 1, "本题标准不存在或重复")
            d, _ = matched[0]
            require(d.attributes["key"] == [self.sku, q.number, code, position], "选择标准归属错误")
            native = d.attributes["native"]
            require(all(p.standard == rows[0].standard for p in rows), "同一标准有多种口径")
            tags = {t.code: _target(t) for t, _ in self.targets(d.node, "归入通用关注点", "common_criterion")}
            groups = {}
            for g, ev in self.targets(q.node, "本题回应产品分组", "sku_product_group", **key):
                require(g.code == ev["group"], "产品回应分组不匹配")
                groups[g.node] = _target(g, g.attributes["顾客利益"])
            yield Criterion(code=code, node=d.node, position=position,
                            name=native.get("本款关注点") or q.factor, standard=rows[0].standard,
                            local_audiences=_local_audiences(native),
                            groups=tuple(groups.values()),
                            responses=[self.response(q, key, p, tags) for p in rows])

    def need(self, q):
        audiences = self.audiences(q)
        scenes, tasks = self.context(q, False), self.context(q, True)
        criteria = tuple(self.criteria(q))
        gaps = [name for name, items in (("使用场景", scenes), ("用户任务", tasks),
                                         ("选择标准", criteria)) if not items]
        mapped = {a.local for a in audiences}
        local = {code for c in criteria for code in c.local_audiences}
        if local - mapped:
            gaps.append("通用客群标签")
        elif not audiences:
            gaps.append("目标客群")
        if any(not r.point for c in criteria for r in c.responses):
            gaps.append("直接回应")
        return Need(node=q.node, number=q.number, role=q.role, factor=q.factor, question=q.text,
                    audiences=audiences, scenes=scenes, tasks=tasks, criteria=criteria, gaps=gaps)


def _project(data: ReadResult, k: Knowledge):
    require("evidence_hidden" not in k.gaps, "无产品证据权限")
    originals = tuple(m for m in k.materials if m.kind == "audience_text" and known(m.value) is not None)
    links = _Links(k)
    needs = tuple(links.need(q) for q in k.questions)
    gaps = []
    if not originals:
        gaps.append("未取得厂家目标人群原文。")
    if not needs:
        gaps.append("缺少本款选购问题，无法对照场景、需求和产品回应。")
    missing = defaultdict(list)
    for need in needs:
        for gap in need.gaps:
            missing[gap].append(need.factor)
    for gap, factors in missing.items():
        scope = "全部选购问题" if len(factors) == len(needs) else "、".join(factors)
        if gap == "通用客群标签":
            gaps.append(f"{scope}的选择标准列有未归入通用标签的本款客群。")
        else:
            gaps.append(f"{scope}未关联{gap}。")
    status = "unavailable" if not (originals or needs) else "partial" if gaps else "ok"
    domains = {"audience", "scene", "task", "criterion", "parsed", "battlefield"}
    return ConsumerDemand(version=data.version, scope=data.scope, product=k.identity,
                          editions={d: e for d, e in data.editions.items() if d in domains},
                          originals=originals, needs=needs, gaps=gaps, status=status)


def read_consumer_demands(snapshot: Snapshot, selectors: list[Selector], *,
                          version: str | None = None) -> dict[str, ConsumerDemand]:
    """Read authorized CI-04 profiles, independently of PR-05 and any model or VOC."""
    if not snapshot.catalog.grant.evidence or not snapshot.catalog.grant.own:
        raise PermissionError
    data = read_products(snapshot, selectors, version=version)
    demands = {sku: _project(data, k) for sku, k in data.products.items()}
    snapshot.check_current()
    return demands
