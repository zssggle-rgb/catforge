"""Reconstruct denominators, attribution, counterexamples and admissible claims from source."""
from collections import Counter, defaultdict
from decimal import Decimal

from intake import require
from role_diff import registered
from run import fingerprint
import role_emerging as reader


def _source_tracks(basis, ids):
    tracks = defaultdict(dict)
    for s in ids:
        n = basis["profiles"][s]
        for code, c in n["cards"].items():
            if c["standards"]:
                tracks["local", code][s] = sorted(c["standards"])
            elif c["claim_leads"]:
                tracks["lookup", code][s] = sorted(c["claim_leads"])
        for q, topic in basis["topics"].items():
            for code, value in topic.get("signals", []):
                item = registered(n, code)
                if item and item["value"] == str(value):
                    tracks["config", q, code, str(value)][s] = [item["ref"]]
            edge = n["fields"].get(q)
            if not edge or not edge["active"]:
                continue
            tracks["active", q][s] = sorted(edge["active"])
            if edge["level"] == "lead":
                tracks["lead", q][s] = sorted(edge["active"])
            for k, link in edge["paths"].items():
                if link["basis"] != "standard":
                    continue
                refs = sorted(link["standards"])
                require(refs and set(refs) <= n["standards"].keys(), "标准缺失")
                tracks["path", q, k][s] = refs
                roles = {n["reasons"][h]["role"] for h in link["reasons"]}
                if s in tracks.get(("lead", q), {}) and "核心" in roles:
                    tracks["focus", q, k][s] = refs
    return tracks


def _check_time(data, group, ids, rules, observations):
    pools = {x: [] for x in ("prior", "early", "late", "unknown")}
    for s in sorted(ids):
        node = data["basis"]["profiles"][s]
        row = group["items"][s]
        week = registered(node, rules["policy"]["week_field"])
        stamp = reader.date_key(week["value"]) if week else None
        tx = observations[s]
        first = min(tx, default=None)
        if stamp and (stamp in rules["policy"]["unverified"] or stamp > rules["end"] or
                      first and stamp > reader.date_key(first)):
            stamp = None
        expected = dict(brand=node["identity"]["brand"], model=node["identity"]["model"], registered=stamp,
                        date_source=week, weekly={k: [v[0], str(v[1])] for k, v in tx.items()}, first=first,
                        positioning=sorted(node["position"]["refs"]), unassigned=node["unassigned"],
                        source=node["source_sha256"])
        require(row == expected, "原文定位、登记周或首见成交不符")
        period = "unknown"
        if rules["split"] and stamp:
            period = ["prior", "early", "late"][int(stamp >= rules["start"]) + int(stamp >= rules["split"])]
        pools[period].append(s)
    require(group["cohorts"] == pools, "登记代际分母偏差")
    require(set(group["windows"]) == set(group["surges"]) == set(map(str, rules["windows"])), "缺少窗口")
    for width in rules["windows"]:
        check = [{}, {}]
        for s in ids:
            for side in range(2):
                weeks = rules["periods"][-2*width:][side*width:(side+1)*width]
                rows = [observations[s][k] for k in weeks if k in observations[s]]
                if rows:
                    amount = sum(v[1] for v in rows)
                    units = sum(v[0] for v in rows)
                    scales = rules["cuts"]
                    cuts = scales[group["spec"]] if isinstance(scales, dict) else scales
                    level = sum(amount >= Decimal(str(edge)) * units for edge in cuts)
                    check[side][s] = [level, units, str(amount)]
                if width == rules["base"] and side:
                    require(check[1].get(s, [None])[0] == data["basis"]["profiles"][s]["market"]["price_band"],
                            "当前价位偏离上游")
        require(check == group["windows"][str(width)], "量额或价带变化")


def _check_surge(group, paths, width):
    sides = [defaultdict(set), defaultdict(set)]
    old, new = group["windows"][width]
    for i, cross in enumerate((old, new)):
        for s, item in cross.items():
            for key in paths[s]:
                sides[i][key, item[0]].add(s)
    def brands(keys):
        return {group["items"][s]["brand"] for s in keys} - {"", None}
    expected = []
    for (key, band), after in sorted(sides[1].items()):
        before = sides[0][key, band]
        if len(before) >= len(after) or len(brands(before)) >= len(brands(after)):
            continue
        additions = after - before
        moved = {s for s in additions if s in old and old[s][0] != band}
        expected.append(dict(track=key, band=band, moved=sorted(moved), unseen=sorted(additions-moved),
                             exited=sorted(before-after)))
        view = reader.compare(group, width, band, group["tracks"][key]["key"])
        require(view["moved_in"] == sorted(moved) and view["unseen_before"] == sorted(additions-moved)
                and view["before"]["skus"] == sorted(before) and view["after"]["skus"] == sorted(after),
                "实际读取时遗失反例")
    require(group["surges"][width] == expected, "迁移或品牌计数错误")


