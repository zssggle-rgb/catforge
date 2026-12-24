"""Project approved, occurrence-level purchase criteria onto their versioned upstream graphs."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/task_graph"))
import task_model as tasks
from common import Facts, Graph, dependency, freeze_graph, load_review, require
from publish import canonical, hash_of, load_package

GROUPS, MEMBERS, POINTS, COVER, GAPS, EMPTY = (
    "候选表.csv", "逐款归属.csv", "逐项卖点依据.csv", "逐款覆盖.csv", "缺口与待核.csv", "原标准无直接回应.csv")
TABLES = (GROUPS, MEMBERS, POINTS, COVER, GAPS, EMPTY)
OWN, MEMBER, HAS = "有本款选择标准", "归入通用关注点", "关注通用项"
DIRECT, CONDITION, UNUSED = "直接回应", "比较前提", "原直接边未采用"
LOCAL_TASK, LOCAL_SCENE, CONDITION_TASK = "本款任务的选择标准", "本款场景的选择标准", "比较前提的目标任务"
NATIVE = "品牌 型号 本款关注点 含义 来源性质 厂家引文 购买问题 选择标准 支持范围 直接回应 原比较前提 本款任务 本款客群 本款场景".split()
PATH_FIELDS = {"任务":"对应任务", "场景":"对应场景", "直接客群":"对应客群", "语境客群":"对应客群"}


def identity(row):
    return row["SKU"], row["购买问题编号"], row["关注点编号"], int(row["题内序号"])


class TaskIndex(NamedTuple):
    local: dict
    common: dict
    supported: set


class Sources(NamedTuple):
    skus: dict
    points: dict
    audiences: tasks.scene.AudienceIndex
    scenes: tasks.SceneIndex
    tasks: TaskIndex


def task_index(archive, deps, review):
    _, _, manifest, projection, directory = archive
    require(manifest["approved_review_sha256"] == review["approved_tasks_sha256"] and
            all(manifest["upstream"][k]["manifest"] == deps[k][2] for k in ("parsed", "audience", "scene")),
            "任务图与获批审阅或上游版本不符")
    local, common, supported = {}, {}, set()
    with (directory/"nodes.jsonl").open() as stream:
        for line in stream:
            node = json.loads(line)
            data, uid = node["data"], node["id"]
            slug = projection.by_id[uid]
            ref = (uid, slug, projection.proofs[slug])
            if node["kind"] == "common_task":
                common[data["code"]] = data["name"], ref
            elif node["kind"] == "sku_parsed_task":
                local[data["sku"], data["task_id"]] = data["本款任务"], ref
    with (directory/"edges.jsonl").open() as stream:
        for line in stream:
            for ev in json.loads(line)["evidence"]:
                if ev["relation"] == tasks.DIRECT:
                    supported.add((ev["sku"], ev["task_id"], ev["code"], ev["detail"]["卖点编号"]))
    return TaskIndex(local, common, supported)


def path_endpoint(sources, key, sid, path, row):
    sku, qid, cid, _ = key
    kind, local, code = (path[k] for k in ("kind", "local", "code"))
    trail = (sku, local, code, qid, cid, sid)
    if kind == "任务":
        require(local in json.loads(row["本款任务"]) and (sku,local,code,sid) in sources.tasks.supported,
                "任务路径与本款标准和任务直接卖点不符")
        name, ref = sources.tasks.common[code]
    elif kind == "场景":
        require(local in json.loads(row["本款场景"]) and trail in sources.scenes.paths, "场景缺同题直接依据")
        name, ref = sources.scenes.common[code]
    else:
        a = sources.audiences
        require((sku,local,code) in a.members, "客群缺本款归属")
        if kind == "直接客群":
            require(trail in a.support, "客群缺同题直接依据")
        else:
            require(kind == "语境客群" and path["basis"]["aid"] == local and path["basis"]["code"] == code
                    and (sku,path["scene"],path["scene_code"],qid,cid,sid,local,code) in sources.scenes.contexts,
                    "客群缺少已核场景依据")
        name, ref = a.names[code], a.refs[code]
    require(path["name"] == name, "通用维度名称不符")
    return ref


def link_native(g, standard, key, data, sources):
    sku = key[0]
    for field, index, role in (("本款任务", sources.tasks.local, LOCAL_TASK), ("本款场景", sources.scenes.local, LOCAL_SCENE)):
        for code, name in json.loads(data[field]).items():
            actual, ref = index[sku,code]
            require(actual == name, "本款原维度名称不符")
            g.link(standard, role, tasks.external(g,ref), dict(key=key,local=code))


def link_points(g, standard, key, row, evidence, sources, point_ids):
    sku, code = key[0], row["编码"]
    raw, kept = json.loads(row["直接回应"]), json.loads(row["本次采用卖点"])
    require(len(kept) == len(set(kept)) and set(kept) <= raw.keys() and (code or not kept), "归属直接卖点不符")
    expected_conditions = Counter((x["卖点"],x["目标"]) for x in json.loads(row["原比较前提"]))
    found, conditions, attached = Counter(), Counter(), defaultdict(set)
    for e in evidence:
        sid, role = e["卖点编号"], e["作用"]
        uid, name, quote, ref = sources.points[sku,sid]
        require(name == e["解析卖点"] and quote == e["厂家引文"], "卖点与本款厂家引文不符")
        ev = dict(key=key,code=code,point=sid)
        point_ids[sku][sid] = uid
        if role == CONDITION:
            tid, task_name = e["前提目标"].split(" ",1)
            actual, target = sources.tasks.local[sku,tid]
            require(actual == task_name, "比较前提的本款目标任务不符")
            conditions[sid,tid] += 1
            g.link(standard, CONDITION_TASK, tasks.external(g,target), dict(ev,local=tid))
        else:
            require(raw.get(sid) == name and role == (DIRECT if sid in kept else UNUSED)
                    and not e["前提目标"], "直接回应与原边未采用混淆")
            found[sid] += 1
        g.link(tasks.external(g,ref), role, standard, dict(ev,detail=e))
        paths, pending = json.loads(e["同题已核路径"]), json.loads(e["待核上游路径"])
        require(role == DIRECT or not (paths or pending), "比较前提或未采纳卖点不能支撑维度")
        for path in paths:
            ref = path_endpoint(sources,key,sid,path,row)
            attached[PATH_FIELDS[path["kind"]]].add(path["name"])
            g.link(standard, path["kind"], tasks.external(g,ref), dict(ev,path=path))
        for unconfirmed in pending:
            require(unconfirmed["reason"].strip() and unconfirmed["path"] not in paths, "待核路径已被当作直接依据")
    require(found == Counter(raw.keys()) and conditions == expected_conditions, "标准原直接关系或比较前提不完整")
    for field in set(PATH_FIELDS.values()):
        require(row[field] == " ｜ ".join(sorted(attached[field])), "本项通用维度汇总不符 "+field)


def project(g, review, rows, sources):
    by_sku = {s:r for (s,),r in tasks.unique(rows[COVER],"SKU").items()}
    definitions = {c:r for (c,),r in tasks.unique(rows[GROUPS],"编码").items()}
    require(by_sku.keys() == sources.skus.keys() == g.facts.skus.keys() and
            0 < len(definitions) == review["groups"] <= 20, "SKU 或通用关注点范围不符")
    skus = {s:g.facts.sku(s,r["型号"]) for s,r in by_sku.items()}
    require(all(uid == sources.skus[s]["sku_node"] for s,uid in skus.items()), "SKU 事实身份不符")
    codes, standards, point_ids = {}, {}, defaultdict(dict)
    for code,r in definitions.items():
        require(all(r[k].strip() for k in ("编码","通用关注点","定义","易混反例")), "通用关注点定义不完整")
        uid = g.node("common_criterion", [code], r["通用关注点"], dict(code=code,name=r["通用关注点"],definition=r["定义"],
                     boundary=r["易混反例"],review_status="approved",detail=r))
        codes[code] = uid
        g.link(g.root,"收录通用关注点",uid,dict(code=code))
        g.link(g.facts.ref(g.facts.category),"有通用关注点定义",uid,dict(code=code))
    members, evidence, gaps = defaultdict(dict), defaultdict(list), defaultdict(dict)
    for row in rows[MEMBERS]:
        key, code = identity(row), row["编码"]
        require(code not in members[key], "重复的标准归属")
        members[key][code] = row
    for row in rows[POINTS]:
        key, code = identity(row), row["编码"]
        require(key in members and code in members[key], "孤立的卖点依据")
        evidence[key,code].append(row)
    for row in rows[GAPS]:
        key, code = identity(row), row["编码"]
        require(key in members and code in members[key] and code not in gaps[key] and row["原因"].strip(), "缺口归属不符")
        gaps[key][code] = row
    empty = {identity(r):r for r in rows[EMPTY]}
    require(len(empty) == len(rows[EMPTY]), "无直接回应标准重复")
    no_direct, assigned, sku_codes = set(), defaultdict(set), defaultdict(set)
    counts_by_code = defaultdict(set)
    supported_skus = defaultdict(set)
    for key, choices in members.items():
        sku, qid, cid, seq = key
        first = next(iter(choices.values()))
        native = {k:first[k] for k in NATIVE}
        require(cid and seq >= 0 and bool(qid) == bool(seq) and ("" not in choices or len(choices)==1)
                and all(first[k] == by_sku[sku][k] for k in ("品牌","型号")), "标准身份或归属不符")
        raw = json.loads(native["直接回应"])
        if qid and not raw:
            no_direct.add(key)
            require(key in empty and all(first[k]==v for k,v in empty[key].items()), "无直接回应标准有遗漏")
        uid = g.node("sku_purchase_standard", [sku,cid,canonical([qid,seq])], first["型号"]+" · "+first["选择标准"],
                     dict(key=key,native=native,result_sha256=sources.skus[sku]["result_sha256"],gaps=gaps[key],
                          no_direct=empty.get(key),unassigned=choices.get("")))
        standards[canonical(key)] = uid
        g.link(skus[sku], OWN, uid, dict(key=key))
        link_native(g,uid,key,native,sources)
        for code,r in choices.items():
            require(all(r[k]==v for k,v in native.items()), "同条标准不同归属的原文不一致")
            kept = json.loads(r["本次采用卖点"])
            expected_gap = not code or not kept
            require(expected_gap == (code in gaps[key]) and (not expected_gap or r["审阅说明"] == gaps[key][code]["原因"]),
                    "原标准或本项直接支撑缺口不符")
            if code:
                require(r["通用关注点"] == definitions[code]["通用关注点"], "通用关注点名称不符")
                g.link(uid,MEMBER,codes[code],dict(key=key,code=code,detail=r))
                g.link(skus[sku],HAS,codes[code],dict(key=key,code=code))
                assigned[sku].add(key)
                sku_codes[sku].add(code)
                counts_by_code[code].add(key)
                if kept:
                    supported_skus[code].add(sku)
            link_points(g,uid,key,r,evidence[key,code],sources,point_ids)
    require(no_direct == empty.keys(), "无直接回应标准范围不符")
    sku_keys = defaultdict(set)
    for key in members:
        sku_keys[key[0]].add(key)
    for sku,r in by_sku.items():
        keys = sku_keys[sku]
        normal = {k for k in keys if k[1]}
        expected = [len({k[2] for k in keys}),len(normal),len(normal & assigned[sku]),len(normal-assigned[sku]),
                    len(keys-normal),len(keys-normal-assigned[sku])]
        fields = ("原关注点数","选择标准数","已归属标准数","未归属标准数","独立原关注点数","未归属独立原关注点数")
        require(expected == [int(r[f]) for f in fields] and
                r["通用关注点"] == " ｜ ".join(definitions[c]["通用关注点"] for c in sorted(sku_codes[sku])), "逐款覆盖不符 "+sku)
    for code,r in definitions.items():
        keys = counts_by_code[code]
        require(keys and [len({(s,c) for s,_,c,_ in keys}),sum(bool(k[1]) for k in keys),len({k[0] for k in keys}),len(supported_skus[code])]
                == [int(r[f]) for f in ("原关注点数","选择标准数","SKU数","有直接回应SKU数")], "通用关注点规模不符 "+code)
    counts = dict(skus=len(skus),raw_criteria=len({(s,c) for s,_,c,_ in members}),standards=sum(bool(k[1]) for k in members),
                  standalone=sum(not k[1] for k in members),without_direct=len(empty),unassigned=sum(bool(k[1]) and "" in cs for k,cs in members.items()))
    require(all(review[k]==v for k,v in counts.items()), "审阅回执的数量不符")
    def used(named):
        return {c:ref[0] for c,ref in named.items() if ref[0] in g.facts.used}
    def used_local(index):
        selected = defaultdict(dict)
        for (sku,local), (_,ref) in index.items():
            if ref[0] in g.facts.used:
                selected[sku][local] = ref[0]
        return selected
    return dict(skus=skus,codes=codes,standards=standards,points=point_ids,audience=used(sources.audiences.refs),
                local_task=used_local(sources.tasks.local),local_scene=used_local(sources.scenes.local),
                task=used({c:r for c,(_,r) in sources.tasks.common.items()}),scene=used({c:r for c,(_,r) in sources.scenes.common.items()})), counts


def prepare(category, opt):
    review, rows = load_review(opt["review"],opt["approved_review_sha256"],TABLES,())
    fc, fm, nodes, _ = load_package(ROOT/category["fact_config"],opt["facts"])
    scope = {k:review[k] for k in ("project_id","category_code","snapshot")}
    require(scope == dict(project_id=fc["project_id"],category_code=fm["category"],snapshot=fm["batch_key"])
            and all(category["scope"][k]==scope[k] for k in ("project_id","category_code")), "关注点与事实快照不符")
    deps = {k:dependency(category,opt,fc,k) for k in ("parsed","audience","scene","task")}
    skus, points = tasks.scene.parsed_index(deps["parsed"],scope,hash_of(fm),review)
    sources = Sources(skus,points,tasks.scene.audience_index(deps["audience"],deps["parsed"][2],review),
                      tasks.scene_index(deps["scene"],deps,review),task_index(deps["task"],deps,review))
    graph = Graph(scope,opt["graph_name"],Facts(fc,fm,nodes),opt["edition"],relation_name="关注点关联")
    audit, counts = project(graph,review,rows,sources)
    upstream = {k:dict(entry=v[3].root,manifest=v[2]) for k,v in deps.items()}
    kinds = Counter(ev["relation"] for edge in graph.edges.values() for ev in edge["evidence"])
    return freeze_graph(graph,opt,fc,opt["edition"],audit,dict(**counts,groups=review["groups"],upstream=upstream,
        previous=opt.get("previous"),approved_review_sha256=opt["approved_review_sha256"],fact_manifest_hash=hash_of(fm),
        review_status="approved",evidence_counts=dict(kinds)))
