"""Offline acceptance of replay_action_checks.mjs output on pinned data."""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from check_operating_decisions import ACTION_METHODS, Auditor, require
from check_value_comparison import check_pair, check_review_evidence

ACTIONS = {"terms", "observe", "supply", "sample", "rival", "message", "price"}


def load_checked(path, digest):
    payload = path.read_bytes()
    require(sha256(payload).hexdigest() == digest, "封存资料摘要不符")
    return json.loads(payload)


def check_controls(auditor, prompt, key, row):
    """Keep citations valid and change only the interpretation or cohort calculation."""
    controls = [("对照品不支持该功能，因此本款的同题宣传足以支撑价差。", "产品排他性"),
                ("应先确认该渠道双款合计量份额上升是否经得起逐一去周核查。", "已知的历史反查")]
    if (row["decision"].get("follow") or {}).get("without"):
        controls.append((None, "引用数字"))
    for text, expected in controls:
        shadow = deepcopy(row)
        final = shadow["decision"]["final"]
        if text:
            shadow["report"] = shadow["report"].replace(final["reason"], text)
            final["reason"] = text
        else:
            shadow["decision"]["follow"]["without"][0] += 1
        try:
            auditor.check(prompt, {key: shadow})
        except ValueError as exc:
            require(expected in str(exc), "业务负例被无关条件拦截")
        else:
            raise ValueError("未拦截错误解释或剔除分母错算")
    return len(controls)


def verify_replay(auditor, cases, expected, *, mock):
    """Keep synthetic proposals separate from actual, per-subject answers."""
    seen, tested = set(), set()
    checked = Counter()
    attention = {}
    for row in cases:
        decision = row["decision"]
        sku = decision["scope"]["sku"]
        key = row["id"]
        pick = decision["final"]["pick"]
        require(sku in expected and (sku, pick) not in tested, "未授权对象或重复案例")
        require(decision["method"] in ACTION_METHODS and row["synthetic"] == mock, "实际回答与合成样本混用")
        require(mock or sku not in seen, "同一产品重复作答")
        prompt = {key: dict(question="BA-06", prompt=row["prompt"])}
        auditor.check(prompt, {key: row})
        if isinstance(expected, dict) and expected[sku].get("axes") is not None:
            check_pair(expected[sku], decision, row["report"])
            if decision["method"] == "action-review-v4":
                check_review_evidence(expected[sku], decision, row["report"])
                checked["business_rejected"] += check_controls(auditor, prompt, key, row)
        pairs = auditor.check_stress(sku, decision["scope"]["goal"], row["stress"], limits=decision["limits"])
        if not mock and decision["method"] == "action-review-v4":
            flags = auditor.review_pressure(decision, row["stress"])
            if flags:
                attention[key] = flags
        if sku not in seen:
            checked["pairs"] += pairs
        seen.add(sku)
        tested.add((sku, pick))
        # Mutate a private copy of the answer. The signed source stays untouched.
        shadow = deepcopy(row)
        final = shadow["decision"]["final"]
        require(final["action"] in ACTIONS, "未知动作")
        for action in ACTIONS - {final["action"]}:
            final["action"] = action
            try:
                auditor.check(prompt, {key: shadow})
            except ValueError as error:
                require(str(error) in {"首项核查与依据不符", "待核仍试验"}, "负例被无关条件拦截")
                checked["rejected"] += 1
            else:
                raise ValueError("未拦截无依据的动作替换")
    require(seen == set(expected) and seen, "没有覆盖全部输入")
    return dict(subjects=len(seen), cases=len(tested), synthetic=mock, **checked,
                **({"attention": attention} if attention else {}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cases","inputs","pack","weekly"):
        parser.add_argument("--"+name, required=True, type=Path)
    for name in ("inputs","pack","weekly"):
        parser.add_argument("--"+name+"-sha256", required=True)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    manifest = load_checked(args.pack / "manifest.json", args.pack_sha256)
    weekly = load_checked(args.weekly, args.weekly_sha256)
    data = args.inputs.read_bytes()
    require(sha256(data).hexdigest() == args.inputs_sha256, "输入摘要不符")
    subjects, versions = {}, set()
    for line in data.splitlines():
        item = json.loads(line)["data"]
        require(item["decision_inputs"]["edition"] == manifest["edition"] and
                item["weekly_edition"] == weekly["edition"] and
                all(item["scope"][k] == manifest[k] for k in ("category_code", "project_id")), "输入范围不符")
        subjects[item["own"]["identity"]["sku"]] = item["decision_inputs"]
        versions.add(item["version"])
    require(len(versions) == 1 and len(subjects) == len(data.splitlines()), "混版或重复主体")

    def layer(name):
        return load_checked(args.pack / name, manifest["files"][name])

    drivers = {k:v["name"] for k,v in layer("values.json")["drivers"].items()}
    for inputs in subjects.values():
        if inputs.get("axes") is not None:
            used = {k for p in inputs["products"] for s in p["sources"] for link in s["links"] for k in link["axes"]}
            require(inputs["axes"] == {k: drivers[k] for k in used}, "通用价值方向不符")
    audit = Auditor(weekly, layer("markets.json"), layer("basis.json"), layer("peers.json"),
                    edition=manifest["edition"], version=versions.pop(), drivers=drivers)
    with args.cases.open(encoding="utf-8") as stream:
        result = verify_replay(audit, map(json.loads, stream), subjects, mock=args.synthetic)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
