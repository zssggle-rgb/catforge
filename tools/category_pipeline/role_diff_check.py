"""Audit directed comparisons from the original fact graph and the sealed review ballot."""
from collections import Counter
from decimal import Decimal
import re
from unicodedata import normalize

from intake_check import require
from run import fingerprint
from role_diff import readings


def screen(data, votes):
    """Quarantine unsupported links. A partial match cannot upgrade the whole reason."""
    facts = data["facts"]
    cleared = []
    for s, t, h, quotes, i, j in votes:
        left, right = (facts["index"][k] for k in (s, t))
        trial = facts["products"][s]["comparisons"][t]["reasons"][h]
        if i not in left["passages"] or j not in right["passages"] or trial["state"] == "撤回":
            continue
        actual = left["reasons"][h]["refs"]
        if i not in actual or left["reasons"][h]["role"] != "核心":
            continue
        # A hit from free-text retrieval alone is insufficient. Seek corroboration
        # in the opposite product's own paths, or the independently reviewed slot.
        anchored = {right["passages"][ref]["slot"] for ref in trial["refs"] if ref in right["passages"]
                    and trial["state"] in ("保留", "收窄")}
        for q, field in left["fields"].items():
            if h not in field["active"]:
                continue
            for key in right["fields"].get(q, {}).get("active", []):
                anchored.update(right["passages"][r]["slot"] for r in right["reasons"][key]["refs"]
                                if r in right["passages"])
        if right["passages"][j]["slot"] not in anchored:
            continue
        a, b = left["passages"][i]["text"], right["passages"][j]["text"]
        if not isinstance(quotes, list) or len(quotes) != 2 or not all(
                isinstance(q, str) and 3 <= len(q) <= 40 and q in text for q, text in zip(quotes, (a, b))):
            continue
        x, y = [re.sub(r"[\d\W_]+", "", normalize("NFKC", q).casefold()) for q in quotes]
        if not x or not y or x in y or y in x or quotes[0] in b or quotes[1] in a:
            continue
        cleared.append([s, t, h, quotes, i, j])
    return sorted(cleared)


def _metrics(src, dst, h):
    # Rejoin compatible claims from both objects, never infer a missing unit.
    pairs = {}
    a = readings(src, src["reasons"][h]["refs"])
    b = readings(dst, dst["passages"])
    for unit in sorted(a.keys() & b.keys()):
        x, y = a[unit], b[unit]
        if len({Decimal(v) for _, v, _ in x}) != 1 or len({Decimal(v) for _, v, _ in y}) != 1:
            continue
        for l, u, one in x:
            for r, v, two in y:
                phrases = {one[i:i+3] for i in range(len(one)-2)
                           if all("一" <= ch <= "鿿" for ch in one[i:i+3]) and one[i:i+3] in two}
                if phrases and Decimal(v) != Decimal(u):
                    pairs.setdefault(unit, dict(unit=unit, left=[l, u], right=[r, v], subject=min(phrases),
                                                status="conditions_unverified"))
    return list(pairs.values())


def _value(node, code):
    value = node["parameters"].get(code, {})
    if code in {item["field"] for item in node["conflicts"]}:
        return None
    v = value.get("raw")
    if v is not None and str(v).strip().lower() not in {"", "-", "未知", "null", "n/a"}:
        return dict(ref=value["evidence_id"], value=str(v).strip())
    return None


def _config(facts, s, t, grouping):
    source, target = (facts["index"][i] for i in (s, t))
    topics, parallel = {}, {}
    for q, entry in sorted(facts["topics"].items()):
        first = source["fields"].get(q, {}).get("active")
        second = target["fields"].get(q, {}).get("active")
        if not (first or second):
            continue
        for code in {k for k, _ in entry.get("signals", [])} - grouping:
            topics.setdefault(code, []).append(q)
            if first and second:
                parallel.setdefault(code, []).append(q)
    verified = {}
    for code, active in topics.items():
        left, right = _value(source, code), _value(target, code)
        if left and right and left["value"] != right["value"]:
            verified[code] = dict(left=left, right=right, topics=active, parallel=parallel.get(code, []))
    return verified


