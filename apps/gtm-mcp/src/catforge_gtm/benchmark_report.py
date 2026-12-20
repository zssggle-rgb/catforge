"""Brand-manager view of the same PR-06 result consumed by downstream research."""

import json

from .benchmark import MIN_OBSERVED, NoBandTable, ProductBenchmark, ReferenceScope
from .brief import Finding, Writer, answer
from .catalog import Record, Text, known, require
from .conditions import Dimension

STATUS = {"leading": "领先", "comparable": "相当", "lagging": "落后", "not_comparable": "不可比",
          "insufficient": "证据不足"}
CHECK = {"pass": "登记或原文明示满足", "fail": "登记或原文明示不满足", "unknown": "待核"}
DIMENSIONS = {"body_width": "机身宽度", "body_depth": "机身深度"}
FIELDS = {"refrigerator_type": "嵌入类型", "refrigeration": "制冷方式", "tem_control": "温控方式",
          "ice_maker": "制冰方式", "energy_level": "能效等级", "power_consumption": "耗电量",
          "refrigerating_capacity": "冷藏容量"}


class Coverage(Record):
    total: int
    known: int
    threshold: int
    missing: int
    margin: int
    sensitive: bool | None


class BenchmarkData(Record):
    version: Text
    summary: Text
    benchmark: ProductBenchmark | NoBandTable
    reference_scope: ReferenceScope | None
    coverage: tuple[Coverage, ...]
    number_literals: dict[Text, Text]

    @property
    def scope(self):
        return self.benchmark.scope


def _condition(check):
    c = check.condition
    if isinstance(c, Dimension):
        name = f"{DIMENSIONS[c.metric]}不超过 {c.maximum:f} {c.unit}"
        if check.excess is not None:
            decision = f"超出上限 {check.excess:f} {c.unit}" if check.excess > 0 else "符合机身上限"
            return name, f"本款标称 {c.maximum + check.excess:f} {c.unit}，{decision}。"
    else:
        name = "开门 90° 完整取出抽屉"
    if check.status == "unknown":
        return name, "本款原文有冲突，待核。" if check.reason == "conflicting" else "本款缺同条件可核原文，待核。"
    return name, f"本款{CHECK[check.status]}。"


