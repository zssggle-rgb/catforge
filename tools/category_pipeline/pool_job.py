"""Compute and review a workbook cohort against frozen, verified category inputs."""
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
from pathlib import Path
import re
import sys
from typing import NotRequired, TypedDict

from acceptance import (comparison_role, competitor_shortfalls, read, repair_competitor_ranking, require,
                        review_competitor_ranking, same_ids, table)
from acceptance_business import review_packets
from decision_supplement import supplement
from purchase_graph import build_relations, decision_input
from run import digest, fingerprint, write_state
from scope import normalized, read_rosters
from stages import CODE
from storage import Inventory, artifacts, capacity, impact, lease, pool_inputs, regular


class Category(TypedDict):
    work: str
    config: str
    config_sha256: str
    binding: str
    binding_sha256: str
    snapshot: str
    project_id: str
    brain_id: str
    battle_sha256: str
    acceptance_options: NotRequired[str]
    prior_shortfalls: NotRequired[list[str]]
    prior_rejections: NotRequired[dict[str, str]]


def repair_limit(config):
    """Legacy category files predate business review. Respect an explicit zero."""
    return config.get("business_review_retries", 3)


def carried_rejections(item, code, products, pool):
    """Union frozen evidence IDs, never import old ranks or unbound prose decisions."""
    by_brand = {}
    for name, expected in item.get("prior_rejections", {}).items():
        path = Path(name)
        require(path.is_absolute() and digest(path) == expected, "历史否决记录已变化")
        data = read(path)
        receipt = read(path.parent / "运行摘要.json")
        require(receipt["snapshot"] == item["snapshot"] and receipt["category_code"] == code
                and receipt["project_id"] == item["project_id"]
                and receipt["input_hashes"]["rejected_proofs"] == fingerprint(data), "否决证据与原批次不符")
        brand = receipt["brand"]
        for sku, pairs in data.items():
            if sku not in pool:
                continue
            require(products[sku]["brand"] == brand, "历史否决记录的品牌不符")
            for peer, proofs in pairs.items():
                if peer not in pool:
                    continue
                require(isinstance(proofs, list) and all(re.fullmatch("[0-9a-f]{64}", p) for p in proofs),
                        "历史购买理由证据编号无效")
                ids = by_brand.setdefault(brand, {}).setdefault(sku, {}).setdefault(peer, [])
                ids[:] = sorted(set(ids) | set(proofs))
    return by_brand


def partition(products, pool, groups, brand):
    family = {brand}.union(*(g for g in groups if brand in g))
    subjects = {sku for sku in pool if products[sku]["brand"] == brand}
    peers = {sku for sku in pool if products[sku]["brand"] not in family}
    require(subjects and peers, "机型池没有本品牌或外牌型号")
    return dict(anchors=sorted(products.keys() - peers), candidates=sorted(peers),
                eligible_anchors=sorted(subjects), excluded=sorted(products.keys() - pool),
                pool_sha256=fingerprint(sorted(pool)))


def roster(products, records):
    pool = products.keys() & records.keys()
    require(pool, "机型池与核准事实无交集")
    for sku in pool:
        product, record = products[sku], records[sku]
        require(normalized(record["model"]) == normalized(product["model"])
                and normalized(record["brand"]) in {normalized(product["brand"]), normalized(product.get("sub_brand"))},
                f"机型池品牌或标准机型不符 {sku}")
    return pool


