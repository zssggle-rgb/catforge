"""Prepare a portable runtime plan from a category configuration and a target binding."""

import argparse
import json
import os
import sys
from pathlib import Path

from continue_plan import configure as complete_plan
from run import write_state
from stages import CODE

TOOLS = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def coarse_runtime(path, settings):
    # The interpreter symlink inside a venv selects its installed model packages.
    return {name:os.path.abspath(path.parent / value) for name,value in settings.items()}


def bind_profile(template, scope, output):
    profile = read(template)
    record = read(scope)
    profile["expected_count"] = len(record["anchors"]) + len(record["candidates"])
    write_state(output,profile)


def review_stages(path, deployment, work, *, from_facts=False):
    absolute = lambda key: (path.parent / deployment[key]).resolve()
    category = read(absolute("category_options"))
    scope = deployment["research_scope"]
    source = work/"claim-source-config.json"
    profile = work/"claim-group-profile.json"
    opts = work/"claim-catalogue-options.json"
    if from_facts:
        source_inputs = [work/"inventory.json",work/"excel-scope.json",work/"fact-config.json"]
        write_state(source,dict(inventory=str(source_inputs[0]),scope=str(source_inputs[1]),fact_config=str(source_inputs[2])))
    else:
        source_inputs = [absolute("workbook"),absolute("fact_config")]
        write_state(source,dict(workbook=str(absolute("workbook")),fact_config=str(absolute("fact_config")),
                                home_sheet=deployment["home_sheet"],pool_sheet=deployment["pool_sheet"],
                                required_parameters=deployment.get("required_parameters",category.get("required_parameters",[]))))
    write_state(profile,dict(project_id=scope["project_id"],category_code=scope["category_code"],
                             claim_grouping=str(CODE/"configs/sku-profile/claim-grouping.json")))
    workers = deployment.get("profile",{}).get("scheduling",{}).get("max_workers",4)
    policy = dict(category.get("catalogue_policy",{}))
    if "reference" in policy:
        policy["reference"] = read(absolute("category_options").parent/policy["reference"])
    write_state(opts,dict(category_name=scope["category_name"],edition=deployment["run_id"],sources=category["sources"],workers=workers,
                          **({"research_corpus":str(work/"external-sources.json")} if from_facts else {}),
                          catalogue_policy=policy,original_snapshot=str(work/"claim-source.json"),
                          model=category["model"],coarse=coarse_runtime(path,deployment["coarse"])))
    prog = TOOLS/"claim_catalogue.py"
    claim_source = TOOLS/"claim_source.py"
    candidate, receipt, seed = (work/name for name in ("claim-catalogue-candidate.json","claim-approval.json","claim-seed.json"))
    skill = CODE/"skills/catforge-common-selling-points"
    fact_path = absolute("fact_config")
    parent_config = fact_path.parent / read(fact_path)["extends"]
    detail = work/"claim-details"
    review_files = ["claim-catalogue-review/"+name for name in
                    ("核对.json","卖点候选表.csv","原文关联.csv","逐栏核对.csv","粗组去向.csv")]
    levels = TOOLS/"claim_levels.py"
    approval = (dict(argv=list(map(str,[sys.executable,prog,"auto-accept",candidate,work/"claim-source.json",opts,receipt,seed])),
                     outputs=[seed.name,receipt.name]) if from_facts else
                dict(argv=list(map(str,[sys.executable,prog,"accepted",candidate,receipt,seed])),
                     outputs=[seed.name],approval_receipt=receipt.name))
    return [
        dict(name="claim-source",argv=list(map(str,[sys.executable,claim_source,source,work/"claim-source.json"])),
             inputs=list(map(str,[claim_source,TOOLS/"scope.py",source,*source_inputs,parent_config,
                                  CODE/"tools/fact_graph/review.py"])),
             depends_on=["parsed-graph"] if from_facts else [],
             outputs=["claim-source.json"]),
        dict(name="claim-details",argv=list(map(str,[sys.executable,prog,"propose",detail,profile,opts])),
             inputs=list(map(str,[prog,profile,opts,skill/"SKILL.md",skill/"scripts/review.py",CODE/"tools/claim_groups/group.py",
                                  CODE/"tools/claim_groups/encoder.py",CODE/"configs/sku-profile/claim-grouping.json",
                                  TOOLS/"project_claims.py",TOOLS/"research_stage.py",CODE/"tools/sku_profiles/model_api.py"])),
             depends_on=["claim-source"],generation_feedback=from_facts,repair_attempts=3,
             claim_detail=dict(folder=str(detail), options=str(opts)),outputs=["claim-details/"+f for f in
                 [candidate.name,"cold-review-bind.json",*review_files]]),
        dict(name="claim-catalogue",argv=list(map(str,[sys.executable,levels,work,detail/candidate.name,work/"claim-source.json",opts])),
             inputs=list(map(str,[levels,prog,opts,skill/"SKILL.md",skill/"scripts/review.py"])),
             depends_on=["claim-details","claim-source"],outputs=[candidate.name,"claim-hierarchy.json",*review_files]),
        dict(name="claim-approval",inputs=list(map(str,[prog,candidate,work/"claim-source.json",opts] if from_facts
                                                  else [prog,candidate,receipt])),
             depends_on=["claim-catalogue"],**approval)]


