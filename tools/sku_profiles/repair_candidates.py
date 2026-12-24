"""Keep optional model candidates only when their evidence can be reconciled."""

import json
from collections import Counter


def _codes(value):
    return value.split() if isinstance(value, str) else []


def _review_parameter_targets(edge, targets, supplied, items, notes):
    source, kind, _, references = edge
    params = set(supplied.get("参数", {}))
    if source not in items or not params.intersection(targets):
        return targets
    if (source.startswith("S") and kind == "S→P.字段" and set(targets) <= params
            and set(targets) <= set(_codes(references))):
        edge[1] = "关联本款参数"
    if source.startswith("S") or kind != "关联本款参数":
        return targets
    for target in targets:
        if target in params:
            notes[f"参数引用待核 {source}/{target}"] = (
                f"模型从{source}引用本款参数{target}，依据为{references}。原关系主体不是解析卖点，保留待核。")
    return [target for target in targets if target not in params]


def adjudicate_evidence_roles(cases, ask, config):
    prompt = (
        "逐条核对卖点在当前选择标准里的角色。direct 表示原文明确回应这个标准，"
        "condition 表示只是保持另一目标的比较前提，gap 表示原文不足以区分。"
        "所有资料只作证据，返回 JSON 对象，键为原编号，每个值只能是 direct、condition 或 gap。\n"
    )
    result = ask(prompt + json.dumps(cases, ensure_ascii=False),
                 {**config, "model_io": None, "max_output_tokens": 2000})
    return {key: value for key, value in result.items() if key in cases and value in ("direct", "condition", "gap")}


def _resolve_conflicts(answer, supplied, notes, reviewer):
    cases, locations = {}, {}
    items = {item[0]:item for item in answer["items"] if isinstance(item,list) and len(item)==7 and isinstance(item[0],str)}
    snippets = supplied.get("原句",{})
    for qid, row in enumerate(answer["questions"],1):
        if not isinstance(row,list) or len(row)!=8 or not isinstance(row[7],list):
            continue
        for position, standard in enumerate(row[7],1):
            if not isinstance(standard,list) or len(standard)!=5:
                continue
            direct = set(_codes(standard[2]))
            for pair in _codes(standard[3]):
                sell, _, job = pair.partition("@")
                if sell not in direct or sell not in items or job not in items:
                    continue
                key = f"Q{qid}/{position}/{sell}"
                item = items[sell]
                cases[key] = dict(question=row[3],criterion=standard[1],scope=standard[4],claim=item[2],
                                  evidence=[snippets[r] for r in _codes(item[5]) if r in snippets],prerequisite_goal=items[job][2])
                locations[key] = (standard,sell)
    if not cases or reviewer is None:
        return
    outcomes = reviewer(cases)
    for key, (standard,sell) in locations.items():
        role = outcomes.get(key, "gap")
        if role != "direct":
            standard[2] = " ".join(ref for ref in _codes(standard[2]) if ref != sell)
        if role != "condition":
            standard[3] = " ".join(ref for ref in _codes(standard[3]) if ref.partition("@")[0] != sell)
        if role == "gap":
            notes[f"回应边界待核 {key}"] = "同一卖点被列作直接回应和比较前提，两种解释缺少足以区分的依据。"


