"""Read-only batch acceptance, independent of the scheduler and without a model key."""

import argparse
from pathlib import Path

from analysis import digest, packed, require
from compact_acceptance import audit_one
from evidence_check import inspect_candidate
from link_inputs import validate_inputs
from link_review import confirmed_subset
from product_material import ProductMaterial, fingerprint
from reason_inputs import Case
from sku_batch import Batch
from sku_chain import build
from sku_checkpoint import Checkpoints, GROUPS, read
from whole_reasons import prepare
from whole_view import project


def inspect_recoveries(data, selected):
    """Walk back from the accepted graph, excluding context-only quotes from comparison proof."""
    case = Case(data, selected)
    for key, entry in data.narrowed.items():
        proof = entry["support"]
        sid = proof["point"]
        edges = case.responses(key)
        require(set(edges) == {sid} and selected["reverse"][sid].get(key) == "直接回应"
                and key not in selected["aliases"] and key + "/" + sid not in selected["held"],
                "局部恢复方向缺少双向证据")
        edge = edges[sid]
        demand = data.directions[key]
        require(edge.get("origin") == "原文回查" and edge["scope"] == demand["question"]
                and edge["standards"] == demand["links"] and edge["anchors"] == proof["anchors"]
                and edge["context_only"] == proof["context_only"]
                and set(case.sources(key)).isdisjoint(proof["context_only"]),
                "辅助原文被当成比较证据或关联范围扩大")
        for i, ids in enumerate(edge["standards"]):
            for uid in ids:
                require(set(case.sources(key)).intersection(data.standard(i, uid)["refs"], data.points[sid]["basis"]),
                        "独立需求缺少卖点原文")


def inspect_groups(raw, groups, steps):
    require(list(groups) == list(GROUPS), "五组缺失或次序错误")
    facts, product, demand, links, reasons = (groups[key] for key in GROUPS)
    require(inspect_candidate(raw, facts["value"])["status"] == "verified", "原件复查失败")
    src = ProductMaterial(facts["value"], raw.fields, digest((packed(facts["value"]) + "\n").encode()))
    data = validate_inputs(src, product["value"], product["approval"], demand["value"],
                           read(steps / "demand/reference.json")["value"], demand["pairs"], partial=True)
    selected = confirmed_subset(data, links["proposals"], read(steps / "links/reference.json")["value"])
    require(selected == links["value"], "争议边被采用")
    inspect_recoveries(data, selected)
    case = Case(data, selected)
    reading = prepare(case, dict(omit=[], shuffle_seed=None))
    final = reasons["value"]
    require(final["identity"] == raw.identity and final["seal"] == reading.seal and
            final["input_seal"] == case.seal and final["evidence"] == fingerprint(reading.evidence),
            "整机输入错款或错版")
    for key, driver in final["drivers"].items():
        require(all(driver[k] == v for k, v in reading.standards[key].items()), "无直接依据的比较")
    for item in final["reasons"].values():
        require(item["sources"] and set(item["sources"]) <= reading.ids, "理由无原文")
    view = project(final)
    require(view == reasons["view"] and view["primary"], "整机视图不符或缺主线")
    return dict(points=len(data.points), withheld=len(product["withheld"]), directions=len(data.directions),
                primary_with_comparison=sum(bool(x["standards"]) for x in view["primary"].values()),
                unlinked_primary=[k for k, x in view["primary"].items() if not x["standards"]],
                pending=len(data.view["pending"]), narrowed=sorted(data.narrowed), held=len(selected["held"]),
                direct=sum(bool(case.responses(k)) for k in case.rows), drivers=len(final["drivers"]),
                primary=[item["text"] for item in view["primary"].values()],
                other=[item["text"] for item in view["other"].values()], complete=view["complete"])


def audit(batch, expected):
    folder = batch.out
    path = folder / "report.json"
    require(digest(path.read_bytes()) == expected, "批次摘要不符")
    report = read(path)
    require(report["finished"] and report["order"] == batch.order and report["results"].keys() == batch.rows.keys()
            and {p.name for p in folder.iterdir() if p.is_dir()} == batch.rows.keys(), "范围不符或批次未结束")
    results = {}
    for sku, row in report["results"].items():
        rec, bundle = batch.load(sku)
        require(fingerprint(rec) == row["receipt"] and rec["sha256"] == row["sha256"]
                and rec["state"] == row["state"] and rec["state"] in ("complete", "partial")
                and rec["calls"] == row["calls"] and row["groups"] == list(GROUPS), "回执未齐或受阻")
        raw, catalogue = batch.material(sku)
        if "pipeline" in batch.cfg:
            results[sku] = audit_one(batch, sku, raw, rec, bundle)
            continue
        book = Checkpoints(folder / sku, raw, batch.cfg["engine"], catalogue, replay=True)
        replay = build(raw, catalogue, book, batch.rows[sku]["evidence_sha256"])
        require(book.steps == rec["steps"] and book.reused == rec["calls"] and packed(replay) == packed(bundle),
                "重放不一致")
        results[sku] = inspect_groups(raw, bundle["groups"], folder / sku)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("report_sha256")
    args = parser.parse_args()
    print(packed(audit(Batch(args.deployment.resolve(), args.checksum), args.report_sha256)))
