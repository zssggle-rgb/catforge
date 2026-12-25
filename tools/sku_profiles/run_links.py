"""Pinned single-SKU bridge. The OpenClaw order can only start generation."""

import argparse
from pathlib import Path

from analysis import digest, packed, require
from link_inputs import load_inputs
from product_material import Calls, material, pinned, write_new
from sku_evidence import wait_for_order


def program_hash():
    folder = Path(__file__).resolve().parent
    sources = ["analysis", "profile_engine", "compact", "five_dimensions", "source_material", "sku_identity", "sku_evidence",
               "evidence_check", "model_api", "product_material", "product_review", "demand_review",
               "link_inputs", "profile_links", "run_links"]
    return digest(b"".join((folder / (name + ".py")).read_bytes() for name in sources)
                  + (folder.parent / "fact_graph/review.py").read_bytes())


def run(args, ask):
    require(not args.output.exists(), "输出文件已存在")
    receipt = {}
    if args.action == "generate":
        require(args.request and not any([args.candidate, args.reference, args.decision]), "只接受指定生成任务")
        order = dict(action="generate_profile_links", run_id=args.output.stem, sku=args.sku,
                     category_code=args.category, model=args.model, evidence=args.evidence_sha,
                     bundle=args.bundle_sha, program_sha256=program_hash(), engine=args.engine)
        receipt = wait_for_order(args.request, order)
    data = load_inputs(material(args), args.bundle, args.bundle_sha)
    if args.action == "generate":
        from profile_links import generate
        return generate(data, ask), receipt
    if args.action == "blind":
        from link_review import reference
        require(not args.candidate and not args.decision, "反查不读候选")
        return reference(data, ask), receipt
    from link_review import review, accept
    from profile_links import correct
    candidate = pinned(args.candidate, args.candidate_sha)
    ref = pinned(args.reference, args.reference_sha)
    verdict = review(data, candidate, ref)
    if args.action == "review":
        return verdict, receipt
    require(verdict == pinned(args.decision, args.decision_sha), "决定与原件复核不符")
    changed = correct(data, candidate, verdict)
    second = review(data, changed, ref)
    write_new(args.output.with_suffix(".recheck"), second)
    return accept(candidate, changed, verdict, second), {"previous": args.candidate_sha}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "blind", "review", "repair"))
    parser.add_argument("run", type=Path)
    for field in ("sku", "model", "category", "brand", "manifest", "brain", "source", "dictionary", "engine"):
        parser.add_argument("--" + field, required=True)
    for field in ("evidence", "bundle", "candidate", "reference", "decision"):
        parser.add_argument("--" + field, type=Path, required=field in ("evidence", "bundle"))
        parser.add_argument("--" + field + "-sha", required=field in ("evidence", "bundle"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    ask = Calls(args.engine)
    data, receipt = run(args, ask)
    sha = write_new(args.output, data)
    print(packed(dict(action=args.action, sha256=sha, calls=ask.log, **receipt)))
    if args.action == "review" and not data["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
