"""Publish the approved choice graph independently of scored brand rankings."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import tempfile
from typing import TypedDict

from graph_delivery import Release, check_inputs, deliver_all, preview, verified_pointer
from common import Facts, Graph, activate, freeze_graph, read, require
from lookup import adjacent
from publish import Brain, Target, connect_team, format_graph_code, hash_of, load_package
from purchase_evidence import Approval, reviewed
from purchase_graph import Relation
from run import write_state
from stages import CODE
from storage import lease

CHOICE = "同次选购竞品"
UPSTREAM = ("industry", "parsed", "claims", "audiences", "scenes", "tasks", "criteria", "battle")


class Publication(TypedDict):
    action: str
    run_id: str
    calculation: str
    results: str
    output: str
    approval: Approval
    previous: dict[str, str | None]
    program: str


def upstream(work, item):
    pointers = {}
    for key in UPSTREAM:
        slug, sha = verified_pointer(work, key, item["brain_id"], item["snapshot"])
        if key == "battle":
            require(sha == item["battle_sha256"], "战场快照已变化")
        pointers[slug] = sha
    require(len(pointers) == len(UPSTREAM), "上游图入口重复")
    return pointers


def prepare(code, item, settings: Publication, edges: list[Relation], output):
    work = Path(item["work"])
    fc, fm, nodes, _ = load_package(work / "fact-config.json", work / "facts")
    proof = read(work / "facts-verify.json")
    require(fm["batch_key"] == item["snapshot"] and fm["category"] == code
            and fc["project_id"] == item["project_id"] and proof["manifest_sha256"] == hash_of(fm)
            and proof["brain_id"] == item["brain_id"] and proof["status"] == "verified",
            "事实版本、项目或目标脑改变")
    scope = {k: edges[0][k] for k in ("project_id", "category_code", "period", "snapshot")}
    options = dict(graph_code=format_graph_code("{category_code}-purchase-competitors", scope),
                   graph_name=code + " · SKU 选购竞品", link_source="catforge-purchase-competitors")
    edition = settings["run_id"]
    facts = Facts(fc, fm, nodes)
    g = Graph(scope, options["graph_name"], facts, edition, relation_name=CHOICE)
    ids, lists, counts = {}, {}, Counter(e["anchor"] for e in edges)
    for edge in edges:
        for key in ("anchor", "peer"):
            src = edge["sources"][key]
            ids[src["sku"]] = facts.sku(src["sku"], src["model"], src["brand"])
    require(ids.keys() == counts.keys(), "图中出现未纳入发布范围的型号")
    for sku, uid in ids.items():
        data = dict(sku=sku, model=facts.skus[sku]["data"]["model_name"], scope=scope,
                    published=counts[sku], algorithm=edges[0]["version"])
        node = g.node("purchase_list", [sku], data["model"] + " · 选购竞品", data)
        lists[sku] = node
        g.link(g.root, "收录选购竞品", node, dict(sku=sku))
        g.link(uid, "有选购竞品", node, dict(sku=sku))
    for edge in edges:
        g.link(ids[edge["anchor"]], CHOICE, ids[edge["peer"]],
               dict(detail=edge, release=edition, review_status="已批准发布", approval=settings["approval"]["reference"]))
    previous = settings["previous"][code]
    require(previous is None or re.fullmatch("[0-9a-f]{64}", previous), "缺少有效的前序批次")
    metadata = dict(fact_manifest_hash=hash_of(fm), previous=previous, upstream=upstream(work, item),
                    counts=dict(anchors=len(ids), pairs=len(edges)), approval=settings["approval"],
                    program=settings["program"], review_status="选购关系已批准发布，适用条件见逐条证据")
    _, _, manifest, _, path = freeze_graph(g, dict(options, packages=output / "packages"),
                                           fc, edition, dict(skus=ids, lists=lists), metadata)
    binding = read(work / "battle-publish-bind.json")
    require(binding["expected_target_name"] == fc["publish"]["expected_target_name"], "战场与事实目标不符")
    return Release(work, work / binding["target"], path, hash_of(manifest), options, scope, item["brain_id"])


def live_choices(brain, graph, ids, direction, selected=None):
    """Read actual native links. Keep conditional solutions and direct products distinct."""
    slugs = [graph.by_id[ids[sku]] for sku in (selected or ids)]
    data = []
    for source, peers in adjacent(brain, graph, slugs, direction).items():
        for dest, link in peers.items():
            for item in link["evidence"]:
                if item["relation"] == CHOICE:
                    edge = item["detail"]
                    endpoints = tuple(graph.by_id[ids[edge[k]]] for k in ("anchor", "peer"))
                    require(item["review_status"] == "已批准发布"
                            and endpoints == ((source, dest) if direction == "out" else (dest, source)),
                            "竞品方向或发布状态不符")
                    data.append(item)
    return data


def reconcile(brain, graph, manifest, audit):
    owners = audit["skus"]
    require(audit["lists"].keys() == owners.keys() and len(owners) == manifest["counts"]["anchors"],
            "选购主体数不符")
    pairs = defaultdict(set)
    for item in live_choices(brain, graph, owners, "out"):
        edge = item["detail"]
        require(edge["peer"] in owners and edge["anchor"] != edge["peer"], "选购对手越界")
        pairs[edge["anchor"]].add(edge["peer"])
    count = sum(map(len, pairs.values()))
    require(pairs.keys() == owners.keys() and count == manifest["counts"]["pairs"]
            and min(map(len, pairs.values())) >= 3, "线上逐款选购覆盖不足")
    return dict(verified_anchors=len(pairs), verified_pairs=count, minimum=min(map(len, pairs.values())),
                by_sku={k: sorted(v) for k, v in pairs.items()})


def query(index, code, sku, reverse=False):
    record = read(index)["categories"][code]
    release = Release(**{**record, **{k: Path(record[k]) for k in ("package", "work", "target")}})
    require(release.scope["category_code"] == code, "查询品类不一致")
    cfg, manifest, graph = release.open()
    target = Target.load(release.target)
    require(target.name == cfg["publish"]["expected_target_name"] and target.source == graph.source
            and target.expected_brain_id == release.brain_id, "查询目标不符")
    brain = Brain(target)
    require(brain.preflight()["action"] == "reuse", "图谱未就绪")
    client = connect_team(brain.endpoint, brain.handoff, release.brain_id, graph.source)
    check_inputs(brain, graph, manifest)
    state = activate(brain, client, graph, cfg, manifest, False)
    require(state["is_current"], "所选竞品版本已失效")
    ids = read(release.package / "review.json")["skus"]
    require(sku in ids, "该 SKU 不在本品类机型池")
    direction = "in" if reverse else "out"
    rows = live_choices(brain, graph, ids, direction, [sku])
    return dict(state, brain_id=release.brain_id, version=manifest["version"], category=code,
                sku=sku, direction=direction, results=rows)


def packages(settings, output):
    calc, groups = reviewed(settings)
    releases = {code: prepare(code, item, settings, groups[code], output)
                for code, item in calc["categories"].items()}
    return calc, releases


def run_release(deployment, request, *, verify_only=False, expected=None):
    raw = deployment.read_bytes()
    settings: Publication = json.loads(raw)
    stamp = hashlib.sha256(raw).hexdigest()
    require((verify_only or expected == stamp) and settings["action"] == "publish_purchase_graph"
            and request and not request.is_symlink()
            and read(request) == dict(action=settings["action"], run_id=settings["run_id"],
                                       deployment_sha256=stamp), "选购发布任务单不符")
    require((CODE / "SOURCE_COMMIT").read_text().strip() == settings["program"], "登记发布程序版本已改变")
    calculation = read(Path(settings["calculation"]))
    if calculation.get("manage_storage") is True:
        with lease(calculation["lease"]):
            return _deliver(settings, verify_only)
    return _deliver(settings, verify_only)


def _deliver(settings, verify_only):
    output = Path(settings["output"])
    require(output.is_absolute() and output.resolve() != Path(settings["results"]).resolve(), "须使用独立发布目录")
    output.mkdir(parents=True, exist_ok=True)
    calc, releases = packages(settings, output)
    if not verify_only:
        write_state(output / "preflight.json", {k: preview(r) for k, r in releases.items()})
    receipts = deliver_all(releases, output, reconcile, verify_only=verify_only)
    summary = dict(status="verified", run_id=settings["run_id"], published=True, program=settings["program"],
                   subjects=sum(r["verified_anchors"] for r in receipts.values()),
                   edges=sum(r["verified_pairs"] for r in receipts.values()),
                   minimum=min(r["minimum"] for r in receipts.values()), coverage_met=True,
                   workbook_sha256=calc["workbook_sha256"], approval=settings["approval"])
    categories = {k: dict(vars(r), work=str(r.work), target=str(r.target), package=str(r.package))
                  for k, r in releases.items()}
    write_state(output / "acceptance-report.json", dict(summary, categories=categories))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("category", nargs="?")
    parser.add_argument("sku", nargs="?")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.preview:
        if args.category or args.sku or args.reverse:
            parser.error("预检须单独指定已登记的发布配置")
        with tempfile.TemporaryDirectory() as tmp:
            _, releases = packages(read(args.index), Path(tmp))
            print(json.dumps({k: preview(r) for k, r in releases.items()}, ensure_ascii=False))
    elif args.category and args.sku:
        print(json.dumps(query(args.index, args.category, args.sku, args.reverse), ensure_ascii=False))
    else:
        parser.error("查询须指定发布回执、品类和 SKU")
