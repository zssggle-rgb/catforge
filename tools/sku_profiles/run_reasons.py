"""One authorized SKU, separate blind reading, generation, review and bounded repair."""

import argparse
from pathlib import Path

from analysis import digest, packed, require
from product_material import Calls, pinned, write_new
from reason_inputs import load_case
from run_links import program_hash as upstream_hash
from sku_evidence import wait_for_order


def program_hash():
    folder = Path(__file__).resolve().parent
    files = ("link_review", "reason_inputs", "purchase_reasons", "run_reasons",
             "whole_reasons", "whole_review", "product_material", "reason_review")
    return digest(upstream_hash().encode() + b"".join((folder / (n + ".py")).read_bytes() for n in files))


def run(args, ask):
    require(not args.output.exists(), "输出已存在")
    receipt = {}
    if args.action in ("generate", "whole"):
        require(args.request and not any([args.reference, args.candidate, args.decision]), "仅执行指定订单")
        order = dict(action="generate_purchase_reasons", run_id=args.output.stem,
                     sku=args.sku, category_code=args.category, model=args.model, engine=args.engine,
                     evidence=args.evidence_sha, bundle=args.bundle_sha, links=args.links_sha,
                     link_reference=args.link_reference_sha, link_verdict=args.link_verdict_sha,
                     program_sha256=program_hash())
        if args.action == "whole":
            order.update(action="generate_whole_reasons", view=args.view_sha)
        receipt = wait_for_order(args.request, order)
    case = load_case(args)
    if args.action == "whole":
        from whole_reasons import run_whole
        return run_whole(case, pinned(args.view, args.view_sha), ask), receipt
    if args.action == "generate":
        from purchase_reasons import generate
        return generate(case, ask), receipt
    if args.action == "blind":
        from reason_review import reference
        require(not any([args.reference, args.candidate, args.decision]), "反查不读取候选")
        return reference(case, ask), receipt
    from reason_review import inspect, review, accept
    before = pinned(args.candidate, args.candidate_sha)
    ref = pinned(args.reference, args.reference_sha)
    if args.action == "review":
        return review(case, before, ref, ask), receipt
    from purchase_reasons import correct
    decision = pinned(args.decision, args.decision_sha)
    require(decision == inspect(case, before, ref, decision["checks"]), "决定与原件不符")
    after = correct(case, before, decision)
    second = review(case, after, ref, ask)
    write_new(args.output.with_suffix(".recheck"), second)
    return accept(before, after, decision, second), {"previous": args.candidate_sha}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("whole", "generate", "blind", "review", "repair"))
    parser.add_argument("--view", type=Path)
    parser.add_argument("--view-sha")
    parser.add_argument("run", type=Path)
    for field in ("sku", "model", "category", "brand", "manifest", "brain", "source", "dictionary", "engine"):
        parser.add_argument("--" + field, required=True)
    required = ("evidence", "bundle", "links", "link-reference", "link-verdict")
    for field in (*required, "candidate", "reference", "decision"):
        parser.add_argument("--" + field, type=Path, required=field in required)
        parser.add_argument("--" + field + "-sha", required=field in required)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    if args.action == "whole":
        require(args.view and args.view_sha, "整机任务必须绑定输入视图")
    ask = Calls(args.engine)
    data, receipt = run(args, ask)
    sha = write_new(args.output, data)
    print(packed(dict(action=args.action, sha256=sha, calls=ask.log, **receipt)))
    if args.action == "review" and not data["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
