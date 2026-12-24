"""Rebind a reviewed Excel cohort after excluding unresolved external SKUs."""

import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from stages import CODE, load_config, freeze
from run import digest, fingerprint, write_state
from scope import read_rosters

sys.path[:0] = [str(CODE / "tools/category_research"), str(CODE / "tools/sku_profiles")]
from analysis import require
from audit import read_verified_sku
from inventory import summarize
from prices import bind
from research import render
from semantic import DIMENSIONS, material, validate


def read(path):
    return json.loads(path.read_bytes())


def jsonl(path):
    with path.open("rb") as stream:
        for raw in stream:
            yield json.loads(raw), raw


def evidence_exclusions(report, source_check, scope, requested):
    require(report["checks"]["readback"] == "passed", "原批缺实际图谱回读")
    failures = defaultdict(list)
    for row in report["business"]["flagged"]:
        if row["status"] != "pass" and row["object"].startswith("sku/"):
            failures[row["object"].split("/", 1)[1]].append(row)
    requested = set(requested)
    require(requested and requested <= set(scope["candidates"]) & failures.keys(),
            "待核只允许包含 Excel 机型池中已发现问题的外牌")
    require(source_check["status"] == "verified" and requested <= source_check["skus"].keys(),
            "待核型号缺源表最新回查")
    result = {}
    for sku in sorted(requested):
        check = source_check["skus"][sku]
        require(check["archived"] == check["current"] and check["attributes_matched"] == 1,
                f"{sku} 的资料已更新，应先按新资料复验")
        unknown = (None, "", "-", "—")
        require(all(left == right or (left in unknown and right in unknown)
                    for left, right in check.get("category_attributes_changed", {}).values()),
                f"{sku} 的属性有新数据，应先按新资料复验")
        result[sku] = dict(status="待核", basis="原厂家资料和属性表存在未解决的冲突或引用问题",
                           source_check=check, findings=failures[sku])
    return result


def materialize_subset(archive, source_config, work, keep, edition, target):
    manifest = read(archive / "facts/manifest.json")
    original_cfg, _ = load_config(source_config)
    overlay = read(source_config)
    rows = overlay["sku_scope"]["manufacturer_rows"]
    require(keep <= rows.keys() and not original_cfg["category"]["price_labels"], "快照不是逐款核准范围")
    overlay.update(extends=str(source_config.parent / overlay["extends"]), batch_version=edition,
                   graph_model=str(source_config.parent / original_cfg["graph_model"]))
    overlay["sku_scope"]["manufacturer_rows"] = {s: rows[s] for s in sorted(keep)}
    overlay["publish"]["expected_target_name"] = target
    config = work / "fact-config.json"
    write_state(config, overlay)
    cfg, _ = load_config(config)
    core, prices = archive / "core.jsonl", archive / "prices.jsonl"
    require(digest(core) == manifest["source_sha256"] and digest(prices) == manifest["price_source_sha256"],
            "恢复输入与原事实批次摘要不符")
    with (work / "core.jsonl").open("wb") as out:
        for row, raw in jsonl(core):
            field = cfg["inputs"][row["input"]].get("sku_field", cfg["field_groups"]["retail"]["sku"])
            if row["row"][field] in keep:
                out.write(raw)
    with (work / "prices.jsonl").open("wb") as out:
        field = cfg["field_groups"]["price"]["sku"]
        for row, raw in jsonl(prices):
            if "complete" in row:
                require(row["binding"] == bind(original_cfg, rows), "原价控范围摘要不符")
                out.write(json.dumps(dict(row, binding=bind(cfg, keep))).encode() + b"\n")
            elif row["row"][field] in keep:
                out.write(raw)
    path = work / "facts"
    if not path.is_dir():
        freeze(config, work / "core.jsonl", work / "prices.jsonl", path)
    result = read(path / "manifest.json")
    require(result["source_sha256"] == digest(work / "core.jsonl")
            and result["price_source_sha256"] == digest(work / "prices.jsonl"), "子集事实摘要不符")
    return config, result


