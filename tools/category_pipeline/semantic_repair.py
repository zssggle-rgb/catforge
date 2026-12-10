"""Repair only SKU dimension assignments identified by independent business acceptance."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import digest, fingerprint, write_state
from semantic import DIMENSIONS, canonical_evidence, classify, deepseek, encode, material, read, validate


PROMPT = (
    "你要复核现有品类归属。请逐条阅读本行的购买任务、场景或选购标准、原句及类别定义和边界，"
    "尤其核对使用条件、作用对象和用户结果是否一致。没有适合的通用项时填空对象并说明原条目表达何意。"
    "仅表示技术、同一人群或属于同一大类的词不能作为归类依据。上次审阅是待查线索，仍逐条按输入判断。"
    "保留已有正确归属。直接引用编号原样使用本行 direct 中的键，禁止用比较前提。"
    "max_categories 为 1 时，只选最能代表这条购买任务的一类，直接引用填空数组。"
    "如果不同目的并列且原文无法区分主次，填空对象并说明复合任务的不同目的；不要强行拆成多个无支撑归属。"
    "同一通用类的重复表述可以归到同一类，原条目都应保留。"
    '只输出 JSON 对象，例如 {"assignments":[["R001",{"TA01":["S1"]},"原句直接回应这项任务"],'
    '["R002",{},"该场景不在现有目录中"]]}。例子只展示格式，使用本批编号、类别编码和直接引用编号。'
)


def targets(feedback):
    repairs = defaultdict(list)
    for row in feedback.get("business", {}).get("flagged", []):
        if row["object"].startswith("sku/") and tunes_dimensions(row):
            repairs[row["object"].split("/", 1)[1]].append(row["reason"])
    for row in feedback.get("dimension_gaps", {}).get("unresolved", []):
        repairs[row["sku"]].append(f"{row['dimension']}/{row['item']} 原分类未形成有效结论")
    return dict(repairs)


def tunes_dimensions(row):
    return row["check"] == "维度与直接证据" or (row["check"] == "战场归属" and row.get("status") == "fail")


def revise(sections, catalog, previous, notes, model, ask=deepseek):
    result = {}
    for dimension, records in sections.items():
        if not records:
            result[dimension] = {}
            continue
        pending = {f"R{index:03}": dict(id=f"R{index:03}", identity=key, name=item[0], meaning=item[1],
                    quotes=item[2], context=item[3], direct=item[4], previous=previous[dimension][key],
                    max_categories=1 if dimension == "tasks" and not item[4] else None)
                   for index, (key, item) in enumerate(records.items(), 1)}
        repaired = {}
        context = dict(dimension=DIMENSIONS.get(dimension, dimension), groups=catalog[dimension], feedback=notes)
        names = {group.get("name"):group["code"] for group in catalog[dimension]}
        for attempt in range(4):
            batches = [list(pending)] if attempt < 2 else [[ref] for ref in pending]
            for batch in batches:
                inputs = dict(context, remaining=batch, rows=[pending[ref] for ref in batch])
                try:
                    answer = ask(PROMPT + "\n" + encode(inputs), model)
                except ValueError:
                    # Malformed JSON or a truncated response leaves these IDs for the next attempt.
                    continue
                if isinstance(answer.get("assignments"), list):
                    accept_rows(answer["assignments"], pending, repaired, records, names, dimension, catalog,
                                final=attempt == 3)
            if not pending:
                break
        for ref, row in list(pending.items()):
            fresh = {key:value for key,value in row.items() if key != "previous"}
            try:
                answer = ask(PROMPT + "\n" + encode(dict(dimension=context["dimension"], groups=context["groups"],
                                                           remaining=[ref], rows=[fresh])), model)
            except ValueError:
                continue
            if isinstance(answer.get("assignments"), list):
                accept_rows(answer["assignments"], pending, repaired, records, names, dimension, catalog, final=True)
        for row in pending.values():
            key = row["identity"]
            repaired[key] = [{}, f"待核。四次复验仍未取得有效归属，保留原条目 {key}。"]
        result[dimension] = repaired
    validate(result, sections, catalog)
    return result


def accept_rows(choices, pending, repaired, records, names, dimension, catalog, *, final=False):
    for choice in choices:
        if not isinstance(choice, list) or len(choice) != 3 or not isinstance(choice[0], str):
            continue
        ref, categories, reason = choice
        if (ref not in pending or not isinstance(reason, str) or not reason.strip()
                or not isinstance(categories, dict) or not all(
                    isinstance(refs, list) and all(isinstance(value, str) for value in refs)
                    for refs in categories.values())):
            continue
        key = pending[ref]["identity"]
        allowed = records[key][-1]
        resolved = {names.get(code, code):[canonical_evidence(value, allowed) for value in refs] if allowed else []
                    for code, refs in categories.items()}
        try:
            validate({dimension: {key: [resolved, reason]}}, {dimension: {key: records[key]}}, catalog)
        except (TypeError, ValueError, AttributeError):
            continue
        if not allowed and dimension == "tasks" and len(resolved) > 1:
            if not final:
                continue
            reason = "原任务同时涉及多个目的，未识别出一项优先目的，也缺少分别支撑的直接卖点关系。"
            resolved = {}
        repaired[key] = [resolved, reason]
        pending.pop(ref)


def repair(work, profile, feedback, model, ask=deepseek):
    scope = read(work / "scope-config.json")
    if feedback["run_id"] != scope["batch_version"]:
        raise ValueError("质检反馈与当前品类批次不同")
    selected = targets(feedback)
    flagged = {row["object"].split("/", 1)[1] for row in feedback.get("business", {}).get("flagged", [])
               if row["object"].startswith("sku/") and tunes_dimensions(row)}
    unresolved = defaultdict(set)
    for row in feedback.get("dimension_gaps", {}).get("unresolved", []):
        unresolved[row["sku"]].add((row["dimension"], row["item"]))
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
        current = original["result"]
        inputs = [sku, original["source"], catalogue, notes, model, current]
        stamp = fingerprint([*inputs, digest(Path(__file__))])
        cached = cache / (stamp + ".json")
        if cached.is_file():
            result = read(cached)
        else:
            touched = sections if sku in flagged else {
                dim:{key: row for key, row in rows.items() if (dim,key) in unresolved[sku]}
                for dim, rows in sections.items()
            }
            changed = revise(touched, catalogue, current, notes, model, ask)
            result = {dim:rows | changed[dim] for dim, rows in current.items()}
        validate(result, sections, catalogue)
        write_state(cached, result)
        return sku, destination, dict(original, result=result)

    staged = []
    if selected:
        with ThreadPoolExecutor(max_workers=profile["scheduling"]["max_workers"]) as pool:
            staged = list(pool.map(revise_sku, sorted(selected.items())))
        for sku, path, corrected in staged:
            write_state(path, corrected)
            frozen[sku] = digest(path)
        write_state(pending, previous)
    gaps = [dict(sku=sku, dimension=dimension, item=key) for sku, _, doc in staged
            for dimension, rows in doc["result"].items() for key, (_, reason) in rows.items()
            if reason.startswith("待核。四次")]
    return dict(status="verified", skus=sorted(selected), unresolved=gaps, feedback=fingerprint(feedback))


def update_changed_profiles(work, profile, model):
    out = work / "semantic"
    root = work / profile["output"]
    catalogue = read(work / "semantic-catalogues.json")["catalogues"]
    verified = work / "semantic-verify.json"
    state = read(verified)
    for sku in state["decisions"]:
        source = root / sku / "五维分析.json"
        dest = out / f"{sku}.json"
        if read(dest)["source"] != digest(source):
            classify(source, out, catalogue, model, ())
            state["decisions"][sku] = digest(dest)
    write_state(verified, state)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "profiles", "options", "seed", "feedback"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    profile = read(args.profiles)
    model = read(args.options)["model"]
    update_changed_profiles(args.workspace, profile, model)
    result = repair(args.workspace, profile, read(args.feedback), model)
    write_state(args.workspace / "semantic-repair-verify.json", result)
