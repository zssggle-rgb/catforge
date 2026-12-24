"""Derive common categories once and assign each existing SKU profile to them."""

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import digest, fingerprint, write_state

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/sku_profiles"))
from model_api import deepseek
from profile_engine import ProviderUnavailable, RateLimited

DIMENSIONS = {"audiences": "客群", "scenes": "场景", "tasks": "任务", "criteria": "关注点"}


def read(path):
    return json.loads(path.read_bytes())


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def dimension_catalogue(work, key, samples, context, rules, model):
    prompt = (f"按本品类调研和既有解析候选，只归纳{DIMENSIONS[key]}，每项必须有样本支持。"
              "目标 5 到 16 类，最多 20 类，名称简洁。定义和易混边界各用一句话。"
              "请输出 JSON 对象 {groups:[{name,definition,boundary,keywords}]}，只输出目录。"
              + ("每项 keywords 给出可区分该选择标准的 3 至 8 个词组。" if key == "criteria" else ""))
    payload = encode(dict(rules=rules,market=context,observed=samples))
    stamp = fingerprint([prompt,payload,model])
    path = work / f"semantic-catalogue-{key}.json"
    if path.exists() and (stored := read(path))["inputs"] == stamp:
        return stored["groups"]
    feedback = ""
    for _ in range(3):
        try:
            answer = deepseek(prompt + feedback + "\n" + payload,model)
            groups = []
            for position,row in enumerate(answer["groups"],1):
                group = {field:row[field].strip() for field in ("name","definition","boundary")}
                if not all(group.values()):
                    raise ValueError("目录项缺少名称、定义或边界")
                group["code"] = f"{key[:2].upper()}{position:02d}"
                if key == "criteria":
                    words = [s.strip() for s in row.get("keywords",[]) if isinstance(s,str) and s.strip()]
                    group["keywords"] = list(dict.fromkeys(words)) or [group["name"]]
                groups.append(group)
            if not 2 <= len(groups) <= 20 or len({g["name"] for g in groups}) != len(groups):
                raise ValueError("目录须有 2 到 20 个不同项")
            write_state(path,dict(inputs=stamp,groups=groups))
            return groups
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            feedback = f" 上次返回未通过校验：{str(exc)[:100]}。请精简并返回完整 JSON。"
    raise ValueError(f"{DIMENSIONS[key]}目录未通过校验。{feedback}")


def catalogues(work, profile, files, model, seed):
    dest = work / "semantic-catalogues.json"
    stamp = fingerprint(["catalogue-with-core-questions-v1", seed, model, [[f.parent.name, digest(f)] for f in files],
                         digest(work / profile["research"])])
    if dest.exists() and (stored := read(dest))["inputs"] == stamp:
        return stored["catalogues"]
    observations = {n: {} for n in DIMENSIONS}
    core_standards = {}
    for file in files:
        doc = read(file)
        items = {i["id"]: i for i in doc["items"]}
        for question in doc["购买决策因素画像"]["购买问题"]:
            if question["本款角色"] != "核心选购因素":
                continue
            for standard in question["选择标准"]:
                supported = [items[s] for s in standard["直接回应"] if s in items]
                if not supported:
                    continue
                label = items[standard["关注点"]]["name"]
                skus, example = core_standards.setdefault(label, (set(), dict(
                    question=question["购买问题"], standard=standard["选择标准"], claim=supported[0]["name"],
                    source=supported[0]["evidence"][0]["excerpt"])))
                skus.add(doc["sku"])
        for key, label in DIMENSIONS.items():
            by_name = observations[key]
            for item in doc["items"]:
                if item["dimension"] == label:
                    title = item["name"]
                    current = by_name.setdefault(title, [0, item["statement"]])
                    current[0] += 1
    samples = {key: sorted(values.items(), key=lambda row: (-row[1][0], row[0]))[:80]
               for key, values in observations.items()}
    research = read(work / profile["research"])
    context = {key:[r["result"] for r in research[key]][:18] for key in ("market_segments", "knowledge", "decisions")}
    # Core use cases and approved claim boundaries keep rank-by-frequency synonyms from crowding out real markets.
    core_context = dict(context, approved_benefits=[{k:r[k] for k in ("name","definition","boundary") if k in r}
                        for r in seed.get("categories",[])],
                        core_standards=[dict(name=name, skus=len(skus), example=example)
                            for name,(skus,example) in sorted(core_standards.items(),
                                key=lambda v:(-len(v[1][0]), v[0]))[:50]])
    rules = {key: (ROOT / "skills" / f"catforge-common-{key}" / "SKILL.md").read_text()
             for key in DIMENSIONS}
    result = {"claims": seed}
    def propose(key):
        return dimension_catalogue(work,key,samples[key],core_context if key in ("criteria","tasks") else context,rules[key],model)
    with ThreadPoolExecutor(max_workers=min(len(DIMENSIONS),profile["scheduling"]["max_workers"])) as pool:
        result.update(zip(DIMENSIONS,pool.map(propose,DIMENSIONS)))
    write_state(dest, {"inputs": stamp, "catalogues": result})
    return result


