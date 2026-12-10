"""Republish retained claim examples and rerun the checks that use the active claim graph."""

import sys
from pathlib import Path

from acceptance import run as accept, verify_live
from graph_stage import run as publish
from retained_snapshot import claims_review, read, require
from run import Pipeline, digest, write_state
from run_retained import carry_rank_feedback, check_retained_scope, verify_exclusions

RECEIPT = "claims-evidence-verify.json"
BINDING = "claims-evidence-bind.json"


def repair(work):
    settings = read(work / "retained.json")
    prior = read(work / "claims-verify.json")
    target = read(work / "graph-target.json")
    require(prior["status"] == "verified" and prior["brain_id"] == target["expected_brain_id"],
            "通用卖点修正未绑定已回读的同一目标脑")
    manifest = read(Path(prior["package"]) / "manifest.json")
    scope = read(work / "excel-scope.json")
    keep = set(scope["anchors"] + scope["candidates"])
    folder = work / "claims-evidence-review"
    folder.mkdir(exist_ok=True)
    original = Path(settings["archive"])
    snapshot = read(work / "retained-verify.json")["snapshot"]
    claims_review(original, folder, Path(settings["previous"]), keep, snapshot, settings["run_id"])
    review = folder / "claims-review"
    review_sha = digest(review / "核对.json")
    binding = read(work / "claims-publish-bind.json")
    binding.update(edition=settings["run_id"] + "-claims-" + review_sha[:12], previous=manifest["batch_key"],
                   review=str(review), approved_review_sha256=review_sha)
    write_state(work / BINDING, binding)
    result = publish(Path("tools/common_claim_graph/common.py"), work/"profile-config.json", work/BINDING, work/RECEIPT)
    require(result["status"]=="verified" and result["is_current"] and result["brain_id"]==target["expected_brain_id"]
            and not result["pages_missing_before"] and not result["links_missing_before"], "修订的通用卖点未通过图谱回读")


def check(work):
    report = accept(work/"pipeline.json", scope_check=check_retained_scope,
        live_check=lambda workspace, out: verify_live(workspace,out,overrides={"claims":(RECEIPT,BINDING)}),
        final_check=lambda workspace, out: verify_exclusions(workspace,out,claims_receipt=RECEIPT))
    print({k:report[k] for k in ("status","checks","issues")},flush=True)
    require(report["status"]=="passed","总验收未通过")


def start(work):
    path = work/"pipeline.json"
    plan = read(path)
    stages = plan["stages"]
    previous = [s for s in stages if s["name"] not in ("claims-evidence","acceptance")]
    this = Path(__file__).resolve()
    commands = [sys.executable,str(this),str(work)]
    repair_stage = dict(name="claims-evidence",argv=[*commands,"repair"],inputs=[str(this),"待核型号.json","claims-review/核对.json"],
                        outputs=[BINDING,RECEIPT],depends_on=["common-claims"])
    check_stage = dict(name="acceptance",argv=[*commands,"check"],inputs=[str(this),"acceptance-options.json"],
                       outputs=["acceptance-report.json","acceptance-business.json"],depends_on=["competitors","claims-evidence"])
    write_state(path,dict(plan,stages=[*previous,repair_stage,check_stage]))
    for _ in range(3):
        try:
            return Pipeline(path).run()
        except RuntimeError:
            if not carry_rank_feedback(work):
                raise
    raise RuntimeError("总验收局部重算仍未通过")


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    if len(sys.argv) == 2:
        outcome = start(work)
        print({k:v["status"] for k,v in outcome["stages"].items()},flush=True)
    elif sys.argv[2] == "repair":
        repair(work)
    else:
        check(work)

