"""Describe the daily facts and the separate factory reviews. Never grant approval."""
from typing import TypedDict

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import configuration


class CategoryWork(TypedDict):
    project_id: str
    category_code: str
    version: str
    previous: str
    evidence_id: str
    through: str
    facts: list[str]
    weeks: list[str]
    blockers: list[str]
    profile_checks: dict[str, list[str]] | None
    expert_check: list[str]


def plan(reports):
    categories: dict[str, CategoryWork] = {}
    for code, report in reports.items():
        facts = sorted({src for src, _ in report["daily"]})
        blockers = [k for k in ("semantic", "lost", "pending") if report[k]]
        if report["weekly"]:
            facts.append("weekly")
        checks = None
        if report.get("profiles_checked", True):
            checks = {}
            for sku, reasons in report["pending_profiles"].items():
                tasks = []
                if "eligibility" in reasons:
                    tasks.append("check_grant_and_existing_profile")
                if "attributes" in reasons:
                    tasks.append("parameters_and_market")
                if "positioning" in reasons:
                    tasks.append("positioning_and_audience")
                if "manufacturer" in reasons:
                    tasks.append("claims_and_support")
                checks[sku] = tasks or ["review"]
        categories[code] = CategoryWork(
            project_id=configuration(code).project, category_code=code, version=report["previous"],
            previous=report["previous"], evidence_id=hash_of(report), through=report["through"],
            facts=facts, weeks=report.get("changed_weeks", []), blockers=blockers,
            profile_checks=checks,
            expert_check=(["markets", "purposes", "peers", "reverse", "roles", "comparisons", "snapshot"]
                          if report["weekly"] else []))
    return dict(schema="routine-plan/v1", review_status="pending", publishable=False,
                blocked=any(c["blockers"] for c in categories.values()), categories=categories)
