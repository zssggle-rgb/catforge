"""Read-only paths from a purchase question to each supplier's own material.

Shared axes allow a side-by-side reading. Only the sealed dual review can
establish a common outcome. Prompt terms choose what to display, never an edge.
"""
from collections import defaultdict
from itertools import product
import re
from typing import TypedDict
from unicodedata import normalize

from .evidence_scope import permitted


class Route(TypedDict):
    sku: str
    standard: str
    axes: list[str]
    point: str
    label: str
    concern: str
    reasons: list[str]
    ref: str
    evidence_id: str
    text: str
    title: str


def build_routes(sku, profile, drivers) -> list[Route]:
    """Require a direct edge and a local, verbatim anchor shared with the point."""
    routes = []
    for key, info in sorted(profile.get("demand", {}).items()):
        standard = profile["standards"].get(key)
        if not standard or not key.startswith(sku + "/"):
            continue
        for code, edge in sorted(info.get("response", {}).get("edges", {}).items()):
            if edge["role"] != "直接回应" or code not in profile["points"]:
                continue
            if key.removeprefix(sku + "/") + "/" + code in profile.get("held_links", {}):
                continue
            point = profile["points"][code]
            anchors = set(edge.get("anchors", ()))
            seen = set()
            for ref in point["basis"]:
                passage = profile["passages"].get(ref)
                if not passage or ref not in anchors:
                    continue
                slot = passage["slot"]
                source = profile["sources"].get(slot)
                if (not source or (slot in seen and "evidence_scope" not in profile) or source["kind"] != "selling_point"
                        or not ref.startswith(slot + ".") or not passage.get("evidence_id")
                        or passage["evidence_id"] != source["evidence_id"]):
                    continue
                title, body = source.get("title") or "", source.get("description") or ""
                phrase = passage.get("text", "").strip()
                if not phrase or (phrase not in title and phrase not in body):
                    continue
                linked = [h for h, reason in sorted(profile["reasons"].items())
                          if key in reason["standards"] and ref in reason["refs"]]
                linked = permitted(profile, key, code, ref, linked)
                if "evidence_scope" in profile and not linked:
                    continue
                # The full, bounded source keeps measurement objects and qualifiers together.
                excerpt = body if body and len(body) <= 240 and any(
                    profile["passages"][k]["text"] in body for k in point["basis"]
                    if k in anchors and k in profile["passages"]
                    and profile["passages"][k]["slot"] == slot
                    and profile["passages"][k]["evidence_id"] == source["evidence_id"]) else phrase
                if "evidence_scope" in profile and phrase not in excerpt:
                    excerpt = phrase
                routes.append(Route(sku=sku, standard=key, point=code, label=point["name"],
                                    axes=sorted(set(standard["codes"]) & drivers.keys()),
                                    concern=info["need"].get("concern") or standard["question"],
                                    reasons=linked, ref=ref, text=excerpt, title=title or point["name"],
                                    evidence_id=source["evidence_id"]))
                seen.add(slot)
    return routes


def _terms(text):
    # For ordering only. Include non-CJK identifiers without requiring a category dictionary.
    text = normalize("NFKC", text).casefold()
    text = re.sub(r"[的与和及]", " ", text)
    return set(re.findall(r"(?=([\u3400-\u9fff]{2}))", text)) | set(re.findall("[a-z0-9]{3,}", text))


def _tokens(route):
    return _terms(route["label"] + " " + route["concern"])


def _best(pairs, query):
    def rank(pair):
        a, b = pair
        x, y = _tokens(a), _tokens(b)
        return (len(query & x) + len(query & y),
                sum(len(query & _terms(r["text"])) for r in pair), len(query & x & y),
                sum(len(query & _terms(r["label"])) for r in pair), len(x & y),
                bool(a["reasons"]) + bool(b["reasons"]), len(a["text"]) + len(b["text"]))
    return max(pairs, key=rank, default=None)


def linked(left, right, reason, factors):
    """A candidate for one specific purchase reason, never a replacement review."""
    eligible = [a for a in left if reason in a["reasons"]]
    return _best(((a, b) for a, b in product(eligible, right)
                  if set(factors).intersection(a["axes"], b["axes"])), set())


def focus_pair(left, right, prompt, topics):
    """Look up each side independently. Do not borrow a response from a neighbouring axis."""
    terms = _terms(prompt)
    def matches(side):
        direct = [r for r in side if terms & _tokens(r)]
        if direct:
            return direct
        return [r for r in side if any(re.search(t, r["label"] + " " + r["concern"]) for t in topics)]
    a, b = matches(left), matches(right)
    if not a or not b:
        return None
    return _best(product(a, b), terms)


def topic_gaps(pair, prompt, topics):
    """Report only what is absent from these excerpts, never a missing feature."""
    gaps = []
    for pattern in topics:
        keyword = re.search(pattern, normalize("NFKC", prompt))
        if not keyword:
            continue
        absent = [side for side, route in zip(("我品", "对方"), pair)
                  if not re.search(pattern, route["text"])]
        if absent:
            gaps.append(("双方" if len(absent) == 2 else absent[0]) +
                        f"这段引文未直接说明「{keyword.group()}」")
    return "。".join(gaps)


def coverage(routes, a, b, drivers):
    """One strongest direct path per shared axis, including non-headline product benefits."""
    def group(sku):
        axes = defaultdict(list)
        for r in routes.get(sku, ()):
            for k in r["axes"]:
                axes[k].append(r)
        return axes
    left, right = group(a), group(b)
    return {k: _best(product(left[k], right[k]), _terms(drivers[k]))
            for k in sorted(left.keys() & right.keys())}
