"""Evidence check from the manufacturer's columns and dimension table, independent of facts()."""

import re
from copy import deepcopy

from analysis import packed, require
from source_material import Material


def _positions(title, body):
    positions = []
    for field, text in (("title", title), ("description", body)):
        start = 0
        for value in re.split("[，。！？；\n]", text or ""):
            end = start + len(value)
            if value.strip():
                positions.append([field, start, end, value])
            start = end + 1
    return positions


def _reference(src: Material):
    """Only unambiguous facts shared by raw source and sealed graph are eligible for recovery."""
    ident = src.identity
    spec = src.mapping["inputs"]
    sp, dim = spec["sku_selling_points"], spec["sku_attributes"]
    unknown = src.mapping["fact_rules"]["unknown_values"]

    def missing(value):
        return (value.strip() if isinstance(value, str) else value) in unknown

    slots, params, origins, gaps = {}, {}, {}, {}
    label_only = set()
    row = src.statements
    rid = row[sp["row_id"]]
    for group in sp["slot_groups"]:
        for number in group["slots"]:
            ref = f"E{number}"
            require(ref not in slots and ref not in gaps, f"栏目配置重复 {ref}")
            cols = {k: template.format(slot=number) for k, template in sp["slot_columns"].items()}
            texts = {k: row[c] for k, c in cols.items()}
            if all(missing(v) for v in texts.values()):
                gaps[ref] = {"state": "unknown", "row": rid, "columns": cols, "raw": texts}
                continue
            node = src.nodes.get(ref)
            expected = dict(**texts, source_table=sp["table"], row_id=rid, slot=number,
                            source_time=row[sp["source_time_fields"][-1]], period=row[sp["period_filter"]["field"]],
                            source_brand=row[sp["brand_field"]], source_category=row[sp["category_filter"]["field"]],
                            role=group["role"])
            require(node and node["kind"] == group["output_kind"]
                    and node["evidence"] == dict(source_table=sp["table"], row_id=rid, slot=number)
                    and all(k in node["data"] and packed(node["data"][k]) == packed(v) for k, v in expected.items()),
                    f"厂家原始行与图中证据冲突或缺失，待核 {ref}")
            if missing(texts["title"]) and missing(texts["description"]):
                label_only.add(ref)
                gaps[ref] = dict(state="unknown", reason="仅有栏目标签，不能作为产品承诺",
                                 node=node["id"], row=rid, columns=cols, raw=texts)
                continue
            slots[ref] = dict(kind=group["output_kind"], row_id=rid, slot=number, role=group["role"],
                              title=texts["title"], description=texts["description"],
                              evidence_id=f"{sp['table'].split('.')[-1]}:{rid}:{number}")
            origins[ref] = dict(node=node["id"], source_file_id=ident["manifest"], raw_row_id=rid,
                                table=sp["table"], time=expected["source_time"], period=expected["period"],
                                tag=texts["tag"], columns=cols, anchors=_positions(texts["title"], texts["description"]))

    for field in dim["parameter_fields"]:
        ref = "P." + field
        require(ref not in params and ref not in gaps, f"参数配置重复 {ref}")
        value = src.attributes[field]
        if missing(value):
            gaps[ref] = {"state": "unknown", "row": ident["sku"], "field": field, "raw": value}
            continue
        node = src.nodes.get(ref)
        source_time = src.attributes[dim["source_time_field"]]
        require(node and node["kind"] == "parameter" and node["data"]["field"] == field
                and packed(node["data"]["raw"]) == packed(value)
                and node["evidence"] == dict(table=dim["table"], model_code=ident["sku"], source_time=source_time),
                f"参数原始行与图中证据冲突或缺失，待核 {ref}")
        params[ref] = dict(field=field, raw=value, evidence_id=f"{dim['table'].split('.')[-1]}:{ident['sku']}:{field}")
        term = src.fields.get(field, {})
        definition = term.get("status", "待核")
        origins[ref] = dict(node=node["id"], source_file_id=ident["manifest"], raw_row_id=ident["sku"],
                            table=dim["table"], time=source_time, field=field, definition=definition,
                            unit=term.get("unit") if definition == "已确认" else None,
                            state="explicit_negative" if value == "否" or value is False else "recorded")
    require(origins.keys() | label_only == src.nodes.keys(), "发现额外图节点，核对空值或配置范围")
    return dict(identity=ident, source_slots=slots, parameters=params, origins=origins, unknown=gaps), gaps


def _differences(expected, candidate):
    require(candidate.keys() == expected.keys() and candidate["identity"] == expected["identity"],
            "候选身份、版本或结构不符")
    for section in ("source_slots", "parameters", "origins", "unknown"):
        current, truth = candidate[section], expected[section]
        require(isinstance(current, dict), "候选结构不符")
        for ref in sorted(current.keys() | truth.keys()):
            if ref not in truth:
                yield section, ref, None, "quarantine"
            elif ref not in current:
                yield section, ref, None, "restore"
            else:
                item = current[ref]
                require(isinstance(item, dict), f"无效条目 {ref}")
                for key in sorted(item.keys() | truth[ref].keys()):
                    if key not in truth[ref]:
                        yield section, ref, key, "quarantine"
                    elif key not in item or packed(item[key]) != packed(truth[ref][key]):
                        yield section, ref, key, "restore"


def inspect_candidate(src: Material, candidate: dict) -> dict:
    expected, gaps = _reference(src)
    changes = [dict(section=s, ref=r, field=k, action=a) for s, r, k, a in _differences(expected, candidate)]
    origins = expected["origins"]
    pending = sorted(ref for ref, row in origins.items() if row.get("definition", "已确认") != "已确认")
    return dict(status="needs_repair" if changes else "verified", changes=changes, unknown=gaps,
                definition_pending=pending, duplicate_rows=src.duplicates,
                slots=len(expected["source_slots"]), parameters=len(expected["parameters"]),
                anchors=sum(len(o.get("anchors", [])) for o in origins.values()),
                explicit_negative=sorted(r for r, o in origins.items() if o.get("state") == "explicit_negative"))


def repair(src: Material, candidate: dict) -> dict:
    """Never mutate the submitted artifact. Reject the entire patch on unresolved source conflict."""
    expected, _ = _reference(src)
    draft = deepcopy(candidate)
    for section, ref, field, action in _differences(expected, candidate):
        parent, correct, key = draft[section], expected[section], ref
        if field is not None:
            parent, correct, key = parent[ref], correct[ref], field
        if action == "restore":
            parent[key] = deepcopy(correct[key])
        else:
            del parent[key]
    require(not inspect_candidate(src, draft)["changes"], "复验失败，撤回候选")
    return draft
