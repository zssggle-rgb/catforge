"""Turn independently supported observations into five candidate groups. No model I/O."""
from analysis import packed
from product_definition import project
from product_material import fingerprint

ROLES = {"": "直接回应", "?": "比较前提", "+": "补充依据"}


def nominations(links, reverse=False):
    result = {}
    for k, values in links.items():
        for value in values:
            ref = value.lstrip("?+")
            pair = (ref, k) if reverse else (k, ref)
            role = ROLES[value[:-len(ref)]]
            if pair in result and result[pair] != role:
                role = "争议"
            result[pair] = role
    return result


def anchors(points, directions, r, s):
    """Keep only specific anchors. Disjoint fragments require unique ownership on both sides."""
    basis, refs = set(points[s]["basis"]), set(directions[r]["refs"])
    if basis & refs:
        return sorted(basis & refs)
    def slots(keys):
        return {ref.split(".")[0] for ref in keys}
    common = slots(basis) & slots(refs)
    if len(common) != 1:
        return []
    if any(slots(p["basis"]) & common for k, p in points.items() if k != s):
        return []
    if any(slots(q["refs"]) & common for k, q in directions.items() if k != r):
        return []
    return sorted(x for x in basis | refs if x.split(".")[0] in common)


def reconcile(profiles, forward, review):
    checks = review["checks"]
    points = profiles["points"]
    directions = profiles["directions"]
    left = nominations(forward["links"])
    right = nominations(review["reverse"], reverse=True)
    agreed, held, issues = {}, {}, {}
    for r, s in sorted(set(left) | set(right)):
        role, back = left.get((r, s)), right.get((r, s))
        proof = anchors(points, directions, r, s)
        if role == back and role in ROLES.values() and checks[s] == checks[r] == "OK" and (
                role != "直接回应" or proof):
            agreed[r, s] = dict(role=role, anchors=proof or points[s]["basis"], origin="双向核验")
        else:
            held[r + "/" + s] = [role, back]
    pending = {k: v for k, v in checks.items() if v != "OK"}
    for i, row in enumerate(review["missing"], 1):
        issues[f"M{i}"] = row
    for k in pending:
        if k in directions:
            issues[k] = dict(text=pending[k], refs=directions[k]["refs"])
        elif k in points and points[k]["lead"]:
            issues[k] = dict(text=pending[k], refs=points[k]["basis"])
    for h, line in forward["motives"].items():
        endorsed = set(review["support"][h])
        if (checks[h] == "OK" and endorsed and endorsed < set(line["points"])
                and all(checks[s] == "OK" for s in endorsed)):
            # The reverse reader explicitly found this set sufficient for the whole statement.
            line["points"] = sorted(endorsed)
        if checks[h] != "OK" or set(line["points"]) != endorsed or not endorsed or any(
                checks[s] != "OK" for s in line["points"]):
            pending[h] = checks[h] if checks[h] != "OK" else "整机理由支撑不一致"
            if line["role"] == "核心" or h in review["main"]:
                issues[h] = dict(text=line["text"], refs=sorted({ref for s in line["points"]
                                                                for ref in points[s]["basis"]}))
    direct = {r for (r, s), edge in agreed.items() if edge["role"] == "直接回应"}
    for r, q in directions.items():
        if r not in direct and any(r + "/" + s in held and points[s]["lead"] for s in points):
            issues.setdefault(r, dict(text=q["question"], refs=q["refs"]))
    return agreed, held, pending, issues


def product_view(src, profiles, pending):
    points, bindings = {}, {}
    for s, point in profiles["points"].items():
        if s in pending:
            continue
        item = dict(point, links={})
        for param in point["parameters"]:
            if src.source["origins"][param]["state"] != "recorded":
                continue
            if sum(param in p["parameters"] for p in profiles["points"].values()) == 1:
                item["links"][param] = "同属性"
                bindings[param] = dict(anchor=point["basis"][0], scope="同属性")
        points[s] = item
    pos = profiles["position"] if "position" not in pending else dict(text="", refs=[])
    return dict(identity=src.source["identity"], evidence_sha256=src.checksum,
                points=points, position=pos, bindings=bindings, **project(src, pos, points, bindings))