def prepare_category(code, item: Category, workbook, book_sha, root, review, *, compact_audits=False):
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    from tools.sku_competition.coverage import declared_volume, washer_discrepancy
    work, config, binding = (Path(item[k]) for k in ("work", "config", "binding"))
    require(all(p.is_absolute() for p in (work, config, binding)), "机型池输入须使用已登记的绝对路径")
    require(digest(config) == item["config_sha256"] and digest(binding) == item["binding_sha256"],
            "机型池配置或审阅绑定已变化")
    cfg, template = read(config), read(binding)
    inventory, source = read(work / "inventory.json"), read(work / "excel-scope.json")
    receipt = read(work / "battle-verify.json")
    require(receipt["status"] == "verified" and receipt["is_current"] is True
            and receipt["brain_id"] == item["brain_id"] and receipt["manifest_sha256"] == item["battle_sha256"],
            "机型池战场回执与登记目标不符")
    manifest = read(Path(receipt["package"]) / "manifest.json")
    require(fingerprint(manifest) == item["battle_sha256"]
            and template["reviews"]["approved_battlefields_sha256"] == manifest["approved_review_sha256"],
            "机型池与战场审阅包版本不一致")
    require(cfg["category_code"] == code == manifest["scope"]["category_code"]
            and cfg["project_id"] == item["project_id"] == manifest["scope"]["project_id"]
            and inventory["snapshot"] == item["snapshot"] == manifest["scope"]["snapshot"],
            "机型池项目、品类或快照不符")
    for key in set(template) - {"brand", "reviews", "pool_recheck"}:
        if template[key]:
            template[key] = str((binding.parent / template[key]).resolve())
    for key in template["reviews"]:
        if key != "approved_battlefields_sha256":
            template["reviews"][key] = str((binding.parent / template["reviews"][key]).resolve())
    require(Path(template["facts"]) == (work / "facts").resolve(), "事实目录不符")
    require(source["workbook_sha256"] == book_sha, "原始快照绑定的工作簿不同")
    records = read_rosters(workbook, source["category"], "本品机型", "机型池")["机型池"]
    require(records == source["source_rows"]["机型池"], "机型池快照行与原表不符")
    products = inventory["products"]
    pool = roster(products, records)
    prior = set(item.get("prior_shortfalls", []))
    require(prior <= pool, "历史短缺清单超出机型池")
    rejected = carried_rejections(item, code, products, pool)
    directory = root / code
    directory.mkdir()
    missing = {sku: records[sku] for sku in sorted(records.keys() - pool)}
    market = read(config.parent / cfg["market_config"])
    field = market["capacity_field"]
    dictionary = work / "field-dictionary.json"
    meaning = read(dictionary)["fields"].get(field) if dictionary.is_file() else None
    conflicts = {}
    if code in {"FREEZER", "REFRIGERATOR", "ELECTRIC_WATER_HEATER", "WASHER"}:
        discrepancy = washer_discrepancy if code == "WASHER" else declared_volume
        for sku in sorted(pool):
            doc = read(Path(template["profiles"]) / sku / "五维分析.json")
            if issue := discrepancy(doc, field):
                conflicts[sku] = issue
    write_state(directory / "pool.json", dict(category_code=code, project_id=item["project_id"],
                snapshot=item["snapshot"], workbook_sha256=book_sha, skus=sorted(pool), unmatched=missing,
                capacity_field=field, field_definition=meaning, measurement_conflicts=conflicts))
    jobs = []
    for brand in sorted({products[sku]["brand"] for sku in pool}):
        shard = directory / fingerprint(brand)[:24]
        shard.mkdir()
        scope = partition(products, pool, cfg["brand_groups"], brand)
        if brand in rejected:
            require(all(set(peers) <= set(scope["candidates"]) for peers in rejected[brand].values()),
                    "历史否决证据涉及同集团机型")
            write_state(shard / "rejections.json", rejected[brand])
        scope_file = shard / "excel-scope.json"
        write_state(scope_file, dict(scope, workbook_sha256=book_sha, sheet="机型池", category=source["category"],
                                     measurement_conflicts=conflicts, purchase_decisions=review == "decisions"))
        (shard / "facts").symlink_to(work / "facts", target_is_directory=True)
        (shard / "market-criteria.json").symlink_to(config.parent / cfg["market_config"])
        if review:
            options = read(Path(item.get("acceptance_options", work / "acceptance-options.json")))
            policy = dict(model=options["model"], workers=options["workers"])
            if review in ("shortfalls", "decisions"):
                policy["review_skus"] = sorted(prior.intersection(scope["eligible_anchors"]))
            write_state(shard / "acceptance-options.json", policy)
        rank = shard / "rank-brand-1-bind.json"
        write_state(rank, dict(template, brand=brand, output=str(shard / "rank"),
                               excel_scope=str(scope_file), pool_recheck=True, compact_audits=compact_audits))
        jobs.append((rank, config, item["config_sha256"], review))
    return jobs, pool, missing


