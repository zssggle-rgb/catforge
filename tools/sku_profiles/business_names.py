"""Check user-facing labels against local IDs and configured category boundaries."""
import re


def validate_names(record, boundaries=()):
    questions = record.get("购买决策因素画像", {}).get("购买问题", [])
    labels = [(q["编号"], q["因素名称"]) for q in questions]
    labels.extend((i["id"], i["name"]) for i in record["items"])
    for local_id, name in labels:
        if name.strip() == local_id or (local_id.startswith("Q") and re.fullmatch(r"Q\d+", name.strip(), re.I)):
            raise ValueError(f"{local_id} 的业务名称只含编号，请根据本款证据概括")
    for item in record["items"]:
        for boundary in boundaries:
            if item["name"] in boundary["names"]:
                citations = [e["excerpt"] for e in item["evidence"]]
                if not any(re.search(boundary["source_pattern"], s) for s in citations):
                    raise ValueError(f"{item['id']} 的名称「{item['name']}」缺少所指对象的原文依据，请根据本款实际用途命名")
