"""Build a category-scoped research graph with references to immutable fact pages."""

import json
import unicodedata
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fact_graph"))
from publish import page_for
from review import hash_of

RESEARCH_SECTIONS = (
    "knowledge",
    "market_segments",
    "observations",
    "brand_assessments",
    "brand_classifications",
    "decisions",
    "sku_examples",
    "competitive_references",
    "sample_comparisons",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Facts:
    def __init__(self, cfg, manifest, nodes, index=None):
        self.cfg, self.batch = cfg, manifest["batch_key"]
        self.by_id = {n["id"]: n for n in nodes}
        self.skus, self.claims, self.params, self.brands = {}, {}, {}, {}
        self.statements = defaultdict(dict)
        self.used = {}
        for n in nodes:
            k, v = n["kind"], n["data"]
            if k == "category":
                self.category = n["id"]
            elif k == "batch":
                self.release = n["id"]
            elif k == "sku":
                self.skus[v["model_code"]] = n
            elif k in ("selling_point", "positioning", "audience_text"):
                self.statements[v["model_code"]][v["row_id"], v["slot"]] = n
                if k == "selling_point":
                    self.claims[v["model_code"], v["row_id"], v["slot"]] = n
            elif k == "parameter":
                self.params[v["model_code"], v["field"]] = n
            elif k == "brand":
                self.brands[v["brand_name"]] = n
        if index is not None:
            self.validate_index(index)

    def validate_index(self, index):
        seen, claims = set(), set()
        for line in index:
            row = json.loads(line)
            sku = row["sku"]
            require(sku not in seen and self.skus[sku]["data"]["model_name"] == row["model"], "SKU index differs")
            seen.add(sku)
            for item in row["claims"]:
                key = sku, item["row_id"], item["slot"]
                v = self.claims[key]["data"]
                require(
                    key not in claims and all(item[f] == v[f] for f in ("title", "description")),
                    "Claim index differs",
                )
                claims.add(key)
        require(seen == self.skus.keys() and claims == self.claims.keys(), "Incomplete SKU or claim index")

    def ref(self, uid):
        if uid not in self.used:
            page, proof = page_for(self.cfg, self.batch, self.by_id[uid])
            self.used[uid] = (uid, page["slug"], proof)
        return uid

    def sku(self, code, model=None, brand=None):
        n = self.skus[code]
        v = n["data"]

        def norm(x):
            return unicodedata.normalize("NFKC", x).casefold()

        require(model is None or norm(v["model_name"]) == norm(model), "Model differs from fact")
        names = v.get("registered_brand") or {}
        require(
            brand is None or brand in (names.get("brand_name"), names.get("sub_brand_name")),
            "Brand differs from fact",
        )
        return self.ref(n["id"])


class Graph:
    def __init__(self, scope, name, facts, edition, relation_name="行业知识关联"):
        self.scope, self.facts = scope, facts
        self.prefix = [scope["project_id"], scope["category_code"]]
        self.nodes, self.edges = {}, {}
        self.relation_name = relation_name
        self.root = self.node(
            "batch",
            ["release", edition],
            name + " · " + edition,
            {"version": edition, "scope": scope},
        )
        self.link(self.root, "所属品类", facts.ref(facts.category), {"snapshot": scope["snapshot"]})

    def node(self, kind, key, title, data=None):
        require(
            isinstance(title, str) and title.strip() and all(x != "" and x is not None for x in key),
            "Empty graph identity",
        )
        # Logical keys survive a new release. Native pages are versioned by the publication adapter.
        key = [*self.prefix, *key]
        uid = kind + "-" + hash_of(key)
        n = dict(kind=kind, key=key, id=uid, title=title, data=data or {})
        require(self.nodes.get(uid, n) == n, "Conflicting logical identity: " + title)
        self.nodes[uid] = n
        return uid

    def link(self, a, kind, b, evidence):
        # Native GBrain has one link per pair/type. Keep all business uses and evidence together.
        require(a != b and evidence, "Invalid graph relation")
        edge = self.edges.setdefault(
            (a, b), dict(kind="relation", name=self.relation_name, **{"from": a, "to": b}, evidence=[])
        )
        binding = {"relation": kind, **evidence}
        if binding not in edge["evidence"]:
            edge["evidence"].append(binding)

    def concept(self, kind, name):
        return self.node(kind, [name], name)


class Builder:
    def __init__(self, report, mapping, graph, dictionary=None):
        self.r, self.map, self.g, self.facts = report, mapping, graph, graph.facts
        self.dictionary = dictionary
        self.sources = {s["id"]: s for s in report["sources"]}
        require(len(self.sources) == len(report["sources"]), "Duplicate source IDs")
        self.terms, self.segments = {}, {}
        self.audit = {}

    def source(self, sid):
        s = self.sources[sid]
        if s["location"].startswith("fact-pack:"):
            return self.facts.ref(self.facts.release)
        return self.g.node("research_source", [s["location"], s["title"]], s["title"], s)

    def add_evidence(self, node, record, ids, origin):
        locators = defaultdict(list)
        for ref in record["evidence_refs"]:
            locators[ref["source_id"]].append(ref["locator"])
        require(ids and set(ids) <= locators.keys(), "Uncited source in " + record["id"])
        internal = [s for s in ids if self.sources[s]["location"].startswith("fact-pack:")]
        require(
            origin in ("external", "catforge", "fact")
            and (origin != "external" or not internal)
            and (origin != "fact" or len(internal) == len(ids)),
            "Incompatible source and attribution",
        )
        for sid in ids:
            self.g.link(
                node,
                "依据",
                self.source(sid),
                {"record": record["id"], "locators": locators[sid], "origin": origin},
            )

    def assertion(self, f, spec):
        rid, origin = f["id"], spec["origin"]
        value = spec["text"] if "text" in spec else f[spec.get("field", "result")]
        require(isinstance(value, str) and value.strip(), "Missing atomic statement: " + rid)
        meta = {k: f[k] for k in spec.get("fields", [])}
        data = dict(
            record=rid,
            origin=origin,
            statement=value,
            confidence=f["confidence"],
            review_status=f["review_status"],
            **meta,
            **spec.get("metadata", {}),
        )
        title = spec.get("title", f["title"])
        node = self.g.node("assertion", [rid, spec["key"]], title + " · " + value[:48], data)
        self.add_evidence(node, f, spec["sources"], origin)
        ev = {"record": rid, "origin": origin}
        self.g.link(self.g.root, "收录结论", node, ev)
        for k, name in spec.get("subjects", []):
            self.g.link(node, "描述对象", self.g.concept(k, name), ev)
        for brand in spec.get("brands", []):
            self.g.link(node, "所述品牌", self.facts.ref(self.facts.brands[brand]["id"]), ev)
        for sku in spec.get("skus", []):
            self.g.link(node, "本批型号", self.facts.sku(sku), ev)
        if f.get("brand") in self.facts.brands:
            self.g.link(node, "所述品牌", self.facts.ref(self.facts.brands[f["brand"]]["id"]), ev)
        for name in spec.get("series", []):
            series = self.g.node("series", [f["brand"], name], f["brand"] + " · " + name)
            self.g.link(node, "提及产品系列", series, ev)
            if f["brand"] in self.facts.brands:
                self.g.link(series, "所属品牌", self.facts.ref(self.facts.brands[f["brand"]]["id"]), ev)
        return node

    def term(self, f, sem, assertions):
        entry = self.g.node(
            "term",
            [f["id"]],
            f["title"],
            dict(
                record=f["id"],
                aliases=f.get("aliases", []),
                term_scope=f.get("term_scope"),
                brands=f.get("brands", []),
                definition=f["result"],
                comparison=f.get("comparison", f["use"]),
                review_status=f["review_status"],
            ),
        )
        self.terms[f["id"]] = entry
        ev = {"record": f["id"], "origin": "catforge"}
        self.g.link(self.g.root, "收录词义", entry, ev)
        for node in assertions:
            self.g.link(entry, "释义或比较依据", node, ev)
        for k, name in sem.get("concepts", []):
            self.g.link(entry, "解释", self.g.concept(k, name), ev)
        for brand in f.get("brands", []):
            if brand in self.facts.brands:
                self.g.link(entry, "适用品牌", self.facts.ref(self.facts.brands[brand]["id"]), ev)
        return entry

    def benchmark(self, f, sem, entry):
        b = f["benchmark"]
        if b.get("gap"):
            self.audit[f["id"]] = b["gap"]
            return
        require(len(b["samples"]) == len(sem["technologies"]) == 2, "Need two interpreted endpoints")
        require(len({s["sku"] for s in b["samples"]}) == 2, "A comparison needs two distinct SKUs")
        ev = {"record": f["id"], "origin": "catforge"}
        axis = self.g.concept("function", sem.get("axis", b["axis"]))
        comparison = self.g.node(
            "feature_comparison",
            [f["id"]],
            b["axis"] + " · " + f["title"],
            dict(origin="catforge", basis=b["basis"], review_status=f["review_status"]),
        )
        self.g.link(entry, "可比功能", axis, ev)
        self.g.link(entry, "型号实例", comparison, ev)
        self.g.link(comparison, "比较维度", axis, ev)
        for i, (s, name) in enumerate(zip(b["samples"], sem["technologies"])):
            sku = self.facts.sku(s["sku"], s["model"], s["brand"])
            n = self.facts.claims[s["sku"], s["row_id"], s["slot"]]
            quote = n["data"]["description"]
            require(
                quote == s["quote"]
                and s["feature_specs"]
                and all(part and part in quote for part in s["feature_specs"]),
                "Comparison quotation differs: " + f["id"],
            )
            claim = self.facts.ref(n["id"])
            tech = self.g.concept("technology", name)
            evidence = dict(
                **ev, sku=s["sku"], row_id=s["row_id"], slot=s["slot"], quote_parts=s["feature_specs"]
            )
            self.g.link(comparison, "本款" if i == 0 else "对照款", sku, evidence)
            self.g.link(comparison, "引用本款卖点", claim, evidence)
            self.g.link(claim, "原文所述技术", tech, evidence)
            self.g.link(tech, "可比较的功能", axis, evidence)
            if i == 0:
                self.g.link(claim, "本款术语", entry, evidence)
                self.g.link(entry, "所指技术", tech, evidence)
            for field, value in s["attributes"].items():
                param = self.facts.params.get((s["sku"], field))
                require(
                    (param["data"]["raw"] if param else None) == value, "Compared attribute differs: " + field
                )
                if param:
                    self.g.link(
                        comparison,
                        "本款配置登记",
                        self.facts.ref(param["id"]),
                        dict(**evidence, field=field, raw=value),
                    )

    def bands(self, f):
        b = f["sample"]
        bounds = b["edges"]
        require(bounds and list(bounds) == sorted(set(bounds)), "Invalid price bands")
        count = len(bounds) + 1
        require(
            all(len(x) == count for x in (b["amounts_cny"], b["shares_pct"], f["external_shares_pct"])),
            "Incomplete band distribution",
        )
        total = Decimal(b["total_cny"])
        require(total == sum(map(Decimal, b["amounts_cny"])), "Band amounts differ from denominator")
        external = b["source_id"]
        facts = [
            e["source_id"]
            for e in f["evidence_refs"]
            if self.sources[e["source_id"]]["location"].startswith("fact-pack:")
        ]
        for i, (low, high) in enumerate(zip([None, *bounds], [*bounds, None])):
            interval = f"{low if low is not None else '下不限'} 至 {high if high is not None else '上不限'}"
            seg = self.g.node(
                "market_segment",
                [b["id"], low if low is not None else "open", high if high is not None else "open"],
                f["title"] + " · " + interval + "元",
                dict(filters=b["filters"], lower_inclusive=low, upper_exclusive=high),
            )
            sample = b["shares_pct"][i]
            require(
                (sample is None and not total)
                or (total and Decimal(sample) == round(100 * Decimal(b["amounts_cny"][i]) / total, 2)),
                "Invalid sample share",
            )
            for origin, value, period, ids in (
                ("external", f["external_shares_pct"][i], f["external_basis"], [external]),
                ("catforge", sample, b["period"], [external, *facts]),
            ):
                require(value is None or 0 <= Decimal(str(value)) <= 100, "Invalid percentage")
                metadata = dict(
                    value=value,
                    unit="%",
                    basis=period,
                    filters=b["filters"],
                    scope_difference=f["scope_difference"],
                )
                if origin == "catforge":
                    metadata.update(
                        sku_count=b["sku_count"], amount_cny=b["amounts_cny"][i], total_cny=b["total_cny"]
                    )
                obs = self.assertion(
                    f,
                    dict(
                        key=f"{origin}-{i}",
                        origin=origin,
                        sources=ids,
                        title=f["title"] + " · " + interval + "元",
                        text=f"{period} 销额占比 {value}%" if value is not None else "该口径缺少可用占比",
                        metadata=metadata,
                    ),
                )
                self.g.link(obs, "统计分组", seg, {"record": f["id"], "origin": origin})

    def build(self):
        r, g = self.r, self.g
        require(
            self.map["run_id"] == r["run_id"] and self.map["research_sha256"] == hash_of(r),
            "Interpretation belongs to another report",
        )
        records = {}
        for section in RESEARCH_SECTIONS:
            for f in r[section]:
                rid = f["id"]
                require(
                    rid not in records
                    and f["category_code"] == g.scope["category_code"]
                    and f["section"] == section,
                    "Invalid research identity",
                )
                records[rid] = f
        require(
            self.map["records"].keys() == records.keys(), "Every research record needs exactly one disposition"
        )
        for rid, f in records.items():
            sem = self.map["records"][rid]
            require(not sem.get("pending"), "Research record still needs interpretation: " + rid)
            if sem.get("skip"):
                self.audit[rid] = sem["skip"]
                continue
            specs = sem.get("statements", [])
            require(len({s["key"] for s in specs}) == len(specs), "Duplicate atomic statement")
            assertions = [self.assertion(f, s) for s in specs]
            if f["section"] == "sample_comparisons":
                self.bands(f)
                continue
            require(assertions, "Missing assertions for " + rid)
            if f["section"] == "knowledge":
                term = self.term(f, sem, assertions)
                if f.get("benchmark"):
                    self.benchmark(f, sem, term)
            if f["section"] == "competitive_references":
                ext = sem["external_statement"]
                by_key = {s["key"]: n for s, n in zip(specs, assertions)}
                require(
                    any(s["key"] == ext and s["origin"] == "external" for s in specs),
                    "External model comparison missing",
                )
                for model in f["models"]:
                    if model["match_status"] == "本批已匹配":
                        g.link(
                            by_key[ext],
                            "公开比较的型号",
                            self.facts.sku(model["sku"], model["model"], model["brand"]),
                            {
                                "record": rid,
                                "compared_by": f["compared_by"],
                                "purchase_question": f["purchase_question"],
                            },
                        )
        for f in r["field_review"]:
            terms = list(f["knowledge_ids"])
            if self.dictionary:
                d = self.dictionary
                key = f["field"]
                item = d.fields[key]
                data = dict(item, field=key, record=f["id"], evidence_refs=f["evidence_refs"],
                            source_table=d.source_table, dictionary_version=d.stamp["version"], basis=d.basis,
                            missing_policy=d.missing_policy, review_status=f["review_status"])
                field = g.node("attribute_definition", [key], item["label"] + " · " + key, data)
                g.link(self.facts.ref(self.facts.category), "有属性字段", field, {"record": f["id"], "field": key})
                terms.extend(item.get("additional_knowledge", []))
            elif terms:
                field = g.concept("attribute_definition", f["field"])
            else:
                continue
            for rid in dict.fromkeys(terms):
                entry = self.terms[rid]
                g.link(entry, "解释配置字段", field, {"record": f["id"], "origin": "catforge"})
            for (sku, key), param in self.facts.params.items():
                if key == f["field"]:
                    g.link(self.facts.ref(param["id"]), "字段定义", field, {
                        "record": f["id"], "origin": "fact", "sku": sku, "field": key, "raw": param["data"]["raw"],
                    })
        for mention in self.map.get("mentions", []):
            sku, rid, slot = mention["sku"], mention["row_id"], mention["slot"]
            claim = self.facts.claims[sku, rid, slot]
            excerpt = mention["excerpt"]
            require(excerpt and excerpt in (claim["data"]["description"] or ""), "Reviewed excerpt differs")
            g.link(
                self.facts.ref(claim["id"]),
                "本款术语",
                self.terms[mention["term"]],
                {
                    "record": mention["term"],
                    "origin": "catforge",
                    "sku": sku,
                    "row_id": rid,
                    "slot": slot,
                    "quote_parts": [excerpt],
                },
            )
        for f in r["sample_checks"]:
            self.audit[f["id"]] = "本批数据核对附件"
        return dict(dispositions=self.audit, open_questions=r["open_questions"], review_status=r["review_status"])
