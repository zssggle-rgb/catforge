"""Reconstruct each decision from both raw votes and independently trace both citations."""
from collections import Counter
from intake import require


def verify(outcomes, observed, reviews, basis):
    cases = {tuple(row["key"]): row for group in ("shared", "gaps") for row in observed[group]}
    results = {tuple(row["key"]): row for row in reviews}
    require(len(cases) == len(observed["shared"]) + len(observed["gaps"]) == len(reviews)
            and results.keys() == cases.keys(), "独立验收范围不一致")
    counts = Counter()
    for sku, directions in outcomes.items():
        for peer, rows in directions.items():
            original = basis["comparisons"][sku][peer]
            require(rows and sku != peer, "空方向或自比")
            for row in rows:
                axis, reasons = row["axis"], row["reasons"]
                key = (sku, axis, peer) if axis else (sku, reasons[0], peer, reasons[1])
                case = cases.pop(key, None)
                require(case and case["rank"] == original["relation"]["rank"]
                        and row["questions"] == case["questions"]
                        and len(reasons) == (0 if axis else 2), "重复、串款、问题或名次错误")
                votes = results[key]["votes"]
                labels = {v["vote"] for v in votes if v}
                expected = "U"
                if len(votes) == 2 and all(votes):
                    require(votes[0]["reversed"] != votes[1]["reversed"], "非双向复核")
                    if len(labels) == 1:
                        expected = next(iter(labels))
                    elif labels == {"D", "P"}:
                        expected = "P"
                require(row["match"] == expected and expected in ("D", "P", "S", "U"), "分歧被错误提升")
                for i, (s, field) in enumerate(((sku, "left"), (peer, "right"))):
                    profile = basis["profiles"][s]
                    quotes = case["quotes"][i]
                    require(quotes and len(quotes) == len(row[field]), "证据被截断")
                    for ref, q in zip(row[field], quotes):
                        source, local = ref.rsplit("/", 1)
                        item = profile["passages"][local]
                        require(q["ref"] == local and source == item["evidence_id"] == q["source"]
                                and q["text"] == item["text"], "引用不属于本方")
                        if reasons:
                            reason = profile["reasons"][reasons[i]]
                            require(local in reason["refs"] and case["reasons"][i] == reason["text"],
                                    "跨购买理由引用")
                counts[("example_" if axis else "reason_") + expected] += 1
    require(not cases, "漏掉了已审方向")
    return dict(sorted(counts.items()))
