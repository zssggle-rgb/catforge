"""Single-SKU consumer needs. Only the generation command accepts an OpenClaw order."""

import argparse
from pathlib import Path

from analysis import digest, packed, require
from product_material import Calls, material, pinned, write_new
from sku_evidence import wait_for_order


def program_hash():
    folder = Path(__file__).resolve().parent
    sources = ["analysis", "profile_engine", "compact", "five_dimensions", "source_material", "sku_identity", "sku_evidence",
               "evidence_check", "model_api", "product_material", "product_review", "demand_profile", "run_demand"]
    return digest(b"".join((folder / (name + ".py")).read_bytes() for name in sources)
                  + (folder.parent / "fact_graph/review.py").read_bytes())


def run(args, ask):
    require(not args.output.exists(), "禁止覆盖既有记录")
    if args.action == "generate":
        from demand_profile import generate
        require(args.request and not any([args.candidate, args.blind, args.decision]),
                "生成只接受已核单款证据和任务单")
        order = dict(action="generate_consumer_demand", run_id=args.output.stem, sku=args.sku,
                     category_code=args.category, model=args.model, evidence=args.evidence_sha,
                     product=args.product_sha, approval=args.approval_sha, program_sha256=program_hash(), engine=args.engine)
        receipt = wait_for_order(args.request, order)
        return generate(material(args), pinned(args.product, args.product_sha),
                        pinned(args.approval, args.approval_sha), ask), receipt

    from demand_review import accept, inspect, reference, review
    src = material(args)
    if args.action == "blind":
        require(not args.candidate and not args.decision, "独立检查不得读取候选")
        return reference(src, ask), {}
    blind = pinned(args.blind, args.blind_sha)
    candidate = pinned(args.candidate, args.candidate_sha)
    if args.action == "review":
        return review(src, candidate, blind, ask), {}
    from demand_profile import revise
    from product_material import fingerprint
    inspect(src, candidate)
    decision = pinned(args.decision, args.decision_sha)
    require(decision["blind"] == fingerprint(blind), "复验依据已变动")
    trail = []
    while True:
        updated = revise(src, candidate, decision, ask)
        second = review(src, updated, blind, ask)
        protected = candidate["questions"].keys() - decision["changes"].keys()
        require(all(updated["questions"].get(k) == candidate["questions"][k] for k in protected),
                "不可触碰未列明的问题")
        if second["passed"] or second["pending"] or trail or updated == candidate:
            write_new(args.output.with_suffix(".recheck"), dict(second, prior=trail))
            return accept(candidate, updated, decision, second), dict(previous=args.candidate_sha)
        # One bounded follow-up only for an explicit remaining fault. Never publish an intermediate.
        trail.append(second)
        candidate, decision = updated, second


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "blind", "review", "repair"))
    parser.add_argument("run", type=Path)
    for field in ("sku", "model", "category", "brand", "manifest", "brain", "source", "dictionary", "engine"):
        parser.add_argument("--" + field, required=True)
    for field in ("evidence", "candidate", "blind", "decision", "product", "approval"):
        parser.add_argument("--" + field, type=Path, required=field == "evidence")
        parser.add_argument("--" + field + "-sha", required=field == "evidence")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    ask = Calls(args.engine)
    data, receipt = run(args, ask)
    sha = write_new(args.output, data)
    print(packed(dict(action=args.action, sha256=sha, calls=ask.log, **receipt)), flush=True)
    if args.action == "review" and not data["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
