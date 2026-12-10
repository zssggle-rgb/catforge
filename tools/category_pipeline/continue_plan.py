"""Wire the shared downstream stages onto an already prepared category run."""

import argparse
import json
import sys
from pathlib import Path

from run import digest, fingerprint, write_state

TOOLS = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def rule_options(key, value, options_file):
    """Resolve one category rule set, preserving source-relative evidence references."""
    if isinstance(value, dict):
        return {key: value}
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} expects an inline object or a category-relative JSON path")
    path = (Path(options_file).parent / value).resolve()
    rule = read(path)
    if not isinstance(rule, dict):
        raise ValueError(f"{key} source must contain a JSON object")
    if key == "competition" and rule.get("reviewed_evidence_dir"):
        rule["reviewed_evidence_dir"] = str((path.parent / rule["reviewed_evidence_dir"]).resolve())
    return {key: rule, key + "_source": str(path), key + "_sha256": digest(path)}


def configure(plan_path, profile_path, category_options, seed, deployment, parsed_bindings):
    plan = read(plan_path)
    work = (plan_path.parent / plan["workspace"]).resolve()
    target = read(deployment)
    graph = {k:read(parsed_bindings)[k] for k in ("facts","packages","edition","target","expected_target_name")}
    quality_input = work / "quality-input.json"
    recovery = read(quality_input) if quality_input.is_file() else {}
    quality = recovery.get("feedback")
    category = read(category_options)
    cfg = read(profile_path)
    model = category["model"]
    semantic_options = work / "semantic-options.json"
    write_state(semantic_options, {"model": model})
    claim_options = work / "common-claim-options.json"
    predecessors = target.get("previous_graphs", {})
    claim_graph = dict(graph, previous=predecessors["claims"]) if "claims" in predecessors else graph
    battle_options = work / "battle-options.json"
    if quality:
        feedback_sha = digest(Path(quality))
        release = fingerprint([feedback_sha, recovery["strategy"]]) if recovery.get("strategy") else feedback_sha
        graph = dict(graph, edition=graph["edition"] + "-quality-" + release[:10])
        if recovery.get("reproject_profiles"):
            parsed = read(parsed_bindings)
            write_state(parsed_bindings, dict(parsed, edition=graph["edition"], previous=predecessors["parsed"]))
            claim_graph = dict(claim_graph, edition=graph["edition"])
    write_state(claim_options, dict(model=model, graph=claim_graph, workers=cfg["scheduling"]["max_workers"],
                                    coarse=target["coarse"]))
    write_state(battle_options, dict(model=model, graph=graph, **rule_options("market", category["market"], category_options),
                                     previous_battlefield=target.get("previous_battlefield")))
    competitor_options = work / "competitor-options.json"
    write_state(competitor_options, dict(graph=graph, **rule_options("competition", category["competition"], category_options),
                                         previous_competitors=target.get("previous_competitors", {}),
                                         **({"ranking_rejections":recovery["ranking_rejections"]} if quality else {})))
    audience_options = work / "dimension-graph-options.json"
    write_state(audience_options, dict(graph, predecessors=predecessors) if predecessors else graph)
    stages = {s["name"]:s for s in plan["stages"]}
    identity = read(Path(graph["target"]))["expected_brain_id"]
    verification = dict(status="verified",brain_id=identity,pages_missing_before=0,links_missing_before=0)

    def add(name, entry, arguments, files, outputs, parents, checks=None):
        script = TOOLS / entry
        stages[name] = dict(name=name,argv=[sys.executable,str(script),*map(str,arguments)],
                            inputs=[str(script),*map(str,files)],outputs=outputs,depends_on=parents,checks=checks or {})

    if recovery.get("profile_targets"):
        profiles = stages["profiles"]
        repair_model = ["--model", target["profile_repair_model"]] if target.get("profile_repair_model") else []
        add("profiles", "profile_quality.py", [work,profile_path,quality,*repair_model],
            [*profiles["inputs"], Path(quality)], [*profiles["outputs"], "profile-quality-verify.json"],
            profiles["depends_on"])

    parents = ["parsed-graph"]
    if "claim-approval" in stages:
        parents.append("claim-approval")
    add("common-claims","project_claims.py",[work,profile_path,claim_options,seed],[profile_path,claim_options,seed,TOOLS/"approved_links.py",TOOLS.parent / "common_claim_graph" / "common.py"],
        ["claims-verify.json","claims-review/核对.json"],parents,{"claims-verify.json":verification})
    checks = {"semantic-verify.json":{"skus":cfg["expected_count"]}} if "expected_count" in cfg else None
    semantic_entry = "semantic_repair.py" if quality else "semantic.py"
    semantic_extra = [Path(quality)] if quality else []
    semantic_inputs = [profile_path, semantic_options, seed, *semantic_extra]
    semantic_outputs = ["semantic-verify.json", "semantic-catalogues.json"]
    if quality:
        semantic_inputs.append(TOOLS / "semantic.py")
        semantic_outputs.append("semantic-repair-verify.json")
    add("semantic", semantic_entry, [work,profile_path,semantic_options,seed,*semantic_extra], semantic_inputs,
        semantic_outputs, ["common-claims"], checks)
    parent = "semantic"
    for dim in ("audiences","scenes","tasks","criteria"):
        verify = f"{dim}-verify.json"
        add(dim,"project_dimensions.py",[dim,work,profile_path,audience_options],[profile_path,audience_options],
            [verify,f"{dim}-reviews/{graph['edition']}/核对.json",f"{dim}-catalogue.json"],
            [parent],{verify:verification})
        parent = dim
    market_rules = TOOLS.parent / "value_battlefields" / "demand_review.py"
    resolved_market = read(battle_options)
    battle_inputs = [profile_path,battle_options,market_rules]
    if resolved_market["market"].get("review_coverage"):
        battle_inputs.append(TOOLS/"market_coverage.py")
    reference = resolved_market.get("market_source")
    if reference:
        battle_inputs.append(reference)
    add("battle","project_market.py",["battle",work,profile_path,battle_options],battle_inputs,
        ["battle-verify.json","market-criteria.json","battle-review.json"],
        ["criteria","common-claims","industry-graph"],{"battle-verify.json":verification})
    if resolved_market["market"].get("balance_field_limits"):
        stages["battle"]["repair_attempts"] = 10
    score_rules = sorted(path for path in (TOOLS.parent/"sku_competition").glob("*.py")
                         if not path.name.startswith("test_"))
    score_rules.append(work/"criteria-catalogue.json")
    if quality:
        score_rules.append(Path(recovery["ranking_rejections"]))
    resolved_competition = read(competitor_options)
    if resolved_competition["competition"].get("require_business_review_before_publish"):
        score_rules.extend(TOOLS/name for name in ("acceptance.py", "acceptance_business.py", "stage_review.py"))
    portfolio = resolved_competition["competition"].get("decision_portfolio", {})
    if portfolio.get("original_claim_criteria") or portfolio.get("reviewed_claim_scopes"):
        score_rules.append(work / "claims-publish-bind.json")
    rule_source = resolved_competition.get("competition_source")
    if rule_source:
        score_rules.append(rule_source)
    add("competitors","project_market.py",["competition",work,profile_path,competitor_options],
        [profile_path,competitor_options,"excel-scope.json",*score_rules],
        ["competitors-verify.json"],["battle"],{"competitors-verify.json":{"status":"verified"}})
    acceptance_options=work/"acceptance-options.json"
    policy=category.get("acceptance",{})
    write_state(acceptance_options,dict(model=policy.get("model",model),
                                      workers=policy.get("workers",cfg["scheduling"]["max_workers"])))
    arguments=["--plan",plan_path.resolve(),"--options",acceptance_options]
    add("acceptance","acceptance.py",arguments,[acceptance_options,TOOLS/"acceptance_business.py"],
        ["acceptance-report.json","acceptance-business.json"],["competitors"],
        {"acceptance-report.json":{"status":"passed"}})
    stages["acceptance"]["always_run"]=True
    plan["failure_report"]=[*stages["acceptance"]["argv"],"--diagnostic"]
    plan["stage_review"] = {
        "stages": ["fact-graph", "industry-graph", "profiles", "parsed-graph", "common-claims",
                   "claim-details", "semantic", "audiences", "scenes", "tasks", "criteria", "battle", "competitors"],
        "reviewer": [sys.executable, str(TOOLS / "stage_review.py"), "--plan", str(plan_path.resolve())],
        "replay": [sys.executable, str(TOOLS / "repair_stage.py"), "--plan", str(plan_path.resolve())],
        "version_files": [str(TOOLS / name) for name in ("acceptance.py", "stage_review.py", "repair_stage.py")],
    }
    plan["stages"] = list(stages.values())
    write_state(plan_path,plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan_path","profile_path","category_options","seed","deployment","parsed_bindings"):
        parser.add_argument(name,type=Path)
    configure(**vars(parser.parse_args()))
