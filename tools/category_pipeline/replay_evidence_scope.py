"""Read-only acceptance run on a pinned snapshot, its layers and frozen intake rows."""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import check_evidence_scope as independent
from intake import read, require
from run import digest


def replay(root: Path, pin: str, baseline=False):
    from catforge_gtm import business_priority, decision_evidence, purchase_context
    from catforge_gtm.category_grounding import build_routes
    from expert_pack import scope_products

    snap = read(root / "snapshot.json", pin)

    def layer(name, asset=None, part="graph"):
        return read(root / (name + ".json"), snap["assets"][asset or name]["files"][part])

    basis = layer("basis")["profiles"]
    fields = layer("purposes")["products"]
    roles = layer("roles")["products"]
    own = {s for s, node in layer("peers")["nodes"].items() if node["own"]}
    drivers = {k: v["name"] for k, v in layer("values", "chain", "values")["drivers"].items()}
    path = root / "intake" / "manifest.json"
    intake = read(path, snap["assets"]["intake"]["sha256"])
    meta = scope_products(snap, path)
    require(meta.keys() == basis.keys() == fields.keys() == intake["accepted"].keys(), "名单不一致")
    results = {}
    counts = Counter()
    for sku, row in meta.items():
        doc = read(path.with_name("sku-" + sku + ".json"), intake["accepted"][sku]["sha256"])
        b = basis[sku]
        want = independent.expected(doc, b["conflicts"])
        require(want.sku == sku == b["identity"]["sku"] and
                want.source == row["source"] == b["source_sha256"], "混款或混版")
        reasons = {h: dict(b["reasons"][h], factors=r["factors"],
                           quotes=[dict(b["passages"][k], ref=k) for k in r["refs"]])
                   for h, r in row["reasons"].items()}
        card = dict(row, fields=roles[sku]["fields"], reasons=reasons)
        sources = decision_evidence.project_sources(sku, b, row, drivers, (), {})
        ctx = purchase_context.purchase_context(sku, b, row, sources)
        pack = SimpleNamespace(cards={sku: card}, differences={}, drivers=drivers,
                               routes={sku: build_routes(sku, b, drivers)})
        proofs = business_priority.core_proofs(pack, sku)
        paths, selected = independent.observations(sku, sources, ctx, proofs)
        diff = want.differences(paths, selected)
        diff["lead_mismatch"] = sorted(k for k, v in fields[sku]["links"].items()
                                       if not want.check_field(v))
        core = {h for h, reason in reasons.items() if reason["role"] == "核心"}
        active = set(ctx.reasons) if ctx else set()
        counts.update(dict(products=1, own=int(sku in own), original=len(core), readable=int(bool(active)),
                           comparable=len(active & core), priority=len(selected), ranked_skus=int(bool(selected)),
                           missing_skus=int(bool(active & core) and not selected)))
        for k, errors in diff.items():
            counts[k] += len(errors)
        results[sku] = dict(model=b["identity"]["model"], own=sku in own, limits=row["limits"],
                            source=row["source"], comparable=sorted(active & core), priority=sorted(selected),
                            expected=sorted(want.priority), differences=diff)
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
