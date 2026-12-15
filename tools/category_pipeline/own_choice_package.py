"""Replay an incremental review and produce a directed, unpublished purchase graph."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
import json
from pathlib import Path

from acceptance import read, require, same_ids
from own_choices import calculate, freeze, partition
from purchase_graph import build_relations
from run import digest, fingerprint, write_state


def check_edge(edge, roster, weekly, profile_only):
    a, b = edge["anchor"], edge["peer"]
    for side, key in (("anchor", a), ("peer", b)):
        source = edge["sources"][side]
        require(source["sku"] == key and source["model"] == roster[key]["model_name"]
                and source["positioning"]["evidence_id"], "关联型号或证据不符")
    require(edge["reason"] and all(edge["decision"].get(k) for k in
            ("task", "required", "preference", "gain", "tradeoff")), "缺少选购条件")
    quote = edge["quote"]
    if a in profile_only:
        require(edge.get("task_proof") and edge["types"][0] != "直接竞品", "补充型号须有双端原文")
    if not quote:
        require(edge["channel"] is None and edge["types"] in (["场景竞品"], ["方案竞品"]), "缺价不能判断价差或直接竞品")
        return
    require(len(quote["sources"]) == 2 and edge["channel"], "缺少双端价格来源")
    prices = []
    for sku, ref, side in zip((a, b), quote["sources"], ("anchor", "peer")):
        record = weekly[ref]
        price = Decimal(record["average_price_cny"])
        require((record["model_code"], record["period_label"], record["channel"]) ==
                (sku, edge["period"], edge["channel"]) and Decimal(record["quantity_units"]) > 0
                and price > 0 and quote[side] == f"{price:.2f}", "成交证据与关系不符")
        prices.append(price)
    gap = prices[1] - prices[0]
    expected = [] if quote["in_budget"] else ["升级竞品" if gap > 0 else "降级竞品"]
    require(quote["difference"] == f"{gap:+.2f}" and edge["types"][1:] == expected,
            "价格方向或差额不符")


def index_relations(records, inputs):
    indexes, sources = {}, {}
    for code, data in inputs.items():
        roster, subjects, peers = partition(data)
        indexes[code] = dict(outgoing={s: [] for s in subjects}, incoming=defaultdict(list))
        sources[code] = (roster, set(peers), {r["id"]: r["data"] for r in data["metrics"]["nodes"]},
                         set(map(tuple, data["metrics"]["pool_pairs"])))
    seen = set()
    for edge in records:
        code, a, b = edge["category_code"], edge["anchor"], edge["peer"]
        group = indexes[code]
        roster, peers, weekly, existing = sources[code]
        require(a in group["outgoing"] and b in peers and (code, a, b) not in seen
                and (a, b) not in existing, "关系重复、覆盖旧关系或超出外牌池")
        seen.add((code, a, b))
        check_edge(edge, roster, weekly, inputs[code]["profiles"])
        group["outgoing"][a].append(b)
        group["incoming"][b].append(a)
    return indexes


def package(source, calculations, output, codes):
    output.mkdir(parents=True, exist_ok=False)
    report = dict(status="pending_business_review", mode="own_purchase_increment", categories={})
    rows, targets, inputs = [], set(), {}
    for code in sorted(codes):
        folder = (calculations / code).resolve()
        inputs[code] = data = read(source / (code + ".json"))
        _, subjects, peers = partition(data)
        summary = read(folder / "运行摘要.json")
        receipt = read(folder / "review.json")
        require(digest(folder / "运行摘要.json") == receipt["summary_sha256"]
                and summary["source_sha256"] == fingerprint(data) and code == summary["category_code"]
                and summary["minimum_competitors"] == 3 and receipt["choice_review_sha256"],
                "复核版本与输入不符")
        same_ids(subjects, [r["sku"] for r in receipt["rows"]], "补充本品")
        rows.extend(receipt["rows"])
        targets.update((code, peer) for peer in peers)
        group = dict(counts={r["sku"]: r["choice_pass"] for r in receipt["rows"]},
                     snapshot=summary["snapshot"], ranking=str(folder),
                     choice_review_sha256=receipt["choice_review_sha256"])
        report["categories"][code] = dict(brands={"own": group}, summary_sha256=receipt["summary_sha256"],
                release_sha256=data["release_sha256"], metric_sha256=data["metric_sha256"],
                choice_sha256=data["choice_sha256"], period=summary["period"], version=summary["version"],
                peers=len(peers), original_pairs=len(data["metrics"]["pool_pairs"]))
    build_relations(output, report, rows, peer_scope=targets)
    with (output / "pool-relations.jsonl").open(encoding="utf-8") as stream:
        records = list(map(json.loads, stream))
    indexes = index_relations(records, inputs)
    write_state(output / "index.json", indexes)
    report["index_sha256"] = digest(output / "index.json")
    for code, index in indexes.items():
        group = report["categories"][code]
        counts = group["brands"]["own"]["counts"]
        require({k: len(v) for k, v in index["outgoing"].items()} == counts, "逐款关系数不符")
        group.update(subjects=len(counts), edges=sum(counts.values()), minimum=min(counts.values()),
                     reached_peers=len(index["incoming"]))
    path = output / "pool-skus.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report["sku_sha256"] = digest(path)
    if not report["purchase_graph"]["coverage_met"]:
        report["status"] = "blocked"
    write_state(output / "pool-report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "prepare", "review", "package"))
    parser.add_argument("deployment", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("calculations", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--metric-root", type=Path)
    parser.add_argument("--manufacturer-rows", type=Path)
    args = parser.parse_args()
    groups = read(args.deployment)["categories"]
    if args.action == "freeze":
        require(args.bundle and args.metric_root and args.manufacturer_rows, "缺少来源目录或厂家行")
        rows = read(args.manufacturer_rows)
        base = args.bundle.resolve(strict=True)
        primary = read(base / "release.json")
        main_code = primary["scope"]["category_code"]
        args.source.mkdir(parents=True, exist_ok=False)
        for code in groups:
            folder = base if code == main_code else base / code
            if code != main_code:
                require(primary["category_releases"][code] == digest(folder / "release.json"), "授权入口已变更")
            data = freeze(folder, args.metric_root / code, rows.get(code, {}))
            require(data["scope"]["category_code"] == code, "品类不符")
            partition(data)
            write_state(args.source / (code + ".json"), data)
        require(args.bundle.resolve(strict=True) == base, "导出期间正式入口已变更，请重新冻结")
        return
    if args.action == "package":
        require(args.output is not None, "请指定独立的输出目录")
        print(package(args.source, args.calculations, args.output, groups)["purchase_graph"])
        return
    for code, item in groups.items():
        data = read(args.source / (code + ".json"))
        counts = calculate(code, item, data, (args.calculations / code).resolve(), review=args.action == "review")
        print(code, len(counts), sum(counts.values()), "below_three", sum(n < 3 for n in counts.values()), flush=True)


if __name__ == "__main__":
    main()
