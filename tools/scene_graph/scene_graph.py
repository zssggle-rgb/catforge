"""Build, publish and query an approved category scene graph on a configured team brain."""

import argparse
import os
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from scene_model import (AUDIENCE, HAS, MEMBER, MEMBERS, OTHER, OWN, PATHS, RAW_FIELDS, ROOT,
                         ROSTER, SUPPORT, TABLE, keyed, load_review, prepare, read, require)
from common import activate, options, projection_config, read_archive
from lookup import adjacent, check_directions, pages
from publish import Brain, Target, canonical, connect_team, deliver, format_graph_code, load_config


def traces(brain, p, selected, *, code=None, audience=None, point=None):
    """Resolve both ends of each SKU-local scene without joining across composite memberships."""
    incoming = adjacent(brain, p, selected, "in")
    outgoing = adjacent(brain, p, selected, "out")
    documents = pages(brain, p, selected)
    result = []
    for slug in sorted(selected):
        raw = documents[slug]["data"]
        memberships, audiences, support, owners = [], [], [], []
        for other, edge in [*outgoing[slug].items(), *incoming[slug].items()]:
            for ev in edge["evidence"]:
                require((ev["sku"], ev["scene_id"]) == (raw["sku"], raw["scene_id"]), "路径跨款或跨解析场景")
                if ev["relation"] == OWN:
                    owners.append(other)
                elif not code or code == ev["code"]:
                    bucket = {MEMBER: memberships, AUDIENCE: audiences, SUPPORT: support}[ev["relation"]]
                    bucket.append(dict(ev, page=other))
        require(len(owners) == 1, "解析场景没有唯一 SKU")
        if audience or point:
            # Constrain the whole view to the actual buying question, criterion and point.
            def path_id(v):
                if v["relation"] == AUDIENCE:
                    return v["code"], v["question"], v["criterion"], v["point"]
                d = v["detail"]
                return v["code"], d["问题编号"], d["关注点编号"], d["卖点编号"]
            keys = {path_id(v) for v in (audiences if audience else support)
                    if (v.get("audience") == audience if audience else v["point"] == point)}
            support = [v for v in support if path_id(v) in keys]
            audiences = [v for v in audiences if path_id(v) in keys and (not audience or v["audience"] == audience)]
            memberships = [v for v in memberships if v["code"] in {k[0] for k in keys}]
        if memberships or not (code or audience or point):
            result.append(dict(scene=raw, scene_page=slug, sku_page=owners[0], memberships=memberships,
                               audiences=audiences, direct_support=support))
    return sorted(result, key=lambda r:(r["scene"]["sku"], r["scene"]["scene_id"]))


def query(brain, p, audit, *, sku=None, code=None, scene=None, audience=None, point=None):
    require(any((sku, code, audience)) and (not (scene or point) or sku) and not (audience and point), "查询条件无效")
    require((not sku or sku in audit["skus"]) and (not code or code in audit["codes"]), "未知 SKU 或通用场景")
    selected = None
    anchors = []
    if sku:
        anchors.append((audit["skus"][sku], "out", OWN))
    if code:
        anchors.append((audit["codes"][code], "in", MEMBER))
    if audience:
        if audience not in audit["audiences"]:
            return []
        anchors.append((audit["audiences"][audience], "in", AUDIENCE))
    if point:
        uid = audit["points"].get(sku, {}).get(point)
        if not uid:
            return []
        anchors.append((uid, "out", SUPPORT))
    for uid, direction, relation in anchors:
        anchor = p.by_id[uid]
        hits = {other for other, edge in adjacent(brain, p, [anchor], direction)[anchor].items()
                if edge["evidence"][0]["relation"] == relation}
        selected = hits if selected is None else selected & hits
    if scene:
        uid = audit["scenes"][sku].get(scene)
        selected &= {p.by_id[uid]} if uid else set()
    return traces(brain, p, selected, code=code, audience=audience, point=point)


