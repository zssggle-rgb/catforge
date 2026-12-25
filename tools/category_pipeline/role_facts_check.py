"""Reconcile the competition ledger against the original scopes and directed reviews."""
from collections import Counter, defaultdict
from decimal import Decimal

from intake import require
from reason_check import sources
from run import fingerprint
from sku_identity import same


def _equal(actual, expected, label):
    require(actual == expected and fingerprint(actual) == fingerprint(expected), label)


def _volume(data, row, expected):
    recent = [data["members"][s]["recent"] for s in sorted(expected)]
    units = [v["units"] for v in recent]
    amounts = [v["amount"] for v in recent]
    n = None if None in units else sum(units)
    value = None if None in amounts else sum(map(Decimal, amounts), Decimal(0))
    _equal(row, dict(skus=sorted(expected), units=n, amount=None if value is None else str(value),
                     price=str(round(value / n, 2)) if n and value is not None else None), "市场范围或量价不符")


def _links(data, cohort, labels):
    pairs = defaultdict(list)
    for i in sorted(cohort):
        for m in data["main"][i]:
            j = m["sku"]
            if j in cohort and labels[i] and labels[j] and labels[i] != labels[j]:
                pairs[tuple(sorted((i, j)))].append((i, j))
    return pairs


def _factor(data, row, refs, lead, edges, labels, counts):
    _volume(data, row["coverage"], refs)
    promoted = {}
    for s, path in refs.items():
        core = {h for h, v in data["graph"]["products"][s]["reasons"].items() if v["role"] == "核心"}
        keys = sorted(set(path["reasons"]) & core)
        if keys and s in lead:
            promoted[s] = keys
    brands = sorted(set(filter(None, map(labels.get, promoted))))
    groups = []
    for pair, directions in sorted(edges.items()):
        if not set(pair) <= promoted.keys():
            continue
        trail = []
        for s, t in directions:
            for h in promoted[s]:
                state = data["reviews"][s]["reasons"][h]["trials"][t]["business"]
                trail.append(dict(source=s, target=t, reason=h, business=state))
        groups.append(dict(skus=list(pair), directions=trail))
    remove = {}
    top = after = None
    if groups:
        volumes = {s: data["members"][s]["recent"]["units"] for s in promoted}
        if None not in volumes.values():
            top = min(s for s, n in volumes.items() if n == max(volumes.values()))
            after = len(groups) - sum(top in p["skus"] for p in groups)
        for brand in brands:
            remove[brand] = sum(all(labels[s] != brand for s in p["skus"]) for p in groups)
    _equal(row, dict(direct=refs, coverage=row["coverage"], promoted=promoted,
                     brands=sorted(set(filter(None, map(labels.get, refs)))), promoted_brands=brands,
                     pairs=groups, sensitivity=dict(top=top, without_top=after, without_brand=remove)),
           "直连、核心理由、主榜双向证据或敏感性不符")
    counts.update(factors=1, paired=int(bool(groups)), pairs=len(groups),
                  stable_brand=int(bool(remove) and all(remove.values())), stable_top=int(bool(after)))


def _market(data, k, row, cohort, labels, counts):
    nodes = data["graph"]["products"]
    known = cohort & nodes.keys()
    source = data["purposes"]["segments"][k]
    _volume(data, row["total"], cohort)
    _volume(data, row["profiled"], known)
    config = defaultdict(dict)
    links = _links(data, known, labels)
    for s in sorted(known):
        for key, config_row in nodes[s]["parameters"].items():
            value = config_row["raw"]
            if value is not None and str(value).strip() not in {"", "-"}:
                config[key].setdefault(str(value), []).append(s)
    _equal({i: v for i, v in row.items() if i not in ("fields", "profiled")},
           dict(name=source["name"], total=source["total"], market_only=sorted(cohort - known),
                parameters=dict(config), brands=sorted(set(filter(None, map(labels.get, known))))),
           "成交、画像、配置或品牌混用")
    require(row["fields"].keys() == data["topics"].keys(), "遗漏购买问题")
    for q, cell in row["fields"].items():
        active, lead, review, unlinked = set(), set(), set(), set()
        direct = defaultdict(dict)
        for s in known:
            field = nodes[s]["fields"].get(q)
            if not field:
                unlinked.add(s)
                continue
            if field["level"] == "review":
                review.add(s)
                continue
            require(field["level"] in ("lead", "option") and field["active"], "缺购买理由")
            active.add(s)
            if field["level"] == "lead":
                lead.add(s)
            for code, path in field["paths"].items():
                if path["basis"] == "standard":
                    require(code in data["graph"]["drivers"] and path["standards"]
                            and set(path["reasons"]) <= set(field["active"]), "非直接标准或理由越界")
                    direct[code][s] = path
        _volume(data, cell["active"], active)
        _volume(data, cell["lead"], lead)
        _equal({i: v for i, v in cell.items() if i not in ("active", "lead", "drivers")},
               dict(review=sorted(review), unlinked=sorted(unlinked),
                    pairs=[list(p) for p in sorted(links) if set(p) <= lead],
                    lead_brands=sorted(set(filter(None, map(labels.get, lead))))), "战场层级或主推不符")
        require(direct.keys() == cell["drivers"].keys(), "漏项或擅增驱动因素")
        counts.update(active=len(active), ungrounded=len(active - {s for rows in direct.values() for s in rows}))
        for code in direct:
            _factor(data, cell["drivers"][code], direct[code], lead, links, labels, counts)
    counts.update(profiled=len(known), market_only=len(cohort - known))
    return known


