"""Freeze own models and monitored models once, preserving both source flags."""
import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of, ident
from .availability import Inventory
from .bands import freeze_bands
from .evidence import Evidence
from .matrix import compare_choices
from .sources import _key, configuration, eligible_peer, identities, read_extract, require, roster_filter


def fields(cfg):
    spec = cfg.facts["inputs"]["sku_selling_points"]
    slots = {s: {k: col.format(slot=s) for k, col in spec["slot_columns"].items()}
             for group in spec["slot_groups"] if group["output_kind"] == "selling_point" for s in group["slots"]}
    params = [f for f in cfg.facts["inputs"]["sku_attributes"]["parameter_fields"]
              if f not in {"online_week", "online_month"}]
    return params, slots


def eligible(item):
    return item["own"] is True or item["in_pool"] is True


def material_sql(cfg):
    params, slots = fields(cfg)
    scope = f"SELECT model_code FROM {ident(cfg.tables['scope'])} WHERE {roster_filter(cfg)}"
    projections = {
        "attributes": ["model_code", "model_name", "brand_name", "sub_brand_name", "write_time", *params],
        "manufacturer": ["model_code", "model_name", "brand", "category", "id", "data_period", "updated_at",
                         *(col for slot in slots.values() for col in slot.values())],
    }
    statements = ["BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;", "SET LOCAL statement_timeout='60s';"]
    for source, names in projections.items():
        sql = (f"SELECT {','.join(map(ident, names))} FROM {ident(cfg.tables[source])} "
               f"WHERE model_code IN ({scope})")
        statements.append(f"SELECT json_build_object('source','{source}','row',r) FROM ({sql}) r "
                          "ORDER BY row_to_json(r)::text;")
    return "\n".join([*statements, "ROLLBACK;"])


@dataclass(frozen=True)
class Profile:
    sku: str
    row_id: int
    period: str
    updated_at: str | None
    attributes: dict
    claims: list[dict]
    material_digest: str
    attribute_digest: str


