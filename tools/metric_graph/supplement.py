"""Join a reviewed, pinned profile batch to an existing evidence set without changing choices."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
import json

from tools.fact_graph.review import hash_of
from .sources import eligible_peer, require


def checked_lines(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, "Supplement digest mismatch")
    return [json.loads(line) for line in raw.splitlines()]


def load_batch(root, digest, cfg):
    receipt, = checked_lines(root / "verified-candidate.json", digest)
    require(receipt["project_id"] == cfg.project and cfg.category in receipt["category_codes"],
            "Unrelated batch")
    inputs = {}
    for name in ("profile-audit.jsonl", "market-audit.jsonl"):
        rows = checked_lines(root / name, receipt["summary"][name])
        record, = (r for r in rows if r["category_code"] == cfg.category)
        require(record["project_id"] == cfg.project and record["review_status"] == "candidate",
                "Invalid source audit")
        for key, stamp in record["files"].items():
            if key in {"bands.json", "memberships.jsonl", "supplement-nodes.jsonl",
                       "supplement-edges.jsonl", "profiles.jsonl"}:
                inputs[key] = checked_lines(root / cfg.category / key, stamp)
    return inputs


def basis_with_exceptions(original, proposed, exceptions):
    """New single markets may compare actual prices. Existing cutpoints are immutable."""
    result = deepcopy(original)
    for name in exceptions:
        require(name not in result["cuts"], "Cannot redefine an existing market")
        result["cuts"][name] = []
        result["labels"][name] = ["按实价比较"]
    require(all(proposed[k] == v for k, v in result.items()), "Changed price basis")
    return result


def interpret_groups(row, detail):
    """Keep supported groupings. Multiple headline candidates carry no asserted priority."""
    clean = deepcopy(detail)
    if row["review"]:
        clean.pop("角色", None)
    return dict(detail=clean, priority_review=row["review"] or None, confidence="source_linked")


def extend(cfg, roster, original, data, digest, exceptions=()):
    ev = deepcopy(original)
    domain = ev.domain
    proposed, = data["bands.json"]
    basis = basis_with_exceptions(domain["segmentation"], proposed, exceptions)
    domain["segmentation"] = basis
    rows = {r["sku"]: r for r in data["profiles.jsonl"]}
    require(rows and len(rows) == len(data["profiles.jsonl"]) and
            rows.keys() == roster.keys() - domain["skus"].keys(), "Unexpected supplement population")
    markets = {r["sku"]: r for r in data["memberships.jsonl"]}
    require(len(markets) == len(data["memberships.jsonl"]) == len(roster) and markets.keys() == roster.keys(),
            "Partial market roster")
    for r in domain["members"]:
        if r["kind"] == "market" and r["sku"] in roster:
            old = markets[r["sku"]]
            require((old["ref"], old["name"]) == ("market:" + r["ref"], r["name"]), "Moved existing SKU")
    catalog = {}
    for sku, row in rows.items():
        item, member = roster[sku], markets[sku]
        require(row["category_code"] == cfg.category and row["project_id"] == cfg.project
                and row["status"] == "已校验" and item["status"] == "matched"
                and (item["own"] is True or eligible_peer(item))
                and (row["model"], row["brand"], row["own"]) ==
                    (item["model_name"], item["brand_name"], item["own"])
                and member["name"] == row["market"] and member["name"] in basis["cuts"]
                and member["ref"].startswith("market:"), "Unverified product or market")
        domain["skus"][sku] = dict(model=row["model"], brand=row["brand"], sub=None, ref=row["evidence_id"])
        domain["members"].append(dict(sku=sku, kind="market", name=row["market"], ref=member["ref"][7:],
                                      role="基础市场", evidence_id=member["evidence_id"]))
        catalog[sku] = dict(market=row["market"], node=member["ref"], evidence_id=member["evidence_id"],
                            profile_sha256=row["profile_sha256"], priority_review=bool(row["review"]))
    nodes, edges = data["supplement-nodes.jsonl"], data["supplement-edges.jsonl"]
    by_id = {n["id"]: n for n in nodes}
    require(len(by_id) == len(nodes), "Repeated supplement node")
    extra = {}
    aliases = {}
    for node in nodes:
        key, kind, item = node["id"], node["kind"], node["data"]
        require(node["category_code"] == cfg.category and node["project_id"] == cfg.project
                and key.startswith(kind + ":"), "Unexpected node scope")
        if kind == "market":
            continue
        sku = item["sku"]
        require(sku in rows, "Outside supplemental roster")
        row = rows[sku]
        source = ev.pool["profiles"][sku]
        if kind == "profile":
            require(item["attribute_digest"] == source["attribute_digest"] and
                    item["raw_row_id"] == source["row_id"] and item["period"] == source["period"]
                    and item["profile_sha256"] == row["profile_sha256"], "Stale profile")
        elif kind == "sku_product_group":
            ref = key.split(":", 1)[1]
            aliases[key] = "product_group:" + ref
            domain["groups"].append(dict(sku=sku, ref=ref, profile_sha256=row["profile_sha256"],
                                         **interpret_groups(row, item["detail"])))
        elif kind in ("manufacturer_slot", "profile_item", "parameter"):
            if kind == "parameter":
                require(str(source["attributes"][item["field"]]).strip() == str(item["raw"]).strip(),
                        "Configuration changed")
            if kind == "profile_item" and row["review"]:
                item = deepcopy(item)
                item["detail"].pop("prominence", None)
            extra[key] = item
        else:
            require(kind in ("source_claim", "sku"), "Unrecognized profile node")
    links = []
    for edge in edges:
        a, b, kind = edge["from"], edge["to"], edge["kind"]
        require(a in by_id and b in by_id and edge["category_code"] == cfg.category
                and edge["project_id"] == cfg.project, "Invalid profile edge")
        if kind in ("has_profile", "member_of", "has_source_claim", "has_product_group"):
            continue
        require(kind in {"has_item", "has_parameter", "has_source_slot", "supported_by", "关联本款参数",
                         "产品分组卖点", "对应关注点", "由卖点回应", "关注", "对应任务", "明确使用情境"}
                and by_id[a]["data"]["sku"] == by_id[b]["data"]["sku"], "Cross-product or unknown relation")
        links.append([aliases.get(a, a), kind, b, edge["data"]])
    counts = Counter(r["sku"] for r in domain["groups"] if r["sku"] in rows)
    require(all(counts[s] == row["groups"] > 0 for s, row in rows.items()), "Missing group")
    ev.pool["supplement"] = dict(nodes=extra, links=links)
    ev.pool["summary"].update(market_basis_sha256=hash_of(basis), catalog=catalog,
                              catalog_source=digest, catalog_graph=hash_of(ev.pool["supplement"]))
    return ev


def attach_supplement(graph, pool):
    summary = pool["summary"]
    if "catalog" not in summary:
        return
    data = pool["supplement"]
    require(hash_of(data) == summary["catalog_graph"], "Profile binding changed")
    for sku, entry in summary["catalog"].items():
        require(("sku:" + sku, "member_of", entry["node"]) in graph.edges
                and graph.nodes[entry["node"]]["data"]["name"] == entry["market"], "Market binding changed")
        graph.nodes["profile:" + sku]["data"]["catalog"] = entry
    for key, item in data["nodes"].items():
        require(item["sku"] in summary["catalog"] and key.partition(":")[0] in
                {"profile_item", "parameter", "manufacturer_slot"}, "Unexpected profile detail")
        graph.node(key, **item)
    for a, kind, b, item in data["links"]:
        graph.link(a, kind, b, **item)
