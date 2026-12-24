"""Build, publish, reconcile and query an approved category purchase-criterion graph."""

import argparse
import os
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from criterion_model import ROOT, TABLES, load_review, prepare, require
from criterion_lookup import query, reconcile
from common import activate, options, projection_config, read, read_archive
from publish import Brain, Target, canonical, connect_team, deliver, format_graph_code, load_config


def execute(action, config, bindings, package=None, **filters):
    require(action in ("build","publish","verify","query"),"未知操作")
    category,opt = options(config,bindings,"criterion_graph")
    fact_cfg = load_config(ROOT/category["fact_config"])[0]
    cfg = projection_config(fact_cfg,opt)
    scope = category["scope"]
    if package:
        _,_,manifest,p,directory = read_archive(scope,opt,cfg,package)
    else:
        _,_,manifest,p,directory = prepare(category,opt)
    require(manifest["approved_review_sha256"] == opt["approved_review_sha256"] and manifest["version"] == opt["edition"]
            and manifest["review_status"] == "approved", "关注点归档与获批版本不符")
    if action=="build":
        return dict(package=str(directory), **manifest)
    audit = read(directory/"review.json")
    locals_ = {p.by_id[uid] for uid in audit["standards"].values()}
    groups = {p.by_id[uid] for uid in audit["codes"].values()}
    indegree = Counter(b for _,b,_ in p.links)
    p.example = list(min(((a,b) for a,b,_ in p.links if a in locals_ and b in groups),
                         key=lambda pair:(indegree[pair[1]],pair)))

    def check_upstream(brain,client):
        for key,dep in manifest["upstream"].items():
            settings = read(opt[key+"_config"])
            settings["graph_code"] = format_graph_code(settings["graph_code"], dict(scope, scope_suffix=""))
            settings["graph_name"] = settings["graph_name"].format(**scope,scope_suffix="")
            current = activate(brain,client,SimpleNamespace(source=p.source,root=dep["entry"]),
                               projection_config(fact_cfg,settings),dep["manifest"],False)
            require(dep["manifest"]["graph"]==settings["graph_code"] and current["is_current"],
                    "关注点引用的上游图已换版 "+key)

    def after(brain,client,graph):
        result = {}
        if action=="verify":
            _,rows = load_review(opt["review"],opt["approved_review_sha256"],TABLES,())
            result = reconcile(brain,graph,audit,rows)
        state = activate(brain,client,graph,cfg,manifest,action=="publish")
        require(state["is_current"],"当前关注点图版本不符")
        return dict(state,**result)

    if action=="query":
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name==cfg["publish"]["expected_target_name"] and target.source==p.source,
                "关注点查询目标或来源不符")
        brain = Brain(target)
        require(brain.preflight()["action"]=="reuse","目标脑未就绪")
        client = connect_team(brain.endpoint,brain.handoff,target.expected_brain_id,target.source)
        check_upstream(brain,client)
        state = after(brain,client,p)
        return dict(state,brain_id=target.expected_brain_id,source=p.source,rows=query(brain,p,audit,**filters))
    receipt = deliver(action,cfg,manifest,p,opt.get("target"),after,before_verify=check_upstream)
    return dict(receipt,package=str(directory),evidence_counts=manifest["evidence_counts"])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("build","publish","verify","query"))
    for name in ("config","bindings","package"):
        parser.add_argument("--"+name,type=Path,required=name!="package")
    for name in ("sku","code","task","audience","scene","point","question","criterion"):
        parser.add_argument("--"+name)
    parser.add_argument("--sequence",type=int)
    parser.add_argument("--role",choices=("直接回应","比较前提","原直接边未采用"))
    try:
        print(canonical(execute(**vars(parser.parse_args()))))
    except (KeyError,ValueError,TypeError,RuntimeError,OSError) as exc:
        parser.exit(1,str(exc)+"\n")
