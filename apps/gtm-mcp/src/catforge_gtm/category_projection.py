"""Project authorised category evidence into T2. Never borrow a missing link from another edition."""
from collections import defaultdict
from copy import copy, deepcopy

from .catalog import Material, require
from .evidence_scope import intact, permitted, restricted
from .choices import Alternative, Choices
from .ranking import Board, Evidence, Pair, Rankings
from .semantic import Definition, Edition, Index, Membership, Profile, Question, Relation, Standard


def _materials(b, parameter_source):
    for row in (*b["sources"].values(), *b["audiences"].values()):
        yield Material(kind=row["kind"], evidence_id=row["evidence_id"], slot=row["slot"],
                       role=row.get("role"), source="model_point_comparison", raw_row_id=str(row["row_id"]),
                       label=row.get("title"), value=row.get("description"))
    for item in b["parameters"].values():
        require(parameter_source, "参数字典未绑定来源")
        evidence = item["evidence_id"]
        source, row = parameter_source, None
        if evidence.startswith("model_point_comparison_image:"):
            source, row, field = evidence.split(":")
            require(row.isascii() and row.isdigit() and int(row) > 0 and field == item["field"],
                    "商详图片与配置字段不符")
        yield Material(kind="parameter", evidence_id=evidence, source=source, raw_row_id=row,
                       label=item["field"], value=item["raw"])


def _direct_evidence(b, sku, points):
    """Keep the exact source intersection per question, never per product."""
    direct = defaultdict(dict)
    for key, row in b["demand"].items():
        for code, edge in row.get("response", {}).get("edges", {}).items():
            local = key.removeprefix(sku + "/") + "/" + code
            if code not in points or edge["role"] != "直接回应" or local in b.get("held_links", {}):
                continue
            anchors = []
            for ref in b["points"][code]["basis"]:
                passage = b["passages"].get(ref)
                if not passage or ref not in edge.get("anchors", ()):
                    continue
                slot = passage["slot"]
                source = b["sources"].get(slot)
                phrase = passage.get("text") or ""
                if (not source or not ref.startswith(slot + ".") or source["kind"] != "selling_point"
                        or source["evidence_id"] != passage["evidence_id"] or not phrase.strip()
                        or not any(phrase in (source.get(k) or "") for k in ("description", "title"))):
                    continue
                reasons = [h for h, item in b["reasons"].items()
                           if key in item["standards"] and ref in item["refs"]]
                reasons = permitted(b, key, code, ref, reasons)
                if "evidence_scope" in b and not reasons:
                    continue
                anchors.append(dict(ref=ref, evidence_id=passage["evidence_id"], excerpt=phrase, reasons=reasons))
            direct[key][code] = anchors
    return direct


