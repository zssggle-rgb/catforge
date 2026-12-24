"""Read-only acceptance run on a pinned snapshot, its layers and frozen intake rows."""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import check_evidence_scope as independent
from intake import read, require
from run import digest


def project_fields(root, snap, data, docs, values, baseline):
    """Recompute all market memberships with the original votes and original price windows."""
    import field_audit
    import field_markets
    import field_order
    from field_purposes import reasons

    def manifest(name):
        return read(root / (name + "-manifest.json"), snap["assets"][name]["sha256"])

    cfg = read(root / "chain-plan.json", manifest("chain")["order"]["plan_sha256"])
    audit = read(root / "purposes-audit.json", manifest("purposes")["files"]["audit"])
    data.update(pin=snap["assets"]["comparison"]["sha256"], audit=audit, scope=snap["scope"],
                values=values, docs=docs)
    if not baseline:
        data.update(field_order.evidence_inputs(docs, data["comparison"], cfg["config"]["market"]))
        # Recovered memberships are never promoted. Keep only still-supported quotes.
        for s, items in audit["recoveries"].items():
            whole = reasons(data["docs"][s])
            audit["recoveries"][s] = {h: f for h, f in items.items()
                                       if whole[h]["role"] == "核心" and f["ref"] in whole[h]["sources"]}
    fields = field_markets.project(data, audit["topics"], audit["votes"])
    field_audit.verify(fields, data)
    if baseline:
        require(fields == data["purposes"], "无法复现原战场")
    data["purposes"] = fields
    return fields["products"]


