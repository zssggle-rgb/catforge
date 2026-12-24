"""Project an approved market review; all evidence addresses are scoped to the original SKU."""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for tool in ("common_claim_graph", "value_battlefields", "audience_groups"):
    sys.path.insert(0, str(ROOT / "tools" / tool))
from common import Facts, Graph, dependency, freeze_graph, load_review, read, require
from audiences import evidence, grouped, roster
from demand_review import ROLES
from markets import load_facts
from publish import canonical, hash_of, load_package

FIELDS, MEMBERS, SKUS, QUESTIONS, PATHS, OVERLAPS, PAIRS = (
    "品类价值战场.csv", "战场成员.csv", "逐款归属.csv", "逐题去向.csv", "逐条购买依据.csv", "跨场交集.csv", "逐对可比.csv")
TABLES = (FIELDS, MEMBERS, SKUS, QUESTIONS, PATHS, OVERLAPS, PAIRS)
OTHER = ("研究参考.json", "语义审阅工作单.json")
UPSTREAM = ("parsed", "audience", "scene", "task", "criterion")


def values(text):
    return text.split(" | ") if text else []


def indexed(rows, *fields):
    result = {tuple(row[f] for f in fields): row for row in rows}
    require(len(result) == len(rows), "审阅表有重复记录 " + str(fields))
    return result


def json_lines(directory, name):
    with (directory / name).open(encoding="utf-8") as stream:
        yield from map(json.loads, stream)


class Upstream:
    def __init__(self, category, opt, cfg, facts, review, scope):
        self.graphs, self.references = {}, {}
        self.points, self.dimensions, self.standards = {}, {}, {}
        self.audiences = defaultdict(list)
        for key in UPSTREAM:
            _, _, manifest, projection, folder = dependency(category, opt, cfg, key)
            require(manifest["scope"] == scope and manifest["fact_manifest_hash"] == hash_of(facts), "上游快照不符 " + key)
            self.graphs[key] = dict(entry=projection.root, manifest=manifest)
            for node in json_lines(folder, "nodes.jsonl"):
                uid, kind, data = node["id"], node["kind"], node["data"]
                if kind == "batch":
                    continue
                slug = projection.by_id[uid]
                self.references[uid] = (uid, slug, projection.proofs[slug])
                if kind == "sku_parsed_selling_point":
                    self.points[data["sku"], data["id"]] = uid
                elif kind in ("sku_parsed_scene", "sku_parsed_task"):
                    local = data["scene_id"] if kind == "sku_parsed_scene" else data["task_id"]
                    self.dimensions[data["sku"], local] = uid
                elif kind == "sku_purchase_standard":
                    self.standards[tuple(data["key"])] = uid
            if key == "audience":
                for edge in json_lines(folder, "edges.jsonl"):
                    for event in edge["evidence"]:
                        if event["relation"] == "面向目标客群":
                            self.audiences[event["sku"], event["audience_id"]].append(edge["to"])
        criterion = self.graphs["criterion"]["manifest"]
        require(criterion["approved_review_sha256"] == review["criteria_sha256"] and
                all(criterion["upstream"][k] == self.graphs[k] for k in UPSTREAM if k != "criterion"),
                "获批战场引用的关注点或其上游与绑定不一致")

    def ref(self, g, uid):
        g.facts.used[uid] = self.references[uid]
        return uid


