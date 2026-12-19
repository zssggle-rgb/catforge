"""Read the #152 graph and accepted QA records from one pinned integration commit."""

import argparse
import json
import subprocess
from dataclasses import dataclass
from graphlib import TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REF = "refs/remotes/origin/codex/expert-152"
BASE = {
    "PR-05": "1246a3c9073525c62c46f0d1ffdcaa46733b9598",
    "CI-04": "113b82d1d7aeabb870a204957914476447fba2cb",
    "MR-03": "442ed3838175f3832a54ea281b0fe276361d3044",
}


@dataclass(frozen=True)
class Question:
    id: str
    issue: int
    batch: int
    lane: str
    requires: list[str]
    name: str


def evaluate(plan: list[Question], records: set[str]):
    ids = {q.id for q in plan}
    if len(ids) != len(plan) or len({q.issue for q in plan}) != len(plan):
        raise ValueError("问题或 Issue 重复")
    deps = {q.id: set(q.requires) for q in plan}
    if any(d - ids for d in deps.values()):
        raise ValueError("未知依赖")
    active = {q.id for q in plan if q.batch}
    passed = set()
    for code in TopologicalSorter(deps).static_order():
        if code in active and code in records and deps[code] <= passed:
            passed.add(code)
    return {q.id: ("hold" if q.id not in active else "accepted" if q.id in passed else
                   "ready" if deps[q.id] <= passed else "waiting") for q in plan}


def git(*args):
    return subprocess.check_output(["git", *args], text=True, cwd=ROOT).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane")
    parser.add_argument("--check", help="指定待开工的问题，依赖不全、已完成或分支缺上游时非零退出")
    args = parser.parse_args()
    commit = git("rev-parse", "--verify", REF + "^{commit}")
    plan = [Question(**d) for d in json.loads(git("show", commit + ":docs/expert-qa/plan.json"))]
    paths = set(git("ls-tree", "-r", "--name-only", commit, "docs/expert-qa").splitlines())
    records = {q.id for q in plan if f"docs/expert-qa/{q.id}.md" in paths}
    for code, sha in BASE.items():
        git("merge-base", "--is-ancestor", sha, commit)
        records.add(code)
    states = evaluate(plan, records)
    print("integration", commit, {s: list(states.values()).count(s) for s in sorted(set(states.values()))})
    for q in plan:
        if (args.lane and q.lane != args.lane) or (args.check and q.id != args.check):
            continue
        missing = [v for v in q.requires if states[v] != "accepted"]
        print(q.id, f"#{q.issue}", q.lane, states[q.id], q.name, " ".join(missing))
    if args.check:
        if states.get(args.check) != "ready" or not any(
            q.id == args.check and (not args.lane or q.lane == args.lane) for q in plan
        ):
            raise SystemExit(1)
        git("merge-base", "--is-ancestor", commit, "HEAD")


if __name__ == "__main__":
    main()
