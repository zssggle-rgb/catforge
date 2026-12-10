"""Run the standard graph publishers and acceptance on a reviewed retained snapshot."""

import json
import shutil
import sys
from pathlib import Path

from acceptance import run as accept
from graph_stage import run as publish, run_graph_json
from project_dimensions import DIMENSIONS, run as dimension
from project_market import battle, competition
from quality_recovery import ranking_rejections
from retained_snapshot import prepare, read, read_rosters, require
from run import Pipeline, digest, fingerprint, write_state
from stages import CODE


def shared_config(settings, work, target):
    return dict(edition=settings["run_id"], facts=str(work/"facts"), packages=str(work/"packages"),
                target=str(target), expected_target_name=settings["target_name"])


def fact_graph(work, cfg):
    args = ("--config", work/"fact-config.json", "--package", work/"facts", "--target", cfg["target"])
    run_graph_json("tools/fact_graph/publish.py", "publish", *args)
    return run_graph_json("tools/fact_graph/publish.py", "verify", *args)


def industry(work, cfg):
    binding = dict(facts=cfg["facts"], packages=cfg["packages"], target=cfg["target"],
                   expected_target_name=cfg["expected_target_name"], research=str(work/"research/市场研究.json"),
                   sku_index=str(work/"research/逐款原文索引.jsonl"), interpretation=str(work/"industry-interpretation.json"))
    path = work/"industry-bind.json"
    write_state(path,binding)
    return publish(Path("tools/industry_graph/industry.py"),work/"research-config.json",path,work/"industry-verify.json")


def parsed(work, cfg):
    path = work/"parsed-bind.json"
    write_state(path,dict(cfg, publication="category", profiles=str(work/"profiles"), research=str(work/"research/市场研究.json")))
    return publish(Path("tools/parsed_graph/parsed.py"),work/"profile-config.json",path,work/"parsed-verify.json")


def claims(work, cfg):
    path = work/"claims-publish-bind.json"
    review = work/"claims-review"
    write_state(path,dict(cfg,review=str(review),approved_review_sha256=digest(review/"核对.json"),
                         industry_package=read(work/"industry-verify.json")["package"],
                         parsed_package=read(work/"parsed-verify.json")["package"]))
    return publish(Path("tools/common_claim_graph/common.py"),work/"profile-config.json",path,work/"claims-verify.json")


def check_retained_scope(work):
    spec = read(work/"retained.json")
    old = Path(spec["previous"])
    approved = read(old/"excel-scope.json")
    scope = read(work/"excel-scope.json")
    current = read(work/"retained-verify.json")
    pending = read(work/"待核型号.json")
    excluded = set(pending["excluded"])
    require(scope["anchors"]==approved["anchors"] and set(scope["candidates"])==set(approved["candidates"])-excluded,
            "本品或排除后的外牌范围与已审 Excel 不符")
    require(excluded==set(spec["exclude"]) and pending["acceptance_sha256"]==digest(old/"acceptance-report.json"),
            "待核排除未绑定原业务回执")
    book = Path(spec["workbook"])
    require(digest(book)==scope["workbook_sha256"]==current["worksheet_sha256"]
            and read_rosters(book,scope["category"],spec["home_sheet"],spec["pool_sheet"])==scope["source_rows"],
            "Excel 行号、型号或品牌不一致")
    allowed = set(scope["anchors"]) | set(scope["candidates"])
    inventory = read(work/"inventory.json")
    require(allowed==inventory["products"].keys() and current["snapshot"]==inventory["snapshot"],
            "事实名单或快照不符")
    with (work/"facts/nodes.jsonl").open() as stream:
        nodes = [node["data"]["model_code"] for node in map(json.loads,stream) if node["kind"]=="sku"]
    require(len(nodes)==len(allowed) and set(nodes)==allowed, "事实图含名单外型号或有漏项")
    return dict(anchors=len(scope["anchors"]), candidates=len(scope["candidates"]), eligible=len(allowed),
                pending=sorted(excluded))


