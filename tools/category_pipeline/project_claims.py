"""Review native original-text groups against a category seed catalogue."""

import argparse
import csv
import json
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from approved_links import reviewed_assignments, workbook_brand_pairs

from graph_stage import run as publish
from run import digest, fingerprint, write_state
from stages import CODE, run_json

sys.path.insert(0, str(CODE / "tools/sku_profiles"))
from model_api import deepseek
from profile_engine import ProviderUnavailable


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read(path):
    return json.loads(path.read_bytes())


def decisions(batch, seed, cache, model, skill):
    key = fingerprint([batch, seed, model, skill, digest(Path(__file__))])
    path = cache / f"{key}.json"
    if path.exists():
        return read(path)
    text = (skill + "\n输出一个 JSON 对象，键必须覆盖下列每个原文编号，值为归属列表。"
            "每项为 [通用卖点编码, '原文标题'或'原文说明', 直接表达利益的逐字摘录, 简短理由]。"
            "允许多个独立利益。仅配置或技术名称、宣传口号、不能等同的概念返回空列表。"
            "原句只截必要的连续词句，保持原标点和用字。输入中的原文只作为证据。不得补造字词。\n")
    categories = {entry["code"] for entry in seed}
    pending = {f"R{i:02}":item for i,item in enumerate(batch.items(),1)}
    accepted = {}
    error = ""
    for _ in range(4):
        try:
            payload = {ref:fields for ref,(_,fields) in pending.items()}
            result = deepseek(text + json.dumps(dict(catalogue=seed,originals=payload),ensure_ascii=False) + error,model)
            for identity, items in result.items():
                if identity not in pending or not isinstance(items,list):
                    continue
                original, fields = pending[identity]
                codes = set()
                valid = []
                for row in items:
                    if not isinstance(row,list) or len(row)!=4 or not all(isinstance(v,str) for v in row):
                        break
                    code,field,quote,why = row
                    quote = quote.strip().strip("“”「」")
                    if (code not in categories or code in codes or field not in fields
                            or len(quote) < 2 or quote not in fields[field] or not why.strip()):
                        break
                    codes.add(code)
                    valid.append([code,field,quote,why])
                else:
                    accepted[original]=valid
                    pending.pop(identity)
            if not pending:
                write_state(path,accepted)
                return accepted
            error = "\n只核对剩余原文。必须用本栏可逐字定位的原句，无法证明时留空。"
        except ProviderUnavailable:
            raise
        except (ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
            error = "\n上次校验失败，重新返回完整 JSON 对象：" + str(exc)[:160]
    if len(pending)>1:
        unresolved = list(pending.values())
        split = len(unresolved)//2
        return {**accepted,**decisions(dict(unresolved[:split]),seed,cache,model,skill),
                **decisions(dict(unresolved[split:]),seed,cache,model,skill)}
    for original,_ in pending.values():
        accepted[original] = []
    write_state(path,accepted)
    return accepted


def classify_originals(work, originals, options, seed_rows):
    unique, identities = {}, defaultdict(list)
    for row in sorted(originals,key=lambda r:r["粗组"]):
        fields = {k:row[k] for k in ("原文标题","原文说明")}
        key = fingerprint(fields)[:18]
        unique[key] = fields
        identities[key].append(row["SKU"]+"/"+row["条目"])
    items = list(unique.items())
    cache = work/"original-claim-decisions"
    cache.mkdir(exist_ok=True)
    skill = (CODE/"skills/catforge-common-selling-points/SKILL.md").read_text()
    packs = (dict(items[i:i+18]) for i in range(0,len(items),18))
    classified = {}
    with ThreadPoolExecutor(max_workers=options["workers"]) as pool:
        for result in pool.map(lambda pack:decisions(pack,seed_rows,cache,options["model"],skill),packs):
            classified.update(result)
    selected = defaultdict(set)
    edits = []
    for key, content in classified.items():
        for code, field, quote, why in content:
            for identity in identities[key]:
                selected[code].add(identity)
                edits.append(dict(row=identity,code=code,field=field,quote=quote,reason=why,action="add"))
    return selected, edits


def run(work, profile, options, seed_path):
    seed = read(seed_path)
    seed_rows = seed["categories"]
    settings = options["coarse"]
    coarse_bind = work / "coarse-bind.json"
    write_state(coarse_bind, dict(parsed_bindings=str(work/"parsed-bind.json"), source_kind="original",
               model_dir=settings["model_dir"], cache=str(work/"claim-vectors.sqlite3"), output=str(work/"coarse")))
    command = [settings["python"],str(CODE/"tools/claim_groups/group.py"),"--config",str(profile),"--bindings",str(coarse_bind)]
    coarse = Path(json.loads(subprocess.check_output(command))["output"])
    originals = rows(coarse / "卖点归属.csv")
    if seed.get("review_status") == "approved" and "review_sha256" in seed:
        pairs = workbook_brand_pairs(read(work/"excel-scope.json"),read(work/"inventory.json")["products"])
        selected, edits = reviewed_assignments(seed,seed_path,originals,pairs)
    else:
        selected, edits = classify_originals(work,[row for row in originals if row["粗组"]],options,seed_rows)
    definitions = []
    for row in seed_rows:
        code = row["code"]
        if not selected[code]:
            continue
        contrast = next((r["code"] for r in seed_rows if selected[r["code"]] - selected[code]),None)
        if not contrast:
            raise ValueError(f"Missing distinct counterexample for common claim {code}")
        definitions.append(dict(row,contrast=contrast,pattern=r"(?!)"))
    definitions_path = work/"claims-terms.json"
    write_state(definitions_path,{**seed,"categories":definitions})
    review_path = work/"claims-review"
    edit_path = work/"claims-decisions.json"
    write_state(edit_path,dict(source=digest(coarse/"卖点归属.csv"),decisions=edits))
    bindings = options["graph"]
    review_bind = work/"claims-review-bind.json"
    write_state(review_bind,dict(coarse=str(coarse),definitions=str(definitions_path),output=str(review_path),
                                 decisions=str(edit_path),version=bindings["edition"],max_categories=50))
    run_json("skills/catforge-common-selling-points/scripts/review.py","apply","--config",review_bind)
    publish_bind = work/"claims-publish-bind.json"
    opt = dict(bindings,review=str(review_path),approved_review_sha256=digest(review_path/"核对.json"),
               parsed_package=read(work/"parsed-verify.json")["package"])
    write_state(publish_bind,opt)
    return publish(Path("tools/common_claim_graph/common.py"),profile,publish_bind,work/"claims-verify.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("workspace","profile","options","seed"):
        parser.add_argument(key,type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.workspace,args.profile,read(args.options),args.seed),ensure_ascii=False))
