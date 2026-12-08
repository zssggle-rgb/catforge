"""Run category market and scoring programs from the same reviewed SKU evidence."""

import argparse
import csv
import json
import subprocess
import sys
from collections import defaultdict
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


def group_market(market, entries, research, model):
    expected = {row["code"] for row in entries}
    prompt = ("按这一基础市场归纳消费者为了同一购买目的会一起比较的价值战场。"
              "输入 observed 中的 code 均能回查该市场中实际 SKU 的直接依据。"
              "主题由不同选择标准择一提供直接依据。相近标准可归同一主题，不合并无关需求。"
              "先覆盖核心 SKU 数较多的理由，再覆盖其他购买需求；保留能改变备选范围的需求。"
              "使用核心 SKU 数衡量本市场优先级。主题名省略基础市场名。"
              "输出 JSON {fields:[{name,outcome,needs:[原编码]}]}。每个编码只使用一次，主题数不得超过市场 limit。\n"
              + json.dumps(dict(market=market,observed=entries,research=research),ensure_ascii=False))
    for _ in range(4):
        answer = deepseek(prompt,model)
        fields, used, names = [], set(), set()
        for item in answer.get("fields",[]):
            name,outcome = item.get("name","").strip(),item.get("outcome","").strip()
            needs = [code for code in dict.fromkeys(item.get("needs",[])) if code in expected-used]
            if name and outcome and needs and name not in names:
                fields.append(dict(name=name,outcome=outcome,needs=needs))
                used.update(needs)
                names.add(name)
            if len(fields)>=market["limit"]:
                break
        if fields:
            break
    else:
        raise ValueError(f"Market {market['name']} has no grounded candidate themes")
    missing = expected-used
    for _ in range(3):
        if not missing:
            break
        clarification = ("核对剩余选择标准是否服务已提炼的某个购买目的。"
                         "仅有合理关系才归入，返回 JSON {assignments:{原标准编码:主题序号}}。"
                         "序号是从1起的整数，无法归入填0。不要发明编号。\n")
        result=deepseek(clarification+json.dumps(dict(themes=fields,remaining=[r for r in entries if r["code"] in missing]),ensure_ascii=False),model)
        for code,position in result.get("assignments",{}).items():
            if code in missing and type(position) is int and 0<position<=len(fields):
                fields[position-1]["needs"].append(code)
                missing.remove(code)
    return fields, sorted(missing)


def markets(work, profiles, shape, model, edition):
    catalog = read(work / "criteria-catalogue.json")["groups"]
    attrs = read(work / "inventory.json")["products"]
    research = read(work / "research/市场研究.json")
    criterion_review = work / "criteria-reviews" / edition
    source = table(criterion_review / "逐款归属.csv")
    core_questions = {}
    for sku in attrs:
        doc = read(profiles / sku / "五维分析.json")
        core_questions[sku] = {q["编号"] for q in doc["购买决策因素画像"]["购买问题"]
                               if q["本款角色"] == "核心选购因素"}
    active = defaultdict(lambda:defaultdict(set))
    core = defaultdict(lambda:defaultdict(set))
    for row in source:
        sku, code = row["SKU"],row["编码"]
        if code and json.loads(row["本次采用卖点"]):
            spec = tuple(attrs[sku]["parameters"].get(k) for k in shape["spec_fields"])
            active[spec][code].add(sku)
            if row["购买问题编号"] in core_questions[sku]:
                core[spec][code].add(sku)
    needs={g["code"]:dict(codes=[g["code"]],criterion=r"\S",point=r"\S") for g in catalog}
    compiled=[]
    defined=set()
    for n, market in enumerate(shape["base_markets"],1):
        specs = {tuple(s) for s in market["specs"]}
        defined |= specs
        members=defaultdict(set)
        core_members=defaultdict(set)
        for spec in specs:
            for code, matching in active[spec].items():
                members[code].update(matching)
            for code, matching in core[spec].items():
                core_members[code].update(matching)
        if not members:
            raise ValueError(f"Market {market['name']} has no criteria with direct SKU evidence")
        entries = [dict(g, skus=len(members[g["code"]]), core_skus=len(core_members[g["code"]]))
                   for g in catalog if g["code"] in members]
        entries.sort(key=lambda row: (-row["core_skus"], -row["skus"], row["code"]))
        decision=work/f"market-{n}-decision.json"
        stamp=fingerprint([market,entries,model,[r["id"] for r in research["market_segments"]]])
        current=read(decision) if decision.is_file() else {}
        if current.get("signature")==stamp:
            proposed=current["fields"]
        else:
            proposed, pending = group_market(market,entries,[r["result"] for r in research["market_segments"]][:12],model)
            write_state(decision,dict(signature=stamp,fields=proposed,pending_criteria=pending))
        compiled.append(dict(name=market["name"],specs=market["specs"],fields=[dict(f,code=f"M{n}-{i:02}",needs_match="any")
                        for i,f in enumerate(proposed,1)]))
    actual={tuple(p["parameters"].get(k) for k in shape["spec_fields"]) for p in attrs.values()}
    if not actual <= defined:
        raise ValueError("Unconfigured Excel sample specifications: "+str(actual-defined))
    return {**shape,"base_markets":compiled,"needs":needs,"research_segments":[r["id"] for r in research["market_segments"]]}