def verify_exclusions(work, report, claims_receipt=None):
    excluded = set(report["scope"]["pending"])
    graphs = ["industry","parsed","claims","audiences","scenes","tasks","criteria","battle"]
    receipts = [work/f"{k}-verify.json" for k in graphs] + sorted(work.glob("competitor-brand-*-verify.json"))
    if claims_receipt is not None:
        receipts[graphs.index("claims")] = work / claims_receipt
    packages = [work/"facts"] + [Path(read(f)["package"]) for f in receipts]
    for package in packages:
        for file in ("nodes.jsonl","edges.jsonl","fact-references.jsonl"):
            path = package/file
            if path.is_file():
                raw = path.read_bytes()
                require(not any(sku.encode() in raw for sku in excluded), f"本批图包含待核型号 {package.name}")
    report["checks"]["excluded_skus"] = "passed"


def before_plan(config, settings):
    work = Path(settings["workspace"]).resolve()
    brain, pin = work/"brain.json", work/"graph-target.json"
    target = read(brain)
    require(settings["target_name"]==target["name"],"本批目标脑不符")
    result = run_graph_json("tools/team_brain/brain.py","ensure","--config",pin if pin.is_file() else brain)
    live = dict(target,expected_brain_id=result["brain_id"])
    if pin.is_file():
        require(read(pin)==live, "本批测试脑身份已变化")
    write_state(pin,live)
    verified = run_graph_json("tools/team_brain/brain.py","verify","--config",pin)
    require(verified["brain_id"]==result["brain_id"],"测试脑未通过读回")
    write_state(work/"brain-verify.json",dict(name=target["name"],create=result["action"],proof=verified))
    previous = Path(settings["previous"])
    ac = Path(settings["archive"])/"code/configs/sku-profile"
    rules = read(ac/"competitors/air-conditioner.json")
    rules.update(read(CODE/"configs/category-pipeline/air-conditioner-excel-comparison.json"))
    if "reviewed_evidence_dir" in rules:
        rules["reviewed_evidence_dir"] = str(ac/"competitors"/rules["reviewed_evidence_dir"])
    write_state(work/"rules.json",dict(competition=rules, market=read(ac/"market-battlefields/air-conditioner.json"),
                model=read(previous/"acceptance-options.json")["model"],graph=shared_config(settings,work,pin)))
    write_state(work/"acceptance-options.json",read(previous/"acceptance-options.json"))
    scope = read(previous/"excel-scope.json")
    allowed = set(scope["candidates"])-set(settings["exclude"])
    prior = previous/"ranking-rejections.json"
    rejects = {b:{s:{p:v for p,v in pairs.items() if p in allowed} for s,pairs in rows.items()}
               for b,rows in read(prior).items()} if prior.is_file() else {}
    if not (work/"ranking-rejections.json").exists():
        write_state(work/"ranking-rejections.json",rejects)
    for name in ("acceptance-business-cache","rank-brand-1/质检缓存","rank-brand-2/质检缓存"):
        source = previous/name
        if source.is_dir() and not (work/name).exists():
            shutil.copytree(source,work/name)
    return work


def plan(config, work, settings):
    stages = []
    entry = Path(__file__).resolve()
    def add(name, outputs, inputs, parent=None):
        stages.append(dict(name=name,argv=[sys.executable,str(entry),str(config),name],
                           inputs=[str(entry),str(config),*inputs], outputs=outputs,depends_on=[parent] if parent else []))
    previous = Path(settings["previous"])
    add("retained-source",["retained-verify.json","待核型号.json","excel-scope.json","fact-config.json",
                           "facts/manifest.json","inventory.json","profiles/运行清单.json",
                           "research/市场研究.json","semantic-verify.json","claims-review/核对.json","profile-config.json"],
        [str(CODE/"tools/category_pipeline/retained_snapshot.py"),str(previous/"acceptance-report.json")])
    add("fact-graph",["facts-verify.json"],["graph-target.json"],"retained-source")
    add("industry-graph",["industry-verify.json"],[],"fact-graph")
    add("parsed-graph",["parsed-verify.json"],[],"industry-graph")
    add("common-claims",["claims-verify.json"],[],"parsed-graph")
    parent = "common-claims"
    for name in DIMENSIONS:
        add(name,[f"{name}-verify.json",f"{name}-catalogue.json",f"{name}-reviews/{settings['run_id']}/核对.json"],[],parent)
        parent = name
    add("battle",["battle-verify.json","battle-review.json","market-criteria.json"],["rules.json"],parent)
    add("competitors",["competitors-verify.json"],["rules.json","ranking-rejections.json"],"battle")
    add("acceptance",["acceptance-report.json","acceptance-business.json"],["acceptance-options.json"],"competitors")
    path = work/"pipeline.json"
    write_state(path,dict(run_id=settings["run_id"],workspace=str(work),stages=stages))
    return path


