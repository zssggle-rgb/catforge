"""Compare verified independent runs. Preserve distinct language and unresolved nominations."""

import argparse
from pathlib import Path

from analysis import packed, require
from product_material import fingerprint, pinned, write_new
from reason_inputs import load_case
from reason_review import inspect


def compare(case, ref, pairs):
    require(len(pairs) >= 2, "至少两次独立运行")
    for obj, decision in pairs:
        require(decision["passed"] and inspect(case, obj, ref, decision["checks"]) == decision,
                "存在未经复验的候选或不同版决定")
    reasons, drivers, pending = {}, {}, {}
    for key in sorted(case.rows):
        rows = [obj["购买理由"][key] for obj, _ in pairs]
        statuses = {r["状态"] for r in rows}
        base = case.context(key)
        reasons[key] = dict(**base, **case.support(key), 各次表述=[r["购买理由"] for r in rows],
                            状态=rows[0]["状态"] if len(statuses) == 1 else "待核")
        if reasons[key]["状态"] == "待核":
            pending[key] = [r["状态"] for r in rows]
        elif statuses == {"提名"}:
            candidate = pairs[0][0]["候选价值驱动因素"][key]
            name = base["关注点"] or base["用户任务"] or base["比较指标"]
            drivers[key] = dict(candidate, 名称=name,
                                选择假设=f"同类产品价格接近、其他条件相当时，顾客会因「{name}」方面的差别改选吗？",
                                依据=pairs[0][1]["proof"][key], 补充卖点=case.support(key)["补充卖点"])
    scope = {k: case.links[k] for k in ("held", "aliases") if k in case.links}
    return dict(seal=case.seal, identity=case.links["identity"], review_status="candidate", **scope,
                事实口径=pairs[0][0]["事实口径"], 整款定位=case.inputs.product["position"],
                购买理由=reasons, 候选价值驱动因素=drivers, 待核=pending,
                未关联卖点=pairs[0][1]["unlinked"], runs=[fingerprint(p) for p, _ in pairs],
                reference=fingerprint(ref))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    for field in ("sku", "model", "category", "brand", "manifest", "brain", "source", "dictionary"):
        parser.add_argument("--" + field, required=True)
    for field in ("evidence", "bundle", "links", "link-reference", "link-verdict", "reference"):
        parser.add_argument("--" + field, type=Path, required=True)
        parser.add_argument("--" + field + "-sha", required=True)
    parser.add_argument("--pair", action="append", nargs=4, required=True,
                        metavar=("CANDIDATE", "SHA", "VERDICT", "SHA"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    paths = [Path(p).resolve() for p, _, _, _ in args.pair]
    require(len(set(paths)) == len(paths), "不得重复使用原件")
    pairs = [(pinned(Path(o), sha), pinned(Path(d), check)) for o, sha, d, check in args.pair]
    view = compare(load_case(args), pinned(args.reference, args.reference_sha), pairs)
    print(packed(dict(sha256=write_new(args.output, view), runs=view["runs"])))


if __name__ == "__main__":
    main()