def _trial(facts, s, t, h, ballot):
    old = facts["products"][s]["comparisons"][t]["reasons"][h]
    before = old["state"]
    refs = sorted(old["refs"]) if before in {"保留", "收窄"} else []
    source, target = facts["index"][s], facts["index"][t]
    require(all(r in target["passages"] for r in refs), "对手引文丢失")
    paths = {}
    for q, field in target["fields"].items():
        own = source["fields"].get(q, {})
        if field["active"] and h in own.get("active", []):
            for code, path in field["paths"].items():
                linked = own["paths"].get(code, {})
                if (h in linked.get("reasons", []) and path["basis"] == "standard"
                        and linked["basis"] == "standard"):
                    paths.setdefault(q, {})[code] = sorted(path["standards"])
    context = sorted(r for r, row in target["passages"].items() if r not in refs and any(
        target["passages"][v]["slot"] == row["slot"] for v in refs))
    accepted = None
    decision = "shared_standard" if paths and before != "撤回" else "unknown"
    if refs:
        decision = "common" if before == "保留" else "partial"
    if ballot:
        quotes, left, right = ballot
        accepted = dict(left=left, right=right, quotes=quotes)
        decision = "route_candidate"
    rates = _metrics(source, target, h)
    return dict(inherited=before, shared_refs=refs, review=accepted, rates=rates, context_leads=context, standards=paths,
                decision="reported_rate" if rates else decision)


def _topics(data, s, peers, counts):
    facts = data["facts"]
    index = facts["index"]
    comparisons = facts["products"][s]["comparisons"]
    expected = {}
    for q, scope in facts["topics"].items():
        def state(k):
            f = index[k]["fields"].get(q)
            return f["level"] if f and f["active"] else None
        lead = [t for t in peers if state(t) == "lead"]
        if not lead and state(s) != "lead":
            continue
        same = [t for t in lead if comparisons[t]["relation"]["segment"]]
        masks = data["masks"][q]
        retained = [t for t in same if s in masks[t] or t in masks[s]]
        gap = sorted(t for t in peers if comparisons[t]["relation"]["segment"] and t not in lead
                     and state(s) == "lead")
        internal = sorted(t for t, row in comparisons.items() if state(t) == "lead"
                          and row["relation"]["same_brand"] and row["relation"]["segment"])
        subject = index[s]["fields"].get(q, {}) if state(s) else {}
        direct = sorted(k for k, path in subject.get("paths", {}).items() if path["basis"] == "standard")
        expected[q] = dict(level=state(s), reasons=sorted(subject.get("active", [])), drivers=direct,
                           co_lead=same, emphasis=gap, alternative=[t for t in peers if state(t) == "option"],
                           unlinked=[t for t in peers if not state(t)], lead=lead, internal=internal, retained=retained)
        counts.update(one_sided=len(gap), optional=sum(state(t) == "option" for t in gap),
                      groups=int(bool(gap)), counter=int(bool(same and gap)))
    return expected


def verify(graph, data, keys, votes):
    facts = data["facts"]
    require(len(keys) == len(set(keys)) > 0 and set(graph["products"]) == set(keys)
            and set(keys) <= facts["index"].keys(), "范围不符")
    meta = dict(schema="peer-contrast-v1", source=data["pins"], scope=facts["scope"],
                review_status="candidate", confidence="supply_only")
    require(fingerprint(meta) == fingerprint({k: v for k, v in graph.items() if k != "products"}),
            "候选角色、来源或范围错误")
    ballots = {(s, t, h): v for s, t, h, *v in votes}
    require(len(ballots) == len(votes) and sorted(votes) == screen(data, votes), "复核证据越界")
    counts = Counter(products=len(keys), accepted=len(votes))
    for s in keys:
        node = facts["index"][s]
        rows = facts["products"][s]["comparisons"]
        ranked = sorted((c["relation"]["rank"], t) for t, c in rows.items() if c["relation"]["rank"])
        peers = {}
        for rank, t in ranked:
            relation = rows[t]["relation"]
            config = _config(facts, s, t, data["grouping"])
            results = {}
            for h, item in node["reasons"].items():
                if item["role"] == "核心":
                    record = _trial(facts, s, t, h, ballots.pop((s, t, h), None))
                    results[h] = record
                    counts[record["decision"]] += 1
            peers[t] = dict(relation=relation, registration=config, reasons=results)
            counts.update(peers=1, registrations=len(config), comparisons=len(results),
                          parallel=sum(bool(v["parallel"]) for v in config.values()))
        expected = dict(segment=node["market"]["segment"], peers=peers, fields=_topics(data, s, peers, counts))
        require(fingerprint(expected) == fingerprint(graph["products"][s]), f"对手、证据、数值或差异范围错误 {s}")
    require(not ballots, "引用未交付的比较")
    return dict(counts)
