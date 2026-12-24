"""Project an approved, per-SKU scene review onto immutable, versioned graph identities."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/audience_graph"))
from audience_graph import HAS as AUDIENCE_MEMBER, SUPPORT as AUDIENCE_SUPPORT, parsed_index
from common import Facts, Graph, dependency, freeze_graph, load_review, read, require
from publish import hash_of, load_package

TABLE, MEMBERS, PATHS, ROSTER = "通用场景候选.csv", "逐款场景归属.csv", "购买问题与卖点证据.csv", "全部SKU覆盖.csv"
OTHER = ("代表型号与支持范围.csv", "场景与逐款归属.md")
OWN, MEMBER, HAS, SUPPORT, AUDIENCE = "有解析场景", "归入通用场景", "适用通用场景", "直接支撑本款场景", "场景对应客群"
RAW_FIELDS = ("本款场景", "含义", "来源性质", "厂家场景引文")


class AudienceIndex(NamedTuple):
    refs: dict
    names: dict
    members: set
    support: set


def audience_index(archive, parsed, review):
    _, _, manifest, projection, directory = archive
    require(manifest["scope"] == parsed["scope"] and manifest["parsed_manifest"] == parsed and
            manifest["approved_review_sha256"] == review["approved_audiences_sha256"], "场景引用的客群版本不符")
    refs, names, members, support = {}, {}, set(), set()
    for line in (directory / "nodes.jsonl").read_text().splitlines():
        n = json.loads(line)
        if n["kind"] == "common_audience":
            code, slug = n["data"]["code"], projection.by_id[n["id"]]
            refs[code] = (n["id"], slug, projection.proofs[slug])
            names[code] = n["data"]["name"]
    for line in (directory / "edges.jsonl").read_text().splitlines():
        edge = json.loads(line)
        for ev in edge["evidence"]:
            rel = ev["relation"]
            if rel not in (AUDIENCE_MEMBER, AUDIENCE_SUPPORT):
                continue
            key = (ev["sku"], ev["audience_id"], ev["code"])
            require(edge["to"] == refs[ev["code"]][0], "客群端点不符")
            if rel == AUDIENCE_MEMBER:
                members.add(key)
            else:
                support.add((*key, ev["question_id"], ev["criterion_id"], ev["point_id"]))
    return AudienceIndex(refs, names, members, support)


def keyed(row):
    return row["SKU"], row["本款场景编号"], row["编码"]


def link_audiences(g, local, row, index):
    sku, uid, code = keyed(row)
    trail = (row["问题编号"], row["关注点编号"], row["卖点编号"])
    local_audiences = json.loads(row["解析客群依据"])
    context = json.loads(row["语境补充依据"])
    direct, contextual = row["直接客群编码"].split(), row["语境客群编码"].split()
    require(set(contextual) == {v["code"] for v in context}, "语境客群证据不齐")
    require(row["对应客群"] == " ｜ ".join(index.names[k] for k in sorted(set(direct + contextual))), "路径客群名称不符")
    for role, codes in (("直接", direct), ("语境", contextual)):
        for audience in codes:
            if role == "直接":
                aids = [a for a, v in local_audiences.items() if audience in v["direct"] and
                        (sku, a, audience, *trail) in index.support]
                basis = row["客群筛选说明"]
            else:
                basis = [v for v in context if v["code"] == audience]
                require(all(v["quote"].strip() and v["reason"].strip() for v in basis), "缺少语境引文")
                aids = [v["aid"] for v in basis]
            require(aids and all(a in local_audiences and audience in local_audiences[a]["members"] and
                                 (sku, a, audience) in index.members for a in aids), "客群跨款或缺少同题依据")
            external = index.refs[audience]
            g.facts.used[external[0]] = external
            g.link(local, AUDIENCE, external[0], dict(sku=sku, scene_id=uid, code=code, audience=audience,
                   role=role, question=trail[0], criterion=trail[1], point=trail[2], local_audiences=sorted(set(aids)), basis=basis))


def project(g, rows, review, skus, points, audiences):
    def unique(table, key):
        result = {r[key]: r for r in rows[table]}
        require(len(result) == len(rows[table]), "编号重复 " + table)
        return result

    roster, groups = unique(ROSTER, "SKU"), unique(TABLE, "编码")
    require(roster.keys() == skus.keys() == g.facts.skus.keys(), "SKU 范围不符")
    require(0 < len(groups) <= 20, "场景定义数无效")
    sku_ids = {s: g.facts.sku(s, r["型号"]) for s, r in roster.items()}
    require(all(skus[s]["sku_node"] == v for s, v in sku_ids.items()), "解析图 SKU 身份不符")
    codes, scene_ids, point_ids = {}, defaultdict(dict), defaultdict(dict)
    for code, r in groups.items():
        require(all(r[k].strip() for k in ("编码", "通用场景", "定义", "易混反例")), "场景定义不完整")
        uid = g.node("common_scene", [code], r["通用场景"], dict(code=code, name=r["通用场景"], definition=r["定义"],
                     boundary=r["易混反例"], review_status="approved", sku_count=int(r["SKU数"]), scene_count=int(r["场景数"])))
        codes[code] = uid
        g.link(g.root, "收录通用场景", uid, {"code": code})
        g.link(g.facts.ref(g.facts.category), "有通用场景", uid, {"code": code})

    members, raw_codes, sku_codes = {}, defaultdict(set), defaultdict(set)
    for r in rows[MEMBERS]:
        sku, scene, code = k = keyed(r)
        require(k not in members and scene and all(r[v] == roster[sku][v] for v in ("品牌", "型号"))
                and r["本款场景"].strip(), "解析场景身份或归属重复")
        members[k] = r
        raw = {field:r[field] for field in RAW_FIELDS}
        local = g.node("sku_parsed_scene", [sku, scene], r["型号"] + " · " + r["本款场景"],
                       dict(sku=sku, scene_id=scene, model=r["型号"], result_sha256=skus[sku]["result_sha256"], **raw,
                            unassigned_reason="" if code else r["处置说明"]))
        scene_ids[sku][scene] = local
        raw_codes[sku, scene].add(code)
        g.link(sku_ids[sku], OWN, local, dict(sku=sku, scene_id=scene))
        if code:
            require(r["通用场景"] == groups[code]["通用场景"], "归属场景名称不符")
            sku_codes[sku].add(code)
            g.link(local, MEMBER, codes[code], dict(sku=sku, scene_id=scene, code=code, detail=r))
            g.link(sku_ids[sku], HAS, codes[code], dict(sku=sku, scene_id=scene, code=code))
        else:
            require(r["处置说明"].strip() and not any(r[v] for v in ("通用场景", "对应客群", "直接支撑卖点")), "未归类处置无效")
    paths, direct, target = set(), defaultdict(dict), defaultdict(set)
    for r in rows[PATHS]:
        sku, scene, code = k = keyed(r)
        membership = members[k]
        sid = r["卖点编号"]
        key = (*k, r["问题编号"], r["关注点编号"], sid)
        require(code and key not in paths and all(r[v].strip() for v in ("购买问题", "问题编号", "关注点编号", "选择标准", "卖点编号"))
                and all(r[v] == membership[v] for v in ("型号", "品牌", "本款场景", "通用场景")), "支撑路径或场景身份不符")
        paths.add(key)
        point, name, quote, external = points[sku, sid]
        require(r["解析卖点"] == name and r["厂家卖点引文"] == quote, "直接卖点与本款解析页不符")
        g.facts.used[point] = external
        point_ids[sku][sid] = point
        direct[k][sid] = name
        target[k].update(r["直接客群编码"].split() + r["语境客群编码"].split())
        local = scene_ids[sku][scene]
        g.link(point, SUPPORT, local, dict(sku=sku, scene_id=scene, code=code, point=sid, detail=r))
        link_audiences(g, local, r, audiences)

    for k, member in members.items():
        require(member["直接支撑卖点"] == " ｜ ".join(s+" "+n for s,n in direct[k].items()) and
                member["对应客群"] == " ｜ ".join(audiences.names[a] for a in sorted(target[k])), "逐款卖点或客群清单不符")
    for sku, row in roster.items():
        ids = scene_ids[sku]
        classified = sum("" not in raw_codes[sku, sid] for sid in ids)
        require((len(ids), classified) == (int(row["解析场景数"]), int(row["已归类场景数"])) and
                row["通用场景"] == " ｜ ".join(groups[c]["通用场景"] for c in sorted(sku_codes[sku])), "SKU 覆盖不符 "+sku)
    for code, r in groups.items():
        keys = [k for k in members if k[2] == code]
        actual = (len(keys), len({s for s, _, _ in keys}), len({k[0] for k in keys if direct[k]}),
                  len({k[0] for k in keys if target[k]}))
        require(keys and actual == tuple(int(r[f]) for f in ("场景数", "SKU数", "有直接卖点SKU数", "有客群SKU数")), "逐组数量不符 "+code)
    counts = dict(groups=len(codes), skus=len(roster), scenes=len(raw_codes), with_scenes=sum(bool(x) for x in scene_ids.values()),
                  classified_scenes=sum("" not in cs for cs in raw_codes.values()), classified_skus=sum(bool(cs) for cs in sku_codes.values()),
                  unassigned=sum("" in cs for cs in raw_codes.values()), direct_paths=len(paths),
                  scene_memberships=sum(bool(c) for _, _, c in members), sku_group_memberships=sum(map(len, sku_codes.values())))
    require(all(review[k] == n for k, n in counts.items()), "获批清单总数不符")
    used = {code: ref[0] for code, ref in audiences.refs.items() if ref[0] in g.facts.used}
    return dict(skus=sku_ids, scenes=scene_ids, codes=codes, audiences=used, points=point_ids), counts


def prepare(category, opt):
    review, rows = load_review(opt["review"], opt["approved_review_sha256"], (TABLE, MEMBERS, PATHS, ROSTER), OTHER)
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    scope = {k: review[k] for k in ("project_id", "category_code", "snapshot")}
    require(scope == dict(project_id=fc["project_id"], category_code=fm["category"], snapshot=fm["batch_key"])
            and all(category["scope"][k] == scope[k] for k in ("category_code", "project_id"))
            and opt["edition"].strip(), "场景品类、快照或版本不符")
    parsed = dependency(category, opt, fc, "parsed")
    audience = dependency(category, opt, fc, "audience")
    skus, points = parsed_index(parsed, scope, hash_of(fm), review)
    index = audience_index(audience, parsed[2], review)
    g = Graph(scope, opt["graph_name"], Facts(fc, fm, nodes), opt["edition"], relation_name="场景关联")
    audit, counts = project(g, rows, review, skus, points, index)
    upstream = {key: dict(manifest=dep[2], entry=dep[3].root) for key,dep in (("parsed",parsed), ("audience",audience))}
    return freeze_graph(g, opt, fc, opt["edition"], audit, dict(**counts, previous=opt.get("previous"), upstream=upstream,
        approved_review_sha256=opt["approved_review_sha256"], review_status="approved", fact_manifest_hash=hash_of(fm),
        relation_counts=dict(Counter(e["evidence"][0]["relation"] for e in g.edges.values()))))
