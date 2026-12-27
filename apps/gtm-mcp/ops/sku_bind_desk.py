"""Bind private, source-indexed review responses to the corresponding factory bundle."""
import argparse
import hashlib
import json
from pathlib import Path

from catforge_gtm.benefit_alignment import Proof
from catforge_gtm.catalog import require
from catforge_gtm.sku_brief import Bundle, UNSAFE_DEMO, product_context
from catforge_gtm.sku_competition import Study
from catforge_gtm.sku_desk import Desk, binding, validate_desk
from ops.sku_desk import task


def merge(bundle, model, report, source, sent, chapters):
    x = Study.model_validate(report["data"]["sku_report"])
    require(sent == task(report, source), "送审输入已改变")
    identity = source["identity"]
    require(x.business and x.business.identity == identity and x.business.review, "缺少原始业务分析")
    sides = [x.products[0].sku, *sorted(p.sku for p in x.products[1:])]
    facts = {}
    for key, (level, labels, statement, quotes) in source["claims"].items():
        alias, reason = key.split(".", 1)
        facts[key] = Proof(sku=sides[int(alias[1:])], reason=reason, prominence=level, features=labels,
                           statement=statement, passages=quotes, basis="原句", questions=[],
                           quotes=[str(i) for i in range(len(quotes))])
    item = bundle.resolve(identity, facts, product_context(x))
    require(item.method == "choice-brief-v3", "仅支持带原句的复核版本")
    instructions = hashlib.sha256(Path(__file__).with_name("sku_desk.md").read_bytes()).hexdigest()
    desk = Desk(binding=binding(x, identity), model=model, instructions=instructions, chapters=chapters)
    validate_desk(desk, x, identity, facts, UNSAFE_DEMO)
    return item.model_copy(update={"desk": desk})


def bind(bundle_path, responses, tasks, reports, sources, target, model):
    bundle = Bundle.model_validate_json(bundle_path.read_bytes())
    updated = dict(bundle.items)
    seen = set()
    for f in sorted(responses.glob("*.json")):
        try:
            args = [json.loads((d / f.name).read_bytes()) for d in (reports, sources, tasks, responses)]
            item = merge(bundle, model, *args)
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
    print(bind(**vars(p.parse_args())))
