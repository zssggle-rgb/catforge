"""Reusable SKU evidence. A path is a way to find material, never a product verdict."""
from collections import defaultdict
from typing import TypedDict

import choice_links
from intake import require


class Card(TypedDict):
    standards: list
    reasons: dict
    claim_leads: list
    paths: dict
    held: list


class Reading(TypedDict):
    basis: str
    refs: list[str]
    claims: dict[str, list[str]]
    parameters: list[str]
    related: dict[str, list[str]]
    review: list[str]
    recheck: list[str]
    multiple: bool


class Basis(TypedDict):
    schema: str
    scope: dict
    source: dict
    review_status: str
    confidence: str
    topics: dict
    catalogue: dict
    benefits: dict
    profiles: dict
    comparisons: dict


def profile(node, factors, doc):
    """Index all local standards, even when the category has not placed them in a field."""
    sku = node["identity"]["sku"]
    groups = {k: v["value"] for k, v in doc["groups"].items()}
    standards = node["standards"]
    links = defaultdict(dict)
    demand = {}
    for rid, item in sorted(standards.items()):
        local = rid.removeprefix(sku + "/")
        need = groups["demand"]["directions"][local]
        row = groups["links"]["rows"].get(local)
        demand[rid] = dict(need=need, response=row)
    for h, reason in sorted(node["reasons"].items()):
        for rid in reason["standards"]:
            for code in standards[rid]["codes"]:
                links[code].setdefault(h, []).append(rid)
    cards = {}
    pointers = {}
    for code, source in sorted(factors.items()):
        for ref in sorted(source["claims"]):
            pointers.setdefault(ref, dict(factors=[], points={}))["factors"].append(code)
    for key, point in sorted(groups["product"]["points"].items()):
        for role in ("basis", "technology", "function", "performance"):
            for ref in point[role]:
                if ref in pointers:
                    pointers[ref]["points"].setdefault(key, []).append(role)
    for code, source in sorted(factors.items()):
        paths = {q: v["paths"][code] for q, v in sorted(node["fields"].items()) if code in v["paths"]}
        held = sorted(q for q, v in node["fields"].items() if code in v["held"])
        cards[code] = Card(standards=sorted(source["standards"]), reasons=dict(links[code]),
                           claim_leads=sorted(source["claims"]), paths=paths, held=held)
    used = {h for c in cards.values() for h in c["reasons"]}
    slots = groups["facts"]["source_slots"]
    return dict(node, cards=cards, demand=demand, claim_context=pointers, points=groups["product"]["points"],
                position=groups["product"]["position"], held_links=groups["links"]["held"],
                sources={k: v for k, v in slots.items() if v["kind"] != "audience_text"},
                audiences={k: v for k, v in slots.items() if v["kind"] == "audience_text"},
                unassigned=dict(standards=sorted(r for r, v in standards.items() if not v["codes"]),
                                reasons=sorted(node["reasons"].keys() - used)))


def _standards(n, q, code, reason=None):
    path = n["fields"][q]["paths"].get(code)
    if not path or path["basis"] != "standard" or (reason and reason not in path["reasons"]):
        return []
    eligible = n["cards"][code]["reasons"].get(reason, []) if reason else n["cards"][code]["standards"]
    return sorted(r for r in path["standards"] if r in eligible and
                  any(i in n["passages"] for i in n["standards"][r]["refs"]))


def _shared(n, q, reason=None):
    result = {}
    for k, link in n["benefits"].get(q, {}).get("paths", {}).items():
        row = n["passages"].get(link["ref"])
        if (link["basis"] == "shared" and (not reason or reason in link["reasons"])
                and row and row["evidence_id"] == link["evidence_id"]
                and link["anchor"] and link["anchor"] in row["text"]):
            result[k] = link["ref"]
    return result