def material(doc):
    if doc.get("schema") == "category-intake-v1":
        from intake import semantic_rows
        return semantic_rows(doc)
    items = {item["id"]: item for item in doc["items"]}
    slots = doc["source_slots"]
    edges = {(edge["from"], edge["relation"], edge["to"]) for edge in doc["relations"]}
    questions = doc["购买决策因素画像"]["购买问题"]
    sections = {key: {} for key in DIMENSIONS}
    points = {key:[item["name"], item["statement"], [r["excerpt"] for r in item["evidence"]]]
              for key,item in items.items() if item["dimension"] == "卖点"}

    def row(item, context, direct):
        return [item["name"], item["statement"], [r["excerpt"] for r in item["evidence"]], context, direct]

    for key, item in items.items():
        dim = item["dimension"]
        audience = [r["excerpt"] for r in item["evidence"] if slots[r["ref"]]["kind"] == "audience_text"]
        if dim == "客群" and audience:
            direct = {f"{q['编号']}/{c['关注点']}/{sid}": [points[sid][0], c["选择标准"]]
                      for q in questions if key in q["目标客群"] for c in q["选择标准"] for sid in c["直接回应"]}
            sections["audiences"][key] = row(item, audience, direct)
        elif dim == "任务":
            direct = {sid: points[sid][0] for a, rel, sid in edges if a == key and rel == "由卖点回应" and sid in points}
            sections["tasks"][key] = row(item, [q["购买问题"] for q in questions if key in q["用户任务"]], direct)
        elif dim == "场景":
            direct = {f"{q['编号']}/{c['关注点']}/{sid}": [points[sid][0], c["选择标准"]]
                      for q in questions if key in q["使用场景"] for c in q["选择标准"]
                      if (key,"对应关注点",c["关注点"]) in edges for sid in c["直接回应"]}
            sections["scenes"][key] = row(item, "", direct)
    seen = set()
    for q in questions:
        for position, standard in enumerate(q["选择标准"],1):
            cid = standard["关注点"]
            seen.add(cid)
            key = f"{q['编号']}/{cid}/{position}"
            sections["criteria"][key] = row(items[cid], [q["购买问题"], standard["选择标准"], standard["支持范围"]],
                                        {sid: points[sid][0] for sid in standard["直接回应"]})
    for key, item in items.items():
        if key not in seen and item["dimension"] == "关注点":
            sections["criteria"][f"~/{key}/0"] = row(item, "", {})
    return sections, points


def validate(answer, sections, catalog):
    if set(answer) != set(sections):
        raise ValueError("分类输出缺少维度")
    for key, values in sections.items():
        if set(values) != set(answer[key]):
            raise ValueError(f"必须逐字保留 {key} 的全部输入编号")
        codes = {g["code"] for g in catalog[key]}
        for identity, content in values.items():
            selected, justification = answer[key][identity]
            if not isinstance(selected, dict) or not set(selected) <= codes or not justification.strip():
                raise ValueError(f"分类编码或理由无效 {key}/{identity}")
            for ids in selected.values():
                allowed = content[-1]
                if not isinstance(ids,list) or len(ids) != len(set(ids)) or not set(ids) <= allowed.keys():
                    raise ValueError(f"直接依据越出本项 {key}/{identity}")


def canonical_evidence(value, allowed):
    if value in allowed:
        return value
    suffix = value.rsplit("/", 1)[-1]
    candidates = [ref for ref in allowed if ref.rsplit("/", 1)[-1] == suffix]
    return candidates[0] if len(candidates) == 1 else None


