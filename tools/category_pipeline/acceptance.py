"""Read-only end-to-end acceptance for one configured category build."""
import argparse
import csv
import gzip
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from acceptance_business import rejected_evidence_indices, review_packets
from run import Pipeline, digest, fingerprint, write_state
from scope import normalized, read_rosters, resolve, source_rows
from semantic import material, validate
from stages import CODE
from graph_stage import run_graph_json
from review import load_config
from audit import read_verified_sku
from business_names import validate_names
from parameter_edges import check_parameter_edges


def read(path):
    return json.loads(path.read_bytes())


def table(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def candidate_table(folder):
    raw = folder / "逐对候选核验.csv"
    compact = raw.with_suffix(".csv.gz")
    if compact.is_file() and raw.is_file():
        raise ValueError("同一批次存在两份逐对候选表")
    return compact if compact.is_file() else raw


def require(ok, message):
    if not ok:
        raise ValueError(message)


def same_ids(expected, observed, label):
    counts = Counter(iter(observed))
    missing, extra = set(expected)-counts.keys(), counts.keys()-set(expected)
    repeated = [k for k,n in counts.items() if n != 1]
    require(not (missing or extra or repeated), f"{label} 缺少 {sorted(missing)}，多出 {sorted(extra)}，重复 {sorted(repeated)}")


def check_scope(work):
    settings, scope = read(work/"scope-config.json"), read(work/"excel-scope.json")
    book = Path(settings["workbook"])
    require(digest(book)==scope["workbook_sha256"],"Excel 源文件已变化")
    sheets = read_rosters(book,scope["category"],settings["home_sheet"],settings["pool_sheet"])
    require(sheets==scope["source_rows"],"原工作簿行号、品牌、型号与范围快照不符")
    home, pool = (sheets[settings[k]] for k in ("home_sheet","pool_sheet"))
    own = {normalized(row["brand"]) for row in home.values()}
    exclusions = scope["gaps"]
    require(set(exclusions) <= home.keys()|pool.keys() and all(exclusions.values()),"存在无法解释的数据排除记录")
    own_pool = {s for s,r in pool.items() if s not in home and normalized(r["brand"]) in own}
    same_ids(home.keys()-exclusions.keys(), scope["anchors"], "本品名单")
    same_ids(pool.keys()-home.keys()-own_pool-exclusions.keys(), scope["candidates"], "外牌机型池")
    allowed = set(scope["anchors"]+scope["candidates"])
    cfg,_=load_config(Path(settings["fact_config"]))
    entries={**pool,**{sku:dict(r,home=True) for sku,r in home.items()}}
    accepted, current_gaps=resolve(entries,cfg,source_rows(cfg,"sku_attributes",entries),
            source_rows(cfg,"sku_selling_points",entries),settings.get("required_parameters",[]),own)
    same_ids(allowed,accepted,"源库当前可用范围（差异需复核来源更新）")
    require(exclusions==current_gaps,"源库当前缺口与本批逐款排除依据发生变化")
    same_ids(allowed, read(work/"inventory.json")["products"], "事实输入")
    with (work/"facts/nodes.jsonl").open() as stream:
        same_ids(allowed, (n["data"]["model_code"] for n in map(json.loads,stream) if n["kind"]=="sku"),"SKU事实节点")
    return dict(anchors=len(scope["anchors"]), candidates=len(scope["candidates"]), eligible=len(allowed),
                sheet_rows={k:len(v) for k,v in sheets.items()}, gaps=exclusions,
                pool_only_own_brand=sorted(own_pool-exclusions.keys()), overlap=sorted(home.keys()&pool.keys()))


def sku_packets(work, report):
    cfg, inv = read(work/"profile-config.json"),read(work/"inventory.json")
    root=work/cfg["output"]
    manifest=read(root/"运行清单.json")
    seal=read(work/"semantic-verify.json")["decisions"]
    catalog=read(work/"semantic-catalogues.json")["catalogues"]
    group_names={d:{x["code"]:x["name"] for x in catalog[d]} for d in ("audiences","scenes","tasks","criteria")}
    products = inv["products"]
    same_ids(products, [f.parent.name for f in root.glob("*/五维分析.json")],"画像")
    same_ids(products,seal,"语义归属清单")
    review=Path(read(work/"battle-review.json")["path"])
    market_rules = read(work / "market-criteria.json")
    field_definitions = {field["code"]: [m["name"], field["name"], field["outcome"]]
                         for m in market_rules["base_markets"] for field in m["fields"]}
    field_counts = Counter()
    field_codes = defaultdict(list)
    field_examples = defaultdict(dict)
    members=defaultdict(list)
    for row in table(review/"战场成员.csv"):
        members[row["SKU"]].append({k:row[k] for k in ("价值战场","购买问题","最强角色","直接依据")})
        field_counts[row["战场编码"]] += 1
        field_codes[row["SKU"]].append(row["战场编码"])
    for row in table(review / "逐条购买依据.csv"):
        for code in filter(None, row["战场编码"].split(" | ")):
            examples = field_examples[code]
            if len(examples) < 3 and row["厂家引文"]:
                examples.setdefault(row["SKU"], {
                    key: row[key] for key in ("角色", "购买问题", "选择标准", "厂家引文")
                })
    roster=table(review/"逐款归属.csv")
    same_ids(products, [r["SKU"] for r in roster], "战场逐款明细")
    same_ids(products, members, "有据战场成员")
    gaps, unassigned, dispositions, packets = [], Counter(), [], []
    for sku, product in sorted(products.items()):
        doc, _, _ = read_verified_sku(root/sku,sku,product,cfg,manifest)
        check_parameter_edges(doc)
        validate_names(doc,cfg.get("label_boundaries",[]))
        path = work/"semantic"/(sku+".json")
        require(digest(path)==seal[sku],sku+" 归属文件与已封存摘要不同")
        sem=read(path)
        require(sem["source"]==digest(root/sku/"五维分析.json"),sku+" 归属引用旧画像")
        sections,_=material(doc)
        validate(sem["result"],sections,catalog)
        assignments={}
        for dim, decisions in sem["result"].items():
            assignments[dim]={}
            for key,(chosen,why) in decisions.items():
                assignments[dim][key]=[group_names[dim][c] for c in chosen]
                if not chosen:
                    unassigned[dim]+=1
                    dispositions.append(dict(sku=sku,dimension=dim,item=key,reason=why))
                if why.startswith("待核。四次"):
                    gaps.append(dict(sku=sku,dimension=dim,item=key,reason=why))
        sources={k:" ".join(filter(None,(v["title"],v["description"]))) for k,v in doc["source_slots"].items()}
        items={i["id"]:[i["name"],[e["ref"] for e in i["evidence"]]] for i in doc["items"]}
        questions=[dict(id=q["编号"],name=q["因素名称"],need=q["购买问题"],role=q["本款角色"],
                        standards=[[s["关注点"],s["选择标准"],s["直接回应"],s["比较前提"]] for s in q["选择标准"]])
                   for q in doc["购买决策因素画像"]["购买问题"]]
        context = dict(specification={k:product["parameters"].get(k) for k in market_rules["spec_fields"]},
                       dimensions=sections,
                       unclassified={d:{key:why for key,(groups,why) in rows.items() if not groups}
                                     for d,rows in sem["result"].items()},
                       battlefield_definitions={code:dict(definition=field_definitions[code], skus=field_counts[code],
                              market_examples=[v for model_id,v in field_examples[code].items() if model_id != sku][:2])
                                                for code in field_codes[sku]})
        packets.append(dict(id="sku/"+sku,category=cfg["category_code"],model=doc["model"],sources=sources,
              checks={k:dict(source_groups=[list(sources)]) for k in ("产品主张","维度与直接证据","战场归属")},
              evidence=dict(claim=doc["positioning"]["statement"],items=items,questions=questions,
                            dimensions=assignments,battlefields=members[sku]),quality_context=context))
    report["dimension_gaps"]=dict(unassigned=unassigned, dispositions=dispositions, unresolved=gaps)
    return packets


def comparison_role(row):
    route = row.get("短缺复核", "")
    price = row.get("价格比较", "")
    if "升级" in route:
        return "加价升级"
    if "低价" in route or "较低价替代" in price:
        return "低价替代"
    if price.startswith("跳过"):
        return "缺价仅比较功能"
    if any(word in route for word in ("套装", "异形态", "规格取舍", "相邻屏幕")):
        return "规格或销售条件替代"
    return "常规预算比较"


def ranking_packet(packet_id, category, model, rows, channels):
    checks, sources, evidence = {}, {}, {}
    for row in rows:
        peer = row["候选SKU"]
        left, right = "本/" + peer, "候/" + peer
        sources[left], sources[right] = row["本品厂家引文"], row["候选厂家引文"]
        require(sources[left] and sources[right] and row["本品直接依据"] and row["候选直接依据"],
                peer + " 缺双端证据")
        checks[peer] = dict(source_groups=[[left], [right]])
        pair = {key: row[key] for key in ("候选型号", "本品购买问题", "候选购买问题", "逐题已证取舍",
                "规格关系", "规格可比条件及依据", "本品规格量值", "候选规格量值", "价格比较", "比较路径", "适用渠道") if key in row}
        if row.get("计分理由明细"):
            details = json.loads(row["计分理由明细"])
            require(details and all(d[side]["source"] and d[side]["quote"]
                                    for d in details for side in ("anchor", "candidate")),
                    peer + " 缺逐项可回查证据")
            pair["共同理由及原文"] = details
        if "规格通过" in row:
            require(row["规格通过"] == "是", peer + " 规格复算未通过")
        pair["价格复算"] = {c: row[c + "预算"] for c in channels}
        if row.get("短缺复核"):
            pair["短缺复核"] = row["短缺复核"]
            pair["取舍条件"] = row.get("规格可比条件及依据", "")
        if row.get("短缺复核") or (channels and all(c+"本品价" in row and c+"候选价" in row for c in channels)):
            pair["同渠道价格"] = {c: [row[c+"本品价"], row[c+"候选价"]] for c in channels}
        role = comparison_role(row)
        pair["审查目标"] = role
        terms = {}
        for channel, (a, b) in pair.get("同渠道价格", {}).items():
            if channel in row.get("适用渠道", "") and a and b and float(a) > 0 and float(b) > 0:
                terms[channel] = dict(价差元=round(float(b) - float(a), 2),
                                      变动百分比=round((float(b) / float(a) - 1) * 100, 2))
        if role in ("低价替代", "加价升级"):
            require(terms, peer + " 跨价带替代缺适用渠道成对价格")
            for channel, term in terms.items():
                a, b = map(float, pair["同渠道价格"][channel])
                term.update(价格比候选除以本品=round(b / a, 6), 反向价格比本品除以候选=round(a / b, 6))
            pair["价比核对口径"] = ("按各适用渠道的反向价格比本品除以候选核对升级下限，价差百分比不是反向价格比"
                                  if role == "加价升级" else "按各适用渠道的价格比候选除以本品核对低价替代下限")
            pair["条件价差"] = terms
        elif terms:
            pair["适用渠道预算核对"] = {
                c: dict(delta, 预算结论=pair["价格复算"][c],
                        在常规预算内=pair["价格复算"][c] in ("加价在可比范围", "不高于本品预算"))
                for c, delta in terms.items()}
        evidence[peer] = pair
    return dict(id=packet_id, category=category, model=model, stage="competitors",
                checks=checks, sources=sources, evidence=evidence)


def ranking_packets(work, report):
    cfg=read(work/"competition-config.json")
    market=read(work/"market-criteria.json")
    scope=read(work/"excel-scope.json")
    inventory=read(work/"inventory.json")["products"]
    delivery=read(work/"competitors-verify.json")
    require(delivery["status"]=="verified","竞品尚未完整发布")
    packets, anchors, total, sizes=[], [], 0, {}
    candidate_audits={}
    for binding in sorted(work.glob("competitor-brand-*-bind.json")):
        spec=read(binding)
        require(spec["brand"] in delivery["brands"] and spec["top_n"]==10,"未知品牌或前十范围不符")
        seal=delivery["brands"][spec["brand"]]["receipt"]
        require(seal==read(work/binding.name.replace("-bind.json","-verify.json")),"竞品回执版本不一致")
        overview=table(Path(spec["review"])/"本品汇总.csv")
        ranking=table(Path(spec["review"])/"逐款竞品全榜.csv")
        candidate_audits[spec["brand"]]=candidate_coverage(work, binding, scope, overview, ranking)
        by_sku=defaultdict(list)
        for r in ranking:
            by_sku[r["本品SKU"]].append(r)
        same_ids(by_sku,[r["本品SKU"] for r in overview],"已认定本品榜")
        count=0
        for row in overview:
            sku=row["本品SKU"]
            anchors.append(sku)
            peers=by_sku[sku]
            require(all(r["候选SKU"] in scope["candidates"] for r in peers),sku+" 含池外竞品")
            require(len(peers)==int(row["认定"]) and len({r["候选SKU"] for r in peers})==len(peers)
                    and len(peers)>=cfg["minimum_competitors"],sku+" 竞品数或去重不符")
            required=[r for r in peers if int(r["名次"])<=spec["top_n"]]
            sizes[sku]=len(required)
            count+=len(required)
            for start in range(0,len(required),5):
                packets.append(ranking_packet(f"rank/{sku}/{start}", cfg["category_code"], inventory[sku]["model"],
                                              required[start:start+5], market["channels"]))
        require(seal["directions"]==dict(out=count,**{"in":count}),"前十含并列的双向回读数量不符")
        total+=count
    same_ids(scope["anchors"], anchors, "竞品发布本品")
    report["ranking"]=dict(anchors=len(anchors),pairs=total,published_by_sku=sizes,candidates=candidate_audits)
    return packets


def candidate_coverage(work,binding,scope,overview,ranking, *, config=None, rank_binding=None, folder=None):
    """Enumerate the eligible pool with the released range rule and account for every ordered pair."""
    if str(CODE) not in sys.path:
        sys.path.insert(0,str(CODE))
    from tools.sku_competition.competition import load as load_competition
    from tools.sku_competition.matching import comparison_scope, size_scope
    from tools.sku_competition.coverage import form_candidate
    if rank_binding is None:
        tag=binding.name.removeprefix("competitor-").removesuffix("-bind.json")
        rank_binding=work/f"rank-{tag}-bind.json"
    (_,_,cfg,market,products,_prices,_quantities,_refs,_references,_cuts,sizes,
     *_audit)=load_competition(config or work/"competition-config.json",rank_binding)
    rows=table(candidate_table(folder or Path(read(binding)["review"])))
    widened = read(folder / "运行摘要.json").get("coverage_rechecks", {}) if "eligible_anchors" in scope else {}
    seen=defaultdict(list)
    for r in rows:
        require(r["结论"] in ("认定","排除","待核") and r["认定或未认定原因"].strip(),"候选核验缺去向或原因")
        seen[r["本品SKU"]].append(r["候选SKU"])
    if "eligible_anchors" in scope:
        for row in overview:
            require(len(seen[row["本品SKU"]]) == int(row["候选"]), "候选数与逐对核验不符")
    same_ids([r["本品SKU"] for r in overview],seen,"逐对核验的本品")
    expected_accepted={(r["本品SKU"],r["候选SKU"]) for r in rows if r["结论"]=="认定"}
    same_ids(expected_accepted,[(r["本品SKU"],r["候选SKU"]) for r in ranking],"已认定进入全榜的型号对")
    for sku in seen:
        home=products[sku]
        pool=[products[k] for k in scope["candidates"]]
        allow_cross=not any(size_scope(home.row,p.row,sizes,market)=="同基础市场" for p in pool)
        expected=[p.sku for p in pool if comparison_scope(home,p,sizes,market,cfg,allow_cross)[0]
                  or (sku in widened and form_candidate(home, p, cfg["category_code"]))]
        same_ids(expected,seen[sku],sku+" 规格范围内逐对核验")
    all_pairs=len(overview)*len(scope["candidates"])
    result = dict(all_pairs=all_pairs,range_excluded=all_pairs-len(rows),reviewed=len(rows),
                  outcomes=Counter(r["结论"] for r in rows))
    if "eligible_anchors" in scope:
        stages = {sku: dict(spec_ok=0, price_not_blocked=0, accepted=0) for sku in seen}
        for row in rows:
            counts = stages[row["本品SKU"]]
            budgets = [row[ch + "预算"] for ch in market["channels"]]
            available = any(v in ("加价在可比范围", "不高于本品预算") for v in budgets)
            skipped = all(v.startswith("缺") for v in budgets)
            exception = "较低价替代" in row["价格比较"] or "跨价带" in row.get("短缺复核", "")
            if row["规格通过"] == "是":
                counts["spec_ok"] += 1
                counts["price_not_blocked"] += int(available or skipped or exception)
            if row["结论"] == "认定":
                require(row["规格通过"] == "是" and (available or skipped or exception), "入围依据与规格价格核验不符")
                counts["accepted"] += 1
        require(all(stages[r["本品SKU"]]["accepted"] == int(r["认定"]) for r in overview), "逐款认定与汇总不符")
        result["by_sku"] = stages
    return result


def review_competitor_ranking(work, folder, config, rank_binding, *, cache=None, audit_only=False):
    """Review a frozen competitor ranking before publishing it to the test graph."""
    from stage_review import verify_prices
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    from tools.competitor_graph.ranking import inputs, select

    summary, overview, ranking, hashes = inputs(folder)
    scope = read(work / "excel-scope.json")
    market = read(work / "market-criteria.json")
    anchor_ids = {row["本品SKU"] for row in overview}
    require(anchor_ids <= set(scope["anchors"]), "榜单含未授权本品")
    full_pool = "eligible_anchors" in scope
    if full_pool:
        same_ids(scope["eligible_anchors"], [row["本品SKU"] for row in overview], "机型池品牌主体")
        require(read(rank_binding).get("pool_recheck") and digest(config) == summary["input_hashes"]["config"]
                and digest(work / "excel-scope.json") == summary["input_hashes"]["excel_scope"],
                "机型池配置或范围已变更")
    audits = candidate_coverage(work, None, scope, overview, ranking, config=config, rank_binding=rank_binding, folder=folder)
    prices = verify_prices(work, folder, anchor_ids)
    require(not prices["conflicts"], "竞品价格复算与来源不符")
    result = dict(status="blocked" if summary["below_minimum"] else "reviewing", source_hashes=hashes,
                  anchors=len(anchor_ids), candidate_count=len(scope["candidates"]), audits=audits, prices=prices,
                  minimum_observed=min(int(row["认定"]) for row in overview), below_minimum=summary["below_minimum"])
    report_path = folder / "发布前复核.json"
    write_state(report_path, result)
    if summary["below_minimum"] and not full_pool:
        return result

    if summary["below_minimum"]:
        # Review available evidence even for blocked brands. Never relax the publisher's select().
        selected = defaultdict(list)
        for row in ranking:
            if int(row["名次"]) <= 10:
                selected[row["本品SKU"]].append({"detail": row})
    else:
        selected = select(summary, overview, ranking, 10)
    prod = {row["本品SKU"]: row["本品型号"] for row in overview}
    pool = set(scope["candidates"])
    packets = []
    for sku, items in selected.items():
        top = [item["detail"] for item in items]
        require(all(row["候选SKU"] in pool for row in top), sku + " 前十含池外候选")
        for start in range(0, len(top), 5):
            packets.append(ranking_packet(f"rank/{sku}/{start}", summary["category_code"], prod[sku],
                                          top[start:start+5], market["channels"]))
    if audit_only:
        result.update(status="blocked" if summary["below_minimum"] else "pending_business_review",
                      business_reviewed=False, top_count=sum(len(p["checks"]) for p in packets))
    else:
        options = read(work / "acceptance-options.json")
        if full_pool and "review_skus" in options:
            targets = set(options["review_skus"])
            require(targets <= anchor_ids, "定向复核清单超出本品牌范围")
            packets = [p for p in packets if p["id"].split("/")[1] in targets]
            result["review_skus"] = sorted(targets)
        reviewed = review_packets(packets, options["model"], options["workers"], cache or folder / "质检缓存")
        same_ids([p["id"] for p in packets], reviewed, "前十购买理由复核")
        for packet in packets:
            same_ids(packet["checks"], reviewed[packet["id"]], "逐对购买理由复核")
        counts = Counter(row["status"] for group in reviewed.values() for row in group.values())
        business_path = folder / "购买理由复核.json"
        write_state(business_path, reviewed)
        result.update(status="passed" if not (counts["fail"] or counts["unknown"]) else "needs_review",
                      top_count=sum(counts.values()), business_counts=counts, business_sha256=digest(business_path))
        if summary["below_minimum"] and result["status"] == "passed":
            result["status"] = "blocked"
    if full_pool:
        unresolved = sorted(set(summary.get("offer_unit_pending", ())) |
                            {row["本品SKU"] for row in ranking if "成交单元须独立核实" in row.get("价格比较", "")})
        disputed = set(scope.get("measurement_conflicts", {})) & (anchor_ids | {row["候选SKU"] for row in ranking})
        if disputed:
            result["measurement_pending"] = sorted(disputed)
        if unresolved:
            result["offer_unit_pending"] = unresolved
        if (disputed or unresolved) and result["status"] in ("passed", "pending_business_review"):
            result["status"] = "blocked"
        if "review_skus" in result and result["status"] == "passed":
            result["status"] = "pending_business_review"
    write_state(report_path, result)
    return result


def repair_competitor_ranking(work, folder, config, rank_binding, retries, initial_rejected=None):
    """Replay only the affected comparison evidence, then review the complete new ranking."""
    require(type(retries) is int and 0 <= retries <= 10, "竞品复验次数须在 0–10")
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    from tools.sku_competition.competition import run as recalculate
    base, binding = folder, read(rank_binding)
    rejected, history = initial_rejected or {}, []
    holds = {}

    def replay(rejected):
        output = base / "复算" / fingerprint([rejected, holds])[:16]
        output.mkdir(parents=True, exist_ok=True)
        inputs = output / "输入绑定.json"
        write_state(inputs, dict(binding, output=str(output)))
        write_state(output / "回避的理由证据.json", rejected)
        recalculate(config, inputs, rejected_proofs=rejected, review_holds=holds)
        return output, inputs

    if rejected and (not (folder / "运行摘要.json").exists()
                     or read(folder / "运行摘要.json")["input_hashes"].get("rejected_proofs") != fingerprint(rejected)):
        folder, rank_binding = replay(rejected)
    for attempt in range(retries + 1):
        result = review_competitor_ranking(work, folder, config, rank_binding, cache=base / "质检缓存")
        history.append(dict(ranking=str(folder), result=result))
        write_state(base / "竞品复验记录.json", history)
        if result["status"] != "needs_review" or attempt == retries:
            break
        reviews = read(folder / "购买理由复核.json")
        ranking = table(folder / "逐款竞品全榜.csv")
        proofs = {(row["本品SKU"], row["候选SKU"]): json.loads(row["计分理由明细"])
                  for row in ranking if row.get("计分理由明细")}
        pending = defaultdict(set)
        changes = 0
        for key, group in reviews.items():
            sku = key.split("/")[1]
            for peer, decision in group.items():
                indices = rejected_evidence_indices(decision, len(proofs.get((sku, peer), ())))
                if not indices:
                    if decision["status"] != "pass":
                        pending[sku].add(peer)
                    continue
                pair = rejected.setdefault(sku, {}).setdefault(peer, [])
                fixes = [proofs[sku, peer][index - 1]["id"] for index in indices]
                changes += len(set(fixes) - set(pair))
                pair.extend(x for x in fixes if x not in pair)
        if binding.get("pool_recheck") and pending:
            # A whole-pair hold may trigger another search. Never make it a permanent proof rejection.
            summary = read(folder / "运行摘要.json")
            disputed = set(result.get("measurement_pending", ()))
            for sku, peers in pending.items():
                if (sku in summary["coverage_rechecks"] or sku in disputed
                        or sku in result.get("offer_unit_pending", ()) or sku in holds):
                    continue
                original = {r["候选SKU"] for r in ranking if r["本品SKU"] == sku}
                if len(original - peers - disputed) < summary["minimum_competitors"]:
                    holds[sku] = sorted(peers)
                    changes += 1
        if not changes:
            break
        folder, rank_binding = replay(rejected)
    return folder, result


def verify_live(work, report, verify=run_graph_json, selected=None, overrides=None):
    target=read(work/"graph-target.json")
    fact_cfg,_=load_config(work/"fact-config.json")
    os.environ[fact_cfg["publish"]["target_config_env"]]=str(work/"graph-target.json")
    checks = [
        ("facts","tools/fact_graph/publish.py","fact-config.json",None),
        ("industry","tools/industry_graph/industry.py","research-config.json","industry-bind.json"),
        ("parsed","tools/parsed_graph/parsed.py","profile-config.json","parsed-bind.json"),
        ("claims","tools/common_claim_graph/common.py","profile-config.json","claims-publish-bind.json")]
    for plural,single in (("audiences","audience"),("scenes","scene"),("tasks","task"),("criteria","criterion")):
        checks.append((plural,f"tools/{single}_graph/{single}_graph.py",plural+"-profile-config.json",plural+"-graph-bind.json"))
    checks.append(("battle","tools/battlefield_graph/battlefield_graph.py","market-profile-config.json","battle-publish-bind.json"))
    for bound in sorted(work.glob("competitor-brand-*-bind.json")):
        checks.append((bound.name.removesuffix("-bind.json"),"tools/competitor_graph/competitor_graph.py","profile-config.json",bound.name))
    report["live_graphs"]={}
    for key,entry,config,binding in checks:
        if selected is not None and key not in selected:
            continue
        receipt, binding = (overrides or {}).get(key, (key+"-verify.json", binding))
        original=read(work/receipt)
        args=["--config",work/config]
        if binding:
            args.extend(["--bindings",work/binding])
        args.extend(["--package",original["package"] if binding else work/"facts"])
        live=verify(entry,"verify",*args)
        require(live["status"]=="verified" and live["brain_id"]==target["expected_brain_id"]
                and live.get("is_current",True) and not live.get("differences")
                and not live["pages_missing_before"] and not live["links_missing_before"],
                key+" 实际目标、当前版本、节点内容或关系回读不符")
        require(original["manifest_sha256"]==live["manifest_sha256"],key+" 与生成批次摘要不符")
        report["live_graphs"][key]={k:live[k] for k in ("status","brain_id","pages_verified","links_verified",
            "manifest_sha256","directions","verified_anchors","verified_peers") if k in live}
    if selected is not None:
        same_ids(selected, report["live_graphs"], "本阶段图谱回读")


def checkpoints(plan):
    state=plan.status()["stages"]
    issues=[]
    blocked=set()
    for stage in plan.stages:
        name=stage["name"]
        if name=="acceptance":
            continue
        row=state.get(name,{})
        parents=stage.get("depends_on",())
        waiting=sorted(set(parents)&blocked)
        if waiting:
            issues.append(dict(stage=name,status="blocked_upstream",waiting_for=waiting))
            blocked.add(name)
            continue
        if row.get("status")!="verified":
            issues.append(dict(stage=name,status=row.get("status","not_run"),log=row.get("log")))
            blocked.add(name)
        else:
            try:
                require(row["outputs"]==plan.outputs(stage),name+" 已封存输出的摘要变化")
                sig=fingerprint(dict(stage=stage,inputs=plan.files(stage.get("inputs",[])),
                                upstream={k:state[k]["signature"] for k in parents},
                                upstream_outputs={k:state[k]["outputs"] for k in parents}))
                require(sig==row["signature"],name+" 与本次代码、配置或上游版本不符")
            except (KeyError,OSError,ValueError) as exc:
                issues.append(dict(stage=name,status="invalid",reason=str(exc)))
                blocked.add(name)
    return issues


def competitor_shortfalls(work, brands):
    result = {}
    for binding in sorted(work.glob("rank-brand-*-bind.json")):
        config = read(binding)
        brand = config["brand"]
        if brand not in brands or not brands[brand]["below_minimum"]:
            continue
        require(brand not in result, "同一品牌存在多份竞品诊断输入")
        folder = Path(config["output"])
        summary = read(folder/"运行摘要.json")
        deficits = brands[brand]["below_minimum"]
        require(summary["below_minimum"] == deficits, "竞品诊断与本轮覆盖回执不同")
        overview = table(folder/"本品汇总.csv")
        counts = {r["本品SKU"]: int(r["认定"]) for r in overview}
        require(len(counts) == len(overview) == brands[brand]["anchors"], "本品诊断清单不完整")
        pairs = defaultdict(list)
        audit = candidate_table(folder)
        for row in table(audit):
            if row["本品SKU"] in deficits:
                pairs[row["本品SKU"]].append(row)
        missing = {}
        for row in overview:
            sku = row["本品SKU"]
            if sku not in deficits:
                continue
            examined = pairs[sku]
            statuses = Counter(r["结论"] for r in examined)
            require(len(examined) == len({r["候选SKU"] for r in examined}) == int(row["候选"])
                    and statuses == Counter({k: int(row[k]) for k in ("认定","待核","排除")})
                    and statuses["认定"] == deficits[sku], "竞品短缺诊断无法对齐逐对清单 "+sku)
            groups = Counter((r.get("比较路径", "购买问题"),r["结论"],r["认定或未认定原因"]) for r in examined)
            missing[sku] = dict(model=row["本品型号"], market=row["基础市场"], candidates=len(examined),
                statuses=statuses, routes=Counter(r.get("比较路径", "购买问题") for r in examined),
                reasons=[dict(route=route, status=status, reason=reason, count=count)
                         for (route,status,reason),count in groups.most_common()])
        same_ids(deficits, missing, "竞品短缺逐款诊断")
        result[brand] = dict(by_sku=missing, recognized_by_sku=counts, audit_sha256=digest(audit))
    same_ids([k for k,v in brands.items() if v["below_minimum"]], result, "竞品短缺品牌")
    return result


def failure_details(work, state):
    details={}
    if state.get("profiles",{}).get("status") in ("failed","running"):
        settings=read(work/"profile-config.json")
        items={}
        products=read(work/"inventory.json")["products"]
        for sku,product in products.items():
            path=work/settings["output"]/sku/"执行记录.json"
            rec=read(path) if path.is_file() else {}
            if rec.get("state")!="已校验":
                last=(rec.get("attempts") or [{}])[-1]
                items[sku]=dict(model=product["model"],status=rec.get("state","未执行"),reason=last.get("error",""))
        details["profiles"]=items
    if state.get("competitors",{}).get("status")=="failed":
        from datetime import datetime
        path=work/"competitors-verify.json"
        start=datetime.fromisoformat(state["competitors"]["started_at"]).timestamp()
        if path.is_file() and path.stat().st_mtime >= start:
            data=read(path)
            details["competitors"]={brand:dict(status=row["status"],below_minimum=row["below_minimum"],written=row["written"])
                                    for brand,row in data["brands"].items()}
            if any(row["below_minimum"] for row in data["brands"].values()):
                details["competitor_shortfalls"] = competitor_shortfalls(work, data["brands"])
    return details


def run(plan_path,options_path=None,diagnostic=False,*,scope_check=None,final_check=None,live_check=None):
    plan=Pipeline(plan_path)
    work=plan.workspace
    options_path=options_path or work/"acceptance-options.json"
    report=dict(run_id=plan.config["run_id"],status="incomplete",checks={},issues=[],
                policy_sha256=digest(options_path) if options_path.is_file() else None)
    report_path=work/"acceptance-report.json"
    write_state(report_path,report)
    try:
        report["checkpoints"]=checkpoints(plan)
        pipeline_state=plan.status()
        state=pipeline_state["stages"]
        if pipeline_state.get("reviews"):
            report["stage_reviews"]=pipeline_state["reviews"]
        if not report["checkpoints"] or all(state.get(k,{}).get("status")=="verified" for k in ("scope","fact-package","research")):
            report["scope"]=(scope_check or check_scope)(work)
            report["checks"]["excel_to_facts"]="passed"
        if report["checkpoints"] or diagnostic:
            active={row["stage"] for row in report["checkpoints"] if row["status"] in ("failed","running")}
            report["upstream_detail"]=failure_details(work,{name:state[name] for name in active})
            report["issues"].append("上游未完整通过或本次仅诊断；不得签发通过结果")
            return report
        opts=read(options_path)
        require(opts.get("model",{}).get("model") and type(opts.get("workers")) is int
                and opts["workers"]>0,"独立质检模型或并行配置缺失")
        packets=sku_packets(work,report)
        report["checks"]["profiles_and_dimensions"]="passed"
        packets.extend(ranking_packets(work,report))
        report["checks"]["rank_scope_and_ties"]="passed"
        (live_check or verify_live)(work,report)
        report["checks"]["readback"]="passed"
        if final_check is not None:
            final_check(work,report)
        result=review_packets(packets,opts["model"],opts["workers"],work/"acceptance-business-cache")
        same_ids([p["id"] for p in packets],result,"业务质检对象")
        review_path=work/"acceptance-business.json"
        write_state(review_path,result)
        report["business"]=dict(packets=len(packets),results=str(review_path),sha256=digest(review_path),
            counts=Counter(row["status"] for group in result.values() for row in group.values()),
            flagged=[dict(object=key,check=check,**row) for key,group in result.items()
                     for check,row in group.items() if row["status"]!="pass"])
        if report["dimension_gaps"]["unresolved"]:
            report["issues"].append("存在超过原程序重试次数仍无有效分类结论的条目")
        counts=report["business"]["counts"]
        report["status"]="failed" if counts["fail"] else "needs_review" if counts["unknown"] or report["issues"] else "passed"
        report["checks"]["business"]=report["status"]
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,subprocess.SubprocessError) as exc:
        report["status"]="failed"
        report["issues"].append(str(exc))
    finally:
        write_state(report_path,report)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan",type=Path,required=True)
    parser.add_argument("--options",type=Path)
    parser.add_argument("--diagnostic",action="store_true")
    args=parser.parse_args()
    result=run(args.plan,args.options,args.diagnostic)
    print(json.dumps({k:result[k] for k in ("run_id","status","checks","issues")},ensure_ascii=False))
    raise SystemExit(0 if result["status"]=="passed" else 2)
