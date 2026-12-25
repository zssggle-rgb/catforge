"""Read a pinned change plan, approved semantic evidence and one sales week."""
from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from tools.fact_graph.review import hash_of
from tools.metric_graph.release import current
from tools.metric_graph.sources import require

from .engine import bundle, digest
from .image_check import verify as verify_images
from .image_questions import questions
from .image_source import inputs_for
from .sources import lines, read


class Move(TypedDict):
    market: str
    profile: dict
    positioning: list[dict]
    impact: dict
    conflicts: list[dict]


class Snapshot(TypedDict):
    source: dict
    rules: dict
    overrides: list[dict]
    groups: list[list[str]]
    basis: dict
    products: dict[str, dict]
    moves: dict[str, Move]
    sales: list[dict]
    relations: list[dict]


def _paths(directory, release, domain):
    graph = release["knowledge"]["battlefield"]
    package = directory / graph["package"]
    manifest = read(package / "manifest.json")
    require(hash_of(manifest) == graph["manifest_sha256"] == domain["battle"],
            "Unbound battlefield manifest")
    nodes = package / "nodes.jsonl"
    require(digest(nodes) == manifest["output_sha256"]["nodes.jsonl"],
            "Battlefield question evidence changed")
    for node in lines(nodes):
        if node["kind"] != "sku_battlefield_question":
            continue
        for p in node["data"]["paths"]:
            if p["去向"] == "有据归属" and p["厂家引文"] and p["原文依据"]:
                for field in p["价值战场"].split(" ｜ "):
                    yield p["SKU"], field, dict(question=p["购买问题"], criterion=p["选择标准"],
                        codes=sorted({x.strip() for x in (p.get("通用关注点") or "").split("|") if x.strip()}),
                        factor=p.get("因素名称", ""), origin_market=p.get("基础市场"),
                        approved=[x.strip() for x in (p.get("战场编码") or "").split("|") if x.strip()],
                        point=p["直接卖点"], quote=p["厂家引文"], source=p["原文依据"],
                        scope=p["支持范围"], question_id=node["id"], evidence_id=hash_of([node["id"], p]))


def _citations(profile, path, positioning=()):
    # Do not assume a repeated manufacturer statement has the same slot number.
    for part in path["quote"].split(" ｜ "):
        for row in [*profile["claims"], *positioning]:
            if part.strip() and any(part in (row.get(k) or "") for k in ("title", "description")):
                yield dict(excerpt=part, ref=f"E{row['slot']}", row_id=profile["row_id"], period=profile["period"])


def _products(directory, release, metrics, domain, pool, positions=None):
    products = {}
    for r in metrics["roster"]:
        s = r["model_code"]
        require(s not in products and pool["profiles"][s]["sku"] == s, "Ambiguous roster")
        products[s] = dict(brand=r["brand_name"], model=r["model_name"], own=r["own"], in_pool=r["in_pool"],
                           profile=pool["profiles"][s], positioning=(positions or {}).get(s, []),
                           market=None, fields={}, items={})
    for member in domain["members"]:
        p = products[member["sku"]]
        if member["kind"] == "market":
            require(p["market"] is None, "Duplicate market")
            p["market"] = member["name"]
        elif member["kind"] == "battlefield":
            p["fields"][member["name"]] = dict(member=member, paths=[])
    for s, field, path in _paths(directory, release, domain):
        if field in products[s]["fields"]:
            path["citations"] = list(_citations(products[s]["profile"], path, products[s]["positioning"]))
            products[s]["fields"][field]["paths"].append(path)
    for key, node in pool.get("supplement", {}).get("nodes", {}).items():
        if key.startswith("profile_item:"):
            _, s, item = key.split(":")
            require(s == node["sku"] and item == node["detail"]["id"], "Foreign profile item")
            products[s]["items"][item] = node
    return products


def _question_items(product):
    # A published question already binds a specific criterion to a point. Keep its
    # identity, and project only excerpts still present in the unchanged claims.
    for field in product["fields"].values():
        for path in field["paths"]:
            if path["citations"]:
                for prefix, key in (("T", "question"), ("C", "criterion"), ("S", "point")):
                    token = prefix + ":" + path["evidence_id"]
                    yield token, dict(evidence_id=path["evidence_id"], binding=path["evidence_id"],
                                      codes=path.get("codes", []) if prefix == "C" else [],
                                      origin_market=path.get("origin_market"), approved=path.get("approved", []),
                                      detail=dict(id=token, name=path[key], evidence=path["citations"],
                                                  statement=path.get("factor", "") if prefix == "T" else ""))


