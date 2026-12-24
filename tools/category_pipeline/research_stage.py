"""Build research receipts from observed source text and the current fact package."""

import argparse
import html
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib import request

from run import fingerprint, write_state

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools/category_research"), str(ROOT / "tools/sku_profiles")]
from inventory import summarize
from model_api import deepseek
from research import SECTIONS, initialize, next_task, publish, read, record_one, save, dump


def source_text(text):
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", " ", text, flags=re.I | re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def collect(options, cache, accessed):
    if cache.is_file():
        return read(cache)
    results = {}
    for source in options["sources"]:
        sid = source["id"]
        if not source["url"].startswith("https://") or sid in results:
            raise ValueError("Research source needs a unique identity and HTTPS")
        metadata = dict(id=sid, title=source["title"], publisher=source["publisher"], location=source["url"],
                        period=source["period"], method="按来源正文核对", accessed=accessed)
        try:
            req = request.Request(source["url"], headers={"User-Agent": "Mozilla/5.0"})
            with request.urlopen(req, timeout=12) as response:
                if response.headers.get_content_type() not in ("text/html", "text/plain"):
                    raise ValueError("Source is not a text web page")
                raw = response.read(3_000_000)
                encoding = response.headers.get_content_charset() or "utf-8"
                text = source_text(raw.decode(encoding, errors="replace"))
            if len(text) < 200:
                raise ValueError("Insufficient source text")
            results[sid] = dict(metadata=metadata, text=text[:22000])
        except (ValueError, OSError) as exc:
            results[sid] = dict(metadata={**metadata, "method": "尝试读取，未取得可用正文"}, error=type(exc).__name__)
    write_state(cache, results)
    return results


def answer_question(task, corpus, rules, model, claim_text):
    materials = {key: value["text"] for key, value in corpus.items() if "text" in value}
    response = deepseek(rules + "\n按当前题目分析。只输出 JSON 对象 {summary,gaps,findings:[{section,title,result,use,source_id,quote,aliases,comparison}]}。"
                        "quote 必须从指定 source_id 的正文逐字摘录，最少12字。只写可以由引文复核的结论。无依据记缺口。"
                        "section 只能用 market_segments,brand_classifications,knowledge,observations,brand_assessments,decisions。"
                        "知识术语的 aliases 仅列原文确有的同义词。不用研究外部型号对照填充证据不足的结果。\n"
                        + json.dumps(dict(question=task, source_bodies=materials), ensure_ascii=False), model)
    findings, used = [], set()
    for item in response["findings"]:
        section, sid, quote = item["section"], item["source_id"], " ".join(item["quote"].split())
        if section not in SECTIONS or section in {"competitive_references", "sku_examples"}:
            continue
        if len(quote) < 12 or quote not in materials.get(sid, ""):
            continue
        rid = f"Q{task['number']:02d}-{len(findings)+1:02d}"
        row = dict(id=rid, section=section, title=item["title"], result=item["result"], use=item["use"], kind="外部资料",
                   confidence="候选", review_status="candidate", evidence_refs=[dict(source_id=sid, locator=quote)])
        if section == "knowledge":
            aliases = [v for v in item.get("aliases", []) if isinstance(v, str) and v and v.casefold() in claim_text]
            if aliases:
                row.update(aliases=list(dict.fromkeys(aliases)), term_scope="按外部资料描述及本款原文解释",
                           comparison=item.get("comparison") or item["use"])
        findings.append(row)
        used.add(sid)
    gaps = [str(gap) for gap in response["gaps"] if str(gap).strip()]
    if not findings:
        gaps.append("本题没有可从实际获取的来源正文逐字核对的证据")
    return dict(number=task["number"], run_id=task["run_id"], summary=response["summary"],
                status="部分覆盖" if findings and gaps else "已覆盖" if findings else "查过但缺证据",
                sources=[corpus[k]["metadata"] for k in sorted(used or corpus.keys())], findings=findings, gaps=gaps)


