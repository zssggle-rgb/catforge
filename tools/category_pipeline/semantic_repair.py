"""Repair only SKU dimension assignments identified by independent business acceptance."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import digest, fingerprint, write_state
from semantic import canonical_evidence, deepseek, encode, material, read, run, validate


PROMPT = (
    "你要复核现有品类归属。请逐条阅读本行的购买任务、场景或选购标准、原句及类别定义和边界，"
    "尤其核对使用条件、作用对象和用户结果是否一致。没有适合的通用项时填空对象并说明原条目表达何意。"
    "仅表示技术、同一人群或属于同一大类的词不能作为归类依据。上次审阅是待查线索，仍逐条按输入判断。"
    "保留已有正确归属。直接引用编号原样使用本行 direct 中的键，禁止用比较前提。"
    "同一通用类的重复表述可以归到同一类，原条目都应保留。"
    '只输出 JSON 对象 {"assignments":[["编号",{"通用编码":["直接引用编号"]},"依据"]]}。'
)


def targets(feedback):
    repairs = defaultdict(list)
    for row in feedback.get("business", {}).get("flagged", []):
        if row["object"].startswith("sku/") and row["check"] == "维度与直接证据":
            repairs[row["object"].split("/", 1)[1]].append(row["reason"])
    for row in feedback.get("dimension_gaps", {}).get("unresolved", []):
        repairs[row["sku"]].append(f"{row['dimension']}/{row['item']} 原分类未形成有效结论")
    return dict(repairs)


def revise(sections, catalog, previous, notes, model, ask=deepseek):
    result = {}
    for dimension, records in sections.items():
        if not records:
            result[dimension] = {}
            continue
        rows = [dict(id=key, name=item[0], meaning=item[1], quotes=item[2], context=item[3],
                     direct=item[4], previous=previous[dimension][key]) for key, item in records.items()]
        pending = {item["id"]: item for item in rows}
        repaired = {}
        context = dict(dimension=dimension, groups=catalog[dimension], feedback=notes)
        for _ in range(4):
            answer = ask(PROMPT + "\n" + encode(dict(context, rows=list(pending.values()))), model)
            for choice in answer.get("assignments", []):
                if not isinstance(choice, list) or len(choice) != 3 or not isinstance(choice[0], str):
                    continue
                key, categories, reason = choice
                if (key not in pending or not isinstance(reason, str) or not reason.strip()
                        or not isinstance(categories, dict) or not all(
                            isinstance(refs, list) and all(isinstance(ref, str) for ref in refs)
                            for refs in categories.values())):
                    continue
                allowed = records[key][-1]
                if not allowed and dimension == "tasks" and len(categories) > 1:
                    continue
                resolved = {code:[canonical_evidence(ref, allowed) for ref in refs] for code, refs in categories.items()}
                try:
                    validate({dimension: {key: [resolved, reason]}}, {dimension: {key: records[key]}}, catalog)
                except (TypeError, ValueError, AttributeError):
                    continue
                repaired[key] = [resolved, reason]
                pending.pop(key)
            if not pending:
                break
        if pending:
            raise ValueError(f"复验未覆盖 {dimension} 的来源编号 {sorted(pending)}")
        result[dimension] = repaired
    validate(result, sections, catalog)
    return result


def repair(work, profile, feedback, model, ask=deepseek):
    scope = read(work / "scope-config.json")
    if feedback["run_id"] != scope["batch_version"]:
        raise ValueError("质检反馈与当前品类批次不同")
    selected = targets(feedback)
    pending = work / "semantic-verify.json"
    previous = read(pending)
    frozen = previous["decisions"]
    catalogue = read(work / "semantic-catalogues.json")["catalogues"]
    if not set(selected) <= frozen.keys():
        raise ValueError("质检反馈含当前 SKU 名单外条目")
    cache = work / "semantic-repairs"
    cache.mkdir(exist_ok=True)

    def revise_sku(item):
        sku, notes = item
        destination = work / "semantic" / (sku + ".json")
        original = read(destination)
        profile_path = work / profile["output"] / sku / "五维分析.json"
        if original["source"] != digest(profile_path) or digest(destination) != frozen[sku]:
            raise ValueError("修正反馈引用的归属与画像版本不符")
        sections, _ = material(read(profile_path))
        stamp = fingerprint([sku, original["source"], catalogue, notes, model, digest(Path(__file__))])
        cached = cache / (stamp + ".json")
        result = read(cached) if cached.is_file() else revise(sections, catalogue, original["result"], notes, model, ask)
        validate(result, sections, catalogue)
        write_state(cached, result)
        return sku, destination, dict(original, result=result)

    if selected:
        with ThreadPoolExecutor(max_workers=profile["scheduling"]["max_workers"]) as pool:
            staged = list(pool.map(revise_sku, sorted(selected.items())))
        for sku, path, corrected in staged:
            write_state(path, corrected)
            frozen[sku] = digest(path)
        write_state(pending, previous)
    return dict(status="verified", skus=sorted(selected), feedback=fingerprint(feedback))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "profiles", "options", "seed", "feedback"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    profile = read(args.profiles)
    model = read(args.options)["model"]
    run(args.workspace, profile, model, read(args.seed), ())
    result = repair(args.workspace, profile, read(args.feedback), model)
    write_state(args.workspace / "semantic-repair-verify.json", result)
