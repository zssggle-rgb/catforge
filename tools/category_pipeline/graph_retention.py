"""Pinned, post-acceptance maintenance for one category and one graph at a time."""
import hashlib
import json
from pathlib import Path
import re
from typing import TypedDict

from graph_delivery import Brain, Target, confirm_delivery, literal, load_config, projection_config, read_archive
from common import read, require
from retire import Batch, retirement_sql
from run import digest, fingerprint, write_state
from stages import CODE
from storage import capacity, database_usage, lease, regular

FILES = {"review.json", "edges.jsonl", "nodes.jsonl", "fact-references.jsonl"}


class Package(TypedDict):
    path: str
    manifest_sha256: str


def pinned(item):
    path = regular(Path(item["path"]))
    require(digest(path) == item["sha256"], "登记文件摘要不符")
    return path


def archive(catalog: dict[str, Package], key, category, graph):
    require(re.fullmatch("[0-9a-f]{64}", key) and key in catalog, "缺少图包或前版")
    record = catalog[key]
    path = Path(record["path"])
    require(path.name == key and path.parent.name == graph and path.resolve() == path, "图包路径越界")
    m = read(regular(path / "manifest.json"))
    require(m["schema_version"] == 1 and fingerprint(m) == record["manifest_sha256"]
            and m["batch_key"] == key == fingerprint(["catforge", category, graph, m["version"]])
            and m["graph"] == graph and m["scope"]["project_id"] == "catforge"
            and m["scope"]["category_code"] == category and set(m["output_sha256"]) == FILES,
            "图包项目、品类、版本或登记摘要不一致")
    for name, expected in m["output_sha256"].items():
        require(digest(regular(path / name)) == expected, "图包文件已改变")
    return m, path


def current_entries(brain):
    rows = brain.sql("SELECT json_build_array(slug,compiled_truth,frontmatter->>'catforge_graph') "
                     f"FROM pages WHERE source_id={literal(brain.t.source)} AND deleted_at IS NULL "
                     "AND slug LIKE 'sources/catforge-%-current'")
    heads, pointers = {}, {}
    for row in rows.splitlines():
        slug, body, graph = json.loads(row)
        state = json.loads(body.strip().split("\n\n")[-1])
        require(state["graph"] == graph and graph not in heads
                and slug == f"sources/catforge-{graph}-current", "入口归属不明或重复")
        heads[graph] = state
        pointers[slug] = hashlib.sha256(body.encode()).hexdigest()
    require(heads, "未找到在用图入口")
    return heads, pointers


def inspect_storage(brain, settings):
    """Locate by exact live keys, never walk unregistered history or choose by age."""
    heads, pointers = current_entries(brain)
    roots = [Path(p) for p in settings["package_roots"]]
    require(roots and all(p.is_dir() and p.resolve() == p for p in roots), "图包根目录无效")
    selected, catalog = settings.get("graph"), {}
    require(not selected or selected in heads, "登记图不在当前入口")
    sizes = dict(current=0, previous=0, candidate=0)
    previous = 0
    for graph, state in heads.items():
        require(re.fullmatch("[a-z][a-z0-9-]*", graph), "无效图码")
        key = state["batch"]
        for role in ("current", "previous", "candidate"):
            if not key or (role == "candidate" and selected != graph):
                break
            require(re.fullmatch("[a-f0-9]{64}", key) and key not in catalog, "版本链异常")
            hits = [r / graph / key for r in roots if (r / graph / key).exists()]
            if not hits and role == "candidate":
                break
            require(len(hits) == 1, "图包缺失或存在多份 " + key)
            path = hits[0]
            m = read(regular(path / "manifest.json"))
            catalog[key] = dict(path=str(path), manifest_sha256=fingerprint(m))
            archive(catalog, key, settings["category_code"], graph)
            if role == "current":
                require(fingerprint(m) == state["manifest_sha256"], "在线图包摘要不一致")
            if role == "previous":
                previous += 1
            sizes[role] += sum((path / name).stat().st_size for name in FILES | {"manifest.json"})
            key = m["previous"]
    return dict(status="inspected", run_id=settings["run_id"], brain_id=brain.t.expected_brain_id,
                current=len(heads), previous=previous, pointers=fingerprint(pointers), catalog=catalog,
                database=database_usage(brain), package_bytes=sizes)


