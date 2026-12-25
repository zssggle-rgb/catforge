"""Rebuild and independently verify the additional basis against a pinned factory snapshot."""
import argparse
from pathlib import Path

import choice_links
import choice_review
import driver_basis
import driver_basis_check
from choice_audit import replay
from claim_order import usage
from comparison_order import bounded
from intake import identifier, require
from recompute_evidence import Frozen
from role_evidence_order import seal
from run import digest, fingerprint


def rebuild(frozen, out, model, cache=None):
    before = frozen.load("basis")
    needs = frozen.load("needs")
    ground = frozen.load("grounding")
    require(ground["source"]["needs"] == frozen.assets["needs"]["files"]["graph"], "需求版本不匹配")
    data = dict(scope=frozen.scope, docs=frozen.originals(), facts=frozen.load("facts"),
                ground=ground, diff=frozen.load("differences"), pins=before["source"])
    skus = sorted(data["docs"])
    keys = {(s, v[0]["sku"]) for s, v in frozen.load("peers")["tracking"]["main"].items() if v}
    require(keys == {(s, t) for s, peers in before["comparisons"].items()
                     for t, p in peers.items() if p["relation"]["rank"] == 1}, "排名方向不一致")
    driver_basis_check.verify(before, data, skus)
    rows = choice_links.candidates(before, data["docs"], needs)
    calls = cache or out / "calls"
    limit = 4 * sum(1 for _ in choice_review.batches(rows, needs))
    ask = replay(calls, model) if cache else bounded(model, calls, limit)
    votes = choice_review.review(rows, ask, needs)
    data.update(needs=needs, choice_reviews=votes)
    graph = driver_basis.generate(data, skus)
    counts = driver_basis_check.verify(graph, data, skus)
    extra = []
    strict = 0
    for s, peers in graph["comparisons"].items():
        for t, pair in peers.items():
            if pair["relation"]["rank"] == 1 and any(r["routes"] for r in pair["reasons"].values()):
                strict += 1
            extra.extend(pair.get("choices", {}).values())
    original = {s: {t: {k: v for k, v in pair.items() if k != "choices"} for t, pair in peers.items()}
                for s, peers in graph["comparisons"].items()}
    require(before == dict(graph, comparisons=original), "原图其他内容发生变化")
    files = dict(graph=seal(out / "graph.json", graph), reviews=seal(out / "reviews.json", votes))
    files["extra"] = seal(out / "extra.json", extra)
    receipt = dict(source=frozen.pin, edition=frozen.snapshot["edition"], scope=frozen.scope,
                   base=before["source"], needs=ground["source"]["needs"],
                   publishable=False, model=model, replay=bool(cache), counts=counts,
                   files=files, unchanged=fingerprint(before), strict=strict, directions=len(keys),
                   usage=usage(calls), program={k: digest(Path(__file__).with_name(k + ".py"))
                   for k in ("choice_recompute", "choice_review", "choice_links", "choice_links_check",
                             "driver_basis", "driver_basis_check", "evidence_scope", "check_evidence_scope",
                             "choice_audit", "comparison_order")})
    seal(out / "receipt.json", receipt)
    print(receipt["edition"][:12], len(skus), len(keys), strict, counts["pairs"],
          {k: v for k, v in counts.items() if k.startswith("choice_")}, files, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", nargs=2, action="append", required=True, metavar=("SNAPSHOT", "SHA"))
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False)
    for path, sha in args.source:
        frozen = Frozen(Path(path), sha)
        category = identifier(frozen.scope["category_code"])
        out = args.out / category
        out.mkdir()
        cache = args.replay / category / "calls" if args.replay else None
        rebuild(frozen, out, args.model, cache)


if __name__ == "__main__":
    main()
