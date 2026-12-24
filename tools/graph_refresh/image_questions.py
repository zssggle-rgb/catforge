"""Explicit search terms only. A hit means that text is visible, never that a feature exists."""
from __future__ import annotations

import re
import unicodedata
from typing import TypedDict

from tools.metric_graph.sources import require

from .material_changes import clean


class Question(TypedDict):
    field: str
    question: str
    previous: str
    current: str
    terms: list[str]
    headings: list[str]
    trigger: str
    slots: list[int]


def norm(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def contains(text, term):
    """Match literal phrases. Never match a digit inside a different number."""
    token = norm(term)
    left = r"(?<![\d.])" if token[0].isdigit() else ""
    right = r"(?!\d|\.\d)" if token[-1].isdigit() else (r"(?!半)" if token[0].isdigit() else "")
    return re.search(left + re.escape(token) + right, norm(text)) is not None


def _terms(items):
    require(isinstance(items, list) and all(isinstance(v, str) and norm(v) for v in items),
            "Expected literal image search terms")
    return items


def questions(case, impact, rules, controls):
    if impact["action"] not in ("local_evidence", "market_move"):
        return []
    claims = [(r["slot"], str(r.get(k) or "")) for r in case.after["claims"]
              for k in ("title", "description")]
    selected = []
    for field, rule in sorted(rules.items()):
        old = clean(case.before["attributes"].get(field))
        new = clean(case.after["attributes"].get(field))
        if not new:
            continue
        if "phrases" in rule:
            phrases = rule["phrases"]
            if new not in phrases:
                continue
            other = [t for v, terms in phrases.items() if v != new for t in _terms(terms)]
            current = _terms(phrases[new])
        else:
            require(rule.get("literal_values") is True, "Specify search phrases or literal values")
            other, current = ([old] if old and old != new else []), [new]
        if not other and not current:
            continue
        headings = _terms(rule.get("headings", []))

        def mentions(terms):
            return {(slot, t) for slot, text in claims for t in terms if contains(text, t)
                    and (not headings or any(contains(text, h) for h in headings))}

        # Only a specific contradiction with the incoming value merits a lookup.
        # A move, a missing mention, or text agreeing with the correction is not a trigger.
        same = {slot for slot, _ in mentions(current)}
        conflict = {(s, t) for s, t in mentions(other) if s not in same}
        if not conflict and field not in controls:
            continue
        selected.append(Question(field=field, question=rule["question"], previous=old, current=new,
                                 terms=sorted({t for _, t in conflict} or set(other + current)), headings=headings,
                                 trigger="claim_conflict" if conflict else "audit_only",
                                 slots=sorted({s for s, _ in conflict})))
    return selected


def matches(question, regions):
    for i, row in enumerate(regions):
        terms = [t for t in question["terms"] if contains(row["text"], t)]
        if not terms:
            continue
        labels, label = question["headings"], None
        if labels:
            x, top, _, bottom = row["box"]
            middle = (top + bottom) / 2
            left = [r for r in regions if r["box"][2] <= x and r["box"][1] < middle < r["box"][3]]
            candidates = [row] + ([max(left, key=lambda h: h["box"][2])] if left else [])
            label = next((r for r in candidates if any(contains(r["text"], h) for h in labels)), None)
            if label is None:
                continue
        for term in terms:
            yield i, term, label
