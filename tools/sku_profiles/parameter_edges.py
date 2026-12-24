"""Validate the selling-point-to-fact contract shared by batch and graph projection."""


def check_parameter_edges(record):
    selling_ids = {i["id"] for i in record["items"] if i["dimension"] == "卖点"}
    parameters = record["parameters"]
    endpoints = set(parameters) | record["source_slots"].keys()
    for edge in record["relations"]:
        source, target = edge["from"], edge["to"]
        if edge["relation"] == "关联本款参数":
            if (source not in selling_ids or target not in parameters or target not in edge["evidence"]
                    or not set(edge["evidence"]) <= endpoints):
                raise ValueError(f"{source} → {target} 参数关系或依据不符，须由卖点关联本款实际参数并引用依据")
        elif target in parameters:
            raise ValueError(f"{source} → {target} 参数关系类型错误，名称须为关联本款参数")