def check_counts(rows, summary):
    counts = {row["本品SKU"]: int(row["认定"]) for row in rows}
    minimum = summary["minimum_competitors"]
    require(type(minimum) is int and minimum >= 3 and len(counts) == len(rows) == summary["anchors"],
            "机型池品牌汇总不完整")
    require({sku: n for sku, n in counts.items() if n < minimum} == summary["below_minimum"],
            "机型池短缺清单不符")
    return counts


def _choice_round(packets, options, folder):
    decisions = review_packets(packets, options["model"], options["workers"], folder / "选购方案质检缓存")
    same_ids([p["id"] for p in packets], decisions, "选购方案主体")
    for packet in packets:
        same_ids(packet["checks"], decisions[packet["id"]], "选购方案逐对复核")
    return decisions


def _window(packet, start):
    keys = list(packet["checks"])[start:start+6]
    refs = {ref for k in keys for group in packet["checks"][k]["source_groups"] for ref in group}
    return dict(packet, checks={k: packet["checks"][k] for k in keys},
                evidence={k: packet["evidence"][k] for k in keys},
                sources={k: v for k, v in packet["sources"].items() if k in refs})


def review_choices(shard, folder, summary, rows, review, denied, *, config=None):
    """Review independent purchase decisions without promoting them into the original ranking."""
    stamp = summary.get("choice_candidates_sha256")
    choices = read(folder / "选购方案候选.json") if stamp else {}
    require(not stamp or fingerprint(choices) == stamp, "选购方案与最终计算摘要不符")
    packets = []
    scope = read(shard / "excel-scope.json")
    all_decisions = review == "decisions"
    if all_decisions:
        require(scope.get("purchase_decisions") is True, "未登记全机型池选购复核")
        same_ids([r["sku"] for r in rows], choices, "全机型池选购主体")
    peers = set(scope["candidates"])
    for row in rows:
        sku = row["sku"]
        row.update(choice_count=0, choice_pass=0, choice_fail=0, choice_unknown=0, choice_extra=0, extra_pass=0)
        if (not all_decisions and row["unblocked"]) or not choices.get(sku):
            continue
        sources, evidence, checks = {}, {}, {}
        for edge in choices[sku]:
            peer = edge["peer"]["sku"]
            require(edge["anchor"]["sku"] == sku and peer in peers and peer not in checks,
                    "选购方案两端与机型池分区不符或重复")
            if (sku, peer) in denied:
                continue
            left, right = "本/" + peer, "候/" + peer
            sources[left], sources[right] = edge["anchor"], edge["peer"]
            checks[peer] = dict(source_groups=[[left], [right]])
            evidence[peer] = (decision_input(edge) if all_decisions else
                              {k: v for k, v in edge.items() if k not in ("anchor", "peer")})
        row["choice_count"] = len(checks)
        if checks:
            packets.append(dict(id=sku, stage="purchase_decisions" if all_decisions else "shopping_choices",
                                category=summary["category_code"],
                                period=summary["period"], checks=checks, sources=sources, evidence=evidence))
    if not review or (not packets and not (all_decisions and config)):
        return None
    options = read(shard / "acceptance-options.json")
    first = [_window(p, 0) for p in packets] if all_decisions else packets
    decisions = _choice_round(first, options, folder) if first else {}
    extra = {}
    if all_decisions:
        more = [_window(p, 6) for p in packets if len(p["checks"]) > 6 and
                sum(v["status"] == "pass" for v in decisions[p["id"]].values()) < summary.get("minimum_competitors", 3)]
        if more:
            extra = _choice_round(more, options, folder)
            for sku, other in extra.items():
                require(not decisions[sku].keys() & other.keys(), "补查对手重复")
                decisions[sku].update(other)
    audit = {}
    if all_decisions and config:
        audit = supplement(shard, config, summary, scope, decisions, extra,
                           lambda batch: _choice_round(batch, options, folder))
    for row in rows:
        group = decisions.get(row["sku"], {})
        statuses = [d["status"] for d in group.values()]
        row["choice_count"] = len(statuses)
        other = extra.get(row["sku"], {})
        row["choice_extra"] = len(other)
        row["extra_pass"] = sum(group[k]["status"] == "pass" for k in other)
        if all_decisions:
            nested = audit.get(row["sku"], {}).get("checks", {})
            row["task_checks"] = len(nested)
            row["task_pass"] = sum(d["status"] == "pass" for d in nested.values())
        for status in ("pass", "fail", "unknown"):
            row["choice_" + status] = statuses.count(status)
    path = folder / "选购方案复核.json"
    write_state(path, dict(project_id=summary["project_id"], category_code=summary["category_code"],
                           version=summary["version"], snapshot=summary["snapshot"], period=summary["period"],
                           candidates_sha256=stamp, review_status="独立方案复核，未发布", decisions=decisions,
                           extra_peers={sku: list(group) for sku, group in extra.items()}, supplement=audit))
    return digest(path)


