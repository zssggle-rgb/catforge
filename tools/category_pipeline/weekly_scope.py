"""Keep factory-only market observations outside the service's grant."""
from dataclasses import replace
from pathlib import Path

from tools.metric_graph.sources import configuration, identities, read_extract, week
from tools.metric_graph.weekly import observations
from intake import read, require
from run import digest
from weekly_inputs import pinned
from weekly_replay import extend, indexed, partition


def visible(factory, allowed, excluded):
    require(set(factory) == (set(allowed) | set(excluded)) and not set(allowed).intersection(excluded),
            "工厂名单或授权范围变化")
    return set(allowed)


def match_identity(approved, factory):
    # Approved material and the signed expert profile may point to different attribute rows.
    # Never refresh parameters from these records. All identity fields must still match.
    for sku, row in approved.items():
        require(row["status"] == "matched" and sku in factory and factory[sku]["status"] == "matched"
                and dict(row, attribute_evidence=factory[sku]["attribute_evidence"]) == factory[sku],
                "身份、名单或归属变化")


def scoped(plan, roster):
    ref = plan["categories"][plan["category_code"]]["release"]
    release = pinned(ref)
    service = read(Path(ref["path"]).with_name("metric-weekly.json"), release["metric_weekly_sha256"])
    codes = visible(roster, {r["model_code"] for r in service["roster"]}, plan["anchor"].get("factory_only", []))
    require({k for k in codes if roster[k]["own"]} == set(release["grant"]["own"])
            and {k for k in codes if not roster[k]["own"]} == set(release["grant"]["competitors"]),
            "授权身份变化")
    return codes, [n["data"] for n in service["nodes"]]


def support_path(plan, sha):
    return Path(plan["checkpoint"]["path"]).parent / ("expert-support-" + sha + ".json")


def prior_rows(plan, active, rows, roster):
    pin = active["assets"]["raw_metrics"]["files"].get("factory_weekly")
    if pin:
        require(plan["anchor"].get("factory_only") and len(pin) == 64 and pin.isalnum(), "未授权的额外范围")
        data = read(support_path(plan, pin), pin)
        require(data["category_code"] == plan["category_code"] and data["scope"] == active["scope"]
                and data["weeks"] == active["periods"]["weeks"], "市场底稿错版")
        rows = data["weekly"]
    require(len(rows) == active["coverage"]["weekly_rows"]
            and all(r["model_code"] in roster for r in rows), "整图成交覆盖不符")
    return rows


def refresh(plan, data, previous, mode):
    code = plan["category_code"]
    cfg = configuration(code)
    cert = pinned(plan["categories"][code]["metric"])
    approved = Path(pinned(plan["checkpoint"])[code]["input"]) / "input.jsonl"
    raw = read_extract(approved, cfg)
    require(raw.digest == cert["input_sha256"] and raw.weeks == cert["weeks"], "成交提取和证书不符")
    roster = data["roster"]
    allowed, rows = scoped(plan, roster)
    require(identities(raw).keys() == allowed, "正式原始名单不符")
    match_identity(identities(raw), roster)
    if plan["anchor"].get("factory_only"):
        # Source is the same Saturday extraction, never a second or later read.
        capture = plan["capture"]
        folder = Path(pinned(plan["result"])["parent"])
        require(Path(capture["path"]) == folder / code / "raw" and folder.parent == approved.parents[2]
                and digest(folder / code / "raw") == capture["sha256"], "缺少同批完整市场快照")
        raw = read_extract(Path(capture["path"]), cfg)
        require(raw.weeks == cert["weeks"] and roster.keys() <= identities(raw).keys(), "完整快照错期或缺少原机型")
        raw = replace(raw, **{key: [r for r in getattr(raw, key) if r["model_code"] in roster]
                              for key in ("roster", "attributes", "retail", "controls")})
        match_identity(identities(raw), roster)
    market = data["config"]["market"]
    config = dict(data["config"], market=dict(market, periods=raw.weeks))
    incremental = mode == "incremental"
    earlier = market["periods"]
    appended = raw.weeks[len(earlier):]
    require(appended and raw.weeks[:len(earlier)] == earlier, "正式周序列变化")
    delta = partition(raw) if len(appended) == 1 else replace(
        raw, weeks=appended,
        retail=[r for r in raw.retail if week(r["dt_year"], r["dt_week"]) in appended],
        controls=[r for r in raw.controls if week(r["year"], r["week"]) in appended])
    nodes, ledger, stats = observations(cfg, delta if incremental else raw, roster)
    combined = (data["weekly"] if incremental else []) + [n["data"] for n in nodes]
    old = data["weekly"]
    for end in range(len(earlier) + 1, len(raw.weeks) + 1):
        target = raw.weeks[:end]
        current = [r for r in combined if r["period_label"] in target]
        extend(old, target[:-1], target, current, previous["markets"]["periods"]["channels"])
        old = current
    require(indexed([v for v in combined if v["model_code"] in allowed]) == indexed(rows), "服务授权成交不符")
    return dict(data, config=config, weekly=[dict(sorted(r.items())) for r in combined]), ledger, stats