def inventory(settings, heads):
    """All active graphs must be covered. Only the selected graph's grandparent is eligible."""
    graph, catalog = settings["graph"], settings["catalog"]
    keep = {}
    for name, state in heads.items():
        key = state["batch"]
        current = archive(catalog, key, settings["category_code"], name)
        require(fingerprint(current[0]) == state["manifest_sha256"], "当前入口摘要与登记图包不同")
        keep[key] = current
        prior = current[0]["previous"]
        if prior:
            require(prior != key, "前版指向自身")
            keep[prior] = archive(catalog, prior, settings["category_code"], name)
    current = heads[graph]["batch"]
    prior = keep[current][0]["previous"]
    require(prior and prior in keep, "没有可用的回滚版")
    old = keep[prior][0]["previous"]
    require(old and old not in keep and set(catalog) == set(keep) | {old}, "待回收版本不唯一或仍在使用")
    retired = archive(catalog, old, settings["category_code"], graph)
    require(not retired[0]["previous"] or retired[0]["previous"] not in set(catalog),
            "版本链出现循环")
    require({p.name for p in retired[1].iterdir()} == FILES | {"manifest.json"}, "旧版含未登记文件")
    for m, path in keep.values():
        # previous is lineage metadata, not a data dependency. Other dependencies are live.
        data = json.dumps({k: v for k, v in m.items() if k != "previous"})
        require(old not in data and fingerprint(retired[0]) not in data, "其他图仍依赖旧版")
        with (path / "fact-references.jsonl").open() as refs:
            for line in refs:
                require(old not in json.loads(line)[1], "事实引用仍指向旧版")
    return keep[current], keep[prior], retired


def row_hash(path):
    with path.open("rb") as f:
        signatures = sorted(hashlib.sha256(row.removesuffix(b"\n")).hexdigest() for row in f)
    return hashlib.sha256("".join(signatures).encode()).hexdigest()


def proof(brain, package, cfg, options):
    m, path = package
    _, _, _, projection, _ = read_archive(m["scope"], options, cfg, path)
    require(not any(projection.missing(brain)), "原生页面、关系或证据不完整")
    return Batch(m["batch_key"], m["graph"], projection.tag, fingerprint(m),
                 len(projection.pages), len(projection.links),
                 row_hash(path / "nodes.jsonl"), row_hash(path / "edges.jsonl"))


def exclusive(path):
    return lease(path, exclusive=True)


def remove_exact(path, files, *, resume=False):
    """Only remove registered children. Never traverse or recursively remove the directory."""
    require(path == path.resolve() and not path.is_symlink() and set(files) == FILES | {"manifest.json"},
            "图包路径或成员发生变化")
    if resume and not path.exists():
        return
    names = {p.name for p in path.iterdir()}
    require(names == set(files) or (resume and names < set(files)), "图包成员发生变化")
    for name in names:
        require(digest(regular(path / name)) == files[name], "待回收文件已改变")
    for name in sorted(names, key=lambda n: n == "manifest.json"):
        regular(path / name).unlink()
    path.rmdir()


