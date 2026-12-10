"""Consolidate evidenced SKU claims into a category's primary purchasing benefits."""
import argparse
from collections import defaultdict
import importlib.util
import json
from pathlib import Path

from claim_catalogue import REVIEW, SKILL, verified_candidate
from project_claims import deepseek, read, rows
from run import digest, fingerprint, write_state


def meaning(detail):
    return fingerprint([detail[k] for k in ("name", "definition", "boundary")])


def validate_plan(plan, observed, limit):
    primary = plan["primary"]
    if not 0 < len(primary) <= limit <= 50:
        raise ValueError(f"一级目录含 {len(primary)} 项，上限 {limit}，须有至少一项")
    names, questions, assigned = set(), set(), []
    for item in primary:
        required = ("name", "question", "definition", "boundary")
        if not all(isinstance(item.get(k),str) and item[k].strip() for k in required):
            raise ValueError("一级项缺少购买问题、定义或边界")
        name, question = item["name"].strip(), item["question"].strip()
        if name in names or question in questions or not item["children"]:
            raise ValueError("一级名称或购买问题重复，或缺少细项")
        names.add(name)
        questions.add(question)
        assigned.extend(item["children"])
    for item in plan["features"]:
        if item["kind"] not in ("sku", "pending") or not item.get("reason"):
            raise ValueError("细项处置或原因缺失")
        assigned.append(item["child"])
    if len(assigned) != len(set(assigned)) or set(assigned) != set(observed):
        raise ValueError("所有有依据的细项必须有唯一去向")


