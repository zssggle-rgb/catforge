"""Load pinned material and graph sources, without passing a later graph to a historical pair."""
from dataclasses import dataclass
from pathlib import Path

import snapshot_order
from intake import identifier, read, require
from role_facts_order import _registered
from tools.graph_refresh.change_plan import Pair, targets
from tools.sku_profiles.sku_identity import same
from tools.graph_refresh.material_changes import Record, clean, document, extract


@dataclass
class Context:
    raw: Record
    index: dict
    facts: dict
    pairs: list[Pair]
    fields: list[str]
    holds: list[str]
    archived: list[str]


def _context(record, node, index, facts, excluded):
    docs = record.documents
    holds = list(record.holds)
    changes, pairs = [], []
    archived = []
    if not holds:
        for old, new in zip(docs, docs[1:]):
            pairs.append(Pair(record.sku, "history", old, new))
        if record.prior:
            a, b = record.prior.slots, docs[-1].slots
            for i in sorted(a.keys() | b.keys()):
                if a.get(i) != b.get(i):
                    archived.append([i, "tag" if i in a and i in b and a[i][1:] == b[i][1:] else "text"])
    if excluded:
        holds.append("existing_review")
    if index:
        identity = node["identity"]
        if (not same(identity["brand"], record.identity["brand_name"])
                or not same(identity["model"], record.identity["model_name"])):
            holds.append("graph_identity")
        attrs = {x["field"]: clean(x["raw"]) for x in facts["parameters"].values()}
        changes = sorted(k for k in attrs.keys() | record.attributes.keys()
                         if attrs.get(k, "") != record.attributes.get(k, ""))
        origins = facts["origins"]
        rows = facts["source_slots"]
        periods = {(origins[k]["period"], origins[k]["raw_row_id"]) for k in rows}
        if len(periods) != 1 or not docs:
            holds.append("origin")
        elif not holds:
            period, row = next(iter(periods))
            old = document(period, row, [dict(x, tag=origins[k]["tag"]) for k, x in rows.items()])
            if period > docs[-1].period:
                holds.append("older_than_graph")
            else:
                reasons = tuple(x["text"] for _, x in sorted(node["reasons"].items()))
                pairs.append(Pair(record.sku, "current", old, docs[-1], reasons))
    elif record.prior and not excluded:
        holds.append("missing_graph")
    return Context(record, index, facts, pairs, changes, sorted(set(holds)), archived)


def load(cfg, workspace):
    raw = read(Path(cfg["raw"]["path"]), cfg["raw"]["sha256"])
    proof = read(Path(cfg["accepted"]["path"]), cfg["accepted"]["sha256"])
    require(proof["decision"] == "pass" and proof["reviewer"] and
            all(proof["checks"].get(k) is True for k in snapshot_order.CHECKS), "上游未验收")
    path = Path(proof["manifest"])
    report = read(path, proof["sha256"])
    order = report["order"]
    _registered(workspace, order, proof["sha256"])
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    require(order["action"] == snapshot_order.ACTION and order["stage"] == "full"
            and report["status"] == "candidate" and report["edition"] == graph["edition"]
            and report["scope"] == graph["scope"]
            and all(raw[k] == graph["scope"][k] for k in ("project_id", "category_code")), "跨图版本或范围")
    asset = graph["assets"]["intake"]
    intake = read(Path(asset["manifest"]), asset["sha256"])
    basis = graph["assets"]["basis"]
    nodes = read(Path(basis["manifest"]).parent / "graph.json", basis["files"]["graph"])["profiles"]
    require(nodes.keys() == graph["products"].keys() == intake["accepted"].keys(), "图谱分母不符")
    keys = {identifier(x) for x in cfg["skus"]}
    all_keys = {x["model_code"] for x in raw["roster"]}
    require(0 < len(keys) == len(cfg["skus"]) and keys <= all_keys, "名单缺失、重复或越界")
    full = keys == all_keys
    require(full == bool(cfg.get("pilot")), "全量必须绑定通过的小样")
    records, groups = extract(raw, keys)
    contexts = {}
    for s, record in records.items():
        index = graph["products"].get(s)
        facts = {}
        if index:
            source = Path(asset["manifest"]).parent / ("sku-" + s + ".json")
            doc = read(source, intake["accepted"][s]["sha256"])
            facts = doc["groups"]["facts"]["value"]
            require(doc["identity"] == nodes[s]["identity"] and doc["identity"]["sku"] == s
                    and doc["source_sha256"] == index["source"] == nodes[s]["source_sha256"]
                    and facts["source_slots"] == {**nodes[s]["sources"], **nodes[s]["audiences"]},
                    "单款证据不符")
        contexts[s] = _context(record, nodes.get(s), index, facts, s in intake["excluded"])
    scope = dict(edition=graph["edition"], project_id=raw["project_id"], category_code=raw["category_code"],
                 captured=raw["captured"], through=raw["through"], previous=raw["previous"], review=raw["review"],
                 exited=sorted(raw["baseline"].keys() - all_keys) if full else [],
                 legacy_totals={k: raw[k] for k in ("previous_edges", "candidates")} if full else None)
    return scope, contexts, groups


def entry(ctx, decisions):
    item = ctx.raw
    current = next((decisions[p.key()] for p in ctx.pairs if p.lane == "current"), None)
    actions = set(current["actions"]) if current else set()
    if item.remap:
        actions.add("refresh_sources")
    if ctx.holds:
        actions.add("hold")
    elif not ctx.index:
        actions.add("new_sku")
    affected = {k for k, v in ctx.facts.get("source_slots", {}).items()
                if current and v["slot"] in current["review_old"]}
    work = targets(ctx.index, actions, ctx.fields, affected=affected)
    if "hold" in actions:
        status = "hold"
    elif "new_sku" in actions:
        status = "new"
    elif actions & {"value_review", "comparison", "check_limits", "emphasis", "verify_citations"} or ctx.fields:
        status = "local_review"
    else:
        status = "reuse"
    return dict(status=status, legacy=item.legacy, records=item.remap, prior_changes=ctx.archived,
                holds=ctx.holds, fields=ctx.fields, business=item.business, scope=work,
                source=ctx.index["source"] if ctx.index else None,
                limits=ctx.index["limits"] if ctx.index else [],
                history=[p.key() for p in ctx.pairs if p.lane == "history"],
                current=next((p.key() for p in ctx.pairs if p.lane == "current"), None))
