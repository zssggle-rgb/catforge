"""Directional, evidence-bound shopping alternatives. Never writes a published graph."""
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
from typing import NotRequired, TypedDict

from acceptance import read, require, same_ids
from acceptance_business import MASKED_ROUTES, PurchaseDecision
from run import digest, fingerprint


class Relation(TypedDict):
    project_id: str
    category_code: str
    version: str
    snapshot: str
    period: str
    anchor: str
    peer: str
    types: list[str]
    decision: PurchaseDecision
    reason: str
    channel: str | None
    quote: dict | None
    limits: list[str]
    route: str
    sources: dict
    confidence: str
    review_status: str
    task_proof: NotRequired[dict[str, str]]


def decision_input(edge):
    """Use one coherent channel, preferring an in-budget quote, then the smallest relative gap."""
    def priority(channel):
        quote = edge["prices"][channel]
        return not quote["in_budget"], abs(Decimal(quote["difference"])) / Decimal(quote["anchor"]), channel
    channel = min(edge["prices"], key=priority, default=None)
    return dict(route=edge["route"], limits=edge["limits"], channel=channel,
                quote=edge["prices"].get(channel), needs=edge["needs"], shared_tasks=edge["shared_tasks"])


def _relation(summary, edge, verdict, *, supplemental=False) -> Relation:
    left, right = edge["anchor"], edge["peer"]
    require(left["sku"] != right["sku"] and left["brand"] != right["brand"]
            and set(verdict["refs"]) == {"本/" + right["sku"], "候/" + right["sku"]},
            "选购关系缺少双端引用或对象冲突")
    evidence = decision_input(edge)
    quote = evidence["quote"]
    role = verdict["decision"]["kind"]
    # Price direction is mechanical, while willingness to switch needs independent evidence.
    limited = (edge["route"] in MASKED_ROUTES
               or any("推荐面积待核" in note for note in edge["limits"]))
    if role == "直接":
        if supplemental or limited or not quote or not quote["in_budget"]:
            role = "场景"
        elif not left["spec"] or left["spec"] != right["spec"] or left["market"] != right["market"]:
            role = "方案"
    types = [role + "竞品"]
    if quote and not quote["in_budget"]:
        types.append("升级竞品" if Decimal(quote["difference"]) > 0 else "降级竞品")
    meta = {k: summary[k] for k in ("project_id", "category_code", "version", "snapshot", "period")}
    relation = Relation(**meta, anchor=left["sku"], peer=right["sku"], types=types,
                    decision=dict(verdict["decision"], kind=role), reason=verdict["reason"],
                    channel=evidence["channel"], quote=quote, limits=edge["limits"], route=edge["route"],
                    sources={"anchor": left, "peer": right},
                    confidence="限定用途" if limited or not quote else "有条件推断",
                    review_status="独立模型复核通过，待业务确认")
    if supplemental:
        proof = verdict.get("proof", {})
        for side in ("anchor", "peer"):
            source = edge[side]
            require(proof.get(side) and proof[side] in {v["evidence_id"] for v in
                    [source["positioning"], *source["priorities"]]}, "任务补查缺少双端厂家原句")
        relation["task_proof"] = proof
    return relation


def _merge_supplement(sku, peers, checks, record):
    offers = record["offers"]
    added = {e["peer"]["sku"]: e for e in offers}
    require(len(added) == len(offers) and added.keys() == record["checks"].keys()
            and added.keys() <= checks.keys() and record["previous"].keys() <= added.keys(),
            "补查候选与复核不符")
    active = set()
    for peer, edge in added.items():
        previous = record["previous"].get(peer)
        verdict = record["checks"][peer]
        require(edge["anchor"]["sku"] == sku and (not previous or
                (peer in peers and previous["status"] != "pass")), "补查主体不符或覆盖已通过对手")
        if previous and verdict["status"] != "pass":
            require(checks[peer] == previous, "未通过补查不能替换原判")
        else:
            require(checks[peer] == verdict, "补查判定不符")
            peers[peer] = edge
            active.add(peer)
    return active


