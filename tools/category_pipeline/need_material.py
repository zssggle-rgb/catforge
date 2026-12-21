"""One purchase question, with immutable SKU facts and reversible category projections."""
from collections import defaultdict, deque

from intake_check import require
from run import fingerprint

AXES = ("audiences", "tasks", "scenes", "concerns", "standards")


def mixed(keys, products):
    """Stable brand interleave. Model payloads never contain the lookup keys."""
    brands = defaultdict(deque)
    for key in sorted(keys, key=fingerprint):
        brands[products[key.partition("/")[0]]["identity"]["brand"]].append(key)
    active = deque(brands[b] for b in sorted(brands, key=fingerprint))
    while active:
        queue = active.popleft()
        yield queue.popleft()
        if queue:
            active.append(queue)


def _matches(sku, refs, cc):
    hits = {}
    for ref in refs:
        slot, _, fragment = ref.partition(".")
        key = sku + "/" + slot
        item = cc["slots"].get(key)
        if item:
            for index, claim in enumerate(item["decision"]["claims"]):
                if claim["ref"] == fragment:
                    hits.setdefault(key, set()).add(index)
    return {k: sorted(v) for k, v in hits.items()}


def collect(scope, docs, cc):
    require(scope == cc["scope"], "通用卖点批次不符")
    products, questions = {}, {}
    for doc in sorted(docs, key=lambda d: d["identity"]["sku"]):
        ident = doc["identity"]
        sku = ident["sku"]
        require(sku not in products and all(ident[k] == v for k, v in scope.items()), "混入重复或跨范围机型")
        g = {k: group["value"] for k, group in doc["groups"].items()}
        audiences = {k: dict(source=v, codes=[]) for k, v in g["facts"]["source_slots"].items()
                     if v["kind"] == "audience_text"}
        benefits = {s: dict(source=point, questions=[]) for s, point in g["product"]["points"].items()}
        products[sku] = dict(identity=ident, source_sha256=doc["source_sha256"], audiences=audiences,
                             benefits=benefits)
        reasons = g["reasons"]
        for r, q in sorted(g["demand"]["directions"].items()):
            links = g["links"]["rows"][r]
            for s, edge in links["edges"].items():
                if edge["role"] == "直接回应":
                    benefits[s]["questions"].append(sku + "/" + r)
            require(q["compare"] == links["standard"] and q["scene"] == links["context"], "题内比较依据冲突")
            questions[sku + "/" + r] = dict(
                source=q, links=links, whole=sorted(k for k, v in reasons["whole"].items() if r in v["standards"]),
                driver=reasons["drivers"].get(r), claims=_matches(sku, q["refs"], cc),
                codes={axis: [] for axis in AXES})
    return dict(schema="category-needs-v1", scope=scope, products=products, questions=questions,
                catalogue={axis: {} for axis in AXES}, review_status="candidate",
                confidence="厂家明示与需求推断分列。问题归属为候选，同片段仅供追溯，未核实不代表无此能力。")


def materials(graph, docs, quotes=False):
    audience, fields = {}, {}
    by_sku = {d["identity"]["sku"]: d for d in docs}
    for sku, product in graph["products"].items():
        for slot, rec in product["audiences"].items():
            raw = rec["source"]
            audience[sku + "/" + slot] = [raw["description"] or raw["title"], {}]
    for key, rec in graph["questions"].items():
        sku, _, r = key.partition("/")
        doc = by_sku[sku]
        q, link = rec["source"], rec["links"]
        points = doc["groups"]["product"]["value"]["points"]
        benefits = sorted({points[s]["benefit"] for s, e in link["edges"].items() if e["role"] == "直接回应"})
        fields[key] = [q[k] for k in ("question", "task", "scene", "concern", "compare")] + [link["state"], benefits]
        if quotes:
            fields[key].append([doc["passages"][ref][1] for ref in q["refs"]])
        for ref in q["audience"]:
            slot, text = doc["passages"][ref]
            audience[sku + "/" + slot][1][r] = [q["question"], q["compare"], text]
    return audience, fields


def code(scope, axis, name):
    return "ND-" + fingerprint([scope["project_id"], scope["category_code"], axis, name])[:20]


def project(graph, assignments):
    """Build both directions from one accepted set. No inferred links between sibling members."""
    products, questions, scope = graph["products"], graph["questions"], graph["scope"]
    catalogue = {axis: {} for axis in AXES}
    for key, dims in sorted(assignments.items()):
        sku, _, slot = key.partition("/")
        is_q = key in questions
        item = questions[key] if is_q else products[sku]["audiences"][slot]
        for axis, labels in dims.items():
            codes = []
            for label in sorted(set(labels)):
                ident = code(scope, axis, label)
                codes.append(ident)
                node = catalogue[axis].setdefault(ident, dict(name=label, members=[], questions=[]))
                require(label == node["name"], "目录编号碰撞")
                if is_q:
                    node["questions"].append(key)
                if not is_q or axis != "audiences":
                    node["members"].append(key)
            if is_q:
                item["codes"][axis] = sorted(codes)
            else:
                item["codes"] = sorted(codes)
    for nodes in catalogue.values():
        for node in nodes.values():
            node["skus"] = sorted({k.partition("/")[0] for k in node["members"]})
            node["brands"] = sorted({products[s]["identity"]["brand"] for s in node["skus"]})
    graph["catalogue"] = catalogue