def _moves(records, rules, image_rules, images):
    audit = {}
    if images:
        verify_images(*images)
        audit = {p["sku"]: p for p in images[-1]["products"]}
    result = {}
    for proof, case, impact in records:
        require(case.before and case.previous_market and case.market and case.previous_market != case.market
                and not impact["slots"] and case.after["claims"] == case.before["claims"],
                "Separate changes to claims from market migration")
        conflicts = []
        for q in questions(case, impact, image_rules, []):
            record = audit.get(case.sku)
            hits = []
            if record:
                require(record["source"] == dict(proof, impact=impact["evidence_id"])
                        and record["model"] == case.product["model"]
                        and record["document"] == [case.after["period"], case.after["row_id"]],
                        "Stale image audit")
                hits = [h for r in record["checks"] if r["query"] == q for h in r["hits"]]
            conflicts.append(dict(query=q, hits=hits))
        require(not {r["query"]["field"] for r in conflicts} & (set(rules["spec_fields"]) |
                {rules["capacity_field"]}), "Resolve conflicting market specifications first")
        result[case.sku] = Move(market=case.market, profile=case.after, impact=impact, conflicts=conflicts,
                                positioning=case.product.get("positioning", []))
    return result


def freeze(config: Path, batch: Path, plan, policy, image_rules, images=()) -> Snapshot:
    code = policy["category_code"]
    records = [(p, c, i) for p, c, i in inputs_for(config, batch, plan)
               if p["category_code"] == code and i["action"] == "market_move"]
    require(records and code in image_rules, "Missing moves or field policy")
    proof = records[0][0]
    require(policy["project_id"] == proof["project_id"], "Wrong competitor policy")
    site = read(config)
    state = Path(site["state"]) / "checkpoint.json"
    checkpoint = read(state)[code]
    directory = bundle(site, code).resolve()
    release = read(directory / "release.json")
    active = current(Path(site["graph"]) / code)
    ev = read(Path(checkpoint["input"]) / "pool.ev")
    domain = ev["domain"]
    definitions = Path(site["markets"][code])
    require(checkpoint["event"] == proof["event"] == active["event"]
            and hash_of(ev) == active["summary"]["supplement_digest"]
            and digest(definitions) == domain["segmentation"]["config_sha256"]
            and digest(directory / "own-choices.json") == proof["approval"] == release["own_choices_sha256"]
            and digest(directory / "metric-weekly.json") == release["metric_weekly_sha256"],
            "Market, metric or choice revision changed")
    rules = read(definitions)
    metrics, choices = read(directory / "metric-weekly.json"), read(directory / "own-choices.json")
    moves = _moves(records, rules, image_rules[code], images)
    products = _products(directory, release, metrics, domain, ev["pool"],
                         {s: row["positioning"] for s, row in moves.items()})
    for _, c, _ in records:
        p = products[c.sku]
        require(p["market"] == c.previous_market and p["profile"] == c.before and
                (p["model"], p["brand"]) == (c.product["model"], c.product["brand"]), "Wrong baseline")
        if not p["items"]:
            p["items"] = dict(_question_items(p))
    sales = [n["data"] for n in metrics["nodes"] if n["data"]["period_label"] == proof["period"]]
    relations = []
    for layer, edges in (("rank", domain["ranks"]), ("reverse", domain["reverse_evidence"]),
                         ("choice", choices["edges"]), ("increment", choices.get("peer_increment", {}).get("edges", []))):
        for e in edges:
            relations.append(dict(layer=layer, anchor=e["anchor"], peer=e["peer"], channel=e["channel"],
                                  route=e.get("route"), evidence_id=hash_of(e)))
    require(read(state)[code] == checkpoint and directory == bundle(site, code).resolve()
            and not (state.parent / "transaction.json").exists(), "Concurrent graph change")
    source = dict(proof, metrics=release["metric_weekly_sha256"], batch=batch.name, policy=hash_of(policy),
                  battlefield=domain["battle"], conflicts=hash_of(image_rules[code]))
    return Snapshot(source=source, rules=rules, overrides=site["overrides"].get(code, []),
                    groups=policy.get("brand_groups", []), basis=domain["segmentation"], products=products,
                    moves=moves, sales=sales, relations=relations)
