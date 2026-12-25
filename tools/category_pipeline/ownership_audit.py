"""Read-only, non-publishable evidence ownership acceptance on a frozen snapshot."""
import argparse
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

from choice_audit import replay
from claim_induction import packed
from claim_order import usage
from comparison_order import bounded
from intake import read, require
from ownership_cases import Case, inventory
from ownership_review import Vote, examine, pages
from run import digest, fingerprint, write_state


class Finding(TypedDict):
    use: str
    result: str
    confidence: str
    votes: list[Vote | None]
    unanchored: dict[str, list[str]]


_VALUE = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)(?:\s*([A-Za-z]+|[%％℃°]))?")


def _amounts(text):
    """Compare literal measurements, never derive a sum or infer a unit."""
    for match in _VALUE.finditer(text):
        value, unit = match.groups(default="")
        if unit or "." in value:
            yield (Decimal(value), unit.lower().replace("％", "%")), match[0].strip()


def missing_amounts(case: Case) -> dict[str, list[str]]:
    """A value missing in the cited column is a review lead, not proof of a false claim."""
    packet = case["packet"]
    anchors = {amount for text in packet["原栏"].values() for amount, _ in _amounts(text)}
    claims = dict(packet.get("利益", {}))
    claims.update({k: row[0] for k, row in packet.get("购买理由", {}).items()})
    missing = {}
    for key, text in claims.items():
        absent = {literal for amount, literal in _amounts(text) if amount not in anchors}
        if absent:
            missing[key] = sorted(absent)
    return missing


def decision(case: Case, v: Vote | None) -> str:
    """A claim may describe a valid package without certifying a standalone capability."""
    if not v:
        return "unknown"
    if v["extent"] == "冲":
        return "verify"
    external = v["owner"] == "组" or v["condition"] in ("购", "配")
    if "level" in case and external:
        return "restrict"
    if v["action"] == "收" or v["extent"] == "偏":
        return "restrict"
    if v["action"] == "查" or "疑" in (v["owner"], v["extent"], v["condition"]):
        return "verify"
    if v["extent"] == "限" or external or v["owner"] in ("件", "混"):
        return "bounded"
    return "retain"


def adjudicate(case: Case, votes: list[Vote | None]) -> Finding:
    """Separate a disputed inference from missing review and an already bounded claim."""
    use = {"lead": "active", "option": "active", "review": "held", None: "point"}[case.get("level")]
    decisions = {decision(case, v) for v in votes}
    if not decisions or "unknown" in decisions:
        action, confidence = "unknown", "incomplete"
    elif len(decisions) == 1:
        action = next(iter(decisions))
        confidence = "consistent" if len(votes) == 2 else "single"
    elif decisions <= {"restrict", "verify"}:
        action, confidence = "verify", "risk_only"
    elif decisions <= {"retain", "bounded"}:
        action, confidence = "bounded", "scope_only"
    else:
        action, confidence = "verify", "disputed"
    gaps = missing_amounts(case)
    if gaps and action in ("retain", "bounded"):
        action, confidence = "verify", "unanchored"
    return Finding(use=use, result=action, confidence=confidence, votes=votes, unanchored=gaps)


def report(data, model, ask, workers):
    cases = data["cases"]
    (first, counter), repairs = examine(cases, ask, workers)
    findings = {}
    for k, case in cases.items():
        votes = [first[k], counter[k]] if k in counter else [first[k]]
        findings[k] = adjudicate(case, votes)
    counts = Counter(r["result"] for r in findings.values())
    coverage = data["coverage"]
    require(sum(r["selected"] for r in coverage.values()) == sum(counts.values()), "核查遗漏")
    summary = dict(products=len(coverage), selected_products=sum(bool(v["selected"]) for v in coverage.values()),
                   slots=sum(v["slots"] for v in coverage.values()), links=sum(v["links"] for v in coverage.values()),
                   cases=len(cases), counter=len(counter), indexed=list(map(len, repairs)), outcomes=dict(counts))
    return dict(data, schema="ownership-audit-v1", model=model, findings=findings, repairs=repairs,
                summary=summary, publishable=False, review_status="candidate")


def replay_review(folder, model):
    """Reproduce a failed page only with a complete provider attempt record for that prompt."""
    cached = replay(folder, model)
    failures = Counter()
    for path in folder.glob("attempt-*.json"):
        row = read(path)
        if row.get("error") in ("JSONDecodeError", "TimeoutError"):
            failures[row["stage"], row["prompt"]] += 1

    def fetch(stage, prompt, data):
        try:
            return cached(stage, prompt, data)
        except FileNotFoundError:
            key = fingerprint([model, stage, prompt + "\n" + packed(data)])
            if failures[stage, key] < 2:
                raise
            return {}  # Identical missing rows go to the same bounded retry, never a pass.

    return fetch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", nargs=2, required=True, metavar=("FOLDER", "SNAPSHOT_SHA"))
    parser.add_argument("--rebuilt", nargs=2, metavar=("MANIFEST", "SHA"))
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", type=Path, help="Exact local response cache. No model calls.")
    mode.add_argument("--calls", type=Path, help="Isolated model response directory, resumable")
    args = parser.parse_args()
    require(not args.out.exists() and not args.out.is_symlink(), "不可覆盖已有报告")
    data = inventory(Path(args.source[0]), args.source[1], args.rebuilt)
    folder = args.calls or args.replay
    require(not folder.is_symlink(), "禁止重定向缓存")
    if args.replay:
        ask = replay_review(folder, args.model)
    else:
        # Two views, one possible repair per row, bounded provider attempts.
        limit = 8 * sum(1 for _ in pages(data["cases"], 0))
        ask = bounded(args.model, folder, limit)
    result = report(data, args.model, ask, args.workers)
    result["code"] = {k: digest(Path(__file__).with_name(k + ".py")) for k in
                      ("ownership_audit", "ownership_cases", "ownership_review")}
    result["batch"] = fingerprint(result)
    result["offline"] = bool(args.replay)
    if args.calls:
        result["cache_usage"] = usage(folder)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_state(args.out, result)
    print(result["batch"], result["summary"], flush=True)


if __name__ == "__main__":
    main()