def memberships(rows, review):
    fields = grouped(rows[FIELDS], "战场编码")
    skus = grouped(rows[SKUS], "SKU")
    questions = indexed(rows[QUESTIONS], "SKU", "问题编号")
    members = indexed(rows[MEMBERS], "SKU", "战场编码")
    paths, reasons = defaultdict(list), defaultdict(list)
    indexed(rows[PATHS], "SKU", "问题编号", "题内序号", "关注点编号", "卖点编号")
    for row in rows[PATHS]:
        sku, qid = row["SKU"], row["问题编号"]
        q = questions[sku, qid]
        require(all(q[k] == row[k] for k in ("基础市场", "角色", "购买问题", "因素名称")), "路径与本题不符")
        paths[sku, qid].append(row)
        for code in values(row["战场编码"]) + values(row["条件归属"]):
            require(fields[code]["基础市场"] == row["基础市场"] and row["卖点编号"] and row["原文依据"], "战场缺少本市场直接依据")
        for code in values(row["战场编码"]):
            reasons[sku, code].append(row)
    require(reasons.keys() == members.keys(), "逐条依据与成员表不符")
    sku_fields, field_roles = defaultdict(dict), defaultdict(Counter)
    for (sku, code), member in members.items():
        support = reasons[sku, code]
        role = min((r["角色"] for r in support), key=ROLES.index)
        keys = {"/".join((r["问题编号"], r["关注点编号"], r["卖点编号"])) for r in support}
        require(role == member["最强角色"] and keys == set(values(member["直接依据"]))
                and {r["问题编号"] + " " + r["角色"] for r in support} == set(values(member["购买问题"]))
                and fields[code]["价值战场"] == member["价值战场"] and skus[sku]["基础市场"] == fields[code]["基础市场"],
                "成员角色或支撑明细不符 " + sku)
        sku_fields[sku][code] = role
        field_roles[code][role] += 1
    for key, q in questions.items():
        require(set(values(q["战场编码"])) == {c for r in paths[key] for c in values(r["战场编码"])}
                and skus[key[0]]["基础市场"] == q["基础市场"], "逐题归属不符")
    question_counts = Counter(k[0] for k in questions)
    for sku, row in skus.items():
        roles = sku_fields[sku]
        require(set(values(row["战场编码"])) == roles.keys() and int(row["战场数"]) == len(roles)
                and int(row["购买问题数"]) == question_counts[sku]
                and int(row["核心战场数"]) == sum(r == ROLES[0] for r in roles.values())
                and row["最强角色"] == min(roles.values(), key=ROLES.index, default="未归属"),
                "逐款归属不符 " + sku)
    for code, row in fields.items():
        roles = field_roles[code]
        cross = sum(code in v and len(v) > 1 for v in sku_fields.values())
        require([roles[r] for r in ROLES] == [int(row[k]) for k in ("核心", "重点", "辅助")] and
                sum(roles.values()) == int(row["成员SKU数"]) and cross == int(row["其中跨场"]), "战场规模不符 " + code)
    counts = dict(sample=len(skus), battlefields=len(fields), battlefield_memberships=len(members), questions=len(questions),
                  covered=sum(bool(v) for v in sku_fields.values()), cross_field=sum(len(v) > 1 for v in sku_fields.values()))
    require(all(review[k] == v for k, v in counts.items()), "战场覆盖与获批回执不符")
    return fields, skus, questions, paths, members, sku_fields


def attach_profile(g, up, sku, doc, sku_page, questions, paths, field_ids, question_ids):
    groups, items = {}, grouped(doc["items"], "id")
    for group in doc["产品定义画像"]["产品分组"]:
        mid = group["编号"]
        groups[mid] = g.node("sku_product_group", [sku, mid], group["顾客利益"] or group["角色"],
                             dict(sku=sku, detail=group))
        g.link(sku_page, group["角色"], groups[mid], dict(sku=sku, group=mid))
        for sid in group["卖点明细"]:
            g.link(groups[mid], "产品分组卖点", up.ref(g, up.points[sku, sid]), dict(sku=sku, group=mid, point=sid))
    for q in doc["购买决策因素画像"]["购买问题"]:
        qid = q["编号"]
        row, detail = questions[sku, qid], paths[sku, qid]
        require(row["购买问题"] == q["购买问题"] and row["角色"] == q["本款角色"] and
                int(row["选择标准数"]) == len(q["选择标准"]), "购买问题与原画像不符")
        node = g.node("sku_battlefield_question", [sku, qid], row["购买问题"],
                      dict(detail=row, paths=detail, role_evidence=q["角色依据"], audiences=q["目标客群"]))
        question_ids[sku, qid] = node
        base = dict(sku=sku, question=qid)
        g.link(sku_page, "本款购买问题", node, base)
        for field in ("使用场景", "用户任务"):
            for local in q[field]:
                g.link(node, field, up.ref(g, up.dimensions[sku, local]), dict(base, local=local))
        for aid in q["目标客群"]:
            for uid in up.audiences[sku, aid]:
                g.link(node, "同题目标客群", up.ref(g, uid), dict(base, local=aid))
        for path in detail:
            pos, cid, sid = int(path["题内序号"]), path["关注点编号"], path["卖点编号"]
            st = q["选择标准"][pos - 1]
            require(pos > 0 and cid == st["关注点"] and st["选择标准"] == path["选择标准"]
                    and (sid in st["直接回应"] if sid else not st["直接回应"]), "逐条依据与本款标准不符")
            key = dict(base, position=pos, criterion=cid)
            g.link(node, "采用本款选择标准", up.ref(g, up.standards[sku, qid, cid, pos]), key)
            for mid in st.get("产品分组", []):
                g.link(node, "本题回应产品分组", groups[mid], dict(key, group=mid))
            for pre in st.get("比较前提", []):
                g.link(node, "比较前提", up.ref(g, up.points[sku, pre]), dict(key, point=pre))
            if sid:
                quotes = evidence(items[sid], doc["source_slots"])
                require(items[sid]["name"] == path["直接卖点"] and path["厂家引文"] == " ｜ ".join(v["quote"] for v in quotes)
                        and values(path["原文依据"]) == list(dict.fromkeys(v["evidence_id"] for v in quotes)), "卖点或厂家原文不符")
                g.link(node, "直接回应购买问题", up.ref(g, up.points[sku, sid]), dict(key, point=sid))
            for column, relation in (("战场编码", "购买问题支持入场"), ("条件归属", "有条件待核")):
                for code in values(path[column]):
                    ev = dict(key, field=code, point=sid, role=row["角色"])
                    g.link(field_ids[code], relation, node, ev)
    for driver in doc.get("候选价值驱动因素", []):
        did, qid = driver["编号"], driver["客户需求"]
        uid = g.node("sku_candidate_value_driver", [sku, did], driver["名称"], dict(sku=sku, detail=driver))
        ev = dict(sku=sku, driver=did, question=qid)
        g.link(question_ids[sku, qid], "候选价值驱动因素", uid, ev)
        for kind in ("本款价值主张", "回应产品分组"):
            for mid in driver[kind]:
                g.link(uid, kind, groups[mid], dict(ev, group=mid))
        for kind in ("直接回应卖点", "比较前提卖点"):
            for sid in driver[kind]:
                g.link(uid, kind, up.ref(g, up.points[sku, sid]), dict(ev, point=sid))


