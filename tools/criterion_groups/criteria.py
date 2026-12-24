"""Prepare and render reviewed common purchase criteria. Produces files for human review."""

import argparse
import hashlib
import re
from collections import defaultdict
from pathlib import Path
from typing import TypedDict

from criterion_evidence import ROOT, canonical, grouped, hash_of, inputs, read, require
from audiences import csv_bytes, freeze

FIELDS = {
    "候选表":"编码 通用关注点 定义 原关注点数 选择标准数 SKU数 有直接回应SKU数 对应任务 对应客群 对应场景 代表SKU 代表品牌 代表型号 代表选择标准 代表直接卖点 易混反例",
    "逐款归属":"SKU 品牌 型号 购买问题编号 关注点编号 题内序号 本款关注点 含义 来源性质 厂家引文 购买问题 选择标准 支持范围 编码 通用关注点 证据可信度 直接回应 本次采用卖点 原比较前提 本款任务 本款客群 本款场景 对应任务 对应客群 对应场景 审阅说明",
    "逐项卖点依据":"SKU 购买问题编号 关注点编号 题内序号 编码 作用 卖点编号 解析卖点 厂家引文 本款已关联参数 前提目标 同题已核路径 待核上游路径",
    "缺口与待核":"SKU 型号 购买问题编号 关注点编号 题内序号 本款关注点 选择标准 编码 类型 原因",
    "原标准无直接回应":"SKU 品牌 型号 购买问题编号 关注点编号 题内序号 本款关注点 选择标准 支持范围 原比较前提",
    "逐款覆盖":"SKU 品牌 型号 原关注点数 选择标准数 已归属标准数 未归属标准数 独立原关注点数 未归属独立原关注点数 通用关注点"
}


class Decision(TypedDict):
    groups: dict[str,list[str]]
    reason: str


