"""Identify direct price candidates. Brand determines ownership, not the price feed."""
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import re
import unicodedata

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require
from . import admission_source as source
from .sources import read

EXTRA = {
    "REFRIGERATOR": (), "AC": (), "FREEZER": ("width", "height", "thickness"),
    "TV": ("screen_refresh_rate",), "WASHER": ("energy_level",),
    "RANGE_HOOD": ("noise", "max_pressure"), "ELECTRIC_WATER_HEATER": ("heating_method",),
}
UNITS = {
    "FREEZER": r"升|L(?![A-Z])", "REFRIGERATOR": r"升|L(?![A-Z])", "TV": r"英寸|寸|吋",
    "WASHER": r"KG(?![A-Z])|公斤|千克", "ELECTRIC_WATER_HEATER": r"升|L(?![A-Z])",
    "AC": r"W(?![A-Z])|瓦", "RANGE_HOOD": r"M3\s*/\s*MIN|立方米/分钟",
}


@dataclass(frozen=True)
class Decision:
    category_code: str
    model_code: str
    brand: str
    model: str
    evidence_id: str
    source_row: int | None
    images: int
    price_rows: int
    own: bool | None
    reasons: list[str]
    observations: dict[str, list[str]]


def norm(value):
    return unicodedata.normalize("NFKC", str(value or "")).upper().strip()


def missing(value):
    return norm(value) in ("", "-", "--", "未知", "待定", "无数据", "NULL", "N/A") or bool(
        re.fullmatch(r"0+(\.0+)?", norm(value)))


def positive(value):
    try:
        x = Decimal(str(value))
        return x if x.is_finite() and x > 0 else None
    except InvalidOperation:
        return None


def own_brands(roster):
    brands = {norm(row["brand_name"]) for row in roster
              if row["own"] is True and not missing(row["brand_name"])}
    require(brands, "Missing own brand scope")
    return brands


def numbers(code, text):
    text = norm(text)
    prefix = r"制冷量\s*" if code == "AC" else ""
    pattern = prefix + r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:" + UNITS[code] + ")"
    return {Decimal(n) for n in re.findall(pattern, text)}


def title_numbers(code, title):
    text = norm(title)
    if code == "WASHER":
        # A multiple-drum total can be advertised as e.g. "2+10KG".
        # Shoe washers in multi-machine bundles have their own weight rating.
        if "洗鞋机" in text and ("件套" in text or "+" in text):
            return set()
        text = re.sub(r"(\d+(?:\.\d+)?)\s*(?:KG|公斤)?\s*\+\s*(\d+(?:\.\d+)?)\s*(?:KG|公斤)",
                      lambda m: str(Decimal(m[1]) + Decimal(m[2])) + "KG", text)
    return numbers(code, text)


def conflicts(code, attrs, material, titles, capacity, observations=None):
    def note(reason, detail):
        if observations is not None:
            observations.setdefault(reason, []).append(detail)
        return reason

    # A compartment or optional size does not replace the registered total.
    main = " ".join(norm(material.get("slot1_" + k)) for k in ("title", "desc"))
    if code == "FREEZER" and "冰吧" in main and attrs.get("prod_class") in (
            "小冷冻柜", "大冷冻小冷藏", "商用冷藏柜"):
        yield note("柜型与主定位不一致", f"登记 {attrs['prod_class']}，E1 {main}")
    if code == "WASHER" and attrs.get("drying") == "无" and "洗烘" in main:
        yield note("烘干类型与主定位不一致", f"登记无烘干，E1 {main}")
    if not capacity:
        return
    for i in range(1, 14):
        if i == 3:
            continue
        for field in ("title", "desc"):
            for clause in re.split("[，,。；;：\n]", norm(material.get(f"slot{i}_{field}"))):
                values = numbers(code, clause)
                if not values or values == {capacity}:
                    continue
                if code == "WASHER" and re.search(r"\d+\s*KG\s*\+\s*\d+\s*KG", clause):
                    parts = re.findall(r"(\d+(?:\.\d+)?)\s*KG", clause)
                    if sum(map(Decimal, parts)) != capacity:
                        yield note("组合筒容量待核", f"登记 {capacity} kg，E{i} {clause}")
                if re.search("分室|抽屉|冷藏室|冷冻室|变温室|冷藏区|冷冻区|制冰|单筒|小筒|多容积|可选|增容|出水|热水量", clause):
                    continue
                total = re.search("总容积|总容量|有效容积|洗涤容量", clause) or (
                    code in ("FREEZER", "REFRIGERATOR") and "大容量" in clause
                    and not re.search(r"接水|约\s*\d|近\s*\d", clause))
                if (i == 1 or total) and capacity not in values:
                    yield note("主规格与厂家资料待核", f"登记 {capacity}，E{i} {clause}")
    mentions = [title_numbers(code, t) for t in titles]
    if sum(bool(v and capacity not in v) for v in mentions) * 2 > len(titles):
        values = sorted({str(n) for row in mentions if row and capacity not in row for n in row})
        count = sum(bool(v and capacity not in v) for v in mentions)
        yield note("过半报价标题另标规格", f"登记 {capacity}，报价标题 {'、'.join(values)}（{count}/{len(titles)} 条）")