def attach_comparisons(g, rows, field_ids, sku_ids, sku_fields, skus, period, prices, price_facts):
    for row in rows[OVERLAPS]:
        a, b = row["战场一"], row["战场二"]
        common = {s for s, roles in sku_fields.items() if a in roles and b in roles}
        require(a != b and common == set(values(row["SKU"])) and len(common) == int(row["共同SKU数"]), "跨场交集不符")
        g.link(field_ids[a], "战场成员交集", field_ids[b], dict(detail=row))
    seen = set()
    for row in rows[PAIRS]:
        a, b = row["SKU甲"], row["SKU乙"]
        key = (row["渠道"], *sorted((a, b)))
        shared = sku_fields[a].keys() & sku_fields[b].keys()
        require(a != b and key not in seen and shared and shared == set(values(row["共同战场"]))
                and skus[a]["基础市场"] == skus[b]["基础市场"] == row["基础市场"]
                and all(float(row[k]) > 0 for k in ("价格甲", "价格乙")), "同渠道可比条件不符")
        seen.add(key)
        uid = g.node("market_price_comparison", list(key), a + " / " + b + " · " + row["渠道"],
                     dict(detail=row, period=period))
        for sku, column in ((a, "价格甲"), (b, "价格乙")):
            g.link(uid, "同渠道可比型号", sku_ids[sku], dict(sku=sku))
            price_key = (sku, row["渠道"])
            require(round(prices[price_key], 2) == float(row[column]), "对比价格与本期零售事实不符")
            g.link(uid, "同渠道价格依据", g.facts.ref(price_facts[price_key]), dict(sku=sku, period=period, price=row[column]))
        for code in sorted(shared):
            g.link(uid, "可比款共同战场", field_ids[code], dict(code=code))


def attach_research(g, category, opt, fc, fm, review):
    raw = opt["research"].read_bytes()
    report = json.loads(raw)
    require(hashlib.sha256(raw).hexdigest() == review["market_research_sha256"], "市场研究报告版本不符")
    _, _, manifest, projection, folder = dependency(category, opt, fc, "industry")
    require(manifest["fact_manifest_hash"] == hash_of(fm) and manifest["research_hash"] == hash_of(report),
            "行业知识图与获批市场研究不符")
    segments = grouped(report["market_segments"], "id")
    refs = grouped(read(opt["review"] / "研究参考.json"), "id")
    require(all(segments[k] == r for k, r in refs.items()), "研究参考与报告原项不符")
    matched = set()
    for node in json_lines(folder, "nodes.jsonl"):
        rid = node["data"].get("record")
        if node["kind"] == "assertion" and rid in refs:
            uid = node["id"]
            slug = projection.by_id[uid]
            g.facts.used[uid] = (uid, slug, projection.proofs[slug])
            g.link(g.root, "市场划分研究参考", uid, dict(record=rid, topic=refs[rid]["title"], scope="研究参考"))
            matched.add(rid)
    require(matched == refs.keys(), "行业知识图缺少本次引用的研究记录")
    return dict(entry=projection.root, manifest=manifest)


