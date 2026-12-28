"""Prepare a local review task from an authorised replay. No service or external client."""
import argparse
import hashlib
import json
from pathlib import Path


def image_materials(path, stem):
    """Recheck raw bytes against the frozen review manifest, never accepting reviewer-supplied URLs."""
    if not path or not (path / (stem + ".json")).exists():
        return {}
    from catforge_gtm.sku_desk import ImageEvidence
    entries = json.loads((path / (stem + ".json")).read_bytes())
    proofs = {}
    for key, raw in entries.items():
        item = ImageEvidence.model_validate(raw)
        image = path / (str(item.image_id) + ".jpg")
        if image.is_symlink() or hashlib.sha256(image.read_bytes()).hexdigest() != item.sha256:
            raise ValueError("原图摘要与复核记录不符")
        proofs[key] = item.model_dump(mode="json")
    return proofs


def task(report, source, images=None):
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
    for rival in others.values():
        rival["passages"] = [text for _, text in rival.get("passages", ())]
    extra = {"补充规格": images} if images else {}
    return dict(**extra, 品类=source["category_code"], 渠道=ledger["channel"], 周期=ledger["weeks"],
                产品=rows, 补充观察=others, 固定样本=ledger.get("samples", []), 成交复算=report["report"]["sections"][6],
                缺报=[t for t in report.get("gaps", ()) if "成交" in t])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ("reports", "sources", "target"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--images", type=Path)
    args = parser.parse_args()
    args.target.mkdir(mode=0o700, exist_ok=False)
    for source in sorted(args.sources.glob("*.json")):
        result = task(json.loads((args.reports / source.name).read_bytes()), json.loads(source.read_bytes()),
                      image_materials(args.images, source.stem))
        (args.target / source.name).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