def _profile(profile, product, b, roles, market, drivers, materials, *, blocked=False):
    sku = product.sku
    evidence = {m.evidence_id: m for m in materials}

    def define(domain, kind, code, node, title, **attributes):
        profile.definitions[node] = Definition(domain=domain, kind=kind, node=node, code=code,
                                               title=title, attributes=attributes)
        return node

    def link(domain, src, dst, name, **ev):
        profile.relations.append(Relation(domain=domain, source=src, target=dst, name=name, evidence=ev))

    points = {}
    quotes = defaultdict(list)
    for code, row in b["points"].items():
        for ref in row["basis"]:
            passage = b["passages"].get(ref)
            if passage and passage["evidence_id"] in evidence and evidence[passage["evidence_id"]].kind in (
                    "positioning", "selling_point"):
                quotes[code].append(passage)
        if not quotes[code]:
            continue
        node = define("parsed", "sku_parsed_selling_point", code, sku + "/" + code,
                      row["name"], name=row["name"], statement=row["benefit"])
        points[code] = node
        for passage in quotes[code]:
            link("parsed", node, passage["evidence_id"], "提炼自",
                 evidence_id=passage["evidence_id"], excerpt=passage["text"])
        for ref in row["parameters"]:
            item = b["parameters"].get(ref)
            if item:
                link("parsed", node, item["evidence_id"], "关联本款参数", field=item["field"])

    paths_by_key = _direct_evidence(b, sku, points)
    scope = b.get("evidence_scope")
    if scope:
        # Public message candidates have a narrower remit than internal comparisons.
        for key, edges in paths_by_key.items():
            for code, anchors in edges.items():
                edges[code] = [dict(a, reasons=hs) for a in anchors
                               if intact(scope, key, code)
                               and (hs := [h for h in a["reasons"] if h not in scope["compare_only"]])]
    groups = defaultdict(list)
    for h, reason in b["reasons"].items():
        matches_by_key = {k: [c for c, anchors in paths_by_key[k].items()
                              if (any(h in a["reasons"] for a in anchors) if scope else
                                  set(reason["refs"]) & set(b["points"][c]["basis"]))]
                          for k in reason["standards"]}
        members = [c for c in points if any(c in codes for codes in matches_by_key.values())]
        # A manufacturer's benefit can be well sourced before the corresponding
        # purchase question is known. Do not invent a consumer relation or break ties.
        if not scope and not reason["standards"] and reason["refs"]:
            matches = [c for c in points if set(reason["refs"]) <= set(b["points"][c]["basis"])]
            if len(matches) == 1:
                members = matches
        if not members:
            continue
        role = "本款价值主张" if reason["role"] == "核心" else "支撑与配套卖点"
        node = define("battlefield", "sku_product_group", h, sku + "/" + h, reason["text"],
                      角色=role, 顾客利益=reason["text"], 卖点明细=members)
        link("battlefield", product.node, node, role, group=h)
        for code in members:
            link("battlefield", node, points[code], "产品分组卖点", group=h, point=code)
        for key, codes in matches_by_key.items():
            if codes:
                groups[key].append(h)

    for key, row in b["standards"].items():
        number = key.rsplit("/", 1)[-1]
        require(key == sku + "/" + number, "选择标准归属不符")
        demand = b["demand"].get(key, {})
        need, response = demand.get("need", {}), demand.get("response", {})
        concern = need.get("concern") or row["question"]
        ev = dict(question=number, position=1, criterion=number)
        standard = define("criterion", "sku_purchase_standard", number, key + "/criterion", concern,
                          key=[sku, number, number, 1], native={"本款关注点": concern})
        link("criterion", key, standard, "采用本款选择标准", **ev)
        common = tuple(c for c in row["codes"] if c in drivers)
        for c in common:
            define("criterion", "common_criterion", c, c, drivers[c], name=drivers[c])
            link("criterion", standard, c, "归入通用关注点", **ev)
        for kind, label, rel in (("scene", "场景", "使用场景"), ("task", "任务", "用户任务")):
            if need.get(kind):
                node = define(kind, "sku_parsed_" + kind, number, key + "/" + kind, need[kind],
                              **{"本款" + label: need[kind]})
                link(kind, key, node, rel, local=number, question=number)
        for h in groups[key]:
            link("battlefield", key, sku + "/" + h, "本题回应产品分组", group=h, **ev)
        fields = tuple(vp for vp, field in roles.items() if set(field["direct"]) & set(common)
                       or set(field["reasons"]) & set(groups[key]))
        for vp in fields:
            link("battlefield", vp, key, "购买问题支持入场", field=vp, question=number)
        paths = []
        direct = paths_by_key[key]
        for code in direct or [None]:
            if code:
                link("parsed", key, points[code], "直接回应购买问题", **ev, point=code,
                     anchors=[] if blocked else direct[code])
            paths.append(Standard(position=1, criterion=number, standard=row["compare"] or concern,
                                  common=common, point=code, response=b["points"][code]["name"] if code else None,
                                  prerequisites=(), support=response.get("state"),
                                  quote=quotes[code][0]["text"] if code else None,
                                  evidence_ids=tuple(dict.fromkeys(p["evidence_id"] for p in quotes[code])),
                                  fields=fields, conditional=()))
        links = [{"group": h, "role": b["reasons"][h]["role"], "standard": key}
                 for h in groups[key] if any(set(b["reasons"][h]["refs"]) & set(b["points"][c]["basis"])
                                             for c in direct)]
        levels = {"核心": "核心选购因素", "重要": "重点比较因素", "辅助": "辅助考虑因素"}
        priority = next((v for k, v in levels.items() if any(x["role"] == k for x in links)), "待核")
        profile.questions.append(Question(node=key, number=number, text=row["question"], factor=concern,
                                          role=priority, market=market, assignment="厂家主张与选择标准直接关联",
                                          role_evidence=links, paths=paths))