def _check_observation(group, key, refs, all_refs, row):
    a, b = [set(group["cohorts"][t]) for t in ("early", "late")]
    x, y = a & refs.keys(), b & refs.keys()
    def brand(s):
        return group["items"][s]["brand"]
    hist = Counter(brand(s) for s in y if brand(s))
    largest = sorted(k for k in hist if hist[k] == max(hist.values()))
    def higher(exclude):
        n, m, i, j = [sum(bool(brand(s)) and brand(s) != exclude for s in ids) for ids in (a, b, x, y)]
        return n > 0 and m > 0 and j > i and Decimal(j)/m > Decimal(i)/n
    rising = higher(None)
    reliable = rising and len(hist) >= 2 and all(higher(v) for v in largest)
    prior = []
    if key[0] in ("lead", "focus"):
        broader = ("active", key[1]) if key[0] == "lead" else ("path", *key[1:])
        prior = sorted((a - x) & all_refs[broader].keys())
    verdict = "context"
    if key[0] in ("local", "lead", "focus"):
        verdict = "insufficient" if not a or not b else "no_rise"
        if reliable:
            verdict = "candidate"
        elif rising:
            verdict = "watch"
    require(row == dict(early=sorted(x), late=sorted(y), brands=sorted(hist), remove_largest=largest,
                        rising=rising, robust=reliable, earlier_alternatives=prior, status=verdict),
            "单品牌、代际、配置或主推反例判读有误")


def _history(data, graph, tag, group, code, row, known):
    prev = data.get("previous")
    old = prev["groups"].get(tag) if prev else None
    prior = old["tracks"].get(code) if old else None
    last, r = prev["rules"] if prev else {}, graph["rules"]
    if not prev:
        return dict(state="baseline", streak=0)
    if not prior:
        return dict(state="first_observation", streak=0)
    if prev["scope"]["fact_snapshot"] == graph["scope"]["fact_snapshot"]:
        unchanged = (all(prior[k] == row[k] for k in ("refs", "meaning"))
                     and all(last[k] == r[k] for k in ("policy", "channels", "cuts")))
        return dict(state="same_material", streak=prior["history"]["streak"] if unchanged else 0)
    changed = any(old["items"][s][k] != node[k] for s, node in group["items"].items()
                  if s in old["items"] for k in ("model", "brand"))
    if (changed or r["end"] <= last["end"] or row["meaning"] != prior["meaning"]
            or any(r[k] != last[k] for k in ("spec", "unit", "capacity", "policy", "channels", "cuts"))):
        return dict(state="incomparable", streak=0)
    a, b = set(prior["refs"]), set(row["refs"])
    delta = dict(added=[], changed_material=[], unverified=[], removed=sorted(a - b))
    for s in sorted(b - a):
        n = group["items"][s]
        if (s not in known and n["first"] and n["brand"] and n["registered"]
                and last["end"] < n["registered"] <= r["end"]):
            delta["added"].append(s)
        elif s in old["items"] and n["source"] != old["items"][s]["source"]:
            delta["changed_material"].append(s)
        else:
            delta["unverified"].append(s)
    supported = len(b) - len(delta["unverified"]) - len(delta["changed_material"])
    brands = {group["items"][s]["brand"] for s in (a & b) | set(delta["added"])} - {None, ""}
    growth = (row["key"][0] in ("lead", "focus", "local") and len(brands) > 1 and delta["added"]
              and supported > len(a) and supported*len(old["items"]) > len(a)*len(group["items"]))
    depth = prior["history"]["streak"] + 1 if growth else 0
    return dict(state="supply_expansion" if depth >= 2 else "tracking", streak=depth, **delta)


