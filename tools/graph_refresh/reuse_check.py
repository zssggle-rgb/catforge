"""Audit the resolved candidate against original evidence, without calling the generator."""
from __future__ import annotations

from collections import Counter

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.sources import require

from .material_changes import clean
from .profile_reuse import project
from .reuse_review import readings


def _check_sources(base, row):
    sku, source = row["sku"], base["source"]
    product, prior = base["product"], base["before"]
    after = product["profile"]
    require(prior["sku"] == sku == after["sku"] and prior["period"] == after["period"],
            "Mixed SKU or period")
    nodes = {n["id"]: n for n in base["facts"]}
    require(len(nodes) == len(base["facts"]) and all(
        n["data"]["model_code"] == sku and n["key"][:2] == [source["project_id"], source["category_code"]]
        for n in nodes.values()), "Foreign fact")
    identities = [n["data"] for n in nodes.values() if n["kind"] == "sku"]
    require(len(identities) == 1 and identities[0]["model_name"] == product["model"]
            and product["brand"] in [identities[0]["registered_brand"].get(k)
                                     for k in ("brand_name", "sub_brand_name")], "Wrong brand/model")
    saved = product["positioning"] + prior["claims"]
    incoming = product["positioning"] + after["claims"]
    slots = {v["slot"]: v for v in saved}
    facts = {n["data"]["slot"]: n for n in nodes.values() if "slot" in n["data"]}
    require(len(slots) == len(saved) == len(incoming) == sum("slot" in n["data"] for n in nodes.values())
            and slots.keys() == facts.keys() == {v["slot"] for v in incoming}
            and len({n["data"]["row_id"] for n in facts.values()}) == 1, "Ambiguous manufacturer document")
    extra = {}
    if base["expert"]:
        expert = base["expert"]["profile"]
        identity = expert["identity"]
        require(identity["model"] == product["model"] and identity["sku"] == sku
                and identity["brand"] == product["brand"] and all(identity[k] == source[k]
                for k in ("project_id", "category_code")), "Wrong expert product")
        extra = expert["sources"] | expert["audiences"]
        require(len(extra) == len(saved) and len({x["row_id"] for x in extra.values()}) == 1,
                "Mixed expert rows")
    labels = []
    for item in incoming:
        slot = item["slot"]
        key = f"E{slot}"
        old, n = slots[slot], facts[slot]
        d = n["data"]
        require(d["period"] == prior["period"] and all(
            d[k] == old[k] == item[k] for k in ("title", "description")), "Changed source text")
        ref = dict(slot=slot, period=d["period"], row=d["row_id"], approved=prior["row_id"],
                   current=after["row_id"], fact=n["id"], text=hash_of([item["title"], item["description"]]))
        if extra:
            v = extra[key]
            require(v["slot"] == slot and v["kind"] == n["kind"] and
                    all(v[k] == d[k] for k in ("title", "description")) and
                    v["evidence_id"] == f"model_point_comparison:{v['row_id']}:{slot}", "Mixed expert source")
            ref["expert"] = v["evidence_id"]
        require(row["references"][key] == ref, "Wrong row or slot mapping")
        if item.get("tag") != old.get("tag"):
            require(not clean(old["tag"]) and clean(item["tag"]), "Rewritten label")
            labels.append(dict(slot=slot, tag=item["tag"]))
    require(len(row["references"]) == len(saved) and row["labels"] == labels
            and sorted(v["slot"] for v in labels) == base["impact"]["slots"], "Changed label scope")
    require(base["points"], "No approved points")
    for point in base["points"].values():
        require(point["sku"] == sku and point["model"] == product["model"] and point.get("_references"),
                "Unattributed selling point")
        for ev in point["_references"]:
            d = nodes[ev["fact_id"]]["data"]
            require(ev["slot"] == d["slot"] and ev["row_id"] == d["row_id"] and ev["ref"] == f"E{d['slot']}"
                    and ev["source_table"] == d["source_table"]
                    and ev["evidence_id"] in {f"{table}:{d['row_id']}:{d['slot']}"
                                              for table in (d["source_table"], d["source_table"].split(".")[-1])}
                    and ev["excerpt"] and any(ev["excerpt"] in (d.get(k) or "")
                                              for k in ("title", "description", "tag")), "Detached quote")