def process_brand(job):
    rank, config, expected, review = job
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    from tools.sku_competition.competition import run
    shard, binding = rank.parent, read(rank)
    brand = binding["brand"]
    require(digest(config) == expected, "计算前配置已变化")
    path = shard / "rejections.json"
    rejected = read(path) if path.is_file() else {}
    first = run(config, rank, rejected_proofs=rejected)
    folder = Path(binding["output"])
    original = check_counts(table(folder / "本品汇总.csv"), first)
    if review:
        if review in ("shortfalls", "decisions"):
            policy_path = shard / "acceptance-options.json"
            policy = read(policy_path)
            policy["review_skus"] = sorted(set(policy["review_skus"]) | first["below_minimum"].keys()
                                           | first["coverage_rechecks"].keys())
            write_state(policy_path, policy)
        folder, result = repair_competitor_ranking(shard, folder, config, rank,
                                                   repair_limit(read(config)),
                                                   initial_rejected=rejected)
    else:
        result = review_competitor_ranking(shard, folder, config, rank, audit_only=True)
    summary = read(folder / "运行摘要.json")
    require(summary["input_hashes"]["config"] == expected == digest(config), "复验配置已变化")
    carried = {}
    if summary["input_hashes"].get("rejected_proofs"):
        evidence = folder / "回避的理由证据.json"
        if folder == Path(binding["output"]):
            write_state(evidence, read(path))
        require(fingerprint(read(evidence)) == summary["input_hashes"]["rejected_proofs"], "复验回避依据不同步")
        carried[str(evidence)] = digest(evidence)
    overview = table(folder / "本品汇总.csv")
    counts = check_counts(overview, summary)
    if summary["below_minimum"]:
        # Point diagnosis at the last replay, never at a superseded first ranking.
        diagnostic = folder / "diagnostic"
        diagnostic.mkdir()
        write_state(diagnostic / rank.name, dict(binding, output=str(folder)))
        write_state(diagnostic / "feedback.json", competitor_shortfalls(diagnostic, {brand: summary})[brand])
    rows = []
    decisions = read(folder / "购买理由复核.json") if review else {}
    issues = read(shard / "excel-scope.json")["measurement_conflicts"]
    denied = set()
    rankings = {sku: {} for sku in counts}
    for pair in table(folder / "逐款竞品全榜.csv"):
        rankings[pair["本品SKU"]][pair["候选SKU"]] = comparison_role(pair)
    for row in overview:
        sku = row["本品SKU"]
        initial = first["coverage_rechecks"].get(sku, {}).get("before", original[sku])
        statuses = {peer: v["status"] for key, group in decisions.items()
                    if key.split("/")[1] == sku for peer, v in group.items()}
        decisions_for_sku = list(statuses.values())
        denied.update((sku, peer) for peer, status in statuses.items() if status != "pass")
        unit_pending = sku in result.get("offer_unit_pending", ())
        # Unreviewed peers remain estimates. Report actual passes separately.
        eligible = set() if unit_pending or sku in issues else rankings[sku].keys() - issues.keys()
        available = [rankings[sku][p] for p in eligible if p not in statuses or statuses[p] == "pass"]
        unblocked = len(available)
        stages = result["audits"]["by_sku"][sku]
        rows.append(dict(category=shard.parent.name, brand=brand, sku=sku, model=row["本品型号"],
                         candidates=int(row["候选"]), before=initial, recognized=counts[sku],
                         spec_ok=stages["spec_ok"], price_not_blocked=stages["price_not_blocked"],
                         measurement_pending=sku in issues,
                         unblocked=unblocked, unblocked_below_minimum=unblocked < summary["minimum_competitors"],
                         unblocked_unreviewed=sum(p not in statuses for p in eligible),
                         regular_budget=available.count("常规预算比较"), trade_up=available.count("加价升级"),
                         lower_price=available.count("低价替代"), missing_price=available.count("缺价仅比较功能"),
                         other_conditions=available.count("规格或销售条件替代"),
                         business_pass=decisions_for_sku.count("pass"), business_fail=decisions_for_sku.count("fail"),
                         business_unknown=decisions_for_sku.count("unknown"), unit_pending=unit_pending,
                         below_minimum=sku in summary["below_minimum"], brand_status=result["status"]))
    choices_sha = review_choices(shard, folder, summary, rows, review, denied, config=config)
    report = dict(brand=brand, status=result["status"], counts=counts, below_minimum=summary["below_minimum"],
                  choice_review_sha256=choices_sha,
                  prior_rejections_sha256=first["input_hashes"].get("rejected_proofs"),
                  next_rejections=carried,
                  ranking=str(folder), review=result, snapshot=summary["snapshot"], period=summary["period"],
                  checked_pairs=summary["candidates"], rechecks=summary["coverage_rechecks"])
    write_state(shard / "result.json", report)
    return rows, report


