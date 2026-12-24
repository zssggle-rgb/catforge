"""Supplement a sparse choice review without changing the signed first-round evidence."""
from typing import TypedDict

from acceptance import require
from purchase_graph import decision_input


class Supplement(TypedDict):
    offers: list[dict]
    previous: dict
    checks: dict


def _offers(shard, config, summary, scope, subjects):
    from tools.sku_competition.alternative_tasks import alternatives
    from tools.sku_competition.competition import load

    brand, _, cfg, market, products, prices, _, refs, _, cuts, _, snapshot, hashes, *_ = load(
        config, shard / "rank-brand-1-bind.json")
    require(brand == summary["brand"] and snapshot == summary["snapshot"] and
            cfg["category_code"] == summary["category_code"] and market["period"] == summary["period"] and
            all(summary["input_hashes"].get(k) == v for k, v in hashes.items()), "任务补查与在审快照不符")
    require(set(subjects) <= set(scope["eligible_anchors"]), "补查主体超出机型池")
    excluded = set(summary["excluded_brand_group"])
    peers = [products[k] for k in scope["candidates"]]
    require(all(p.row["品牌"] not in excluded for p in peers), "补查对手包含同组品牌")
    return {sku: alternatives(cfg["category_code"], products[sku], peers, market,
                              cuts[products[sku].row["基础市场"]], prices, refs, scope["measurement_conflicts"])
            for sku in subjects}


def _packet(summary, sku, edges):
    sources, checks, evidence = {}, {}, {}
    for edge in edges:
        peer = edge["peer"]["sku"]
        left, right = "本/" + peer, "候/" + peer
        sources[left], sources[right] = edge["anchor"], edge["peer"]
        checks[peer] = dict(source_groups=[[left], [right]])
        evidence[peer] = decision_input(edge)
    return dict(id=sku, stage="purchase_decisions", alternative_task=True, category=summary["category_code"],
                period=summary["period"], checks=checks, sources=sources, evidence=evidence)


def _passes(group):
    return sum(v["status"] == "pass" for v in group.values())


def supplement(shard, config, summary, scope, decisions, extra, evaluate, *, retrieve=None) -> dict[str, Supplement]:
    """Stop at the target or at exhaustion. Never turn a failed assessment into a pass by counting it twice."""
    minimum = summary["minimum_competitors"]
    short = [sku for sku in scope["eligible_anchors"] if _passes(decisions.get(sku, {})) < minimum]
    if not short:
        return {}
    offers = retrieve(short) if retrieve else _offers(shard, config, summary, scope, short)
    require(set(offers) == set(short), "任务补查主体不符")
    if retrieve:
        allowed = set(scope["candidates"])
        require(all(e["anchor"]["sku"] == sku and e["peer"]["sku"] in allowed
                    for sku, edges in offers.items() for e in edges), "任务补查越界")
    pending = {}
    for sku, edges in offers.items():
        accepted = {k for k, v in decisions.get(sku, {}).items() if v["status"] == "pass"}
        pending[sku] = [e for e in edges if e["peer"]["sku"] not in accepted]
    audit = {}
    while pending:
        batch = {sku: edges[:4] for sku, edges in pending.items() if edges}
        if not batch:
            break
        checks = evaluate([_packet(summary, sku, edges) for sku, edges in batch.items()])
        pending = {sku: edges[4:] for sku, edges in pending.items() if len(edges) > 4}
        for sku, edges in batch.items():
            group = decisions.setdefault(sku, {})
            record = audit.setdefault(sku, Supplement(offers=[], previous={}, checks={}))
            record["offers"].extend(edges)
            for peer, verdict in checks[sku].items():
                require(peer not in record["checks"] and group.get(peer, {}).get("status") != "pass",
                        "补查对手重复或试图替换已通过关系")
                record["checks"][peer] = verdict
                if peer in group:
                    record["previous"][peer] = group[peer]
                    if verdict["status"] != "pass":
                        continue
                else:
                    extra.setdefault(sku, {})[peer] = verdict
                group[peer] = verdict
            if _passes(group) >= minimum:
                pending.pop(sku, None)
    return audit
