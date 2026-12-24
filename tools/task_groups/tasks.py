"""Prepare and render a category's reviewed user-task candidates. No brain writes."""

import argparse
import hashlib
import re
from collections import defaultdict
from pathlib import Path
from typing import TypedDict

from task_evidence import ROOT, approved, extract, grouped, load_scenes, require
from audiences import canonical, csv_bytes, freeze, hash_of, read, roster


class Choice(TypedDict):
    points: list[str]
    reason: str


FIELDS = {
    "通用任务候选": "编码 通用任务 定义 任务数 SKU数 对应客群 对应场景 代表品牌 代表型号 代表SKU 代表本款任务 直接支撑的解析卖点 易混反例",
    "逐款任务归属": "SKU 品牌 型号 任务编号 本款任务 任务含义 来源性质 厂家任务引文 编码 通用任务 原场景 对应场景 对应客群 原直接卖点 本归属直接卖点 本任务比较前提 归属说明",
    "逐款SKU覆盖": "SKU 品牌 型号 本款任务数 已归属任务数 未归属任务数 通用任务",
    "逐条关系依据": "SKU 品牌 型号 任务编号 编码 关系 对象编号 对象 引文或依据 问题编号 关注点编号 卖点编号 解析场景编号 场景编码 解析客群编号",
    "缺直接卖点任务": "SKU 品牌 型号 任务编号 本款任务 归属 厂家任务引文 本题选择标准与比较前提 核对说明",
}