def _index(data, index, needed):
    require(index.keys() == needed, "查证范围有遗漏")
    for s in needed:
        row = data["graph"]["products"][s]
        require(row["identity"]["sku"] == s and row["segment"] == data["members"][s]["segment"],
                "证据机型或市场错位")
        raw = {i: row["passages"][i] for i in sources(data, s)}
        context = {}
        for q, field in row["fields"].items():
            if not field["active"]:
                continue
            direct = {r for r in raw if any(r in row["reasons"][h]["refs"] for h in field["active"])}
            slots = {raw[r]["slot"] for r in direct}
            local = defaultdict(set)
            for key, question in row["questions"].items():
                for ref in set(question["refs"]) & raw.keys() - direct:
                    if raw[ref]["slot"] in slots:
                        local[ref].add(key)
            context[q] = dict(reason_refs=sorted(direct),
                              standard_leads={k: sorted(v) for k, v in local.items()})
        doc = data.get("docs", {}).get(s, {})
        conflicts = list(row["conflicts"])
        for pair in doc.get("provenance", {}).get("source_conflicts", ()):
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                continue
            ref, field = pair
            if ref in row["passages"] and field in row["parameters"]:
                passage = row["passages"][ref]
                conflicts.append(dict(slot=passage["slot"], field=field, status="review",
                                      evidence_id=passage["evidence_id"]))
        _equal(index[s], dict(identity=row["identity"], source_sha256=row["source_sha256"],
                              market=data["members"][s], parameters=row["parameters"], conflicts=conflicts,
                              fields=row["fields"], benefits=data["graph"]["benefits"]["products"][s]["fields"],
                              reasons=row["reasons"], standards=row["questions"], passages=raw,
                              context=context), "证据索引失真")


def _product(data, s, obj, counts):
    parent = data["reviews"][s]
    fields = data["graph"]["products"]
    active = {k for k, v in fields[s]["fields"].items() if v["active"]}
    require(set(obj) == {"segment", "comparisons"} and obj["segment"] == data["members"][s]["segment"]
            and obj["comparisons"].keys() == parent["pool"].keys(), "对照池越界")
    ranks = {r["sku"]: r["rank"] for r in data["main"][s]}
    for t, rel in parent["pool"].items():
        row = obj["comparisons"][t]
        require(ranks.get(t) == rel["rank"] and t != s and row["reasons"].keys() == parent["reasons"].keys(),
                "顺位或理由不符")
        other = [k for k, v in fields[t]["fields"].items() if v["active"]]
        _equal({k: v for k, v in row.items() if k != "reasons"},
               dict(relation=rel, counter=parent["counterexamples"].get(t, []),
                    shared=sorted(k for k in other if k in active),
                    target_only=sorted(k for k in other if k not in active)), "对照范围或战场错位")
        for h, record in row["reasons"].items():
            raw = parent["reasons"][h]["trials"][t]
            vote = raw.get("review", {})
            state = raw["business"]
            quote = vote.get("excerpt") if state in {"保留", "收窄"} else None
            _equal(record, dict(state=state, prior=raw["prior"], quote=quote, refs=vote.get("right", []),
                                check=vote.get("check"), slots=raw["slots"], leads=raw["challenge"],
                                echoes=sorted(set(link[1] for link in raw.get("echoes", [])))),
                   "局部结论或引文越界")
            counts.update(trials=1, core_main=int(t in ranks and parent["reasons"][h]["role"] == "核心"))
    counts.update(main=len(ranks), pool=len(parent["pool"]))
    return set(parent["pool"])


def verify(graph, data, skus):
    keys = set(skus)
    require(keys and len(skus) == len(keys) and graph["products"].keys() == keys, "机型范围错误")
    nodes = data["graph"]["products"]
    labels = {s: v["identity"]["brand"] for s, v in nodes.items()}
    for sku, label in labels.items():
        registered = data["nodes"][sku]["brand"]
        require(registered == label or same(registered, label), "成交与画像的品牌身份不符")
    groups = defaultdict(set)
    for s, row in data["members"].items():
        if row["segment"]:
            groups[row["segment"]].add(s)
    expected = set(groups) if keys == nodes.keys() else {k for k, rows in groups.items() if keys & rows}
    require(graph["markets"].keys() == expected, "市场遗漏或越界")
    _equal({k: v for k, v in graph.items() if k not in {"markets", "products", "index"}},
           dict(schema="role-facts-v1", scope=data["scope"], source=data["pins"],
                review_status="candidate", confidence="supply_evidence_only", topics=data["topics"],
                drivers={k: v["name"] for k, v in data["graph"]["drivers"].items()},
                unplaced=sorted(s for s in keys if not data["members"][s]["segment"])), "版本、范围或结论越界")
    counts = Counter(products=len(keys), markets=len(expected))
    needed = set(keys)
    for k, row in graph["markets"].items():
        needed.update(_market(data, k, row, groups[k], labels, counts))
    for s, obj in graph["products"].items():
        needed.update(_product(data, s, obj, counts))
    _index(data, graph["index"], needed)
    return dict(counts)
