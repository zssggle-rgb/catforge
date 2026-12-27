"""Read-only consolidation of admission, specification and published graph findings."""
from collections import Counter
import csv
import fcntl
import os
from pathlib import Path
import sys
import tempfile
from typing import TypedDict

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require
from .admission import norm, own_brands
from .engine import digest, write
from .sources import read


class Issue(TypedDict):
    category_code: str
    sku: str
    brand: str
    model: str
    own: bool | None
    field: str
    action: str
    observations: list[str]
    evidence: list[str]
    state: str


def _checked(pin):
    path = Path(pin["path"])
    require(digest(path) == pin["sha256"], "Review artifact changed")
    return read(path)


def graph_evidence(spec):
    """Read only verified published packs, not the builder's pending decisions."""
    index = _checked(spec["registry"])
    seen = set()
    for row in index["entries"]:
        code = row["category_code"]
        checks = spec["categories"][code]
        pack = _checked(row["pack"])
        require(code not in seen and checks["pack"] == row["pack"]["sha256"]
                and checks["version"] == row["edition"] == pack["edition"]
                and pack["category_code"] == code and pack["project_id"] == spec["project_id"],
                "Mixed specification and graph editions")
        seen.add(code)
        source = Path(row["pack"]["path"]).with_name("basis.json")
        profiles = _checked(dict(path=source, sha256=pack["files"]["basis.json"]))["profiles"]
        for sku, item in profiles.items():
            for ref in item["conflicts"]:
                field, slot = ref["field"], ref["slot"]
                value = item["parameters"].get(field, {})
                claim = item["sources"].get(slot, {})
                text = " ".join(str(claim[k]) for k in ("title", "description") if claim.get(k))
                raw = value.get("raw")
                detail = f"登记 {raw if raw not in ('', None) else '待查'}，{slot} {text or '原文待查'}"
                evidence = [ref["evidence_id"]]
                if value.get("evidence_id"):
                    evidence.append(value["evidence_id"])
                yield code, sku, field.removeprefix("P."), detail, evidence
    require(seen == spec["categories"].keys(), "Missing review categories")


def collect(roster, decisions, spec, *, previous=None):
    """Build one worklist per batch. A lost observation is not an automatic resolution."""
    project, = {row["project_id"] for row in roster}
    require(spec["project_id"] == project and spec["schema"] == "daily-spec-review-v1",
            "Wrong review source")
    members = {r["model_code"]: r for r in roster}
    brands = own_brands(roster)
    require(len(members) == len(roster) == spec["stats"]["scanned"], "Review scope changed")
    require(Counter(r["category_code"] for r in roster) ==
            {c: r["roster"] for c, r in spec["categories"].items()}, "Review category scope changed")
    prior = previous or {}
    if previous is not None:
        require(prior["project_id"] == project and prior["schema"] == "base-review-v1", "Wrong review history")
    old = prior.get("fingerprints", {})
    issues: dict[str, Issue] = {}

    def add(code, sku, field, action, details, evidence):
        if sku in members:
            row = members[sku]
            brand, model = row["brand_name"], row["model_name"]
            own = row["own"] or norm(brand) in brands
        else:
            row = decisions[sku]
            brand, model, own = row["brand"], row["model"], row["own"]
        require(row["category_code"] == code, "Wrong review category")
        key = hash_of([project, code, sku, field, action])
        item = issues.setdefault(key, Issue(category_code=code, sku=sku, brand=brand, model=model,
                                own=own, field=field, action=action, observations=[], evidence=[], state=""))
        item["observations"] = sorted(set(item["observations"]).union(details))
        item["evidence"] = sorted(set(item["evidence"]).union(evidence))

    for k, r in members.items():
        if not r["own"] and norm(r["brand_name"]) in brands:
            add(r["category_code"], k, "own", "同步本品标记", ["池内标为竞品，品牌在本品范围内"], ["sku_pool:" + k])
    for k, d in decisions.items():
        if k in members:
            continue
        for reason in d["reasons"]:
            refs = ["model_point_comparison:" + str(d["source_row"])] if d["source_row"] else []
            details = []
            for value in d["observations"].get(reason, []):
                if value.startswith("报价行 "):
                    refs.extend(value[4:].split("、"))
                else:
                    details.append(value)
            add(d["category_code"], k, reason, "入池前检查", details, refs + [d["evidence_id"]])
    for code, group in spec["categories"].items():
        for k, cause in group["skipped"].items():
            add(code, k, cause, "补源数据", [], ["sku_pool:" + k])
        for k, data in group["review"].items():
            if data["action"] != "review":
                add(code, k, data["action"], "重查旧核验依据", ["先比对原资料和当前图，失效结论不可直接沿用"],
                    [f"model_point_comparison:{data['row_id']}"])
                continue
            for f in data["findings"]:
                if f["context"] in ("basis", "description", "component_or_series"):
                    continue
                detail = f"登记 {f['registered']}，{f['slot']} 提及 {f['mentioned']} {f['unit']}"
                add(code, k, f["field"], "检查登记与卖点", [detail], [f["evidence_id"]])
    for code, k, field, detail, refs in graph_evidence(spec):
        add(code, k, field, "检查登记与卖点", [detail], refs)
    fingerprints = {}
    for key, issue in issues.items():
        fingerprint = hash_of([issue["brand"], issue["model"], issue["own"], issue["observations"]])
        fingerprints[key] = fingerprint
        issue["state"] = "首次" if previous is None else (
            "新增" if key not in old else "变化" if old[key] != fingerprint else "持续")
    ordered = sorted(issues.values(), key=lambda i: (i["action"], i["category_code"], i["sku"], i["field"]))
    absent, closed = [], []
    for row in prior.get("issues", []) + prior.get("not_observed", []):
        if hash_of([project, row["category_code"], row["sku"], row["field"], row["action"]]) in fingerprints:
            continue
        sku = row["sku"]
        resolved = sku in members and (
            row["action"] == "入池前检查" or (row["action"] == "同步本品标记" and members[sku]["own"]))
        (closed if resolved else absent).append(row)
    return dict(schema="base-review-v1", project_id=project, registry=spec["registry"]["sha256"],
                review_status="candidate", source=spec["source_digest"], issues=ordered, fingerprints=fingerprints,
                not_observed=absent, closed=closed,
                counts=dict(Counter(i["state"] for i in ordered)))