def battle(work, profile, options):
    shared=options["graph"]
    edition=shared["edition"]
    market=work/"market-criteria.json"
    write_state(market,markets(work,work/read(profile)["output"],options["market"],options["model"],edition))
    scoped=work/"market-profile-config.json"
    write_state(scoped,{**read(profile),"market_battlefields":str(market)})
    review_root=work/"battle-reviews"
    criteria=work/"criteria-reviews"/edition
    criteria_digest = digest(criteria/"核对.json")
    previous = options.get("previous_battlefield")
    revision = fingerprint([digest(market), criteria_digest, previous,
                            digest(CODE/"tools/value_battlefields/demand_review.py")])
    review_edition = f"{edition}-{revision[:12]}"
    binding=work/"battle-review-bind.json"
    write_state(binding,dict(profiles=str(work/read(profile)["output"]),facts=shared["facts"],criteria=str(criteria),
              approved_criteria_sha256=criteria_digest,research=str(work/"research/市场研究.json"),
              edition=review_edition,output=str(review_root)))
    run_json("tools/value_battlefields/battlefields.py","--profile",scoped,"--bindings",binding)
    binding=work/"battle-publish-bind.json"
    review=review_root/review_edition
    deps={name+"_package":read(work/f"{key}-verify.json")["package"] for name,key in (
        ("industry","industry"),("parsed","parsed"),("audience","audiences"),("scene","scenes"),
        ("task","tasks"),("criterion","criteria"))}
    review_digest = digest(review/"核对.json")
    target_binding = dict(shared, edition=review_edition, profiles=str(work/read(profile)["output"]),
                          research=str(work/"research/市场研究.json"),
                          review=str(review), approved_review_sha256=review_digest, **deps)
    if previous:
        target_binding["previous"] = previous
    write_state(binding, target_binding)
    result = publish(Path("tools/battlefield_graph/battlefield_graph.py"),scoped,binding,work/"battle-verify.json")
    write_state(work/"battle-review.json", dict(path=str(review), sha256=review_digest))
    return result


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
    review=read(work/"battle-review.json")
    reviews=dict(battlefields=review["path"],approved_battlefields_sha256=review["sha256"],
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
        previous = options.get("previous_competitors", {}).get(brand)
        release = fingerprint([proof, previous])
        target_binding = dict(shared, edition=f"{edition}-{key}-{release[:12]}", brand=brand, top_n=10,
                              excel_scope=str(scope_path), review=str(folder), approved_review_sha256=fingerprint(proof))
        if previous:
            target_binding["previous"] = previous
        write_state(publish_binding, target_binding)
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
