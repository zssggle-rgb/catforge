"""Project reviewed category scenes onto the evidence in existing SKU profiles."""

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/audience_groups"))
from audiences import canonical, csv_bytes, evidence, freeze, grouped, hash_of, read, require, roster
from scene_report import render


def approved(directory, fingerprint, scope):
    raw = (directory / "核对.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == fingerprint, "获批客群清单摘要不符")
    manifest = json.loads(raw)
    require(all(manifest[k] == v for k,v in scope.items()), "客群与场景的来源批次不符")
    def table(name):
        path = directory / (name+".csv")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == manifest["files"][path.name], "客群文件摘要不符")
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    members, exact = defaultdict(dict), defaultdict(set)
    names = {r["编码"]:r["通用客群"] for r in table("通用客群候选")}
    for r in table("逐款客群归属"):
        members[r["SKU"],r["解析客群编号"]][r["客群编码"]] = r["厂家客群原文"]
    for r in table("直接支撑卖点"):
        sku, aid, code = r["SKU"],r["解析客群编号"],r["客群编码"]
        require(code in members[sku,aid] and code in names, "获批客群卖点缺少本款定位")
        exact[sku,aid,r["问题编号"],r["关注点编号"],r["卖点编号"]].add(code)
    return names, members, exact


def extract(d, members, exact):
    sku, items = d["sku"], grouped(d["items"], "id")
    slots = d["source_slots"]
    edges = {(e["from"],e["relation"],e["to"]) for e in d["relations"]}
    scenes = {}
    for uid,u in items.items():
        if u["dimension"] == "场景":
            scenes[uid] = dict(name=u["name"], meaning=u["statement"], interpretation=u["interpretation"],
                               evidence=evidence(u, slots), paths={})
    for qid,q in grouped(d["购买决策因素画像"]["购买问题"], "编号").items():
        for uid in q["使用场景"]:
            scene = scenes[uid]
            for c in q["选择标准"]:
                cid = c["关注点"]
                if (uid,"对应关注点",cid) not in edges:
                    continue
                for sid in c["直接回应"]:
                    require((cid,"由卖点回应",sid) in edges and items[cid]["dimension"] == "关注点"
                            and items[sid]["dimension"] == "卖点", "购买标准缺少直接卖点边 "+sku+"/"+uid)
                    key = "/".join([qid,cid,sid])
                    require(key not in scene["paths"], "本款场景的支撑路径重复")
                    audience = {aid:dict(name=items[aid]["name"], members=members.get((sku,aid),{}),
                                direct=sorted(exact.get((sku,aid,qid,cid,sid),set()))) for aid in q["目标客群"]}
                    scene["paths"][key] = dict(question=q["购买问题"], criterion=items[cid]["name"],
                        standard=c["选择标准"], point=items[sid]["name"], scope=c["支持范围"],
                        evidence=evidence(items[sid],slots), preconditions=c.get("比较前提",[]), audiences=audience)
    return dict(brand=d["brand"], model=d["model"], scenes=scenes)


def quoted(entries):
    return " ｜ ".join(f'{x["ref"]}〔{x["evidence_id"]}〕{x["quote"]}' for x in entries)


