"""Build both directions of the SKU graph from a complete, scored category batch."""
import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from category_link_views import write_table
from graph_material import save_batch, sha, write_lines


COMPARISONS = "逐对筛选.tsv.gz"
ROSTER = "竞品名单.json"
EVIDENCE = "evidence.jsonl.gz"


def build(batch: Path, out: Path) -> dict:
    """Keep upstream decisions and original audit rows, including targets with zero peers."""
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    roster = json.loads((batch / ROSTER).read_text(encoding="utf-8"))
    if len(roster) != manifest["pool_skus"] or len(roster) != manifest["targets"]:
        raise ValueError("需要同一批次的完整型号清单，有限目标试算不能构建全品类反向索引")
    scope = {key: manifest[key] for key in ("project_id", "category_code", "period",
                                             "rule_version", "review_status", "confidence")}
    fingerprints = {name: sha(batch / name) for name in ("manifest.json", ROSTER, COMPARISONS, EVIDENCE)}
    seen = set()
    states = Counter()
    target_comparisons = Counter()
    markets_by_pair = defaultdict(dict)
    with gzip.open(batch / COMPARISONS, "rt", encoding="utf-8-sig", newline="") as stream:
        for record_no, row in enumerate(csv.DictReader(stream, delimiter="\t"), 1):
            target, peer, field = row["目标"], row["对手"], row["战场"]
            key = (target, peer, field)
            if (target == peer or key in seen or target not in roster or peer not in roster
                    or field not in roster[target]["markets"] or field not in roster[peer]["markets"]):
                raise ValueError(f"无效的目标、对手或共同战场 {key}")
            seen.add(key)
            states[row["状态"]] += 1
            target_comparisons[target] += 1
            if row["状态"] != "通过":
                continue
            reasons = json.loads(row["证据"])["purchase_matches"]
            if not reasons or any(not (r["target"] and r["peer"]) for r in reasons.values()):
                raise ValueError(f"缺双方共同购买理由的引文 {key}")
            rank = int(row["名次"])
            ranked = roster[target]["markets"][field]["passed"]
            if not 1 <= rank <= len(ranked) or ranked[rank - 1] != peer:
                raise ValueError(f"场内名单与逐对名次不一致 {key}")
            markets_by_pair[target, peer][field] = {
                "rank": rank, "purchase_matches": reasons, "channels": row["渠道"],
                "target_price": row["目标可比价"], "peer_price": row["对手可比价"],
                "known_score": row["可算分"], "unknown_score": row["未知分"],
                "comparison_record": record_no,
            }
    expected = sum(len(m["passed"]) for product in roster.values() for m in product["markets"].values())
    if (len(seen) != manifest["pair_rows"] or states != Counter(manifest["states"])
            or states["通过"] != expected or len(markets_by_pair) != manifest["unique_passed"]):
        raise ValueError("逐对筛选记录与上游批次总数不符")

    outgoing = defaultdict(list)
    incoming = defaultdict(list)
    for target, peer in sorted(markets_by_pair):
        outgoing[target].append(peer)
        incoming[peer].append(target)
    for sku, product in roster.items():
        if sorted(product["passed"]) != outgoing[sku]:
            raise ValueError(f"逐款通过名单与场内记录不符 {sku}")

    def generate(stage):
        write_lines(stage / "competitor_edges.jsonl", (
            dict(**scope, target_sku=target, competitor_sku=peer, battlefields=markets_by_pair[target, peer])
            for target, peer in sorted(markets_by_pair)
        ))
        write_table(stage / "逐对竞品.tsv",
                    ["目标SKU","目标品牌","目标型号","对手SKU","对手品牌","对手型号","战场","名次","渠道",
                     "目标可比价","对手可比价","筛选记录序号"],
                    ([a,roster[a]["brand"],roster[a]["model"],b,roster[b]["brand"],roster[b]["model"],
                      field,r["rank"],r["channels"],r["target_price"],r["peer_price"],r["comparison_record"]]
                     for (a,b), markets in sorted(markets_by_pair.items()) for field,r in sorted(markets.items())))
        write_lines(stage / "sku_competitors.jsonl", (
            dict(**scope, sku=sku, brand=product["brand"], model=product["model"],
                 comparisons=target_comparisons[sku], competitors=outgoing[sku], competitor_of=incoming[sku])
            for sku, product in sorted(roster.items()) if outgoing[sku] or incoming[sku]
        ))
        isolated = [sku for sku in sorted(roster) if not outgoing[sku] and not incoming[sku]]
        write_lines(stage / "无竞品关系统计明细.jsonl", (
            dict(sku=sku, brand=roster[sku]["brand"], model=roster[sku]["model"], comparisons=target_comparisons[sku])
            for sku in isolated
        ))
        return dict(**scope, version="sku-competitor-graph-v2", source_files=fingerprints,
                    linked_skus=len(roster) - len(isolated), isolated_skus=len(isolated),
                    comparison_records=len(seen), decisions=dict(states), sku_count=len(roster),
                    directed_pairs=len(markets_by_pair), without_peers=sum(not outgoing[k] for k in roster),
                    without_candidates=sum(not target_comparisons[k] for k in roster))

    return save_batch(out, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.batch, args.out), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"竞品图生成失败：{error}\n")