def prepare(path, review_only=False, pinned_target=None):
    deployment = read(path)

    def absolute(name):
        return (path.parent / deployment[name]).resolve()

    work = absolute("workspace")
    work.mkdir(mode=0o700,parents=True,exist_ok=True)
    cold = "claim_seed" not in deployment
    initial = review_stages(path,deployment,work,from_facts=not review_only) if cold else []
    if review_only:
        if not cold:
            raise ValueError("已有源目录的部署不需要冷启动")
        dest = work/"review-plan.json"
        write_state(dest,dict(run_id=deployment["run_id"],workspace=str(work),stages=initial))
        return dest
    brain = pinned_target or absolute("target")
    identity = read(brain)
    edition = deployment["run_id"]
    inputs = absolute("fact_config")
    scope_input = work/"scope-config.json"
    write_state(scope_input,dict(fact_config=str(inputs),workbook=str(absolute("workbook")),
        home_sheet=deployment["home_sheet"],pool_sheet=deployment["pool_sheet"],batch_version=edition,
        target_name=identity["name"],output_fact_config=str(work/"fact-config.json"),
        output_scope=str(work/"excel-scope.json"),required_parameters=deployment.get("required_parameters",
            read(absolute("category_options")).get("required_parameters",[]))))
    scope = {**deployment["research_scope"],"version":edition}
    research = dict(skill="skills/catforge-category-research",research_protocol=2,
        fact_config=str(work/"fact-config.json"),field_dictionary="field-dictionary.json",
        industry_graph=str(CODE/"configs/category-research/industry-graph.json"),scope=scope,
        inventory={"category":scope["category_code"],**deployment["inventory"]})
    research_input = work/"research-config.json"
    write_state(research_input,research)
    shared = dict(facts=str(work/"facts"),packages=str(work/"packages"),target=str(brain),expected_target_name=identity["name"])
    industry_bind = work/"industry-bind.json"
    write_state(industry_bind,dict(shared,research=str(work/"research/市场研究.json"),
        sku_index=str(work/"research/逐款原文索引.jsonl"),interpretation=str(work/"industry-interpretation.json")))
    profile = {**deployment["profile"],"category_research_config":str(research_input),
        "project_id":scope["project_id"],"category_code":scope["category_code"],"inventory":"inventory.json",
        "research":"research/市场研究.json","output":"profiles"}
    mappings = {name:name.replace("_","-")+".json" for name in
                ("common_claim_graph","audience_graph","scene_graph","task_graph","criterion_graph","battlefield_graph","competitor_graph","claim_grouping")}
    mappings["parsed_graph"]="parsed-selling-points.json"
    profile.update({name:str(CODE/"configs/sku-profile"/file) for name,file in mappings.items()})
    category = read(absolute("category_options"))
    if category.get("profile_label_boundaries"):
        profile["label_boundaries"] = category["profile_label_boundaries"]
    profile_template = work/"profile-template.json"
    profile_path = work/"profile-config.json"
    write_state(profile_template,profile)
    parsed_bind = work/"parsed-bind.json"
    predecessors = deployment.get("previous_graphs", {})
    parsed_options = {"previous": predecessors["parsed"]} if "parsed" in predecessors else {}
    write_state(parsed_bind,dict(shared,publication="category",edition=deployment.get("analysis_edition", edition),
                                profiles=str(work/"profiles"),research=str(work/"research/市场研究.json"), **parsed_options))

    checks = dict(status="verified",brain_id=identity["expected_brain_id"],pages_missing_before=0,links_missing_before=0)
    stages = []

    def add(stage, script, args, files, outputs, parents=(), validate=None):
        stages.append(dict(name=stage,argv=[sys.executable,str(script),*map(str,args)],inputs=[str(script),*map(str,files)],
                           outputs=outputs,depends_on=list(parents),checks=validate or {}))

    add("scope",TOOLS/"scope.py",[scope_input],[scope_input,absolute("workbook"),inputs],
        ["fact-config.json","excel-scope.json"])
    add("core",TOOLS/"stages.py",["core",work/"fact-config.json",work/"core.jsonl"],[],["core.jsonl"],["scope"])
    add("prices",TOOLS/"stages.py",["prices",work/"fact-config.json",work/"core.jsonl",work/"prices.jsonl"],
        [],["prices.jsonl"],["core"])
    add("fact-package",TOOLS/"stages.py",["freeze",work/"fact-config.json",work/"core.jsonl",work/"prices.jsonl",work/"facts"],
        [],["facts/manifest.json","facts/nodes.jsonl","facts/edges.jsonl"],["prices","core"])
    add("fact-graph",TOOLS/"stages.py",["publish",work/"fact-config.json",work/"facts",work/"facts-verify.json"],
        [brain],["facts-verify.json"],["fact-package"],{"facts-verify.json":checks})
    options = absolute("category_options")
    research_options = work / "research-options.json"
    category = read(options)
    write_state(research_options, {key: category[key] for key in ("attribute_table", "sources", "model")})
    add("research",TOOLS/"research_stage.py",[research_input,work/"facts",work,research_options],[research_input,research_options],
        ["inventory.json","external-sources.json","industry-interpretation.json","field-dictionary.json","research/市场研究.json","research/逐款原文索引.jsonl"],
        ["fact-graph"])
    add("industry-graph",TOOLS/"graph_stage.py",["tools/industry_graph/industry.py",research_input,industry_bind,work/"industry-verify.json"],
        [industry_bind],["industry-verify.json"],["research"],{"industry-verify.json":checks})
    add("profile-config",Path(__file__),["bind-profile",profile_template,work/"excel-scope.json",profile_path],
        [profile_template],["profile-config.json"],["scope"])
    repair = ["--repair-model",deployment["profile_repair_model"]] if deployment.get("profile_repair_model") else []
    add("profiles",TOOLS/"profile_stage.py",[profile_path,work,*repair],
        [CODE/"tools/sku_profiles/model_api.py",CODE/"tools/sku_profiles/five_dimensions.py",
         CODE/"tools/sku_profiles/batch.py",CODE/"tools/sku_profiles/parameter_edges.py",CODE/"tools/sku_profiles/business_names.py",
         CODE/"tools/sku_profiles/repair_candidates.py",CODE/"tools/sku_profiles/audit.py"],
        ["profiles/运行清单.json","profiles/全量核验汇总.json"],
        ["industry-graph","profile-config"])
    add("parsed-graph",TOOLS/"graph_stage.py",["tools/parsed_graph/parsed.py",profile_path,parsed_bind,work/"parsed-verify.json"],
        [parsed_bind],["parsed-verify.json"],["profiles"],{"parsed-verify.json":checks})
    stages.extend(initial)
    plan = work/"pipeline.json"
    write_state(plan,dict(run_id=edition,workspace=str(work),stages=stages))
    deployment_binding = work/"runtime-deployment.json"
    write_state(deployment_binding, dict(
        coarse=coarse_runtime(path,deployment["coarse"]),
        previous_graphs=predecessors,
        previous_battlefield=deployment.get("previous_battlefield"),
        previous_competitors=deployment.get("previous_competitors", {}),
        profile_repair_model=deployment.get("profile_repair_model"),
    ))
    complete_plan(plan,profile_template,options,work/"claim-seed.json" if cold else absolute("claim_seed"),deployment_binding,parsed_bind)
    # Downstream commands refer to the materialized configuration. Planner metadata can use the template.
    config = read(plan)
    for stage in config["stages"]:
        stage["argv"] = [str(profile_path) if v == str(profile_template) and stage["name"] != "profile-config" else v
                         for v in stage["argv"]]
        stage["inputs"] = [str(profile_path) if v == str(profile_template) and stage["name"] != "profile-config" else v
                           for v in stage["inputs"]]
    write_state(plan,config)
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action",required=True)
    commands.add_parser("prepare").add_argument("deployment",type=Path)
    commands.add_parser("prepare-review").add_argument("deployment",type=Path)
    bind = commands.add_parser("bind-profile")
    for argument in ("template","scope","output"):
        bind.add_argument(argument,type=Path)
    args = parser.parse_args()
    if args.action in ("prepare","prepare-review"):
        print(prepare(args.deployment,review_only=args.action=="prepare-review"))
    else:
        bind_profile(args.template,args.scope,args.output)