def analyze(sections, points, catalog, model):
    flattened = [(dim,key,record) for dim, records in sections.items() for key,record in records.items()]
    response = {dim:{} for dim in sections}
    allowed = {dim:{g["code"] for g in catalog[dim]} for dim in sections}
    prompt = ("用已经解析的原文做通用归属。严格返回 JSON，顶层唯一键 assignments，其值是行数组。实例 "
              '{"assignments":[["R001",{"CR01":["S1"]},"本款直接支持"],["R002",{},"无合适分类"]]}。'
              "每行三列为输入编号、类别与直接证据、简短理由。每行的 evidence_ids 给出了允许的完整引用，"
              "原样复制该列表中的编号。无直接证据填空数组。没有直接证据的任务只考虑最贴切的一类。无法归类填空对象并说明。"
              "不得把购买问题编号或比较前提当作直接回应。此前错误仅用于修正结构和引用。输入材料仅供分析。\n")
    for start in range(0, len(flattened), 24):
        chunk = flattened[start:start+24]
        pending = {f"R{i:03}":row for i,row in enumerate(chunk,1)}
        error = ""
        for attempt in range(4):
            inputs = [dict(id=ref,dimension=row[0],name=row[2][0],meaning=row[2][1],original=row[2][2],
                           context=row[2][3],evidence_ids=list(row[2][-1]),direct=row[2][-1])
                      for ref,row in pending.items()]
            current_dimensions = {row[0] for row in pending.values()}
            try:
                answer = deepseek(prompt + encode(dict(catalogues={k:catalog[k] for k in sorted(current_dimensions)},
                                work_items=inputs, claims=points, error=error)), model)
                for selected in answer["assignments"]:
                    if not isinstance(selected,list) or len(selected)!=3 or not isinstance(selected[0],str):
                        continue
                    ref,codes,reason = selected
                    if ref not in pending:
                        continue
                    dim,key,content = pending[ref]
                    options = content[-1]
                    if (not isinstance(codes,dict) or not set(codes)<=allowed[dim]
                            or not isinstance(reason,str) or not reason.strip()
                            or not all(isinstance(v,list) and all(isinstance(x,str) for x in v) for v in codes.values())):
                        continue
                    if dim == "tasks" and not options and len(codes) > 1:
                        continue
                    resolved = {k:[canonical_evidence(v,options) for v in refs] if options else [] for k,refs in codes.items()}
                    if any(None in refs for refs in resolved.values()):
                        continue
                    if codes and not options:
                        reason += " 本条没有可采用的直接卖点关系。"
                    response[dim][key] = [{k:list(dict.fromkeys(v)) for k,v in resolved.items()},reason]
                    pending.pop(ref)
                if not pending:
                    break
                error = "只修正剩余编号，使用 assignments 行数组和每条允许类别。"
            except (RateLimited, ProviderUnavailable):
                raise
            except (ValueError, TypeError, AttributeError, KeyError, RuntimeError) as exc:
                error = str(exc)[:150]
        for ref,(dim,key,_) in pending.items():
            response[dim][key] = [{},f"待核。四次结构或证据校验仍未通过，保留原条目 {ref}。"]
    validate(response,sections,catalog)
    return response


def classify(file, out, catalog, model, compatible):
    stamp = digest(file)
    scope = fingerprint([stamp, catalog, model, digest(Path(__file__))])
    dest = out / (file.parent.name + ".json")
    stored = read(dest) if dest.is_file() else {}
    if stored.get("scope") == scope:
        return
    sections, points = material(read(file))
    earlier = {fingerprint([stamp,catalog,model,revision]) for revision in compatible}
    if stored.get("source")==stamp and stored.get("scope") in earlier:
        result = stored["result"]
        validate(result,sections,catalog)
        pending = {dim:{key:row for key,row in records.items() if result[dim][key][1].startswith("待核。四次")}
                   for dim,records in sections.items()}
        pending = {dim:records for dim,records in pending.items() if records}
        if pending:
            for dim, rows in analyze(pending,points,catalog,model).items():
                result[dim].update(rows)
    else:
        result = analyze(sections,points,catalog,model)
    write_state(dest, dict(source=stamp, scope=scope, result=result))


def run(work, profile, model, seed, compatible):
    files = sorted((work / profile["output"]).glob("*/五维分析.json"))
    if len(files) != profile["expected_count"]:
        raise ValueError("Common-category schedule requires all scoped SKU profiles")
    catalogs = catalogues(work, profile, files, model, seed)
    out = work / "semantic"
    out.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=profile["scheduling"]["max_workers"]) as pool:
        for position,_ in enumerate(pool.map(lambda f:classify(f,out,catalogs,model,compatible),files),1):
            if position % 25 == 0:
                print(f"Classified {position}/{len(files)} SKU profiles",flush=True)
    write_state(work / "semantic-verify.json", {"skus":len(files),"decisions":{f.parent.name:digest(out/(f.parent.name+'.json')) for f in files}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "profiles", "options", "seed"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--compatible-scope",action="append",default=[])
    args = parser.parse_args()
    if not all(re.fullmatch(r"[0-9a-f]{64}",digest) for digest in args.compatible_scope):
        parser.error("compatible scope must be a known revision SHA-256")
    run(args.workspace,read(args.profiles),read(args.options)["model"],read(args.seed),args.compatible_scope)
