"""Bind the existing base-market edition once. Never calibrate on a reporting window."""

import hashlib
import json
from bisect import bisect_right
from collections import defaultdict

from tools.fact_graph.review import hash_of
from .sources import require


def freeze_bands(domain, binding, market_config):
    """Run on the graph builder with the same inputs as category_pipeline.stage_review."""
    from tools.value_battlefields.markets import band_name, cutpoints, read_market_facts

    links = json.loads(binding.read_bytes())
    facts, scope, output = (binding.parent / links[k] for k in ("facts", "excel_scope", "output"))
    release = json.loads((output / "运行摘要.json").read_bytes())
    manifest = json.loads((facts / "manifest.json").read_bytes())
    inputs = release["input_hashes"]
    require(all(release[k] == domain["scope"][k] for k in ("category_code", "project_id", "period", "snapshot"))
            and hash_of(manifest) == domain["facts"], "Price bands from a different graph")
    raw_config, raw_scope = market_config.read_bytes(), scope.read_bytes()
    require(hashlib.sha256(raw_config).hexdigest() == inputs["market_config"] and
            hashlib.sha256(raw_scope).hexdigest() == inputs["excel_scope"], "Market input changed")
    cfg, original = json.loads(raw_config), json.loads(raw_scope)
    require(cfg["period"] == release["period"] and cfg["channels"], "Wrong market period or channels")
    attrs, prices, _, _, stamp, _ = read_market_facts(
        facts, release, set(original["anchors"] + original["candidates"]), cfg)
    require(stamp == inputs["fact_nodes"], "Price basis changed")
    names = {}
    for row in cfg["base_markets"]:
        for spec in row["specs"]:
            require(tuple(spec) not in names, "Ambiguous base market")
            names[tuple(spec)] = row["name"]
    markets, assignments = defaultdict(list), {}
    for sku, values in attrs.items():
        spec = tuple(values.get(k) for k in cfg["spec_fields"])
        require(spec in names, "Unknown market specification")
        assignments[sku] = names[spec]
        markets[names[spec]].append(sku)
    require(all(assignments.get(r["sku"]) == r["name"] for r in domain["members"] if r["kind"] == "market"),
            "Market membership disagrees with source facts")
    cuts = {name: cutpoints([[prices[s, ch] for s in skus if (s, ch) in prices]
                             for ch in cfg["channels"]], cfg) for name, skus in markets.items()}
    require(cuts == release["price_bands"], "Published price bands disagree with source facts")
    labels = {name: [band_name(vals, i) for i in range(len(vals) + 1)] for name, vals in cuts.items()}
    return dict(cuts=cuts, labels=labels, channels=cfg["channels"], period=cfg["period"], facts=domain["facts"],
                battle=domain["battle"], summary_sha256=hash_of(release), config_sha256=inputs["market_config"])


def attach_bands(graph, domain):
    basis = domain.get("segmentation")
    if basis is None:
        return
    require(basis["period"] == domain["scope"]["period"] and basis["facts"] == domain["facts"]
            and basis["battle"] == domain["battle"], "Unrelated market basis")
    key = "band_basis:" + hash_of(basis)
    graph.node(key, **basis)
    graph.link("definition:price_bands@2", "uses_boundaries", key)
    graph.link(key, "reported_by", "source:members")
    for node in graph.nodes.values():
        if node["kind"] != "market":
            continue
        cuts = basis["cuts"].get(node["data"]["name"])
        require(isinstance(cuts, list) and all(type(v) is int and v > 0 for v in cuts)
                and cuts == sorted(set(cuts)) and len(basis["labels"].get(node["data"]["name"], [])) == len(cuts) + 1,
                "Missing or invalid price bands")
        graph.link(node["id"], "uses_boundaries", key, cuts=cuts)


def market_index(graph):
    result = {}
    for edge in graph.edges.values():
        if edge["kind"] == "member_of" and edge["to"].startswith("market:"):
            sku = edge["from"][4:]
            require(result.setdefault(sku, edge["to"]) == edge["to"], "Conflicting market memberships")
    return {s: graph.nodes[ref]["data"]["name"] for s, ref in result.items()}


def band_label(basis, market, channel, price):
    if not market:
        return "未关联基础市场"
    prefix = market + "｜"
    if not basis or channel not in basis["channels"] or market not in basis["cuts"]:
        return prefix + "分界未核验"
    if price is None or price <= 0:
        return prefix + "成交价未知"
    return prefix + basis["labels"][market][bisect_right(basis["cuts"][market], price)]
