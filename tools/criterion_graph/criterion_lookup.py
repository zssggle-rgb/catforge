"""Read individual standards and independently reconcile the six approved tables."""

import json
from collections import Counter, defaultdict

from criterion_model import (CONDITION, CONDITION_TASK, COVER, DIRECT, EMPTY, GAPS, GROUPS, HAS, LOCAL_SCENE,
                             LOCAL_TASK, MEMBER, MEMBERS, NATIVE, OWN, POINTS, UNUSED, canonical, identity, require)
from lookup import adjacent, pages

DIMS = {"任务":"task","场景":"scene","直接客群":"audience","语境客群":"audience"}


def reconcile(brain, p, audit, rows):
    def slug(uid):
        return p.by_id[uid]
    standards = {tuple(json.loads(k)):slug(uid) for k,uid in audit["standards"].items()}
    sku_pages = {k:slug(v) for k,v in audit["skus"].items()}
    defs = {r["编码"]:r for r in rows[GROUPS]}
    require(defs.keys()==audit["codes"].keys(), "通用关注点清单不符")
    live = pages(brain,p,set(standards.values()) | {slug(u) for u in audit["codes"].values()})
    for c,r in defs.items():
        require(live[slug(audit["codes"][c])]["data"]["detail"]==r,"关注点定义回读不符")
    expected, stats = Counter(), defaultdict(Counter)
    def add(left,right,relation,**evidence):
        expected[left,right,relation,canonical(evidence)] += 1
    by_key = defaultdict(dict)
    for r in rows[MEMBERS]:
        k,code = identity(r),r["编码"]
        by_key[k][code] = r
        if code:
            dest = slug(audit["codes"][code])
            add(standards[k],dest,MEMBER,key=k,code=code,detail=r)
            add(sku_pages[k[0]],dest,HAS,key=k,code=code)
            stats[k[0]]["memberships"] += 1
    require(by_key.keys()==standards.keys() and sku_pages.keys()=={r["SKU"] for r in rows[COVER]}, "SKU 或标准清单不符")
    gaps = defaultdict(dict)
    for r in rows[GAPS]:
        gaps[identity(r)][r["编码"]] = r
    empty = {identity(r):r for r in rows[EMPTY]}
    for k,choices in by_key.items():
        sku = k[0]
        dest = standards[k]
        node = live[dest]["data"]
        require(tuple(node["key"])==k and all(node["native"]=={f:r[f] for f in NATIVE} for r in choices.values())
                and node["gaps"]==gaps[k] and node["no_direct"]==empty.get(k)
                and node["unassigned"]==choices.get(""),"选择标准、未归属或缺口与逐款明细不符")
        add(sku_pages[sku],dest,OWN,key=k)
        for field,role,index in (("本款任务",LOCAL_TASK,"local_task"),("本款场景",LOCAL_SCENE,"local_scene")):
            for local in json.loads(node["native"][field]):
                add(dest,slug(audit[index][sku][local]),role,key=k,local=local)
        stats[sku]["standards" if k[1] else "standalone"] += 1
        stats[sku]["without_direct"] += int(k in empty)
        stats[sku]["unassigned"] += int("" in choices)
    for r in rows[POINTS]:
        k,code,sid,kind = identity(r),r["编码"],r["卖点编号"],r["作用"]
        ev = dict(key=k,code=code,point=sid)
        dest = standards[k]
        add(slug(audit["points"][k[0]][sid]),dest,kind,detail=r,**ev)
        if kind==CONDITION:
            tid = r["前提目标"].split(" ",1)[0]
            add(dest,slug(audit["local_task"][k[0]][tid]),CONDITION_TASK,local=tid,**ev)
        stats[k[0]][kind] += 1
        for path in json.loads(r["同题已核路径"]):
            add(dest,slug(audit[DIMS[path["kind"]]][path["code"]]),path["kind"],path=path,**ev)
            stats[k[0]][path["kind"]] += 1
        stats[k[0]]["pending_paths"] += len(json.loads(r["待核上游路径"]))
    directions = {}
    for direction,pos in (("in",1),("out",0)):
        actual = Counter()
        hits = adjacent(brain,p,{pair[pos] for pair in p.links},direction)
        directions[direction] = sum(map(len,hits.values()))
        for anchor,edges in hits.items():
            for other,edge in edges.items():
                left,right = (anchor,other) if pos==0 else (other,anchor)
                for event in edge["evidence"]:
                    if "key" in event:
                        data = {f:v for f,v in event.items() if f!="relation"}
                        actual[left,right,event["relation"],canonical(data)] += 1
        require(actual==expected and directions[direction]==len(p.links), "逐款明细的关系、证据或端点回读不符 "+direction)
    totals = sum(stats.values(),Counter())
    return dict(directions=directions,detail=dict(differences=0,skus=len(sku_pages),groups=len(defs),**totals),
                per_sku={s:dict(stats[s],differences=0) for s in sorted(sku_pages)})


