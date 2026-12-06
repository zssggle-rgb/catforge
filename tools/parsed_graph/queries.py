"""Read the selected SKU and both directions of its versioned links from the configured brain."""

import json
import os
from collections import defaultdict

from graph import require
from industry import read
from publish import Brain, Target, check_page, connect_team, literal


def neighbours(brain, projection, endpoints, direction):
    left, right = {"out": ("f", "t"), "in": ("t", "f")}[direction]
    keys = ",".join(literal(slug) for slug in sorted(endpoints))
    sql = (f"select json_build_array({left}.slug,{right}.slug,l.context) from links l "
           "join pages f on f.id=l.from_page_id join pages t on t.id=l.to_page_id "
           f"where l.link_source={literal(projection.tag)} and f.source_id={literal(projection.source)} "
           f"and t.source_id=f.source_id and {left}.slug in ({keys}) and f.deleted_at is null and t.deleted_at is null")
    adjacency = defaultdict(dict)
    for line in brain.sql(sql).splitlines():
        a, b, context = json.loads(line)
        edge = json.loads(context)
        require(b not in adjacency[a], "相同端点出现重复关系")
        adjacency[a][b] = edge
    return adjacency


def link_index(p):
    expected_out, expected_in = defaultdict(dict), defaultdict(set)
    for (a, b, _), context in p.links.items():
        expected_out[a][b] = context
        expected_in[b].add(a)
    return expected_out, expected_in


def trace(brain, client, p, coverage):
    def page(slug):
        value = client.call("get_page", slug=slug, source_id=p.source)
        check_page(value, {"slug": slug, "source": p.source, "body_sha256": p.proofs[slug][-1]})
        return json.loads(value["compiled_truth"].strip().split("\n\n")[-1])

    return trace_sku(p, coverage, page, lambda keys, direction: neighbours(brain, p, keys, direction),
                     *link_index(p))


def trace_sku(p, coverage, page, adjacent, expected_out, expected_in, with_evidence=False):
    sku_slug = p.by_id[coverage["sku_node"]]
    sku = page(sku_slug)
    owned = adjacent([sku_slug], "out")[sku_slug]
    expected = {p.by_id[uid] for uid in coverage["items"].values()}
    require(set(owned) == expected and all(any(v["relation"] == "有解析卖点" for v in e["evidence"])
            for e in owned.values()), "从 SKU 读回的解析卖点与版本包不符")
    outgoing = adjacent(expected, "out")
    destinations = {dest for edges in outgoing.values() for dest in edges}
    incoming = adjacent(destinations | expected, "in")
    original_pages = {dest: page(dest) for dest in destinations}
    points = []
    for slug in sorted(owned, key=lambda s: (len(owned[s]["evidence"][0]["item"]), owned[s]["evidence"][0]["item"])):
        parsed = page(slug)["data"]
        require(incoming[slug] == {sku_slug: owned[slug]}, "解析卖点反查所属 SKU 不一致")
        edges = outgoing[slug]
        require(edges.keys() == expected_out[slug].keys(), "原文或参数关联覆盖不符")
        detail = {"编号": parsed["id"], "名称": parsed["name"], "含义": parsed["statement"], "厂家原文": [], "本款属性": []}
        if with_evidence:
            detail["解析记录"] = parsed
            detail["归属依据"] = owned[slug]["evidence"]
        for dest, edge in edges.items():
            require(incoming[dest].get(slug) == edge == json.loads(expected_out[slug][dest]), "关联与证据双向回读不符")
            node = original_pages[dest]
            require(node["data"]["model_code"] == sku["data"]["model_code"], "关系越过型号")
            values = node["data"]
            if node["kind"] == "parameter":
                detail["本款属性"].append(dict(字段=values["field"], 原值=values["raw"], 关系依据=edge["evidence"]))
            else:
                detail["厂家原文"].append(dict(原表=values["source_table"], 行=values["row_id"], 栏=values["slot"],
                                              标题=values["title"], 说明=values["description"],
                                              引文=[v["excerpt"] for v in edge["evidence"]]))
                if with_evidence:
                    detail["厂家原文"][-1].update(类型=node["kind"], 关系依据=edge["evidence"])
        points.append(detail)
    reverse = []
    for slug, n in original_pages.items():
        values = n["data"]
        found = incoming[slug]
        require(found.keys() == expected_in[slug], "反查到的解析卖点集合不符")
        reverse.append(dict(类型=n["kind"], 来源=values.get("field") or f"{values['row_id']}/{values['slot']}",
                            解析卖点=sorted(k for k, uid in coverage["items"].items() if p.by_id[uid] in found)))
    return dict(SKU=sku["data"]["model_code"], 型号=sku["data"]["model_name"], 解析卖点=points, 原文与属性反查=reverse)


def inspect_sku(cfg, manifest, opt, p, path, sku):
    coverage = read(path / "review.json")["skus"]
    require(sku in coverage, "型号不在当前图包")
    dest = opt.get("target") or os.environ[cfg["publish"]["target_config_env"]]
    target = Target.load(dest)
    require(target.name == cfg["publish"]["expected_target_name"] and target.source == p.source
            and target.expected_brain_id, "目标脑或来源不符")
    brain = Brain(target)
    require(brain.preflight()["action"] == "reuse", "目标脑未就绪")
    client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, p.source)
    current_slug = "sources/" + cfg["project_id"] + "-" + manifest["graph"] + "-current"
    current = client.call("get_page", slug=current_slug, source_id=p.source)
    current_batch = json.loads(current["compiled_truth"].strip().split("\n\n")[-1])["batch"]
    return dict(测试脑=target.name, 脑ID=target.expected_brain_id, 版本=manifest["version"],
                当前版本=current_batch == manifest["batch_key"], **trace(brain, client, p, coverage[sku]))
