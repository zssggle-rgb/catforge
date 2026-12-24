"""Resolve task-local evidence from immutable SKU, audience and scene reviews."""

import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"tools/scene_groups"))
from scenes import approved, evidence, grouped, quoted, require


class SceneIndex(NamedTuple):
    members: dict
    paths: dict


def load_scenes(directory, digest, scope, audience_digest):
    raw = (directory/"核对.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, "获批场景清单摘要不符")
    m = json.loads(raw)
    require(all(m[k] == v for k,v in scope.items()) and m["approved_audiences_sha256"] == audience_digest,
            "场景、客群与解析批次不一致")
    def rows(name):
        path = directory/name
        require(hashlib.sha256(path.read_bytes()).hexdigest() == m["files"][name], "场景审阅文件已改变 "+name)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))
    members, paths = defaultdict(dict), defaultdict(dict)
    for r in rows("逐款场景归属.csv"):
        key, code = (r["SKU"], r["本款场景编号"]), r["编码"]
        require(code not in members[key], "场景归属重复")
        members[key][code] = r
    for r in rows("购买问题与卖点证据.csv"):
        key = (r["SKU"], r["本款场景编号"])
        path = (*key, r["问题编号"], r["关注点编号"], r["卖点编号"])
        require(r["编码"] in members[key] and r["编码"] not in paths[path], "场景路径归属不符")
        paths[path][r["编码"]] = r
    return SceneIndex(members, paths)


def extract(d, audience, scenes):
    names, members, exact = audience
    sku, slots = d["sku"], d["source_slots"]
    items = grouped(d["items"], "id")
    questions = grouped(d["购买决策因素画像"]["购买问题"], "编号")
    edges = {(e["from"],e["relation"],e["to"]) for e in d["relations"]}
    result = {}
    for tid,t in items.items():
        if t["dimension"] != "任务":
            continue
        direct = {s:dict(name=v["name"], quote=quoted(evidence(v,slots))) for s,v in items.items()
                  if (tid,"由卖点回应",s) in edges and v["dimension"]=="卖点"}
        native = {u:v["name"] for u,v in items.items() if (u,"对应任务",tid) in edges and v["dimension"]=="场景"}
        eligible = {}
        for u,name in native.items():
            member = scenes.members.get((sku,u),{})
            require(member and all(r["本款场景"] == name for r in member.values()), "原场景与已审阅的场景不符")
            eligible[u] = {c:r["通用场景"] for c,r in member.items() if c}
        paths, qs, conditions = [], {}, []
        for qid,q in questions.items():
            if tid not in q["用户任务"]:
                continue
            qs[qid] = dict(question=q["购买问题"], standards=[], audiences={aid:{
                code:dict(name=names[code],position=position) for code,position in members.get((sku,aid),{}).items()
            } for aid in q["目标客群"]})
            for c in q["选择标准"]:
                cid = c["关注点"]
                local_conditions = [pair for pair in c["比较前提关联"] if pair["目标"] == tid]
                for pair in local_conditions:
                    s = pair["卖点"]
                    conditions.append(dict(qid=qid, cid=cid, standard=c["选择标准"], sid=s,
                                           name=items[s]["name"], scope=c["支持范围"]))
                qs[qid]["standards"].append(dict(cid=cid, standard=c["选择标准"], scope=c["支持范围"],
                            linked=(tid,"对应关注点",cid) in edges,
                            responses={s:items[s]["name"] for s in c["直接回应"]}))
                if (tid,"对应关注点",cid) not in edges:
                    continue
                path = dict(qid=qid, question=q["购买问题"], cid=cid, criterion=items[cid]["name"],
                            standard=c["选择标准"], scope=c["支持范围"], responses={})
                for sid in c["直接回应"]:
                    require((cid,"由卖点回应",sid) in edges, "选择标准与解析卖点不符")
                    people, local_ids = {}, defaultdict(list)
                    for aid in q["目标客群"]:
                        for code in sorted(exact.get((sku,aid,qid,cid,sid), ())):
                            people[code] = names[code]
                            local_ids[code].append(aid)
                    contexts = []
                    for u in q["使用场景"]:
                        if u not in native:
                            continue
                        for code,r in scenes.paths.get((sku,u,qid,cid,sid),{}).items():
                            require(code in eligible[u], "场景证据超出逐款归属")
                            contexts.append(dict(uid=u, code=code, name=eligible[u][code],
                                audiences={a:names[a] for a in r["语境客群编码"].split()},
                                context_basis=json.loads(r["语境补充依据"])))
                    path["responses"][sid] = dict(name=items[sid]["name"], audiences=people, audience_ids=local_ids, scenes=contexts)
                paths.append(path)
        result[tid] = dict(name=t["name"], meaning=t["statement"], origin=t["interpretation"],
                           quote=quoted(evidence(t,slots)), direct=direct, native=native, eligible=eligible,
                           questions=qs, paths=paths, conditions=conditions)
    return dict(brand=d["brand"],model=d["model"],tasks=result)