def reuse_review_cache(source, root, book_sha, categories, *, validate_only=False):
    """Copy only the registered review responses. assess still requires identical prompt, model and inputs."""
    prior = Path(source["directory"])
    require(prior.is_absolute() and prior.resolve() != root.resolve(), "须指定独立的上轮复核目录")
    report = read(regular(prior / "pool-report.json"))
    require(report["status"] != "incomplete" and report["workbook_sha256"] == book_sha
            and report["mode"] == "decisions" and set(report["categories"]) == set(categories),
            "上轮复核未结束或工作簿、模式、品类不同")
    for category in categories:
        require(read(regular(prior / category / "pool.json")) == read(root / category / "pool.json"),
                "复核缓存的机型池或快照已变化")
    signature = hashlib.sha256()
    files = {}
    for path in sorted(prior.glob("*/*/rank/**/*质检缓存/*.json"), key=lambda p: p.as_posix()):
        name = path.relative_to(prior).as_posix()
        category, shard, *_ = name.split("/")
        require(re.fullmatch(r"[A-Z][A-Z0-9_]*/[0-9a-f]{24}/rank/(复算/[0-9a-f]{16}/)?"
                             r"(选购方案)?质检缓存/[0-9a-f]{64}\.json", name)
                and path.resolve().is_relative_to(prior.resolve()) and category in categories
                and (root / category / shard).is_dir(), "复核缓存路径异常")
        files[name] = digest(regular(path))
        signature.update(f"{files[name]}  {name}\n".encode())
    require(files and signature.hexdigest() == source["sha256"], "上轮复核缓存摘要不符")
    for name, expected in files.items():
        if validate_only:
            continue
        raw = regular(prior / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected, "复核缓存复制期间发生变化")
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(raw)
    return dict(run_id=report["run_id"], sha256=source["sha256"], files=len(files))


def run_pool(deployment, request):
    settings = read(deployment)
    require(request and read(request) == dict(action="review_model_pool", run_id=settings["run_id"],
                                              deployment_sha256=digest(deployment)), "机型池任务与登记版本不符")
    if settings.get("manage_storage") is True:
        with lease(settings["lease"]):
            return _calculate(deployment, settings)
    return _calculate(deployment, settings)


