"""First CR-05 candidate from sealed category inputs. This module cannot switch a reader."""
import json

from intake import identifier, read, require
from peer_board import Inputs
from peer_program import calculate
from peer_tracking import validate
from run import digest, fingerprint, write_state


def from_order(data, graph, rules=None):
    """Keep the same business facts and proof references as the full purpose order."""
    from chain_inputs import parameters
    keys = sorted(graph["nodes"])
    require(keys == sorted(data["skus"]) == sorted(data["docs"]), "首次竞品必须使用完整品类")
    capacity = data["config"]["market"]["capacity_field"]
    # A purpose projection may omit a form not mentioned in a selling point.
    facts = parameters(data["fact_plan"], data["scope"], data["roster"])
    attrs, passages = {}, {}
    for k in keys:
        row = data["roster"][k]
        attrs[k] = {**facts[k], **row, capacity: data["markets"]["members"][k].get("capacity")}
        passages[k] = {ref: t[1] for ref, t in data["docs"][k]["passages"].items() if t[1]}
    return dict(graph=graph, markets=data["markets"], purposes=data["purposes"], capacity=capacity,
                attributes=attrs, passages=passages, weekly=data["weekly"], comparison_rules=rules)


def initial(source, scope):
    from tools.graph_refresh.product_board import prices
    graph = source["graph"]
    require(graph["schema"] == "category-purpose-peers-v3" and scope == graph["scope"]
            == source["markets"]["scope"] == source["purposes"]["scope"], "首次竞品图身份或版本不符")
    validate(graph["tracking"]["policy"])
    rules = source.get("comparison_rules")
    if rules:
        require(rules["project_id"] == scope["project_id"], "竞品配置不属于该项目")
    attrs = source["attributes"]
    require(attrs and graph["nodes"].keys() <= attrs.keys() and
            all(type(r["own"]) is bool and r["brand_name"] and r["model_name"]
                and r.get("model_code", k) == k and r.get("category_code", scope["category_code"])
                == scope["category_code"] for k, r in attrs.items()), "机型身份缺失或跨品类")
    for k, node in graph["nodes"].items():
        row = attrs[k]
        require((node["own"], node["brand"], node["model"]) ==
                (row["own"], row["brand_name"], row["model_name"]), "画像与竞品输入身份冲突")
    data = Inputs(graph=graph, markets=source["markets"], purposes=source["purposes"],
                  capacity=source["capacity"], attributes=attrs, passages=source["passages"],
                  scope={k: dict(own=v["own"]) for k, v in attrs.items()},
                  prices=prices((dict(data=r) for r in source["weekly"]), graph["tracking"]["weeks"][-4:]))
    if rules:
        data["comparison_rules"] = rules
    result = calculate(data, set(attrs))
    return dict(schema="initial-product-board-v1", status="candidate", scope=scope,
                source=fingerprint(source), tracking=result.board, verification=result.verification)


def save(path, candidate):
    if not path.exists():
        write_state(path, candidate)
    require(read(path) == candidate, "首次竞品结果或输入已变化，须换批次")
    return dict(path=str(path), sha256=digest(path))


def start(deployment, request, settings):
    run = identifier(settings["run_id"])
    scope = settings["research_scope"]
    require(request and read(request) == dict(action="build_product_board", run_id=run,
            category_code=scope["category_code"], deployment_sha256=digest(deployment)),
            "首次竞品任务单不匹配")
    ref = settings["product_inputs"]
    source = read(deployment.parent / ref["path"], ref["sha256"])
    output = deployment.parent / settings["workspace"] / run
    output.mkdir(parents=True, exist_ok=True)
    return save(output / "product-board.json", initial(source, scope))


def finish_category(deployment, settings, work, state):
    """The older brand package does not establish the official CR-05 result."""
    if state.get("stages", {}).get("competitors", {}).get("status") != "verified":
        return state
    scope = settings["research_scope"]
    ref = settings.get("product_inputs")
    if not ref:
        status = dict(status="awaiting_purpose_graph", category_code=scope["category_code"])
    else:
        source = read(deployment.parent / ref["path"], ref["sha256"])
        identity = source["graph"]["scope"]
        facts = read(work / "facts/manifest.json")
        pool = read(work / "excel-scope.json")
        own = set(pool["anchors"])
        require(all(identity[k] == scope[k] for k in ("project_id", "category_code"))
                and identity["fact_snapshot"] == facts["batch_key"]
                and identity["category_code"] == facts["category"]
                and set(source["attributes"]) == own | set(pool["candidates"])
                and all(r["own"] == (k in own) for k, r in source["attributes"].items()),
                "竞品与品类事实批次、身份或范围不一致")
        status = dict(status="candidate", **save(work / "product-board.json", initial(source, identity)))
    write_state(work / "product-board-status.json", status)
    print(json.dumps(status, ensure_ascii=False))
    return dict(state, product_board=status)