def query(brain,p,audit,*,sku=None,code=None,task=None,audience=None,scene=None,point=None,role=None,
          question=None,criterion=None,sequence=None):
    dimensions = [(key,value) for key,value in (("task",task),("scene",scene),("audience",audience),("points",point)) if value]
    require(len(dimensions)<=1 and (sku or code or dimensions) and (not point or sku)
            and (not role or point and role in (DIRECT,UNUSED,CONDITION))
            and (not (question or criterion or sequence is not None) or sku), "查询范围或卖点角色无效")
    require((not sku or sku in audit["skus"]) and (not code or code in audit["codes"]), "未知 SKU 或通用关注点")
    candidates = None
    matched = defaultdict(list)
    anchors = []
    if sku:
        anchors.append((audit["skus"][sku],"out",{OWN},False))
    if code:
        anchors.append((audit["codes"][code],"in",{MEMBER},False))
    if dimensions:
        key,value = dimensions[0]
        if key=="points":
            uid = audit["points"].get(sku,{}).get(value)
            anchors.append((uid,"out",{role} if role else {DIRECT,CONDITION,UNUSED},True))
        else:
            kinds = {k for k,v in DIMS.items() if v==key}
            anchors.append((audit[key].get(value),"in",kinds,True))
    for uid,direction,kinds,is_filter in anchors:
        if not uid:
            return []
        anchor = p.by_id[uid]
        found = set()
        for other,edge in adjacent(brain,p,[anchor],direction)[anchor].items():
            for ev in edge["evidence"]:
                if ev["relation"] in kinds and (not is_filter or not code or ev["code"]==code):
                    found.add(other)
                    if is_filter:
                        matched[other].append(ev)
        candidates = found if candidates is None else candidates & found
    docs = pages(brain,p,candidates)
    selected = {}
    for slug,doc in docs.items():
        k = doc["data"]["key"]
        if ((question is None or k[1]==question) and (criterion is None or k[2]==criterion)
                and (sequence is None or k[3]==sequence)):
            selected[slug] = doc["data"]
    incoming = adjacent(brain,p,selected,"in")
    outgoing = adjacent(brain,p,selected,"out")
    result = []
    for slug,data in sorted(selected.items(),key=lambda kv:kv[1]["key"]):
        allowed = {code} if code else {v["code"] for v in matched[slug]} if dimensions else None
        links = []
        for endpoint,edge in [*incoming[slug].items(),*outgoing[slug].items()]:
            for ev in edge["evidence"]:
                if "code" not in ev or allowed is None or ev["code"] in allowed:
                    links.append(dict(ev,page=endpoint))
        scoped = dict(data,gaps={c:g for c,g in data["gaps"].items() if allowed is None or c in allowed})
        result.append(dict(standard=scoped,page=slug,matches=matched[slug],links=links))
    return result