FIELDS = dict(b15="容积", conpacity="主规格", volume="容量", wind_value="风量", prod_class="产品类型",
              energy_level="能效", product_style="产品类型", temperature_control="温控方式", ice_maker="制冰机",
              compressor="压缩机", screen_refresh_rate="刷新率", drying="烘干", panel_material="面板材质",
              refrigeration_method="制冷方式", color="颜色", wifi="无线联网", is_frequency="变频",
              refrigerator_type="冰箱类型", tem_control="温控", control_mode="控制方式", heating_method="加热方式",
              refrigeration="制冷", washing_type="洗涤类型", online_month="上市月", online_week="上市周",
              product_type="产品类型", wifi_control="无线控制", intelligent_function="智能功能",
              smart_system="智能系统", prod_size="尺寸", own="本品身份", recheck_graph="核验依据与图谱版本",
              no_source_row="缺配置或厂家资料", height="高度", width="宽度", thickness="厚度",
              noise="噪声", max_pressure="最大静压")


def export(report, folder, categories):
    """Preserve the machine-readable audit and a spreadsheet-compatible review queue."""
    def safe(s):
        text = " ".join(str(s).split())
        return "'" + text if text.startswith(("=", "+", "-", "@")) else text

    folder.mkdir(parents=True, exist_ok=False)
    write(folder / "base-review.json", report)
    with (folder / "base-review.csv").open("x", newline="", encoding="utf-8-sig") as stream:
        out = csv.writer(stream)
        out.writerow(["本次状态", "处理事项", "品类", "SKU", "品牌", "型号", "按品牌归属", "字段或原因",
                      "登记值和对照证据", "证据编号", "图谱清单摘要", "报价截止日", "成交截止周"])
        for group, state in [(report["issues"], None), (report["not_observed"], "本轮未见，待确认关闭"),
                             (report["closed"], "已解决")]:
            for r in group:
                prefix = "缺关键配置 " if r["field"].startswith("缺关键配置 ") else ""
                field = r["field"].removeprefix(prefix)
                role = "资料不足" if r["own"] is None else ("本品" if r["own"] else "非本品")
                out.writerow(map(safe, [state or r["state"], r["action"], categories[r["category_code"]],
                                        r["sku"], r["brand"], r["model"], role, prefix + FIELDS.get(field, field),
                                        " / ".join(r["observations"]), " / ".join(r["evidence"]),
                                        report["registry"][:12], report.get("window", [""])[-1],
                                        report.get("through", "")]))


def daily(site):
    from .admission_source import pool
    from .expert_switch import pin, registry
    from .release import atomic

    state = Path(site["state"])
    with (state / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        require(not any(state.glob("*transaction.json")), "Unsettled refresh")
        intake = read(state / "admission-current.json")
        checks = read(state / "spec-review/current.json")
        source, spec = _checked(intake["source"]), _checked(checks["report"])
        members = pool(site)
        require(intake["registry"] == registry() == spec["registry"] and source["project_id"] == spec["project_id"]
                and hash_of(members) == intake["roster"], "Stale price, pool or specification snapshot")
        root = state / "base-review"
        root.mkdir(exist_ok=True)
        pointer = root / "current.json"
        prior = read(pointer) if pointer.exists() else None
        last = _checked(prior["report"]) if prior else None
        identity = hash_of([intake["source"], spec["source_digest"], spec["registry"], checks["report"]["sha256"]])
        if prior and prior["batch"] == identity:
            require(digest(prior["csv"]["path"]) == prior["csv"]["sha256"], "Changed review CSV")
            return prior
        report = collect(members, source["decisions"], spec, previous=last)
        report.update(version=intake["program"], through=source["through"], window=source["days"],
                      admission=intake["source"], specifications=checks["report"])
        folder = Path(tempfile.mkdtemp(dir=root, prefix=source["days"][-1] + "-")) / "result"
        export(report, folder, {r["category_code"]: r["category"] for r in members})
        receipt = dict(batch=identity, registry=spec["registry"], counts=report["counts"],
                       skus=len({i["sku"] for i in report["issues"]}), closed=len(report["closed"]),
                       not_observed=len(report["not_observed"]), report=pin(folder / "base-review.json"),
                       csv=pin(folder / "base-review.csv"))
        require(registry() == intake["registry"] and hash_of(pool(site)) == intake["roster"]
                and checks == read(state / "spec-review/current.json"), "Changed during review")
        atomic(pointer, receipt)
        return receipt


if __name__ == "__main__":
    os.umask(0o077)
    print(daily(read(sys.argv[1])))
