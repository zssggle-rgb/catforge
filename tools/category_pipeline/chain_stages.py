"""Stage registry for checks and deterministic updates from a frozen semantic decision set."""
import chain_check
import field_links
import field_verify
import market_roles
import peer_links
import peer_verify
import role_verify
import segment_market
import segment_verify
import value_induction
import value_verify
from intake import require
from run import fingerprint

HANDLERS = {
    "values": (value_induction.generate, value_verify.verify),
    "markets": (segment_market.generate, segment_verify.verify),
    "fields": (field_links.generate, field_verify.verify),
    "peers": (peer_links.generate, peer_verify.verify),
    "roles": (market_roles.generate, role_verify.verify),
    "chain": (chain_check.generate, chain_check.verify),
}


def no_model(*args, **kwargs):
    raise RuntimeError("确定性阶段不可调用模型")


def refresh_relations(data, previous=None):
    """Reproject the authorised pool from checked profiles and decisions, never from old ranks.

    A semantic change needs a checked upstream audit before this entry point. An
    old graph is optional and is used only to identify downstream invalidations.
    """
    from field_markets import project
    audit = data["audit"]
    reasons = {r["text"] for doc in data["docs"].values()
               for r in doc["groups"]["reasons"]["value"]["whole"].values()}
    require(audit["votes"].keys() == reasons and fingerprint(audit["votes"]) == audit["fingerprint"],
            "购买理由尚未完成同版归属复核")
    require(set(data["skus"]) == data["docs"].keys() == data["values"]["sources"].keys()
            == data["comparison"]["products"].keys(), "须使用完整的授权画像范围")
    require(data["scope"] == data["comparison"]["scope"] == data["values"]["scope"]
            and all(d["source_sha256"] == data["values"]["sources"][s]
                    for s, d in data["docs"].items()), "画像或证据来源不一致")
    if previous is not None:
        require(all(previous[layer]["scope"][k] == data["scope"][k]
                    for k in ("project_id", "category_code", "brain_id", "source_id")
                    for layer in ("markets", "purposes", "peers")), "不可跨实例刷新")
    current = dict(data)
    current["markets"] = segment_market.generate(current, no_model, 1)
    current["purposes"] = project(current, audit["topics"], audit["votes"])
    current["pin"] = fingerprint([current["markets"], current["purposes"]])
    result = dict(markets=current["markets"], purposes=current["purposes"],
                  peers=peer_links.generate(current, no_model, 1))
    chain_check.verify_relations(result, data)
    return result, _affected(previous, result)


def _affected(previous, current):
    """Include displaced incumbents and the reverse indexes even if only their rank changed."""
    def rows(graph):
        if graph is None:
            return {}
        peers = graph["peers"]
        tracking = peers.get("tracking", {})
        parts = [graph["markets"]["members"], graph["purposes"]["products"],
                 *(peers[k] for k in ("nodes", "peers", "pending", "reverse")),
                 *(tracking.get(k, {}) for k in ("main", "tracked_by", "leads"))]
        return {s: [p.get(s) for p in parts] for s in parts[0]}
    a, b = rows(previous), rows(current)
    return sorted(s for s in a.keys() | b.keys() if a.get(s) != b.get(s))


def rebuild(data, stages):
    require(set(stages) <= HANDLERS.keys() - {"chain"}, "无效重算阶段")
    current = dict(data, value_plan=data["values"]["plan"])
    result = {}
    for name, (generate, verify) in HANDLERS.items():
        if name in stages:
            node = generate(current, no_model, 1)
            verify(node, current)
            current[name] = result[name] = node
    return result