def refresh_research(archive, work, settings, inventory, manifest, excluded, edition):
    report = read(archive / "research/市场研究.json")
    mapping = read(archive / "interpretation.json")
    require(mapping["research_sha256"] == fingerprint(report), "研究与原始解释摘要不符")
    before = report["scope"]["snapshot"]
    scope = report["scope"]
    scope.update(snapshot=inventory["snapshot"], version=edition, fact_nodes=manifest["nodes"])
    prior_run = report["run_id"]
    report["run_id"] = fingerprint([prior_run, inventory["snapshot"], sorted(excluded)])
    for s in report["sources"]:
        if s["location"] == "fact-pack:" + before:
            s.update(location="fact-pack:" + inventory["snapshot"],
                     method="已审原始事实子集，按源行及 SKU 核验")
    for row in report["field_review"]:
        values = inventory["field_counts"].get(row["field"], {})
        seen = sum(values.values())
        row.update(observed_skus=seen, raw_examples=list(values)[:6])
        row["result"] = re.sub(r"本批有值 [0-9]+/[0-9]+.*", "", row["result"]).strip()
        row["result"] += f" 本批有值 {seen}/{len(inventory['products'])}，示例：" + ("、".join(map(str, list(values)[:6])) or "无")
    for section, content in report.items():
        if not isinstance(content, list):
            continue
        for row in content:
            if not isinstance(row, dict) or "id" not in row:
                continue
            ident = row["id"]
            spec = mapping["records"].get(ident, {})
            statements = spec.get("statements", [])
            spec["statements"] = [s for s in statements if not set(s.get("skus", ())) & excluded] if statements else []
            if statements and not spec["statements"]:
                spec["skip"] = "原样本未纳入本批"
            for ref in row.get("evidence_refs", ()):
                ref["locator"] = ref["locator"].replace(before, inventory["snapshot"])
            if section == "competitive_references":
                for example in row["models"]:
                    if example.get("sku") in excluded:
                        example.pop("sku")
                        example["match_status"] = "本批未匹配"
            benchmark = row.get("benchmark")
            if benchmark and any(s["sku"] in excluded for s in benchmark.get("samples", ())):
                benchmark.pop("samples")
                benchmark["gap"] = "原样本未纳入本批"
            if section == "brand_classifications" and row.get("brand"):
                count = inventory["brand_roster"].get(row["brand"], 0)
                row["roster_count"] = count
                row["title"] = f"{row['brand']} · {count}款"
                if row["kind"] == "本批事实" or all(ref["source_id"] == "F01" for ref in row["evidence_refs"]):
                    row["result"] = row["title"] + "，按本批登记品牌统计。"
                    for statement in spec["statements"]:
                        if statement["origin"] == "fact":
                            statement["text"] = row["result"]
            if section == "market_segments" and settings.get("shape_field") and any(
                    s["key"] == "sample" and s["origin"] == "fact" for s in spec["statements"]):
                counts = inventory["field_counts"][settings["shape_field"]]
                sample = "本批形态数为 " + "、".join(f"{k} {v} 款" for k, v in sorted(counts.items()))
                row["result"] = row["result"].split("本批形态数为")[0] + sample + "。"
                for statement in spec["statements"]:
                    if statement["key"] == "sample":
                        statement["text"] = sample
            if section == "sample_checks":
                stat = next((s for s in inventory["weekly"] if all(s[k] == row[k]
                            for k in ("period", "axis", "value"))), None)
                require(stat, f"{ident} 本批证据缺少原周零售统计口径")
                row.update(stat, result=f"{stat['models']} 款，成交 {stat['units']} 台，同口径加权均价 {stat['mean']} 元。")
            if section == "sample_comparisons":
                band = next(s for s in inventory["price_bands"] if s["id"] == row["band_id"]
                            and s["period"] == row["sample"]["period"])
                row.update(sample=band, result=row["title"] + "，样本销额占比为 "
                           + "、".join(str(v) for v in band["shares_pct"]) + "%。")
                row["scope_difference"] = f"全国观察期沿用原报告。本批 {band['sku_count']} 款用 {band['period']} 线上成交数据计算。"
    dest = work / "research"
    dest.mkdir(exist_ok=True)
    for name, doc in render(report).items():
        (dest / name).write_text(doc, encoding="utf-8")
    idx = archive / "research/逐款原文索引.jsonl"
    with (dest / idx.name).open("wb") as out:
        for row, raw in jsonl(idx):
            if row["sku"] not in excluded:
                out.write(raw)
    mapping.update(run_id=report["run_id"], research_sha256=fingerprint(report), edition=edition, previous=None,
                   mentions=[r for r in mapping["mentions"] if r["sku"] not in excluded])
    write_state(work / "industry-interpretation.json", mapping)
    return report


