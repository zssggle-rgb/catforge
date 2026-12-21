"""Build the stage-five business view from a pinned whole-SKU run without model calls."""

import argparse
from pathlib import Path

from analysis import packed, require
from product_material import pinned, write_new


def _verify_links(data, key, detail):
    decision = data["decision"][key]
    state, links = data["checks"][key]
    require(state == "通过" and all(decision[k] == detail[k] for k in ("sources", "role", "text")),
            "明细未通过复验或已变更")
    for link in detail["standards"]:
        driver = data["drivers"][link]
        require(link in links and key in driver["reasons"] and driver["points"] and driver["anchors"],
                "比较项未经明细复核")


def project(data):
    """Preserve every verified core outcome. A summary cannot independently re-rank it."""
    require(data["review_status"] == "candidate", "仅接受整机候选")
    details = data["reasons"]
    require(details.keys() == {k for k, v in data["checks"].items() if v[0] == "通过"},
            "复验明细不完整")
    for key, row in details.items():
        _verify_links(data, key, row)
    require(data["whole"].keys() == {k for k, v in data["summary_checks"].items() if v[0] == "通过"},
            "整机复验不完整")
    primary, other, supporting, conflicts, covered = {}, {}, {}, {}, set()
    for key, row in data["whole"].items():
        refs = set(row["details"])
        require(refs and refs <= details.keys(), "不能使用未通过的明细")
        sources = {s for w in refs for s in details[w]["sources"]}
        links = {r for w in refs for r in details[w]["standards"]}
        checked = set(data["summary_checks"][key][1])
        require(sources == set(row["sources"]) and not sources.intersection(data["test_view"]["omit"])
                and set(row["standards"]) == links & checked, "引文或比较关系与已核明细不符")
        roles = {details[w]["role"] for w in refs}
        core = sorted(w for w in refs if details[w]["role"] == "核心")
        covered.update(refs)
        if bool(core) != (row["role"] == "核心"):
            conflicts[key] = dict(summary=row["role"], detail_roles=sorted(roles))
        item = dict(row, summary_role=row["role"])
        if core:
            primary[key] = dict(item, role="核心", core_details=core)
        elif "重要" in roles or row["role"] != "辅助":
            other[key] = dict(item, role="重要")
        else:
            supporting[key] = item
    missing = sorted(k for k in details.keys() - covered if details[k]["role"] == "核心")
    return dict(identity=data["identity"], seal=data["seal"], review_status="candidate",
                confidence=data["confidence"], test_view=data["test_view"],
                primary=primary, other=other, supporting=supporting, disagreements=conflicts,
                uncovered_core={k: details[k] for k in missing}, pending=data["pending"],
                summary_pending=data["summary_pending"], complete=bool(primary and data["passed"] and not missing))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("input", "receipt"):
        parser.add_argument("--" + field, required=True, type=Path)
    parser.add_argument("--receipt-sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = pinned(args.receipt, args.receipt_sha)
    require(receipt["action"] == "whole" and args.input.stem == receipt["run_id"], "任务回执不符")
    data = pinned(args.input, receipt["sha256"])
    view = project(data)
    view.update(input_sha256=receipt["sha256"], program_sha256=receipt["program_sha256"])
    print(packed(dict(sha256=write_new(args.output, view), complete=view["complete"])))


if __name__ == "__main__":
    main()