def field_audit(state, options, inventory, model):
    fields = state["review_fields"]
    examples = {field: sorted(inventory["field_counts"].get(field, {}))[:12] for field in fields}
    answer = deepseek("按字段代码及真实样例写业务注释 JSON {fields:{字段:{label,meaning,boundary,status}}}。每个字段一项，"
                      "无法从字段名和样例确认的含义写待核，不猜测单位、编码和技术实现。\n" +
                      json.dumps(dict(category=state["scope"]["category_name"], fields=examples), ensure_ascii=False), model)
    definitions = {}
    for key in fields:
        row = answer["fields"].get(key, {})
        definitions[key] = {name: row.get(name) or value for name, value in {
            "label":key, "meaning":"字段业务含义待核", "boundary":"保留原表值", "status":"待核"}.items()}
    version = options["scope"]["version"]
    return dict(project_id=options["scope"]["project_id"], category_code=options["scope"]["category_code"], version=version,
                source_table=options["attribute_table"], fields=definitions, basis="本批属性原值、字段命名与原厂资料",
                missing_policy="空值和未登记保留未知；字段观点需核对原值和来源。")


def run(config, facts, work, options):
    settings = read(config)
    inventory_file = work / "inventory.json"
    inventory = summarize(facts, settings["inventory"])
    write_state(inventory_file, inventory)
    state_file = work / "research-state.json"
    initial = initialize(config, facts / "manifest.json", inventory_file)
    if not state_file.is_file():
        save(state_file, dump(initial))
    state = read(state_file)
    if state["run_id"] != initial["run_id"]:
        raise ValueError("Research checkpoint uses different source inputs")
    actual_date = date.today().isoformat()
    sources = collect(options, work / "external-sources.json", min(actual_date, state["scope"]["cutoff"]))
    claims = "\n".join(" ".join(str(s.get(k) or "") for k in ("title", "description"))
                        for product in inventory["products"].values() for s in product["statements"] if s["kind"] == "selling_point").casefold()
    rules = (ROOT / settings["skill"] / "SKILL.md").read_text()
    dictionary_path = config.parent / settings["field_dictionary"]
    if not dictionary_path.is_file():
        dictionary = field_audit(state, {**settings, **options}, inventory, options["model"])
        write_state(dictionary_path, dictionary)
    definitions = read(dictionary_path)["fields"]
    while task := next_task(read(state_file)):
        row = answer_question(task, sources, rules, options["model"], claims)
        if task["number"] == len(initial["questions"]):
            source = dict(id="DATA", title="本批属性表", publisher="CatForge", location="fact-pack:" + state["scope"]["snapshot"],
                          period=state["scope"]["period"], accessed=min(actual_date,state["scope"]["cutoff"]), method="只读事实包对照")
            row["sources"].append(source)
            row["findings"].extend(dict(id="P-" + key, section="field_review", field=key, title=item["label"], result=item["meaning"],
                                         disposition=item["status"], knowledge_ids=[], use=item["boundary"], kind="本批字段",
                                         confidence="候选", review_status="candidate", evidence_refs=[dict(source_id="DATA", locator=key)])
                                   for key, item in definitions.items())
            row["status"] = "部分覆盖" if row["gaps"] else "已覆盖"
        record_one(state_file, row)
        print(f"research receipt {task['number']}: {row['status']}", flush=True)
    out = work / "research"
    publish(read(state_file), out)
    report = read(out / "市场研究.json")
    records = {}
    for section in SECTIONS:
        for row in report[section]:
            records[row["id"]] = dict(statements=[dict(key="meaning", origin="external",
                                                        sources=[r["source_id"] for r in row["evidence_refs"]])])
    result = dict(run_id=report["run_id"], research_sha256=fingerprint(report), edition=state["scope"]["version"],
                  previous=None, field_dictionary_version=read(dictionary_path)["version"], records=records, mentions=[])
    write_state(work / "industry-interpretation.json", result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("config", "facts", "work", "options"):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    run(args.config, args.facts, args.work, read(args.options))