def _match(left, right, h, old, trial):
    common, direct, shared = [], [], []
    for q, f in sorted(left["fields"].items()):
        if h not in f["active"] or not right["fields"].get(q, {}).get("active"):
            continue
        common.append(q)
        for code in sorted(f["paths"]):
            a, b = _standards(left, q, code, h), _standards(right, q, code)
            if a and b:
                direct.append(dict(topic=q, code=code, left=a, right=b))
        x, y = _shared(left, q, h), _shared(right, q)
        for k in sorted(x.keys() & y.keys()):
            shared.append(dict(topic=q, benefit=k, left=x[k], right=y[k]))
    # Preserve the original review even when better leads are available elsewhere.
    pair = old["evidence_pair"]
    prior = {side: [i["ref"] for i in pair[side]] for side in ("left", "right")} if pair else None
    # A reason outside the active fields may still have a local standard on both sides.
    # Index it independently. It must never reinstate a held field or an old review.
    local = []
    for code, item in sorted(left["cards"].items()):
        if h not in item["reasons"] or code not in right["cards"]:
            continue
        a, b = ([r for r in ids if n["standards"][r]["refs"]] for n, ids in (
            (left, item["reasons"][h]), (right, right["cards"][code]["standards"])))
        if a and b:
            local.append(dict(code=code, left=a, right=b))
    anchors = {r for entry in local for sid in entry["right"] for r in right["standards"][sid]["refs"]}
    anchors.update(v["right"] for v in shared)
    outside = sorted(set(trial["refs"]) - anchors)
    tier = ("prior" if prior else "standard" if direct else "benefit" if shared else
            "topic" if common else "unknown")
    return dict(tier=tier, prior=prior, inherited=old["inherited"], routes=direct, benefits=shared,
                topics=common, rates=old["rates"], review=old["review"], check=trial["check"],
                previous_refs=trial["refs"], context_leads=old["context_leads"],
                local_standards=local, unaligned_refs=outside,
                needs_context=bool(prior and (outside or not (direct or shared))))


def _reading(left, right, h, row, registration) -> Reading:
    """Separate the origin of a match from what may be shown for this one question."""
    review = set(row["unaligned_refs"])
    if row["inherited"] not in ("保留", "收窄"):
        review.update(row["previous_refs"])
    refs = {r for item in row["local_standards"] for sid in item["right"]
            for r in right["standards"][sid]["refs"]}
    refs.update(b["right"] for b in row["benefits"])
    refs.update(m["right"][0] for m in row["rates"])
    refs.update((row["prior"] or {}).get("right", []))
    refs -= review
    # A withdrawn citation must not return via another fragment of the same original.
    blocked = {right["passages"][r]["slot"] for r in review} if row["inherited"] == "撤回" else set()

    def usable(items):
        return sorted(r for r in items if r not in review and right["passages"][r]["slot"] not in blocked)

    visible = usable(refs)
    active = {q for q, f in left["fields"].items() if h in f["active"]}
    parameters = sorted(k for k, item in registration.items() if active.intersection(item["topics"]))
    claims, related = {}, {}
    if not visible:
        codes = {c for sid in left["reasons"][h]["standards"] for c in left["standards"][sid]["codes"]}
        for code in sorted(codes & right["cards"].keys()):
            leads = usable(right["cards"][code]["claim_leads"])
            if leads:
                claims[code] = leads
        for q in row["topics"]:
            ids = [k for k in right["fields"][q]["active"]
                   if (raw := right["reasons"][k]["refs"]) and len(usable(raw)) == len(raw)]
            if ids:
                related[q] = sorted(ids)
    # A grouping key is not a pairwise equivalence. Do not take a Cartesian product.
    multiple = any(len(x["left"]) > 1 or len(x["right"]) > 1 for x in row["local_standards"])
    if visible:
        basis = ("standard" if row["routes"] else "benefit" if row["benefits"] else
                 "local" if row["local_standards"] else "reported" if row["rates"] else "prior")
    else:
        basis = "claim" if claims else "configuration" if parameters else "topic" if related else "unknown"
    # Retain an earlier narrowed comparison for inspection when no supported route remains.
    # Pending and withdrawn material is never offered as a recommendation.
    recheck = sorted(review.intersection((row["prior"] or {}).get("right", []))) if not visible else []
    return Reading(basis=basis, refs=visible, claims=claims, parameters=parameters, related=related,
                   recheck=recheck,
                   review=sorted(review | (refs - set(visible))), multiple=multiple)


