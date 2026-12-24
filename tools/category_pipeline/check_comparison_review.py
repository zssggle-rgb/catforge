"""Reconstruct the direct evidence paths without invoking the projection generator."""
from collections import Counter

from catforge_gtm.catalog import require


def check_reference(source, sku, route):
    require(route["sku"] == sku and route["standard"].startswith(sku + "/"), "引文跨机型")
    path = route["standard"].split("/", 1)[1] + "/" + route["point"]
    require(path not in source.get("held_links", {}), "待核关联不得作为直接依据")
    entry = source["demand"][route["standard"]]["response"]["edges"][route["point"]]
    require(entry["role"] == "直接回应" and route["ref"] in entry["anchors"], "购买问题无直接回应")
    point = source["points"][route["point"]]
    require(route["ref"] in point["basis"] and point["name"] == route["label"], "卖点错配")
    fragment = source["passages"][route["ref"]]
    origin = source["sources"][fragment["slot"]]
    require(origin["kind"] == "selling_point" and origin["evidence_id"] ==
            route["evidence_id"] == fragment["evidence_id"], "来源记录不一致")
    require(bool(route["text"]) and route["text"] in (origin.get("description"), fragment["text"])
            and any(fragment["text"] in (origin.get(k) or "") for k in ("title", "description")), "非原文")
    return set(source["standards"][route["standard"]]["codes"])


def check_release(snapshot, basis, differences):
    """Report both denominators and all unreviewed or conflicting cases."""
    pack = snapshot.category_pack
    counts, pending = Counter(), []
    for a in sorted(snapshot.catalog.grant.own):
        before = after = False
        for b in pack.cards.get(a, {}).get("tracking", {}):
            original = differences["products"][a]["peers"][b]["reasons"]
            actual = pack.differences[a, b]
            require(original.keys() == actual.keys(), "购买理由漏项")
            prior = supported = False
            for code, item in actual.items():
                raw = original[code]
                evidence = raw["evidence_pair"] or {}
                require(item["evidence"] == raw["evidence_pair"] and item["decision"] == raw["decision"]
                        and item["state"] == raw["inherited"], "已封存的判读被覆盖")
                counts["items"] += 1
                if evidence.get("left") and evidence.get("right"):
                    prior = True
                    counts["previous"] += 1
                ref = item.get("reference")
                if not ref:
                    continue
                require(not evidence and raw["inherited"] in ("未排入", "未召回"), "重复复核或绕过保留意见")
                left = check_reference(basis[a], a, ref["left"])
                right = check_reference(basis[b], b, ref["right"])
                reason = basis[a]["reasons"][code]
                require(ref["left"]["standard"] in reason["standards"] and ref["left"]["ref"] in reason["refs"]
                        and left & right & set(pack.cards[a]["reasons"][code]["factors"]), "跨题或跨标准拼接")
                votes = ref.get("review", {}).get("votes", [])
                ok = len(votes) == 2 and all(v in ("同", "部") for v in votes)
                require((ref["status"] in ("同一主要利益", "部分利益相通")) == ok
                        and (ref["status"] == "同一主要利益") == (votes == ["同", "同"]), "复核状态越界")
                supported |= ok
                counts[ref["status"]] += 1
                counts["candidates"] += 1
                counts["added"] += int(ok)
            counts["directions"] += 1
            counts["previous_directions"] += int(prior)
            counts["current_directions"] += int(prior or supported)
            if not (prior or supported):
                pending.append([a, b])
            before |= prior
            after |= prior or supported
        counts["own"] += 1
        counts["previous_own"] += int(before)
        counts["current_own"] += int(after)
    return dict(version=snapshot.version, manifest=pack.digest, review=pack.check_digest,
                counts=dict(counts), pending=pending)