def reconcile(rows, records, sku_ids, sku_links):
    """Compare native documents and each detail row with the independently pinned CSVs."""
    members, paths, expected_roles = Counter(), Counter(), Counter()
    expected_raw, coverage = {}, defaultdict(set)
    for r in rows[MEMBERS]:
        sku, scene, code = keyed(r)
        expected_raw[sku, scene] = ([r[k] for k in RAW_FIELDS], "" if code else r["处置说明"])
        if code:
            members[canonical(r)] += 1
            coverage[sku].add(code)
    for r in rows[PATHS]:
        paths[canonical(r)] += 1
        for field, role in (("直接客群编码", "直接"), ("语境客群编码", "语境")):
            for audience in r[field].split():
                expected_roles[(*keyed(r), r["问题编号"], r["关注点编号"], r["卖点编号"], role, audience)] += 1
    actual_raw, actual_members, actual_paths, roles = {}, Counter(), Counter(), Counter()
    for r in records:
        raw = r["scene"]
        key = raw["sku"], raw["scene_id"]
        require(key not in actual_raw and sku_ids[key[0]] == r["sku_page"], "解析场景重复或不属于对应 SKU")
        actual_raw[key] = ([raw[k] for k in RAW_FIELDS], raw["unassigned_reason"])
        actual_members.update(canonical(v["detail"]) for v in r["memberships"])
        actual_paths.update(canonical(v["detail"]) for v in r["direct_support"])
        roles.update((*key, v["code"], v["question"], v["criterion"], v["point"], v["role"], v["audience"]) for v in r["audiences"])
    require(actual_raw == expected_raw and expected_roles == roles and members == actual_members and paths == actual_paths,
            "脑中逐款解析场景、归属、客群或直接卖点与获批 CSV 不符")
    require(sku_ids.keys() == {r["SKU"] for r in rows[ROSTER]}, "逐款名单不符")
    for sku, slug in sku_ids.items():
        actual = {v["code"] for edge in sku_links[slug].values() for v in edge["evidence"] if v["relation"] == HAS}
        require(actual == coverage.get(sku, set()), "SKU 正向通用场景与明细不符 "+sku)
    by_role = Counter()
    for key, count in roles.items():
        by_role[key[-2]] += count
    return dict(checked_skus=len(sku_ids), classified_skus=len(coverage), raw_scenes=len(expected_raw),
                memberships=members.total(), direct_paths=paths.total(), audience_path_roles=dict(by_role),
                sku_groups_with_audience=len({(k[0], k[2]) for k in roles}), differences=0)


def execute(action, config, bindings, package=None, **filters):
    category, opt = options(config, bindings, "scene_graph")
    fc = load_config(ROOT / category["fact_config"])[0]
    _, cfg, manifest, p, directory = (read_archive(category["scope"], opt, projection_config(fc, opt), package)
                                     if package else prepare(category, opt))
    require(manifest["approved_review_sha256"] == opt["approved_review_sha256"] and manifest["version"] == opt["edition"],
            "归档与获批版本不符")
    if action == "build":
        return dict(package=str(directory), **manifest)
    audit = read(directory / "review.json")
    # Small native check in addition to the exhaustive bulk readback.
    local_pages = {p.by_id[x] for group in audit["scenes"].values() for x in group.values()}
    group_pages = {p.by_id[v] for v in audit["codes"].values()}
    incoming = Counter(b for _, b, _ in p.links)
    p.example = list(min(((a,b) for a,b,_ in p.links if a in local_pages and b in group_pages),
                         key=lambda pair:(incoming[pair[1]], pair)))

    def before(brain, client):
        for key, dep in manifest["upstream"].items():
            template = read(opt[key+"_config"])
            settings = dict(template, graph_code=format_graph_code(template["graph_code"], dict(category["scope"], scope_suffix="")),
                            graph_name=template["graph_name"].format(**category["scope"],scope_suffix=""))
            require(dep["manifest"]["graph"] == settings["graph_code"] and activate(brain, client,
                    SimpleNamespace(source=p.source, root=dep["entry"]), projection_config(fc,settings), dep["manifest"], False)["is_current"],
                    "场景所引用的上游图谱已换版 " + key)

    def after(brain, client, graph):
        state = activate(brain, client, graph, cfg, manifest, action == "publish")
        require(state["is_current"], "场景图不是当前版本")
        if action == "verify":
            _, rows = load_review(opt["review"], opt["approved_review_sha256"], (TABLE, MEMBERS, PATHS, ROSTER), OTHER)
            state["directions"] = check_directions(brain, graph)
            sku_ids = {s:p.by_id[v] for s,v in audit["skus"].items()}
            state["detail"] = reconcile(rows, traces(brain, graph, local_pages), sku_ids, adjacent(brain, graph, sku_ids.values(), "out"))
        return state

    if action == "query":
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name == cfg["publish"]["expected_target_name"]
                and target.source == p.source, "查询目标或来源不符")
        brain = Brain(target)
        require(brain.preflight()["action"] == "reuse", "目标脑未就绪")
        client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, target.source)
        before(brain, client)
        return dict(after(brain, client, p), rows=query(brain, p, audit, **filters))
    receipt = deliver(action, cfg, manifest, p, opt.get("target"), after, before_verify=before)
    return dict(receipt, package=str(directory), relation_counts=manifest["relation_counts"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("build", "publish", "verify", "query"))
    for name in ("config","bindings","package"):
        cli.add_argument("--"+name, required=name!="package", type=Path)
    for name in ("sku","scene","code","audience","point"):
        cli.add_argument("--"+name)
    try:
        print(canonical(execute(**vars(cli.parse_args()))))
    except (KeyError, OSError, TypeError, ValueError, RuntimeError) as exc:
        cli.exit(1, str(exc)+"\n")
