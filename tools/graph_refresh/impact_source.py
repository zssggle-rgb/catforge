"""Read one pinned profile review. No refresh, graph generation or approval calls."""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from tools.fact_graph.review import hash_of, ident
from tools.metric_graph.availability import inventory_sql
from tools.metric_graph.pool import fields
from tools.metric_graph.release import current
from tools.metric_graph.sources import Extract, configuration, require, roster_filter

from .candidates import classify, profiles, verify_review
from .engine import bundle, digest
from .reconcile import reconcile
from .sources import fingerprints, pg, profile_sql, read


@dataclass(frozen=True)
class Case:
    sku: str
    changes: list[str]
    before: dict | None
    product: dict
    previous_market: str | None
    market: str | None
    memberships: list[dict]
    previous_pairs: list[list[str]]
    # Screened candidates are never evidence of a value or an approved peer.
    screening: dict
    candidates: list[dict]
    availability: dict
    restored: bool
    dictionary: dict

    @property
    def after(self):
        return self.product["profile"]


def _readback(site, cfg, period, incoming):
    # The completed job retains the hashes but discards the temporary source rows.
    # Read only the material and weekly availability, never raw sales or daily quotes.
    roster = (f"SELECT project_id, category_code, version, model_code, model_name, brand_name, own, in_pool FROM "
              f"{ident(cfg.tables['scope'])} WHERE {roster_filter(cfg)}")
    statements = [profile_sql(cfg), inventory_sql(cfg, period)]
    query = "\n".join(x.split("READ ONLY;", 1)[1].split("ROLLBACK;")[0] for x in statements)
    query = f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
    SET LOCAL statement_timeout='60s';
    SELECT row_to_json(s) FROM ({roster}) s;
    {query}
    ROLLBACK;"""
    scope, inventory, material = {}, {}, defaultdict(list)
    for line in pg(site, query).splitlines():
        item = json.loads(line, parse_float=str)
        if "source" in item:
            material[item["row"]["model_code"]].append(item)
        else:
            target = inventory if "observed" in item else scope
            sku = item["model_code"]
            require(sku not in target, "Duplicate scope or availability")
            target[sku] = item
    require(scope.keys() == inventory.keys() == incoming.keys() and
            fingerprints(scope.values(), [i for rows in material.values() for i in rows]) == incoming,
            "Source drift since the profile review")
    return scope, inventory, material


def _projections(cfg, scope, inventory, material, packet):
    # Reuse the refresh selector (including eligible periods and identity checks).
    # This projects source columns only. No semantic profile is generated here.
    keys = packet["profiles"]
    rows = [item for sku in keys for item in material[sku]]
    cols = cfg.catalog["sources"]["attributes"]["fields"]
    attrs = [{k: item["row"][k] for k in cols} for item in rows if item["source"] == "attributes"]
    data = Extract([packet["period"]], packet["version"], [scope[s] for s in keys], attrs, [], [])
    valid, gaps = profiles(cfg, data, rows, [inventory[s] for s in keys])
    require(not gaps and valid.keys() == keys.keys(), "Review eligibility changed")
    for sku, projected in valid.items():
        # Write clocks and raw row digests may drift. Full content is already
        # bound by the all-period fingerprints, including the selected row ID.
        saved = keys[sku]
        a, b = projected["profile"], saved["profile"]
        require(dict(projected, profile=b) == saved and
                dict(a, **{k: b[k] for k in ("attribute_digest", "material_digest", "updated_at")}) == b,
                "Wrong selected content")


def restored(scope, rows, references, before, baseline, slots):
    """Undo only visible current-slot tags and known attributes in a comparison copy.

    If the prior all-period fingerprint still differs, the visible delta is incomplete.
    """
    mapped = {(x["period"], x["new"]): x["old"] for x in references}
    copies = []
    for item in rows:
        row = item["row"].copy()
        if item["source"] == "attributes":
            row.update(before["attributes"])
        else:
            key = row["data_period"], row["id"]
            row["id"] = mapped.get(key, row["id"])
            if (row["data_period"], row["id"]) == (before["period"], before["row_id"]):
                for claim in before["claims"]:
                    row[slots[claim["slot"]]["tag"]] = claim["tag"]
        copies.append(dict(source=item["source"], row=row))
    return fingerprints([scope], copies)[scope["model_code"]] == baseline


def _category(site, folder, report, prior):
    code = report["category"]
    cfg = configuration(code)
    active = current(Path(site["graph"]) / code)
    base = Path(prior["input"])
    require(report["previous"] == prior["event"] == active["event"] and
            report["through"] == active["summary"]["weeks"][-1] and
            not report["semantic"] and
            not report["lost"] and not report["pending"], "Stale or blocked review")
    for name, key in (("review.json", "review"), ("source-changes.json", "sources")):
        require(digest(folder / name) == report[key], "Review checksum mismatch")
    packet = read(folder / "review.json")
    source = read(folder / "source-changes.json")
    require(source["previous"] == active["event"] and
            source["baseline"] == prior["semantic"] == digest(base / "semantic.json"),
            "Wrong profile baseline")
    baseline = read(base / "semantic.json")
    evidence = read(base / "pool.ev")
    require(hash_of(evidence) == active["summary"]["supplement_digest"], "Wrong pool evidence")
    directory = bundle(site, code).resolve()
    release = read(directory / "release.json")
    for document in (packet, evidence, release["scope"]):
        require((document["category_code"], document["project_id"]) == (code, cfg.project),
                "Wrong project or category")
    require(packet["review_status"] == "pending" and packet["period"] == report["through"] and
            packet["changes"] == report["pending_profiles"] and
            packet["profiles"].keys() == packet["changes"].keys(), "Incomplete pending packet")
    choices = read(directory / "own-choices.json")
    require(choices["status"] == "approved" and
            digest(directory / "own-choices.json") == release["own_choices_sha256"], "Unverified choices")
    domain = evidence["domain"]
    approved = domain["ranks"] + choices["edges"] + choices.get("peer_increment", {}).get("edges", [])
    rules = Path(site["markets"][code])
    require(digest(rules) == domain["segmentation"]["config_sha256"], "Changed market definitions")
    dictionary = read(directory / release["field_dictionary"])
    require(dictionary["category_code"] == code and dictionary["project_id"] == cfg.project,
            "Wrong field dictionary")
    scope, inventory, material = _readback(site, cfg, packet["period"], source["incoming"])
    _projections(cfg, scope, inventory, material, packet)
    eligible = {s: item for s, item in scope.items() if s not in packet["exclusions"]}
    delta = reconcile(list(scope.values()), [r for rows in material.values() for r in rows],
                      baseline, evidence["inventory"], eligible, set(evidence["pool"]["profiles"]))
    require(not delta.blocked and delta.pending == packet["changes"] and
            delta.references == source["references"], "Unreconciled sources")
    verify_review(packet, {s: dict(brand=v["brand_name"], own=v["own"], in_pool=v["in_pool"])
                           for s, v in eligible.items()}, archive="schema" not in packet)
    rules = read(rules)
    _, slots = fields(cfg)
    approved_pairs = {(r["anchor"], r["peer"]) for r in approved}
    overrides = site["overrides"].get(code, [])
    cases = []
    for sku, changes in sorted(packet["changes"].items()):
        product = packet["profiles"][sku]
        before = evidence["pool"]["profiles"].get(sku)
        require(not before or before["sku"] == sku, "Wrong approved product")
        complete = bool(before) and restored(scope[sku], material[sku], source["references"].get(sku, []),
                                             before, baseline[sku], slots)
        members = [x for x in domain["members"] if x["sku"] == sku]
        markets = {x["name"] for x in members if x["kind"] == "market"}
        require(len(markets) <= 1, "Ambiguous approved market")
        assigned = classify(sku, product, rules, overrides)
        original = classify(sku, product, rules, overrides, archive="schema" not in packet)
        require(original == packet["memberships"][sku], "Changed classification inputs")
        if before and classify(sku, dict(profile=before), rules, overrides)["market"] not in markets:
            complete = False  # Policy drift must not be interpreted as a product migration.
        pairs = sorted([a, b] for a, b in approved_pairs if sku in (a, b))
        require(pairs == sorted(p for p in packet["previous"] if sku in p), "Incomplete previous pairs")
        candidates = [dict(x, shared=[]) for x in packet["candidates"] if sku in (x["anchor"], x["peer"])]
        available = {k: inventory[sku][k] for k in ("through", "positive", "observed")}
        cases.append(Case(sku, changes, before, product, next(iter(markets), None), assigned["market"],
                          members, pairs, assigned["fields"], candidates, available, complete,
                          dictionary["fields"]))
    provenance = dict(project_id=cfg.project, category_code=code, version=packet["version"],
                      event=active["event"], period=packet["period"], review=report["review"],
                      sources=report["sources"], approval=release["own_choices_sha256"],
                      fields=hash_of(dictionary), instance=release["scope"]["instance"])
    return provenance, cases


def batches(config: Path, folder: Path):
    site = read(config)
    state = Path(site["state"])
    receipt = read(folder / "result.json")
    require(folder.resolve().parent == state.resolve() and receipt["job"] == "profiles" and
            receipt["status"] == "unchanged" and receipt["policy"] == digest(config) and
            Path(receipt["path"]).resolve() == folder.resolve(), "Not a completed profile review")
    reports = read(folder / "reports.json")
    require(reports.keys() == site["markets"].keys(), "Incomplete category scope")
    checkpoint = read(state / "checkpoint.json")
    for code, report in sorted(reports.items()):
        require(code == report["category"] and not report["semantic"] and
                report == read(folder / code / "report.json"), "Invalid report scope")
        if report["pending_profiles"]:
            yield _category(site, folder / code, report, checkpoint[code])
    require(checkpoint == read(state / "checkpoint.json") and not (state / "transaction.json").exists(),
            "Release changed during review")