def coverage_note(row):
    total = len(row.peer_checks)
    known = row.passed + row.failed
    threshold = max(MIN_OBSERVED, (total + 1) // 2)
    margin = abs(row.passed - row.failed)
    require(known + row.unknown == total, "参考组票数不守恒")
    coverage = Coverage(total=total, known=known, threshold=threshold, missing=max(0, threshold - known),
                        margin=margin, sensitive=margin <= row.unknown if row.benchmark else None)
    if not total:
        return coverage, "同档没有其他参考款，无法比较。"
    note = (f"同条件可判定 {known}/{total} 款，满足 {row.passed}、不满足 {row.failed}、"
            f"待核 {row.unknown}。覆盖门槛 {threshold} 款。")
    if total < MIN_OBSERVED:
        note += f"即使全部核实，参考组仍少 {MIN_OBSERVED - total} 款。"
    elif coverage.missing:
        note += f"还需核实 {coverage.missing} 款才达到覆盖要求，之后仍需有多数。"
    elif coverage.sensitive:
        side = "满足" if row.failed > row.passed else "不满足"
        change = "打平" if margin == row.unknown else "反转"
        note += f"若待核款全部{side}，会{change}当前多数，不能外推到全档。"
    elif coverage.sensitive is False and row.unknown:
        note += "即使待核款全部归入较少的一侧，已知多数仍不变。"
    return coverage, note


def _scope(data):
    m = data.market
    if isinstance(data, NoBandTable):
        return f"所问渠道为{data.channel}。本版未绑定价格带表，无法建立同档参考组。"
    scope = f"{data.channel} {data.price_period} · {m.market or '基础市场归属待核'}。"
    if not m.market:
        return scope + ("基础市场归属冲突。" if m.source == "conflict" else "未取得基础市场归属。")
    if not m.band:
        return scope + f"本款无已确认价格带。同市场未分档 {data.same_market_without_band} 款，含本款。"
    return (scope + f"价格带为{m.band}元。同档参考 {len(data.peers)} 款，已排除本款。"
            f"同市场另有 {data.same_market_without_band} 款未分档。")


def _configurations(w, data):
    for index, row in enumerate(data.configurations):
        label = (row.definition.label if row.definition else None) or FIELDS[row.field]
        values = list(dict.fromkeys(str(v) for m in row.target if (v := known(m.value)) is not None))
        detail = "本款登记为" + "、".join(values) + "。" if values else "本款登记值待核。"
        if row.status == "descriptive":
            if row.field == "refrigerating_capacity":
                detail += f"登记单位为{row.definition.unit}。"
            if data.market.band:
                counts = "、".join(f"{key} {n} 款" for key, n in row.peer_counts.items())
                if counts:
                    detail += f"参考款登记为{counts}。"
                detail += f"登记未知 {row.unknown_peers} 款。"
            detail += "分类仅供核对，不据此排列优劣。"
        elif row.status == "not_comparable":
            boundary = {"energy_level": "能效标准待核", "power_consumption": "耗电量测法与单位待核",
                        "refrigerating_capacity": "冷藏容量单位或登记口径待核"}
            detail += "不可比。" + (row.definition.boundary if row.definition and row.definition.boundary
                                   else boundary.get(row.field, "登记口径待核")) + "。"
        else:
            detail += "证据不足，需核对缺项或冲突记录。"
        w.add(label, detail, f"/benchmark/configurations/{index}", "T2 字段字典与原始配置", "conditional")


def _literals(data):
    # JSON.parse erases the distinction between 0.0 and 0. Preserve the spelling
    # only for numeric source cells so that a caller can check Writer.finish.
    if not data.definition:
        return {}
    values = [*data.definition.positioning, *data.definition.originals]
    values.extend(s.material for point in data.definition.points.values() for s in point.specifications)
    if isinstance(data, ProductBenchmark):
        values.extend(m for row in data.configurations for m in row.target)
    return {m.evidence_id: json.dumps(m.value) for m in values if type(m.value) in (float, int)}


def describe_benchmark(data, query, reference):
    w = Writer()
    m = data.market
    scope = _scope(data)
    released = isinstance(data, ProductBenchmark)
    grouped = released and m.band is not None
    checks = [c.target for c in data.capabilities] if released else data.checks
    require(released == (reference is not None), "分档依据与研究范围不符")
    scope_refs = [w.cite(scope, "/benchmark/market", "MR-03 基础归属")]
    if released:
        scope_refs.extend((w.cite(scope, "/reference_scope", "MR-03 同市场完整成员与分档依据"),
                           w.cite(scope, "/benchmark/peers", "同渠道同周同档成员"),
                           w.cite(scope, "/benchmark/same_market_without_band", "未分档覆盖")))
    else:
        scope_refs.append(w.cite(scope, "/benchmark/reason", "同版分档缺口"))
    w.findings.append(Finding(label="参考组", detail=scope, evidence_refs=scope_refs, confidence="coverage"))

    coverage, details, condition_refs = [], [], []
    for i, check in enumerate(checks):
        name, own = _condition(check)
        path = f"/benchmark/capabilities/{i}" if released else f"/benchmark/checks/{i}"
        target = path + "/target" if released else path
        detail = own
        if grouped:
            row = data.capabilities[i]
            stat, note = coverage_note(row)
            coverage.append(stat)
            verdict = (f"在已知样本中{STATUS[row.status]}。" if row.benchmark
                       else f"{STATUS[row.status]}，{row.reason}。")
            detail += note + verdict
        else:
            detail += "本款条件单独核对，同档强弱不可比。"
        refs = [w.cite(detail, path, "同条件原文判定"), *scope_refs,
                w.cite(own, target + "/observations", "本款标称原文"),
                w.cite(own, "/benchmark/definition/product", "PR-05 产品身份")]
        if grouped:
            refs.extend((w.cite(note, path + "/peer_checks", "参考款逐款判定"),
                         w.cite(note, f"/coverage/{i}", "同档覆盖与多数敏感性")))
        w.findings.append(Finding(label=name, detail=detail, evidence_refs=refs, confidence="conditional"))
        details.append(f"{name}。{detail}")
        condition_refs.extend(refs)
    if released:
        _configurations(w, data)
        factors = tuple(dict.fromkeys(q.factor for field in m.fields for q in field.questions))
        if factors:
            w.add("本款已关联的选购问题", "、".join(factors) + "。", "/benchmark/market/fields",
                  "MR-03 战场直接关联", "conditional")

    install = "标称机身不等于安装开孔。散热预留、门轴与取物空间需安装图或实测。"
    if not grouped:
        w.gaps.append("缺少本款同档依据，不能判断相对优劣。")
    if not query.conditions and released:
        w.gaps.append("未指定安装条件，默认仅核开门 90° 能否完整取出抽屉。")
    if checks:
        w.gaps.append(install)
    w.gaps.append("实际体验及效果需 VOC 或同条件实测补证。")
    failed = next((i for i, c in enumerate(checks) if c.status == "fail"), None)
    lead = details[failed] if failed is not None else details[0] if grouped else scope
    summary = f"{m.brand or ''} {m.model} · {lead}".strip()
    if not query.conditions and released:
        summary += "未指定条件，仅核默认抽屉条件。"
    focus = ("建议先核机身测量位置和安装图，再确认不满足的条件能否调整。" if failed is not None else
             "建议先补同渠道同周分档和同条件原文，再复核可能改变判断的待核款。")
    proof = tuple(dict.fromkeys(condition_refs or scope_refs))
    questions = (
        answer("还差多少证据才能比较？", " ".join(details) if grouped else scope, *proof),
        answer("参考组怎么确定？", scope + "只取授权范围内同一基础市场、同渠道同业务周且同价带的其他机型。", *scope_refs),
        answer("哪些条件影响安装？", (" ".join(_condition(c)[0] + "。" + _condition(c)[1] for c in checks)
                                 if checks else "尚未指定机身上限或完整取出抽屉的条件。") + install, *proof),
    )
    report = BenchmarkData(version=data.version, summary=summary, benchmark=data, reference_scope=reference,
                           coverage=coverage, number_literals=_literals(data))
    meta = w.finish(report, "单款能力与同档基准对照", "同条件下每款一票，按已知结果的多数比较。登记分类只作描述。",
                    focus, questions, query.model_copy(update={"sku": m.sku, "category_code": data.scope.category_code}))
    if released:
        meta["provenance"] = meta["provenance"].model_copy(update={"weekly_version": data.weekly_version})
    return report.model_dump() | meta
