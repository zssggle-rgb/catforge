"""Load reviewed model facts by exact identity, bound to the base release."""

from collections import defaultdict
from math import isfinite

from tools.sku_competition.matching import Reason
from tools.value_battlefields.markets import require


def apply_reviews(document, products, cfg, snapshot):
    require((document["category_code"], document["project_id"], document["snapshot"]) ==
            (cfg["category_code"], cfg["project_id"], snapshot), "补充证据的范围与快照不符")
    seen = set()
    for record in document["models"]:
        sku = record["sku"]
        require(sku in products and sku not in seen, "补充证据含未知或重复 SKU")
        seen.add(sku)
        p = products[sku]
        require((record["brand"], record["model"]) == (p.row["品牌"], p.row["型号"]), "补充证据型号不符")
        if "area" in record:
            a = record["area"]
            low, high = a["min_m2"], a["max_m2"]
            require(0 < low <= high and isfinite(high) and a["source"], "推荐面积缺范围或来源")
            p.area = low, high, a["source"]
        if "replacement" not in record:
            continue
        replacement = record["replacement"]
        require(replacement["previous_core"] == list(dict.fromkeys(
            r.name for rs in p.by_code.values() for r in rs if r.question in p.core)), "原画像已变更，须重新核对")
        evidence = defaultdict(list)
        for f in replacement["reasons"]:
            code = f["criterion"]
            require(code in cfg["labels"] and all(f[k] for k in ("question", "name", "text", "claim", "quote", "source")),
                    "复核理由缺定义或原文依据")
            evidence[code].append(Reason(f["question"], 2, f["name"], f["text"], code, f["point"],
                                         f["claim"], f["source"], f["quote"], f["standard"], frozenset(),
                                         frozenset(f["tasks"]), frozenset(), frozenset(), False))
        require(bool(evidence) and replacement["proposal"] and replacement["source"], "复核画像为空")
        p.review_source = replacement["source"]
        p.by_code = evidence
        p.core = list(dict.fromkeys(r.question for rs in evidence.values() for r in rs))
        p.proposal = replacement["proposal"]
        p.drivers = ""
        p.support = set()