def screen(group, rules):
    """Re-test cohort leads by first turnover, earlier optional claims and observed market mix."""
    early, late = (set(group["cohorts"][x]) for x in ("early", "late"))
    items = group["items"]
    current = {s: reader.date_key(items[s]["first"]) for s in early | late if items[s]["first"]}
    young = {s for s, date in current.items() if date >= rules["split"]}
    old = set(current) - young
    width = rules["base"]
    weeks = rules["periods"]
    results = {}
    for code, row in group["tracks"].items():
        obs = row["observation"]
        if obs["status"] != "candidate":
            continue
        target = set(row["refs"])
        def tally(skus):
            return [len(target & skus), len(skus)]
        warnings = []
        # Could one missed older claim or one overstated recent claim erase the increase?
        a, b = len(target & early), len(target & late)
        if (a + 1)*len(late) >= b*len(early) or a*len(late) >= (b - 1)*len(early):
            warnings.append("single_record_sensitive")
        if not old or not young or len(target & young)*len(old) <= len(target & old)*len(young):
            warnings.append("first_sale_not_supportive")
        if obs["earlier_alternatives"]:
            warnings.append("check_earlier_positioning")
        key = row["key"]
        if key[0] == "lead":
            strong = {s for t in group["tracks"].values() if t["key"][:2] == ["path", key[1]]
                      for s in t["refs"]}
            if len({items[s]["brand"] for s in strong & target & late if items[s]["brand"]}) < 2:
                warnings.append("limited_standard_support")
        if key[0] == "local":
            strong = {s for t in group["tracks"].values() if t["key"][0] == "path" and t["key"][2] == key[1]
                      for s in t["refs"]}
            if not strong & target & late:
                warnings.append("local_only")
        turnover = []
        for step in (3, 2, 1):
            if len(weeks) < step * width:
                continue
            span = weeks[-step*width:][:width]
            qty = {s: sum(n["weekly"][w][0] for w in span if w in n["weekly"]) for s,n in items.items()}
            turnover.append([span[0], span[-1], sum(qty[s] for s in target), sum(qty.values())])
        if (len(turnover) < 3 or not all(x[3] for x in turnover) or
                not all(x[2]*y[3] < y[2]*x[3] for x,y in zip(turnover,turnover[1:]))):
            warnings.append("no_sustained_unit_share_growth")
        weak = {"local_only", "limited_standard_support", "first_sale_not_supportive", "single_record_sensitive"}
        results[code] = dict(first_sale=[tally(old), tally(young)], turnover=turnover, warnings=warnings,
                             decision="watch" if weak.intersection(warnings) else "candidate")
    return results


def verify(graph, data, keys):
    basis = data["basis"]
    rules = reader.rules(data)
    nodes = basis["profiles"]
    require(graph == dict(schema="emerging-supply-v1", anchors=sorted(keys), scope=data["scope"], rules=rules,
                          source=data["pins"], groups=graph["groups"], unplaced=sorted(
                              s for s in keys if not nodes[s]["market"]["spec"]),
                          review_status="candidate", confidence="fixed_profile_supply_only"), "范围或状态越界")
    wanted = {(nodes[s]["market"]["spec"], nodes[s]["market"]["capacity_band"]) for s in keys}
    expected = {fingerprint(k): k for k in wanted if k[0]}
    require(set(graph["groups"]) == set(expected), "规格漏项")
    tx = defaultdict(lambda: defaultdict(lambda: [0, Decimal(0)]))
    seen = set()
    for r in data["weekly"]:
        s, w = r["model_code"], r["period_label"]
        token = s, w, r["channel"]
        require(token not in seen, "重复周成交")
        seen.add(token)
        u, amt = r["quantity_units"], r["amount_cny"]
        if u is not None and amt is not None and Decimal(u) > 0 and Decimal(amt) > 0:
            tx[s][w][0] += int(Decimal(u))
            tx[s][w][1] += Decimal(amt)
    prev = data.get("previous")
    known = ({s for g in prev["groups"].values() for s in g["items"]} | set(prev["unplaced"])) if prev else set()
    counts = Counter(anchors=len(keys), groups=len(expected), unplaced=len(graph["unplaced"]))
    for tag, spec in expected.items():
        group = graph["groups"][tag]
        ids = {s for s, n in nodes.items() if (n["market"]["spec"], n["market"]["capacity_band"]) == spec}
        require((group["spec"], group["size"]) == spec and set(group["items"]) == ids, "观察分母不完整")
        _check_time(data, group, ids, rules, tx)
        refs = _source_tracks(basis, ids)
        require(set(group["tracks"]) == {fingerprint(k) for k in refs}, "遗漏驱动或线索")
        paths = defaultdict(list)
        for key, items in refs.items():
            code = fingerprint(key)
            row = group["tracks"][code]
            meaning = [basis["topics"].get(k, basis["catalogue"].get(k)) for k in key[1:]]
            require(row["key"] == list(key) and row["refs"] == items and row["meaning"] == fingerprint(meaning),
                    "证据串款或语义漂移")
            _check_observation(group, key, items, refs, row["observation"])
            require(row["history"] == _history(data, graph, tag, group, code, row, known), "历史重放或过早确认")
            if key[0] == "path":
                for s in items:
                    paths[s].append(code)
            counts[row["observation"]["status"]] += 1
            counts[row["history"]["state"]] += 1
        for width in group["windows"]:
            _check_surge(group, paths, width)
        require(group["checks"] == screen(group, rules), "旁证、时间交叉验证或降级不符")
        counts["demoted"] += sum(c["decision"] == "watch" for c in group["checks"].values())
        old = prev["groups"].get(tag) if prev else None
        require(group["retired"] == (sorted(old["tracks"].keys() - group["tracks"].keys()) if old else []),
                "历史撤回遗漏")
        counts["profiles"] += len(ids)
    return dict(counts)