def _check_view(base, row, view, decisions):
    # Undo exactly the permitted edits in the resolved view. Anything left is a leak.
    old = base["before"]["attributes"]
    incoming = base["product"]["profile"]["attributes"]
    changed = {k for k in old.keys() | incoming.keys()
               if k not in old or k not in incoming or canonical(old[k]) != canonical(incoming[k])}
    require(changed == row["updates"].keys() == base["impact"]["fields"].keys(), "Wrong update set")
    resolved = view["profile"]
    if resolved["attributes"] != old:
        expected = base["product"]["profile"]["attribute_digest"] if resolved["attributes"] == incoming else None
        require(resolved["attribute_digest"] == expected, "Wrong attribute snapshot")
        resolved["attribute_digest"] = base["before"]["attribute_digest"]
    for field in changed:
        edit = row["updates"][field]
        values = old.get(field), incoming.get(field)
        nodes = [x for x in view["facts"] if x["kind"] == "parameter" and x["data"]["field"] == field]
        require(len(nodes) <= 1, "Ambiguous parameter")
        key = nodes[0]["id"] if nodes else None
        edges = [d["edge"] for d in view["definitions"] if d["parameter"] == key]
        answer = decisions.get("claims", {}).get(field)
        eligible = (key and edges and answer and not answer["conflict"] and
                    field not in base["impact"]["field_review"] and not base["expert"] and
                    all(q["parameter"] != key for q in base["direct"]))
        slots = answer["supports"] if eligible else []
        state = ("corroboration" if slots else "registration") if eligible else "hold"
        value = values[1] if eligible else values[0]
        require(view["profile"]["attributes"].get(field) == value, "Stale profile")
        if field in old:
            view["profile"]["attributes"][field] = old[field]
        if nodes:
            require(nodes[0]["data"]["raw"] == value, "Stale fact")
            nodes[0]["data"]["raw"] = values[0]
            if eligible:
                previous = next(x["evidence"] for x in base["facts"] if x["id"] == key)
                require(nodes[0]["evidence"] == dict(table=previous["table"], model_code=row["sku"],
                                                     evidence_id=edit["evidence_id"]), "Old parameter citation")
                nodes[0]["evidence"] = previous
        for edge in edges:
            require(edge["from"] == key and edge["evidence"], "Invalid definition")
            for ev in edge["evidence"]:
                require(ev["sku"] == row["sku"] and ev["field"] == field and ev["raw"] == value
                        and ev["relation"] == "字段定义", "Stale or misdirected definition")
                ev["raw"] = values[0]
        expected = dict(node=key, previous=values[0], value=values[1], scope=state, supporting_slots=slots,
                        definitions=[hash_of(edge) for edge in edges], boundary=base["impact"]["boundaries"][field],
                        evidence_id=hash_of([base["impact"]["evidence_id"], field, values[1]]))
        require(canonical(edit) == canonical(expected), "Evidence expanded or conflict hidden")
    original = {k: base[k if k != "profile" else "before"] for k in view}
    require(canonical(view) == canonical(original), "Unexpected profile, point, expert or comparison change")


def _check_pairs(base, row, decisions):
    edges = base["choices"]
    require({(x["anchor"], x["peer"]) for x in edges} ==
            {tuple(p) for p in base["impact"]["existing_directions"]}
            and len(edges) == len(row["comparisons"]), "Missing or extra direction")
    terms = decisions.get("phrases", {})
    for source, change in zip(edges, row["comparisons"]):
        hits = []
        for k, text in dict(source["decision"], reason=source["reason"]).items():
            if not text or k == "kind":
                continue
            for field, vote in terms.items():
                for kind, words in vote.items():
                    hits.extend([field, k, kind, w] for w in words if w in text)
        level = "unchanged"
        if hits:
            level = "adjacent"
        if any(h[2] == "same" for h in hits):
            level = "tradeoff"
        if any(h[1:3] == ["required", "same"] for h in hits):
            level = "condition"
        if terms.keys() != row["updates"].keys():
            level = "review"
        require(change == dict(anchor=source["anchor"], peer=source["peer"], evidence_id=hash_of(source),
                               hits=sorted(hits), scope=level), "Incorrect comparison evidence")


def verify(snapshot, answers, candidate):
    require(snapshot["schema"] == "reuse-input/v1" and answers["input"] == hash_of(snapshot)
            and candidate == dict(schema="profile-overlay/v1", input=answers["input"], readings=hash_of(answers),
                                  review_status="pending", roots=snapshot["roots"], products=candidate["products"])
            and len(candidate["products"]) == len(snapshot["products"]), "Mixed edition, coverage or status")
    seen, fields, comparisons = set(), Counter(), Counter()
    for base, row, decisions in zip(snapshot["products"], candidate["products"], readings(snapshot, answers)):
        identity = base["source"]["category_code"], base["impact"]["sku"]
        require(identity not in seen and base["impact"]["action"] in ("reuse", "local_evidence")
                and row["sku"] == identity[1] and row["source"] == base["source"]
                and row["review_status"] == "pending" and row["confidence"] == "candidate"
                and set(row) == {"sku", "source", "baseline", "review_status", "confidence", "references",
                                 "labels", "updates", "comparisons"}, "Foreign or promoted product")
        seen.add(identity)
        _check_sources(base, row)
        _check_view(base, row, project(base, row), decisions)
        _check_pairs(base, row, decisions)
        fields.update(x["scope"] for x in row["updates"].values())
        comparisons.update(x["scope"] for x in row["comparisons"])
    return dict(verified=hash_of(candidate), products=len(seen), updates=dict(fields),
                directions=dict(comparisons), protected=sum(v["count"] for v in snapshot["roots"].values())-len(seen))
