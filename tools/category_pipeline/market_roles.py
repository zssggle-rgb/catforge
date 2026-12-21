"""Market-specific hypotheses. A current claim cannot date first adoption or explain sales."""
from collections import defaultdict
from typing import TypedDict

from intake_check import require


class Role(TypedDict):
    segment: str
    driver: str
    cohort: list[str]
    members: list[str]
    promoted: dict[str, list[str]]
    shared: list[list[str]]
    contrasts: list[list[str]]
    core: bool
    basic: bool
    differentiated: bool
    emerging: bool | None
    unknown: list[str]


def _promoted(data, members):
    result = {}
    for sku, keys in members.items():
        whole = data["docs"][sku]["groups"]["reasons"]["value"]["whole"]
        for key in keys:
            question = data["values"]["questions"][key]
            if any(whole[h]["role"] == "核心" and question["direct"].keys() & set(whole[h]["points"])
                   for h in question["whole"]):
                result.setdefault(sku, []).append(key)
    return {s: sorted(keys) for s, keys in result.items()}


def generate(data, ask, workers):
    markets = data["markets"]
    fields = data["fields"]["fields"]
    brand = {s: r["brand_name"] for s, r in data["roster"].items()}
    pairs, shared = defaultdict(set), defaultdict(list)
    for sku, edges in data["peers"]["peers"].items():
        for edge in edges:
            other = edge["sku"]
            if not (brand[sku] and brand[other] and brand[sku] != brand[other] and edge["fields"]):
                continue
            pairs[sku].add(other)
            for fid in edge["fields"]:
                require({sku, other} <= fields[fid]["members"].keys(), "角色引用非共同战场")
                shared[fid].append([sku, other])

    roles: dict[str, Role] = {}
    for fid, field in fields.items():
        cohort = set(markets["segments"][field["segment"]]["skus"])
        members = set(field["members"])
        require(members <= cohort, "战场越过可比市场")
        promoted = _promoted(data, field["members"])
        contrasts = [[s, t] for s in sorted(promoted) for t in sorted(pairs[s] & cohort - promoted.keys())]
        links = sorted(shared[fid])
        covered = {sku for pair in links for sku in pair}
        roles[fid] = Role(segment=field["segment"], driver=field["driver"], cohort=sorted(cohort),
                          members=sorted(members), promoted=promoted, shared=links, contrasts=contrasts,
                          core=any(s in promoted and t in promoted for s, t in links),
                          basic=bool(links) and cohort == members == covered, differentiated=bool(contrasts),
                          emerging=None, unknown=sorted(cohort - members))
    return dict(schema="category-roles-v1", scope=data["scope"], review_status="candidate",
                periods=markets["periods"]["recent"], roles=roles,
                confidence="核心看同场双方主推，基础看可比全覆盖，差异只指宣传侧重。未见记录不代表功能缺失。"
                           "缺历史主张和购买决策证据，新兴及真实选择影响待核。")
