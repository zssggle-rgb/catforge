"""Publish and read a category's approved user tasks, including their SKU-local evidence."""

import argparse
import os
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from task_model import (AUDIENCES, CONDITION, DIRECT, GAPS, HAS, MEMBER, MEMBERS, OWN, PATHS, RAW_FIELDS,
                        RAW_POINT, RAW_SCENE, ROOT, ROSTER, SCENES, TABLES, load_review, named_ids, prepare, read, require)
from common import activate, options, projection_config, read_archive
from lookup import adjacent, check_directions, pages
from publish import Brain, Target, canonical, connect_team, deliver, format_graph_code, load_config


def read_tasks(brain, projection, slugs):
    documents = pages(brain, projection, slugs)
    incoming = adjacent(brain, projection, slugs, "in")
    outgoing = adjacent(brain, projection, slugs, "out")
    result = []
    for slug in sorted(documents):
        raw = documents[slug]["data"]
        owners, links = [], []
        for endpoint, edge in [*incoming[slug].items(), *outgoing[slug].items()]:
            for ev in edge["evidence"]:
                require((ev["sku"], ev["task_id"]) == (raw["sku"],raw["task_id"]), "任务证据跨款或跨任务")
                if ev["relation"] == OWN:
                    owners.append(endpoint)
                else:
                    links.append(dict(ev,page=endpoint))
        require(len(owners)==1, "解析任务没有唯一的 SKU")
        result.append(dict(task=raw, page=slug, sku_page=owners[0], links=links))
    return result


def query(brain, p, audit, *, sku=None, task=None, code=None, audience=None, scene=None, point=None):
    require((sku or code or audience or scene) and (not (task or point) or sku)
            and sum(bool(v) for v in (audience,scene,point))<=1, "请指定 SKU 或通用维度，本款任务和卖点须同时指定 SKU")
    require((not sku or sku in audit["skus"]) and (not code or code in audit["codes"]), "未知 SKU 或通用任务")
    anchors = []
    if sku:
        anchors.append((audit["skus"][sku], "out", {OWN}))
    if code:
        anchors.append((audit["codes"][code], "in", {MEMBER}))
    if audience:
        anchors.append((audit["audiences"].get(audience), "in", AUDIENCES))
    if scene:
        anchors.append((audit["scenes"].get(scene), "in", SCENES))
    if point:
        anchors.append((audit["points"].get(sku,{}).get(point), "out", {DIRECT, RAW_POINT, CONDITION}))
    selected = None
    for uid, direction, types in anchors:
        if not uid:
            return []
        slug = p.by_id[uid]
        hits = {s for s,e in adjacent(brain,p,[slug],direction)[slug].items() if any(v["relation"] in types for v in e["evidence"])}
        selected = hits if selected is None else selected & hits
    if task:
        uid = audit["tasks"][sku].get(task)
        selected &= {p.by_id[uid]} if uid else set()
    result = []
    for record in read_tasks(brain,p,selected):
        if code:
            record["links"] = [v for v in record["links"] if v.get("code")==code]
        if scene or audience or point:
            source_uid, _, types = anchors[-1]
            record["links"] = [v for v in record["links"] if v["relation"] in types and v["page"]==p.by_id[source_uid]]
        if record["links"] or not (code or scene or audience or point):
            result.append(record)
    return result


def reconcile(rows, records, sku_pages, sku_out):
    def key(row):
        return row["SKU"], row["任务编号"]
    expected = {key(r): r for r in rows[MEMBERS]}
    gaps = {key(r): r for r in rows[GAPS]}
    members, paths, coverage = Counter(), Counter(), set()
    seen = set()
    for record in records:
        raw = record["task"]
        sku, tid = k = raw["sku"], raw["task_id"]
        r = expected[k]
        require(k not in seen and record["sku_page"]==sku_pages[sku] and all(raw[f]==r[f] for f in RAW_FIELDS)
                and raw["direct_gap"]==gaps.get(k) and raw["unassigned_reason"]==("" if r["编码"] else r["归属说明"]),
                "原任务、缺口或 SKU 归属回读不符")
        seen.add(k)
        evidence = record["links"]
        for v in evidence:
            if v["relation"]==MEMBER:
                members[canonical(v["detail"])] += 1
            if v["relation"] in SCENES | AUDIENCES | {DIRECT}:
                paths[canonical(v["detail"])] += 1
        require({v["point"] for v in evidence if v["relation"]==RAW_POINT}==named_ids(r["原直接卖点"]).keys()
                and {v["scene_id"] for v in evidence if v["relation"]==RAW_SCENE}==named_ids(r["原场景"]).keys(),
                "本款原关系回读不符")
    expected_members = Counter(canonical(r) for r in rows[MEMBERS] if r["编码"])
    require(seen==expected.keys() and members==expected_members and paths==Counter(canonical(r) for r in rows[PATHS]),
            "任务、分类或逐条依据与审阅包不符")
    for sku, slug in sku_pages.items():
        coverage.update((sku, v["task_id"], v["code"]) for edge in sku_out[slug].values()
                        for v in edge["evidence"] if v["relation"]==HAS)
    require(sku_pages.keys()=={r["SKU"] for r in rows[ROSTER]} and coverage=={
        (*key(r),r["编码"]) for r in rows[MEMBERS] if r["编码"]}, "SKU 正向归属与逐款明细不符")
    return dict(skus=len(sku_pages), tasks=len(seen), memberships=members.total(), paths=paths.total(), differences=0)


