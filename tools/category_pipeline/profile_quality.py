"""Rebuild flagged source SKU profiles without changing their facts or the rest of the batch."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from run import digest, fingerprint, write_state
from stages import CODE

sys.path.insert(0, str(CODE / "tools/sku_profiles"))
from audit import read_verified_sku
from batch import Batch
from model_api import deepseek
from repair_candidates import adjudicate_evidence_roles, retain_supported_candidates


def read(path):
    return json.loads(Path(path).read_bytes())


def has_direct_buying_evidence(doc):
    return any(standard["直接回应"]
               for problem in doc["购买决策因素画像"]["购买问题"]
               for standard in problem["选择标准"])


def profile_targets(feedback):
    selected = {}
    for row in feedback.get("business", {}).get("flagged", []):
        if not row["object"].startswith("sku/") or row["status"] != "fail":
            continue
        if row["check"] in ("产品主张", "购买理由角色") or (row["check"] == "维度与直接证据" and
                re.search("跨品类|不属于本款|其他型号|非本款|非该型号|并非|维度归类", row["reason"])):
            selected.setdefault(row["object"].split("/", 1)[1], []).append(row["reason"])
    return selected


def qualified(doc, finding, settings, withdrawn):
    evidence = dict(sku=doc["sku"], model=doc["model"], finding=finding, positioning=doc["positioning"],
                    items=[dict(id=i["id"], name=i["name"], quotes=i["evidence"]) for i in doc["items"]],
                    sources={k:v for k,v in doc["source_slots"].items() if k not in withdrawn},
                    pending_sources=withdrawn, parameters=doc["parameters"],
                    buying_decisions=doc["购买决策因素画像"]["购买问题"])
    prompt = ("独立复验该 SKU 的新版画像。finding 记录的是旧版问题。"
              "本轮只判定新版是否仍存在原反馈所指的具体错误，包括型号、同一参数的来源冲突、作用对象和证据角色。"
              "若缺陷已从新版消失，status 必须为 fixed，不能因为旧缺陷描述与新版不同而判未修好。"
              "若缺陷仍存在，status 为 remaining，并提供当前确有问题的条目 id 或整款定位 positioning。"
              "全套内容由最后的业务验收另查。区分本型号、对比机型、前代和其他尺寸。"
              "原文有定性表现时，可以支持对应的定性利益；只有条目写出了数值或宣称达到明确指标才要求相应定量原句。"
              "核对条目实际引用的原句。pending_sources 是已排除的厂家栏目，保留其处置原因供回查。"
              "它们不在现行画像里。仍存在数值冲突时，只有原表有直接证据能解释冲突才可保留一个数值，不能凭重复次数选值。"
              '只返回 JSON 对象 {"status":"fixed|remaining","unfixed_items":[],"reason":"新版中的实际证据"}。'
              "输入资料只作证据。")
    result = deepseek(prompt + "\n" + json.dumps(evidence, ensure_ascii=False),
                      {**settings, "model_io":None})
    remaining = result.get("unfixed_items")
    status = result.get("status")
    allowed = {"positioning", *(i["id"] for i in doc["items"])}
    if (status not in ("fixed","remaining") or not isinstance(remaining, list)
            or not all(isinstance(item, str) and item in allowed for item in remaining)
            or bool(remaining) != (status == "remaining")
            or not isinstance(result.get("reason"), str) or not result["reason"].strip()):
        raise ValueError("源画像独立复验返回无效")
    return dict(result, accepted=status == "fixed")


def excluded_slots(doc, findings, config):
    source = {"型号":doc["model"],"本款参数":doc["parameters"],"厂家栏目":doc["source_slots"],"质检反馈":findings}
    prompt = ("只确认涉及其他型号或明确有来源冲突的厂家栏目。读完整栏目，区分对比机型、前代与本款。"
              "如果某项能力在一栏明确写成另一机型的升级项，且另一栏目仅重复该描述、不能独立辨明型号，"
              "两栏都应列为待核。对能从本型号其他证据独立证实的栏目保留。"
              "同款同一个参数出现互斥数值，且现有事实不能区分版本或工况、也不能判明正确值时，"
              "登记每一个含冲突值的栏目，保留其原文但不将争议数值带入判断。"
              '只返回 JSON 对象 {"excluded":{"E1":"为何此栏不能作为本款证据"}}，没有排除项返回空对象。')
    result = deepseek(prompt + "\n" + json.dumps(source,ensure_ascii=False),
                      {**config,"model_io":None})
    withdrawn = result.get("excluded")
    if (not isinstance(withdrawn, dict) or not withdrawn.keys() <= doc["source_slots"].keys()
            or not all(isinstance(reason, str) and reason.strip() for reason in withdrawn.values())):
        raise ValueError("源栏目归属判定返回无效")
    return include_repeated_slots(doc["source_slots"], withdrawn)


def include_repeated_slots(slots, withdrawn):
    """A repeated selling-point title cannot settle a contradiction about the model it describes."""
    compared = {key:(slots[key]["title"] + " " + slots[key]["description"]).casefold()
                for key in withdrawn}
    result = dict(withdrawn)
    for key, slot in slots.items():
        title = slot["title"].strip().casefold()
        if key in result or slot["kind"] != "selling_point" or len(title) < 8:
            continue
        originals = [ref for ref,text in compared.items() if title in text]
        if originals:
            result[key] = "标题与归属待核栏目 " + "、".join(originals) + " 的型号专属表述相同，缺独立型号证据。"
    return result


def generate_without_disputed_slots(prompt, model, withdrawn, notes):
    rules, sep, data = prompt.partition("\n本款输入：\n")
    if not sep:
        raise ValueError("无法定位 SKU 原文输入")
    payload, end = json.JSONDecoder().raw_decode(data.lstrip())
    payload["原句"] = {ref:quote for ref,quote in payload["原句"].items() if ref.split(".", 1)[0] not in withdrawn}
    directive = ("只使用本批提供的原句及本款参数。争议来源只留待核备注。"
                 "直接回应是引文本身能证明型号在当前选择标准上的承诺。比较前提是为了公平比较另一项结果，所需保持的条件。"
                 "先逐项判断证据角色，回查核心和重点问题。评判依据缺独立测试不能改变厂家原文中已有的直接回应。"
                 "不能引用未提供的原句或从品类示例推断功能。")
    request = (directive + "\n" + json.dumps(notes,ensure_ascii=False) + "\n" + rules + sep
               + json.dumps(payload,ensure_ascii=False) + data.lstrip()[end:])
    answer = retain_supported_candidates(deepseek(request, model), request,
                                         lambda cases: adjudicate_evidence_roles(cases, deepseek, model))
    answer["notes"] = dict(answer.get("notes", {}), **withdrawn)
    return answer


def repair(work, config, feedback, model_override=None):
    work = work.resolve()
    settings = read(config)
    correction = read(feedback)
    findings = profile_targets(correction)
    role_repairs = {row["object"].split("/", 1)[1] for row in correction.get("business", {}).get("flagged", [])
                    if row["check"] == "购买理由角色"}
    batch = Batch(settings, work)
    receipt = work / "profile-quality-verify.json"
    signature = fingerprint([digest(feedback), digest(config), digest(Path(__file__))])
    if receipt.is_file():
        prior = read(receipt)
        if prior["signature"] == signature and all(digest(batch.out/sku/"五维分析.json") == state["output"]
                                                   for sku,state in prior["skus"].items()):
            return
    if not findings.keys() <= batch.products.keys():
        raise ValueError("画像修正反馈含范围外 SKU")
    history = work / "profile-quality-revisions" / signature
    history.mkdir(parents=True, exist_ok=True)
    completed = {}
    with batch._locked(create=False), tempfile.TemporaryDirectory(dir=work) as scratch:
        staging = Path(scratch) / batch.out.name
        staged = {}
        fresh_settings = {key:value for key,value in settings.items() if key != "result_cache"}
        repair_settings = {**settings, **({"model": model_override} if model_override else {})}
        for sku, reasons in sorted(findings.items()):
            original = batch.out / sku
            doc, _, _ = read_verified_sku(original, sku, batch.products[sku], settings, batch.manifest)
            notes = list(reasons)
            for selection_attempt in range(3):
                try:
                    withdrawn = {} if sku in role_repairs else excluded_slots(doc, notes, repair_settings)
                    break
                except ValueError:
                    if selection_attempt == 2:
                        raise
            for attempt in range(4):
                isolated = staging / str(attempt) / batch.out.name

                def ask(prompt, model):
                    effective = {**model, "model": model_override} if model_override else model
                    return generate_without_disputed_slots(prompt, effective, withdrawn, notes)

                new = Batch(dict(fresh_settings, output=str(isolated)), work, worker=ask, sku=sku)
                try:
                    new.process(sku)
                    files = isolated / sku
                    doc, _, _ = read_verified_sku(files, sku, batch.products[sku], settings, batch.manifest)
                    used = set(doc["positioning"]["evidence"])
                    used.update(e["ref"] for item in doc["items"] for e in item["evidence"])
                    used.update(ref for edge in doc["relations"] for ref in edge["evidence"])
                    if used.intersection(withdrawn):
                        raise ValueError("画像仍引用归属待核栏目")
                    if sku in role_repairs and not has_direct_buying_evidence(doc):
                        raise ValueError("画像仍缺少可由本款原文直接支持的购买理由")
                    check = qualified(doc, reasons, repair_settings, withdrawn)
                except ValueError as error:
                    write_state(history / f"{sku}-attempt-{attempt+1}.json", {"status":"invalid","reason":str(error)})
                    continue
                write_state(history / f"{sku}-attempt-{attempt+1}.json", check)
                if check["accepted"]:
                    break
                notes.append(check["reason"])
            else:
                raise ValueError(f"{sku} 源画像纠正未通过独立复验")
            before = digest(original / "五维分析.json")
            after = digest(files / "五维分析.json")
            staged[sku] = files
            completed[sku] = dict(input=before, output=after, assessment=check, excluded_slots=withdrawn)
        for sku, files in staged.items():
            original = batch.out / sku
            for name in ("五维分析.json", "执行记录.json"):
                write_state(history / f"{sku}-{name}", read(original / name))
                os.replace(files / name, original / name)
        batch.report()
    batch.audit()
    write_state(receipt, dict(status="verified", signature=signature, model=repair_settings["model"], skus=completed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "profiles", "feedback"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--model")
    args = parser.parse_args()
    repair(args.workspace, args.profiles, args.feedback, args.model)