def _peer(left, right, old, facts):
    def watch(a, b):
        return sorted(q for q, f in a["fields"].items() if f["level"] == "lead" and f["active"]
                      and not b["fields"].get(q, {}).get("active"))
    reasons = {h: _match(left, right, h, trial, facts["reasons"][h])
               for h, trial in sorted(old["reasons"].items())}
    return dict(relation=old["relation"], registration=old["registration"], counter=facts["counter"],
                left_only_topics=watch(left, right), right_only_topics=watch(right, left),
                union=sorted(left["cards"].keys() | right["cards"].keys()),
                reasons=reasons, readings={h: _reading(left, right, h, row, old["registration"])
                                           for h, row in reasons.items()})


def generate(data, skus) -> Basis:
    index = data["facts"]["index"]
    selected = sorted(skus)
    require(selected and len(set(selected)) == len(selected) and set(selected) <= index.keys(), "机型范围错误")
    peers = {s: data["diff"]["products"][s]["peers"] for s in selected}
    needed = set(selected).union(*peers.values())
    source = data["ground"]
    profiles = {s: profile(index[s], source["products"][s]["factors"], data["docs"][s])
                for s in sorted(needed)}
    comparisons = {s: {t: _peer(profiles[s], profiles[t], v, data["facts"]["products"][s]["comparisons"][t])
                       for t, v in sorted(rows.items())} for s, rows in peers.items()}
    graph = Basis(schema="driver-basis-v2", scope=data["scope"], source=data["pins"],
                  review_status="candidate", confidence="material_only", topics=data["facts"]["topics"],
                  catalogue=data["facts"]["drivers"], benefits=source["benefits"]["catalogue"],
                  profiles=profiles, comparisons=comparisons)
    if "needs" in data:
        choice_links.attach(graph, data["docs"], data["needs"], data.get("choice_reviews", {}))
    return graph


def _quotes(n, refs, *, quarantine=()):
    # The uncut source preserves object, conditions and qualifiers. It is not another citation.
    rows = {r: n["passages"][r] for r in sorted(set(refs)) if r in n["passages"]}
    slots = sorted({v["slot"] for v in rows.values()})
    held = {n["passages"][r]["slot"] for r in quarantine}
    return dict(excerpts=rows, original={k: n["sources"][k] for k in slots if k not in held},
                unresolved=sorted(set(refs) - rows.keys()),
                conflicts=[v for v in n["conflicts"] if v["slot"] in slots])


def _config(n, code):
    entry = n["parameters"].get(code)
    conflicts = [c for c in n["conflicts"] if c["field"] == code]
    known = entry and entry.get("evidence_id") and entry.get("raw") is not None and str(entry["raw"]).strip() not in ("", "-")
    return dict(source=entry, conflicts=conflicts, state="review" if conflicts else "reported" if known else "unknown")


