"""Run category market and scoring programs from the same reviewed SKU evidence."""

import argparse
import csv
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from graph_stage import run as publish
from market_coverage import balance_markets, choose_fields, review_uncovered
from run import digest, fingerprint, write_state
from stages import CODE, run_json

sys.path.insert(0, str(CODE / "tools/sku_profiles"))
from model_api import deepseek

REVISION = "v2-market-rules-2"
MAX_REPRESENTATIVES = 3


def read(path):
    return json.loads(path.read_bytes())


def table(path):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def spec_of(attrs, shape):
    return tuple(attrs["parameters"].get(k) for k in shape["spec_fields"])


def direct_response(row, points):
    """Map the adopted S codes of one criterion row to the same SKU's named 卖点 points."""
    try:
        selected = json.loads(row["本次采用卖点"])
        direct = json.loads(row["直接回应"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"直接回应/本次采用卖点 不是合法 JSON：{exc}") from exc
    if not isinstance(selected, list) or not all(isinstance(sid, str) and sid for sid in selected):
        raise ValueError("本次采用卖点 must be a list of selling-point codes")
    if not isinstance(direct, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in direct.items()):
        raise ValueError("直接回应 must be a JSON object of selling-point codes to names")
    adopted = []
    for sid in selected:
        if sid not in direct:
            raise ValueError(f"本次采用卖点 {sid} is not answered in 直接回应")
        point = points.get(sid)
        if point is None:
            raise ValueError(f"本次采用卖点 {sid} is not in this SKU's profile")
        if point.get("dimension") != "卖点":
            raise ValueError(f"本次采用卖点 {sid} is not a selling point")
        adopted.append(dict(sid=sid, name=point.get("name") or sid))
    return adopted


def load_points(profiles, attrs, questions):
    """Point names and direct responses come from the same SKU profile as the question role."""
    result = {}
    for sku in attrs:
        doc = read(profiles / sku / "五维分析.json")
        result[sku] = {item["id"]: item for item in doc["items"]}
        for q in doc["购买决策因素画像"]["购买问题"]:
            questions.setdefault(sku, {})[q["编号"]] = dict(
                core=q["本款角色"] == "核心选购因素", question=q["购买问题"])
    return result


def group_market(market, entries, research, model):
    # Give the model only real observed rows (already carrying named S codes and sources).
    prompt = ("按这一基础市场归纳消费者在同一购买目的下会一起比较的价值战场。"
              "输入 observed 中的 code 均能回查该市场中实际 SKU 的直接依据。"
              "每条含真实购买问题、选择标准、本款采用的卖点(名称与S编号)及适用 SKU；不同购买问题可归同一购买目的。"
              "各条 evidence 是该编码的真实逐款直接依据行，可核对其购买问题、选择标准、采用的S编号与来源。"
              "一个主题须有至少一款 SKU 的同一核心购买问题直接支持其全部编码，相近标准可归同一主题，不合并无关需求。"
              "先覆盖核心 SKU 数较多的理由，再覆盖其他购买需求；保留能改变备选范围的需求。"
              "使用核心 SKU 数衡量本市场优先级。主题名省略基础市场名。"
              "输出 JSON {fields:[{name,outcome,needs:[原编码]}]}。每个编码只使用一次，编码取自输入原编码，主题数不得超过市场 limit。\n"
              + json.dumps(dict(market=market,observed=entries,research=research),ensure_ascii=False))
    for _ in range(4):
        answer = deepseek(prompt,model)
        fields, names = [], set()
        for item in answer.get("fields",[]):
            if not isinstance(item, dict):
                continue
            name, outcome = item.get("name"), item.get("outcome")
            if not isinstance(name, str) or not isinstance(outcome, str):
                continue
            name, outcome = name.strip(), outcome.strip()
            needs = item.get("needs")
            needs = (list(dict.fromkeys(needs)) if isinstance(needs, list)
                     and all(isinstance(code, str) and code for code in needs) else [])
            if name and outcome and needs and name not in names:
                fields.append(dict(name=name,outcome=outcome,needs=needs))
                names.add(name)
            if len(fields)>=market["limit"]:
                break
        if fields:
            break
    else:
        raise ValueError(f"Market {market['name']} has no grounded candidate themes")
    return fields


def markets(work, profiles, shape, model, edition, priority_skus=frozenset()):
    # A fully configured shape (every market has fields, and needs is present) is replayed as-is.
    configured = [bool(market.get("fields")) for market in shape.get("base_markets") or []]
    if shape.get("base_markets") and all(configured):
        if not shape.get("needs"):
            raise ValueError("Partially configured market rules: base_markets with fields require needs")
        return shape
    if any(configured) or "needs" in shape or "pending_fields" in shape or "research_segments" in shape:
        raise ValueError("Partially configured market rules are not supported; configure every market's fields and needs")
    catalog = read(work / "criteria-catalogue.json")["groups"]
    attrs = read(work / "inventory.json")["products"]
    research = read(work / "research/市场研究.json")
    criterion_review = work / "criteria-reviews" / edition
    source = table(criterion_review / "逐款归属.csv")
    questions = defaultdict(dict)
    missing = {sku for sku in attrs if not (profiles / sku / "五维分析.json").is_file()}
    if missing:
        raise ValueError("Missing SKU profiles: " + ", ".join(sorted(missing)))
    points = load_points(profiles, attrs, questions)
    # Index by actual specification and (SKU, question). A question ID is local to its SKU.
    evidence = defaultdict(lambda: defaultdict(dict))
    known = {g["code"] for g in catalog}
    for row in source:
        sku, qid, code = row["SKU"], row["购买问题编号"], row["编码"]
        if sku not in points or code not in known or qid not in questions[sku]:
            continue
        adopted = direct_response(row, points[sku])
        if not adopted:
            continue
        spec = spec_of(attrs[sku], shape)
        role = questions[sku][qid]
        named = [dict(p, evidence=points[sku][p["sid"]].get("evidence", [])) for p in adopted]
        record = dict(sku=sku, qid=qid, question=role["question"], core=role["core"],
                      standard=row.get("选择标准", ""), source=row.get("厂家引文", ""), adopted=named)
        evidence[spec][code].setdefault((sku, qid), []).append(record)
    needs={g["code"]:dict(codes=[g["code"]],criterion=r"\S",point=r"\S") for g in catalog}
    compiled, unresolved, unmapped, pools = [], [], [], []
    defined=set()
    for n, market in enumerate(shape["base_markets"],1):
        specs = {tuple(s) for s in market["specs"]}
        defined |= specs
        by_code = defaultdict(dict)
        for spec in map(tuple, market["specs"]):
            for code, records in evidence[spec].items():
                by_code[code].update(records)
        if not by_code:
            raise ValueError(f"Market {market['name']} has no criteria with direct SKU evidence")
        entries, core_keys = [], {}
        for group in catalog:
            code = group["code"]
            if code not in by_code:
                continue
            records = by_code[code]
            keys = {key for key, rows in records.items() if rows[0]["core"]}
            core_keys[code] = keys
            representatives, sampled = [], set()
            for key in sorted(keys or records):
                if key[0] not in sampled:
                    representatives.append(records[key][0])
                    sampled.add(key[0])
                if len(representatives) == MAX_REPRESENTATIVES:
                    break
            entries.append(dict(group, skus=len({sku for sku, _ in records}),
                                core_skus=len({sku for sku, _ in keys}), evidence=representatives))
        entries.sort(key=lambda r: (-r["core_skus"], -r["skus"], r["code"]))
        decision=work/f"market-{n}-decision.json"
        # The cache signature covers the complete research content, not just its ids.
        stamp=fingerprint([market,entries,model,research["market_segments"],REVISION])
        current=read(decision) if decision.is_file() else {}
        if current.get("signature")==stamp:
            proposed=current["fields"]
        else:
            proposed = group_market(market,entries,research["market_segments"][:12],model)
            write_state(decision,dict(signature=stamp,fields=proposed))
        # Real evidence for codes the model never proposed stays visible, not silently lost.
        used = {code for field in proposed for code in field["needs"]}
        unmapped.extend(dict(market=market["name"], code=code,
                             skus=sorted({sku for sku, _ in by_code[code]}))
                        for code in sorted(set(by_code) - used))
        verified, kept, seen = [], [], set()
        for field in proposed:
            codes = field["needs"]
            if not set(codes) <= by_code.keys():
                reason = "包含基础市场外编码，须核对来源"
            elif seen.intersection(codes):
                reason = "编码已归入本市场的其他战场"
            else:
                common = set.intersection(*(core_keys[code] for code in codes))
                if common:
                    sku, qid = min(common)
                    rows = {code: by_code[code][(sku, qid)][0] for code in codes}
                    witness = dict(sku=sku, qid=qid, question=questions[sku][qid]["question"],
                                   standards={code:r["standard"] for code,r in rows.items()},
                                   adopted={code:r["adopted"][0]["name"] for code,r in rows.items()},
                                   direct_evidence=rows)
                    verified.append(dict(field, evidence=witness))
                    seen.update(codes)
                    continue
                reason = "同市场无同一核心购买问题同时直接支持全部编码"
            kept.append(dict(field, reason=reason))
        if kept:
            unresolved.append(dict(market=market["name"],limit=market["limit"],fields=kept))
        pools.append((verified, by_code, market["limit"]))
    if shape.get("balance_field_limits"):
        portfolios = balance_markets(pools, catalog, shape["battlefield_limit"], priority_skus)
    elif shape.get("review_coverage"):
        portfolios = [choose_fields(fields, catalog, by_code, limit) for fields, by_code, limit in pools]
    else:
        portfolios = [fields for fields, _, _ in pools]
    for n, (market, (_, by_code, _), verified) in enumerate(
            zip(shape["base_markets"], pools, portfolios), 1):
        if shape.get("review_coverage") or shape.get("balance_field_limits"):
            selected_codes = {c for field in verified for c in field["needs"]}
            unmapped = [r for r in unmapped if r["market"] != market["name"]]
            unmapped.extend(dict(market=market["name"], code=code, skus=sorted({s for s,_ in by_code[code]}))
                            for code in sorted(set(by_code) - selected_codes))
        compiled.append(dict(name=market["name"],specs=market["specs"],
                             fields=[dict(f,code=f"M{n}-{i:02}",needs_match="all")
                                     for i,f in enumerate(verified,1)]))
    # Pending groups keep their original codes for review; they never enter published needs.
    for number, pending in enumerate(unresolved, 1):
        pending["prefix"] = f"P{number}"
        for position, field in enumerate(pending["fields"], 1):
            field["code"] = f"P{number}-{position:02}"
    actual={tuple(p["parameters"].get(k) for k in shape["spec_fields"]) for p in attrs.values()}
    if not actual <= defined:
        raise ValueError("Unconfigured Excel sample specifications: "+str(actual-defined))
    return {**shape,"base_markets":compiled,"needs":needs,"research_segments":[r["id"] for r in research["market_segments"]],
            "pending_fields":unresolved,"unresolved":unmapped}


def check_snapshot(options, key):
    source = options.get(key + "_source")
    if source and digest(Path(source)) != options[key + "_sha256"]:
        raise ValueError(f"{key} source changed since prepare; prepare the pipeline again")


def battle(work, profile, options):
    check_snapshot(options, "market")
    shared=options["graph"]
    edition=shared["edition"]
    market=work/"market-criteria.json"
    criteria=work/"criteria-reviews"/edition
    criteria_digest = digest(criteria/"核对.json")
    recovery_path = work / "battle-coverage-feedback.json"
    recovery = read(recovery_path) if recovery_path.is_file() else {}
    stamp = fingerprint([criteria_digest, options["market"], edition])
    priority = set(recovery["skus"]) if recovery.get("signature") == stamp else set()
    write_state(market,markets(work,work/read(profile)["output"],options["market"],options["model"],edition,priority))
    scoped=work/"market-profile-config.json"
    write_state(scoped,{**read(profile),"market_battlefields":str(market)})
    review_root=work/"battle-reviews"
    previous = options.get("previous_battlefield")
    revision = fingerprint([digest(market), criteria_digest, previous,
                            digest(CODE/"tools/value_battlefields/demand_review.py")])
    review_edition = f"{edition}-{revision[:12]}"
    binding=work/"battle-review-bind.json"
    review_binding=dict(profiles=str(work/read(profile)["output"]),facts=shared["facts"],criteria=str(criteria),
              approved_criteria_sha256=criteria_digest,research=str(work/"research/市场研究.json"),
              edition=review_edition,output=str(review_root))
    if options["market"].get("review_coverage"):
        draft = review_edition + "-precheck"
        write_state(binding, dict(review_binding,edition=draft))
        run_json("tools/value_battlefields/battlefields.py","--profile",scoped,"--bindings",binding)
        first = review_root/draft
        missing = {r["SKU"]:r["基础市场"] for r in table(first/"逐款归属.csv") if r["战场数"]=="0"}
        if missing:
            fields = {m["name"]:m["fields"] for m in read(market)["base_markets"]}
            grouped = defaultdict(list)
            for row in table(first/"逐条购买依据.csv"):
                if row["SKU"] in missing:
                    grouped[row["SKU"]].append(row)
            decisions = read(first/"语义审阅工作单.json")
            for sku, base in sorted(missing.items()):
                doc = read(Path(review_binding["profiles"])/sku/"五维分析.json")
                decisions["paths"].extend(review_uncovered(grouped[sku], fields[base],doc,options["model"],
                                                           deepseek,work/"market-coverage-decisions"))
            routes = work/"market-reviewed-paths.json"
            write_state(routes,decisions)
            review_binding.update(reviewed_paths=str(routes),reviewed_paths_sha256=digest(routes))
            review_edition += "-" + digest(routes)[:12]
            review_binding["edition"] = review_edition
    write_state(binding,review_binding)
    run_json("tools/value_battlefields/battlefields.py","--profile",scoped,"--bindings",binding)
    binding=work/"battle-publish-bind.json"
    review=review_root/review_edition
    if options["market"].get("review_coverage") and read(review/"核对.json")["uncovered"]:
        missing = {row["SKU"] for row in table(review/"逐款归属.csv") if row["战场数"] == "0"}
        write_state(recovery_path, dict(signature=stamp, skus=sorted(priority|missing)))
        raise ValueError(f"战场仍有未覆盖型号，核对逐款归属与直接证据：{review}")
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


def published_predecessor(receipt_path, target, packages, series, brand, proof, configured=None):
    """Continue a partial multi-brand release from the exact verified batch for this brand."""
    if not receipt_path.is_file():
        return configured
    receipt = read(receipt_path)
    if (receipt["status"] != "verified" or not receipt.get("is_current")
            or (receipt["brain_id"], receipt["source"]) != (target["expected_brain_id"], target["source"])):
        raise ValueError("前次竞品回读与当前目标脑或来源不符")
    if receipt.get("package"):
        paths = [Path(receipt["package"]) / "manifest.json"]
    else:
        old_key = re.search(r"-([a-f0-9]{64})-batch-[a-f0-9]{64}$", receipt["entry"])
        paths = list(Path(packages).glob("*/" + old_key[1] + "/manifest.json")) if old_key else []
    if len(paths) != 1:
        raise ValueError("无法定位前次竞品回读所对应的归档")
    prior = read(paths[0])
    if fingerprint(prior) != receipt["manifest_sha256"] or prior["scope"]["brand"] != brand:
        raise ValueError("前次竞品回读与归档摘要或品牌不符")
    if not prior["version"].startswith(series):
        return configured
    if prior["approved_review_sha256"] == proof:
        return prior.get("previous")
    return prior["batch_key"]


def retained_policy(work, policy):
    """Reuse the prior verified scoring binding for a retained cohort."""
    if "criterion_binding" in policy or not (work / "retained-verify.json").is_file():
        return policy
    previous = Path(read(work / "retained.json")["previous"])
    if read(previous / "competitors-verify.json")["status"] != "verified":
        raise ValueError("上一批竞品回读未通过，不能继承关注点绑定")
    binding = read(previous / "competition-config.json").get("criterion_binding")
    return dict(policy, criterion_binding=binding) if binding else policy


def competition(work, profile, options):
    check_snapshot(options, "competition")
    shared=options["graph"]
    edition=shared["edition"]
    scope_path=work/"excel-scope.json"
    scope=read(scope_path)
    target = read(Path(shared["target"]))
    products=read(work/"inventory.json")["products"]
    brands=sorted({products[s]["brand"] for s in scope["anchors"]})
    criteria=work/"criteria-catalogue.json"
    cat=read(profile)
    market=work/"market-criteria.json"
    cfg=work/"competition-config.json"
    policy = retained_policy(work, options["competition"])
    write_state(cfg,dict(policy,category_code=cat["category_code"],project_id=cat["project_id"],
                           market_config=str(market),criteria_config=str(criteria),brand_groups=[brands]))
    review=read(work/"battle-review.json")
    reviews=dict(battlefields=review["path"],approved_battlefields_sha256=review["sha256"],
                 **{key:str(work/f"{key}-reviews"/edition) for key in ("audiences","scenes","tasks","criteria")})
    result={}
    rejected = read(Path(options["ranking_rejections"])) if options.get("ranking_rejections") else {}
    for pos,brand in enumerate(brands,1):
        key=f"brand-{pos}"
        folder=work/f"rank-{key}"
        bindings=work/f"rank-{key}-bind.json"
        extra = {}
        portfolio = options["competition"].get("decision_portfolio", {})
        if portfolio.get("original_claim_criteria") or portfolio.get("reviewed_claim_scopes"):
            extra["common_claim_binding"] = str(work / "claims-publish-bind.json")
        write_state(bindings,dict(brand=brand,output=str(folder),excel_scope=str(scope_path),facts=shared["facts"], **extra,
                                 profiles=str(work/cat["output"]),reviews=reviews))
        proc=subprocess.run([sys.executable,"-m","tools.sku_competition.competition","--config",str(cfg),"--bindings",str(bindings)],cwd=CODE)
        if proc.returncode not in (0,2):
            raise RuntimeError(f"Competitor calculation stopped for {brand}, exit {proc.returncode}")
        summary=read(folder/"运行摘要.json")
        result[brand]={k:summary[k] for k in ("anchors","candidates","statuses","below_minimum")}
        if proc.returncode==2:
            result[brand].update(status="blocked_by_competitor_coverage",written=0)
            continue
        if options["competition"].get("require_business_review_before_publish"):
            from acceptance import repair_competitor_ranking
            folder, refined = repair_competitor_ranking(
                work, folder, cfg, bindings, options["competition"].get("business_review_retries", 0),
                initial_rejected=rejected.get(brand))
            current = read(folder/"运行摘要.json")
            result[brand].update({k:current[k] for k in ("anchors","candidates","statuses","below_minimum")})
            if refined["status"] != "passed":
                result[brand].update(status="blocked_by_purchase_reasons", written=0,
                                     review=dict(refined, ranking=str(folder)))
                continue
        proof={name:digest(folder/name) for name in ("运行摘要.json","本品汇总.csv","逐款竞品全榜.csv")}
        if options["competition"].get("require_business_review_before_publish"):
            if refined["source_hashes"] != proof:
                raise ValueError("发布源文件与购买理由复核的版本不同")
        publish_binding=work/f"competitor-{key}-bind.json"
        receipt_path = work/f"competitor-{key}-verify.json"
        approved = fingerprint(proof)
        series = f"{edition}-{key}-"
        previous = published_predecessor(receipt_path, target, shared["packages"], series, brand, approved,
                                         options.get("previous_competitors", {}).get(brand))
        release = fingerprint([proof, previous])
        target_binding = dict(shared, edition=f"{series}{release[:12]}", brand=brand, top_n=10,
                              excel_scope=str(scope_path), review=str(folder), approved_review_sha256=approved)
        if previous:
            target_binding["previous"] = previous
        write_state(publish_binding, target_binding)
        receipt=publish(Path("tools/competitor_graph/competitor_graph.py"),profile,publish_binding,receipt_path)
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
