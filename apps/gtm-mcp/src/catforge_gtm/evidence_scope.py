"""Read the factory's pinned permissions. A missing scope uses the legacy reader."""
from .catalog import require


def scope_for(meta):
    if "evidence_scope" not in meta:
        return None
    rule = meta["evidence_scope"]
    require(isinstance(rule, dict) and rule.get("version") == 1 and
            rule.get("source") == meta.get("source") and bool(meta.get("source"))
            and isinstance(rule.get("closed"), bool) and isinstance(rule.get("paths"), dict)
            and rule.get("sku") and all(isinstance(rule.get(k), list) for k in (
                "slots", "fields", "priority", "holds", "disputed", "compare_only", "background"))
            and not set(rule["priority"]).intersection(rule["compare_only"])
            and set(rule["disputed"]) <= set(rule["compare_only"]),
            "无效或混版证据范围")
    return rule


def available(meta):
    rule = scope_for(meta)
    if rule is None:
        return not set(meta["limits"]) & {"source_conflicts", "unresolved"}
    return not rule["closed"]


def restricted(meta):
    rule = scope_for(meta)
    if rule is None:
        return bool(set(meta["limits"]) & {"source_conflicts", "disagreement", "removed_support"})
    return rule["closed"]


def bind(profile, meta):
    rule = scope_for(meta)
    if rule is None:
        return profile
    require(profile["source_sha256"] == rule["source"] and profile["identity"]["sku"] == rule["sku"]
            and set(rule["priority"]) <= profile["reasons"].keys(), "价值资料与限制范围不一致")
    if profile.get("evidence_scope") is rule:
        return profile
    reasons = {h: dict(v, role="重要") if v["role"] == "核心" and h not in rule["priority"] else v
               for h, v in profile["reasons"].items()}
    return dict(profile, reasons=reasons, evidence_scope=rule)


def permitted(profile, key, point, ref, matches):
    rule = profile.get("evidence_scope")
    if rule is None:
        return matches
    q = key.rsplit("/", 1)[-1]
    if (rule["closed"] or key != rule["sku"] + "/" + q or q in rule["holds"] or point in rule["holds"]
            or ref.split(".")[0] in rule["slots"]):
        return []
    allowed = rule["paths"].get(q, {}).get(point, {}).get(ref, ())
    return [h for h in matches if h in allowed and h not in rule["holds"]]


def intact(rule, key, point):
    return not rule or (point not in rule["background"] and key.rsplit("/", 1)[-1] not in rule["background"])