def project(records, groups, work):
    decisions = work["decisions"]
    require(records.keys() == decisions.keys(), "逐款名单不完整")
    files = {name:[] for name in FIELDS}
    stats = {k:dict(tasks=[], skus=set(), audiences=defaultdict(set), scenes=defaultdict(set), samples=[]) for k in groups}
    for sku, product in records.items():
        base = dict(SKU=sku, 品牌=product["brand"], 型号=product["model"])
        tasks, selection = product["tasks"], decisions[sku]
        require(tasks.keys() == selection.keys(), "任务处置不完整 "+sku)
        assigned, sku_codes = set(), set()
        for tid,t in tasks.items():
            entry = selection[tid]
            require(isinstance(entry,dict), "待审任务 "+sku+"/"+tid)
            choices: dict[str,Choice] = entry["groups"]
            reason = entry.get("reason","")
            require(isinstance(choices,dict) and choices.keys() <= groups.keys() and (choices or reason.strip()), "缺少归属或处置理由")
            raw_ids = t["direct"]
            def points(ids):
                return " ｜ ".join(s+" "+raw_ids[s]["name"] for s in ids)
            row = dict(base, 任务编号=tid, 本款任务=t["name"], 任务含义=t["meaning"], 来源性质=t["origin"], 厂家任务引文=t["quote"],
                       原场景=" ｜ ".join(u+" "+n for u,n in t["native"].items()), 原直接卖点=points(raw_ids),
                       本任务比较前提=canonical(t["conditions"]))
            if not choices:
                files["逐款任务归属"].append(dict(row,编码="",通用任务="",对应场景="",对应客群="",本归属直接卖点="",归属说明=reason))
            selected = set()
            for code,choice in choices.items():
                ids = choice["points"]
                rationale = choice.get("reason","")
                require(len(ids)==len(set(ids)) and set(ids)<=raw_ids.keys(), "归属引用了其他任务或间接卖点")
                require(len(choices)<=1 or ids, "复合任务的每项归属都需要独立支撑卖点")
                require((len(choices)==1 and set(ids)==raw_ids.keys()) or rationale.strip(), "复合归属或裁减依据缺少理由")
                selected.update(ids)
                assigned.add(tid)
                sku_codes.add(code)
                stat = stats[code]
                stat["tasks"].append((sku,tid))
                stat["skus"].add(sku)
                people, contexts = set(),set()
                def link(kind, key, name, basis, q="", c="", s="", u="", sc="", aids=()):
                    files["逐条关系依据"].append(dict(base,任务编号=tid,编码=code,关系=kind,对象编号=key,对象=name,引文或依据=basis,
                                              问题编号=q,关注点编号=c,卖点编号=s,解析场景编号=u,场景编码=sc,解析客群编号=" ".join(sorted(set(aids)))))
                for sid in ids:
                    v=raw_ids[sid]
                    link("任务直接卖点",sid,v["name"],v["quote"],s=sid)
                # A precise reviewed scene path supports its matching task/standard/point only.
                for p in t["paths"]:
                    q, c = p["qid"],p["cid"]
                    for sid,resp in p["responses"].items():
                        if sid not in ids:
                            continue
                        basis = p["question"]+" ｜ "+p["standard"]+" ｜ "+p["scope"]
                        for audience,name in resp["audiences"].items():
                            people.add(name)
                            link("同题直接客群",audience,name,basis,q,c,sid,aids=resp["audience_ids"][audience])
                        for scene in resp["scenes"]:
                            name,u,sc = scene["name"],scene["uid"],scene["code"]
                            contexts.add(name)
                            link("同题场景",sc,name,basis,q,c,sid,u,sc)
                            for a,n in scene["audiences"].items():
                                people.add(n)
                                supporting = [v for v in scene["context_basis"] if v["code"] == a]
                                require(supporting,"已核语境客群缺少原文依据")
                                link("已核语境客群",a,n,canonical(supporting),q,c,sid,u,sc,[v["aid"] for v in supporting])
                for x in choice.get("scenes",[]):
                    u,sc = x["uid"], x["code"]
                    require(sc in t["eligible"][u] and x["reason"].strip() and x["quote"].strip()
                            and x["quote"] in (t["native"][u]+" "+t["meaning"]+" "+t["quote"]), "另引场景缺本款依据")
                    name = t["eligible"][u][sc]
                    contexts.add(name)
                    link("本款场景明示",sc,name,x["quote"]+" ｜ "+x["reason"],u=u,sc=sc)
                for x in choice.get("audiences",[]):
                    qid,aid,a = x["qid"],x["aid"],x["code"]
                    q = t["questions"][qid]
                    member = q["audiences"][aid][a]
                    require(x["quote"].strip() and x["quote"] in q["question"] and x["reason"].strip(),
                            "本题客群缺少购买问题原句或适用理由")
                    people.add(member["name"])
                    link("本题需求对应客群",a,member["name"],canonical(dict(question_quote=x["quote"],
                        positioning=member["position"],reason=x["reason"])),q=qid,aids=[aid])
                for n in people:
                    stat["audiences"][n].add(sku)
                for n in contexts:
                    stat["scenes"][n].add(sku)
                record = dict(row, 编码=code, 通用任务=groups[code]["name"], 对应客群=" ｜ ".join(sorted(people)),
                              对应场景=" ｜ ".join(sorted(contexts)), 本归属直接卖点=points(ids), 归属说明=rationale or reason)
                files["逐款任务归属"].append(record)
                for sid in ids:
                    stat["samples"].append((sku,tid,sid,record,raw_ids[sid]["name"]))
            if raw_ids and (choices and selected != raw_ids.keys()):
                require(reason.strip() or all(x.get("reason","").strip() for x in choices.values()), "缺少未采用原边的说明")
            if not raw_ids:
                require(entry.get("gap","").strip(), "缺直接卖点需逐项解释 "+sku+"/"+tid)
                files["缺直接卖点任务"].append(dict(base,任务编号=tid,本款任务=t["name"],归属=" ｜ ".join(groups[k]["name"] for k in choices),
                    厂家任务引文=t["quote"],本题选择标准与比较前提=canonical(dict(购买问题=t["questions"],本任务比较前提=t["conditions"])),
                    核对说明=entry["gap"]))
        files["逐款SKU覆盖"].append(dict(base,本款任务数=len(tasks),已归属任务数=len(assigned),未归属任务数=len(tasks)-len(assigned),
                                  通用任务=" ｜ ".join(groups[c]["name"] for c in sorted(sku_codes))))
    for code,st in stats.items():
        g = groups[code]
        require(st["tasks"],"空任务分类 "+code)
        def ranked(key):
            return " ｜ ".join(n+"（"+str(len(s))+"款）" for n,s in sorted(st[key].items(),key=lambda x:(-len(x[1]),x[0])))
        key = work.get("examples",{}).get(code)
        sample = next((v for v in st["samples"] if list(v[:3])==key),None) if key else next(iter(st["samples"]),None)
        require(not key or sample, "代表型号和卖点不属于本组 "+code)
        sku,tid,_ = sample[:3] if sample else (*st["tasks"][0],None)
        prod = records[sku]
        files["通用任务候选"].append(dict(编码=code,通用任务=g["name"],定义=g["definition"],任务数=len(st["tasks"]),SKU数=len(st["skus"]),
            对应客群=ranked("audiences"),对应场景=ranked("scenes"),代表SKU=sku,代表品牌=prod["brand"],代表型号=prod["model"],
            代表本款任务=tid+" "+prod["tasks"][tid]["name"],直接支撑的解析卖点=sample[2]+" "+sample[4] if sample else "",
            易混反例=g["boundary"]))
    files["通用任务候选"].sort(key=lambda r:(-r["SKU数"],-r["任务数"],r["编码"]))
    return files


