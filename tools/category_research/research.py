"""Dispatch one research-outline question at a time and publish a reproducible dossier."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECTIONS = {
    "market_segments": "行业怎样划分市场", "brand_classifications": "厂家怎样划分产品",
    "competitive_references": "外部资料实际比较的 SKU", "knowledge": "卖点、技术与参数",
    "observations": "市场规模、品牌份额与价格", "brand_assessments": "消费者怎样评价品牌",
    "decisions": "顾客在什么情境下做选择", "sku_examples": "回到本款原文核对",
}
STATUSES = ("已覆盖", "部分覆盖", "查过但缺证据", "不适用")
SUPPORT = {"field_review", "sample_checks", "sample_comparisons"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strings(obj, keys):
    require(isinstance(obj, dict), "应为对象")
    for key in keys.split():
        require(isinstance(obj.get(key), str) and obj[key].strip(), f"缺少文本字段 {key}")


def array(obj, key):
    require(isinstance(obj.get(key), list), f"{key} 应为列表")
    return obj[key]


def outline(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"\|\s*(\d+)\.\s*([^|]+)\|([^|]+)\|([^|]+)\|\s*", line)
        if match:
            number, title, question, method = [s.strip() for s in match.groups()]
            rows.append(dict(number=int(number), title=title, question=question, method=method))
    require(rows and [r["number"] for r in rows] == list(range(1, len(rows) + 1)), "提纲须有连续且唯一的题号")
    return rows


def initialize(config, manifest, inventory):
    settings = read(config)
    scope = settings["scope"].copy()
    strings(scope, "project_id category_code category_name version cutoff region channel period")
    date.fromisoformat(scope["cutoff"])
    facts = read(manifest)
    require(facts["category"] == scope["category_code"], "事实快照品类不符")
    strings(facts, "batch_key")
    catalogue = read(inventory)
    require(catalogue["snapshot"] == facts["batch_key"], "型号索引与事实快照不一致")
    identities = {k: [v["model"], v["brand"], v.get("sub_brand")] for k, v in catalogue["products"].items()}
    require(len(identities) == facts["nodes"]["sku"], "型号索引未覆盖事实名单")
    scope["snapshot"] = facts["batch_key"]
    scope["fact_nodes"] = facts["nodes"]
    skill = ROOT / settings["skill"]
    questions = outline(skill / "references/research-questions.md")
    guides = {name: hashlib.sha256((skill / name).read_bytes()).hexdigest()
              for name in ("SKILL.md", "references/research-questions.md", "references/research-output.md")}
    header = dict(scope=scope, skill=settings["skill"], guide_hashes=guides, questions=questions,
                  sku_index=identities, inventory_config=settings["inventory"])
    if settings.get("research_protocol") == 2:
        field_config = read(ROOT / settings["fact_config"])
        header.update(research_protocol=2, review_products=catalogue["products"],
                      review_fields=field_config["inputs"]["sku_attributes"]["parameter_fields"],
                      price_bands=catalogue["price_bands"])
    return dict(**header, run_id=digest(header), completed={})


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(path, text):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    os.replace(temp, path)


def next_task(state):
    for q in state["questions"]:
        if str(q["number"]) not in state["completed"]:
            sources = {s["id"]: s for row in state["completed"].values() for s in row["sources"]}
            return dict(run_id=state["run_id"], scope=state["scope"], skill=state["skill"],
                        existing_sources=[sources[k] for k in sorted(sources)], **q)
    return None


def model_key(name):
    return unicodedata.normalize("NFKC", name).casefold()


def inherit(state, previous, refresh, reason):
    """Carry reviewed receipts only across an explicitly scoped research revision."""
    require(previous["run_id"] != state["run_id"], "请使用新的研究版本号")
    require(bool(reason.strip()), "请说明本次复查原因")
    require(previous["guide_hashes"] == state["guide_hashes"], "提纲或研究方法已变化，请重新逐项调研")
    for key in ("project_id", "category_code", "region", "channel", "period", "snapshot"):
        require(previous["scope"][key] == state["scope"][key], "研究范围或快照已变化，请重新逐项调研")
    require(previous["sku_index"] == state["sku_index"] and previous["inventory_config"] == state["inventory_config"],
            "型号或统计分组已变化，请重新逐项调研")
    require(set(refresh) <= {q["number"] for q in state["questions"]} and refresh, "复查题号不在提纲内")
    revision = dict(previous_run=previous["run_id"], previous_version=previous["scope"]["version"],
                    previous_receipts=digest(previous["completed"]), refresh=sorted(set(refresh)), reason=reason)
    state["scope"]["revision"] = revision
    state["run_id"] = digest([state["run_id"], revision])
    for key, item in previous["completed"].items():
        if item["number"] not in refresh:
            carried = dict(item, run_id=state["run_id"], inherited_from=previous["run_id"])
            validate(carried, state)
            state["completed"][key] = carried


def validate(record, state):
    require(record["run_id"] == state["run_id"], "回执属于其他批次")
    number = record["number"]
    require(type(number) is int and 1 <= number <= len(state["questions"]), "提纲题号无效")
    strings(record, "summary status")
    status = record["status"]
    require(status in STATUSES, "未知核验状态")
    sources, findings, gaps = (array(record, k) for k in ("sources", "findings", "gaps"))
    require(all(isinstance(g, str) and g.strip() for g in gaps), "缺口应描述具体问题")
    require(bool(gaps) == (status != "已覆盖"), "状态与缺口不一致")
    require(bool(findings) == (status in STATUSES[:2]), "结果与覆盖状态不一致")
    require(sources or status == "不适用", "需要登记实际查过的来源")
    known, ids = {}, set()
    for other in state["completed"].values():
        if other["number"] != number:
            known.update({s["id"]: s for s in other["sources"]})
            ids.update(f["id"] for f in other["findings"])
    local = set()
    for source in sources:
        strings(source, "id title publisher location method period accessed")
        require(date.fromisoformat(source["accessed"]) <= date.fromisoformat(state["scope"]["cutoff"]), "来源超出研究截止日")
        key = source["id"]
        require(key not in local and known.get(key, source) == source, f"来源重复或定义冲突 {key}")
        local.add(key)
    for finding in findings:
        strings(finding, "id section title result use kind confidence review_status")
        key = finding["id"]
        sections = SECTIONS.keys() | SUPPORT if state.get("research_protocol") == 2 else SECTIONS
        require(key not in ids and finding["section"] in sections, f"记录重复或分区无效 {key}")
        ids.add(key)
        if "sku" in finding or finding["section"] == "sku_examples":
            require(finding.get("sku") in state["sku_index"], f"{key} 指向名单外 SKU")
        refs = array(finding, "evidence_refs")
        require(refs, f"{key} 缺证据")
        for ref in refs:
            strings(ref, "source_id locator")
            require(ref["source_id"] in local, f"{key} 来源未登记")
        if state.get("research_protocol") == 2:
            cited = {ref["source_id"] for ref in refs}
            internal = {s["id"] for s in sources if s["location"].startswith("fact-pack:")}
            section = finding["section"]
            if section in ("knowledge", "observations"):
                require(bool(cited - internal), f"{key} 只有名单统计或原字段，请归入数据核对")
            if section == "knowledge":
                require("observed_skus" not in finding and "raw_examples" not in finding,
                        "字段覆盖与枚举转入数据核对")
                if "aliases" in finding:
                    strings(finding, "term_scope comparison")
                    require(isinstance(finding["aliases"], list) and finding["aliases"]
                            and all(isinstance(a,str) and a.strip() for a in finding["aliases"]), "缺原词")
                    if finding.get("brands") or "benchmark" in finding:
                        validate_benchmark(finding.get("benchmark"), state)
            if section == "field_review":
                strings(finding, "field disposition")
                array(finding, "knowledge_ids")
            if section == "sample_comparisons":
                strings(finding, "scope_difference external_basis")
                require(cited & internal and cited - internal, "对照须同时引用行业资料和本批数据")
                if "band_id" in finding:
                    matches = [b for b in state["price_bands"] if b["id"] == finding["band_id"] and b["period"] == finding["sample"]["period"]]
                    require(matches == [finding["sample"]] and matches[0]["source_id"] in cited
                            and len(finding["external_shares_pct"]) == len(matches[0]["shares_pct"]), "价带对照与实算结果不符")
        if finding["section"] == "competitive_references":
            strings(finding, "compared_by purchase_question")
            models = array(finding, "models")
            require(len(models) == 2, "对标需要两款完整型号")
            for model in models:
                strings(model, "brand model match_status")
                require(model["match_status"] in ("本批已匹配", "本批未匹配"), "型号匹配状态无效")
                matches = [c for c, (name, brand, sub) in state["sku_index"].items()
                           if model_key(name) == model_key(model["model"]) and model["brand"] in (brand, sub)]
                if model["match_status"] == "本批已匹配":
                    require(matches == [model.get("sku")], "型号、品牌与本批 SKU 不唯一对应")
                else:
                    require(not matches and not model.get("sku"), "型号匹配状态与事实索引不符")
            require(len({(m["brand"], model_key(m["model"])) for m in models}) == 2, "对标型号重复")
            bound = [m["sku"] for m in models if m.get("sku")]
            require(len(bound) == len(set(bound)), "对标两端指向同一 SKU")


def validate_benchmark(benchmark, state):
    strings(benchmark, "axis basis")
    if benchmark.get("gap"):
        strings(benchmark, "gap")
        require(not benchmark.get("samples"), "待补的对照不能同时登记为已匹配")
        return
    samples = array(benchmark, "samples")
    require(len(samples) == 2, "品牌词功能对照需要两端")
    brands = []
    for sample in samples:
        product = state["review_products"].get(sample["sku"])
        require(product and product["model"] == sample["model"], "型号与对照原文不符")
        brand = product.get("sub_brand") or product["brand"]
        require(brand == sample["brand"], "品牌与对照原文不符")
        brands.append(brand)
        items = [s for s in product["statements"] if s["kind"] == "selling_point" and
                 (s["row_id"], s["slot"]) == (sample["row_id"], sample["slot"])]
        require(len(items) == 1 and items[0]["description"] == sample["quote"], "对照原文或位置不符")
        features = array(sample, "feature_specs")
        require(features and all(isinstance(v, str) and v.strip() and v in sample["quote"] for v in features),
                "底层配置或参数须摘自该端卖点原文")
        require(isinstance(sample.get("attributes"), dict), "需要该端的配置字段映射")
        for k, v in sample["attributes"].items():
            require(k in state["review_fields"] and product["parameters"].get(k) == v, "对照配置与本款不符")
    require(brands[0] != brands[1], "需要不同品牌的功能对照")


def record_one(path, response):
    with locked(path):
        state = read(path)
        validate(response, state)
        key = str(response["number"])
        previous = state["completed"].get(key)
        if previous == response:
            return
        require(previous is None, "已有不同回执，请使用新版研究批次")
        require(next_task(state)["number"] == response["number"], "请先完成前面的提纲项")
        state["completed"][key] = response
        save(path, dump(state))


def package(state):
    require(next_task(state) is None, "仍有尚未调研的题目")
    data = dict(scope=state["scope"], run_id=state["run_id"], schema_version=1,
                run_status="全部题目已调研", review_status="candidate", sources=[], coverage=[], open_questions=[])
    data.update({k: [] for k in SECTIONS})
    if state.get("research_protocol") == 2:
        data.update({k: [] for k in SUPPORT}, schema_version=2)
    sources = {}
    for q in state["questions"]:
        row = state["completed"][str(q["number"])]
        sources.update({s["id"]: s for s in row["sources"]})
        data["coverage"].append(dict(**q, status=row["status"], summary=row["summary"],
                                     inherited_from=row.get("inherited_from"),
                                     source_ids=[s["id"] for s in row["sources"]],
                                     result_ids=[f["id"] for f in row["findings"]], gaps=row["gaps"]))
        if state.get("research_protocol") == 2:
            data["coverage"][-1]["result_ids"] = [f["id"] for f in row["findings"]
                                                   if f["section"] not in {"sample_checks","field_review"}]
        for f in row["findings"]:
            data[f["section"]].append(dict(**f, topic=q["number"], category_code=data["scope"]["category_code"]))
        data["open_questions"].extend(dict(topic=q["number"], question=g) for g in row["gaps"])
    data["sources"] = list(sources.values())
    return data


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def markdown_table(header, rows):
    return "\n".join("| " + " | ".join(map(cell, row)) + " |" for row in [header, ["---"] * len(header), *rows])


def render(data):
    scope = data["scope"]
    heading = f'{scope["category_name"]}市场研究'
    intro = f'{scope["region"]} · {scope["channel"]} · 研究截止 {scope["cutoff"]} · {scope["period"]}'
    sources = {s["id"]: s for s in data["sources"]}
    def citation(key):
        loc = sources[key]["location"]
        return f"[{key}]({loc})" if loc.startswith("https://") else key
    cover = ["# " + heading + "｜提纲覆盖表", intro,
             markdown_table(["题", "调研项", "状态", "查到什么", "来源", "结果编号", "待解决的问题"],
                            [[r["number"], r["title"], r["status"], r["summary"],
                              "、".join(map(citation, r["source_ids"])), "、".join(r["result_ids"]),
                              "；".join(r["gaps"]) or "本题范围已核对"] for r in data["coverage"]])]
    report = ["# " + heading, intro, "## 产品经理摘要"]
    if data.get("schema_version") == 2:
        report.append("查一个厂家的宣传词时，从[品牌术语与跨品牌功能对照](品牌术语与跨品牌功能对照.md)进入。"
                      "常用参数的含义与选品方向见[卖点与配置释义](卖点与配置释义.md)。")
    for n in (4, 5, 6, 9, 10):
        row = next((r for r in data["coverage"] if r["number"] == n), None)
        if row:
            report.append(f'- **{row["title"]}**　{row["summary"]}　' + "、".join(map(citation, row["source_ids"])))
    sections = dict(SECTIONS)
    if data.get("schema_version") == 2:
        sections["sample_comparisons"] = "行业研究如何用于本批产品"
    for section, title in sections.items():
        report.append("## " + title)
        rows = []
        for f in data[section]:
            evidence = "；".join(citation(e["source_id"]) + " " + e["locator"] for e in f["evidence_refs"])
            meaning = f'{f["term_scope"]}。{f["result"]}' if f.get("term_scope") else f["result"]
            rows.append([f["id"] + " " + f["title"], meaning, f.get("comparison", f["use"]), evidence])
        report.append(markdown_table(["记录", "研究结果", "怎样用于本品类", "出处与定位"], rows) if rows else "本轮无已核实记录。")
        if section == "sample_comparisons":
            for f in data[section]:
                if "band_id" not in f:
                    continue
                band = f["sample"]
                edges = band["edges"]
                spans = [f"低于 {edges[0]}"] + [f"{a} 至不足 {b}" for a, b in zip(edges, edges[1:])] + [f"{edges[-1]} 及以上"]
                report.extend(["### " + f["title"], f["scope_difference"],
                               markdown_table(["成交价（元）", f["external_basis"], band["period"] + " 名单内销额占比"],
                                              [[s, f"{a}%", f"{b}%" if b is not None else "无销额"] for s,a,b in
                                               zip(spans, f["external_shares_pct"], band["shares_pct"])])])
        if section == "observations":
            for obs in data[section]:
                detail = obs.get("brands")
                required = {"brand", "sku_count", "units", "unit_share_pct", "amount", "amount_share_pct"}
                if isinstance(detail, list) and detail and all(isinstance(b, dict) and required <= b.keys() for b in detail):
                    report.append("### " + obs["title"] + "明细")
                    report.append(markdown_table(
                        ["品牌", "有成交型号", "销量（台）", "销量份额", "销额（元）", "销额份额"],
                        [[b["brand"], b["sku_count"], f'{Decimal(str(b["units"])).normalize():,f}',
                          f'{b["unit_share_pct"]:.2f}%', f'{Decimal(b["amount"]):,.2f}',
                          f'{b["amount_share_pct"]:.2f}%'] for b in detail]))
    report.extend(["## 待补证的问题", *[f'- 第 {g["topic"]} 项　{g["question"]}' for g in data["open_questions"]]])
    catalog = markdown_table(["编号", "来源", "发布者", "观察期间", "证据范围"],
                             [[citation(k), s["title"], s["publisher"], s["period"], s["method"]] for k, s in sources.items()])
    report.extend(["## 来源", catalog, f'事实快照 `{scope["snapshot"]}` · 研究版本 `{scope["version"]}`'])
    cover.extend(["## 来源", catalog])
    return {"市场研究.md": "\n\n".join(report) + "\n", "提纲覆盖表.md": "\n\n".join(cover) + "\n",
            "市场研究.json": dump(data)}


def publish(state, out):
    data = package(state)
    files = render(data)
    if state.get("research_protocol") == 2:
        from source_review import supplements
        files.update(supplements(state, data))
    out.parent.mkdir(parents=True, exist_ok=True)
    with locked(out):
        if out.exists():
            require(all((out / k).is_file() and (out / k).read_text(encoding="utf-8") == v
                        for k, v in files.items()), "目标已有不同研究版本")
            return
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            staging = Path(tmp) / "report"
            staging.mkdir()
            for k, v in files.items():
                (staging / k).write_text(v, encoding="utf-8")
            staging.rename(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    init = sub.add_parser("init")
    init.add_argument("--config", required=True, type=Path)
    init.add_argument("--manifest", required=True, type=Path)
    init.add_argument("--inventory", required=True, type=Path)
    init.add_argument("--previous", type=Path)
    init.add_argument("--refresh", type=int, nargs="+")
    init.add_argument("--reason")
    sub.add_parser("next")
    rec = sub.add_parser("record")
    rec.add_argument("receipt", type=Path)
    run = sub.add_parser("run")
    run.add_argument("--timeout", type=int, default=600)
    run.add_argument("--worker", nargs=argparse.REMAINDER, required=True)
    pub = sub.add_parser("report")
    pub.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    path = args.state
    if args.action == "init":
        state = initialize(args.config, args.manifest, args.inventory)
        if args.previous or args.refresh or args.reason:
            require(args.previous and args.refresh and args.reason, "续版需要 previous、refresh 和 reason")
            inherit(state, read(args.previous), args.refresh, args.reason)
        with locked(path):
            if path.exists():
                require(state["run_id"] == read(path)["run_id"], "输入已变更，请用新批次路径")
            else:
                save(path, dump(state))
    elif args.action == "record":
        record_one(path, read(args.receipt))
    elif args.action == "report":
        publish(read(path), args.out)
    elif args.action == "run":
        require(args.worker and args.timeout > 0, "需要有效的执行器及超时秒数")
        while task := next_task(read(path)):
            response = subprocess.run(args.worker, input=dump(task), text=True, stdout=subprocess.PIPE,
                                      check=True, timeout=args.timeout)
            record = json.loads(response.stdout)
            require(record.get("number") == task["number"], "执行器返回了其他题目")
            record_one(path, record)
    if args.action != "report":
        print(dump(next_task(read(path))))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"研究调度失败：{exc}") from None
