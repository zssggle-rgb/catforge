"""Versioned pool indicators. Every row is conditional on the bound observation window."""
from dataclasses import asdict, dataclass

from tools.fact_graph.review import hash_of
from .sources import require


@dataclass(frozen=True)
class Indicator:
    code: str
    label: str
    unit: str
    method: str
    dependencies: tuple[str, ...]
    sources: tuple[str, ...]
    rules: tuple[str, ...]
    grain: str
    output: str


def _series(output, grain, sources, rules, *rows):
    return [Indicator(code, label, unit, desc, tuple(deps.split()), tuple(sources.split()),
                      tuple(rules.split()), grain, output) for code, label, unit, desc, deps in rows]


# Each family has a concrete result table. Formula text is never evaluated.
SPECS = [
    *_series("trend", "机型 × 渠道 × 周或窗口", "retail", "week dupes",
             ("period_units", "累计销量", "台", "指定窗口逐周齐全才汇总，另列实报合计。年初起连续周另列最近与前一等长的4周、13周窗口", "units"),
             ("period_revenue", "累计销额", "元", "同一窗口销额无缺报才汇总", "revenue"),
             ("weighted_price", "窗口成交均价", "元/台", "窗口总额除以正的窗口总量", "period_revenue period_units"),
             ("weekly_change", "周销量走势", "台、%", "相邻周差及相对前周的增速，基数须为正", "unit_change"),
             ("price_change", "成交均价变化", "元/台", "同渠道本周成交均价减上周", "asp")),
    *_series("market", "池内样本或基础市场 × 渠道 × 周", "members retail", "universe amount week",
             ("sample_units", "样本市场销量", "台", "已报有效成员销量之和，列明已报和应报数，不外推全市场", "units"),
             ("sample_revenue", "样本市场销额", "元", "已报成员销额汇总，单列销额覆盖", "revenue"),
             ("unit_share", "样本销量份额", "%", "成员销量除以样本已报销量，分母须为正", "units sample_units"),
             ("unit_rank", "样本销量排名", "名", "按销量降序，同量同名次，下一名跳号", "units"),
             ("brand_cr_three", "前三品牌集中度", "%", "按名单品牌汇总销量，取前三合计占比", "sample_units"),
             ("price_bands", "价格带分布", "台", "按已核验的基础市场分界对同渠道周成交均价左闭右开归档，缺失单列", "asp units"),
             ("share_change", "样本份额变化", "百分点", "相邻两周实报集合相同时计算份额差", "unit_share"),
             ("rank_change", "竞争位置变化", "名", "相邻可比周上周排名减本周排名，正值上升", "unit_rank")),
    *_series("battle", "单战场 × 渠道 × 周", "members retail", "graph universe",
             ("battle_units", "战场销量规模", "台", "单战场成员去重后按实报销量求和，禁止跨战场相加", "units"),
             ("battle_share", "战场内本品销量份额", "%", "实报本品销量除以实报战场销量，无本品量证据时未知", "battle_units"),
             ("battle_rivals", "在售竞争强度", "款", "战场内当周有正销量的非本品数，仅为竞争代理指标", "units"),
             ("battle_coverage", "本品机型覆盖", "%", "战场内本品机型数除以战场池内已关联机型数", "")),
    *_series("quotes", "机型 × 采样日 × 平台 × 报价字段", "identity market_order checker", "owner quote",
             ("official_price", "官方最低监测报价", "元", "本品核准店铺或竞品暂定名单的有效最低报价，京东自营除外", ""),
             ("channel_price", "渠道最低监测报价", "元", "同口径渠道最低有效报价，京东自营归渠道", ""),
             ("lowest_price", "最低监测报价", "元", "官方与渠道中已知最低，标价与监测到手价各自计算", "official_price channel_price"),
             ("channel_gap", "渠道报价差", "元", "同平台同日渠道最低减官方最低，未核实权益", "channel_price official_price"),
             ("inversion", "监测报价倒挂", "布尔", "报价差为负，仅是价格信号，不作违规判断", "channel_gap"),
             ("quote_change", "报价变化", "元", "相同角色相邻采样日最低报价之差，列明起止日", "official_price channel_price")),
    *_series("products", "有向机型对 × 各自资料期", "attributes manufacturer ranks", "pair material",
             ("config_difference", "配置差异", "字段", "两侧均非空的原始配置中不同的字段，附两侧取值", ""),
             ("config_similarity", "配置相同率", "%", "原值相同字段数除以两侧均已知的字段数，不推断购买偏好", "config_difference"),
             ("claim_difference", "卖点表达差异", "条目", "按规范化标题或缺标题时的描述做集合差，非语义等价", "")),
    *_series("competition", "历史批准且本批未隔离的有向对 × 渠道 × 周", "ranks retail", "pair week",
             ("pair_volume", "有向销量差", "台", "起点减对手，同周同渠道有量才计算", "unit_gap"),
             ("pair_price", "有向成交均价差", "元/台", "对手减起点，同周同渠道有价才计算", "asp_gap"),
             ("pair_shift", "销量差变化", "台", "本周有向销量差减上周差", "pair_volume")),
    *_series("quality", "关联名单 × 批次或渠道周", "scope attributes manufacturer retail", "dupes evidence",
             ("claim_coverage", "卖点数据覆盖", "%", "有可核实卖点的已关联款数除以本次已关联款数，另列入池前后数量", ""),
             ("weekly_coverage", "渠道周实报覆盖率", "%", "已知销量机型数除以关联名单数，缺报不当作零", "units"),
             ("missing_units", "缺报或缺量", "款", "名单数减有量机型数", "units"),
             ("duplicate_rows", "排除重复明细数", "行", "判重前行数减去判重后行数", ""),
             ("source_dates", "来源时间", "业务期或时间戳", "分别列业务截止期及可核实的写入时间", "")),
]
CODES = {s.code for s in SPECS}


def register(graph):
    require(len(CODES) == len(SPECS), "Duplicate indicator")
    for spec in SPECS:
        revision = "2" if spec.code == "price_bands" or spec.output == "trend" else "1"
        metric, definition = "metric:" + spec.code, f"definition:{spec.code}@{revision}"
        graph.node(metric, label=spec.label, unit=spec.unit)
        record = dict(**asdict(spec), id=definition.split(":")[1], engine="pool_v1", file="measures.jsonl",
                      missing="unknown", mcp_output="not_declared")
        graph.node(definition, **record, digest=hash_of(record))
        graph.link(metric, "defined_by", definition)
        graph.link(definition, "applies_to", "category:" + graph.scope["category_code"])
        for key in spec.dependencies:
            graph.link(definition, "uses_metric", "metric:" + key)
        for key in spec.sources:
            graph.link(definition, "uses_source", "source:" + key)
        for key in ("grant", "sku", "epoch", *spec.rules):
            graph.link(definition, "checked_by", "rule:" + key)
        if spec.output == "quotes":
            graph.link(definition, "checked_by", "rule:checker_price@1")
        graph.link(definition, "evaluated_on", "batch:input")