def project(products, groups, work):
    files = {k:[] for k in FIELDS}
    decisions = work["decisions"]
    require(decisions.keys()==products.keys(), "工作单 SKU 清单不全")
    stats = {c:dict(raw=set(),instances=set(),skus=set(),direct=set(),samples=[],paths=defaultdict(set)) for c in groups}
    for sku, product in products.items():
        records, selected = product["records"],decisions[sku]
        require(records.keys()==selected.keys(), "选择标准处置不完整 "+sku)
        covered, codes = set(), set()
        for key,r in records.items():
            choice: Decision = selected[key]
            require(isinstance(choice,dict) and isinstance(choice.get("groups"),dict), "尚未审阅 "+sku+"/"+key)
            assigned,reason = choice["groups"],choice.get("reason","").strip()
            reasons = choice.get("reasons",{})
            exclusions = choice.get("exclude_paths",{})
            require(assigned.keys() <= groups.keys() and reasons.keys() <= assigned.keys()
                    and exclusions.keys() <= assigned.keys() and (assigned or reason), "无有效归属或处置理由")
            ident = dict(SKU=sku,购买问题编号=r["qid"],关注点编号=r["cid"],题内序号=r["sequence"])
            base = dict(ident,品牌=product["brand"],型号=product["model"],本款关注点=r["name"],含义=r["meaning"],
                        来源性质=r["origin"],厂家引文=r["quote"],购买问题=r["question"],选择标准=r["standard"],支持范围=r["scope"],
                        直接回应=canonical({s:p["name"] for s,p in r["direct"].items()}),
                        原比较前提=canonical([dict(卖点=x["sid"],目标=x["tid"],名称=x["name"]) for x in r["conditions"]]),
                        本款任务=canonical(r["local_tasks"]),本款客群=canonical(r["local_audiences"]),本款场景=canonical(r["local_scenes"]))
            if assigned:
                covered.add(key)
            if r["qid"] and not r["direct"]:
                files["原标准无直接回应"].append({f:base[f] for f in FIELDS["原标准无直接回应"].split()})
            for code,points in (assigned or {"":[]}).items():
                explanation = reasons.get(code,reason).strip()
                require(isinstance(points,list) and len(points)==len(set(points)) and set(points)<=r["direct"].keys(),
                        "采用了同题直接回应以外的卖点")
                require((len(assigned)==1 and points and set(points)==r["direct"].keys()) or explanation, "复合、空支撑或裁减须有理由")
                omitted = {(v["sid"],canonical(v["path"])):v["reason"] for v in exclusions.get(code,[])}
                available = {(sid,canonical(path)) for sid in points for path in r["direct"][sid]["paths"]}
                require(omitted.keys() <= available and all(v.strip() for v in omitted.values()), "待核路径超出本次归属或缺理由")
                scope = defaultdict(set)
                for sid,p in r["direct"].items():
                    accepted = sid in points
                    pathways = [v for v in p["paths"] if (sid,canonical(v)) not in omitted] if accepted else []
                    pending = [dict(path=v,reason=omitted[sid,canonical(v)]) for v in p["paths"] if (sid,canonical(v)) in omitted]
                    for path in pathways:
                        kind = "客群" if path["kind"] in ("直接客群","语境客群") else path["kind"]
                        scope[kind].add(path["name"])
                    files["逐项卖点依据"].append(dict(ident,编码=code,作用="直接回应" if accepted else "原直接边未采用",卖点编号=sid,
                        解析卖点=p["name"],厂家引文=p["quote"],本款已关联参数=canonical(p["parameters"]),前提目标="",同题已核路径=canonical(pathways),待核上游路径=canonical(pending)))
                for v in r["conditions"]:
                    files["逐项卖点依据"].append(dict(ident,编码=code,作用="比较前提",卖点编号=v["sid"],解析卖点=v["name"],
                        厂家引文=v["quote"],本款已关联参数=canonical(v["parameters"]),前提目标=v["tid"]+" "+v["target"],同题已核路径="[]",待核上游路径="[]"))
                support = "本款直接依据" if points else "缺直接依据" if code else "未归属"
                detail = dict(base,编码=code,通用关注点=groups[code]["name"] if code else "",证据可信度=support,本次采用卖点=canonical(points),
                              审阅说明=explanation,**{"对应"+k:" ｜ ".join(sorted(scope[k])) for k in ("任务","客群","场景")})
                files["逐款归属"].append(detail)
                issues = []
                if not code:
                    issues.append("未归通用项")
                if not r["direct"]:
                    issues.append("原标准无直接回应")
                elif code and not points:
                    issues.append("原卖点未直接回答本项")
                if issues:
                    files["缺口与待核"].append(dict(ident,型号=product["model"],本款关注点=r["name"],选择标准=r["standard"],
                                                 编码=code,类型=" ｜ ".join(issues),原因=explanation))
                if code:
                    st = stats[code]
                    st["raw"].add((sku,r["cid"]))
                    st["instances"].add((sku,key))
                    st["skus"].add(sku)
                    codes.add(code)
                    if points:
                        st["direct"].add(sku)
                        st["samples"].append((sku,key,detail,[(s,r["direct"][s]["name"]) for s in points]))
                    for kind, names in scope.items():
                        for n in names:
                            st["paths"][kind,n].add(sku)
        standards = {k for k,r in records.items() if r["qid"]}
        standalone = records.keys() - standards
        files["逐款覆盖"].append(dict(SKU=sku,品牌=product["brand"],型号=product["model"],原关注点数=len({r["cid"] for r in records.values()}),
            选择标准数=len(standards),已归属标准数=len(covered & standards),未归属标准数=len(standards - covered),
            独立原关注点数=len(standalone),未归属独立原关注点数=len(standalone-covered),
            通用关注点=" ｜ ".join(groups[c]["name"] for c in sorted(codes))))
    for code,g in groups.items():
        st = stats[code]
        require(st["skus"], "空类别 "+code)
        sample = work.get("examples",{}).get(code)
        if sample:
            match = [v for v in st["samples"] if [v[0],v[1]]==sample]
            require(match, "代表例没有本组直接证据")
        else:
            match = st["samples"][:1]
        sku,_,row,points = match[0] if match else ("","",{},[])
        def ranked(kind):
            values = sorted(((n,len(s)) for (k,n),s in st["paths"].items() if k==kind),key=lambda v:(-v[1],v[0]))
            return " ｜ ".join(n+"（"+str(count)+"款）" for n,count in values)
        files["候选表"].append(dict(编码=code,通用关注点=g["name"],定义=g["definition"],易混反例=g["boundary"],原关注点数=len(st["raw"]),
            选择标准数=sum(bool(products[s]["records"][k]["qid"]) for s,k in st["instances"]),SKU数=len(st["skus"]),有直接回应SKU数=len(st["direct"]),
            对应任务=ranked("任务"),对应客群=ranked("客群"),对应场景=ranked("场景"),代表SKU=sku,代表品牌=row.get("品牌",""),代表型号=row.get("型号",""),
            代表选择标准=row.get("选择标准",""),代表直接卖点=" ｜ ".join(s+" "+n for s,n in points)))
    files["候选表"].sort(key=lambda r:(-r["SKU数"],-r["选择标准数"],r["编码"]))
    return files


