"""Load reviewed model facts by exact identity, bound to the base release."""

from collections import defaultdict
from math import isfinite

from tools.sku_competition.matching import Reason, label_benefits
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
        rule = cfg.get("comparison_range", {})
        interval = record.get("comparison_range")
        legacy = rule.get("legacy_fields")
        if legacy and legacy["field"] in record:
            require(interval is None, "型号有重复的适用范围")
            raw = record[legacy["field"]]
            interval = dict(metric=rule["metric"], unit=rule["unit"], min=raw[legacy["min"]],
                            max=raw[legacy["max"]], source=raw["source"])
        if interval is not None:
            require(rule and all(interval[k] == rule[k] for k in ("metric", "unit")), "适用范围的指标或单位不符")
            low, high = interval["min"], interval["max"]
            require(all(type(x) in (float, int) and isfinite(x) for x in (low, high)) and low <= high
                    and ("min_exclusive" not in rule or low > rule["min_exclusive"])
                    and interval["source"].strip(), "适用范围或来源无效")
            p.comparison_range = low, high, interval["source"]
        if "replacement" not in record:
            continue
        replacement = record["replacement"]
        require(replacement["previous_core"] == list(dict.fromkeys(
            r.name for rs in p.by_code.values() for r in rs if r.question in p.core)), "原画像已变更，须重新核对")
        evidence = defaultdict(list)
        for f in replacement["reasons"]:
            code = f["criterion"]
            require((not code or code in cfg["labels"]) and all(f[k] for k in ("question", "name", "text", "point", "claim", "quote", "source")),
                    "复核理由缺定义或原文依据")
            evidence[code].append(Reason(f["question"], 2, f["name"], f["text"], code, f["point"],
                                         f["claim"], f["source"], f["quote"], f["standard"], frozenset(),
                                         frozenset(f["tasks"]), frozenset(), frozenset(), False))
        require(bool(evidence) and replacement["proposal"] and replacement["source"], "复核画像为空")
        p.review_source = replacement["source"]
        p.by_code = evidence
        label_benefits(p, cfg)
        p.core = list(dict.fromkeys(r.question for rs in evidence.values() for r in rs))
        # Core names must match the replaced reasons, so no stale pre-replacement name survives.
        p.question_names = {r.question: r.name for rs in evidence.values() for r in rs}
        p.proposal = replacement["proposal"]
        p.drivers = ""
        p.support = set()