def prepare(category, opt):
    review, rows = load_review(opt["review"], opt["approved_review_sha256"], TABLES, OTHER)
    rules = opt["market_rules"].read_bytes()
    require(hashlib.sha256(rules).hexdigest() == review["rules_sha256"], "基础市场配置与获批版不符")
    rules = json.loads(rules)
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    docs, provenance = roster(opt["profiles"], category["scope"])
    scope = {k: review[k] for k in ("project_id", "category_code", "snapshot")}
    require(scope == dict(project_id=fc["project_id"], category_code=fm["category"], snapshot=fm["batch_key"])
            and all(review[k] == v for k, v in provenance.items()) and fm["output_sha256"]["nodes"] == review["facts_sha256"],
            "事实或画像版本与获批范围不一致")
    fields, skus, questions, paths, members, sku_fields = memberships(rows, review)
    require(docs.keys() == skus.keys(), "审定名单与画像不符")
    up = Upstream(category, opt, fc, fm, review, scope)
    facts = Facts(fc, fm, nodes)
    g = Graph(scope, opt["graph_name"], facts, opt["edition"], relation_name="价值战场关联")
    up.graphs["industry"] = attach_research(g, category, opt, fc, fm, review)
    attrs, prices, _, price_facts, _ = load_facts(opt["facts"], scope, skus, rules)
    markets, field_ids, sku_ids, question_ids = {}, {}, {}, {}
    market_specs = {}
    for m in rules["base_markets"]:
        name = m["name"]
        market_specs[name] = m["specs"]
        markets[name] = g.node("base_market", [m.get("code", name)], name, dict(name=name, specs=m["specs"],
                                spec_fields=rules["spec_fields"]))
        g.link(facts.ref(facts.category), "品类基础市场", markets[name], dict(market=name))
        g.link(g.root, "收录基础市场", markets[name], dict(market=name))
    for code, row in fields.items():
        field_ids[code] = g.node("value_battlefield", [code], row["价值战场"], dict(detail=row))
        g.link(markets[row["基础市场"]], "细分价值战场", field_ids[code], dict(code=code))
    for sku, row in skus.items():
        require(row["品牌"] == docs[sku]["brand"] and row["型号"] == docs[sku]["model"], "本款品牌或型号与画像不符")
        sku_ids[sku] = facts.sku(sku, row["型号"])
        if row["基础市场"]:
            g.link(sku_ids[sku], "所属基础市场", markets[row["基础市场"]], dict(detail=row))
            require([attrs[sku].get(k, "") for k in rules["spec_fields"]] in market_specs[row["基础市场"]], "本款规格与基础市场不符")
            for field in rules["spec_fields"]:
                if (sku, field) in facts.params:
                    g.link(markets[row["基础市场"]], "基础市场规格依据", facts.ref(facts.params[sku, field]["id"]),
                           dict(sku=sku, field=field))
        for code in sku_fields[sku]:
            g.link(sku_ids[sku], "参与价值战场", field_ids[code], dict(detail=members[sku, code]))
        attach_profile(g, up, sku, docs[sku], sku_ids[sku], questions, paths, field_ids, question_ids)
    require(question_ids.keys() == questions.keys(), "画像购买问题未完整投影")
    attach_comparisons(g, rows, field_ids, sku_ids, sku_fields, skus, review["period"], prices, price_facts)
    audit = dict(markets=markets, fields=field_ids, skus=sku_ids, questions={canonical(k): v for k, v in question_ids.items()})
    counts = Counter(v["relation"] for edge in g.edges.values() for v in edge["evidence"])
    return freeze_graph(g, opt, fc, opt["edition"], audit, dict(upstream=up.graphs, previous=opt.get("previous"),
        fact_manifest_hash=hash_of(fm), approved_review_sha256=opt["approved_review_sha256"], review_status="approved",
        evidence_counts=dict(counts), review_version=review["version"], source_sha256=review["source_sha256"]))