def _profile(cfg, item, rows, refs, params, slots):
    valid = {(r["row_id"], r["period"]) for r in refs}
    claims = [r for r in rows["manufacturer"] if (r["id"], r["data_period"]) in valid]
    require(valid and len(claims) == len(valid) and all(
        r["category"] in cfg.facts["category"]["price_labels"] and
        _key(r["model_name"]) == _key(item["model_name"]) and _key(r["brand"]) == _key(item["brand_name"])
        and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", r["data_period"] or "") for r in claims),
        "Changed manufacturer identity or period")
    latest = max(r["data_period"] for r in claims)
    selected = [r for r in claims if r["data_period"] == latest]
    require(len(selected) == 1, "Ambiguous latest manufacturer material")
    row = selected[0]
    material = [dict(slot=s, **{k: row[v] for k, v in cols.items()})
                for s, cols in slots.items() if any(_key(row[cols[k]]) for k in ("title", "description"))]
    require(material, "Expected at least one manufacturer claim")
    attrs = rows["attributes"]
    base = cfg.catalog["sources"]["attributes"]["fields"]
    require(len(attrs) == 1 and [hash_of({k: attrs[0][k] for k in base})] == item["attribute_evidence"],
            "Configuration identity or timestamp changed")
    return asdict(Profile(item["model_code"], row["id"], latest, row["updated_at"],
                          {k: attrs[0][k] for k in params}, material, hash_of(row), hash_of(attrs[0])))


def select_pool(cfg, frozen, ev, raw, replay):
    """All joins, including directed peers and downstream denominators, use the same eligible set."""
    require((ev.project_id, ev.category_code) == (cfg.project, cfg.category) and ev.domain and
            ev.inventory and ev.checker_policy, "Missing pool evidence")
    roster = identities(frozen)
    inv = {r["model_code"]: Inventory(**r) for r in ev.inventory}
    require(len(inv) == len(ev.inventory) and inv.keys() == roster.keys(), "Incomplete inventory")
    index = {sku: dict(attributes=[], manufacturer=[]) for sku in roster}
    for record in raw:
        row = record["row"]
        require(row["model_code"] in index and record["source"] in index[row["model_code"]], "Unexpected material")
        index[row["model_code"]][record["source"]].append(row)
    excluded, profiles = Counter(), {}
    params, slots = fields(cfg)
    for sku, item in roster.items():
        inv[sku].validate(item)
        status, refs = inv[sku].material(cfg.facts["category"]["price_labels"])
        if not eligible(item):
            excluded["outside_scope"] += 1
        elif item["status"] != "matched" or status == "identity_review":
            raise ValueError("Unresolved pool identity")
        elif status != "available":
            excluded[status] += 1
        else:
            profiles[sku] = _profile(cfg, item, index[sku], refs, params, slots)
    require(profiles, "No eligible SKUs")
    domain = ev.domain
    require(replay["manifest"] == domain["manifest"] and replay["category_code"] == cfg.category and
            replay["weekly"] == hash_of(frozen.retail), "Wrong candidate replay")
    impact = compare_choices(domain, replay["packets"])
    holds = {r["sku"]: r["approved_removed"] for r in impact["changes"] if r["approved_removed"]}
    allowed = set(profiles)
    scoped = dict(domain, skus={k: v for k, v in domain["skus"].items() if k in allowed})
    for key in ("members", "groups", "claims", "old"):
        scoped[key] = [r for r in domain[key] if r["model_code" if key == "old" else "sku"] in allowed]
    retained = [r for r in domain["ranks"] if {r["anchor"], r["peer"]} <= allowed and
                r["peer"] not in holds.get(r["anchor"], [])]
    scoped["ranks"] = [r for r in retained if eligible_peer(roster[r["peer"]])]
    # A reverse observation supports impact lookup. It cannot nominate an own model as a rival.
    scoped["reverse_evidence"] = [r for r in retained if eligible_peer(roster[r["anchor"]])
                                  and roster[r["peer"]]["own"] is True]
    summary = dict(scope_rule="own_or_in_pool", excluded=dict(excluded), source_roster=len(roster), eligible=len(profiles),
                   origin_sha256=frozen.digest, inventory_sha256=hash_of(ev.inventory),
                   replay={k: v for k, v in impact.items() if k != "changes"},
                   upstream_pairs=len(domain["ranks"]), included_pairs=len(scoped["ranks"]),
                   reverse_pairs=len(scoped["reverse_evidence"]))
    return replace(ev, voc=[], voc_project=None, domain=scoped,
                   inventory=[r for r in ev.inventory if r["model_code"] in allowed],
                   daily=[r for r in ev.daily if r["model_code"] in allowed],
                   pool=dict(summary=summary, profiles=profiles)), impact


def attach_profiles(graph, cfg, roster, ev):
    pool = ev.pool
    rule = pool["summary"].get("scope_rule", "monitored")
    require(rule in ("monitored", "own_or_in_pool"), "Unknown analysis scope")
    require(not ev.voc and not ev.voc_project and ev.checker_policy and ev.inventory and ev.domain and
            pool["profiles"].keys() == roster.keys() and pool["summary"]["eligible"] == len(roster) and
            all(r["status"] == "matched" and (r["in_pool"] is True or
                (rule == "own_or_in_pool" and r["own"] is True)) for r in roster.values()),
            "Invalid analysis scope")
    require(all(r["anchor"] in roster and eligible_peer(roster.get(r["peer"]))
                for r in ev.domain["ranks"]), "Invalid competitor outside monitored non-own roster")
    params, slots = fields(cfg)
    inv = {r["model_code"]: Inventory(**r) for r in ev.inventory}
    for sku, data in pool["profiles"].items():
        profile = Profile(**data)
        _, refs = inv[sku].material(cfg.facts["category"]["price_labels"])
        require(profile.sku == sku and profile.claims and set(params) == profile.attributes.keys()
                and dict(row_id=profile.row_id, period=profile.period) in refs
                and profile.period == max(r["period"] for r in refs)
                and all(c["slot"] in slots and (_key(c["title"]) or _key(c["description"]))
                        for c in profile.claims), "Profile does not match inventory")
        key = "profile:" + sku
        graph.node(key, **data, evidence_id=hash_of(data), source_file_id=roster[sku]["source_file_id"],
                   confidence="exact_identity", status="manufacturer_source", semantic_approval=False)
        graph.link("sku:" + sku, "has_profile", key)
        for source in ("attributes", "manufacturer"):
            graph.link(key, "reported_by", "source:" + source)
        # Link actual, separately dated evidence, never manufacture a semantic review.
        for claim in profile.claims:
            ref = hash_of([cfg.project, cfg.category, sku, profile.material_digest, claim])
            graph.node("source_claim:" + ref, **claim, sku=sku, evidence_id=ref, row_id=profile.row_id,
                       period=profile.period, status="manufacturer_source", semantic_approval=False)
            graph.link(key, "has_source_claim", "source_claim:" + ref)
            graph.link("source_claim:" + ref, "reported_by", "source:manufacturer")
    graph.nodes["source:voc"]["data"]["status"] = "deferred"
    graph.nodes["source:voc_scope"]["data"].update(status="supporting", supports="voc")
    graph.link("source:voc", "requires_coverage", "source:voc_scope")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category")
    parser.add_argument("--sql", action="store_true")
    parser.add_argument("--market-binding", type=Path)
    parser.add_argument("--market-config", type=Path)
    for key in ("input", "evidence", "replay", "materials", "out"):
        parser.add_argument("--" + key, type=Path)
    args = parser.parse_args(argv)
    cfg = configuration(args.category)
    if args.sql:
        print(material_sql(cfg))
        return
    frozen = read_extract(args.input, cfg)
    ev, impact = select_pool(cfg, frozen, Evidence.read(args.evidence),
                             [json.loads(line, parse_float=str) for line in args.materials.read_bytes().splitlines()],
                             json.loads(args.replay.read_bytes()))
    if args.market_binding or args.market_config:
        require(args.market_binding and args.market_config, "Both market inputs are required")
        ev.domain["segmentation"] = freeze_bands(ev.domain, args.market_binding, args.market_config)
        ev.pool["summary"]["market_basis_sha256"] = hash_of(ev.domain["segmentation"])
    raw = args.input.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == frozen.digest, "Extract changed")
    lines = raw.splitlines()
    from .package import write_package
    scoped = [line for line in lines if (row := json.loads(line)).get("kind") in ("header", "end")
              or row["row"]["model_code"] in ev.pool["profiles"]]
    write_package(args.out, {"input.jsonl": b"\n".join(scoped) + b"\n", "pool.ev": canonical(ev.payload()).encode(),
                             "impact.json": canonical(impact).encode()})


if __name__ == "__main__":
    main()
