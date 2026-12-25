"""Only bind reviewed, directional evidence within the authorised snapshot."""
from typing import Literal

from .catalog import Record, Text, canonical_hash, require
from .category_grounding import _terms, coverage


class Outcome(Record):
    axis: Text | None
    reasons: tuple[Text, ...]
    questions: tuple[Text, ...]
    left: tuple[Text, ...]
    right: tuple[Text, ...]
    match: Literal["D", "P", "S", "U"]


def bind_outcomes(root, cards, evidence):
    mark = root["assets"].get("outcomes")
    if not mark and "outcomes" not in root:
        return {}
    raw = root["outcomes"]
    require(mark and canonical_hash(raw) == mark["files"]["projection"]
            and canonical_hash([root["scope"], root["assets"]]) == root["edition"], "购买理由比较版次不匹配")
    claims = {s: {r.evidence_id: r for r in rows if r.kind == "claim"} for s, rows in evidence.items()}
    results = {}
    for s, peers in raw.items():
        if s not in cards:
            continue
        for t, rows in peers.items():
            if t not in cards:
                continue
            require(t != s and t in cards[s]["tracking"] and rows, "比较方向不属于当前主榜")
            seen, items = set(), []
            for raw_row in rows:
                r = Outcome.model_validate(raw_row)
                identity = (r.axis, r.reasons)
                require(identity not in seen and r.questions and len(r.reasons) == (0 if r.axis else 2),
                        "购买理由比较重复或缺失")
                seen.add(identity)
                for i, (sku, refs) in enumerate(((s, r.left), (t, r.right))):
                    require(refs and len(set(refs)) == len(refs), "缺少或重复原文")
                    for ref in refs:
                        row = claims[sku].get(ref)
                        require(row and any((r.axis in link.axes if r.axis else r.reasons[i] in link.reasons)
                                            for link in row.links), "引用不属于本款或当前理由")
                items.append(r)
            results[s, t] = tuple(items)
    return results


def _rows(pack, a, b):
    """Keep attributed source quotes. D and P never endorse a combined benefit sentence."""
    uses = getattr(pack, "outcomes", {}).get((a, b), ())
    if not uses:
        return
    texts = [{r.evidence_id: r.value for r in pack.decision_sources[sku]} for sku in (a, b)]
    seen = set()
    for row in sorted(uses, key=lambda r: "DPUS".index(r.match)):
        if row.axis or row.match == "S" or (row.left, row.right) in seen:
            continue
        seen.add((row.left, row.right))
        level = {"D": "双方有相关依据", "P": "仅部分重合", "U": "双方材料待核，暂不认定共同利益"}[row.match]
        excerpts = ["、".join(lookup[k] for k in ids) for lookup, ids in zip(texts, (row.left, row.right))]
        yield row, level, excerpts


def _render(row, level, excerpts):
    return (" / ".join(row.questions), level + "。我品资料写明「" + excerpts[0] +
            "」。对方资料写明「" + excerpts[1] + "」。仅比较原文交集，作用范围和效果各自核实。")


def contrasts(pack, a, b):
    for row, level, excerpts in _rows(pack, a, b):
        yield row.reasons[0], _render(row, level, excerpts)


def shared_material(pack, a, b):
    pairs = coverage(pack.routes, a, b, pack.drivers)
    checks = getattr(pack, "outcomes", {}).get((a, b))
    if not checks:
        return pairs
    accepted = {r.axis: r for r in checks if r.axis and r.match == "D"}
    # A favourable verdict about one example cannot transfer to a different pair.
    return {k: pair for k, pair in pairs.items() if k in accepted and
            all((r["evidence_id"] + "/" + r["ref"],) == ids
                for r, ids in zip(pair, (accepted[k].left, accepted[k].right)))}


def requested(pack, a, b, prompt):
    query = _terms(prompt)
    ranked = []
    for row, level, excerpts in _rows(pack, a, b):
        words = _terms(" ".join(row.questions)) | (_terms(excerpts[0]) & _terms(excerpts[1]))
        ranked.append((len(words & query), *_render(row, level, excerpts)))
    top = max(ranked, key=lambda r: r[0], default=None)
    return top[1:] if top and top[0] else None
