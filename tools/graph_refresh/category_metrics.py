"""Stage category-scoped sales and evidence for the same roster as the category build."""
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import shutil

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.evidence import Evidence
from tools.metric_graph.sources import configuration, eligible_peer, identities, read_extract, require
from tools.metric_graph.release import current
from . import engine
from .candidates import profiles
from .sources import fingerprints, lines, read


def membership(old, eligible, roster, gaps, reassigned=()):
    require(set(reassigned) <= old.keys(), "Unknown prior member")
    require(eligible.keys().isdisjoint(gaps) and eligible.keys() | gaps.keys() == roster.keys()
            and old.keys() <= eligible.keys(), "Removed product or unresolved roster")
    for sku, entry in eligible.items():
        actual = roster[sku]
        require(actual["status"] == "matched" and type(actual["own"]) is bool and type(actual["in_pool"]) is bool
                and (actual["own"] or actual["in_pool"]) and entry["brand"] == actual["brand_name"]
                and entry["model"] == actual["model_name"] and entry["profile"]["sku"] == sku
                and all(entry[k] is actual[k] for k in ("own", "in_pool")), "Unverified pool entry")
        if sku in old:
            prior = old[sku]
            if sku in reassigned:
                require(prior["own"] is False and prior["in_pool"] is True, "Not a monitored competitor")
                prior = dict(prior, own=True)
            require(all(actual[k] == prior[k] for k in ("brand_name", "model_name", "own", "in_pool")),
                    "Changed product role or model")
    return {k: sorted(s for s, v in eligible.items() if (k == "own") == v["own"])
            for k in ("own", "competitors")}


def subset(raw, target, skus):
    with raw.open("rb") as source, target.open("xb") as stream:
        for line in source:
            row = json.loads(line)
            if row["kind"] in ("header", "end") or row["row"]["model_code"] in skus:
                stream.write(line)


def relink(ev, products):
    """Preserve existing support only for the same SKU, source slot, title and body."""
    supplement = ev.pool.get("supplement")
    if not supplement:
        return
    require(hash_of(supplement) == ev.pool["summary"]["catalog_graph"], "Changed legacy graph")
    changes = {}
    for sku in ev.pool["summary"]["catalog"]:
        before, after = ev.pool["profiles"][sku], products[sku]["profile"]
        latest = {r["slot"]: r for r in after["claims"]}
        for row in before["claims"]:
            other = latest.get(row["slot"])
            old = hash_of([ev.project_id, ev.category_code, sku, before["material_digest"], row])
            if other and all(row[k] == other[k] for k in ("title", "description")):
                new = hash_of([ev.project_id, ev.category_code, sku, after["material_digest"], other])
                changes["source_claim:" + old] = "source_claim:" + new
    for edge in supplement["links"]:
        if edge[2].startswith("source_claim:"):
            require(edge[2] in changes, "Legacy supplier evidence needs replacement")
            edge[2] = changes[edge[2]]
    ev.pool["summary"]["catalog_graph"] = hash_of(supplement)


def reclassify(ev, roster):
    # Preserve the original evidence. Only non-own products may be named as peers.
    domain = ev.domain
    directions = domain["ranks"] + domain.get("reverse_evidence", [])
    domain["ranks"] = [r for r in directions if eligible_peer(roster[r["peer"]])]
    domain["reverse_evidence"] = [r for r in directions if eligible_peer(roster[r["anchor"]])
                                  and roster[r["peer"]]["own"] is True]
    ev.pool["summary"].update(included_pairs=len(domain["ranks"]), reverse_pairs=len(domain["reverse_evidence"]))