def assemble(src, profiles, forward, review, resolved, audit):
    edges, held, pending, issues = resolved
    product = product_view(src, profiles, pending)
    points = product["points"]
    directions = {k: v for k, v in profiles["directions"].items() if k not in pending}
    reverse = {s: {} for s in points}
    rows, aliases, known = {}, {}, {}
    for r, q in directions.items():
        links = {s: edges[r, s] for s in points if (r, s) in edges}
        signature = packed([q["compare"], q["scene"], sorted(q["refs"]), links])
        if signature in known:
            aliases[r] = known[signature]
        else:
            known[signature] = r
        for s, item in links.items():
            reverse[s][r] = item["role"]
        rows[r] = dict(standard=q["compare"], context=q["scene"], edges=links,
                       state="有厂家依据" if any(e["role"] == "直接回应" for e in links.values()) else "未核实")
    linked = {s: sorted(r for r, role in mapping.items() if role == "直接回应" and r not in aliases)
              for s, mapping in reverse.items()}
    details = {"W" + s[1:]: dict(text=p["benefit"], point=s, sources=p["basis"], standards=linked[s])
               for s, p in points.items()}
    main, other, supporting, conflicts, whole, drivers = {}, {}, {}, {}, {}, {}
    additional = {}
    for h, line in forward["motives"].items():
        if h in pending:
            continue
        if line["role"] == "核心" and h not in review["main"]:
            conflicts[h] = [line["role"], h in review["main"]]
        elif line["role"] != "核心" and h in review["main"]:
            additional[h] = line["role"]
        picks = line["points"]
        standards = sorted({r for s in picks for r in linked[s]})
        whole[h] = dict(**line, standards=standards, details=["W" + s[1:] for s in picks],
                        sources=sorted({k for s in picks for k in points[s]["basis"]}))
        # Preserve a nomination even when rank is disputed. Do not promote it by vote.
        group = main if line["role"] == "核心" else other if line["role"] == "重要" else supporting
        group[h] = whole[h]
        for r in standards:
            sources = sorted(s for s in picks if r in linked[s])
            driver = drivers.setdefault(r, dict(criterion=directions[r]["compare"], reasons=[], points=[],
                                                anchors=[], status="候选，待跨款及消费者验证"))
            driver["reasons"].append(h)
            driver["points"] = sorted(set(driver["points"]) | set(sources))
            driver["anchors"] = sorted({k for s in driver["points"] for k in edges[r, s]["anchors"]})
    slots = src.source["source_slots"]
    used = {ref.split(".")[0] for p in points.values() for ref in p["basis"] + p["lead"]}
    missing = sorted(k for k in slots if slots[k]["kind"] == "selling_point" and k not in audit["omitted"]
                     and k not in src.source["unknown"] and k not in used)
    unranked = sorted(s for s, p in points.items() if p["lead"] and not any(
        s in h["points"] for h in whole.values()))
    unpaired = sorted(k for k, row in rows.items() if row["state"] == "未核实")
    withheld_fields = {k: p["unverified_fields"] for k, p in points.items() if p["unverified_fields"]}
    narrowed = {h: sorted(set(row["points"]) - set(whole[h]["points"]))
                for h, row in audit["forward"]["motives"].items()
                if h in whole and set(whole[h]["points"]) < set(row["points"])}
    partial = bool(held or pending or issues or conflicts or missing or unranked or unpaired or withheld_fields or narrowed
                   or any(not x["standards"] for x in main.values()))
    state = "partial" if partial else "complete"
    # A sparse matching result must not pass just because one comparison survived.
    if not (main and points and directions and drivers) or len(unpaired) * 2 > len(rows):
        state = "review"
    # A non-selective reader may confirm evidence, but cannot establish an order.
    undifferentiated = len(audit["forward"]["motives"]) > 1 and (
        not review["main"] or set(review["main"]) == audit["forward"]["motives"].keys())
    view = dict(primary=main, other=other, supporting=supporting, disagreements=conflicts, additional=additional,
                priority_undetermined=undifferentiated,
                uncovered_core=unranked, complete=state == "complete")
    groups = dict(facts=dict(value=src.source, sha256=src.checksum, unknown=src.source["unknown"]),
                  product=dict(value=product, unaccounted=missing, withheld_fields=withheld_fields,
                               withheld=[s for s in profiles["points"] if s in pending]),
                  demand=dict(value=dict(directions=directions, status="需求假设", feedback="未验证"),
                              pending={k: v for k, v in pending.items() if k in profiles["directions"]}),
                  links=dict(value=dict(rows=rows, reverse=reverse, aliases=aliases, held=held), unpaired=unpaired),
                  reasons=dict(value=dict(reasons=details, whole=whole, drivers=drivers), view=view))
    return dict(identity=src.source["identity"], review_status="candidate", confidence="厂家材料推断，未验证实际选择",
                state=state, groups=groups, pending=pending, unresolved=issues, audit=audit, removed_support=narrowed,
                evidence_sha256=src.checksum, result_sha256=fingerprint(groups))
