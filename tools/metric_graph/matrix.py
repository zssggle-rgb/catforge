"""Category acceptance matrix. Candidate differences have no authority to publish a purchase decision."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .sources import CATALOG, require


def compare_choices(domain, packets):
    """Accept a sensitivity run only if the archived candidate order is reproduced exactly."""
    approved = defaultdict(set)
    for edge in domain["ranks"]:
        approved[edge["anchor"]].add(edge["peer"])
    seen, changes = set(), []
    for packet in packets:
        baseline, revised = packet["baseline"], packet["corrected"]
        require(packet["archived"] == baseline, "Cannot reproduce original candidates")
        require(baseline.keys() == revised.keys() and not seen.intersection(baseline), "Mixed candidate scopes")
        seen.update(baseline)
        for sku, prior in baseline.items():
            now = revised[sku]
            for peers in (prior, now):
                require(len(peers) == len(set(peers)) and sku not in peers
                        and set(peers) <= domain["skus"].keys(), "Duplicate or invalid candidate")
            if now != prior:
                removed = set(prior) - set(now)
                changes.append(dict(sku=sku, before=prior, after=now, added=sorted(set(now) - set(prior)),
                                    removed=sorted(removed), approved_removed=sorted(removed & approved[sku])))
    require(seen == approved.keys() and seen, "Incomplete replay")
    return dict(anchors=len(seen), changed=len(changes), reordered=sum(not r["added"] and not r["removed"]
                for r in changes), approved_removed=sum(len(r["approved_removed"]) for r in changes),
                changes=sorted(changes, key=lambda r: r["sku"]), digest=hash_of(packets))


def row(audit, evidence, replay=None):
    summary = audit["summary"]
    require(hash_of(summary) == audit["audit_sha256"], "Invalid audit")
    require(all(summary[k] == evidence[k] for k in ("category_code", "project_id")), "Wrong evidence category")
    require(summary["supplement_digest"] == hash_of(evidence), "Evidence mismatch")
    sources, domain = summary["sources"], evidence["domain"]
    status = []
    if summary["no_units"]:
        status.append("missing_weekly_units")
    if not summary["voc_skus"] and not evidence.get("pool"):
        status.append("voc_unavailable")
    if any(v.get("unknown", 0) for v in summary["daily"].values()):
        status.append("shop_unverified")
    if summary["exceptions"]:
        status.append("quarantined_references")
    if domain:
        require(sources["ranks"]["purchase_manifest"] == domain["manifest"] and
                sources["ranks"]["digest"] == hash_of(domain["ranks"]), "Purchase edition mismatch")
        if summary["domain"]["missing"] and not evidence.get("pool"):
            status.append("partial_graph_coverage")
        if summary["domain"]["changed_skus"]:
            status.append("review_changed_inputs")
    else:
        status.append("graph_unavailable")
    result = None
    if replay:
        require(domain and replay["manifest"] == domain["manifest"]
                and replay["weekly"] == sources["retail"]["digest"]
                and replay["category_code"] == summary["category_code"], "Wrong replay batch")
        result = compare_choices(domain, replay["packets"])
    elif domain:
        status.append("no_replay")
    return dict(category_code=summary["category_code"], batch_id=summary["batch_id"],
                product_coverage=sources.get("inventory", {}).get("product"),
                project_id=summary["project_id"], weeks=summary["weeks"], audit_sha256=audit["audit_sha256"],
                roster=len(summary["roster"]), weekly_skus=len(summary["roster"])-len(summary["no_units"]),
                price_coverage={k: len(v) for k, v in summary["price_skus"].items()},
                graph_skus=summary["domain"]["matched"] if domain else None,
                voc_skus=summary["voc_skus"], blockers=status, replay=result, review_status="candidate")


def matrix(folder):
    rows = []
    for code in json.loads(CATALOG.read_bytes())["categories"]:
        audit = json.loads((folder/(code+".audit")).read_bytes())
        evidence = json.loads((folder/(code+".ev")).read_bytes())
        path = folder/(code+".replay")
        item = row(audit, evidence, json.loads(path.read_bytes()) if path.is_file() else None)
        require(item["category_code"] == code, "Category order mismatch")
        rows.append(item)
    require(len({canonical([r["project_id"], r["weeks"]]) for r in rows}) == 1, "Incomparable windows")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(canonical(matrix(parser.parse_args().folder)))