def execute(action, config, bindings, package=None, **filters):
    require(action in ("build","publish","verify","query"), "未知操作")
    category, opt = options(config,bindings,"task_graph")
    fc = load_config(ROOT/category["fact_config"])[0]
    cfg = projection_config(fc,opt)
    _, _, manifest, p, directory = read_archive(category["scope"],opt,cfg,package) if package else prepare(category,opt)
    require(manifest["approved_review_sha256"]==opt["approved_review_sha256"] and manifest["version"]==opt["edition"]
            and manifest["review_status"]=="approved", "归档与获批任务版本不符")
    if action=="build":
        return dict(package=str(directory), **manifest)
    audit = read(directory/"review.json")
    groups = {p.by_id[u] for u in audit["codes"].values()}
    locals_ = {p.by_id[u] for by_sku in audit["tasks"].values() for u in by_sku.values()}
    degree = Counter(b for a,b,_ in p.links)
    p.example = list(min(((a,b) for a,b,_ in p.links if a in locals_ and b in groups), key=lambda pair:(degree[pair[1]],pair)))

    def before(brain, client):
        for name,dep in manifest["upstream"].items():
            settings = read(opt[name+"_config"])
            scope = dict(category["scope"], scope_suffix="")
            settings.update(graph_code=format_graph_code(settings["graph_code"], scope), graph_name=settings["graph_name"].format_map(scope))
            require(dep["manifest"]["graph"]==settings["graph_code"] and activate(brain,client,
                    SimpleNamespace(source=p.source,root=dep["entry"]),projection_config(fc,settings),dep["manifest"],False)["is_current"],
                    "任务所引用的上游图已换版 "+name)

    def after(brain, client, graph):
        if action=="verify":
            _, rows = load_review(opt["review"],opt["approved_review_sha256"],TABLES,())
            directions = check_directions(brain,graph)
            sku_pages = {s:p.by_id[u] for s,u in audit["skus"].items()}
            detail = reconcile(rows,read_tasks(brain,p,locals_),sku_pages,adjacent(brain,p,sku_pages.values(),"out"))
        state = activate(brain,client,graph,cfg,manifest,action=="publish")
        require(state["is_current"], "任务图不是当前版本")
        if action=="verify":
            state.update(detail=detail,directions=directions)
        return state

    if action=="query":
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name==cfg["publish"]["expected_target_name"] and target.source==p.source,
                "查询目标或来源不符")
        brain = Brain(target)
        require(brain.preflight()["action"]=="reuse","目标脑未就绪")
        client = connect_team(brain.endpoint,brain.handoff,target.expected_brain_id,target.source)
        before(brain,client)
        return dict(after(brain,client,p), rows=query(brain,p,audit,**filters))
    return dict(deliver(action,cfg,manifest,p,opt.get("target"),after,before_verify=before),
                package=str(directory),evidence_counts=manifest["evidence_counts"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("build","publish","verify","query"))
    for name in ("config","bindings","package"):
        parser.add_argument("--"+name,type=Path,required=name!="package")
    for name in ("sku","task","code","audience","scene","point"):
        parser.add_argument("--"+name)
    try:
        print(canonical(execute(**vars(parser.parse_args()))))
    except (KeyError,ValueError,TypeError,RuntimeError,OSError) as exc:
        parser.exit(1,str(exc)+"\n")
