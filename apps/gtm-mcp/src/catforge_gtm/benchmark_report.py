"""Brand-manager view of the same PR-06 result consumed by downstream research."""

from .benchmark import ProductBenchmark
from .brief import Writer
from .catalog import Record, Text, known
from .conditions import Dimension
from .recommendations import Suggestions

STATUS = {"leading": "领先", "comparable": "相当", "lagging": "落后", "not_comparable": "不可比",
          "insufficient": "证据不足"}
CHECK = {"pass": "登记或原文明示满足", "fail": "登记或原文明示不满足", "unknown": "待核"}
DIMENSIONS = {"body_width": "机身宽度", "body_depth": "机身深度"}
FIELDS = {"refrigerator_type": "嵌入类型", "refrigeration": "制冷方式", "tem_control": "温控方式",
          "ice_maker": "制冰方式", "energy_level": "能效等级", "power_consumption": "耗电量",
          "refrigerating_capacity": "冷藏容量"}


class BenchmarkData(Record):
    version: Text
    summary: Text
    benchmark: ProductBenchmark

    @property
    def scope(self):
        return self.benchmark.scope


def _condition(check):
    c = check.condition
    if isinstance(c, Dimension):
        name = f"{DIMENSIONS[c.metric]}不超过 {c.maximum:f} {c.unit}"
        if check.excess is not None:
            return name, f"本款标称 {c.maximum + check.excess:f} {c.unit}，{CHECK[check.status]}。"
    else:
        name = "开门 90° 完整取出抽屉"
    return name, f"本款{CHECK[check.status]}。"


def describe_benchmark(data, query):
    w = Writer()
    m = data.market
    if m.band:
        scope = f"{data.channel} {data.price_period} · {m.market} · {m.band}元。同档参考 {len(data.peers)} 款。"
    else:
        scope = f"{data.channel} {data.price_period} · {m.market or '基础市场归属待核'}。本款无已确认价格带。"
    summary = f"{m.model} · {scope}"
    pool = Suggestions(query.displayed_summary or summary)
    note = f"同档参考组排除本款。同市场另有 {data.same_market_without_band} 款未分档。"
    scope_ref = w.add("参考组", scope + note, "/benchmark/market", "市场归属与同周同渠道成交均价")
    peer_ref = w.cite(note, "/benchmark/same_market_without_band", "同市场分档覆盖")
    pool.offer("scope", 2, "参考组怎么确定？", scope + note, scope_ref, peer_ref)
    factors = tuple(dict.fromkeys(q.factor for field in m.fields for q in field.questions))
    if factors:
        w.add("本款已关联的选购问题", "、".join(factors) + "。", "/benchmark/market/fields",
              "MR-03 战场直接关联", "conditional")
    for index, row in enumerate(data.capabilities):
        name, own = _condition(row.target)
        coverage = f"参考款满足 {row.passed}、不满足 {row.failed}、待核 {row.unknown}。"
        detail = f"{STATUS[row.status]}。{own}{coverage}{row.reason}。"
        ref = w.add(name, detail, f"/benchmark/capabilities/{index}", "同条件型号原文与参考组覆盖", "conditional")
        pool.offer("condition", index, f"「{name}」为什么判为{STATUS[row.status]}？", detail, ref)
    for index, row in enumerate(data.configurations):
        label = row.definition.label if row.definition else FIELDS[row.field]
        values = list(dict.fromkeys(str(v) for m in row.target if (v := known(m.value)) is not None))
        detail = "本款登记为" + "、".join(values) + "。" if values else "本款登记值待核。"
        if row.status == "descriptive":
            counts = "、".join(f"{key} {n} 款" for key, n in row.peer_counts.items())
            if counts:
                detail += f"参考款登记为{counts}。"
            detail += f"登记未知 {row.unknown_peers} 款。分类仅供核对。"
        elif row.status == "not_comparable":
            detail += "不可比。" + (row.definition.boundary if row.definition and row.definition.boundary
                                   else "登记口径待核") + "。"
        else:
            detail += "证据不足，需核对缺项或冲突记录。"
        w.add(label, detail, f"/benchmark/configurations/{index}", "T2 字段字典与原始配置", "conditional")
    if not m.fields:
        w.gaps.append("本款暂无直接战场问题资料。")
    w.gaps.append("安装条件使用厂家标称原文。实际预留间隙、门体转轴和取物空间需核对安装图与实测。")
    w.gaps.append("体验和核心价值效果需 VOC 或同条件实测补证。")
    ref = w.cite(w.gaps[-1], "/benchmark/definition", "产品定义与厂家原文")
    pool.offer("validate", 10, "哪些结论还要补证？", " ".join(w.gaps), ref)
    report = BenchmarkData(version=data.version, summary=summary, benchmark=data)
    return report.model_dump() | w.finish(
        report, "单款能力与同档基准对照", "按登记配置、厂家标称原文和同条件证据逐项核对。",
        w.gaps[-1], pool.choose(), query.model_copy(update={"sku": m.sku, "category_code": data.scope.category_code}))
