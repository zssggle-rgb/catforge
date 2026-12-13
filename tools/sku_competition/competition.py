"""Run directed inter-brand comparisons on one category snapshot. Python standard library."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sku_competition.choices import shortlist
from tools.sku_competition.matching import ADMISSIBLE_SCOPES, CROSS_FORM, budget, classify, comparison_scope, matches, product, rank, scoring_facts, size_scope, unique
from tools.sku_competition.offers import additional_offers, attach_reviewed_benefits, reviewed_claims
from tools.sku_competition.portfolio import evaluate, independent, validate
from tools.sku_competition.purchase_fit import measurements, positive, purchase_fit, rank_by_fit
from tools.sku_competition.criterion_binding import check_binding
from tools.sku_competition.policies import category_policy, explicit_same_benefit
from tools.sku_competition.reviewed_evidence import apply_reviews
from tools.sku_competition import similarity
from tools.sku_competition.coverage import CHANGE_FORM, category_alternative, form_candidate, recheck_size, reconsider
from tools.sku_competition.upstream import ReviewChain, content_hash
from tools.value_battlefields.markets import cutpoints, require


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def group(rows):
    index = defaultdict(list)
    for row in rows:
        index[row["SKU"]].append(row)
    return index


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(config_path, bindings_path):
    cfg = json.loads(config_path.read_bytes())
    if "decision_portfolio" in cfg:
        validate(cfg["decision_portfolio"])
    bindings = json.loads(bindings_path.read_bytes())
    require("reviews" in bindings and not ({"roster","reasons","tasks","scenes","audiences"} & bindings.keys()),
            "请绑定获批战场及上游审阅包 reviews，散装 CSV 无法验证版本")
    paths = {k: bindings_path.parent / v for k, v in bindings.items()
             if k not in ("brand", "reviews", "pool_recheck", "compact_audits") and v}
    market_path = config_path.parent / cfg["market_config"]
    market_raw = market_path.read_bytes()
    market = json.loads(market_raw)
    catalog = config_path.parent / cfg["criteria_config"]
    criteria = json.loads(catalog.read_bytes())
    require(criteria["category_code"] == cfg["category_code"] and criteria["project_id"] == cfg["project_id"],
            "关注点目录与配置范围不一致")
    check_binding(cfg,criteria)
    cfg["benefit_labels"] = {r["benefit_id"]: r.get("benefit_name", r["name"])
                             for r in cfg.get("benefit_scopes", []) if r.get("benefit_id")}
    cfg["labels"] = {g["code"]: g["name"] for g in criteria["groups"]}
    similarity_rules = similarity.rules(cfg["decision_similarity"]) if "decision_similarity" in cfg else []
    cfg["similarity_rules"] = similarity_rules
    chain = ReviewChain(bindings_path.parent, bindings["reviews"], cfg, market_raw, criteria)
    roster, prices, quantities, refs = chain.competition_roster(paths["facts"], market)
    rows = roster.values()
    evidence = [group(chain.table(key, name)) for key, name in (
        ("battlefields", "逐条购买依据.csv"), ("tasks", "逐款任务归属.csv"),
        ("scenes", "购买问题与卖点证据.csv"), ("audiences", "直接支撑卖点.csv"))]
    require(all(set(e) <= roster.keys() for e in evidence), "购买依据含名单外 SKU")
    hashes = {k: digest(v) for k, v in paths.items() if v.is_file()}
    hashes.update(config=digest(config_path), market_config=digest(market_path), criteria=digest(catalog))
    profiles = {}
    snapshot = chain.scope["snapshot"]
    claim_mapping = cfg.get("decision_portfolio", {}).get("original_claim_criteria", {})
    scoped_claims = cfg.get("decision_portfolio", {}).get("reviewed_claim_scopes", {})
    if claim_mapping or scoped_claims:
        require("common_claim_binding" in paths, "启用补充卖点需绑定已审原文")
        claims, hashes["approved_common_claims"] = reviewed_claims(paths["common_claim_binding"], chain.scope)
        require(set(claims) <= roster.keys() and set(claim_mapping.values()) <= cfg["labels"].keys(),
                "原文名单或关注点映射与本批不一致")
        observed = {r["通用卖点"] for rows in claims.values() for r in rows}
        require(set(scoped_claims) <= observed, "竞品配置引用了本次已审卖点目录中不存在的名称")
    profile_digests = []
    signature = hashlib.sha256()
    specs = cfg.get("decision_portfolio", {}).get("purchase_fit", {}).get("specs", {})
    for sku in sorted(roster):
        row = roster[sku]
        blob = (paths["profiles"] / sku / "五维分析.json").read_bytes()
        profile_digests.append([sku, hashlib.sha256(blob).hexdigest()])
        signature.update(sku.encode() + hashlib.sha256(blob).digest())
        doc = json.loads(blob)
        require((doc["sku"], doc["brand"], doc["model"], doc["category_code"], doc["project_id"]) ==
                (sku, row["品牌"], row["型号"], cfg["category_code"], cfg["project_id"]), sku + " 画像身份不符")
        require(doc["fact_snapshot"] == snapshot, sku + " 画像事实快照不符")
        profiles[sku] = product(row, doc, *(e[sku] for e in evidence), cfg,
                                pool_recheck=bindings.get("pool_recheck") is True)
        if specs:
            profiles[sku].measured_specs = measurements(doc, specs)
        if claim_mapping:
            for offer in additional_offers(doc, claims[sku], evidence[0][sku], claim_mapping):
                profiles[sku].by_code[offer.criterion].append(offer)
        if scoped_claims:
            attach_reviewed_benefits(profiles[sku], doc, claims[sku], scoped_claims, cfg["benefit_labels"])
        if similarity_rules:
            profiles[sku].similarity_evidence = similarity.profile_evidence(profiles[sku], doc, similarity_rules)
    require(content_hash(profile_digests) == chain.scope["source_sha256"], "画像与上游已审内容摘要不符")
    hashes.update({k + "_review": v for k, v in chain.hashes.items()})
    hashes["approved_profiles"] = chain.scope["source_sha256"]
    hashes["fact_nodes"] = chain.manifests["battlefields"]["facts_sha256"]
    hashes["profiles"] = signature.hexdigest()
    review_path = paths.get("model_evidence")
    if review_path is None and cfg.get("reviewed_evidence_dir"):
        candidate = config_path.parent / cfg["reviewed_evidence_dir"] / (snapshot + ".json")
        if candidate.is_file():
            review_path = candidate
    revised = {}
    if review_path is not None:
        raw = review_path.read_bytes()
        document = json.loads(raw)
        apply_reviews(document, profiles, cfg, snapshot)
        hashes["model_evidence"] = hashlib.sha256(raw).hexdigest()
        original = dict(profile_digests)
        for model in document["models"]:
            if "replacement" in model:
                sku = model["sku"]
                revised[sku] = dict(profile_sha256=original[sku], previous_core=model["replacement"]["previous_core"],
                                   source=profiles[sku].review_source, model_evidence_sha256=hashes["model_evidence"])
    references = defaultdict(list)
    checks = {}
    if "price_checks" in paths:
        for r in read_csv(paths["price_checks"]):
            sku = r["SKU"]
            require(sku in roster and sku not in checks and r["型号"] == roster[sku]["型号"], "价控核验表身份不符")
            checks[sku] = r[market["period"] + "有监测报价"]
        require(checks.keys() == roster.keys(), "价控核验表覆盖不全")
    for r in read_csv(paths["references"]) if "references" in paths else []:
        require(r["anchor"] in roster and r["peer"] in roster and r["kind"] in ("业务对照", "原声型号共现")
                and bool(r["evidence_id"]), "外部对照缺少型号或原行")
        references[r["anchor"], r["peer"]].append((r["kind"], r["evidence_id"]))
    base = group([{"SKU": r["基础市场"], "member": r["SKU"]} for r in rows])
    cuts = {name: cutpoints([[prices[i["member"], c] for i in items if (i["member"], c) in prices]
                             for c in market["channels"]], market) for name, items in base.items()}
    size_map = {}
    for ladder, steps in enumerate(cfg["size_ladders"]):
        for step, labels in enumerate(steps):
            for label in labels:
                require(label not in size_map, "规格重复")
                size_map[label] = (ladder, step)
    require(all(r["原始规格"] in size_map for r in rows), "新规格须配置相邻关系")
    return (bindings["brand"], paths["output"], cfg, market, profiles, prices, quantities, refs,
            references, cuts, size_map, snapshot, hashes, checks, revised)


def trace_reason(r):
    return (f"{r.question} {r.name}（{r.criterion or '未归类'}）/{r.point} {r.claim}"
            f"〔{r.source}〕“{r.benefit_quote or r.quote}”")


def reason_proof(reason):
    return dict(question=reason.question, priority=reason.priority, name=reason.name,
                standard=reason.standard, point=reason.point, claim=reason.claim,
                source=reason.source, quote=reason.benefit_quote or reason.quote)


def proof_key(left, right):
    evidence = [(r.point, r.source, r.benefit_quote or r.quote) for r in (left, right)]
    return hashlib.sha256(json.dumps(evidence, ensure_ascii=False).encode()).hexdigest()


def scoped_traces(anchor, peer):
    rows = []
    for reasons in anchor.by_code.values():
        for a in reasons:
            if a.priority < 1:
                continue
            for others in peer.by_code.values():
                for b in others:
                    scoped = a.benefit_id and a.benefit_id == b.benefit_id
                    literal = (not (a.benefit_id or b.benefit_id) and (not a.criterion or a.criterion != b.criterion)
                               and explicit_same_benefit(a, b))
                    if not (scoped or literal):
                        continue
                    role = {2: "核心", 1: "重点", 0: "辅助"}[b.priority]
                    note = unique([a.benefit_conflict, b.benefit_conflict]) or "双方原文支持"
                    rows.append(f"{a.benefit_id or a.claim} | {trace_reason(a)} ↔ {trace_reason(b)} | 候选{role}，{note}")
    return unique(rows)


def secondary_matches(core, focused, anchor):
    """Select independent directly evidenced priorities after primary admission."""
    outcomes = {m.outcome for m in core}
    used_a = {m.left.point for m in core}
    used_b = {m.right.point for m in core}
    claims_a = {m.left.claim for m in core}
    claims_b = {m.right.claim for m in core}
    for m in core:
        for label, sources in m.benefit_sources.items():
            outcomes.add(label.split("/", 1)[-1])
            used_b.update(point for _, point, _ in sources)
    kept = []
    for m in sorted(focused, key=lambda v: (-v.right.priority, v.left.question, v.outcome, v.right.point)):
        if m.left.question in anchor.core or m.left.priority != 1 or not m.right.priority:
            continue
        if (m.outcome in outcomes or m.left.point in used_a or m.right.point in used_b
                or m.left.claim in claims_a or m.right.claim in claims_b):
            continue
        outcomes.add(m.outcome)
        used_a.add(m.left.point)
        used_b.add(m.right.point)
        claims_a.add(m.left.claim)
        claims_b.add(m.right.claim)
        kept.append(m)
    return kept


def discount_channels(ids, prices, budgets, floor):
    channels = []
    for ch, (allowed, _, _) in budgets.items():
        a, b = (positive(prices.get((sku, ch))) for sku in ids)
        if allowed is False and a is not None and b is not None and floor <= float(b / a) < 1:
            channels.append(ch)
    return channels


def compare(anchor, peer, scope, cfg, market, cuts, prices, ref_ids, references, checks, scope_note="", focused=False,
            blocked_proofs=(), *, recheck=False, pool_rule=None):
    ids = anchor.sku, peer.sku
    external = references.get(ids, [])
    business = any(kind == "业务对照" for kind, _ in external)
    chs = market["channels"]
    budgets = {c: budget(prices.get((ids[0], c)), prices.get((ids[1], c)), cuts, market) for c in chs}
    settings = cfg.get("decision_portfolio")
    policy = category_policy(cfg)
    lower_price = []
    alternative = None
    def permitted(left, right):
        return proof_key(left, right) not in blocked_proofs

    fit = similarity.assessment(anchor, peer, scope, cfg["decision_similarity"], cfg["similarity_rules"],
                                budgets, prices, chs, lambda a, b: permitted(a,b) and policy.check_scoped_benefits(
                                    anchor, peer, a, b, cfg)) if (
        cfg.get("similarity_rules") and similarity.covers_important_questions(anchor)) else None
    if fit is not None:
        match = fit["matches"]
        evaluation = evaluate(match, anchor, settings) if settings else None
        status = "认定" if fit["admitted"] else "待核"
        qualified = fit["channels"]
        reason = unique(fit["problems"] or [m.outcome for m in match])
    else:
        match, conflicts = matches(anchor, peer, cfg, business, cross_form=scope == CROSS_FORM, focused=focused,
                                   all_factors=bool(settings))
        if blocked_proofs:
            match = [m for m in match if permitted(m.left, m.right)]
        if scope == CROSS_FORM:
            match = [m for m in match if m.left.criterion in cfg["different_form"]["criteria"]]
        evaluation = None
        if settings:
            match = independent(match, anchor, settings)
            threshold = settings.get("single_reason_min_spec_similarity")
            spec = (similarity.comparable_ratio(anchor.row.get("额定能力原值"), peer.row.get("额定能力原值"))
                    if threshold is not None and scope == "同基础市场" else None)
            similar_spec = spec is not None and float(spec) >= threshold
            evaluation = evaluate(match, anchor, settings, similar_spec=similar_spec)
        eligible = match if evaluation is None or evaluation["admitted"] else []
        status, reason, qualified = classify(anchor, peer, scope, budgets, eligible, conflicts, external, cfg)
        if (status != "认定" and settings and "strong_reason_discount_floor" in settings
                and similar_spec and not conflicts and len(eligible) >= 2 and evaluation["core_count"]):
            lower_price = discount_channels(ids, prices, budgets, settings["strong_reason_discount_floor"])
            if lower_price:
                status, qualified = "认定", lower_price
                evaluation["route"] = "有多项共同购买理由的较低价替代"
                reason = unique(m.left.name + " ↔ " + m.right.name for m in eligible)
        if recheck and status == "待核" and evaluation is not None and not conflicts:
            alternative = reconsider(anchor, peer, scope, match, budgets, prices, market, cfg["category_code"],
                                     discount_floor=settings.get("strong_reason_discount_floor"))
            if alternative:
                status, qualified = "认定", list(alternative.channels)
                evaluation.update(admitted=True, route=alternative.basis)
                reason = unique(m.left.name + " ↔ " + m.right.name for m in match)
                scope_note = unique([scope_note, alternative.basis, alternative.condition,
                                     f'规格量值 {anchor.row["额定能力原值"]} 与 {peer.row["额定能力原值"]}'])
        if evaluation is not None and not evaluation["admitted"]:
            role = "至少一方" if settings.get("important_reason_role") == "either" else "双方"
            requirement = f"需有两项独立利益且至少一项为{role}重要购买理由"
            if threshold is not None:
                requirement += "，或规格接近且有一项共同的重要购买理由"
            reason = unique([reason, "整机替代依据不足，" + requirement])
    if recheck and pool_rule and status == "待核" and evaluation is not None:
        valid = not conflicts if fit is None else fit["evidence_ok"] and fit["size_ok"]
        if valid and len(match) >= 2 and len(independent(match, anchor, settings)) == len(match):
            alternative = category_alternative(anchor, peer, scope, match, budgets, prices, pool_rule)
            if alternative:
                status, qualified = "认定", list(alternative.channels)
                evaluation.update(admitted=True, route=alternative.basis)
                reason = unique(m.left.name + " ↔ " + m.right.name for m in match)
                scope_note = unique([scope_note, alternative.basis, alternative.condition])
    # Report the scope of every admitted substitution. Several narrow responses need not
    # add up to a single competitor promise meeting the whole compound question.
    by_pair = defaultdict(list)
    for m in match:
        by_pair[m.left.question, m.right.question].append(m)
    scope_notes = []
    labels = cfg["labels"]
    for (qa, qb), pairs in by_pair.items():
        covered = {m.left.criterion for m in pairs}
        remaining = {k for k, rows in anchor.by_code.items() if k not in covered and any(r.question == qa for r in rows)}
        prefix = "按重点购买问题比较 " if qa not in anchor.core else ""
        if settings and pairs[0].left.priority == 0:
            prefix = "按辅助购买问题比较 "
        notes = f"{prefix}{qa}↔{qb} " + unique(cfg.get("benefit_labels", {}).get(m.outcome, labels.get(m.left.criterion, m.outcome)) for m in pairs)
        if remaining:
            notes += "优先时可比，本题另有" + "、".join(labels.get(k, k) for k in sorted(remaining)) + "待核"
        scope_notes.append(notes)
    row = {"本品SKU": anchor.sku, "本品型号": anchor.row["型号"], "基础市场": anchor.row["基础市场"],
           "候选SKU": peer.sku, "候选品牌": peer.row["品牌"], "候选型号": peer.row["型号"],
           "候选基础市场": peer.row["基础市场"], "结论": status, "名次": "", "综合分": "",
           "认定或未认定原因": reason, "规格关系": cfg.get("scope_labels", {}).get(scope, scope), "规格可比条件及依据": scope_note,
           "本品画像复核来源": anchor.review_source, "候选画像复核来源": peer.review_source,
           "适用渠道": unique(qualified), "本品购买问题": unique(m.left.text for m in match),
           "候选购买问题": unique(m.right.text for m in match), "取舍条件": unique(m.condition for m in match),
           "逐题已证取舍": unique(scope_notes),
           "本品直接依据": unique(m.left.cite() for m in match), "候选直接依据": unique(m.right.cite() for m in match),
           "本品选择标准": unique(m.left.standard for m in match), "候选选择标准": unique(m.right.standard for m in match),
           "本品厂家引文": unique(m.left.quote for m in match), "候选厂家引文": unique(m.right.quote for m in match),
           "配套直接依据": unique(m.supporting for m in match),
           "本品核心问题": unique(anchor.question_names.get(q, q) for q in anchor.core),
           "候选核心问题": unique(peer.question_names.get(q, q) for q in peer.core),
           "本品价值主张": anchor.proposal, "候选价值主张": peer.proposal, "本品候选价值驱动因素": anchor.drivers,
           "候选价值驱动因素": peer.drivers,
           "共同战场": unique(sorted(set().union(*(m.left.fields & m.right.fields for m in match)))),
           "共同任务": unique(sorted(set().union(*(m.left.tasks & m.right.tasks for m in match)))),
           "共同场景": unique(sorted(set().union(*(m.left.scenes & m.right.scenes for m in match)))),
           "共同客群": unique(sorted(set().union(*(m.left.audiences & m.right.audiences for m in match)))),
           "历史对照或原声共现": unique(k + " " + s for k, s in external),
           "本品当周有监测报价": checks.get(anchor.sku, "未提供"), "候选当周有监测报价": checks.get(peer.sku, "未提供"),
           "价格比较": "已比较同周同渠道成交价" if any(v[0] is not None for v in budgets.values()) else "跳过，缺同周同渠道成交价"}
    core = [m for m in match if m.left.question in anchor.core]
    secondary = []
    if settings:
        secondary = [m for m in match if m.left.question not in anchor.core and m.left.priority == 1]
    elif core and status == "认定":
        extra, _ = matches(anchor, peer, cfg, business, cross_form=scope == CROSS_FORM, focused=True)
        if scope == CROSS_FORM:
            extra = [m for m in extra if m.left.criterion in cfg["different_form"]["criteria"]]
        secondary = secondary_matches(core, extra, anchor)
    row.update({
        "核心原始依据": unique(trace_reason(r) for rs in anchor.by_code.values() for r in rs if r.question in anchor.core),
        "核心匹配依据": unique(f"{m.outcome} | {trace_reason(m.left)} ↔ {trace_reason(m.right)}" for m in core),
        "未回应本品核心问题": unique(f"{q} {anchor.question_names.get(q, '')}" for q in anchor.core
                               if all(m.left.question != q for m in core)),
        "对象利益回查": scoped_traces(anchor, peer),
        "重点比较依据": unique(f"{m.outcome} | {trace_reason(m.left)} ↔ {trace_reason(m.right)}" for m in secondary),
        "重点计分事实": unique(sorted({m.outcome for m in secondary})),
        "重点比较胜场": "", "重点比较对手数": "", "重点比较分": "",
    })
    features = scoring_facts(match)
    if focused and any(m.left.question in anchor.core for m in match):
        features.add("回应本品核心购买问题")
    if evaluation is not None:
        roles = {0: "辅助", 1: "重点", 2: "核心"}
        row.update({
            "比较路径": evaluation["route"], "已证利益分": evaluation["points"],
            "本品规格量值": anchor.row.get("额定能力原值", ""), "候选规格量值": peer.row.get("额定能力原值", ""),
            "回应核心数": evaluation["core_count"], "回应重点数": evaluation["focus_count"],
            "回应辅助数": evaluation["support_count"],
            "核心利益分": evaluation["core_count"] * settings["weights"]["core"],
            "重点利益分": evaluation["focus_count"] * settings["weights"]["focus"],
            "辅助利益分": min(evaluation["support_count"] * settings["weights"]["support"], settings["support_cap"]),
            "整机逐项依据": unique(f"{'补充卖点' if m.left.from_claim_review else roles[m.left.priority]} {trace_reason(m.left)} ↔ "
                                f"{'补充卖点' if m.right.from_claim_review else roles[m.right.priority]} {trace_reason(m.right)}" for m in match),
        })
        features = {m.outcome for m in match}
    row["计分事实"] = unique(sorted(features)) if status == "认定" else ""
    row["计分理由明细"] = json.dumps([
        dict(id=proof_key(m.left, m.right), reason=m.outcome, condition=m.condition,
             anchor=reason_proof(m.left), candidate=reason_proof(m.right))
        for m in match
    ], ensure_ascii=False, separators=(",", ":"))
    row["规格通过"] = "是" if scope in ADMISSIBLE_SCOPES or alternative else "否"
    if alternative:
        row["短缺复核"] = alternative.basis
        if scope not in ADMISSIBLE_SCOPES:
            row["规格关系"] = alternative.basis
        if alternative.price_note:
            row["价格比较"] += "；" + alternative.price_note
    if lower_price:
        row["价格比较"] += "；" + unique(lower_price) + "价格低于常规价带，以接近规格和多项共同理由列为较低价替代"
    for ch in chs:
        for i, label in zip(ids, ("本品", "候选")):
            row[ch + label + "价"] = "" if (i, ch) not in prices else f"{prices[i,ch]:.2f}"
            row[ch + label + "价格依据"] = ref_ids.get((i, ch), "")
        row[ch + "预算"] = budgets[ch][2]
        row[ch + "分"] = ""
    if cfg.get("similarity_rules"):
        if fit is None:
            fit = similarity.from_linked_reasons(anchor, peer, match, cfg["decision_similarity"], budgets, prices, chs)
            row["相似度证据口径"] = "以本款全部核心及重点问题的已证对应计算"
        else:
            row["比较路径"] = alternative.basis if alternative else "已证购买理由相似度"
            row["相似度证据口径"] = "已配置理由覆盖本款核心及重点问题"
        row.update(similarity.columns(fit))
        return dict(row=row, similarity=fit)
    if evaluation is not None:
        if "purchase_fit" in settings:
            fit = purchase_fit(anchor, peer, match, evaluation, prices, chs, settings)
            fit["discount"] = bool(lower_price)
            row["排名核心理由"] = unique(m.left.question + " " + m.left.name for m in match if m.left.question in anchor.core)
            row["排名重点理由"] = unique(m.left.question + " " + m.left.name for m in match
                                    if m.left.question not in anchor.core and m.left.priority == 1)
            row["需求规格依据"] = unique(fit["basis"])
            row["整机规格差距档"] = "" if fit["size"] is None else fit["size"]
            row["需求规格差距档"] = unique(f"{k} {v}" for k, v in fit["specs"].items())
            row["同渠道价差档"] = unique(f"{ch} {v}" for ch, v in fit["price"].items())
            row["双方重要理由数"], row["辅助利益封顶分"] = fit["secondary"]
            row["利益对象依据"] = unique(f"{m.left.question} {m.left.comparison_context} ↔ {m.right.question} {m.right.comparison_context}"
                                     for m in match if m.left.comparison_context)
            rank_budgets = {ch: (True, *value[1:]) if ch in lower_price else value for ch, value in budgets.items()}
            return dict(row=row, channels=qualified, budgets=rank_budgets, features=features, purchase_fit=fit)
        return dict(row=row, channels=qualified, budgets=budgets, features=features, purchase_points=evaluation["points"])
    return dict(row=row, channels=qualified, budgets=budgets, features=features,
                core_signature=frozenset((m.left.question, m.outcome) for m in core),
                secondary_features={m.outcome for m in secondary})


def export_csv(path, rows, header):
    output = (gzip.open(path, "wt", encoding="utf-8-sig", newline="", compresslevel=2)
              if path.suffix == ".gz" else path.open("w", encoding="utf-8-sig", newline=""))
    with output as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def overview_report(brand, period, overview, portfolio=False, use_fit=False, similarity_weights=None):
    ordered = sorted(overview, key=lambda r: (r["基础市场"], -r["认定"], r["本品SKU"]))
    lines = [f"# {brand}竞品核对 · {period}", "",
             "按同一购买问题、适用范围和双方直接证据认定。只在有同周同渠道成交价时核对预算。",
             "逐题已证取舍列标明客户优先考虑哪个利益时两款可比。完整购买意图、双方原文编号、渠道价格及计分事实见逐款竞品全榜。",
             "综合分按榜内两两比较的已证优势计分。三款都有同渠道价时加入价格，其余比较只用购买利益。原主分相同且整档回应了本品相同核心问题时，按独立重点因素严格多于同档对手的次数排序，同胜场并列。", "",
             "| 基础市场 | 本品型号 | 候选 | 认定 | 待核 | 排除 | 其中跳过价格的认定项 | 最高分候选（含并列） |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    if portfolio:
        lines[2:5] = [
            "逐款核对核心、重点和辅助购买理由。双方具有直接依据的两项独立利益可支持整机替代，至少一项须为双方重要购买理由。",
            "逐对明细保留每个已证购买问题、双方卖点和引文。原核心未命中时单列未回应的问题及其他入围理由。",
            "综合分为榜内两两比较的胜率。以整机利益分比较，沿用同期同渠道预算和价带距离，有效证据相同可并列。"]
    if use_fit:
        lines[4] = "在可行渠道内先比较各自能回应的核心、重点理由，再比与需求有关的规格及同渠道实际价差。只有各项都无明显劣势且有一项更接近时获胜，最后才比较配套证据。同胜率保留并列。"
    if similarity_weights:
        lines[2:5] = [
            "启用证据相似度时，逐对核对购买理由的直接证据、整机规格和同周同渠道实价。",
            "同一购买理由按完全回应、部分回应或暂无直接证据各计一次。逐对核对表保留分项及双方原文。",
            "综合分按可比分项的权重折算至百分制。分数相同保留并列。专项判据覆盖不足时使用本款完整的核心、重点购买理由计算。",
        ]
    for r in ordered:
        cells = [r[k] for k in ("基础市场", "本品型号", "候选", "认定", "待核", "排除", "认定且跳过价格")]
        cells.append(r["最高分竞品（含并列）"] or "—")
        lines.append("| " + " | ".join(str(x).replace("|", "／") for x in cells) + " |")
    return "\n".join(lines) + "\n"


def run(config, bindings, anchor_skus=None, *, rejected_proofs=None, review_holds=None):
    (brand, out, cfg, market, products, prices, quantities, refs, references, cuts, size_map,
     snapshot, hashes, checks, revised) = load(config, bindings)
    anchors = [p for p in products.values() if p.row["品牌"] == brand]
    require(bool(anchors), "本品品牌没有 SKU")
    minimum = cfg.get("minimum_competitors", 3)
    require(type(minimum) is int and minimum >= 3, "每款最低竞品数须至少为 3")
    family = {brand}.union(*(group for group in cfg["brand_groups"] if brand in group))
    results, overview = [], []
    disputed = set()
    all_decisions = False
    pool_rule = None
    peers = [p for p in products.values() if p.row["品牌"] not in family]
    batch = json.loads(bindings.read_bytes())
    if "pool_recheck" in batch:
        require(batch["pool_recheck"] is True and "excel_scope" in batch, "短缺复核必须绑定全机型池")
        rules = json.loads(Path(__file__).with_name("pool_alternatives.json").read_bytes())
        pool_rule = rules.get(cfg["category_code"])
        if pool_rule:
            hashes["pool_alternative"] = content_hash(pool_rule)
    rejected_proofs = rejected_proofs or {}
    if rejected_proofs:
        require(set(rejected_proofs) <= {p.sku for p in anchors}
                and all(set(rejected_proofs[sku]) <= {p.sku for p in peers} for sku in rejected_proofs),
                "竞品复核反馈超出本品与外牌名单")
        hashes["rejected_proofs"] = content_hash(rejected_proofs)
    if "excel_scope" in batch:
        scope_path = bindings.parent / batch["excel_scope"]
        raw = scope_path.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == hashes["excel_scope"], "运行中 Excel 名单发生变化")
        scope = json.loads(raw)
        home, pool = set(scope["anchors"]), set(scope["candidates"])
        require(not home & pool and home | pool == products.keys(), "Excel 本品与外牌范围须完整对应本批事实")
        if batch.get("pool_recheck"):
            disputed = set(scope.get("measurement_conflicts", {}))
            all_decisions = scope.get("purchase_decisions") is True
            excluded = set(scope["excluded"])
            require(excluded <= home and content_hash(sorted(products.keys() - excluded)) == scope["pool_sha256"],
                    "机型池排除项或清单摘要不符")
            require(pool == {p.sku for p in peers} - excluded, "机型池外牌或集团范围不符")
            home = {p.sku for p in anchors} - excluded
            require(home == set(scope["eligible_anchors"]), "机型池品牌主体与事实分区不一致")
        anchors = [p for p in anchors if p.sku in home]
        peers = [p for p in peers if p.sku in pool]
        require(anchors and peers, "Excel 本品名单或品牌组过滤后的候选为空")
    if anchor_skus is not None:
        selected = set(anchor_skus)
        require(selected and len(selected) == len(anchor_skus), "定向本品 SKU 为空或重复")
        require(selected <= {p.sku for p in anchors}, "定向 SKU 不属于已核对的本品名单")
        anchors = [p for p in anchors if p.sku in selected]
    rechecks = {}
    choices = {}
    if pool_rule or all_decisions:
        groups, needs = (json.loads(Path(__file__).with_name(name).read_bytes()).get(cfg["category_code"], default)
                         for name, default in (("choice_groups.json", []), ("choice_needs.json", {})))
        hashes["choice_rules"] = content_hash([groups, needs])
    if review_holds:
        require(batch.get("pool_recheck") and set(review_holds) <= {p.sku for p in anchors}
                and all(set(ids) <= {p.sku for p in peers} for ids in review_holds.values()),
                "复核待定项超出机型池")
        hashes["review_holds"] = content_hash(review_holds)
    for a in anchors:
        allow_cross_form = not any(size_scope(a.row, b.row, size_map, market) == "同基础市场" for b in peers)
        scoped = []
        for b in peers:
            scope, note = comparison_scope(a, b, size_map, market, cfg, allow_cross_form)
            if scope:
                scoped.append((b, scope, note))
        def compare_peer(peer, focused=False, recheck=False):
            b, scope, note = peer
            return compare(a, b, scope, cfg, market, cuts[a.row["基础市场"]], prices, refs, references, checks, note,
                           focused, rejected_proofs.get(a.sku, {}).get(b.sku, ()), recheck=recheck,
                           pool_rule=pool_rule if recheck and not disputed.intersection((a.sku, b.sku)) else None)

        items = [compare_peer(peer) for peer in scoped]
        admitted = [i for i in items if i["row"]["结论"] == "认定"]
        usable = None
        if batch.get("pool_recheck") and cfg.get("decision_portfolio"):
            held = set((review_holds or {}).get(a.sku, ()))
            usable = recheck_size(a.sku, {i["row"]["候选SKU"] for i in admitted}, disputed | held, minimum)
        if usable is not None:
            before = len(admitted)
            existing = {p.sku for p, _, _ in scoped}
            for b in peers:
                if b.sku in existing:
                    continue
                condition = form_candidate(a, b, cfg["category_code"])
                if condition:
                    scoped.append((b, CHANGE_FORM, condition))
                    items.append(compare_peer(scoped[-1]))
            for pos, item in enumerate(items):
                if item["row"]["结论"] == "待核" and item["row"].get("计分理由明细", "[]") != "[]":
                    peer, relation, note = scoped[pos]
                    if relation == "相邻规格，适用范围待核" and (condition := form_candidate(a, peer, cfg["category_code"])):
                        relation, note = CHANGE_FORM, condition
                    checked = compare_peer((peer, relation, note), recheck=True)
                    if checked["row"].get("短缺复核"):
                        items[pos] = checked
                        admitted.append(checked)
            rechecks[a.sku] = dict(before=before, usable_before=usable, after=len(admitted),
                                    added={i["row"]["候选SKU"]: i["row"]["短缺复核"]
                                           for i in admitted if i["row"].get("短缺复核")})
        if not cfg.get("decision_portfolio") and len(admitted) < minimum and cfg.get("allow_focused_recheck"):
            items = [compare_peer(peer, focused=True) for peer in scoped]
            admitted = [i for i in items if i["row"]["结论"] == "认定"]
        elif not cfg.get("decision_portfolio") and len(admitted) < minimum and cfg.get("review_focused_if_short"):
            for pos, (candidate, original) in enumerate(zip(scoped, items)):
                if original["row"]["结论"] != "待核":
                    continue
                review = compare_peer(candidate, focused=True)
                row = review["row"]
                if row["结论"] == "认定" and "按重点购买问题比较" in row["逐题已证取舍"]:
                    row["结论"] = "待核"
                    row["认定或未认定原因"] = "仅重点购买问题有共同依据，核心购买问题仍待核。"
                    row["计分事实"] = ""
                    items[pos] = review
        qty = {c: quantities.get((a.sku, c), 0) for c in market["channels"]}
        use_fit = "purchase_fit" in cfg.get("decision_portfolio", {})
        if any("similarity" in item for item in items):
            similarity.rank(admitted)
        elif use_fit:
            rank_by_fit(admitted, qty)
        else:
            rank(admitted, qty)
        for item in admitted:
            r = item["row"]
            r.update(名次=item["rank"], 综合分=f"{item['score']:.2f}")
            if "focus_peers" in item:
                r["重点比较胜场"] = item["focus_wins"]
                r["重点比较对手数"] = item["focus_peers"]
                r["重点比较分"] = f"{100 * item['focus_wins'] / item['focus_peers']:.2f}"
            r.update({c + "分": f"{s:.2f}" for c, s in item["scores"].items()})
        items.sort(key=lambda i: ({"认定": 0, "待核": 1, "排除": 2}[i["row"]["结论"]],
                                  i.get("rank", 0), i["row"]["候选SKU"]))
        rows = [i["row"] for i in items]
        if pool_rule or all_decisions:
            excluded = set((review_holds or {}).get(a.sku, ()))
            eligible = {item["row"]["候选SKU"] for item in admitted} - disputed - excluded
            if all_decisions or len(eligible) < minimum or a.sku in disputed or a.offer_conflicts:
                ranked = {i["row"]["候选SKU"]: i["rank"] for i in admitted if i["row"]["候选SKU"] in eligible}
                choices[a.sku] = shortlist(a, peers, groups, needs, market, cuts[a.row["基础市场"]],
                                           prices, refs, disputed, excluded | set(rejected_proofs.get(a.sku, {})),
                                           limit=12 if all_decisions else 6,
                                           ranked=ranked if all_decisions else None,
                                           room=cfg["category_code"] == "AC")
        results.extend(rows)
        counts = Counter(r["结论"] for r in rows)
        overview.append({"本品SKU": a.sku, "本品型号": a.row["型号"], "基础市场": a.row["基础市场"],
                         "本品价值主张": a.proposal, "候选": len(items), "认定": len(admitted),
                         "待核": counts["待核"], "排除": counts["排除"],
                         "有同期价格": "是" if any(qty.values()) else "否",
                         "当周有监测报价": checks.get(a.sku, "未提供"),
                         "认定且跳过价格": sum(r["价格比较"].startswith("跳过") for r in rows if r["结论"] == "认定"),
                         "最高分竞品（含并列）": unique(r["候选品牌"] + " " + r["候选型号"] for r in rows if r["名次"] == 1),
                         **{c+"本品销量": n for c, n in qty.items()}})
    out.mkdir(parents=True, exist_ok=True)
    header = list(dict.fromkeys(key for row in results for key in row)) or [
        "本品SKU", "候选SKU", "候选型号", "结论", "名次", "综合分"]
    export_csv(out / "逐款竞品全榜.csv", [r for r in results if r["结论"] == "认定"], header)
    compact = batch.get("pool_recheck") and batch.get("compact_audits") is True
    export_csv(out / ("逐对候选核验.csv.gz" if compact else "逐对候选核验.csv"), results, header)
    export_csv(out / "本品汇总.csv", overview, list(overview[0]))
    (out / "品牌竞品概览.md").write_text(overview_report(
        brand, market["period"], overview, bool(cfg.get("decision_portfolio")), use_fit,
        cfg.get("decision_similarity", {}).get("weights")), encoding="utf8")
    summary = dict(project_id=cfg["project_id"], category_code=cfg["category_code"], version=cfg["version"],
                   brand=brand, period=market["period"], snapshot=snapshot, price_bands=cuts, input_hashes=hashes,
                   revised_profiles=revised, selected_anchor_skus=sorted(anchor_skus) if anchor_skus else None,
                   anchors=len(anchors), candidates=len(results), statuses=dict(Counter(r["结论"] for r in results)),
                   uncovered=[r["本品SKU"] for r in overview if not r["认定"]],
                   minimum_competitors=minimum,
                   below_minimum={r["本品SKU"]: r["认定"] for r in overview if r["认定"] < minimum},
                   review_status="算法认定，待业务审阅", excluded_brand_group=sorted(family))
    if batch.get("pool_recheck"):
        summary["coverage_rechecks"] = rechecks
        summary["review_holds"] = review_holds or {}
        summary["offer_unit_pending"] = sorted(p.sku for p in anchors if p.offer_conflicts)
        if choices:
            summary["choice_candidates_sha256"] = content_hash(choices)
            (out / "选购方案候选.json").write_text(json.dumps(choices, ensure_ascii=False), encoding="utf8")
    if cfg.get("similarity_rules"):
        summary["similarity_weights"] = cfg["decision_similarity"]["weights"]
    (out / "运行摘要.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--anchor-sku", action="append", help="只重算指定本品，可重复，保留完整外牌候选池")
    args = parser.parse_args()
    s = run(args.config, args.bindings, args.anchor_sku)
    print(s["anchors"], s["candidates"], s["statuses"])
    if s["below_minimum"]:
        gaps = "、".join(f"{sku}({n}款)" for sku, n in s["below_minimum"].items())
        parser.exit(2, f"竞品覆盖不足 {s['minimum_competitors']} 款，须回查候选范围与事实依据：{gaps}\n")
