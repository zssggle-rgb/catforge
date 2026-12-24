"""Read evidence in both directions, with parsed claims scoped to their own source slot."""

import json
import sys
from collections import defaultdict

from common import ROOT, EXPRESSES, HAS, KNOWLEDGE, activate, dependency, read, require
from publish import canonical, digest, literal

sys.path.insert(0, str(ROOT / "tools/parsed_graph"))
from queries import neighbours


def chunks(values):
    ordered = sorted(set(values))
    for pos in range(0, len(ordered), 160):
        yield ordered[pos:pos + 160]


def adjacent(brain, p, keys, direction):
    result = defaultdict(dict)
    native_type = next(iter(p.links))[2]
    for part in chunks(keys):
        result.update(neighbours(brain, p, part, direction))
    for source, edges in result.items():
        for dest, edge in edges.items():
            a, b = (source, dest) if direction == "out" else (dest, source)
            require(p.by_id[edge["from"]] == a and p.by_id[edge["to"]] == b, "回读关系端点不符")
            require(p.links.get((a, b, native_type)) == canonical(edge), "回读关系证据不符")
    selected = set(keys)
    endpoint = 0 if direction == "out" else 1
    expected = sum(pair[endpoint] in selected for pair in p.links)
    require(sum(map(len, result.values())) == expected, "回读的关联数与版本包不符")
    return result


def check_directions(brain, p):
    counts = {}
    link_types = {typ for _, _, typ in p.links}
    for direction in ("in", "out"):
        left = 0 if direction == "out" else 1
        seen = 0
        for part in chunks(pair[left] for pair in p.links):
            for source, dests in neighbours(brain, p, part, direction).items():
                for dest, edge in dests.items():
                    a, b = (source, dest) if left == 0 else (dest, source)
                    require(edge["from"] in p.by_id and edge["to"] in p.by_id and
                            (p.by_id[edge["from"]], p.by_id[edge["to"]]) == (a, b), "回读关系方向不符")
                    require(any(p.links.get((a, b, typ)) == canonical(edge) for typ in link_types), "回读证据不符")
                    seen += 1
        require(seen == len(p.links), "回读关系未覆盖版本包")
        counts[direction] = seen
    return counts


def pages(brain, p, keys):
    result = {}
    for part in chunks(keys):
        sql = ("select json_build_array(slug,compiled_truth) from pages where deleted_at is null and "
               f"source_id={literal(p.source)} and slug in ({','.join(map(literal, part))})")
        for line in brain.sql(sql).splitlines():
            slug, body = json.loads(line)
            require(digest(body.strip()) == p.proofs[slug][-1], "回读页面摘要不符")
            result[slug] = json.loads(body.strip().split("\n\n", 1)[1])
        require(set(part) <= result.keys(), "回读页面缺失")
    return result


def same_slot(brain, p, originals):
    incoming = adjacent(brain, p, originals, "in")
    items = {source for edges in incoming.values() for source, edge in edges.items()
             if edge["evidence"][0]["relation"] == "提炼自"}
    item_data = pages(brain, p, items)
    outgoing = adjacent(brain, p, items, "out")
    result = defaultdict(list)
    for raw, edges in incoming.items():
        for source, edge in edges.items():
            if source not in items or edge["evidence"][0]["relation"] != "提炼自":
                continue
            item = item_data[source]["data"]
            require(item["sku"] == originals[raw]["sku"], "解析项所属 SKU 不符")
            require(outgoing[source].get(raw) == edge, "解析项原文反查不符")
            attributes = [v for e in outgoing[source].values() for v in e["evidence"] if v["relation"] == "关联本款参数"]
            result[raw].append(dict(id=item["id"], name=item["name"], excerpts=[v["excerpt"] for v in edge["evidence"]],
                                    parameters=attributes))
    return result


def lookup(brain, client, p, category, opt, cfg, manifest, path, sku, code, original=None):
    audit = read(path / "review.json")
    require((not sku or sku in audit["skus"]) and (not code or code in audit["codes"]), "未知 SKU 或卖点编码")
    codes = {p.by_id[uid]: key for key, uid in audit["codes"].items()}
    chosen = {slug for slug, key in codes.items() if not code or key == code}
    if original:
        selected = [v for v in audit["originals"].values() if v["sku"] == sku and v["ref"] == original]
        require(len(selected) == 1, "这款 SKU 没有该原文编号")
        chosen &= {slug for slug in chosen if codes[slug] in selected[0]["codes"]}
    if sku:
        edges = adjacent(brain, p, [p.by_id[audit["skus"][sku]]], "out")[p.by_id[audit["skus"][sku]]]
        chosen &= {s for s, e in edges.items() if e["evidence"][0]["relation"] == HAS}
    back = adjacent(brain, p, chosen, "in")
    onward = adjacent(brain, p, chosen, "out")
    originals = {p.by_id[uid]: row for uid, row in audit["originals"].items() if (not sku or row["sku"] == sku)
                 and (not code or code in row["codes"]) and (not original or original == row["ref"])}
    documents = pages(brain, p, originals.keys() | chosen)
    sources, members, knowledge = defaultdict(dict), defaultdict(list), defaultdict(list)
    for slug in sorted(chosen):
        for source, edge in back[slug].items():
            ev = edge["evidence"]
            if ev[0]["relation"] == EXPRESSES and source in originals:
                sources[source][codes[slug]] = ev
            if ev[0]["relation"] == HAS and (not sku or ev[0]["sku"] == sku):
                members[codes[slug]].append(ev[0]["sku"])
        knowledge[codes[slug]] = [dict(v, page=dest) for dest, e in onward[slug].items()
                                  for v in e["evidence"] if v["relation"] == KNOWLEDGE]
    parsed, parsed_version = {}, None
    if "parsed_package" in opt:
        _, pc, pm, pp, _ = dependency(category, opt, cfg, "parsed")
        require(pm["fact_manifest_hash"] == manifest["fact_manifest_hash"] and pm["publication"] == "category"
                and pm["scope"]["snapshot"] == manifest["scope"]["snapshot"], "解析图不属于同批事实")
        require(activate(brain, client, pp, pc, pm, False)["is_current"], "解析图绑定版本不是当前版本")
        parsed, parsed_version = same_slot(brain, pp, originals), pm["version"]
    lines = []
    for slug, row in originals.items():
        expected = set(row["codes"]) & {codes[s] for s in chosen}
        require(set(sources[slug]) == expected, "原文回读的归属不符")
        lines.append(dict(row, original=documents[slug]["data"], expressions=sources[slug],
                          same_slot_parsed=parsed.get(slug, []) if parsed_version else None))
    return dict(definitions=[documents[s]["data"] for s in sorted(chosen)], skus=members,
                originals=lines, industry=knowledge, parsed_version=parsed_version)