def card(graph: Basis, sku: str, code: str):
    """Resolve one factor without exposing other SKUs or guessing a missing capability."""
    n = graph["profiles"][sku]
    item = n["cards"].get(code)
    result = dict(scope=graph["scope"], identity=n["identity"], driver=graph["catalogue"][code],
                  code=code, review_status=graph["review_status"], confidence=graph["confidence"])
    if item is None:
        return dict(result, state="unknown")
    refs = set(item["claim_leads"])
    answers, points, params, holds = {}, {}, set(), {}
    for sid in item["standards"]:
        v = n["demand"][sid]
        refs.update(v["need"]["refs"])
        answers[sid] = v
        for point, edge in (v["response"] or {}).get("edges", {}).items():
            detail = points[point] = n["points"][point]
            refs.update(edge["anchors"])
            for key in ("basis", "lead", "technology", "function", "performance"):
                refs.update(detail[key])
            params.update(detail["parameters"])
        local = sid.removeprefix(sku + "/")
        holds.update({k: v for k, v in n["held_links"].items() if k.startswith(local + "/")})
    reasons = {h: n["reasons"][h] for h in item["reasons"]}
    for r in reasons.values():
        refs.update(r["refs"])
    topics = {}
    leads = {}
    for ref in item["claim_leads"]:
        lookup = n["claim_context"][ref]
        leads[ref] = dict(also_indexed_as=[graph["catalogue"][k] for k in lookup["factors"] if k != code],
                          point_context={k: dict(roles=roles, name=n["points"][k]["name"],
                                                 benefit=n["points"][k]["benefit"])
                                         for k, roles in lookup["points"].items()})
    for q, path in item["paths"].items():
        field = n["fields"][q]
        # Do not attach every benefit or parameter in the same field to every factor.
        facets = {k: v for k, v in n["benefits"].get(q, {}).get("paths", {}).items()
                  if set(v["standards"]).intersection(item["standards"]) or
                  set(v["reasons"]).intersection(path["reasons"]) and v["ref"] in path["claims"]}
        refs.update(v["ref"] for v in facets.values())
        topics[q] = dict(topic=graph["topics"][q], level=field["level"], path=path,
                         linked_benefits=facets, field_context={k: _config(n, k) for k in field["config"]})
    return dict(result, state="standard" if answers else "lead_only", standards=answers,
                points=points, reasons=reasons, reason_standards=item["reasons"], topics=topics,
                parameters={k: _config(n, k) for k in sorted(params)}, held_links=holds,
                held_topics=item["held"], claim_leads=leads, evidence=_quotes(n, refs))


def _read(graph, pair, sku, peer, reason):
    if graph["schema"] == "driver-basis-v1":
        return _reading(graph["profiles"][sku], graph["profiles"][peer], reason,
                        pair["reasons"][reason], pair["registration"])
    require(graph["schema"] == "driver-basis-v2", "不支持的比较依据版本")
    return pair["readings"][reason]


def _lead_refs(node, guide):
    refs = {r for items in guide["claims"].values() for r in items}
    refs.update(r for ids in guide["related"].values() for key in ids for r in node["reasons"][key]["refs"])
    return refs


def compare_reason(graph: Basis, sku: str, peer: str, reason: str):
    """Read both ends of a lead. No ranking of methods or automatic semantic approval."""
    left, right = (graph["profiles"][s] for s in (sku, peer))
    pair = graph["comparisons"][sku][peer]
    row = pair["reasons"][reason]
    guide = _read(graph, pair, sku, peer, reason)
    own = set(left["reasons"][reason]["refs"])
    own.update(m["left"][0] for m in row["rates"])
    own.update(r for route in row["local_standards"] for rid in route["left"]
               for r in left["standards"][rid]["refs"])
    own.update(v["left"] for v in row["benefits"])
    leads = _lead_refs(right, guide)
    grouped = [dict(factor=graph["catalogue"][item["code"]],
                    left={r: left["standards"][r]["compare"] for r in item["left"]},
                    right={r: right["standards"][r]["compare"] for r in item["right"]})
               for item in row["local_standards"]]
    return dict(scope=graph["scope"], confidence=graph["confidence"], relation=pair["relation"],
                question=left["reasons"][reason], material=row, reading=guide, criteria=grouped,
                registration={k: pair["registration"][k] for k in guide["parameters"]},
                left=dict(identity=left["identity"], evidence=_quotes(left, own)),
                right=dict(identity=right["identity"],
                           evidence=_quotes(right, guide["refs"], quarantine=guide["review"]),
                           leads=_quotes(right, leads, quarantine=guide["review"]),
                           review_only=_quotes(right, guide["review"])))


