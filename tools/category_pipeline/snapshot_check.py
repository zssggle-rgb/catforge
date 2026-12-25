"""Cross-check the index against upstream assignments and actual factory read paths."""
from collections import Counter
from pathlib import Path

import driver_basis
from category_snapshot import Snapshot
from intake import identifier, read, require
from snapshot_sources import Sources, limitations


def _scope(graph, data):
    profiles = data.basis["profiles"]
    require(graph["schema"] == "category-snapshot-v1" and graph["review_status"] == "candidate"
            and graph["confidence"] == "evidence_only" and graph["scope"] == data.scope
            and graph["edition"] == data.edition() and graph["assets"] == data.assets, "混版或越过候选边界")
    keys = profiles.keys()
    require(keys == data.intake["accepted"].keys() == data.basis["comparisons"].keys()
            == data.facts["index"].keys() == data.peers["tracking"]["main"].keys()
            == data.roles["products"].keys() == data.differences["products"].keys()
            == data.purposes["products"].keys() and keys <= data.roster.keys(), "跨图名单不完整")
    require(data.facts["topics"] == data.basis["topics"] == data.purposes["topics"]
            and data.facts["drivers"] == data.basis["catalogue"], "价值目录不一致")
    periods = data.markets["periods"]
    require(graph["periods"] == dict(weeks=periods["history"], recent=periods["recent"],
                                    channels=periods["channels"], daily_quotes=None, voc=None),
            "成交周期错配或虚构其他来源日期")
    members = data.markets["members"]
    require(data.roster.keys() == members.keys() and
            {s for s, v in members.items() if v["semantic"]} == keys, "成交与画像分母混用")
    require(graph["coverage"] == dict(roster=len(members), profiles=len(keys), excluded=data.intake["excluded"],
            states=dict(Counter(v["state"] for v in data.intake["accepted"].values())),
            market_only=sorted(members.keys() - keys), markets=len(data.roles["markets"]),
            topics=len(data.purposes["topics"]), drivers=len(data.facts["drivers"]), weekly_rows=data.weekly_rows),
            "缺口或来源范围丢失")


def _market(data, code):
    source = data.purposes["segments"][code]
    facts = data.facts["markets"][code]
    roles = data.roles["markets"][code]
    cohort = {s for s, row in data.markets["members"].items() if row["segment"] == code}
    known = cohort & data.basis["profiles"].keys()
    require(sorted(cohort) == source["total"]["skus"] and source["total"] == facts["total"] == roles["total"]
            and facts["profiled"] == roles["profiled"] and sorted(known) == facts["profiled"]["skus"]
            and sorted(cohort - known) == facts["market_only"], "市场成员或量价分母不符")
    for q, row in facts["fields"].items():
        require(q in roles["fields"] and q in data.basis["topics"], "市场角色脱离战场")
        active = [s for s in known if data.basis["profiles"][s]["fields"].get(q, {}).get("active")]
        require(row["active"]["skus"] == sorted(active), "战场参加者与有效画像不一致")


def _product(data, s, index, counts):
    n = data.basis["profiles"][s]
    path = Path(data.assets["intake"]["manifest"]).parent / ("sku-" + identifier(s) + ".json")
    doc = read(path, data.intake["accepted"][s]["sha256"])
    slots = doc["groups"]["facts"]["value"]["source_slots"]
    require(index["profile_state"] == doc["provenance"]["state"] == data.intake["accepted"][s]["state"]
            and index["limits"] == limitations(doc),
            "接入状态被改写")
    counts["partial"] += index["profile_state"] == "partial"
    require(doc["identity"] == n["identity"] and doc["identity"]["sku"] == s
            and doc["source_sha256"] == index["source"] == n["source_sha256"]
            and slots == {**n["sources"], **n["audiences"]}, "单款身份或原始证据已改变")
    for ref, row in n["passages"].items():
        require(doc["passages"].get(ref) == [row["slot"], row["text"]]
                and row["evidence_id"] == slots[row["slot"]]["evidence_id"], "引文来源不属于该款")
    segment = index["market"]
    require(n["market"] == data.markets["members"][s] and n["market"]["segment"] == segment
            == data.roles["products"][s]["segment"] == data.differences["products"][s]["segment"],
            "市场归属不一致")
    require(index["topics"] == sorted(q for q, field in data.facts["index"][s]["fields"].items()
                                      if field["active"])
            and set(index["topics"]) <= data.purposes["products"][s]["links"].keys(), "战场遗漏或越界")
    require(index["cautions"] == dict(conflicts=len(n["conflicts"]), held=len(n["held_links"]),
                                      unassigned=n["unassigned"]), "丢失冲突或待核事项")
    counts["conflicted"] += bool(n["conflicts"])
    counts["held"] += len(n["held_links"])
    counts["unplaced"] += segment is None
    counts["unassigned"] += len(n["unassigned"]["reasons"])
    claims = data.facts["index"][s]["reasons"]
    require(index["reasons"].keys() == claims.keys(), "摘要遗漏专项理由")
    links = {h: [] for h in claims}
    for code, item in n["cards"].items():
        card = driver_basis.card(data.basis, s, code)
        require(card["identity"] == n["identity"] and
                card["state"] == ("standard" if item["standards"] else "lead_only"), "专项证据等级不符")
        for h in item["reasons"]:
            links[h].append(code)
    for h, item in claims.items():
        require(set(item["refs"]) <= n["passages"].keys() and index["reasons"][h] ==
                dict(role=item["role"], refs=sorted(item["refs"]), factors=sorted(links[h])), "理由或因素错连")
        counts["reasons"] += 1
        counts["core"] += item["role"] == "核心"
        counts["other_searchable"] += item["role"] != "核心" and bool(links[h])


