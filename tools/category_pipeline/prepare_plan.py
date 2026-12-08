"""Prepare a portable runtime plan from a category configuration and a target binding."""

import argparse
import json
import sys
from pathlib import Path

from continue_plan import configure as complete_plan
from run import write_state
from stages import CODE

TOOLS = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def bind_profile(template, scope, output):
    profile = read(template)
    record = read(scope)
    profile["expected_count"] = len(record["anchors"]) + len(record["candidates"])
    write_state(output,profile)


def prepare(path):
    deployment = read(path)

    def absolute(name):
        return (path.parent / deployment[name]).resolve()

    work = absolute("workspace")
    work.mkdir(mode=0o700,parents=True,exist_ok=True)
    brain = absolute("target")
    identity = read(brain)
    edition = deployment["run_id"]
    inputs = absolute("fact_config")
    scope_input = work/"scope-config.json"
    write_state(scope_input,dict(fact_config=str(inputs),workbook=str(absolute("workbook")),
        home_sheet=deployment["home_sheet"],pool_sheet=deployment["pool_sheet"],batch_version=edition,
        target_name=identity["name"],output_fact_config=str(work/"fact-config.json"),
        output_scope=str(work/"excel-scope.json"),required_parameters=deployment.get("required_parameters",[])))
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
    profile_template = work/"profile-template.json"
    profile_path = work/"profile-config.json"
    write_state(profile_template,profile)
    parsed_bind = work/"parsed-bind.json"
    write_state(parsed_bind,dict(shared,publication="category",edition=edition,profiles=str(work/"profiles"),
                                research=str(work/"research/市场研究.json")))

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
        ["inventory.json","industry-interpretation.json","field-dictionary.json","research/市场研究.json","research/逐款原文索引.jsonl"],
        ["fact-graph"])
    add("industry-graph",TOOLS/"graph_stage.py",["tools/industry_graph/industry.py",research_input,industry_bind,work/"industry-verify.json"],
        [industry_bind],["industry-verify.json"],["research"],{"industry-verify.json":checks})
    add("profile-config",Path(__file__),["bind-profile",profile_template,work/"excel-scope.json",profile_path],
        [profile_template],["profile-config.json"],["scope"])
    repair = ["--repair-model",deployment["profile_repair_model"]] if deployment.get("profile_repair_model") else []
    add("profiles",TOOLS/"profile_stage.py",[profile_path,work,*repair],
        [CODE/"tools/sku_profiles/model_api.py",CODE/"tools/sku_profiles/five_dimensions.py"],
        ["profiles/运行清单.json","profiles/全量核验汇总.json"],
        ["industry-graph","profile-config"])
    add("parsed-graph",TOOLS/"graph_stage.py",["tools/parsed_graph/parsed.py",profile_path,parsed_bind,work/"parsed-verify.json"],
        [parsed_bind],["parsed-verify.json"],["profiles"],{"parsed-verify.json":checks})
    plan = work/"pipeline.json"
    write_state(plan,dict(run_id=edition,workspace=str(work),stages=stages))
    deployment_binding = work/"runtime-deployment.json"
    write_state(deployment_binding, dict(
        coarse={k:str((path.parent/val).resolve()) for k,val in deployment["coarse"].items()},
        previous_battlefield=deployment.get("previous_battlefield"),
        previous_competitors=deployment.get("previous_competitors", {}),
    ))
    complete_plan(plan,profile_template,options,absolute("claim_seed"),deployment_binding,parsed_bind)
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
    bind = commands.add_parser("bind-profile")
    for argument in ("template","scope","output"):
        bind.add_argument(argument,type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        print(prepare(args.deployment))
    else:
        bind_profile(args.template,args.scope,args.output)
