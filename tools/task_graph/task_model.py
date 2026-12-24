"""Build a category's approved task graph on top of existing, versioned SKU evidence."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/scene_graph"))
import scene_model as scene
from common import Facts, Graph, dependency, freeze_graph, load_review, read, require
from publish import canonical, hash_of, load_package

TABLE, MEMBERS, PATHS, ROSTER, GAPS = (
    "通用任务候选.csv", "逐款任务归属.csv", "逐条关系依据.csv", "逐款SKU覆盖.csv", "缺直接卖点任务.csv")
TABLES = (TABLE, MEMBERS, PATHS, ROSTER, GAPS)
OWN, MEMBER, HAS = "有解析任务", "归入通用任务", "有通用任务"
RAW_POINT, RAW_SCENE, CONDITION = "回应本款原任务", "本款任务的原场景", "本款任务比较前提"
DIRECT = "任务直接卖点"
SCENES = {"同题场景", "本款场景明示"}
AUDIENCES = {"同题直接客群", "本题需求对应客群", "已核语境客群"}
RAW_FIELDS = ("本款任务", "任务含义", "来源性质", "厂家任务引文", "原场景", "原直接卖点", "本任务比较前提")


def unique(rows, *fields):
    result = {tuple(r[k] for k in fields): r for r in rows}
    require(len(result) == len(rows), "审阅清单有重复记录 " + str(fields))
    return result


def named_ids(text):
    pairs = [v.split(" ", 1) for v in text.split(" ｜ ")] if text else []
    result = dict(pairs)
    require(len(result) == len(pairs), "同款原编号重复")
    return result


class SceneIndex(NamedTuple):
    local: dict
    common: dict
    memberships: set
    paths: set
    contexts: set


def scene_index(archive, upstream, review):
    _, _, m, projection, directory = archive
    require(m["approved_review_sha256"] == review["approved_scenes_sha256"] and
            all(m["upstream"][k]["manifest"] == upstream[k][2] for k in ("parsed", "audience")),
            "场景版本或它依赖的图谱不符")
    local, common, memberships, paths, contexts = {}, {}, set(), set(), set()
    for line in (directory / "nodes.jsonl").read_text().splitlines():
        n = json.loads(line)
        data, uid = n["data"], n["id"]
        slug = projection.by_id[uid]
        ref = (uid, slug, projection.proofs[slug])
        if n["kind"] == "common_scene":
            common[data["code"]] = (data["name"], ref)
        elif n["kind"] == "sku_parsed_scene":
            local[data["sku"], data["scene_id"]] = (data["本款场景"], ref)
    for line in (directory / "edges.jsonl").read_text().splitlines():
        for ev in json.loads(line)["evidence"]:
            if "scene_id" not in ev or "code" not in ev:
                continue
            key = (ev["sku"], ev["scene_id"], ev["code"])
            if ev["relation"] == scene.MEMBER:
                memberships.add(key)
            elif ev["relation"] == scene.SUPPORT:
                detail = ev["detail"]
                paths.add((*key, detail["问题编号"], detail["关注点编号"], detail["卖点编号"]))
            elif ev["relation"] == scene.AUDIENCE and ev["role"] == "语境":
                contexts.update((*key, ev["question"], ev["criterion"], ev["point"], aid, ev["audience"])
                                for aid in ev["local_audiences"])
    return SceneIndex(local, common, memberships, paths, contexts)


def external(g, ref):
    g.facts.used[ref[0]] = ref
    return ref[0]


def attach_native(g, row, sku, tid, local, points, scenes, point_ids):
    ev = dict(sku=sku, task_id=tid)
    for sid, name in named_ids(row["原直接卖点"]).items():
        uid, actual, quote, ref = points[sku, sid]
        require(name == actual, "本款原直接卖点名称不符")
        point_ids[sku][sid] = uid
        g.link(external(g, ref), RAW_POINT, local, dict(ev, point=sid, quote=quote))
    for scene_id, name in named_ids(row["原场景"]).items():
        actual, ref = scenes.local[sku, scene_id]
        require(actual == name, "本款原场景名称不符")
        g.link(local, RAW_SCENE, external(g, ref), dict(ev, scene_id=scene_id))
    for condition in json.loads(row["本任务比较前提"]):
        sid = condition["sid"]
        uid, actual, _, ref = points[sku, sid]
        require(condition["qid"] and condition["cid"] and condition["name"] == actual, "比较前提卖点不符")
        point_ids[sku][sid] = uid
        g.link(external(g, ref), CONDITION, local, dict(ev, point=sid, condition=condition))


def attach_path(g, local, row, member, points, audiences, scenes):
    sku, tid, code = (row[k] for k in ("SKU", "任务编号", "编码"))
    kind, key, name = (row[k] for k in ("关系", "对象编号", "对象"))
    question, criterion, sid = (row[k] for k in ("问题编号", "关注点编号", "卖点编号"))
    scene_id, sc = row["解析场景编号"], row["场景编码"]
    require(code and row["引文或依据"].strip() and all(row[k] == member[k] for k in ("型号","品牌")), "关系缺少同款依据")
    direct = named_ids(member["本归属直接卖点"])
    if sid:
        require(sid in direct, "关系引用了本归属以外的直接卖点")
    ev = dict(sku=sku, task_id=tid, code=code, detail=row)
    if kind == DIRECT:
        uid, actual, quote, ref = points[sku, sid]
        require(key == sid and name == direct[sid] == actual and row["引文或依据"] == quote, "直接卖点与本款引文不符")
        g.link(external(g, ref), kind, local, ev)
        return
    trail = (sku, scene_id, sc)
    if kind in SCENES or kind == "已核语境客群":
        require(scene_id in named_ids(member["原场景"]) and trail in scenes.memberships, "通用场景缺少本款原场景归属")
        if kind != "本款场景明示":
            require((*trail, question, criterion, sid) in scenes.paths, "场景缺少同题、同标准、同卖点依据")
    if kind in SCENES:
        actual, ref = scenes.common[sc]
        require(key == sc and name == actual, "场景编号或名称不符")
    else:
        aids = row["解析客群编号"].split()
        require(kind in AUDIENCES and question and aids and name == audiences.names[key] and
                all((sku, aid, key) in audiences.members for aid in aids), "客群缺少同款定位")
        if kind == "同题直接客群":
            require(all((sku, aid, key, question, criterion, sid) in audiences.support for aid in aids), "客群缺同题直接支撑")
        elif kind == "已核语境客群":
            require(all((*trail, question, criterion, sid, aid, key) in scenes.contexts for aid in aids), "缺少已核语境客群")
        else:
            basis = json.loads(row["引文或依据"])
            require(basis["question_quote"].strip() and basis["positioning"] and basis["reason"].strip(), "缺少本题客群需求依据")
        ref = audiences.refs[key]
    g.link(local, kind, external(g, ref), ev)


def project(g, rows, review, skus, points, audiences, scenes):
    roster = {s: r for (s,), r in unique(rows[ROSTER], "SKU").items()}
    groups = {c: r for (c,), r in unique(rows[TABLE], "编码").items()}
    members = unique(rows[MEMBERS], "SKU", "任务编号", "编码")
    gaps = unique(rows[GAPS], "SKU", "任务编号")
    require(roster.keys() == skus.keys() == g.facts.skus.keys() and 0 < len(groups) <= 20, "品类或 SKU 范围不符")
    sku_ids = {s:g.facts.sku(s, r["型号"]) for s,r in roster.items()}
    require(all(skus[s]["sku_node"] == uid for s,uid in sku_ids.items()), "本款事实身份不符")
    codes, task_ids, point_ids = {}, defaultdict(dict), defaultdict(dict)
    for code,r in groups.items():
        require(all(r[k].strip() for k in ("编码","通用任务","定义","易混反例")), "通用任务定义不完整")
        uid = g.node("common_task", [code], r["通用任务"], dict(code=code, name=r["通用任务"], definition=r["定义"],
                     boundary=r["易混反例"], task_count=int(r["任务数"]), sku_count=int(r["SKU数"]), review_status="approved"))
        codes[code] = uid
        g.link(g.root, "收录通用任务", uid, dict(code=code))
        g.link(g.facts.ref(g.facts.category), "有通用任务定义", uid, dict(code=code))

    by_sku, by_code = defaultdict(set), defaultdict(set)
    assignments, missing = defaultdict(set), set()
    for (sku,tid,code), r in members.items():
        require(tid and r["本款任务"].strip() and all(r[k] == roster[sku][k] for k in ("品牌","型号")), "本款任务身份不符")
        raw = {k:r[k] for k in RAW_FIELDS}
        is_new = tid not in task_ids[sku]
        gap = gaps.get((sku,tid))
        if not r["原直接卖点"]:
            missing.add((sku,tid))
            require(gap and gap["核对说明"].strip() and all(gap[k]==r[k] for k in ("品牌","型号","本款任务","厂家任务引文")), "缺直接卖点说明不符")
        local = g.node("sku_parsed_task", [sku,tid], r["型号"]+" · "+r["本款任务"],
                       dict(sku=sku, task_id=tid, model=r["型号"], result_sha256=skus[sku]["result_sha256"],
                            unassigned_reason="" if code else r["归属说明"], direct_gap=gap, **raw))
        task_ids[sku][tid] = local
        if is_new:
            g.link(sku_ids[sku], OWN, local, dict(sku=sku,task_id=tid))
            attach_native(g, r, sku, tid, local, points, scenes, point_ids)
        assignments[sku,tid].add(code)
        if code:
            require(r["通用任务"] == groups[code]["通用任务"], "任务归属名称不符")
            by_sku[sku].add(code)
            by_code[code].add((sku,tid))
            g.link(local, MEMBER, codes[code], dict(sku=sku,task_id=tid,code=code,detail=r))
            g.link(sku_ids[sku], HAS, codes[code], dict(sku=sku,task_id=tid,code=code))
        else:
            require(r["归属说明"].strip() and not any(r[k] for k in ("通用任务","本归属直接卖点","对应客群","对应场景")), "未归类记录无效")

    require(missing == gaps.keys(), "缺直接卖点清单与逐款任务不符")
    path_rows = defaultdict(list)
    seen = set()
    for r in rows[PATHS]:
        key = (r["SKU"],r["任务编号"],r["编码"])
        fingerprint = tuple(r.values())
        require(fingerprint not in seen, "重复任务关系依据")
        seen.add(fingerprint)
        attach_path(g, task_ids[key[0]][key[1]], r, members[key], points, audiences, scenes)
        path_rows[key].append(r)
    for key, r in members.items():
        paths = path_rows[key]
        support = {v["对象编号"]:v["对象"] for v in paths if v["关系"] == DIRECT}
        require(support == named_ids(r["本归属直接卖点"]) and support.items() <= named_ids(r["原直接卖点"]).items(), "归属直接卖点与明细不符")
        for kinds, field in ((SCENES,"对应场景"),(AUDIENCES,"对应客群")):
            require(r[field] == " ｜ ".join(sorted({v["对象"] for v in paths if v["关系"] in kinds})), "归属关系不符 "+field)
    for s,r in roster.items():
        total = len(task_ids[s])
        classified = sum("" not in assignments[s,t] for t in task_ids[s])
        require((total,classified,total-classified) == tuple(int(r[k]) for k in ("本款任务数","已归属任务数","未归属任务数"))
                and r["通用任务"] == " ｜ ".join(groups[c]["通用任务"] for c in sorted(by_sku[s])), "逐款覆盖不符 "+s)
    for c,r in groups.items():
        require(by_code[c] and len(by_code[c])==int(r["任务数"]) and len({s for s,t in by_code[c]})==int(r["SKU数"]), "通用任务计数不符 "+c)
    counts = dict(groups=len(codes), skus=len(roster), tasks=len(assignments), memberships=sum(map(len,by_code.values())),
                  sku_memberships=sum(map(len,by_sku.values())), unassigned=sum("" in cs for cs in assignments.values()), missing_direct=len(gaps))
    require(all(review[k]==v for k,v in counts.items()), "审阅包汇总不符")
    return dict(skus=sku_ids, codes=codes, tasks=task_ids, points=point_ids,
                scenes={c:ref[0] for c,(_,ref) in scenes.common.items() if ref[0] in g.facts.used},
                audiences={c:ref[0] for c,ref in audiences.refs.items() if ref[0] in g.facts.used}), counts


def prepare(category, opt):
    review, rows = load_review(opt["review"], opt["approved_review_sha256"], TABLES, ())
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    scope = {k:review[k] for k in ("project_id","category_code","snapshot")}
    require(scope == dict(project_id=fc["project_id"], category_code=fm["category"], snapshot=fm["batch_key"])
            and all(category["scope"][k]==scope[k] for k in ("project_id","category_code")) and opt["edition"].strip(),
            "用户任务的品类、事实快照或版本不符")
    deps = {k:dependency(category,opt,fc,k) for k in ("parsed","audience","scene")}
    skus, points = scene.parsed_index(deps["parsed"],scope,hash_of(fm),review)
    audiences = scene.audience_index(deps["audience"],deps["parsed"][2],review)
    scenes = scene_index(deps["scene"],deps,review)
    g = Graph(scope, opt["graph_name"], Facts(fc,fm,nodes), opt["edition"], relation_name="用户任务关联")
    audit, counts = project(g, rows, review, skus, points, audiences, scenes)
    upstream = {k:dict(entry=v[3].root,manifest=v[2]) for k,v in deps.items()}
    kinds = Counter(ev["relation"] for edge in g.edges.values() for ev in edge["evidence"])
    return freeze_graph(g,opt,fc,opt["edition"],audit,dict(**counts, upstream=upstream, previous=opt.get("previous"),
        approved_review_sha256=opt["approved_review_sha256"], fact_manifest_hash=hash_of(fm), review_status="approved",
        evidence_counts=dict(kinds)))
