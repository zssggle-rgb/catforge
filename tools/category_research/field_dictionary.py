"""Load the category's field definitions against its fact schema and research evidence."""

import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldDictionary:
    fields: dict
    stamp: dict
    source_table: str
    missing_policy: str
    basis: str

    def for_parameters(self, parameters):
        definitions = {}
        for ref in parameters:
            prefix, _, field = ref.partition(".")
            if prefix != "P" or field not in self.fields:
                raise ValueError(f"本款参数在字段字典中没有定义：{ref}")
            item = self.fields[field]
            definitions[ref] = [item[k] for k in ("label", "meaning", "boundary", "status")]
        return definitions


def load_dictionary(config_path, research, fact_config):
    config = json.loads(config_path.read_bytes())
    raw = (config_path.parent / config["field_dictionary"]).read_bytes()
    content = json.loads(raw)
    for key in ("project_id", "category_code"):
        if content[key] != research["scope"][key] or content[key] != config["scope"][key]:
            raise ValueError("属性字段字典的品类或项目不一致")
    attributes = fact_config["inputs"]["sku_attributes"]
    fields = content["fields"]
    records = {row["field"]: row for row in research["field_review"]}
    if (content["source_table"] != attributes["table"] or set(fields) != set(attributes["parameter_fields"])
            or fields.keys() != records.keys() or len(records) != len(research["field_review"])):
        raise ValueError("源表、配置字段与研究字段清单不一致")
    knowledge = {r["id"] for r in research["knowledge"]}
    for field, item in fields.items():
        if not all(isinstance(item.get(k), str) and item[k].strip()
                   for k in ("label", "meaning", "boundary", "status")):
            raise ValueError(f"属性字段缺业务注释：{field}")
        ids = set(records[field]["knowledge_ids"]) | set(item.get("additional_knowledge", []))
        if ids - knowledge:
            raise ValueError(f"属性字段引用了未知行业知识：{field}")
    if not all(isinstance(content.get(k), str) and content[k].strip()
               for k in ("version", "basis", "missing_policy")):
        raise ValueError("属性字段字典缺版本、来源或缺失值说明")
    stamp = {"version": content["version"], "sha256": hashlib.sha256(raw).hexdigest()}
    return FieldDictionary(fields, stamp, content["source_table"], content["missing_policy"], content["basis"])