def card_reasons(b, meta):
    scope = b.get("evidence_scope")
    paths = defaultdict(set)
    if scope and not scope["closed"]:
        for edges in scope["paths"].values():
            for refs in edges.values():
                for ref, codes in refs.items():
                    for h in codes:
                        paths[h].add(ref)
    result = {}
    for h, item in meta["reasons"].items():
        refs = [r for r in item["refs"] if r in b["passages"] and (not scope or r in paths[h])]
        value = dict(b["reasons"][h], factors=item["factors"],
                     quotes=[dict(b["passages"][r], ref=r) for r in refs])
        if scope:
            value["refs"] = refs
            if h in scope["compare_only"] or not refs:
                value["role"] = "待核"
        result[h] = value
    return result


def _card_claims(category, b, meta):
    """Apply the registered capability to the card included with the profile as well."""
    from .definition import HEATING_COPY

    reasons, position = card_reasons(b, meta), b.get("position")
    if category != "AC" or b.get("parameters", {}).get("P.temperature", {}).get("raw") != "单冷":
        return reasons, position
    kept = {}
    for h, item in reasons.items():
        if HEATING_COPY.search(item["text"]):
            continue
        quotes = [q for q in item["quotes"] if not HEATING_COPY.search(q["text"])]
        if quotes:
            kept[h] = dict(item, quotes=quotes, refs=[q["ref"] for q in quotes])
    if position and HEATING_COPY.search(position["text"]):
        position = None
    return kept, position


def build_projection(snapshot, root, markets, drivers, roles, basis, digest):
    edition = Edition(graph="category-expert-v1", version=root["edition"], entry="category-expert-v1",
                      manifest_sha256=digest, review_status=root["review_status"])
    index = Index(versions=dict.fromkeys(("parsed", "audience", "scene", "task", "criterion", "battlefield"), edition))
    # load_index verified this release's project, category, version and digest.
    # Carry only its field definitions, never profiles or relations from the old edition.
    index.parameters = deepcopy(snapshot.knowledge.parameters)
    index.parameter_source = snapshot.knowledge.parameter_source
    catalog = copy(snapshot.catalog)
    catalog.products, catalog.materials = {}, {}
    cards = {}
    topics = {k: v["name"] for k, v in basis["topics"].items()}
    for sku in sorted(catalog.grant.own | catalog.grant.competitors):
        product = snapshot.catalog.products[sku].model_copy(update={"facts": ()})
        catalog.products[sku] = product
        segment = markets["members"][sku]["segment"]
        name = markets["segments"][segment]["name"] if segment else None
        profile = Profile()
        if segment:
            profile.memberships.append(Membership(sku=sku, market=name, node=segment, basis=root["edition"]))
        index.profiles[sku] = profile
        if sku not in root["products"]:
            continue
        meta = root["products"][sku]
        b, r = basis["profiles"][sku], roles[sku]
        identity = b["identity"]
        if identity.get("brand"):
            product = product.model_copy(update={"brand": identity["brand"]})
            catalog.products[sku] = product
        require((sku, product.model, meta["source"], segment, segment, set(meta["topics"])) ==
                (identity["sku"], identity["model"], b["source_sha256"], meta["market"], r["segment"],
                 set(r["fields"])), "品类画像与机型不一致")
        profile.covered.update(index.versions)
        for vp, field in r["fields"].items():
            if not segment:
                continue
            profile.memberships.append(Membership(sku=sku, market=name, node=vp, field=vp,
                                                  name=topics[vp], role={"lead": "主打", "option": "可选"}[field["level"]],
                                                  basis=root["edition"]))
        catalog.materials[sku] = tuple(_materials(b, index.parameter_source))
        blocked = restricted(meta)
        _profile(profile, product, b, r["fields"], name, drivers, catalog.materials[sku], blocked=blocked)
        reasons, position = _card_claims(root["scope"]["category_code"], b, meta)
        cards[sku] = dict(state=meta["profile_state"], limits=meta["limits"], market=name, segment=segment,
                          fields=r["fields"], reasons=reasons, position=position,
                          outgoing=meta["outgoing"], source=meta["source"])
        if "evidence_scope" in meta:
            cards[sku]["evidence_scope"] = meta["evidence_scope"]
    return catalog, index, cards, topics, edition


