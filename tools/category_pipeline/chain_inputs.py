"""Join sealed SKU, claims and needs outputs to verified metrics without publishing."""
import json
from pathlib import Path
from typing import TypedDict

import need_checks
import need_order
from intake import read, require
from run import digest
from sku_identity import registered, same


class Inputs(TypedDict):
    scope: dict
    skus: list[str]
    docs: dict
    claims: dict
    needs: dict
    config: dict
    roster: dict
    params: dict
    weekly: list[dict]


def _lines(path, checksum):
    require(not path.is_symlink() and digest(path) == checksum, f"来源变化 {path.name}")
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def _metric_files(cfg, scope):
    path = Path(cfg["metrics"])
    cert = read(path, cfg["metrics_sha256"])
    require(cert["status"] == "verified" and all(cert[k] == scope[k] for k in ("category_code", "project_id"))
            and cfg["config"]["market"]["periods"] == cert["weeks"], "成交版本、周期或范围不符")
    root = path.parent
    base = Path(cert["publication"]["metrics"])
    require(not base.is_absolute() and ".." not in base.parts, "指标目录无效")
    return root, base, cert["files"]


def metrics(cfg, scope, identities):
    root, base, files = _metric_files(cfg, scope)

    def rows(name):
        rel = base / (name + ".jsonl")
        return _lines(root / rel, files[str(rel)])

    roster = {}
    for item in rows("roster"):
        sku = item["model_code"]
        require(sku and sku not in roster, "机型缺失或重复")
        roster[sku] = item
    require(identities.keys() <= roster.keys(), "成交名单缺机型")
    for sku, info in identities.items():
        row = roster[sku]
        require(same(row["model_name"], info["model"]) and same(row["brand_name"], info["brand"]),
                f"名单同码异款 {sku}")
    # Unprofiled models contribute to the observed pool, never to semantic joins.
    selected = set(cfg["skus"])
    if selected == identities.keys():
        selected.update(roster)
    observations = []
    for row in rows("weekly"):
        fact = row["data"]
        require(fact["model_code"] in roster, "成交明细不在名单")
        if fact["model_code"] in selected:
            observations.append(fact)
    return {k: roster[k] for k in sorted(selected)}, observations


def _market_only(cfg, scope, roster):
    """Read the optional same-snapshot registration extract, never semantic evidence."""
    missing = set(roster) - set(cfg.get("skus", roster))
    if not missing:
        return {}
    root, base, files = _metric_files(cfg, scope)
    rel = base / "attributes.jsonl"
    if str(rel) not in files:
        return {}
    policy = cfg["config"]["market"]
    fields = set(policy["spec_fields"]) | {k for rule in policy.get("overrides", []) for k in rule["when"]}
    if policy.get("capacity_field"):
        fields.add(policy["capacity_field"])
    items, ambiguous = {}, set()
    for row in _lines(root / rel, files[str(rel)]):
        sku = row["model_code"]
        if sku not in missing:
            continue
        info = roster[sku]
        attrs = {k: row[k] for k in fields if k in row}
        if (not same(info["model_name"], row.get("model_name")) or not registered(info["brand_name"], row)
                or (sku in items and items[sku] != attrs)):
            ambiguous.add(sku)
        items[sku] = attrs
    return {k: v for k, v in items.items() if k not in ambiguous}


def parameters(cfg, scope, roster, docs=()):
    """Market inputs only. A recorded placeholder can be part of an approved rule."""
    path = Path(cfg["facts"])
    facts = read(path, cfg["facts_sha256"])
    require(facts["batch_key"] == scope["fact_snapshot"], "规格和画像不在同一事实批次")
    result = {s: {} for s in roster}
    for node in _lines(path.parent / "nodes.jsonl", facts["output_sha256"]["nodes"]):
        if node["kind"] != "parameter":
            continue
        fact = node["data"]
        sku, key = fact["model_code"], fact["field"]
        if sku in result:
            require(key not in result[sku] or result[sku][key] == fact["raw"], "配置事实冲突")
            result[sku][key] = fact["raw"]
    for sku, attrs in _market_only(cfg, scope, roster).items():
        if not result[sku]:
            result[sku] = attrs
    conditions = {key for rule in cfg.get("config", {}).get("market", {}).get("overrides", [])
                  for key in rule["when"]}
    if not conditions:
        return result
    for doc in docs:
        sku = doc["identity"]["sku"]
        if sku not in result:
            continue
        facts = doc["groups"]["facts"]["value"]
        require(facts["identity"] == doc["identity"] and facts["identity"]["fact_snapshot"] == scope["fact_snapshot"],
                "市场例外原值与单款凭据不符")
        for key in conditions:
            missing = facts["unknown"].get("P." + key)
            if missing is None:
                continue
            require(missing["state"] == "unknown" and missing["row"] == sku and missing["field"] == key
                    and key not in result[sku], "市场例外原值错款或与规格冲突")
            result[sku][key] = missing["raw"]
    return result


def sources(cfg):
    prior, order, scope, folder = need_order.prepare(Path(cfg["needs"]), cfg["needs_sha256"])
    report = read(folder / "manifest.json", cfg["report_sha256"])
    require(order == report["order"] and order["stage"] == "full" and report["status"] == "candidate"
            and report["scope"] == scope and report["skus"] == sorted(prior["skus"]), "须绑定整批需求候选")
    return prior, scope, folder, report


def load(cfg) -> Inputs:
    prior, scope, folder, report = sources(cfg)
    docs, claims = need_order.materials(prior, scope)
    graph = read(folder / "graph.json", report["graph_sha256"])
    audit = read(folder / "audit.json", report["audit_sha256"])
    require(need_checks.verify(graph, audit, docs, claims, scope) == report["counts"], "需求图回验失败")
    identities = {d["identity"]["sku"]: d["identity"] for d in docs}
    selected = sorted(cfg["skus"])
    require(set(selected) <= identities.keys() and len(set(selected)) == len(selected), "语义名单越界")
    roster, weekly = metrics(cfg, scope, identities)
    return Inputs(scope=scope, skus=selected, docs={d["identity"]["sku"]: d for d in docs
                                                   if d["identity"]["sku"] in roster},
                  claims=claims, needs=graph, config=cfg["config"], roster=roster,
                  params=parameters(cfg, scope, roster, docs), weekly=weekly)
