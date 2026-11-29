"""Build GBrain source pages for one AC fact snapshot, without analytical classifications."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path


PARAMETERS = (
    "model_code model_name brand_code brand_name sub_brand_code sub_brand_name prod_tp_name "
    "if_sus temperature conpacity refrigeration_num is_frequency energy_level art online_week "
    "online_month installation_frequency_conversion three_series_brand energy_level_merge "
    "ai_wifi self_cleaning comfortable_wind fresh_ac purification_function intelligent_voice "
    "hot_value write_time"
).split()
SLOTS = {1: "核心定位", 2: "差异化定位", **{i + 3: f"商详TOP{i}" for i in range(1, 6)},
         **{i: f"其余卖点槽位{i}" for i in range(9, 14)}}
CHANNELS = ("专业电商", "平台电商")
CHANNEL_KEYS = {"专业电商": "specialist", "平台电商": "platform"}
IDENTITY_FIELDS = {"model_code", "model_name", "brand_code", "brand_name", "sub_brand_code",
                   "sub_brand_name", "write_time"}
SCHEMA = "catforge-ac-source-facts-v2"


def read_unique(path, key):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = {}
        for row in csv.DictReader(f):
            code = row[key]
            if not re.fullmatch(r"AC[0-9]+", code) or code in rows:
                raise ValueError(f"{path.name}: invalid or duplicate SKU {code!r}")
            rows[code] = row
    return rows


def sha(data):
    return hashlib.sha256(data).hexdigest()


def literal(obj):
    # Escape wiki syntax in source strings without changing their decoded JSON values.
    return json.dumps(obj, ensure_ascii=False, indent=2).replace("[[", r"\u005b\u005b").replace("`", r"\u0060")


def render(slug, title, kind, obj, links, period=None):
    meta = {"type": "source", "title": title, "project_id": "catforge-test",
            "category_code": "AC", "record_kind": kind, "fact_schema": SCHEMA}
    if period:
        meta["period"] = period
    frontmatter = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items())
    references = "\n".join(f"- {label} [[{target}]]" for label, target in links)
    text = f"---\n{frontmatter}\n---\n\n# {title}\n\n"
    if references:
        text += f"## 可溯源关系\n\n{references}\n\n"
    text += "## 来源记录\n\n```json\n" + literal(obj) + "\n```\n"
    return slug, text


def build(params_file, claims_file, market_file, period):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Expected YYYY-MM")
    params = read_unique(params_file, "model_code")
    claims = read_unique(claims_file, "型号编码")
    market = read_unique(market_file, "型号编码")
    if not params or params.keys() != claims.keys() or params.keys() != market.keys():
        raise ValueError("Input SKU sets differ or are empty")
    pages, snapshot_by_sku, expected_links = {}, {}, set()
    counts = Counter()
    totals = {c: [Decimal(0), Decimal(0)] for c in CHANNELS}
    base = f"sources/ac-batch-{period}"

    def add(slug, title, kind, obj, links=(), snapshot=None):
        name, text = render(slug, title, kind, obj, links, snapshot)
        if name in pages and pages[name] != text:
            raise ValueError(f"Conflicting page {name}")
        pages[name] = text
        expected_links.update((name, target) for _, target in links)

    manufacturer_table = "sources/ac-origin-model-point-comparison"
    add(manufacturer_table, "奥维 A · 厂家宣传原表", "source_table",
        {"table": "public.model_point_comparison", "fact_kind": "厂家宣传陈述原文"})
    for field in PARAMETERS:
        if field not in IDENTITY_FIELDS:
            add("sources/ac-field-" + field.replace("_", "-"), "空调本款参数字段 · " + field, "parameter_field",
                {"table": "public.kt_dim", "field": field})
    for code in sorted(params):
        p, c, m = params[code], claims[code], market[code]
        if (c["期次"] != period or m["交易月份"] != period or c["原表行ID"].strip() in ("", "-")
                or c["原表行ID"] != m["商详原表行ID"]):
            raise ValueError(f"Conflicting period or source for {code}")
        sku = "sources/ac-sku-" + code.lower()
        snap = f"sources/ac-facts-{period}-{code.lower()}"
        brand = p["brand_name"]
        brand_links = []
        if brand.strip() not in ("", "-"):
            brand_slug = "sources/ac-brand-" + sha(brand.encode())[:16]
            add(brand_slug, "空调品牌登记 · " + brand, "brand_source_label",
                {"source": "public.kt_dim.brand_name", "raw_value": brand})
            brand_links.append(("参数表登记品牌", brand_slug))
        add(sku, f'{code} · {p["model_name"]}', "sku_identity",
            {k: p[k] for k in ("model_code", "model_name", "brand_code", "brand_name")},
            brand_links)
        param_slug = f"sources/ac-params-{period}-{code.lower()}"
        param_links = [("原表字段 " + k, "sources/ac-field-" + k.replace("_", "-"))
                       for k in PARAMETERS if k not in IDENTITY_FIELDS and p[k].strip() not in ("", "-")]
        param_record = {"table": "public.kt_dim", "raw": {k: p[k] for k in PARAMETERS}}
        add(param_slug, f"{code} · {period} · 本款参数记录", "parameter_record",
            param_record, param_links, period)
        detail_links = [("本款型号", sku), ("数据批次", base), ("本款原始参数", param_slug)]
        slots = []
        for i, col in SLOTS.items():
            fields = {k: c[col + cn] for k, cn in (("tag", "标签"), ("title", "标题"), ("description", "说明"))}
            if any(v.strip() not in ("", "-") for v in fields.values()):
                slots.append({"slot": i, "evidence_id": f'model_point_comparison:{c["原表行ID"]}:slot{i}', **fields})
                claim_slug = f"sources/ac-claim-{period}-{code.lower()}-slot{i}"
                add(claim_slug, f"{code} · {period} · {col}", "manufacturer_claim",
                    {"model_code": code, "period": period, "table": "public.model_point_comparison",
                     "row_id": c["原表行ID"], **slots[-1]}, [("厂家宣传来源", manufacturer_table)], period)
                detail_links.append((col, claim_slug))
        observations = []
        for channel in CHANNELS:
            qty, amt = m[channel + "销量台"], m[channel + "销额元"]
            if not qty and not amt:
                continue
            if not qty or not amt:
                raise ValueError(f"Partial quantity/amount for {code}, {channel}")
            observations.append({"channel": channel, "quantity": qty, "amount_cny": amt})
            channel_slug = f"sources/ac-channel-{period}-{CHANNEL_KEYS[channel]}"
            add(channel_slug, f"奥维 A · {channel} · {period}", "market_channel",
                {"table": "public.kt_online_monthly_fact", "channel": channel, "period": period}, snapshot=period)
            obs_slug = f"sources/ac-sales-{period}-{code.lower()}-{CHANNEL_KEYS[channel]}"
            add(obs_slug, f"{code} · {period} · {channel}量额", "market_observation",
                {"model_code": code, "period": period, "table": "public.kt_online_monthly_fact", **observations[-1]},
                [("渠道及月份", channel_slug)], period)
            detail_links.append((channel + "观测", obs_slug))
            totals[channel][0] += Decimal(qty)
            totals[channel][1] += Decimal(amt)
        q = sum(Decimal(o["quantity"]) for o in observations)
        a = sum(Decimal(o["amount_cny"]) for o in observations)
        if q != Decimal(m["两渠道销量台"]) or abs(a - Decimal(m["两渠道销额元"])) >= Decimal("0.005"):
            raise ValueError(f"Channel reconciliation failed for {code}")
        obj = {"model_code": code, "period": period,
               "parameter_record": param_record,
               "manufacturer_statements": {"table": "public.model_point_comparison", "row_id": c["原表行ID"],
                   "brand_as_supplied": c["品牌"], "category_as_supplied": c["分类"],
                   "updated_at": c["原表更新时间"], "slots": slots},
               "sales_record": {"table": "public.kt_online_monthly_fact", "by_channel": observations,
                   "quantity": m["两渠道销量台"], "amount_cny": m["两渠道销额元"],
                   "weighted_avg_price_cny": m["两渠道成交均价元"]}}
        add(snap, f'{code} · {period} · {p["model_name"]} · 来源事实', "sku_month_facts", obj,
            detail_links, period)
        snapshot_by_sku[code] = snap
        counts["manufacturer_statements"] += len(slots)
        counts["channel_observations"] += len(observations)
    add(base, f"奥维 A 空调 SKU 事实批次 · {period}", "fact_batch",
        {"period": period, "sku_count": len(params), "channels": CHANNELS,
         "quantity_by_channel": {c: str(v[0]) for c, v in totals.items()},
         "amount_cny_by_channel": {c: str(v[1]) for c, v in totals.items()},
         "semantics": "参数按来源保留空值和短横线；宣传文字为厂家原文；渠道无记录时保持缺失。"},
        snapshot=period)
    manifest = {"schema": SCHEMA, "period": period, "source_id": "default", "sku_count": len(params),
                "source_sha256": {k: sha(p.read_bytes()) for k, p in
                                  (("parameters", params_file), ("claims", claims_file), ("market", market_file))},
                "pages": {s: sha(v.encode()) for s, v in sorted(pages.items())},
                "snapshots": snapshot_by_sku, "links": sorted(expected_links), "counts": dict(counts)}
    return pages, manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("parameters", "claims", "market", "out"):
        ap.add_argument("--" + key, type=Path, required=True)
    ap.add_argument("--period", required=True)
    args = ap.parse_args()
    pages, manifest = build(args.parameters, args.claims, args.market, args.period)
    root = args.out / "pages"
    existing = {p.relative_to(root).with_suffix("").as_posix() for p in root.rglob("*.md")}
    if existing - pages.keys():
        raise ValueError("Output contains other pages; choose a clean staging directory")
    for slug, text in pages.items():
        dest = root / (slug + ".md")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"sku": manifest["sku_count"], "pages": len(pages), "links": len(manifest["links"]),
                      **manifest["counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