def replay(root: Path, pin: str, baseline=False):
    from catforge_gtm import business_priority, decision_evidence, purchase_context
    from catforge_gtm.category_grounding import build_routes
    from catforge_gtm.category_projection import card_reasons, _materials, _profile, read_differences
    from catforge_gtm.catalog import Product
    from catforge_gtm.semantic import Profile
    from check_value_comparison import check_sources
    from expert_pack import scope_products
    from catforge_gtm.evidence_scope import bind, restricted
    from evidence_scope import local_conflicts
    from peer_purposes import _node
    from role_evidence import material

    snap = read(root / "snapshot.json", pin)
    dictionary = read(root / "fields.json", snap["scope"]["dictionary_sha256"])

    def layer(name, asset=None, part="graph"):
        return read(root / (name + ".json"), snap["assets"][asset or name]["files"][part])

    basis = layer("basis")["profiles"]
    purposes = layer("purposes")
    fields = purposes["products"]
    roles = layer("roles")["products"]
    nodes = layer("peers")["nodes"]
    own = {s for s, node in nodes.items() if node["own"]}
    data = dict(purposes=purposes, comparison=layer("comparison"), facets={},
                markets=layer("markets", "chain", "markets"),
                roster={s: dict(model_name=n["model"], brand_name=n["brand"], own=n["own"])
                        for s, n in nodes.items()})
    values = layer("values", "chain", "values")
    drivers = {k: v["name"] for k, v in values["drivers"].items()}
    path = root / "intake" / "manifest.json"
    intake = read(path, snap["assets"]["intake"]["sha256"])
    meta = scope_products(snap, path, None if baseline else basis)
    require(meta.keys() == basis.keys() == fields.keys() == intake["accepted"].keys(), "名单不一致")
    docs = {s: read(path.with_name("sku-" + s + ".json"), item["sha256"])
            for s, item in intake["accepted"].items()}
    fields = project_fields(root, snap, data, docs, values, baseline)
    results, cards, routes, trusted = {}, {}, {}, {}
    counts = Counter()
    for sku, row in meta.items():
        doc = docs[sku]
        b = bind(basis[sku], row)
        want = independent.expected(doc, b["conflicts"])
        trusted[sku] = want
        require(want.sku == sku == b["identity"]["sku"] and
                want.source == row["source"] == b["source_sha256"], "混款或混版")
        node = _node(data, sku, set())
        if not baseline:
            require(not set(node["parameters"]).intersection(want.fields), "冲突登记项参与竞品比较")
            require({x["field"] for x in b["conflicts"] + local_conflicts(doc)} == want.fields,
                    "市场配置核验遗漏")
        reasons = card_reasons(b, row)
        card = dict(row, fields=roles[sku]["fields"], reasons=reasons)
        materials = tuple(_materials(b, dictionary["source_table"]))
        sources = decision_evidence.project_sources(sku, b, row, drivers, materials, dictionary["fields"])
        counts["parameters"] += sum(c.kind == "parameter" for c in sources)
        counts["claim_quotes"] += sum(c.kind == "claim" for c in sources)
        if not baseline:
            check_sources(dict(sku=sku, sources=[s.model_dump(mode="json") for s in sources]),
                          b, doc, dictionary["fields"], drivers)
        profile = Profile()
        _profile(profile, Product(sku=sku, model=b["identity"]["model"], node=sku), b,
                 card["fields"], "", drivers, materials, blocked=restricted(row))
        messaging = {(h, r.evidence["question"], r.evidence["point"], a["ref"])
                     for r in profile.relations if r.name == "直接回应购买问题"
                     for a in r.evidence["anchors"] for h in a["reasons"]}
        counts["message_paths"] += len(messaging)
        ctx = purchase_context.purchase_context(sku, b, row, sources)
        cards[sku], routes[sku] = card, build_routes(sku, b, drivers)
        pack = SimpleNamespace(cards=cards, differences={}, drivers=drivers, routes=routes)
        proofs = business_priority.core_proofs(pack, sku)
        paths, selected = independent.observations(sku, sources, ctx, proofs)
        diff = want.differences(paths, selected)
        counts["direct_paths"] += len(paths)
        eligible = {k for k in want.paths if k not in want.contextual and k[0] in want.intact_reasons}
        diff["unsupported_message"] = sorted(messaging - eligible)
        diff["missing_message"] = sorted(eligible - messaging)
        diff["priority_context"] = sorted({h for h, item in (ctx.reasons.items() if ctx else ())
                                           if item.role == "核心"} ^ want.priority)
        diff["wrong_edge"] = sorted(p.code for p in proofs
            if (p.code, (p.standard or "").split("/")[-1], p.point, p.ref) not in eligible)
        if not baseline:
            facts = material(dict(data, nodes=nodes, comparison=data["registered"]), sku)
            require(facts["conflicts"] == b["conflicts"], "配置冲突偏离封存结果")
            diff["fact_mismatch"] = sorted(h for h, r in facts["reasons"].items()
                if (r["role"] == "核心") != (h in want.priority)
                or set(r["refs"]) != {k[3] for k in want.paths if k[0] == h}
                or set(r["standards"]) != {sku + "/" + k[1] for k in want.paths if k[0] == h})
        diff["lead_mismatch"] = sorted(k for k, v in fields[sku]["links"].items()
                                       if not want.check_field(v))
        diff["peer_mismatch"] = sorted(k for k, v in fields[sku]["links"].items()
            if {e["reason"] for e in v["evidence"] if not e["recovered"] and e["reason"] in want.priority}
            != {e["reason"] for e in node["lead"].get(k, ())})
        core = {h for h, reason in doc["groups"]["reasons"]["value"]["whole"].items()
                if reason["role"] == "核心"}
        active = set(ctx.reasons) if ctx else set()
        counts.update(dict(products=1, own=int(sku in own), original=len(core), readable=int(bool(active)),
                           comparable=len(active & core), priority=len(selected), ranked_skus=int(bool(selected)),
                           missing_skus=int(bool(active & core) and not selected)))
        for k, errors in diff.items():
            counts[k] += len(errors)
        results[sku] = dict(model=b["identity"]["model"], own=sku in own, limits=row["limits"],
                            source=row["source"], comparable=sorted(active & core), priority=sorted(selected),
                            expected=sorted(want.priority), differences=diff, core=sorted(core),
                            leads=sorted(node["lead"]), outgoing=row["outgoing"],
                            readable=bool(active), parameters=sum(c.kind == "parameter" for c in sources),
                            blocked_slots=sorted({doc["passages"][r][0] for r, _ in doc["provenance"]["source_conflicts"]
                                                  if r in doc["passages"]}
                                                 | {c["slot"] for c in b["conflicts"]}),
                            paths=len(paths), message_paths=len(messaging))
    contrasts = layer("differences")
    pairs = read_differences(cards, contrasts, routes)
    require(set(pairs) == {(s, t) for s, row in results.items() for t in row["outgoing"]},
            "竞品方向遗漏或改变")
    for (s, t), rows in pairs.items():
        for h, item in rows.items():
            original = contrasts["products"][s]["peers"][t]["reasons"][h]["evidence_pair"]
            if not original:
                continue
            allowed = {(key[3], *proof) for key, proof in trusted[s].paths.items() if key[0] == h}
            safe = not trusted[t].quarantine and any((x["ref"], x["source"], x["text"]) in allowed
                                                     for x in original["left"])
            for sku, side in ((s, "left"), (t, "right")):
                profile = basis[sku]
                require(all(profile["passages"][x["ref"]]["text"] == x["text"] and
                            profile["passages"][x["ref"]]["evidence_id"] == x["source"]
                            for x in original[side]), "对照引文混款或错引")
                blocked = results[sku]["blocked_slots"]
                if any(profile["passages"][x["ref"]]["slot"] in blocked for x in original[side]):
                    safe = False
            if not baseline:
                require((item["evidence"] == original if safe else item["evidence"] is None
                         and item["decision"] == "unknown"), "对照误拦或误放")
            if not safe:
                results[s].setdefault("review_pairs", []).append([t, h])
    counts["pairs"] = len(pairs)
    counts["bilateral"] = sum(bool(p.get("left") and p.get("right")) for v in pairs.values()
                              for item in v.values() if (p := item.get("evidence")))
    counts["directions"] = sum(len(x["outgoing"]) for x in results.values())
    counts["shared_lead"] = sum(bool(set(x["leads"]) & set(results[t]["leads"]))
                                for x in results.values() for t in x["outgoing"])
    if not baseline:
        require(not any(counts[k] for k in diff), "独立证据验收失败 " + str(counts))
    return dict(scope=snap["scope"], edition=snap["edition"], pin=pin, baseline=baseline,
                counts=dict(counts), products=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("snapshot_sha256")
    parser.add_argument("--baseline", action="store_true", help="measure historical deviations without approving them")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = replay(args.root, args.snapshot_sha256, args.baseline)
    with args.report.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, sort_keys=True)
    print(report["scope"]["category_code"], report["counts"], digest(args.report))
