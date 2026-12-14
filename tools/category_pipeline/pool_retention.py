"""Release disposable model-pool CSVs only after independent replay and live acceptance."""
from pathlib import Path

from graph_delivery import Release, deliver_one
from graph_retention import pinned
from common import read, require
from purchase_evidence import reviewed
from purchase_release import reconcile
from run import digest, fingerprint, write_state
from stages import CODE
from storage import DETAILS, Inventory, pool_inputs, regular


def verify_live(publication, acceptance, calc, groups):
    require(acceptance["status"] == "verified" and acceptance["published"] is True
            and acceptance["coverage_met"] is True and acceptance["minimum"] >= 3
            and acceptance["approval"] == publication["approval"]
            and acceptance["program"] == publication["program"]
            and acceptance["workbook_sha256"] == calc["workbook_sha256"]
            and acceptance["run_id"] == publication["run_id"]
            and set(acceptance["categories"]) == set(groups), "正式榜单验收记录不符")
    for code, item in acceptance["categories"].items():
        release = Release(**{**item, **{key: Path(item[key]) for key in ("work", "target", "package")}})
        require(release.brain_id == calc["categories"][code]["brain_id"]
                and release.scope["category_code"] == code
                and release.scope["snapshot"] == calc["categories"][code]["snapshot"]
                and read(release.package / "manifest.json")["approval"] == publication["approval"],
                "选购图验收范围不符")
        receipt = deliver_one("verify", release, reconcile)
        require(receipt["is_current"] and receipt["status"] == "verified"
                and receipt["manifest_sha256"] == release.manifest_sha256
                and receipt["verified_pairs"] == len(groups[code]) and receipt["minimum"] >= 3,
                "选购图已变化或覆盖不足")


def retire_details(settings):
    publication = read(pinned(settings["publication"]))
    acceptance = read(pinned(settings["acceptance"]))
    require(publication["action"] == "publish_purchase_graph", "只处理独立选购计算目录")
    root = Path(publication["results"])
    calc, groups = reviewed(publication)
    require(calc.get("manage_storage") is True and calc["lease"] == settings["lease"]
            and calc["run_id"] == settings["run_id"] and root.is_absolute() and root.resolve() == root
            and root == (Path(publication["calculation"]).parent / calc["output"]).resolve(),
            "缺少独立机型池目录或租约登记")
    report = read(regular(root / "pool-report.json"))
    marker = root / "pool-retired.json"
    inventory = Inventory.verify(root, report, recovering="plan_sha256" in settings)
    require(inventory.details and inventory.inputs == pool_inputs(calc, root.parent, CODE),
            "上游、复核缓存或否决证据与原计算不同")
    plan = dict(run_id=settings["run_id"], report_sha256=digest(root / "pool-report.json"),
                acceptance_sha256=settings["acceptance"]["sha256"], storage_sha256=report["storage_sha256"],
                details_sha256=fingerprint(inventory.details), files=len(inventory.details),
                file_bytes=sum(v[1] for v in inventory.details.values()))
    stamp = fingerprint(plan)
    if marker.exists():
        prior = read(regular(marker))
        require(prior["plan_sha256"] == stamp, "已有不同回收记录")
        if prior["status"] == "verified":
            return dict(prior, reused=True)
    verify_live(publication, acceptance, calc, groups)
    if "plan_sha256" not in settings:
        return dict(plan, plan_sha256=stamp, status="preview")
    approval = settings["approval"]
    require(settings["plan_sha256"] == stamp and approval["decision"] == "approved"
            and approval["reference"].strip() and approval["readers_drained"] is True
            and approval["independent_pool"] is True, "缺少独立计算目录批准或计划已变化")
    # Match exact shard members. A brand's separate production ranking is never in scope.
    pending = []
    for name, (sha, size) in inventory.details.items():
        path = root / name
        require(DETAILS.fullmatch(name) and name.split("/")[0] in calc["categories"], "明细路径越界")
        if marker.exists() and not path.exists() and not path.is_symlink():
            continue
        require(digest(regular(path)) == sha and path.stat().st_size == size, "明细文件已改变")
        pending.append(path)
    write_state(marker, dict(plan, plan_sha256=stamp, status="pending"))
    for path in pending:
        regular(path).unlink()
    require(reviewed(publication)[1] == groups, "回收后选购结果与冻结版本不一致")
    verify_live(publication, acceptance, calc, groups)
    result = dict(plan, plan_sha256=stamp, status="verified")
    write_state(marker, result)
    Inventory.verify(root, report)
    return result