def select_plan(details, quotes, policy, ask):
    active = {d["code"]: d for d in details if quotes.get(d["code"])}
    limit = policy.get("max_primary",25)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("一级卖点上限应为 1 到 50 的整数")
    inventory = {}
    for code,detail in active.items():
        examples = sorted({row["证据原句"] for row in quotes[code]})
        count = min(6,len(examples))
        inventory[code] = dict(code=code,name=detail["name"],definition=detail["definition"],boundary=detail["boundary"],
                               sku_count=len({r["SKU"] for r in quotes[code]}),
                               quotes=[examples[n*len(examples)//count] for n in range(count)])
    reference = policy.get("reference")
    if reference:
        # Match exact business meanings across runs, never a previous batch's local B code.
        current = {meaning(d):code for code,d in active.items()}
        primary = []
        for old in reference["primary"]:
            children = [current[child["meaning_sha256"]] for child in old["children"] if child["meaning_sha256"] in current]
            primary.append(dict(old,children=children))
        features = [dict(row,child=current[row["child"]["meaning_sha256"]]) for row in reference["features"]
                    if row["child"]["meaning_sha256"] in current]
        mapped = {c for row in primary for c in row["children"]} | {row["child"] for row in features}
        unknown = set(active)-mapped
        if unknown:
            targets = {row["name"]:row for row in primary}
            decisions = ask("从原句和购买问题复核新细项的去向。逐项返回 {matches:[{child:输入编码,target:准确的一级项名称或sku或pending,quote:直接引文,reason:归属原因}]}。"
                            "原句不足以支持已有一级项时保留SKU特征或待核。原文中的技术不能推广到整组。",
                            dict(primary=[{k:r[k] for k in ("name","question","definition","boundary")} for r in primary],
                                 details=[inventory[c] for c in sorted(unknown)]))
            matches = decisions["matches"]
            if len(matches)!=len(unknown) or {r["child"] for r in matches}!=unknown:
                raise ValueError("新增细项核验未逐项覆盖")
            for match in matches:
                child,target = match["child"],match["target"]
                if not match.get("reason") or target not in {*targets,"sku","pending"}:
                    raise ValueError("新增细项没有有效去向或判断依据")
                if target in targets:
                    if match.get("quote") not in inventory[child]["quotes"]:
                        raise ValueError("新增细项归入一级必须有可回查的引文")
                    targets[target]["children"].append(child)
                else:
                    features.append(dict(child=child,kind=target,reason=match["reason"]))
        plan = dict(primary=[r for r in primary if r["children"]],features=features)
    else:
        prompt = ("按共同购买问题归并一级卖点。同一结果的不同技术或用途放在细项，"
                  "对购买选择有不同影响的问题保留独立。名称限于引文共同支持的利益。"
                  "每个输入编码分配一次。只对个别型号有意义的利益保留为SKU特征；语义不明列待核。"
                  "返回 {primary:[{name,question,definition,boundary,children:[细项编码]}],"
                  "features:[{child:细项编码,kind:sku或pending,reason:原因}]}。")
        payload = dict(max_primary=limit,details=list(inventory.values()))
        initial = ask(prompt,payload)
        plan = ask(prompt+"独立复核上轮的类别。检验同益异技、同技异益、名称的限定与原句相符，修正后返回完整目录。",
                   dict(payload,proposal=initial))
        try:
            validate_plan(plan,active,limit)
        except (KeyError, TypeError, ValueError) as err:
            if limit < len(plan.get("primary",[])) <= 50:
                # Change only the explicitly justified groups; never discard the least frequent rows.
                adjustment = ask("请审查超限的一层目录。仅选择有业务理由的调整，返回 {moves:[{name:待调整的原一级名称,"
                                 "target:具有同一购买问题的保留项名称或sku,reason:为何同一购买问题或为何仅是局部机型特征}]}。"
                                 "选择不同的名称，目标不能也是被移动项。没有适当依据时返回空列表。",
                                 dict(payload,proposal=plan,validation=str(err),minimum_reduction=len(plan["primary"])-limit))
                moves = {m["name"]:m for m in adjustment["moves"]}
                groups = {g["name"]:dict(g,children=list(g["children"])) for g in plan["primary"]}
                extras = list(plan["features"])
                for name,move in moves.items():
                    target = move["target"]
                    if name not in groups or target not in (set(groups)-set(moves))|{"sku"} or not move["reason"]:
                        raise ValueError("超限目录须有可解释的归并去向")
                    if target=="sku":
                        extras.extend(dict(child=c,kind="sku",reason=move["reason"]) for c in groups[name]["children"])
                    else:
                        groups[target]["children"].extend(groups[name]["children"])
                plan=dict(primary=[g for name,g in groups.items() if name not in moves],features=extras)
            else:
                plan = ask(prompt+"修复验收不通过的条目，返回完整方案。",dict(payload,proposal=plan,validation=str(err)))
    validate_plan(plan,active,limit)
    primary, features = [], list(plan["features"])
    for group in plan["primary"]:
        supporting_skus = {row["SKU"] for child in group["children"] for row in quotes[child]}
        if len(supporting_skus) >= 2:
            primary.append(group)
        else:
            features.extend(dict(child=child, kind="sku", reason="本批引文只支撑一款型号，保留为 SKU 特征。")
                            for child in group["children"])
    adjusted = dict(primary=primary, features=features)
    validate_plan(adjusted,active,limit)
    return adjusted


def project(work, draft_path, source_path, options):
    work.mkdir(parents=True,exist_ok=True)
    draft = verified_candidate(draft_path)
    if draft.get("level") == "primary":
        raise ValueError("应从原文细项目录起算")
    scope = read(source_path)
    if scope["snapshot"] != fingerprint({k:v for k,v in scope.items() if k!="snapshot"}):
        raise ValueError("合格原文快照摘要不符")
    identity = {k:draft[k] for k in ("category_code","project_id")}
    if any(scope[k]!=v for k,v in identity.items()):
        raise ValueError("细项目录与合格原文品类不符")
    source_dir = draft_path.parent
    folder = source_dir/"claim-catalogue-review"
    products = scope["products"]
    slots = {(sku,key):(p["brand"],p["model"],s["evidence_id"],s["title"],s["description"])
             for sku,p in products.items() for key,s in p["source_slots"].items() if s["kind"]=="selling_point"}
    old_slots = {(r["SKU"],r["条目"]):tuple(r[k] for k in ("品牌","型号","原表证据","原文标题","原文说明"))
                 for r in rows(folder/"逐栏核对.csv") if r["SKU"] in products}
    if not slots or slots != old_slots:
        raise ValueError("当前原文、型号或原表行发生变化，请用新批次重新核对细项")
    quotes = defaultdict(list)
    for row in rows(folder/"原文关联.csv"):
        if row["SKU"] in products:
            quotes[row["编码"]].append(row)
    policy = options.get("catalogue_policy",{})
    if "reference" in policy and any(policy["reference"].get(k)!=v for k,v in identity.items()):
        raise ValueError("参考目录属于另一项目或品类")
    def ask(instruction,payload):
        skill = (SKILL/"SKILL.md").read_text()
        stamp = fingerprint([skill,instruction,payload,options["model"]])
        cache = work/("claim-level-response-"+stamp+".json")
        if not cache.exists():
            write_state(cache,deepseek(skill+"\n"+instruction+"\n"+json.dumps(payload,ensure_ascii=False),options["model"]))
        return read(cache)

    plan = select_plan(draft["categories"],quotes,policy,ask)
    parents, members, edits = [], {}, {}
    owners = {}
    for row in plan["primary"]:
        code = "CB-"+fingerprint([identity,row["name"]])[:16]
        parent = {k:row[k] for k in ("name","definition","question","boundary")}
        parents.append(dict(parent,code=code,pattern="(?!)"))
        members[code] = set()
        for child in row["children"]:
            owners[child] = code
            for link in quotes[child]:
                uid = link["SKU"]+"/"+link["原文编号"]
                members[code].add(uid)
                # Native graph has one edge per original slot and benefit. All child quotes remain in the audit.
                edits.setdefault((code,uid),dict(row=uid,code=code,field=link["字段"],quote=link["证据原句"],
                                                  reason=link["判据"],action="add"))
        if len({uid.split("/")[0] for uid in members[code]}) < 2:
            raise ValueError("一级通用卖点缺少跨型号依据："+row["name"])
    for parent in parents:
        code = parent["code"]
        choices = [p for p in parents if members[p["code"]]-members[code]]
        if not choices:
            raise ValueError("一级卖点缺少可回查的独立反例："+parent["name"])
        parent["contrast"] = max(choices,key=lambda p:len(members[p["code"]]&members[code]))["code"]
    feature = {v["child"]:v for v in plan["features"]}
    details = []
    for item in draft["categories"]:
        code = item["code"]
        support = [dict(sku=r["SKU"],slot=r["原文编号"],source=r["原表证据"],field=r["字段"],quote=r["证据原句"]) for r in quotes[code]]
        kind = "primary" if code in owners else feature.get(code,{}).get("kind","zero")
        details.append(dict(code=code,name=item["name"],definition=item["definition"],boundary=item["boundary"],
                            disposition=kind,parent=owners.get(code),reason=feature.get(code,{}).get("reason"),
                            sku_count=len({r["sku"] for r in support}),evidence=support))
    audit = dict(**identity,scope_snapshot=scope["snapshot"],workbook_sha256=scope["workbook_sha256"],
                 eligible_skus=sorted(products),detail_candidate_sha256=digest(draft_path),policy_sha256=fingerprint(policy),
                 max_primary=policy.get("max_primary",25),primary=parents,details=details,
                 without_primary=sorted(set(products)-{uid.split("/")[0] for group in members.values() for uid in group}))
    audit_path = work/"claim-hierarchy.json"
    write_state(audit_path,audit)
    definitions = work/"primary-definitions.json"
    write_state(definitions,dict(**identity,categories=parents))
    old_binding = read(source_dir/"cold-review-bind.json")
    coarse = (source_dir/old_binding["coarse"]).resolve()
    if digest(coarse/"卖点归属.csv")!=read(folder/"核对.json")["source_sha256"]:
        raise ValueError("粗组原文与已核细项批次不符")
    instances = work/"primary-decisions.json"
    write_state(instances,dict(source=digest(coarse/"卖点归属.csv"),decisions=list(edits.values())))
    binding = work/"primary-review-bind.json"
    out = work/"claim-catalogue-review"
    write_state(binding,dict(coarse=str(coarse),definitions=str(definitions),decisions=str(instances),output=str(out),
                             version=options["edition"],max_categories=audit["max_primary"],eligible_skus=sorted(products)))
    spec = importlib.util.spec_from_file_location("primary_claim_review",REVIEW)
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    receipt = review.apply(binding)
    candidate = dict(draft,categories=parents,level="primary",edition=options["edition"],review_status="candidate",
                     review_sha256=digest(out/"核对.json"),hierarchy_sha256=digest(audit_path),scope_snapshot=scope["snapshot"])
    write_state(work/"claim-catalogue-candidate.json",candidate)
    return receipt


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("work","draft","source","options"):
        cli.add_argument(name,type=Path)
    args = cli.parse_args()
    print(json.dumps(project(args.work,args.draft,args.source,read(args.options)),ensure_ascii=False))