def project(records, definitions, decisions, names):
    assignments, paths, cover = [], [], []
    require(set(decisions) == set(records), "SKU 工作单不完整")
    for sku,product in records.items():
        scenes, chosen = product["scenes"], decisions[sku]
        require(set(chosen) == set(scenes), "场景处置不完整 "+sku)
        base = dict(SKU=sku, 品牌=product["brand"], 型号=product["model"])
        product_groups = set()
        for uid, scene in scenes.items():
            choice = chosen[uid]
            require(isinstance(choice,dict) and isinstance(choice.get("groups"),dict), "本款场景未审阅")
            groups, reason = choice["groups"], choice.get("reason","")
            require(set(groups) <= definitions.keys() and (groups or reason.strip()), "未归类原因或编码缺失")
            evidence_row = dict(base, 本款场景编号=uid, 本款场景=scene["name"], 含义=scene["meaning"],
                                来源性质=scene["interpretation"], 厂家场景引文=quoted(scene["evidence"]))
            if not groups:
                assignments.append(dict(evidence_row,编码="",通用场景="",对应客群="",本题解析客群="",直接支撑卖点="",处置说明=reason))
            for code, review in groups.items():
                selected = review["paths"]
                require(len(set(selected))==len(selected) and set(selected)<=scene["paths"].keys()
                        and (selected or review.get("reason","").strip()), "路径不属于本款场景或缺原因 "+sku+"/"+uid)
                context = review.get("context",{})
                retained = review.get("audience_filter",{})
                require(set(context)<=set(selected) and set(retained)<=set(selected), "客群语境不属于已选路径")
                group = definitions[code]["name"]
                product_groups.add(code)
                group_audiences, points, local_audiences = set(), {}, set()
                for key in selected:
                    qid,cid,sid = key.split("/")
                    v = scene["paths"][key]
                    direct = {c for a in v["audiences"].values() for c in a["direct"]}
                    if key in retained:
                        filter_entry=retained[key]
                        require(set(filter_entry["codes"])<=direct and filter_entry["reason"].strip(), "场景客群筛选越界或缺少理由")
                        direct=set(filter_entry["codes"])
                    local_audiences.update(aid+" "+a["name"] for aid,a in v["audiences"].items())
                    records_context = []
                    for entry in context.get(key,[]):
                        aid, audience, quote = entry["aid"],entry["code"],entry["quote"]
                        options = v["audiences"][aid]["members"]
                        require(audience in options and quote.strip() and entry["reason"].strip() and
                                (quote in v["question"] or quote in options[audience] or
                                 any(quote in x["quote"] for x in scene["evidence"])), "语境客群缺少本题定位或引文")
                        records_context.append(entry)
                    contextual = {entry["code"] for entry in records_context}
                    group_audiences.update(direct|contextual)
                    points[sid]=v["point"]
                    paths.append(dict(base,本款场景编号=uid,本款场景=scene["name"],编码=code,通用场景=group,
                        问题编号=qid,购买问题=v["question"],关注点编号=cid,关注点=v["criterion"],选择标准=v["standard"],
                        卖点编号=sid,解析卖点=v["point"],厂家卖点引文=quoted(v["evidence"]),支持范围=v["scope"],
                        比较前提编号=" ".join(v["preconditions"]),直接客群编码=" ".join(sorted(direct)),
                        语境客群编码=" ".join(sorted(contextual)),对应客群=" ｜ ".join(names[k] for k in sorted(direct|contextual)),
                        解析客群依据=canonical(v["audiences"]),客群筛选说明=retained.get(key,{}).get("reason",""),
                        语境补充依据=canonical(records_context)))
                assignments.append(dict(evidence_row,编码=code,通用场景=group,
                    对应客群=" ｜ ".join(names[k] for k in sorted(group_audiences)),
                    本题解析客群=" ｜ ".join(sorted(local_audiences)),
                    直接支撑卖点=" ｜ ".join(k+" "+n for k,n in points.items()),处置说明=review.get("reason","")))
        cover.append(dict(base,解析场景数=len(scenes),已归类场景数=sum(bool(d["groups"]) for d in chosen.values()),
                          通用场景=" ｜ ".join(definitions[g]["name"] for g in sorted(product_groups))))
    return assignments, paths, cover


def execute(action, config, bindings):
    profile, local = read(config), read(bindings)
    def path(key):
        return bindings.parent / Path(local[key]).expanduser()
    sources, scope = roster(path("profiles"), profile)
    names,members,exact = approved(path("audiences"),local["approved_audiences_sha256"],scope)
    records = {sku:extract(d,members,exact) for sku,d in sources.items()}
    stamp = dict(scope,approved_audiences_sha256=local["approved_audiences_sha256"])
    if action == "prepare":
        work = {s:{u:None for u in row["scenes"]} for s,row in records.items()}
        directory = path("output")/"inputs"/hash_of(stamp)
        freeze(directory, {"全批场景.json":canonical(dict(stamp,records=records)).encode(),
            "工作单模板.json":canonical(dict(stamp,catalogue_sha256=None,decisions=work,examples={})).encode()})
        return dict(stamp,directory=str(directory),scenes=sum(len(v) for v in work.values()))
    require(action=="review","未知操作")
    catalogue=read(config.parent/profile["common_scenes"])
    groups=grouped(catalogue["groups"],"code")
    require(0<len(groups)<=20 and all(catalogue[k]==scope[k] for k in ("category_code","project_id"))
            and len({g["name"] for g in groups.values()})==len(groups)
            and all(all(g[k].strip() for k in ("code","name","definition","boundary")) for g in groups.values()),
            "场景分类定义无效")
    work=read(path("decisions"))
    require(all(work[k]==v for k,v in stamp.items()) and work["catalogue_sha256"]==hash_of(catalogue),"工作单已过期")
    a,p,c=project(records,groups,work["decisions"],names)
    edition=local["edition"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*",edition), "版本名无效")
    files,counts=render(groups,names,a,p,c,work.get("examples",{}))
    manifest=dict(stamp,**counts,version=edition,review_status="candidate",catalogue_sha256=hash_of(catalogue),
        decisions_sha256=hash_of(work),skill_sha256=hashlib.sha256((ROOT/"skills/catforge-common-scenes/SKILL.md").read_bytes()).hexdigest(),
        files={k:hashlib.sha256(v).hexdigest() for k,v in files.items()})
    files["核对.json"]=canonical(manifest).encode()
    freeze(path("output")/edition,files)
    return manifest


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("prepare","review"))
    for k in ("config","bindings"):
        cli.add_argument("--"+k,type=Path,required=True)
    try:
        print(canonical(execute(**vars(cli.parse_args()))))
    except (KeyError,OSError,TypeError,ValueError) as exc:
        cli.exit(1,str(exc)+"\n")