def compare_pair(graph: Basis, sku: str, peer: str):
    """Compact two-sided reading list. Only a ranked direction may be requested."""
    pair = graph["comparisons"][sku][peer]
    left, right = (graph["profiles"][s] for s in (sku, peer))

    def head(node):
        identity = node["identity"]
        return {k: identity.get(k) for k in ("sku", "model", "brand")}

    def extra(node, topics):
        return {q: dict(name=graph["topics"][q].get("name", q),
                        reasons={h: dict(text=node["reasons"][h]["text"], refs=node["reasons"][h]["refs"])
                                 for h in node["fields"][q]["active"]}) for q in topics}

    rows, held = {}, set()
    for h, row in pair["reasons"].items():
        guide = _read(graph, pair, sku, peer, h)
        other = _lead_refs(right, guide)
        focus = {ref for ids in guide["claims"].values() for ref in ids} or other
        # Show the full condition for an earlier comparison, apart from fresh leads.
        verification = {right["passages"][r]["slot"]: right["sources"][right["passages"][r]["slot"]]
                        for r in guide["recheck"]}
        held.update(right["passages"][r]["slot"] for r in guide["review"])
        rows[h] = dict(question=left["reasons"][h]["text"], basis=guide["basis"],
                       multiple=guide["multiple"], parameters=guide["parameters"],
                       left_refs=left["reasons"][h]["refs"], right_refs=guide["refs"],
                       lead_refs=sorted(other), leads_only={r: right["passages"][r] for r in sorted(focus)},
                       recheck_only=verification,
                       rates=[m for m in row["rates"] if m["right"][0] in guide["refs"]],
                       inherited=row["inherited"],
                       check=row["check"], review_required=bool(guide["review"] or row["needs_context"]))
    def originals(node, keys, excluded=()):
        groups = defaultdict(list)
        for key in sorted(set(keys)):
            groups[node["passages"][key]["slot"]].append(key)
        return {k: dict(evidence_id=node["sources"][k]["evidence_id"], refs=refs,
                        text=node["sources"][k].get("description") if k not in excluded else None,
                        excerpts={r: node["passages"][r]["text"] for r in refs}
                        if k in excluded or not node["sources"][k].get("description") else {})
                for k, refs in groups.items()}

    return dict(scope=graph["scope"], confidence=graph["confidence"], review_status=graph["review_status"],
                left=head(left), right=head(right), relation=pair["relation"], reasons=rows,
                left_only=extra(left, pair["left_only_topics"]), right_only=extra(right, pair["right_only_topics"]),
                left_sources=originals(left, (r for item in rows.values() for r in item["left_refs"])),
                right_sources=originals(right, (r for item in rows.values() for r in item["right_refs"]), held),
                conflicts=dict(left=left["conflicts"], right=right["conflicts"]),
                registration=pair["registration"], counter=pair["counter"],
                **({"choices": pair["choices"]} if "choices" in pair else {}))


def compare_driver(graph: Basis, sku: str, peer: str, code: str):
    """Look up either side's factor and separately return same-benefit, other-route pointers."""
    a, b = (card(graph, s, code) for s in (sku, peer))
    alternatives = []
    for source, target in ((a, peer), (b, sku)):
        node = graph["profiles"][target]
        for q, field in source.get("topics", {}).items():
            own = field["linked_benefits"]
            other = _shared(node, q)
            for k in sorted(own.keys() & other.keys()):
                if own[k]["basis"] != "shared":
                    continue
                path = node["benefits"][q]["paths"][k]
                codes = {c for r in path["standards"] for c in node["standards"][r]["codes"]}
                if code not in codes:
                    alternatives.append(dict(topic=q, benefit=k, target=target, other_codes=sorted(codes),
                                             source_ref=own[k]["ref"], evidence=_quotes(node, [other[k]])))
    return dict(left=a, right=b, shared_benefit_leads=alternatives, confidence="material_only")
