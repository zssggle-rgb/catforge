"""Bind category-specific scoring rules to the exact reviewed meanings of criterion codes."""
import argparse
import hashlib
import json
from pathlib import Path


def catalogue_binding(catalogue):
    groups = catalogue["groups"]
    meanings = sorted(({k:r[k] for k in ("code","name","definition","boundary")} for r in groups),
                      key=lambda r:r["code"])
    if (not meanings or len({r["code"] for r in meanings})!=len(meanings)
            or any(not isinstance(v,str) or not v.strip() for row in meanings for v in row.values())):
        raise ValueError("关注点目录缺少唯一编码、名称、定义或边界")
    canonical = json.dumps(meanings,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    return dict(project_id=catalogue["project_id"],category_code=catalogue["category_code"],
                semantics_sha256=hashlib.sha256(canonical).hexdigest())


def check_binding(config, catalogue):
    portfolio = config.get("decision_portfolio",{})
    used = (set(config.get("criterion_rules",{})) | set(config.get("criterion_attribute_checks", {}))
            | set(config.get("different_form",{}).get("criteria",[])))
    for key in ("criterion_quote_patterns","criterion_quote_exclusions","criterion_contexts"):
        used.update(portfolio.get(key,{}))
    used.update(portfolio.get("original_claim_criteria",{}).values())
    if config.get("policy") == "air_conditioner":
        special = config.get("special",{})
        used.update(special[k] for k in ("vent","air","sound") if k in special)
        for key in ("sleep_benefits","score_secondary_overlap"):
            used.update(special.get(key,[]))
    binding = config.get("criterion_binding")
    if not used and not binding and config.get("policy")!="air_conditioner":
        return
    if not binding or binding != catalogue_binding(catalogue):
        raise ValueError("竞品规则与当前关注点目录版本或业务含义不符，请核对已审目录再绑定")
    if used - {row["code"] for row in catalogue["groups"]}:
        raise ValueError("竞品规则引用了当前目录中不存在的关注点")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviewed_catalogue",type=Path)
    args = parser.parse_args()
    print(json.dumps(catalogue_binding(json.loads(args.reviewed_catalogue.read_bytes())),ensure_ascii=False,indent=2))
