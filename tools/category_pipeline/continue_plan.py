"""Wire the shared downstream stages onto an already prepared category run."""

import argparse
import json
import sys
from pathlib import Path

from run import write_state

TOOLS = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def configure(plan_path, profile_path, category_options, seed, deployment, parsed_bindings):
    plan = read(plan_path)
    work = (plan_path.parent / plan["workspace"]).resolve()
    target = read(deployment)
    graph = {k:read(parsed_bindings)[k] for k in ("facts","packages","edition","target","expected_target_name")}
    options = read(category_options)
    cfg = read(profile_path)
    options.update(graph=graph, workers=cfg["scheduling"]["max_workers"])
    options["coarse"] = target["coarse"]
    bundle = work / "downstream-options.json"
    write_state(bundle,options)
    audience_options = work / "dimension-graph-options.json"
    write_state(audience_options,graph)
    stages = {s["name"]:s for s in plan["stages"]}
    identity = read(Path(graph["target"]))["expected_brain_id"]
    verification = dict(status="verified",brain_id=identity,pages_missing_before=0,links_missing_before=0)

    def add(name, entry, arguments, files, outputs, parents, checks=None):
        script = TOOLS / entry
        stages[name] = dict(name=name,argv=[sys.executable,str(script),*map(str,arguments)],
                            inputs=[str(script),*map(str,files)],outputs=outputs,depends_on=parents,checks=checks or {})

    checks = {"semantic-verify.json":{"skus":cfg["expected_count"]}} if "expected_count" in cfg else None
    add("semantic","semantic.py",[work,profile_path,category_options,seed],[profile_path,category_options,seed],
        ["semantic-verify.json","semantic-catalogues.json"],["parsed-graph"],checks)
    add("common-claims","project_claims.py",[work,profile_path,bundle,seed],[profile_path,bundle,seed],
        ["claims-verify.json","claims-review/核对.json"],["parsed-graph"],{"claims-verify.json":verification})
    parent = "semantic"
    for dim in ("audiences","scenes","tasks","criteria"):
        verify = f"{dim}-verify.json"
        add(dim,"project_dimensions.py",[dim,work,profile_path,audience_options],[profile_path,audience_options],
            [verify,f"{dim}-reviews/{graph['edition']}/核对.json",f"{dim}-catalogue.json"],
            [parent],{verify:verification})
        parent = dim
    add("battle","project_market.py",["battle",work,profile_path,bundle],[profile_path,bundle],
        ["battle-verify.json","market-criteria.json",f"battle-reviews/{graph['edition']}/核对.json"],
        ["criteria","common-claims","industry-graph"],{"battle-verify.json":verification})
    add("competitors","project_market.py",["competition",work,profile_path,bundle],[profile_path,bundle,"excel-scope.json"],
        ["competitors-verify.json"],["battle"],{"competitors-verify.json":{"status":"verified"}})
    plan["stages"] = list(stages.values())
    write_state(plan_path,plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan_path","profile_path","category_options","seed","deployment","parsed_bindings"):
        parser.add_argument(name,type=Path)
    configure(**vars(parser.parse_args()))