def link(row):
    return tuple(norm(row.get(k)) for k in ("platform", "shop", "goods_id", "platform_sku"))


def decide(code, sku, entries, market, prices, brands, links, label, hold):
    reasons = [hold] if hold else []
    observations = defaultdict(list)
    attrs, m, sale, images = entries[0] if len(entries) == 1 else ({}, {}, None, None)
    brand, model = m.get("brand") or "", m.get("model_name") or ""
    if not (len(entries) == 1 and not missing(brand) and not missing(model)
            and m.get("category") == label and m.get("model_code") == attrs.get("model_code") == sku
            and brand in (attrs.get("brand_name"), attrs.get("sub_brand_name"))
            and model == attrs.get("model_name")):
        reasons.append("配置或最新厂家资料不能唯一对应")
    own = None if missing(brand) else norm(brand) in brands
    if own is False and any(p["source"] == "market_order" for p in prices):
        reasons.append("本品报价表出现范围外品牌")
    if norm(model).isdigit():
        reasons.append("疑似商品编号")
    valid = []
    for r in prices:
        ref = link(r)
        if all(ref) and links[ref] - {sku}:
            reasons.append("同一商品关联多个编码")
            observations[reasons[-1]].append(f"{ref[0]} 商品 {ref[2]} 还关联 " + "、".join(sorted(links[ref] - {sku})))
        amount = positive(r.get("hand"))
        if (r["source"] not in ("checker", "market_order") or not all(ref) or not amount or amount == 99999):
            continue
        if (r.get("category") != label or norm(r.get("brand")) != norm(brand)
                or norm(r.get("model")) != norm(model)):
            reasons.append("报价身份不一致")
        else:
            valid.append(r)
    if not valid:
        reasons.append("无有效可追溯到手价")
        fields = ("平台", "店铺", "商品", "平台 SKU")
        gaps = sorted({name for r in prices for name, value in zip(fields, link(r)) if not value})
        if gaps:
            observations[reasons[-1]].append("报价缺少" + "、".join(gaps))
    if not sale:
        reasons.append("近四周无可核正成交")
    # E1-E3 describe positioning. The first five selling points are E4-E8.
    if not images or any(missing(m.get(f"slot{i}_{k}")) for i in range(1, 9) for k in ("title", "desc")):
        reasons.append("定位、前五个卖点或图片关联不足")
    specs = [str(attrs.get(k)) for k in market["spec_fields"]]
    cap = positive(attrs.get(market["capacity_field"]))
    if not cap or not any(specs in g["specs"] for g in market["base_markets"]):
        reasons.append("无主规格或现有分组未覆盖")
        observations[reasons[-1]].append(f"登记主规格 {cap or '缺失'}，分组 " + "、".join(specs))
    for field in EXTRA[code]:
        if missing(attrs.get(field)):
            reasons.append("缺关键配置 " + field)
    reasons.extend(conflicts(code, attrs, m, [r.get("title") for r in valid], cap, observations))
    if "过半报价标题另标规格" in reasons:
        refs = [f"{r['source']}:{r['id']}" for r in valid if r.get("id") and
                (values := title_numbers(code, r.get("title"))) and cap not in values]
        if refs:
            observations["过半报价标题另标规格"].append("报价行 " + "、".join(refs))
    return Decision(code, sku, brand, model, hash_of([entries, prices]), m.get("id"),
                    images[0] if images else 0, len(valid), own, sorted(set(reasons)),
                    {k: sorted(set(v)) for k, v in observations.items()})


def screen(site, rows, day, through, holds, *, scope=None):
    roster = source.pool(site)
    existing = {r["model_code"] for r in roster}
    brands = own_brands(roster)
    links, prices = defaultdict(set), defaultdict(list)
    first = (day - timedelta(days=6)).isoformat()
    for row in rows:
        sku = row.get("model_code")
        if sku and first <= row["day"] <= day.isoformat():
            links[link(row)].add(sku)
            if sku not in existing and re.fullmatch("[A-Z]{2}[0-9]{8}", sku):
                prices[sku].append(row)
    result = {}
    for code, path in site["markets"].items():
        market = read(path)
        label, = {r["category"] for r in roster if r["category_code"] == code}
        keys = {k for k, group in prices.items() if any(p["category"] == label for p in group)}
        if scope is not None:
            keys &= scope
        evidence = source.fetch(site, code, keys, day, through)
        for key in sorted(keys):
            item = decide(code, key, evidence.get(key, []), market, prices[key], brands, links, label, holds.get(key))
            require(key not in result, "Conflicting categories")
            result[key] = asdict(item)
    require(scope is None or scope == result.keys(), "Incomplete admission replay")
    return roster, result