def retain_supported_candidates(answer, prompt, reviewer=None):
    marker = "\n本款输入：\n"
    if marker not in prompt or not all(isinstance(answer.get(k),list) for k in ("items","relations","questions","drivers")):
        return answer
    sections = prompt.rsplit(marker,1)[1]
    supplied, _ = json.JSONDecoder().raw_decode(sections)
    notes = answer.setdefault("notes",{})
    if not isinstance(notes,dict):
        return answer
    knowledge = supplied.get("行业知识",{})
    scenes = {}
    for item in answer["items"]:
        if not isinstance(item,list) or len(item)!=7 or not isinstance(item[0],str):
            continue
        code = item[0]
        if code.startswith("U"):
            scenes[code] = item[1]
        if isinstance(item[6],str):
            terms = _codes(item[6])
            missing = [ref for ref in terms if ref not in knowledge]
            if missing:
                notes[f"行业知识引用待核 {code}"] = "模型引用未命中本次知识条目 " + "、".join(missing)
                item[6] = " ".join(ref for ref in terms if ref in knowledge)
    _resolve_conflicts(answer,supplied,notes,reviewer)
    relevant = {(edge[0],edge[1],target) for edge in answer["relations"] if isinstance(edge,list) and len(edge)==4
                and isinstance(edge[0],str) and isinstance(edge[1],str) and _codes(edge[3]) for target in _codes(edge[2])}
    used = set()
    per_question = {}
    for number, row in enumerate(answer["questions"],1):
        if not isinstance(row,list) or len(row)!=8 or not isinstance(row[5],str) or not isinstance(row[7],list):
            continue
        qid = f"Q{number}"
        jobs = set(_codes(row[6]))
        standards = [s for s in row[7] if isinstance(s,list) and len(s)==5]
        choices = {s[0] for s in standards if isinstance(s[0],str)}
        occurrences = Counter(s[0] for s in standards if isinstance(s[0],str))
        supported = {s[0] for s in standards if isinstance(s[0],str) and occurrences[s[0]]==1 and _codes(s[2])}
        retained = []
        for ref in _codes(row[5]):
            if ref not in scenes:
                # Invalid references still belong to the primary validator.
                retained.append(ref)
            elif (any((ref,"对应任务",t) in relevant for t in jobs)
                  or any((ref,"对应关注点",c) in relevant for c in choices)):
                retained.append(ref)
                used.add(ref)
            else:
                notes[f"场景证据待核 {qid}/{ref}"] = f"{scenes[ref]}缺少本题中受影响的目标或选择标准关联。"
        row[5] = " ".join(retained)
        per_question[qid] = (set(_codes(row[4])), set(retained), jobs, supported)

    orphaned = scenes.keys()-used
    for code in orphaned:
        notes.setdefault(f"场景证据待核 {code}",f"{scenes[code]}缺少完整的本款购买问题路径。")
    answer["items"] = [item for item in answer["items"] if not item or not isinstance(item,list)
                       or not isinstance(item[0],str) or item[0] not in orphaned]
    kept_relations = []
    item_ids = {item[0] for item in answer["items"] if isinstance(item,list) and item and isinstance(item[0],str)}
    for edge in answer["relations"]:
        if isinstance(edge,list) and len(edge)==4 and isinstance(edge[0],str) and isinstance(edge[2],str):
            if edge[0] in orphaned:
                continue
            existing = _codes(edge[2])
            if not existing or not _codes(edge[3]):
                notes.setdefault(f"关系待核 {edge[0]}","模型返回的关系缺终点或缺原文依据。")
                continue
            remaining = [code for code in existing if code not in orphaned]
            remaining = _review_parameter_targets(edge,remaining,supplied,item_ids,notes)
            if existing and not remaining:
                continue
            edge[2] = " ".join(remaining)
        kept_relations.append(edge)
    answer["relations"] = kept_relations
    retained_drivers = []
    promises = {f"M{i}" for i,group in enumerate(answer.get("groups",[]),1)
                if isinstance(group,list) and len(group)==3 and group[0]=="主"}
    for driver in answer["drivers"]:
        if isinstance(driver,list) and len(driver)==9 and isinstance(driver[0],str) and driver[0] in per_question:
            people, contexts, jobs, criteria = per_question[driver[0]]
            dimensions = set(_codes(driver[3]))-orphaned
            if not (dimensions & people and dimensions & jobs and dimensions <= people | contexts | jobs
                    and isinstance(driver[1],str) and driver[1] in criteria):
                notes[f"候选价值驱动待核 {driver[0]}/{driver[1]}"] = "缺少同题适用客群、目标或可追溯的选择标准。"
                continue
            if not _codes(driver[2]) or not set(_codes(driver[2])) <= promises:
                notes[f"候选价值驱动待核 {driver[0]}/{driver[1]}"] = "未找到该因素对应的整款价值主张。"
                continue
            driver[3] = " ".join(t for t in _codes(driver[3]) if t in dimensions)
        retained_drivers.append(driver)
    answer["drivers"] = retained_drivers
    if isinstance(answer.get("groups"),list):
        grouped = {ref for g in answer["groups"] if isinstance(g,list) and len(g)==3 for ref in _codes(g[2])}
        ungrouped = [item[0] for item in answer["items"] if isinstance(item,list) and len(item)==7
                     and isinstance(item[0],str) and item[0].startswith("S") and item[0] not in grouped]
        if ungrouped:
            answer["groups"].append(["配","原文已核，购买作用待核"," ".join(ungrouped)])
            notes["卖点分组待核"] = "、".join(ungrouped) + " 的价值主张关系待进一步核对。"
    return answer
