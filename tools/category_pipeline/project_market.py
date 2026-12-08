"""Run category market and scoring programs from the same reviewed SKU evidence."""

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from graph_stage import run as publish
from run import digest, fingerprint, write_state
from stages import CODE, run_json

sys.path.insert(0, str(CODE / "tools/sku_profiles"))
from model_api import deepseek


def read(path):
    return json.loads(path.read_bytes())


def table(path):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def markets(work, shape, model, profiles, edition):
    catalog = read(work / "criteria-catalogue.json")["groups"]
    attrs = read(work / "inventory.json")["products"]
    research = read(work / "research/市场研究.json")
    criterion_review = work / "criteria-reviews" / edition
    source = table(criterion_review / "逐款归属.csv")
    active = defaultdict(lambda:defaultdict(set))
    for row in source:
        sku, code = row["SKU"],row["编码"]
        if code and json.loads(row["本次采用卖点"]):
            spec = tuple(attrs[sku]["parameters"].get(k) for k in shape["spec_fields"])
            active[spec][code].add(sku)
    needs={g["code"]:dict(codes=[g["code"]],criterion=r"\S",point=r"\S") for g in catalog}
    compiled=[]
    defined=set()
    for n, market in enumerate(shape["base_markets"],1):
        specs = {tuple(s) for s in market["specs"]}
        defined |= specs
        members=defaultdict(set)
        for spec in specs:
            for code, matching in active[spec].items():
                members[code].update(matching)
        if not members:
            raise ValueError(f"Market {market['name']} has no criteria with direct SKU evidence")
        entries=[dict(g,skus=len(members[g["code"]])) for g in catalog if g["code"] in members]
        decision=work/f"market-{n}-decision.json"
        stamp=fingerprint([market,entries,model,[r["id"] for r in research["market_segments"]]])
        current=read(decision) if decision.is_file() else {}
        if current.get("signature")==stamp:
            proposed=current["fields"]
        else:
            message=("按当前冰箱基础市场的实际购买标准归纳价值战场，一群顾客为解决同一优先问题，"
                     "会在可比型号中选择。归纳 2 到 5 项，合并同一选购目的，避免只列参数。"
                     "每个输入编码必须归到一个最合理的主题，近义合并且不遗漏。主题名不要重复基础市场名。"
                     "输出 JSON {fields:[{name,outcome,needs:[编码]}]}。\n"
                     +json.dumps(dict(market=market,observed=entries,research=[r["result"] for r in research["market_segments"]][:12]),ensure_ascii=False))
            error=""
            for _ in range(4):
                result=deepseek(message+error,model)
                proposed=result["fields"]
                codes=[c for f in proposed for c in f["needs"]]
                if (1<=len(proposed)<=market["limit"] and Counter(codes)==Counter(members.keys())
                        and len({f["name"] for f in proposed})==len(proposed)
                        and all(f["name"].strip() and f["outcome"].strip() and f["needs"] for f in proposed)):
                    break
                error="\n上次不符合输入类别全集、数量或定义要求，重新返回。"
            else:
                raise ValueError(f"Market {market['name']} did not produce a valid battlefield grouping")
            write_state(decision,dict(signature=stamp,fields=proposed))
        compiled.append(dict(name=market["name"],specs=market["specs"],fields=[dict(f,code=f"M{n}-{i:02}")
                        for i,f in enumerate(proposed,1)]))
    actual={tuple(p["parameters"].get(k) for k in shape["spec_fields"]) for p in attrs.values()}
    if not actual <= defined:
        raise ValueError("Unconfigured Excel sample specifications: "+str(actual-defined))
    return {**shape,"base_markets":compiled,"needs":needs,"research_segments":[r["id"] for r in research["market_segments"]]}


