"""Collect evidence at the granularity of one occurrence of a purchase criterion."""

import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/task_groups"))
from task_evidence import approved, evidence, grouped, load_scenes, quoted, require
from audiences import canonical, hash_of, read, roster


class TaskIndex(NamedTuple):
    names: dict
    members: dict


def load_tasks(directory, digest, scope, audience_sha, scene_sha):
    raw = (directory / "核对.json").read_bytes()
    manifest = json.loads(raw)
    require(hashlib.sha256(raw).hexdigest() == digest and all(manifest[k] == v for k,v in scope.items())
            and manifest["approved_audiences_sha256"] == audience_sha and manifest["approved_scenes_sha256"] == scene_sha,
            "任务审定版本与画像、场景或客群来源不符")
    def rows(filename):
        data = (directory / filename).read_bytes()
        require(hashlib.sha256(data).hexdigest() == manifest["files"][filename], "获批任务表已更改")
        return csv.DictReader(data.decode("utf-8-sig").splitlines(keepends=True))
    definitions = grouped(list(rows("通用任务候选.csv")), "编码")
    names = {code:row["通用任务"] for code,row in definitions.items()}
    members = defaultdict(dict)
    for r in rows("逐款任务归属.csv"):
        if r["编码"]:
            key, code = (r["SKU"], r["任务编号"]), r["编码"]
            require(code in names and code not in members[key], "任务归属重复或编码不在该任务表")
            members[key][code] = [s.split(" ",1)[0] for s in r["本归属直接卖点"].split(" ｜ ") if s]
    return TaskIndex(names, members)


def collect(doc, audiences, scenes, tasks):
    sku, slots = doc["sku"], doc["source_slots"]
    items = grouped(doc["items"], "id")
    edges = {(r["from"],r["relation"],r["to"]) for r in doc["relations"]}
    params = defaultdict(list)
    for r in doc["relations"]:
        if r["relation"] == "关联本款参数":
            ref = r["to"]
            params[r["from"]].append(dict(ref=ref, **doc["parameters"][ref], relation_evidence=r["evidence"]))
    people, _, exact = audiences

    def item(sid):
        x = items[sid]
        require(x["dimension"]=="卖点", "应为本款卖点")
        return dict(name=x["name"], quote=quoted(evidence(x,slots)), parameters=params.get(sid,[]))

    records, seen = {}, set()
    def add(q, seq, c):
        cid, qid = c["关注点"], q["编号"]
        v = items[cid]
        require(v["dimension"]=="关注点", "选择标准未指向本款关注点")
        native_tasks = {t:items[t]["name"] for t in q["用户任务"] if (t,"对应关注点",cid) in edges}
        native_people = {a:items[a]["name"] for a in q["目标客群"] if (a,"关注",cid) in edges}
        native_scenes = {u:items[u]["name"] for u in q["使用场景"] if (u,"对应关注点",cid) in edges}
        direct = {}
        for sid in c["直接回应"]:
            require(sid not in direct and (cid,"由卖点回应",sid) in edges, "选择标准的直接卖点关联不符")
            paths = []
            for tid in native_tasks:
                for code, supported in tasks.members.get((sku,tid),{}).items():
                    if sid in supported:
                        paths.append(dict(kind="任务",local=tid,code=code,name=tasks.names[code]))
            for aid in q["目标客群"]:
                for code in sorted(exact.get((sku,aid,qid,cid,sid),())):
                    paths.append(dict(kind="直接客群",local=aid,code=code,name=people[code]))
            for uid in native_scenes:
                for code, sc in scenes.paths.get((sku,uid,qid,cid,sid),{}).items():
                    paths.append(dict(kind="场景",local=uid,code=code,name=sc["通用场景"]))
                    for entry in json.loads(sc["语境补充依据"]):
                        if entry["aid"] in q["目标客群"]:
                            a = entry["code"]
                            paths.append(dict(kind="语境客群",local=entry["aid"],code=a,name=people[a],
                                              scene=uid,scene_code=code,basis=entry))
            direct[sid] = dict(item(sid), paths=paths)
        conditions = []
        for pair in c["比较前提关联"]:
            tid,sid = pair["目标"],pair["卖点"]
            require(tid in q["用户任务"] and items[tid]["dimension"]=="任务", "前提目标不属于本题")
            conditions.append(dict(sid=sid, tid=tid, target=items[tid]["name"], **item(sid)))
        key = canonical([qid,cid,seq])
        require(key not in records, "标准标识重复")
        records[key] = dict(qid=qid, cid=cid, sequence=seq, name=v["name"], meaning=v["statement"],
                            origin=v["interpretation"], quote=quoted(evidence(v,slots)), question=q["购买问题"],
                            standard=c["选择标准"], scope=c["支持范围"], direct=direct, conditions=conditions,
                            local_tasks=native_tasks, local_audiences=native_people, local_scenes=native_scenes)
        seen.add(cid)
    for q in grouped(doc["购买决策因素画像"]["购买问题"],"编号").values():
        for seq,c in enumerate(q["选择标准"],1):
            add(q,seq,c)
    for cid,v in items.items():
        if v["dimension"]=="关注点" and cid not in seen:
            add(dict(编号="",购买问题="",用户任务=[],使用场景=[],目标客群=[]),0,
                dict(关注点=cid,选择标准=v["statement"],支持范围="",直接回应=[],比较前提关联=[]))
    return dict(brand=doc["brand"],model=doc["model"],records=records)


def inputs(config, bindings):
    profile, local = read(config), read(bindings)
    def path(key):
        return bindings.parent / Path(local[key]).expanduser()
    sources, scope = roster(path("profiles"), profile)
    a,s,t = [local["approved_"+k+"_sha256"] for k in ("audiences","scenes","tasks")]
    audiences = approved(path("audiences"),a,scope)
    scenes = load_scenes(path("scenes"),s,scope,a)
    tasks = load_tasks(path("tasks"),t,scope,a,s)
    products = {sku:collect(doc,audiences,scenes,tasks) for sku,doc in sources.items()}
    stamp = dict(scope,approved_tasks_sha256=t,approved_scenes_sha256=s,approved_audiences_sha256=a,
                 format_version=1)
    return products, stamp, profile, local
