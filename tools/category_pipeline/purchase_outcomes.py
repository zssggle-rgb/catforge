"""Build a citation-only comparison supplement. Decisions never become product attributes."""
from collections import defaultdict
from typing import Literal, TypedDict

from intake import require


class Outcome(TypedDict):
    axis: str | None
    reasons: list[str]
    questions: list[str]
    left: list[str]
    right: list[str]
    match: Literal["D", "P", "S", "U"]


def link(observed, reviews):
    # Both sides retain their own anchors. No LLM notes, numerical claims, priorities
    # or claims of equality are copied into the comparison record.
    result = defaultdict(dict)
    votes = {tuple(r["key"]): r for r in reviews}
    require(len(votes) == len(reviews), "重复购买理由判读")
    for kind in ("gaps", "shared"):
        for case in observed[kind]:
            key = tuple(case["key"])
            row = votes.pop(key, None)
            require(row and row["kind"] == kind, "比较依据与判读不符")
            s, code, t, *other = key
            require(s != t and len(other) == int(kind == "gaps"), "方向无效")
            left, right = [[q["source"] + "/" + q["ref"] for q in side] for side in case["quotes"]]
            require(left and right and case["questions"], "缺少依据")
            result[s].setdefault(t, []).append(Outcome(
                axis=None if other else code, reasons=[code, *other] if other else [],
                questions=case["questions"], left=left, right=right, match=row["label"]))
    require(not votes, "额外方向")
    return dict(result)
