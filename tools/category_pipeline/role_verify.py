"""Reconstruct supply-side roles from directed cross-brand comparisons and SKU evidence."""
from collections import Counter, defaultdict

from intake_check import require


def _comparisons(data, fields):
    brands = {k: row["brand_name"] for k, row in data["roster"].items()}
    shared, targets = defaultdict(set), defaultdict(set)
    for source, edges in data["peers"]["peers"].items():
        for edge in edges:
            target = edge["sku"]
            if not edge["fields"] or not brands[source] or not brands[target] or brands[source] == brands[target]:
                continue
            for fid in edge["fields"]:
                require(fid in fields and {source, target} <= fields[fid]["members"].keys(),
                        f"同场竞品引用越界 {fid}")
                shared[fid].add((source, target))
            targets[source].add(target)
    return shared, targets


def _promoted(data, members):
    promoted = {}
    questions = data["values"]["questions"]
    for sku, keys in members.items():
        reasons = data["docs"][sku]["groups"]["reasons"]["value"]["whole"]
        matches = []
        for key in keys:
            require(key.partition("/")[0] == sku and key in questions, f"主推依据跨款 {key}")
            q = questions[key]
            direct = q["direct"]
            require(direct and all(direct.values()) and set(q["whole"]) <= reasons.keys(),
                    f"战场问题缺少直接回应或整机理由越界 {key}")
            core_points = {s for h in q["whole"] if reasons[h]["role"] == "核心" for s in reasons[h]["points"]}
            if core_points & direct.keys():
                matches.append(key)
        if matches:
            promoted[sku] = sorted(matches)
    return promoted


def verify(result, data):
    scope, markets, fields = data["scope"], data["markets"], data["fields"]["fields"]
    require(set(result) == {"schema", "scope", "review_status", "confidence", "periods", "roles"}
            and result["schema"] == "category-roles-v1" and result["review_status"] == "candidate"
            and isinstance(result["confidence"], str) and result["confidence"].strip()
            and result["scope"] == scope and result["periods"] == markets["periods"]["recent"]
            and all(data[k].get("scope", scope) == scope for k in ("markets", "fields", "values", "peers")),
            "角色范围、时期或审核状态不符")
    require(result["roles"].keys() == fields.keys(), "角色与战场范围不一致")
    shared, targets = _comparisons(data, fields)
    counts = Counter(roles=len(fields), core=0, basic=0, differentiated=0, emerging=0,
                     promoted=0, promoted_questions=0, shared=0, contrasts=0, unknown=0)
    for fid, field in fields.items():
        segment = field["segment"]
        cohort = set(markets["segments"][segment]["skus"])
        members = set(field["members"])
        require(members and members <= cohort, f"战场成员超出近期市场 {fid}")
        promoted = _promoted(data, field["members"])
        pairs = shared[fid]
        opposite = sorted([s, t] for s in promoted for t in targets[s] if t in cohort and t not in promoted)
        covered = {sku for pair in pairs for sku in pair}
        core = any(a in promoted and b in promoted for a, b in pairs)
        basic = bool(pairs) and covered == members == cohort
        expected = dict(segment=segment, driver=field["driver"], cohort=sorted(cohort), members=sorted(members),
                        promoted=promoted, shared=sorted(map(list, pairs)), contrasts=opposite, core=core,
                        basic=basic, differentiated=bool(opposite), emerging=None, unknown=sorted(cohort - members))
        actual = result["roles"][fid]
        require(actual == expected and all(actual[k] is expected[k] for k in ("core", "basic", "differentiated")),
                f"主推、竞品证据、角色或未知范围不一致 {fid}")
        counts.update(core=int(core), basic=int(basic), differentiated=int(bool(opposite)),
                      promoted=len(promoted), promoted_questions=sum(map(len, promoted.values())),
                      shared=len(pairs), contrasts=len(opposite), unknown=len(cohort - members))
    return dict(counts)
