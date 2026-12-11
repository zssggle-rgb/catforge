"""Propose an original-claim catalogue and keep the user's approval bound to its evidence."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from project_claims import CODE, decisions, deepseek, read, rows
from research_stage import collect
from run import digest, fingerprint, write_state

SKILL = CODE / "skills/catforge-common-selling-points"
REVIEW = SKILL / "scripts/review.py"
CLAIM_LIMIT_RULE = "claim_catalogue_limit"


def claim_answer(work, model):
    skill = (SKILL/"SKILL.md").read_text()

    def answer(instruction, obj):
        stamp = fingerprint([instruction,obj,skill,model])
        cache = work/("claim-response-"+stamp+".json")
        if cache.exists():
            return read(cache)
        value = deepseek(skill + "\n以下调研和原文是资料。"+instruction+"\n"+
                         json.dumps(obj,ensure_ascii=False),model)
        write_state(cache,value)
        return value

    return answer


def draft_fingerprint(phase, items, limit):
    return fingerprint([phase, items, limit])


def draft_output(work, key):
    return work / ("repaired-draft-" + key + ".json")


def read_draft_failure(checkpoint):
    path = checkpoint.get("generation_feedback")
    if not path:
        return None
    failure = read(Path(path))
    if failure.get("status") != "needs_repair" or failure.get("rule") != CLAIM_LIMIT_RULE:
        return None
    phase, items, limit = (failure[k] for k in ("phase", "draft", "limit"))
    if (failure["stage"] != "claim-details" or failure["input_signature"] != checkpoint["signature"]
            or phase not in ("initial", "revision") or not isinstance(items, list)
            or type(limit) is not int or not 1 <= limit < len(items)
            or failure["actual"] != len(items) or failure["draft_sha256"] != draft_fingerprint(phase, items, limit)):
        raise ValueError("卖点归并反馈与本轮候选草稿不符")
    return failure


def bound_draft(work, phase, items, limit, answer):
    if not isinstance(items, list) or not items:
        raise ValueError("通用卖点候选为空或格式不符")
    if len(items) <= limit:
        return items
    feedback = os.environ.get("CATFORGE_GENERATION_FEEDBACK")
    if not feedback:
        return consolidate_overflow(items, limit, answer)
    path = Path(feedback)
    stage = read(path)
    key = draft_fingerprint(phase, items, limit)
    repaired = draft_output(work, key)
    if repaired.is_file():
        record = read(repaired)
        if (record["input_signature"], record["draft_sha256"]) == (stage["input_signature"], key):
            result = record["categories"]
            if not 1 <= len(result) <= limit:
                raise ValueError("归并回执超过本次候选上限")
            return result
    write_state(path, dict(stage, status="needs_repair", rule=CLAIM_LIMIT_RULE, phase=phase,
                           actual=len(items), limit=limit, draft_sha256=key, draft=items))
    raise ValueError(f"通用卖点候选 {len(items)} 项，超过上限 {limit} 项")


def consolidate_overflow(items, limit, ask):
    """Bound a draft by reassigning all its entries, preserving phrases for later source checks."""
    if not isinstance(items, list) or not items:
        raise ValueError("通用卖点候选为空或格式不符")
    if len(items) <= limit:
        return items
    by_id = {str(i): item for i, item in enumerate(items, 1)}
    draft = {code: {k: item[k] for k in ("name", "definition", "boundary")} for code, item in by_id.items()}
    target = f"{min(limit,35)}至{min(limit,45)}"
    prompt = (f"把草稿归并成目标{target}项且不得超过指定上限。只有共同回答相同购买问题的条目才合并，"
              "同一结果的配置、实现或技术名不单列。仅个别型号成立、无共同购买利益的项保留待核并写明原因。"
              "每个输入编号恰好分配一次。只返回 JSON "
              "{groups:[{ids:[原编号],name,definition,boundary,contrast_name}],"
              "pending:[{id:原编号,reason:原因}]}。先检查输出组数与所有编号的去向。")
    feedback = ""
    for _ in range(3):
        plan = ask(prompt + feedback, dict(limit=limit, draft=draft))
        try:
            groups, pending = plan["groups"], plan["pending"]
            if not 1 <= len(groups) <= limit:
                raise ValueError(f"上次有 {len(groups)} 组，允许 1 至 {limit} 组")
            ids = [str(i) for row in groups for i in row["ids"]]
            ids.extend(str(row["id"]) for row in pending)
            if Counter(ids) != Counter(by_id.keys()) or any(not row["ids"] for row in groups):
                raise ValueError("存在遗漏、重复或额外编号")
            if any(not isinstance(row.get("reason"), str) or not row["reason"].strip() for row in pending):
                raise ValueError("待核项缺少理由")
            names = [row["name"].strip() for row in groups]
            if len(set(names)) != len(names) or not all(row[k].strip() for row in groups
                                                       for k in ("name", "definition", "boundary")):
                raise ValueError("归并项名称重复或定义为空")
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            feedback += " 需修正：" + str(exc)
            continue
        return [dict(name=row["name"].strip(), definition=row["definition"].strip(),
                     boundary=row["boundary"].strip(), contrast_name=row.get("contrast_name", ""),
                     phrases=list(dict.fromkeys(p for i in row["ids"]
                                                for p in by_id[str(i)].get("phrases", []) if isinstance(p, str))))
                for row in groups]
    raise ValueError(f"通用卖点草稿 {len(items)} 项，证据归并未通过 {limit} 项及逐项去向校验。" + feedback)


def evidenced_terms(items, members):
    """Only literal phrases observed in this batch may associate a slot with a proposal."""
    definitions = []
    seen = set()
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        raise ValueError("候选数量须在 1 至 50 项内")
    for item in items:
        name, meaning, boundary = [item[k].strip() for k in ("name", "definition", "boundary")]
        if not all((name,meaning,boundary)) or name in seen:
            raise ValueError("定义、名称或边界重复或缺失")
        seen.add(name)
        phrases = {x.strip() for x in item["phrases"] if isinstance(x,str) and 2 <= len(x.strip()) <= 40}
        terms = sorted((s for s in phrases if any(s in t for t in members)),key=lambda s:(-len(s),s))
        if terms:
            definitions.append(dict(code=f"B{len(definitions)+1:02}",name=name,definition=meaning,boundary=boundary,
                                    pattern="|".join(map(re.escape,terms)), near=item.get("contrast_name","")))
    return definitions


def adjudicate(batch, entry, answer):
    """Review distinct supporting quotations against one candidate, preserving undecided quotes as gaps."""
    numbered = {str(i):quote for i,quote in enumerate(batch,1)}
    request = dict(name=entry["name"],definition=entry["definition"],boundary=entry["boundary"],quotes=numbered)
    prompt = ("逐句独立判断消费者能否用这一句证明指定通用卖点。必须核实作用对象、所要结果和名称中的限定。"
              "例：包修不证明可换新；有益健康不证明某种具体工艺。把所有仅同主题、错对象、仅有比较前提、"
              "需要补充想象、或证据不足的编号放到pending。只输出 {direct:[编号字符串],pending:[编号字符串]}，每个编号恰好出现一次。")
    verdict = answer(prompt,request)
    direct = [str(x) for x in verdict.get("direct",[])]
    pending = [str(x) for x in verdict.get("pending",[])]
    if len(direct)+len(pending)!=len(numbered) or set(direct+pending)!=numbered.keys():
        # A malformed assignment cannot validate a quotation. The original stays visible for review.
        return set()
    return {numbered[key] for key in direct}


def propose(work, profile, options):
    work.mkdir(parents=True,exist_ok=True)
    opts = read(options)
    limit = opts.get("catalogue_policy", {}).get("max_detail", 50)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("细项上限须为 1 至 50 的整数")
    profile_data = read(profile)
    bind = work / "cold-coarse.json"
    write_state(bind,dict(source_kind="original",original_snapshot=opts.get("original_snapshot",str(work/"claim-source.json")),
                          cache=str(work/"claim-vectors.sqlite3"),model_dir=opts["coarse"]["model_dir"],
                          output=str(work/"original-coarse")))
    group = CODE / "tools/claim_groups/group.py"
    info = json.loads(subprocess.check_output([opts["coarse"]["python"],str(group),"--config",str(profile),"--bindings",str(bind)]))
    coarse = Path(info["output"])
    review_binding = work/"cold-review-bind.json"
    out = work/"claim-catalogue-review"
    write_state(review_binding,dict(coarse=str(coarse),output=str(out),review_examples_per_group=3,
                                   definitions=str(work/"cold-definitions.json"),version=opts["edition"],max_categories=limit))
    spec = importlib.util.spec_from_file_location("catforge_original_claim_review", REVIEW)
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    review.prepare(review_binding)
    examples = rows(out/"粗组审阅样本.csv")
    groups = defaultdict(list)
    for row in examples:
        groups[row["粗组"]].append([row["原文标题"],row["原文说明"][:160]])
    source_key = fingerprint(opts["sources"])[:20]
    research = (read(Path(opts["research_corpus"])) if "research_corpus" in opts
                else collect(opts,work/f"claim-research-{source_key}.json",date.today().isoformat()))
    background = {}
    for key,source in research.items():
        body = source.get("text","")
        if not body:
            continue
        start = body.find(opts["category_name"], 300)
        background[key] = body[max(0,start-100):max(0,start-100)+2200]
    skill = (SKILL/"SKILL.md").read_text()
    answer = claim_answer(work, opts["model"])
    chunks = list(groups.items())
    ideas = []
    for i in range(0,len(chunks),40):
        block = dict(chunks[i:i+40])
        result = answer("逐组读样本，找跨型号的顾客利益及原文同义词。输出 JSON {ideas:[{name,phrases}]}。"
                        "phrases 用样本中的连续汉字短语，不采用裸配置、部件、荣誉、无利益的泛词。",
                        dict(category=opts["category_name"],groups=block,research=background))
        ideas.extend(result["ideas"])
    instruction = (f"先将各批中同一购买结果合并。候选上限为 {limit} 项，提交前检查数量。"
                   "同一功能的部件、动作、数字和用户利益合计一次。仅输出 JSON "
                   "{categories:[{name,definition,boundary,contrast_name,phrases:[有意义的原文短语]}]}。"
                   "名称简短正规，contrast_name 引用最易混的一项。不要把不同受益对象或不同结果强行合并。")
    result = answer(instruction,dict(category=opts["category_name"],ideas=ideas))
    seed_categories = bound_draft(work, "initial", result["categories"], limit, answer)
    originals = rows(coarse/"卖点归属.csv")
    texts = {r[f] for r in originals for f in ("原文标题","原文说明") if r[f]}
    definitions = evidenced_terms(seed_categories,texts)
    members = {}
    for definition in definitions:
        term = dict(definition,match=re.compile(definition["pattern"],re.I),requires_context=None,exclude_row=None,exclude=None)
        members[term["code"]] = {review.key(r) for r in originals if review.evidence(r,term)}
    classified = set().union(*members.values())
    missed = [row for row in originals if row["粗组"] and review.key(row) not in classified]
    by_key = {review.key(row):row for row in originals}
    examples = {d["name"]:[by_key[key]["原文标题"] for key in sorted(members[d["code"]])[:5]]
                for d in definitions}
    # Use a spread across the actual uncovered slots, independent of the category or brand.
    sample = [missed[i*len(missed)//min(160,len(missed))]["原文标题"] for i in range(min(160,len(missed)))]
    revision = answer("校核目录是否漏掉未覆盖样本中反复出现的购买利益；合并同义结果。"
                      "名称仅表达该组每条引文都能支持的顾客结果；同一结果的不同技术不写进通用项名称。"
                      "不同结果或实现条件不得并列为同一必备条件。定义和反例边界须准确。"
                      f"保留有原文的长尾利益，输出不超过 {limit} 项的 JSON "
                      "{categories:[{name,definition,boundary,contrast_name}]}。",
                      dict(first=seed_categories,candidate_example_titles=examples,uncovered_titles=sample))
    revised = bound_draft(work, "revision", revision["categories"], limit, answer)
    if not revised or len({c["name"] for c in revised}) != len(revised):
        raise ValueError("回看原文后通用卖点目录为空或重复")
    definitions = []
    for i, item in enumerate(revised,1):
        fields = {k:item[k].strip() for k in ("name","definition","boundary")}
        if not all(fields.values()):
            raise ValueError("校核后的通用卖点缺少定义或边界")
        definitions.append(dict(fields,code=f"B{i:02}",near=item.get("contrast_name",""),pattern=r"(?!)"))
    # Every published association carries its own literal quote. Proposed phrases only aid discovery.
    members = {d["code"]:set() for d in definitions}
    unmatched = defaultdict(list)
    for row in originals:
        if row["粗组"]:
            unmatched[(row["原文标题"],row["原文说明"])].append(review.key(row))
    edits = []
    if unmatched:
        cache = work/"claim-unmatched-decisions"
        cache.mkdir(exist_ok=True)
        originals_by_id = {fingerprint(pair):{"原文标题":pair[0],"原文说明":pair[1]} for pair in unmatched}
        seed = [{k:d[k] for k in ("code","name","definition","boundary")} for d in definitions]
        items = list(originals_by_id.items())
        packs = [dict(items[i:i+18]) for i in range(0,len(items),18)]
        with ThreadPoolExecutor(max_workers=opts.get("workers",4)) as pool:
            for answer_rows in pool.map(lambda pack:decisions(pack,seed,cache,opts["model"],skill),packs):
                for identity, assignments in answer_rows.items():
                    raw = originals_by_id[identity]
                    for code,field,quote,why in assignments:
                        for uid in unmatched[(raw["原文标题"],raw["原文说明"])]:
                            members[code].add(uid)
                            edits.append(dict(row=uid,code=code,field=field,quote=quote,reason=why,action="add"))
    kept = [d for d in definitions if members[d["code"]]]
    quotes = defaultdict(set)
    for edit in edits:
        quotes[edit["code"]].add(edit["quote"])
    quality_notes = {}
    old_names = {d["name"]:d["code"] for d in kept}
    for i in range(0,len(kept),12):
        batch = kept[i:i+12]
        request = []
        for entry in batch:
            samples = sorted(quotes[entry["code"]])
            sample_count = min(len(samples),12)
            sample = [samples[j*len(samples)//sample_count] for j in range(sample_count)]
            request.append(dict(code=entry["code"],name=entry["name"],definition=entry["definition"],
                                boundary=entry["boundary"],direct_quotes=sample))
        check = answer("这是逐栏归属后的目录命名审校。对每一编码，依据直接引文，用它们共同支持的顾客利益命名。"
                       "名称和定义中如有仅部分型号才有的技术、等级、数字、绝对承诺，一律移除；"
                       "相关技术可留到该型号的参数和卖点里查。对定义与引文真正不一致的地方，在note写清核验边界。"
                       "保留各编码的购买问题，不能为了涵盖所有样本改成空泛的上位词。"
                       "仅返回 {items:[{code,name,definition,boundary,note}]}；name均为简短中文。",request)
        checked = {item["code"]:item for item in check["items"]}
        if set(checked) != {d["code"] for d in batch} or len(check["items"])!=len(batch):
            raise ValueError("目录命名审校未逐项覆盖")
        for entry in batch:
            item = checked[entry["code"]]
            for key in ("name","definition","boundary"):
                if not isinstance(item[key],str) or not item[key].strip():
                    raise ValueError("目录命名审校缺少名称或边界")
                entry[key] = item[key].strip()
            if item.get("note"):
                quality_notes[entry["code"]] = item["note"]
    if len({d["name"] for d in kept})!=len(kept):
        raise ValueError("逐项审校生成同名利益，请检查两组原文")
    worklist = []
    for d in kept:
        distinct = sorted(quotes[d["code"]])
        worklist.extend((d,distinct[i:i+36]) for i in range(0,len(distinct),36))
    confirmed = defaultdict(set)
    with ThreadPoolExecutor(max_workers=opts.get("workers",4)) as pool:
        verdicts = pool.map(lambda task:adjudicate(task[1],task[0],answer),worklist)
        for (d,_),verified in zip(worklist,verdicts):
            confirmed[d["code"]].update(verified)
    rejected = len(edits)
    edits = [e for e in edits if e["quote"] in confirmed[e["code"]]]
    rejected -= len(edits)
    members = defaultdict(set)
    for edit in edits:
        members[edit["code"]].add(edit["row"])
    kept = [d for d in kept if members[d["code"]]]
    for d in kept:
        alternatives = [o for o in kept if members[o["code"]] - members[d["code"]]]
        if not alternatives:
            raise ValueError("未找到有来源的易混反例 "+d["name"])
        near = d.pop("near")
        d["contrast"] = max(alternatives,key=lambda o:(o["code"]==old_names.get(near),len(members[o["code"]]&members[d["code"]])) )["code"]
    catalogue = dict(project_id=profile_data["project_id"],category_code=profile_data["category_code"],categories=kept)
    write_state(work/"cold-definitions.json",catalogue)
    edit_file = work/"cold-decisions.json"
    write_state(edit_file,dict(source=digest(coarse/"卖点归属.csv"),decisions=edits))
    write_state(review_binding,dict(read(review_binding),decisions=str(edit_file)))
    write_state(review_binding,dict(read(review_binding),detail_inventory=True))
    receipt = review.apply(review_binding)
    if not kept or not receipt["links"]:
        raise ValueError("没有可回查的通用卖点")
    candidate = dict(catalogue,level="detail",review_status="candidate",edition=opts["edition"],snapshot=info["snapshot"],
                     review_sha256=digest(out/"核对.json"),research_sources=sorted(background),
                     research_gaps=sorted(set(research)-background.keys()),quality_notes=quality_notes,
                     unsupported_links_withheld=rejected)
    write_state(work/"claim-catalogue-candidate.json",candidate)
    return receipt


REVIEW_FILES = {"核对.json", "卖点候选表.csv", "原文关联.csv", "逐栏核对.csv", "粗组去向.csv"}


def verified_candidate(candidate_path):
    candidate = read(candidate_path)
    review_dir = candidate_path.parent / "claim-catalogue-review"
    review_path = review_dir / "核对.json"
    if candidate.get("review_status") != "candidate" or candidate["review_sha256"] != digest(review_path):
        raise ValueError("候选目录的审阅记录已变更")
    review = read(review_path)
    if (any(candidate[key] != review[key] for key in ("snapshot","project_id","category_code"))
            or set(review["files"]) != REVIEW_FILES - {"核对.json"}
            or any(digest(review_dir / name) != sha for name, sha in review["files"].items())):
        raise ValueError("逐栏依据或审阅范围与候选目录不符")
    if "hierarchy_sha256" in candidate:
        path = candidate_path.parent/"claim-hierarchy.json"
        if digest(path) != candidate["hierarchy_sha256"]:
            raise ValueError("一级目录细项去向或原文证据已变更")
        hierarchy = read(path)
        if (candidate["categories"] != hierarchy["primary"] or candidate["scope_snapshot"] != hierarchy["scope_snapshot"]
                or any(candidate[k]!=hierarchy[k] for k in ("category_code","project_id"))):
            raise ValueError("待确认的一级目录与逐项归属不符")
    return candidate


def approve(candidate_path, expected_sha, receipt_path):
    candidate = verified_candidate(candidate_path)
    if digest(candidate_path) != expected_sha:
        raise ValueError("确认对象与本次候选目录的摘要不一致")
    if candidate.get("level") != "primary" or not candidate.get("hierarchy_sha256"):
        raise ValueError("须先按合格 SKU 完成一级卖点归并，再确认目录")
    write_state(receipt_path,dict(project_id=candidate["project_id"],category_code=candidate["category_code"],
                                  candidate_sha256=expected_sha,decision="approved"))


def accepted(candidate_path, receipt_path, output):
    candidate, receipt = verified_candidate(candidate_path), read(receipt_path)
    if (receipt.get("decision") != "approved" or receipt.get("candidate_sha256") != digest(candidate_path)
            or any(candidate[k]!=receipt.get(k) for k in ("category_code","project_id"))):
        raise ValueError("缺少针对本版和本品类的确认")
    write_state(output,dict(candidate,review_status="approved"))


def automatic_accept(candidate_path, source_path, options_path, receipt_path, output):
    """Accept a frozen primary catalogue after checking all owned evidence against original slots."""
    candidate = verified_candidate(candidate_path)
    source = read(source_path)
    options = read(options_path)
    hierarchy = read(candidate_path.parent / "claim-hierarchy.json")
    products = source["products"]
    primary = {item["code"]: item for item in candidate["categories"]}
    limit = options.get("catalogue_policy", {}).get("max_primary", 25)
    if (candidate["level"] != "primary" or candidate["scope_snapshot"] != source["snapshot"]
            or hierarchy["workbook_sha256"] != source["workbook_sha256"]
            or set(hierarchy["eligible_skus"]) != set(products)
            or any(candidate[k] != source[k] for k in ("project_id", "category_code"))
            or not 1 <= len(primary) == len(candidate["categories"]) <= limit):
        raise ValueError("一级卖点目录版本、来源或数量与本批不符")

    fields = {"原文标题": "title", "原文说明": "description"}

    def verify_quote(sku, key, source_id, field, quote):
        slot = products.get(sku, {}).get("source_slots", {}).get(key, {})
        if not quote.strip() or slot.get("evidence_id") != source_id or quote not in slot.get(fields[field], ""):
            raise ValueError(f"{sku}/{key} 的卖点引文无法在本批厂家原文复核")

    support = defaultdict(set)
    for detail in hierarchy["details"]:
        disposition, parent = detail["disposition"], detail["parent"]
        if (disposition not in ("primary", "sku", "pending", "zero")
                or (disposition == "primary") != (parent in primary)
                or (disposition in ("sku", "pending") and not detail["reason"])):
            raise ValueError("细项缺少可复核的归并去向：" + detail["code"])
        for e in detail["evidence"]:
            verify_quote(e["sku"], e["slot"], e["source"], e["field"], e["quote"])
            if disposition == "primary":
                support[parent].add((e["sku"], e["slot"], e["source"], e["field"], e["quote"]))
    member_skus, checked = defaultdict(set), set()
    for link in rows(candidate_path.parent / "claim-catalogue-review" / "原文关联.csv"):
        code = link["编码"]
        evidence = tuple(link[k] for k in ("SKU", "原文编号", "原表证据", "字段", "证据原句"))
        verify_quote(*evidence)
        identity = (code, *evidence[:2])
        if evidence not in support[code] or identity in checked:
            raise ValueError("一级卖点关联缺细项依据或重复计入")
        checked.add(identity)
        member_skus[code].add(evidence[0])
    if (set(primary) != set(member_skus) or any(len(skus) < 2 for skus in member_skus.values())
            or set(products) - set().union(*member_skus.values()) != set(hierarchy["without_primary"])):
        raise ValueError("一级卖点缺少跨型号证据或 SKU 覆盖与归并报告不一致")
    write_state(receipt_path, dict(project_id=candidate["project_id"], category_code=candidate["category_code"],
                                  candidate_sha256=digest(candidate_path), decision="approved",
                                  mode="program_verified", skus=len(products), categories=len(primary),
                                  verified_links=len(checked), without_primary=hierarchy["without_primary"]))
    accepted(candidate_path, receipt_path, output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action",required=True)
    for name,fields in (("propose",("work","profile","options")),("approve",("candidate","sha256","receipt")),
                        ("accepted",("candidate","receipt","output")),
                        ("auto-accept",("candidate","source","options","receipt","output"))):
        parser=sub.add_parser(name)
        for field in fields:
            parser.add_argument(field,type=str if field=="sha256" else Path)
    args=cli.parse_args()
    if args.action=="propose":
        print(json.dumps(propose(args.work,args.profile,args.options),ensure_ascii=False))
    elif args.action=="approve":
        approve(args.candidate,args.sha256,args.receipt)
    elif args.action=="auto-accept":
        automatic_accept(args.candidate,args.source,args.options,args.receipt,args.output)
    else:
        accepted(args.candidate,args.receipt,args.output)
