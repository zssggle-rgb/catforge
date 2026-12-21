"""Compact evidence for market roles. Never infer purchase or willingness to pay."""
from collections import defaultdict


def signals(groups, allowed, topics, drivers):
    result = defaultdict(list)
    for group_id, group in groups.items():
        if not group["items"].keys() <= allowed:
            continue
        for track_id, decision in group["checks"].items():
            if decision["decision"] not in {"candidate", "watch"}:
                continue
            track = group["tracks"][track_id]
            kind, *keys = track["key"]
            name = topics.get(keys[-1]) if kind == "lead" else drivers.get(keys[-1])
            if not name:
                continue
            for sku in track["refs"].keys() & allowed:
                result[sku].append(dict(group=group_id, track=track_id, key=track["key"],
                                        name=name, decision=decision["decision"], warnings=decision["warnings"]))
    return result


def attach_roles(cards, markets, groups, allowed, topics, drivers):
    observations = signals(groups, allowed, topics, drivers)
    for sku, card in cards.items():
        market = markets.get(card["segment"])
        candidates = []
        labels = defaultdict(list)
        if market and set(market["total"]["skus"]) <= allowed:
            for arena, item in sorted(card["fields"].items()):
                field = market["fields"][arena]
                for code in sorted(item["direct"]):
                    row = field["drivers"].get(code)
                    if not row or sku not in row["claim"]["support"]:
                        continue
                    focus, claim = row["focus"], row["claim"]
                    core = focus["market"]["core_candidate"]
                    local = focus["arena"]["core_candidate"]
                    base = claim["status"] == "base_candidate"
                    if not any((core, local, base)):
                        continue
                    name = drivers[code]
                    candidates.append(dict(arena=arena, code=code, name=name, market_core=core,
                                           arena_core=local, base=base, bounds=claim["sku_bounds"]))
                    if core:
                        labels["细分市场核心候选"].append(name)
                    if local and not core:
                        labels[topics[arena] + "战场核心候选"].append(name)
                    if base:
                        labels["基础候选"].append(name)
        for row in observations[sku]:
            label = "新兴供给候选" if row["decision"] == "candidate" else "供给变化待观察"
            labels[label].append(row["name"])
        card["role_evidence"] = dict(candidates=candidates, observations=observations[sku])
        phrases = [label + "为" + "、".join(dict.fromkeys(names)) for label, names in labels.items()]
        card["role_summary"] = "。".join(phrases) + "。仅据供给与宣传判断，购买动机待验证。" if phrases else ""