def _calculate(deployment, settings):
    workbook = Path(settings["workbook"])
    book_sha = settings["workbook_sha256"]
    require(digest(workbook) == book_sha, "机型池工作簿已变化")
    workers = settings.get("workers", 1)
    require(type(workers) is int and 1 <= workers <= 4, "机型池并发数应为 1 至 4")
    require(settings["mode"] in ("audit", "shortfalls", "review", "decisions"), "机型池任务模式无效")
    review = settings["mode"] if settings["mode"] != "audit" else None
    categories = settings["categories"]
    require(categories and all(re.fullmatch(r"[A-Z][A-Z0-9_]*", k) for k in categories), "机型池品类无效")
    root = (deployment.parent / settings["output"]).resolve()
    inputs = None
    if settings.get("manage_storage") is True:
        require(settings.get("capacity"), "缺少工作目录和数据库空间预算")
        capacity(settings["capacity"])
        require(any(Path(x["path"]).stat().st_dev == root.parent.stat().st_dev
                    for x in settings["capacity"]), "工作目录没有空间预算")
        inputs = pool_inputs(settings, root.parent, CODE)
        if root.exists():
            prior = read(regular(root / "pool-report.json"))
            require(prior["deployment_sha256"] == digest(deployment)
                    and prior["run_id"] == settings["run_id"] and prior["status"] != "incomplete"
                    and prior.get("storage_sha256"), "未完成或不同部署不可重用")
            inventory = Inventory.verify(root, prior)
            plan = impact(inventory.inputs, inputs)
            require(all(result == "reuse" for result in plan.values()), "上游输入已变化，须按品类重算 " + str(plan))
            return dict(prior, reused=True)
    root.mkdir(parents=True, exist_ok=False)
    report = dict(run_id=settings["run_id"], deployment_sha256=digest(deployment), workbook_sha256=book_sha,
                  mode=settings["mode"], status="incomplete", published=False, categories={})
    path = root / "pool-report.json"
    write_state(path, report)
    jobs, expected = [], []
    for code, item in categories.items():
        batch, pool, missing = prepare_category(code, item, workbook, book_sha, root, review,
                                               compact_audits=settings.get("compact_audits") is True)
        report["categories"][code] = dict(matched=len(pool), unmatched=len(missing), brands={}, next_rejections={})
        expected.extend((code, sku) for sku in pool)
        jobs.extend(batch)
    require(digest(workbook) == book_sha, "分片期间工作簿已变化")
    if settings.get("prior_cache"):
        require(review == "decisions", "仅选购复核可复用登记缓存")
        report["prior_cache"] = reuse_review_cache(settings["prior_cache"], root, book_sha, categories)
    entries = []
    with ProcessPoolExecutor(max_workers=workers) as executor:
        for rows, result in executor.map(process_brand, jobs):
            code = rows[0]["category"]
            require(result["snapshot"] == categories[code]["snapshot"], "排名与事实快照不符")
            report["categories"][code]["brands"][result["brand"]] = result
            report["categories"][code]["next_rejections"].update(result["next_rejections"])
            entries.extend(rows)
            write_state(path, report)
    same_ids(expected, [(row["category"], row["sku"]) for row in entries], "全机型池逐款覆盖")
    if review == "decisions":
        build_relations(root, report, entries)
    with (root / "pool-skus.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(entries[0]))
        writer.writeheader()
        writer.writerows(entries)
    short = sum(row["below_minimum"] for row in entries)
    expected_status = "passed" if review == "review" else "pending_business_review"
    unblocked_short = sum(row["unblocked_below_minimum"] for row in entries)
    blocked = unblocked_short or any(row["brand_status"] != expected_status for row in entries)
    status = "blocked" if blocked else expected_status
    report.update(status=status, subjects=len(entries), below_minimum=short,
                  zero_with_choices=sum(not row["unblocked"] and row["choice_pass"] > 0 for row in entries),
                  zero_without_choices=sum(not row["unblocked"] and not row["choice_pass"] for row in entries),
                  unblocked_below_minimum=unblocked_short, unblocked_zero=sum(row["unblocked"] == 0 for row in entries),
                  zero=sum(row["recognized"] == 0 for row in entries), sku_sha256=digest(root / "pool-skus.csv"))
    if inputs is not None:
        require(inputs == pool_inputs(settings, root.parent, CODE), "计算期间复算输入发生变化")
        inventory = Inventory(inputs, *artifacts(root))
        inventory_file = root / "pool-storage.json"
        write_state(inventory_file, vars(inventory))
        report["storage_sha256"] = digest(inventory_file)
    write_state(path, report)
    return report
