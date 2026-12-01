"""Allocate an observed month's volume and revenue within a reviewed AC graph."""

import argparse
import json
from pathlib import Path

from ac_allocation.inputs import digest, load_items, read_json
from ac_allocation.model import evaluate
from ac_allocation.report import save_results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("graph", "manifest", "sources", "match-receipt", "out"):
        p.add_argument("--" + key, required=True, type=Path)
    p.add_argument(
        "--rules",
        type=Path,
        default=Path(__file__).with_name("ac_allocation") / "rules.json",
    )
    p.add_argument("--sku", action="append", help="仅输出指定型号，竞品仍来自完整样本")
    a = p.parse_args()
    graph, items = load_items(a.graph, a.manifest, a.sources, a.match_receipt)
    selected = sorted(set(a.sku or items))
    if not set(selected) <= items.keys():
        p.error("选取的型号不在图谱内")
    rules = read_json(a.rules)
    if not (
        0 < rules["min_factor"] <= 1 <= rules["max_factor"]
        and rules["min_peers"] >= 1
        and rules["price_window"] in rules["windows"]
        and rules["strength"] in rules["strengths"]
        and 0 < rules["pressure_step"] < 0.5
        and min(rules["windows"]) > 0
        and min(rules["strengths"]) >= 0
        and rules["price_advantage"] > 0
    ):
        raise ValueError("校正规则配置无效")
    records = {k: evaluate(items[k], items, rules) for k in selected}
    meta = dict(
        period=graph["period"],
        category_code=graph["category_code"],
        project_id=graph["project_id"],
        version=rules["version"],
        membership_version=graph["version"],
        review_status="model_estimate",
        graph_sha256=digest(a.graph),
        rules_sha256=digest(a.rules),
        program_sha256={
            p.name: digest(p)
            for p in [
                Path(__file__),
                *sorted(Path(__file__).with_name("ac_allocation").glob("*.py")),
            ]
        },
        source_hashes=graph["source_hashes"],
        match_receipt_sha256=digest(a.match_receipt),
        scope="full" if set(selected) == items.keys() else "sample",
        rules=rules,
        all_skus=len(items),
        all_memberships=sum(len(i.prior) for i in items.values()),
    )
    summary = save_results(a.out, meta, records, graph["profiles"])
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