def maintain(brain, settings, journal):
    heads, pointers = current_entries(brain)
    graph = settings["graph"]
    require(re.fullmatch("[a-z][a-z0-9-]{0,120}", graph) and graph in heads, "图码不在当前入口")
    approved = settings.get("plan_sha256")
    apply = "plan_sha256" in settings
    if apply:
        require(approved and settings["approval"]["decision"] == "approved"
                and settings["approval"]["reference"].strip() and settings["approval"]["readers_drained"] is True,
                "缺少批准或读者未退出")
    record = journal / ("retention-" + graph + ".json")
    context = fingerprint({k: v for k, v in settings.items() if k not in ("plan_sha256", "approval")})
    last = read(regular(record)) if record.exists() else {}
    if last and last["status"] != "verified":
        require(approved and last["plan_sha256"] == approved and last["context"] == context,
                "有未完成回收，须使用原计划恢复")
    if approved and last.get("plan_sha256") == approved:
        require(last["context"] == context and last["pointers"] == fingerprint(pointers),
                "入口或部署已变化，不能复用回执")
        if last["status"] == "verified":
            return dict(last, reused=True)
    verify = read(pinned(settings["verified"]))
    confirm_delivery(read(pinned(settings["published"])), verify)
    require(verify["brain_id"] == brain.t.expected_brain_id and verify["source"] == brain.t.source
            and verify["current_entry"] == f"sources/catforge-{graph}-current"
            and verify["manifest_sha256"] == heads[graph]["manifest_sha256"]
            and verify["entry"] == heads[graph]["entry"], "验收记录不属于当前入口")
    options = settings["options"]
    require(options["graph_code"] == graph, "图配置不符")
    cfg = projection_config(load_config(pinned(settings["fact_config"]))[0], options)
    require(cfg["publish"]["source_id"] == brain.t.source
            and cfg["publish"]["expected_target_name"] == brain.t.name, "发布目标不符")
    if last and last["status"] != "verified":
        plan = {k: v for k, v in last.items() if k not in ("before", "status", "plan_sha256")}
        require(fingerprint(plan) == approved, "回收断点已损坏")
        batches = [Batch(**row) for row in plan["proofs"]]
        tag = batches[-1].tag
        if brain.sql(f"SELECT count(*) FROM links WHERE link_source={literal(tag)}") == "0":
            # Commit may have succeeded before the process wrote its receipt.
            brain.sql(retirement_sql(brain.t.source, pointers, batches, apply=False, recovered=True))
            for key in plan["retained"]:
                package = archive(settings["catalog"], key, settings["category_code"], graph)
                proof(brain, package, cfg, options)
            folder = Path(settings["catalog"][plan["retire"]]["path"])
            remove_exact(folder, plan["files"], resume=True)
            result = dict(last, status="verified", after=database_usage(brain))
            write_state(record, result)
            return result
        require(last["status"] == "pending", "回收后关系重新出现")
    packages = inventory(settings, heads)
    batches = [proof(brain, package, cfg, options) for package in packages]
    m, folder = packages[2]
    files = dict(m["output_sha256"], **{"manifest.json": digest(folder / "manifest.json")})
    plan = dict(run_id=settings["run_id"], context=context, graph=graph, brain_id=brain.t.expected_brain_id,
                pointers=fingerprint(pointers), retained=[b.key for b in batches[:2]], retire=batches[2].key,
                pages=batches[2].nodes, links=batches[2].edges, files=files,
                proofs=[vars(b) for b in batches], file_bytes=sum((folder / name).stat().st_size for name in files))
    stamp = fingerprint(plan)
    before = database_usage(brain)
    if apply:
        require(approved == stamp, "回收计划已过期")
    sql = retirement_sql(brain.t.source, pointers, batches, apply=apply)
    if not apply:
        brain.sql(sql)
        return dict(plan, status="preview", plan_sha256=stamp, before=before)
    state = dict(plan, plan_sha256=stamp, before=before, status="pending")
    write_state(record, state)
    brain.sql(sql)
    write_state(record, dict(state, status="database_committed"))
    for package in packages[:2]:
        proof(brain, package, cfg, options)
    require(current_entries(brain)[1] == pointers, "回收后入口发生变化，保留旧图包")
    remove_exact(folder, files)
    result = dict(state, status="verified", after=database_usage(brain))
    write_state(record, result)
    return result


def run_retention(deployment, request, expected):
    raw = deployment.read_bytes()
    settings = json.loads(raw)
    require(hashlib.sha256(raw).hexdigest() == expected
            and settings["action"] in ("inspect_graph_storage", "manage_graph_retention", "manage_pool_details")
            and not request.is_symlink() and read(request) == dict(action=settings["action"],
              run_id=settings["run_id"], deployment_sha256=expected), "回收任务单与登记部署不符")
    require(settings["program"] == (CODE / "SOURCE_COMMIT").read_text().strip(), "回收程序版本已变化")
    if settings["action"] == "manage_pool_details":
        from pool_retention import retire_details
        with exclusive(Path(settings["lease"])):
            return retire_details(settings)
    target = Target.load(pinned(settings["target"]))
    brain = Brain(target)
    require(target.expected_brain_id and target.expected_brain_id == settings["brain_id"]
            and brain.preflight()["action"] == "reuse", "目标实例身份或状态不符")
    journal = brain.home / "catforge-fact-releases"
    with exclusive(journal / "publish.lock"), exclusive(Path(settings["lease"])):
        require(digest(deployment) == expected, "登记部署已变化")
        if settings["action"] == "inspect_graph_storage":
            return inspect_storage(brain, settings)
        require(settings.get("capacity"), "缺少回收空间预算")
        capacity(settings["capacity"])
        return maintain(brain, settings, journal)