def copy_profiles(archive, work, inventory, report, config, catalogues, edition):
    before = archive / "profiles"
    after = work / "profiles"
    after.mkdir(exist_ok=True)
    (work / "semantic").mkdir(exist_ok=True)
    old = read(before / "运行清单.json")
    products = inventory["products"]
    new = dict(old, sku_order=sorted(products), snapshot=inventory["snapshot"],
               input_sha256=fingerprint(products), research_sha256=fingerprint(report),
               previous_profile_manifest=digest(before / "运行清单.json"))
    terms = {r["id"]:r for r in report["knowledge"]}
    sealed, reusable = {}, {}
    for sku in sorted(products):
        doc, rec, _ = read_verified_sku(before / sku, sku, products[sku], config, old)
        before_hash = rec["original_sha256"]
        doc.update(fact_snapshot=new["snapshot"], industry_research_id=report["run_id"],
                   industry_version=report["scope"]["version"], version=edition,
                   industry_knowledge={k:terms[k] for k in doc["industry_knowledge"]})
        target = after / sku
        target.mkdir(exist_ok=True)
        output = target / "五维分析.json"
        write_state(output, doc)
        proof = digest(output)
        write_state(target / "执行记录.json", dict(rec, original_sha256=proof,
                    output=str(output), reused_profile_sha256=before_hash))
        read_verified_sku(target, sku, products[sku], config, new)
        sem = read(archive / "semantic" / f"{sku}.json")
        require(sem["source"] == before_hash, f"{sku} 语义归属与原画像不符")
        validate(sem["result"], material(doc)[0], catalogues)
        dest = work / "semantic" / f"{sku}.json"
        write_state(dest, dict(sem, source=proof))
        sealed[sku] = digest(dest)
        reusable[sku] = before_hash
    write_state(after / "运行清单.json", new)
    write_state(work / "semantic-verify.json", dict(skus=len(sealed), decisions=sealed))
    write_state(work / "profile-reuse.json", dict(status="verified", regenerated=0, reused=reusable))


def csv_read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def claims_review(archive, work, previous, keep, snapshot, edition):
    source = archive / "claims-review"
    target = work / "claims-review"
    target.mkdir(exist_ok=True)
    receipt = read(source / "核对.json")
    require(digest(source / "核对.json") == read(previous / "claims-restore-bind.json")["approved_review_sha256"],
            "原卖点审阅摘要不符")
    tables = {}
    for name, checksum in receipt["files"].items():
        path = source / name
        require(digest(path) == checksum, f"原卖点审阅文件变更 {name}")
        fields, rows = csv_read(path)
        tables[name] = fields, [r for r in rows if "SKU" not in r or r["SKU"] in keep]
    links = tables["原文关联.csv"][1]
    slots = tables["逐栏核对.csv"][1]
    grouped = defaultdict(list)
    for row in links:
        grouped[row["编码"]].append(row)
    definitions = tables["卖点候选表.csv"][1]
    definitions[:] = [r for r in definitions if r["编码"] in grouped]
    by_name = {r["通用卖点"]:r["编码"] for r in definitions}
    prior_skus = {r["SKU"] for r in csv_read(source / "逐栏核对.csv")[1]}
    dropped = prior_skus - keep
    for row in definitions:
        assigned = grouped[row["编码"]]
        row.update(关联原文数=len(assigned), SKU数=len({r["SKU"] for r in assigned}),
                   来源粗组数=len({r["粗组"] for r in assigned}))
        sample = min(assigned, key=lambda r:(r["SKU"],r["原文编号"]))
        row["代表例子"] = sample["型号"] + "：" + sample["证据原句"]
        if any(sku in row["易混反例"] for sku in dropped):
            alternatives = grouped.get(by_name.get(row["反例所属"]), ())
            if alternatives:
                counterexample = min(alternatives, key=lambda r:(r["SKU"],r["原文编号"]))
                row["易混反例"] = counterexample["型号"] + "：" + counterexample["证据原句"]
            else:
                row["易混反例"] = "对照类别：" + row["反例所属"]
    by_group = defaultdict(list)
    for row in slots:
        by_group[row["粗组"]].append(row)
        if row["对比SKU"] and row["对比SKU"] not in keep:
            for key in ("对比SKU","对比条目","对比相似度"):
                row[key] = ""
    groups = tables["粗组去向.csv"][1]
    groups[:] = [r for r in groups if r["粗组"] in by_group]
    for row in groups:
        row["原文栏数"] = len(by_group[row["粗组"]])
    for name, (fields, rows) in tables.items():
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        file = target / name
        file.write_bytes(output.getvalue().encode("utf-8-sig"))
        receipt["files"][name] = digest(file)
    statuses = Counter(r["状态"] for r in slots)
    receipt.update(snapshot=snapshot, version=edition, skus=len(keep), slots=len(slots), categories=len(definitions),
                   links=len(links), unlinked=len(slots)-statuses["有原文关联"], statuses=statuses, groups=len(groups),
                   distribution=Counter(int(r["归入项数"]) for r in slots),
                   retained_from=digest(source / "核对.json"))
    write_state(target / "核对.json", receipt)
    return set(grouped)