def attach_needs(index, catalog, cards, graph):
    """A shared audience tag is only usable when the same question names it."""
    for sku, card in cards.items():
        profile = index.profiles[sku]
        node = catalog.products[sku].node
        local = graph["products"][sku]
        require(local["source_sha256"] == card["source"], "需求与产品资料版本不符")
        sources = {m.evidence_id: m for m in catalog.materials[sku] if m.kind == "audience_text"}
        audiences = defaultdict(list)

        def define(kind, tag):
            title = graph["catalogue"][kind + "s"][tag]["name"]
            profile.definitions[tag] = Definition(domain=kind, kind="common_" + kind, code=tag, node=tag,
                                                  title=title, attributes={"name": title})

        for slot, group in local["audiences"].items():
            source = group["source"]["evidence_id"]
            if source not in sources:
                continue
            for tag, quote in group["quotes"].items():
                material = sources[source]
                if (not quote or tag not in group["codes"] or not any(
                        isinstance(v, str) and quote in v for v in (material.label, material.value))):
                    continue
                define("audience", tag)
                key = slot + "/" + tag
                profile.relations.append(Relation(domain="audience", source=node, target=tag, name="面向目标客群",
                    evidence=dict(audience_id=key, code=tag, audience=quote, source_ids=[source])))
                audiences[tag].append(key)
        for q in profile.questions:
            codes = graph["questions"].get(q.node, {}).get("codes", {})
            for tag in codes.get("audiences", []):
                for key in audiences[tag]:
                    profile.relations.append(Relation(domain="audience", source=q.node, target=tag, name="同题目标客群",
                                                       evidence=dict(local=key, question=q.number)))
            for kind, label in (("task", "任务"), ("scene", "场景")):
                origin = q.node + "/" + kind
                if origin in profile.definitions:
                    for tag in codes.get(kind + "s", []):
                        define(kind, tag)
                        profile.relations.append(Relation(domain=kind, source=origin, target=tag,
                                                          name="归入通用" + label, evidence={}))


def checked_board(obj, graph, digest, edition, allowed, own):
    require(obj["schema"] == "product-board-v1" and obj["pack"] == digest and obj["edition"] == edition
            and obj["scope"] == graph["scope"], "竞品榜来源或版本不符")
    board, raw = obj["tracking"], graph["tracking"]
    require(board["weeks"] == raw["weeks"] and board["main"].keys() == allowed, "竞品榜授权或周次不符")
    inverse = {k: [] for k in allowed}
    for k, rows in sorted(board["main"].items()):
        targets = [r["sku"] for r in rows]
        require(3 <= len(set(targets)) == len(rows) <= 10 and set(targets) <= allowed and k not in targets
                and (k not in own or not own.intersection(targets))
                and all(r["rank"] == i for i, r in enumerate(rows, 1)), "竞品资格、顺位或数量不符")
        source = {r["sku"]: r for r in raw["main"].get(k, [])}
        require(source.keys() <= set(targets), "原始跟踪证据丢失")
        for r in rows:
            t = r["sku"]
            if t in source:
                require(all(r.get(f) == v for f, v in source[t].items() if f != "rank"), "原始跟踪证据已变")
            else:
                require(r["selection"] in ("补位", "反向验证") and r["use"] and len(r["evidence"]) == 2
                        and r["roles"] == {} and not r["persistent"], "补位依据缺失或经营角色被改写")
            inverse[t].append(k)
    require(inverse == board["tracked_by"], "竞品反查错位")


