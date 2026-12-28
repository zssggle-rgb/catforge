"""Bind private, source-indexed review responses to the corresponding factory bundle."""
import argparse
import hashlib
import json
from pathlib import Path

from catforge_gtm.catalog import canonical_hash, require
from catforge_gtm.sku_brief import Bundle, UNSAFE_DEMO, product_context, validate_rows
from catforge_gtm.sku_competition import Study
from catforge_gtm.sku_desk import Desk, ImageEvidence, binding, validate_desk
from ops.sku_desk import image_materials, task


def merge(bundle, model, report, source, sent, chapters, images=None):
    x = Study.model_validate(report["data"]["sku_report"])
    require(sent == task(report, source, images), "送审输入已改变")
    identity = source["identity"]
    require(x.business and x.business.identity == identity and x.business.review, "缺少原始业务分析")
    item = bundle.items[identity]
    require(item.identity == identity and item.binding == canonical_hash(product_context(x)), "购买依据错版")
    validate_rows(item.rows, source["claims"])
    require(item.method == "choice-brief-v3", "仅支持带原句的复核版本")
    instructions = hashlib.sha256(Path(__file__).with_name("sku_desk.md").read_bytes()).hexdigest()
    proofs = {k: ImageEvidence.model_validate(v) for k, v in (images or {}).items()}
    chapters = dict(chapters)
    summaries = chapters.pop("summaries", None)
    require(summaries, "新审阅须分别提供八章小结和全部明细")
    desk = Desk(binding=binding(x, identity, proofs), images=proofs, claims=canonical_hash(source["claims"]),
                model=model, instructions=instructions, chapters=chapters, summaries=summaries)
    # Full evidence and exact authorised quote checks run again when opening the package.
    validate_desk(desk, x, identity, source["claims"], UNSAFE_DEMO, prepared=True)
    return item.model_copy(update={"desk": desk})


def bind(bundle_path, responses, tasks, reports, sources, target, model, images=None):
    bundle = Bundle.model_validate_json(bundle_path.read_bytes())
    updated = dict(bundle.items)
    seen = set()
    for f in sorted(responses.glob("*.json")):
        try:
            args = [json.loads((d / f.name).read_bytes()) for d in (reports, sources, tasks, responses)]
            item = merge(bundle, model, *args, images=image_materials(images, f.stem))
            require(item.identity not in seen, "主品与对照组重复")
            seen.add(item.identity)
            updated[item.identity] = item
        except ValueError as exc:
            raise ValueError(f"{f.stem} {exc}") from exc
    require(seen and {p.name for p in responses.glob("*.json")} == {p.name for p in tasks.glob("*.json")},
            "送审与返回文件不一致")
    with target.open("xb") as file:
        file.write(Bundle(items=updated).model_dump_json().encode())
    return hashlib.sha256(target.read_bytes()).hexdigest()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("bundle_path", "responses", "tasks", "reports", "sources", "target"):
        p.add_argument(arg, type=Path)
    p.add_argument("--model", required=True)
    p.add_argument("--images", type=Path)
    print(bind(**vars(p.parse_args())))