def execute(action, config, bindings):
    profile, local = read(config),read(bindings)
    def path(key):
        return bindings.parent / Path(local[key]).expanduser()
    sources,scope=roster(path("profiles"),profile)
    ah,sh = local["approved_audiences_sha256"],local["approved_scenes_sha256"]
    audiences=approved(path("audiences"),ah,scope)
    scenes=load_scenes(path("scenes"),sh,scope,ah)
    records={s:extract(d,audiences,scenes) for s,d in sources.items()}
    stamp=dict(scope,approved_audiences_sha256=ah,approved_scenes_sha256=sh,task_input_version=3)
    if action=="prepare":
        directory=path("output")/"inputs"/hash_of(stamp)
        template={s:dict.fromkeys(r["tasks"]) for s,r in records.items()}
        freeze(directory, {"逐款任务依据.json":canonical(dict(stamp,records=records)).encode(),
              "工作单模板.json":canonical(dict(stamp,decisions=template,catalogue_sha256=None,examples={})).encode()})
        return dict(directory=str(directory),tasks=sum(map(len,template.values())),**stamp)
    require(action=="review","未知操作")
    catalogue=read(config.parent/profile["common_tasks"])
    groups=grouped(catalogue["groups"],"code")
    require(all(catalogue[k]==scope[k] for k in ("category_code","project_id")) and 0<len(groups)<=20 and
            len({g["name"] for g in groups.values()})==len(groups) and all(all(g[k].strip() for k in
            ("code","name","definition","boundary")) for g in groups.values()),"通用任务定义无效")
    work=read(path("decisions"))
    require(all(work[k]==v for k,v in stamp.items()) and work["catalogue_sha256"]==hash_of(catalogue)
            and set(work.get("examples",{}))<=groups.keys(),"工作单来源或定义已变更")
    rows=project(records,groups,work)
    blobs={k+".csv":csv_bytes(v,FIELDS[k].split()) for k,v in rows.items()}
    counts=dict(groups=len(groups),skus=len(records),tasks=sum(len(p["tasks"]) for p in records.values()),
                memberships=sum(r["任务数"] for r in rows["通用任务候选"]),unassigned=sum(not r["编码"] for r in rows["逐款任务归属"]),
                missing_direct=len(rows["缺直接卖点任务"]),sku_memberships=sum(r["SKU数"] for r in rows["通用任务候选"]))
    edition=local["edition"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*",edition),"版本名无效")
    m=dict(stamp,version=edition,review_status="candidate",catalogue_sha256=hash_of(catalogue),decisions_sha256=hash_of(work),
        skill_sha256=hashlib.sha256((ROOT/"skills/catforge-common-tasks/SKILL.md").read_bytes()).hexdigest(),
        **counts,files={k:hashlib.sha256(v).hexdigest() for k,v in blobs.items()})
    freeze(path("output")/edition,{**blobs,"核对.json":canonical(m).encode()})
    return m


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("prepare","review"))
    for k in ("config","bindings"):
        cli.add_argument("--"+k,type=Path,required=True)
    try:
        print(canonical(execute(**vars(cli.parse_args()))))
    except (KeyError,ValueError,OSError,TypeError) as exc:
        cli.exit(1,str(exc)+"\n")