def read_peers(catalog, cards, topics, graph, edition, market_tracking=None):
    source = graph["tracking"]["main"]
    main = graph.get("published", graph["tracking"])["main"]
    rankings = Rankings(catalog)
    edges, broad = {}, {}
    board = Board(graph=edition.graph, version=edition.version, batch=edition.version,
                  manifest_sha256=graph.get("board_digest", edition.manifest_sha256), top_n=10)
    members = main.keys() if "published" in graph else cards.keys()
    for sku in members:
        card = cards.get(sku)
        if card is not None:
            node = graph["nodes"][sku]
            require(node["model"] == catalog.products[sku].model and node["segment"] == card["segment"]
                    and card["outgoing"] == [row["sku"] for row in source[sku]], "跟踪关系与总图不一致")
            card["tracking"] = {}
            selected = card["tracking"]
        else:
            selected = market_tracking[sku] = {}
        rankings.boards[sku] = board
        for row in main[sku]:
            peer = row["sku"]
            if peer not in members:
                continue
            tracking = {key: row[key] for key in (
                "rank", "same", "joint", "covered", "other", "backup", "close", "current", "persistent", "unknown")}
            classified = card and peer in cards and card["segment"] and cards[peer]["segment"]
            tracking["same_segment"] = card["segment"] == cards[peer]["segment"] if classified else None
            for field in ("selection", "limits", "use", "review_status", "evidence", "adjacent", "comparison_note"):
                if field in row:
                    tracking[field] = row[field]
            selected[peer] = tracking
            shared = "、".join(topics[k] for k in row["joint"])
            explanation = f"主要跟踪第{row['rank']}位。" + (f"双方主打{shared}。" if shared else "共同主打待核。")
            ref = f"{edition.version}/tracking/{sku}/{peer}"
            if "board_digest" in graph:
                ref += "/" + graph["board_digest"]
            if row.get("limits"):
                explanation += "、".join(row["limits"]) + "。"
            if row.get("comparison_note"):
                explanation += row["comparison_note"] + "。"
            rankings.pairs[sku, peer] = Pair(outcome="认定", rank=row["rank"],
                                             evidence=Evidence(evidence_id=ref, explanation=explanation))
            edges[sku, peer] = Alternative(anchor=sku, peer=peer, types=("主要跟踪",),
                                           confidence="待核" if row.get("limits") else graph["confidence"],
                                           evidence_id=ref, review_status=row.get("review_status", edition.review_status))
        for row in graph["peers"].get(sku, []):
            if row["sku"] in cards:
                broad[sku, row["sku"]] = tuple(row["kinds"])
        if card is not None:
            del card["outgoing"]
    return Choices(edition, frozenset(members), edges), rankings, broad, tuple(graph["tracking"]["weeks"])


def read_differences(cards, graph, routes):
    from .category_grounding import linked

    def project(sku, peer, h, item):
        row = dict(decision=item["decision"], evidence=item["evidence_pair"],
                   state=item.get("inherited", "待核"))
        pair = row["evidence"]
        if pair and "evidence_scope" in cards[sku]:
            # A reviewed rival citation need not be one of the rival's own main reasons.
            # Keep the signed context together. Never reassign a verdict to a new quote.
            left = cards[sku]["reasons"][h]["quotes"]
            other = cards[peer]["evidence_scope"]
            if (other["closed"] or any(x["ref"].split(".")[0] in other["slots"] for x in pair["right"])
                    or any(x["ref"].split(".")[0] in cards[sku]["evidence_scope"]["slots"] for x in pair["left"])
                    or not any((x["ref"], x["source"], x["text"]) == (q["ref"], q["evidence_id"], q["text"])
                               for x in pair["left"] for q in left)):
                return dict(decision="unknown", evidence=None, state="依据待核")
        if not row["evidence"] and row["state"] in ("未排入", "未召回"):
            pair = linked(routes[sku], routes[peer], h, cards[sku]["reasons"][h]["factors"])
            if pair:
                row["reference"] = dict(left=pair[0], right=pair[1], status="同标准资料待核")
        return row
    return {(sku, peer): {h: project(sku, peer, h, item)
                          for h, item in data["reasons"].items() if h in cards[sku]["reasons"]}
            for sku, row in graph["products"].items() if sku in cards
            for peer, data in row["peers"].items() if peer in cards}
