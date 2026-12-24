"""Optional, digest-pinned blind reviews of candidate manufacturer comparisons."""
from typing import Literal

from .catalog import Digest, Record, Text, canonical_hash, require


class Check(Record):
    category_code: Text
    project_id: Text
    version: Text
    manifest: Digest
    confidence: Literal["manufacturer_claims"]
    review_status: Literal["candidate"]
    model: Text
    votes: dict[Digest, tuple[Literal["同", "部", "异", "疑"], Literal["同", "部", "异", "疑"]]]


def candidates(cards, differences):
    """The digest binds both endpoints, their evidence and the exact question."""
    for (a, b), items in sorted(differences.items()):
        for code, item in sorted(items.items()):
            if "reference" not in item:
                continue
            ref = item["reference"]
            question = cards[a]["reasons"][code]["text"]
            key = canonical_hash([a, b, code, question,
                                  *[{k: v for k, v in ref[side].items() if k != "title"}
                                    for side in ("left", "right")]])
            yield key, question, ref


def apply_review(manifest, digest, cards, differences, raw):
    review = Check.model_validate(raw)
    require((review.category_code, review.project_id, review.version, review.manifest) ==
            (manifest.category_code, manifest.project_id, manifest.edition, digest), "比较复验版本不匹配")
    targets = {k: ref for k, _, ref in candidates(cards, differences)}
    require(review.votes.keys() <= targets.keys(), "比较复验含跨范围或过期资料")
    for key, votes in review.votes.items():
        ref = targets[key]
        ref["review"] = dict(key=key, votes=list(votes), model=review.model)
        if votes == ("同", "同"):
            ref["status"] = "同一主要利益"
        elif set(votes) <= {"同", "部"}:
            ref["status"] = "部分利益相通"
        else:
            ref["status"] = "暂不作同题比较"