def battle(work, profile, options):
    shared=options["graph"]
    edition=shared["edition"]
    market=work/"market-criteria.json"
    write_state(market,markets(work,options["market"],options["model"],profile,edition))
    scoped=work/"market-profile-config.json"
    write_state(scoped,{**read(profile),"market_battlefields":str(market)})
    review_root=work/"battle-reviews"
    criteria=work/"criteria-reviews"/edition
    binding=work/"battle-review-bind.json"
    write_state(binding,dict(profiles=str(work/read(profile)["output"]),facts=shared["facts"],criteria=str(criteria),
              approved_criteria_sha256=digest(criteria/"核对.json"),research=str(work/"research/市场研究.json"),
              edition=edition,output=str(review_root)))
    run_json("tools/value_battlefields/battlefields.py","--profile",scoped,"--bindings",binding)
    binding=work/"battle-publish-bind.json"
    review=review_root/edition
    deps={name+"_package":read(work/f"{key}-verify.json")["package"] for name,key in (
        ("industry","industry"),("parsed","parsed"),("audience","audiences"),("scene","scenes"),
        ("task","tasks"),("criterion","criteria"))}
    write_state(binding,dict(shared,profiles=str(work/read(profile)["output"]),research=str(work/"research/市场研究.json"),
                 review=str(review),approved_review_sha256=digest(review/"核对.json"),**deps))
    return publish(Path("tools/battlefield_graph/battlefield_graph.py"),scoped,binding,work/"battle-verify.json")


def competition(work, profile, options):
    shared=options["graph"]
    edition=shared["edition"]
    scope_path=work/"excel-scope.json"
    scope=read(scope_path)
    products=read(work/"inventory.json")["products"]
    brands=sorted({products[s]["brand"] for s in scope["anchors"]})
    criteria=work/"criteria-catalogue.json"
    cat=read(profile)
    market=work/"market-criteria.json"
    cfg=work/"competition-config.json"
    write_state(cfg,dict(options["competition"],category_code=cat["category_code"],project_id=cat["project_id"],
                           market_config=str(market),criteria_config=str(criteria),brand_groups=[brands]))
    review=work/"battle-reviews"/edition
    reviews=dict(battlefields=str(review),approved_battlefields_sha256=digest(review/"核对.json"),
                 **{key:str(work/f"{key}-reviews"/edition) for key in ("audiences","scenes","tasks","criteria")})
    result={}
    for pos,brand in enumerate(brands,1):
        key=f"brand-{pos}"
        folder=work/f"rank-{key}"
        bindings=work/f"rank-{key}-bind.json"
        write_state(bindings,dict(brand=brand,output=str(folder),excel_scope=str(scope_path),facts=shared["facts"],
                                 profiles=str(work/cat["output"]),reviews=reviews))
        proc=subprocess.run([sys.executable,"-m","tools.sku_competition.competition","--config",str(cfg),"--bindings",str(bindings)],cwd=CODE)
        if proc.returncode not in (0,2):
            raise RuntimeError(f"Competitor calculation stopped for {brand}, exit {proc.returncode}")
        summary=read(folder/"运行摘要.json")
        result[brand]={k:summary[k] for k in ("anchors","candidates","statuses","below_minimum")}
        if proc.returncode==2:
            result[brand].update(status="blocked_by_competitor_coverage",written=0)
            continue
        proof={name:digest(folder/name) for name in ("运行摘要.json","本品汇总.csv","逐款竞品全榜.csv")}
        publish_binding=work/f"competitor-{key}-bind.json"
        write_state(publish_binding,dict(shared,edition=edition+"-"+key,brand=brand,top_n=10,
                                         excel_scope=str(scope_path),review=str(folder),approved_review_sha256=fingerprint(proof)))
        receipt=publish(Path("tools/competitor_graph/competitor_graph.py"),profile,publish_binding,work/f"competitor-{key}-verify.json")
        result[brand].update(status=receipt["status"],written=receipt["directions"]["out"],receipt=receipt)
    if sum(r["anchors"] for r in result.values()) != len(scope["anchors"]):
        raise ValueError("Excel home SKU scope was not covered exactly")
    completion=dict(brands=result,status="blocked" if any(r["status"]!="verified" for r in result.values()) else "verified")
    write_state(work/"competitors-verify.json",completion)
    return completion


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",choices=("battle","competition"))
    for key in ("workspace","profile","options"):
        parser.add_argument(key,type=Path)
    args=parser.parse_args()
    selected=battle if args.step=="battle" else competition
    print(json.dumps(selected(args.workspace,args.profile,read(args.options)),ensure_ascii=False))