def prepare(site, capture, folder, checkpoint, *, prices=(), reassigned=()):
    code = folder.name
    cfg = configuration(code)
    source = Path(checkpoint["input"])
    active = current(Path(site["graph"]) / code)
    require(active["event"] == checkpoint["event"] and capture.name == code, "Stale checkpoint")
    old = read_extract(source / "input.jsonl", cfg)
    ev = Evidence.read(source / "pool.ev")
    raw = read_extract(capture / "raw", cfg)
    require(old.weeks == raw.weeks and ev.digest == active["summary"]["supplement_digest"]
            and engine.digest(source / "semantic.json") == checkpoint["semantic"], "Rebase facts before refresh")
    material = lines(capture / "material")
    full = lines(capture / "inventory")
    products, gaps = profiles(cfg, raw, material, full)
    prior = identities(old)
    grant = membership(prior, products, identities(raw), gaps, reassigned)
    if reassigned:
        reclassify(ev, identities(raw))
    before = read(engine.bundle(site, code) / "release.json")["grant"]
    require(all(set(before[k]) == {s for s, v in prior.items() if v["own"] == (k == "own")}
                for k in grant), "Old grant not equal to certified scope")
    added = sorted(products.keys() - prior.keys())
    folder.mkdir(parents=True)
    subset(capture / "raw", folder / "input.jsonl", products)
    frozen = read_extract(folder / "input.jsonl", cfg)
    changed, lost = engine.compare_weekly(old, frozen)
    require(not lost and all(key[0] in added for key in changed), "Old weekly observation changed")
    inv = [row for row in full if row["model_code"] in products]
    require(identities(frozen).keys() == products.keys() and len(inv) == len(products), "Missing raw members")
    relink(ev, products)
    ev.pool.update(profiles={k: r["profile"] for k, r in products.items()})
    ev.pool["summary"].update(eligible=len(products), excluded=dict(Counter(gaps.values())),
                              source_roster=len(full), origin_sha256=frozen.digest, inventory_sha256=hash_of(inv))
    daily = list(ev.daily)
    if prices:
        incoming = [row for row in prices if row["model_code"] in added
                    and row["category"] in cfg.facts["category"]["price_labels"]]
        require(set(added) == {row["model_code"] for row in incoming}, "Missing price for admitted product")
        daily.extend(incoming)
        daily.sort(key=lambda row: (row["source"], row["day"], row["id"]))
    engine.write(folder / "pool.ev", replace(ev, inventory=inv, daily=daily).payload())
    engine.write(folder / "semantic.json", fingerprints(raw.roster, material))
    report = dict(previous=active["event"], category=code, through=frozen.weeks[-1], grant=grant,
                  added=added, reassigned=sorted(reassigned), excluded=gaps, update=True, source=raw.digest)
    engine.write(folder / "report.json", report)
    engine.build(site, folder, additions=added, reassigned=reassigned)
    return products, report


def factory_metrics(folder, target):
    """Bind a factory-only certificate to the rechecked weekly ledger, never a public release."""
    model = read(folder / "graph/manifest.json")
    audit = read(folder / "audit.json")
    summary = audit["summary"]
    require(hash_of(summary) == audit["audit_sha256"] and hash_of(model) == summary["manifest_digest"]
            and model["input_sha256"] == engine.digest(folder / "input.jsonl"), "Stale metrics")
    out = target / "metrics"
    out.mkdir()
    for name in ("weekly.jsonl", "reconciliation.jsonl", "roster.jsonl"):
        src = folder / "graph" / name
        require(engine.digest(src) == model["files"][name], "Changed measure file")
        shutil.copyfile(src, out / name)
    with (out / "attributes.jsonl").open("xb") as stream:
        for row in read_extract(folder / "input.jsonl", configuration(folder.name)).attributes:
            stream.write((canonical(row) + "\n").encode())
    record = dict(status="verified", category_code=folder.name, project_id=model["project_id"],
                  weeks=model["weeks"], publication=dict(metrics="metrics"), published=False,
                  source_sha256=model["input_sha256"], metric_manifest=summary["manifest_digest"],
                  files={"metrics/" + path.name: engine.digest(path) for path in out.iterdir()})
    engine.write(target / "metrics.json", record)
    return record