def prepare(settings):
    work, archive, previous = (Path(settings[k]).resolve() for k in ("workspace","archive","previous"))
    work.mkdir(parents=True, exist_ok=True)
    source = previous / "acceptance-report.json"
    scope = read(previous / "excel-scope.json")
    excluded = evidence_exclusions(read(source), read(previous / "source-conflict-current.json"), scope,
                                   settings["exclude"])
    keep = set(scope["anchors"]) | (set(scope["candidates"]) - excluded.keys())
    book = Path(settings["workbook"])
    require(digest(book) == scope["workbook_sha256"]
            and read_rosters(book,scope["category"],settings["home_sheet"],settings["pool_sheet"]) == scope["source_rows"],
            "Excel 已变化")
    pinned = dict(scope, candidates=sorted(set(scope["candidates"])-excluded.keys()),
                  gaps=dict(scope["gaps"], **{s:["厂家资料与属性关系待核"] for s in excluded}))
    write_state(work / "excel-scope.json", pinned)
    write_state(work / "待核型号.json", dict(status="待核", excluded=excluded, acceptance_sha256=digest(source),
                                             anchors=len(pinned["anchors"]), candidates=len(pinned["candidates"])))
    edition, target = settings["run_id"], settings["target_name"]
    config, manifest = materialize_subset(archive, Path(settings["fact_config"]), work, keep, edition, target)
    profile = read(previous / "profile-config.json")
    category = read(previous / "research-config.json")
    category["fact_config"] = str(config)
    inventory = summarize(work / "facts", category["inventory"])
    require(inventory["products"] == {s:p for s,p in read(archive/"inventory.json")["products"].items() if s in keep},
            "保留 SKU 的原文或参数发生变化")
    write_state(work / "inventory.json", inventory)
    report = refresh_research(archive, work, dict(shape_field=settings.get("shape_field")), inventory, manifest,
                              excluded.keys(), edition)
    category["scope"] = report["scope"]
    category_path = work / "research-config.json"
    write_state(category_path, category)
    profile.update(output=str(work/"profiles"), inventory=str(work/"inventory.json"),
                   research=str(work/"research/市场研究.json"), category_research_config=str(category_path),
                   expected_count=len(keep))
    for name in DIMENSIONS:
        require(Path(profile["common_"+name]).is_file(), "原语义目录文件缺失")
    catalogues = {k:read(Path(profile["common_"+k]))["groups"] for k in DIMENSIONS}
    write_state(work / "semantic-catalogues.json", dict(catalogues=catalogues))
    copy_profiles(archive, work, inventory, report, profile, catalogues, edition)
    groups = claims_review(archive, work, previous, keep, inventory["snapshot"], edition)
    old_map = read(Path(profile["common_claim_knowledge"]))
    old_map["links"] = {code:values for code,values in old_map["links"].items() if code in groups}
    write_state(work / "claim-knowledge.json", old_map)
    profile["common_claim_knowledge"] = str(work / "claim-knowledge.json")
    write_state(work / "profile-config.json", profile)
    write_state(work / "retained-verify.json", dict(status="verified", snapshot=manifest["batch_key"],
                total=len(keep), anchors=len(pinned["anchors"]), candidates=len(pinned["candidates"]),
                excluded=sorted(excluded), worksheet_sha256=digest(book)))


if __name__ == "__main__":
    prepare(read(Path(sys.argv[1])))

