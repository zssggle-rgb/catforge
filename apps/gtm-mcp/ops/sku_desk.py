"""Prepare a local review task from an authorised replay. No service or external client."""
import argparse
import json
from pathlib import Path


def task(report, source):
    x = report["data"]["sku_report"]
    product, *peers = x["products"]
    if (source["identity"] != x["business"]["identity"]
            or source["category_code"] != report["scope"]["category_code"]):
        raise ValueError("产品依据与回放版本不一致")
    ledger = x["price_volume_analysis"]
    trades = {t["sku"]: t for t in ledger["trades"]}
    rows = {}
    for i, p in enumerate([product, *sorted(peers, key=lambda v: v["sku"])]):
        key = f"P{i}"
        rows[key] = dict(型号=p["name"], 主要问题=p["lead"],
                         参数=source["context"][key]["参数"],
                         承诺={k: v for k, v in source["claims"].items() if k.startswith(key+".")},
                         成交={k: v for k, v in trades[p["sku"]].items() if k != "sku"})
    others = {f"X{i+1}": {k: v for k, v in a.items() if k not in {"sku", "evidence"}}
              for i, a in enumerate(x["context"]["alternatives"])}
    return dict(品类=source["category_code"], 渠道=ledger["channel"], 周期=ledger["weeks"],
                产品=rows, 补充观察=others, 成交复算=report["report"]["sections"][6],
                缺报=[t for t in report.get("gaps", ()) if "成交" in t])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ("reports", "sources", "target"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    args.target.mkdir(mode=0o700, exist_ok=False)
    for source in sorted(args.sources.glob("*.json")):
        result = task(json.loads((args.reports / source.name).read_bytes()), json.loads(source.read_bytes()))
        (args.target / source.name).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
