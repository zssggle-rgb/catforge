"""只读检查 #152 第二至六批交付文件，默认工作树，--ref 固定到本地提交。"""

import argparse
import json
import os
import re
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from graphlib import TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = "docs/expert-qa/plan.json"
STUDIES = "tools/openclaw/manager-answer/studies.json"
BASE = {"PR-05", "CI-04", "CR-05", "CR-06", "CR-07", "BA-05"}
HOLD = {"CI-02", "CI-06", "BA-07", "EV-01", "EV-02", "EV-03", "EV-04"}
WAVES = {2: 8, 3: 6, 4: 7, 5: 5, 6: 6}
LABELS = {"complete": "文件齐备", "partial": "部分缺失", "waiting": "上游等待", "ready": "就绪"}
NOTICE = "仅检查交付文件，未核实评审、CI、合入或业务验收。就绪仅表示上游文件齐备。"


@dataclass(frozen=True)
class Study:
    issue: int
    title: str
    wave: int
    team: str
    requires: list[str]
    skill: str
    tool: str

    def files(self, code: str) -> list[str]:
        return [
            f"tools/openclaw/manager-answer/studies/{code}.mjs",
            f"tools/openclaw/manager-answer/{code}.test.mjs",
            f"tools/openclaw/skills/{self.skill}/studies/{code}.md",
            f"docs/expert-qa/delivery/{code}.md",
        ]


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 中存在重复键")
    return obj


def _validate(plan: list[dict], studies: dict[str, Study]) -> None:
    original = {q["id"]: q for q in plan}
    if len(plan) != 45 or len(original) != 45 or len({q["issue"] for q in plan}) != 45:
        raise ValueError("原目录须有 45 个不同的问题和 Issue")
    if {q["id"] for q in plan if q["batch"] == 0} != HOLD:
        raise ValueError("七道待数据题目不匹配")
    if not BASE <= original.keys() or studies.keys() != original.keys() - BASE - HOLD:
        raise ValueError("交付目录须为原目录扣除第一批六题和七道待数据题后的 32 题")
    if Counter(s.wave for s in studies.values()) != WAVES:
        raise ValueError("第二至六批题数与交付计划不符")
    graph = {}
    for code, q in original.items():
        requires = q["requires"]
        deps = set(requires)
        if not isinstance(requires, list) or len(deps) != len(requires) or not deps <= original.keys():
            raise ValueError(f"{code} 原依赖项重复或未知")
        if (code in BASE and deps - BASE) or (code in studies and deps & HOLD):
            raise ValueError(f"{code} 存在未开放的上游")
        graph[code] = deps
    tuple(TopologicalSorter(graph).static_order())
    for code, s in studies.items():
        if not re.fullmatch(r"[A-Z]{2}-\d{2}", code) or not re.fullmatch(r"catforge-[a-z0-9-]+", s.skill):
            raise ValueError(f"{code} 题号或 Skill 路径有误")
        if s.issue != original[code]["issue"] or not s.team.strip():
            raise ValueError(f"{code} Issue 或团队不匹配")
        expected = graph[code] & studies.keys()
        if not isinstance(s.requires, list) or len(s.requires) != len(expected) or set(s.requires) != expected:
            raise ValueError(f"{code} 本轮依赖应为 {sorted(expected)}")
        if any(studies[parent].wave > s.wave for parent in s.requires):
            raise ValueError(f"{code} 依赖更晚批次")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, text=True, encoding="utf-8",
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"},
        stdin=subprocess.DEVNULL, capture_output=True,
    ).stdout


def _available(paths: list[str], commit: str | None) -> set[str]:
    if not commit:
        return {p for p in paths if (f := ROOT / p).is_file() and f.resolve() == f and f.stat().st_size}
    # Query only the contracted paths, in one process. Exclude symlinks, directories and empty files.
    entries = _git("ls-tree", "-l", "-z", commit, "--", *paths)
    result = set()
    for entry in entries.split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            mode, kind, _, size = meta.split()
            if mode in {"100644", "100755"} and kind == "blob" and int(size) > 0:
                result.add(path)
    return result


def snapshot(ref: str | None = None) -> tuple[str, dict[str, Study], set[str]]:
    commit = None
    if ref is not None:
        if not ref.strip():
            raise ValueError("Git 引用不能为空")
        commit = _git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()

    def read(path):
        raw = _git("show", f"{commit}:{path}") if commit else (ROOT / path).read_text(encoding="utf-8")
        return json.loads(raw, object_pairs_hook=_unique)

    plan, catalog = read(PLAN), read(STUDIES)
    studies = {code: Study(**item) for code, item in catalog.items()}
    _validate(plan, studies)
    paths = [p for code, study in studies.items() for p in study.files(code)]
    return commit or "worktree", studies, _available(paths, commit)


def evaluate(studies: dict[str, Study], available: set[str]) -> dict[str, dict]:
    """Keep dependency gaps visible even if a downstream author supplied all four files."""
    results = {}
    for code in TopologicalSorter({k: s.requires for k, s in studies.items()}).static_order():
        study = studies[code]
        paths = study.files(code)
        missing = [p for p in paths if p not in available]
        blocked = [p for p in study.requires if results[p]["missing"] or results[p]["blocked_by"]]
        if not missing:
            state = "complete"
        elif len(missing) != len(paths):
            state = "partial"
        else:
            state = "waiting" if blocked else "ready"
        results[code] = {**asdict(study), "state": state, "missing": missing, "blocked_by": blocked}
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", help="本地已有 Git 引用或提交，不执行 fetch")
    parser.add_argument("--team")
    parser.add_argument("--wave", type=int, choices=WAVES)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--check", help="只查指定题，题目或上游文件不齐时返回 1")
    args = parser.parse_args(argv)
    try:
        source, studies, paths = snapshot(args.ref)
        results = evaluate(studies, paths)
    except (KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(f"无法读取或校验交付计划，{exc}")
    selected = {
        code: results[code] for code, s in studies.items()
        if (args.team is None or s.team == args.team) and (args.wave is None or s.wave == args.wave)
        and (args.check is None or code == args.check)
    }
    if not selected:
        parser.error("没有匹配的问题")
    counts = Counter(row["state"] for row in selected.values())
    if args.json:
        print(json.dumps(dict(source=source, notice=NOTICE, counts=counts, studies=selected), ensure_ascii=False))
    else:
        print(source, NOTICE)
        print("  ".join(f"{label} {counts[state]}" for state, label in LABELS.items()))
        for code, row in selected.items():
            blocked = " 上游待齐 " + ",".join(row["blocked_by"]) if row["blocked_by"] else ""
            print(f"第{row['wave']}批", row["team"], code, f"#{row['issue']}",
                  LABELS[row["state"]], row["title"] + blocked)
            if row["state"] == "partial" or args.check:
                for path in row["missing"]:
                    print("  缺", path)
    if args.check and (selected[args.check]["missing"] or selected[args.check]["blocked_by"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
