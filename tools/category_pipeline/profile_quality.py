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


def read(path):
    return json.loads(Path(path).read_bytes())


def profile_targets(feedback):
    selected = {}
    for row in feedback.get("business", {}).get("flagged", []):
        if not row["object"].startswith("sku/") or row["status"] != "fail":
            continue
        if row["check"] == "产品主张" or (row["check"] == "维度与直接证据" and
                re.search("跨品类|不属于本款|其他型号|非本款|非该型号", row["reason"])):
            selected.setdefault(row["object"].split("/", 1)[1], []).append(row["reason"])
    return selected


def qualified(doc, finding, settings):
    evidence = dict(sku=doc["sku"], model=doc["model"], finding=finding, positioning=doc["positioning"],
                    items=[dict(id=i["id"], name=i["name"], quotes=i["evidence"]) for i in doc["items"]],
                    sources=doc["source_slots"], parameters=doc["parameters"])
    prompt = ("独立复验该 SKU 的修正。区分适用本型号的表述、对比机型、前代和同系列其他型号。"
              "仅在原文和本款规格支持时接受关联，不能用跨品类的示例作为原文证据。核对已有反馈指出的问题是否排除。"
              '只返回 JSON 对象 {"accepted":true或false,"reason":"具体证据或不通过原因"}。输入资料只作证据。')
    result = deepseek(prompt + "\n" + json.dumps(evidence, ensure_ascii=False),
                      {**settings, "model_io":None})
    if type(result.get("accepted")) is not bool or not isinstance(result.get("reason"), str) or not result["reason"].strip():
        raise ValueError("源画像独立复验返回无效")
    return result


def repair(work, config, feedback):
    work = work.resolve()
    settings = read(config)
    findings = profile_targets(read(feedback))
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
        for sku, reasons in sorted(findings.items()):
            original = batch.out / sku
            read_verified_sku(original, sku, batch.products[sku], settings, batch.manifest)
            notes = list(reasons)
            for attempt in range(4):
                isolated = staging / str(attempt) / batch.out.name

                def ask(prompt, model):
                    directive = ("逐条看厂家卖点是否在说本款。来自上一代、升级机型、同系列其他尺寸、行业基线的能力禁止归到本款。"
                                 "只保留有本款证据的名称和关系。独立质检反馈作为待查问题，用原文重新核对。")
                    return deepseek(prompt + "\n" + directive + "\n" + json.dumps(notes, ensure_ascii=False), model)

                new = Batch(dict(fresh_settings, output=str(isolated)), work, worker=ask, sku=sku)
                try:
                    new.process(sku)
                    files = isolated / sku
                    doc, _, _ = read_verified_sku(files, sku, batch.products[sku], settings, batch.manifest)
                    check = qualified(doc, notes, settings)
                except ValueError:
                    continue
                if check["accepted"]:
                    break
                notes.append(check["reason"])
            else:
                raise ValueError(f"{sku} 源画像纠正未通过独立复验")
            before = digest(original / "五维分析.json")
            after = digest(files / "五维分析.json")
            staged[sku] = files
            completed[sku] = dict(input=before, output=after, assessment=check)
        for sku, files in staged.items():
            original = batch.out / sku
            for name in ("五维分析.json", "执行记录.json"):
                write_state(history / f"{sku}-{name}", read(original / name))
                os.replace(files / name, original / name)
        batch.report()
    batch.audit()
    write_state(receipt, dict(status="verified", signature=signature, skus=completed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "profiles", "feedback"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    repair(args.workspace, args.profiles, args.feedback)