def carry_rank_feedback(work):
    path = work/"acceptance-report.json"
    if not path.is_file():
        return False
    report = read(path)
    if report.get("checks",{}).get("readback") != "passed":
        return False
    flags = {(row["object"].split("/")[1], row["check"]):row["unsupported"]
             for row in report.get("business",{}).get("flagged",[]) if row["object"].startswith("rank/")
             and row["status"]=="fail" and row.get("unsupported")}
    if not flags:
        return False
    archive = work/("quality-feedback-"+digest(path)[:16]+".json")
    if archive.is_file():
        return False
    current = read(work/"ranking-rejections.json")
    before = fingerprint(current)
    for binding in sorted(work.glob("competitor-brand-*-bind.json")):
        brand = read(binding)["brand"]
        for sku, peers in ranking_rejections(binding,flags).items():
            scope = current.setdefault(brand,{}).setdefault(sku,{})
            for peer, proofs in peers.items():
                scope[peer] = sorted(set(scope.get(peer,())) | set(proofs))
    require(before!=fingerprint(current),"竞品失败无法定位新证据")
    write_state(archive,report)
    write_state(work/"ranking-rejections.json",current)
    return True


def execute(settings, stage):
    work = Path(settings["workspace"]).resolve()
    profile = work/"profile-config.json"
    options = read(work/"rules.json")
    cfg = options["graph"]
    if stage == "retained-source":
        prepare(settings)
        return
    if stage == "fact-graph":
        result = fact_graph(work,cfg)
        write_state(work/"facts-verify.json",result)
    elif stage == "industry-graph":
        result = industry(work,cfg)
    elif stage == "parsed-graph":
        result = parsed(work,cfg)
    elif stage == "common-claims":
        result = claims(work,cfg)
    elif stage in DIMENSIONS:
        result = dimension(stage,work,profile,cfg)
    elif stage == "battle":
        result = battle(work,profile,options)
    elif stage == "competitors":
        result = competition(work,profile,dict(options,ranking_rejections=str(work/"ranking-rejections.json")))
        require(result["status"]=="verified","竞品阶段未通过")
        return
    else:
        report = accept(work/"pipeline.json", scope_check=check_retained_scope, final_check=verify_exclusions)
        print({k:report[k] for k in ("status","checks","issues")},flush=True)
        require(report["status"]=="passed","总验收未通过")
        return
    require(result["status"]=="verified" and result["brain_id"]==read(Path(cfg["target"]))["expected_brain_id"]
            and not result["pages_missing_before"] and not result["links_missing_before"], f"{stage} 读回不完整")


def start(config, settings):
    work = before_plan(config,settings)
    path = plan(config,work,settings)
    for _ in range(3):
        try:
            return Pipeline(path).run()
        except RuntimeError:
            if not carry_rank_feedback(work):
                raise
    raise RuntimeError("总验收局部重算仍未通过")


if __name__ == "__main__":
    config = Path(sys.argv[1]).resolve()
    settings = read(config)
    if len(sys.argv)>2:
        execute(settings,sys.argv[2])
    else:
        output = start(config,settings)
        print({name: item["status"] for name,item in output["stages"].items()},flush=True)