def _check_reading(row, answer, left, right):
    refs = answer["right_refs"]
    basis = answer["basis"]
    require(row == dict(basis=basis, refs=sorted(refs)) and set(refs) <= right.keys(),
            "对手引用或归属改变")
    if basis == "reported":
        # Only paired manufacturer declarations. Never count them as established advantages.
        rates = answer["rates"]
        require(refs and rates and {item["right"][0] for item in rates} == set(refs)
                and all(item["status"] == "conditions_unverified" and item["unit"] and item["subject"]
                        and item["left"][0] in left and item["left"][0] in answer["left_refs"]
                        for item in rates), "厂家标称比较缺少双方依据或条件限制")
        return "reported"
    require(bool(refs) == (basis in {"standard", "benefit", "local"}), "对手原文或线索被错误提升")
    return "direct" if refs else "unknown" if basis == "unknown" else "lead"


def _peers(data, s, index, counts):
    tracking = data.peers["tracking"]
    expected = [x["sku"] for x in tracking["main"][s]]
    require(index["outgoing"] == expected == data.roles["products"][s]["main"]
            and set(expected) == data.basis["comparisons"][s].keys()
            and index["incoming"] == sorted(tracking["tracked_by"].get(s, []))
            and set(expected) == index["comparisons"].keys() == data.differences["products"][s]["peers"].keys()
            and len(expected) == len(set(expected)) and s not in expected, "竞品方向、排序或反查不符")
    counts["no_main"] += not expected
    counts["own"] += data.roster[s]["own"] is True
    counts["own_pairs"] += len(expected) if data.roster[s]["own"] is True else 0
    core = {h for h, r in data.facts["index"][s]["reasons"].items() if r["role"] == "核心"}
    for rank, t in enumerate(expected, 1):
        rows = index["comparisons"][t]
        pair = driver_basis.compare_pair(data.basis, s, t)
        require(pair["relation"] == data.facts["products"][s]["comparisons"][t]["relation"]
                and pair["relation"]["rank"] == rank and core == rows.keys() == pair["reasons"].keys(),
                "对手或核心比较范围不一致")
        counts["pairs"] += 1
        for h, r in rows.items():
            counts[_check_reading(r, pair["reasons"][h], data.basis["profiles"][s]["passages"],
                                  data.basis["profiles"][t]["passages"])] += 1


def verify(graph: Snapshot, data: Sources, keys: list[str]) -> dict:
    _scope(graph, data)
    products = graph["products"]
    require(products and sorted(products) == sorted(keys) and products.keys() <= data.basis["profiles"].keys(),
            "检查范围为空、重复或被改变")
    counts = Counter()
    markets = {data.markets["members"][s]["segment"] for s in products} - {None}
    if products.keys() == data.basis["profiles"].keys():
        require(data.facts["markets"].keys() == data.roles["markets"].keys() == data.purposes["segments"].keys(),
                "市场全集不一致")
        markets.update(data.facts["markets"])
    for code in markets:
        _market(data, code)
    for s, item in products.items():
        _product(data, s, item, counts)
        _peers(data, s, item, counts)
    checked = set()
    for tag, group in data.supply["groups"].items():
        if group["items"].keys() & products.keys():
            checked.add(tag)
            rows = graph["supply_reviews"][tag]
            require(rows == {k: v["decision"] for k, v in group["checks"].items()}
                    and set(rows.values()) <= {"candidate", "watch"}, "初筛越过独立复核")
            counts.update(rows.values())
    require(checked == graph["supply_reviews"].keys(), "新兴观察范围变化")
    return dict(counts, anchors=len(keys), markets=len(markets), groups=len(checked))