def execute(action, config, bindings):
    products,stamp,profile,local = inputs(config,bindings)
    dest = bindings.parent / Path(local["output"]).expanduser()
    if action=="prepare":
        folder=dest/"inputs"/hash_of(stamp)
        decisions = {s:dict.fromkeys(p["records"]) for s,p in products.items()}
        freeze(folder,{"逐款标准依据.json":canonical(dict(stamp,products=products)).encode(),
                       "工作单模板.json":canonical(dict(stamp,decisions=decisions,catalogue_sha256=None,examples={})).encode()})
        return dict(directory=str(folder),skus=len(products),records=sum(map(len,decisions.values())),**stamp)
    require(action=="review","未知操作")
    catalogue=read(config.parent/profile["common_criteria"])
    groups=grouped(catalogue["groups"],"code")
    require(all(catalogue[k]==stamp[k] for k in ("category_code","project_id")) and 0<len(groups)<=20 and
            len({x["name"] for x in groups.values()})==len(groups) and all(all(g[f].strip() for f in
                ("code","name","definition","boundary")) for g in groups.values()), "通用关注点定义无效")
    work=read(bindings.parent / Path(local["decisions"]).expanduser())
    require(all(work[k]==v for k,v in stamp.items()) and work["catalogue_sha256"]==hash_of(catalogue)
            and set(work.get("examples",{}))<=groups.keys(), "工作单来源或定义不符")
    files=project(products,groups,work)
    blobs={k+".csv":csv_bytes(v,FIELDS[k].split()) for k,v in files.items()}
    edition=local["edition"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*",edition),"版次无效")
    allrows=[r for p in products.values() for r in p["records"].values()]
    result=dict(stamp,version=edition,review_status="candidate",groups=len(groups),skus=len(products),
                raw_criteria=sum(x["原关注点数"] for x in files["逐款覆盖"]),standards=sum(bool(r["qid"]) for r in allrows),
                standalone=sum(not r["qid"] for r in allrows),without_direct=len(files["原标准无直接回应"]),
                unassigned=sum(r["未归属标准数"] for r in files["逐款覆盖"]),catalogue_sha256=hash_of(catalogue),decisions_sha256=hash_of(work),
                skill_sha256=hashlib.sha256((ROOT/"skills/catforge-common-criteria/SKILL.md").read_bytes()).hexdigest(),
                files={k:hashlib.sha256(v).hexdigest() for k,v in blobs.items()})
    freeze(dest/edition,{**blobs,"核对.json":canonical(result).encode()})
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("prepare","review"))
    for key in ("config","bindings"):
        cli.add_argument("--"+key,type=Path,required=True)
    try:
        print(canonical(execute(**vars(cli.parse_args()))))
    except (KeyError,ValueError,TypeError,OSError) as exc:
        cli.exit(1,str(exc)+"\n")