def build_relations(root, report, rows, *, peer_scope=None):
    """Join only the final, signed candidate/review pair. Include subjects with no accepted edge."""
    path = root / "pool-relations.jsonl"
    subjects = {(r["category"], r["sku"]): r for r in rows}
    targets = subjects if peer_scope is None else peer_scope
    seen = set()
    totals = Counter()
    with path.open("x", encoding="utf-8") as stream:
        for code, category in report["categories"].items():
            for result in category["brands"].values():
                folder = Path(result["ranking"])
                summary = read(folder / "运行摘要.json")
                choices = read(folder / "选购方案候选.json")
                stamp = summary["choice_candidates_sha256"]
                require(fingerprint(choices) == stamp and summary["category_code"] == code
                        and summary["snapshot"] == result["snapshot"], "选购候选版本不符")
                same_ids(result["counts"], choices, "选购关系主体")
                decisions = {}
                supplements = {}
                if result["choice_review_sha256"]:
                    review = folder / "选购方案复核.json"
                    require(digest(review) == result["choice_review_sha256"], "选购复核摘要不符")
                    receipt = read(review)
                    require(receipt["candidates_sha256"] == stamp and all(
                        receipt[k] == summary[k] for k in ("category_code", "project_id", "snapshot", "period", "version")
                    ), "选购复核与候选批次不符")
                    decisions = receipt["decisions"]
                    supplements = receipt.get("supplement", {})
                    require(supplements.keys() <= decisions.keys(), "补查主体越界")
                require(decisions.keys() <= choices.keys(), "选购复核主体越界")
                for sku, offered in choices.items():
                    key = (code, sku)
                    require(key in subjects and key not in seen, "选购关系主体越界或重复")
                    seen.add(key)
                    row = subjects[key]
                    peers = {edge["peer"]["sku"]: edge for edge in offered}
                    checks = decisions.get(sku, {})
                    require(len(peers) == len(offered), "重复候选")
                    active = _merge_supplement(sku, peers, checks, supplements[sku]) if sku in supplements else set()
                    require(checks.keys() <= peers.keys()
                            and len(checks) == row["choice_count"], "选购关系对手或复核数不符")
                    counts = Counter()
                    for peer, verdict in checks.items():
                        require((code, peer) in targets and peers[peer]["anchor"]["sku"] == sku,
                                "选购关系超出品类机型池")
                        if verdict["status"] != "pass":
                            continue
                        relation = _relation(summary, peers[peer], verdict, supplemental=peer in active)
                        counts.update(relation["types"])
                        stream.write(json.dumps(relation, ensure_ascii=False, separators=(",", ":")) + "\n")
                    for name, kind in (("direct", "直接"), ("scenario", "场景"), ("solution", "方案"),
                                       ("upgrade", "升级"), ("downgrade", "降级")):
                        row["decision_" + name] = counts[kind + "竞品"]
                    require(row["choice_pass"] == sum(counts[t] for t in ("直接竞品", "场景竞品", "方案竞品")),
                            "选购关系与去重计数不符")
                    totals.update(counts)
    same_ids(subjects, seen, "选购全池覆盖")
    report["purchase_graph"] = dict(sha256=digest(path), subjects=len(seen), types=dict(totals),
                                    edges=sum(r["choice_pass"] for r in rows),
                                    task_checks=sum(r.get("task_checks", 0) for r in rows),
                                    task_passes=sum(r.get("task_pass", 0) for r in rows),
                                    coverage_met=bool(rows) and all(r["choice_pass"] >= 3 for r in rows),
                                    additional_subjects=sum(bool(r.get("choice_extra")) for r in rows),
                                    additional_checks=sum(r.get("choice_extra", 0) for r in rows),
                                    additional_passes=sum(r.get("extra_pass", 0) for r in rows),
                                    reviewed=sum(r["choice_count"] for r in rows),
                                    without_candidates=sum(not r["choice_count"] for r in rows),
                                    zero=sum(not r["choice_pass"] for r in rows),
                                    below_three=sum(r["choice_pass"] < 3 for r in rows),
                                    review_status="独立模型复核，未发布")
