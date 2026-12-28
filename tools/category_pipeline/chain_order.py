"""OpenClaw orders for isolated candidate graphs, with a same-version cross-brand pilot gate."""
import argparse
from pathlib import Path

import chain_inputs
import claim_order
import need_order
from claim_induction import packed
from intake import identifier, read, require
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "compare_category_values"
TASK = "品类价值、量价、战场、竞品、市场角色与增量复验"
STAGES = ("values", "markets", "fields", "peers", "roles", "chain")
PINS = ("needs_sha256", "report_sha256", "facts_sha256", "metrics_sha256", "config", "model")


def program_hash():
    root = Path(__file__).parent
    modules = ("chain_inputs", "chain_order", "chain_stages", "chain_check", "segment_market", "market_policy",
               "segment_verify", "field_links", "field_verify", "peer_links", "peer_verify",
               "market_roles", "role_verify", "value_induction", "value_verify")
    return fingerprint([need_order.program_hash(), {k: digest(root / (k + ".py")) for k in modules}])


def signature(cfg):
    return fingerprint([cfg["program_sha256"], {k: cfg[k] for k in PINS}])


def approved(cfg, population):
    selected = set(cfg["skus"])
    require(selected and len(selected) == len(cfg["skus"]) and selected <= population, "范围为空、重复或越界")
    record = cfg.get("pilot")
    if selected != population:
        require(not record, "小样不能引用全量审批")
        return None
    require(record, "全量必须先独立验收小样")
    proof = read(Path(record["path"]), record["sha256"])
    require(proof["decision"] == "pass" and proof["reviewer"] and all(
        proof["checks"].get(k) is True for k in STAGES), "小样未通过")
    path = Path(proof["manifest"])
    rp = read(path, proof["sha256"])
    order = rp["order"]
    require(order["stage"] == "pilot" and order["action"] == ACTION and order["pipeline"] == signature(cfg)
            and rp["status"] == "candidate" and len(set(rp["brands"])) > 1
            and 1 < len(set(rp["skus"])) == len(rp["skus"]) == order["count"]
            and set(rp["skus"]) < population and rp["counts"]["chain"]["verified_trials"] == 2,
            "小样程序、范围或运行条件不符")
    require(read(Path(proof["ack"]), proof["ack_sha256"]) == receipt(order, proof["sha256"]), "小样未核收")
    for name in STAGES:
        require(digest(path.parent / (name + ".json")) == rp["files"][name], "小样结果发生改变")
    return read(path.parent / "values.json", rp["files"]["values"])["plan"]


def prepare(path, checksum):
    cfg = read(path, checksum)
    run_id = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "动作或程序已改变")
    require(type(cfg["workers"]) is int and 1 <= cfg["workers"] <= 12, "并行数无效")
    _, _, _, prior = chain_inputs.sources(cfg)
    seed = approved(cfg, set(prior["skus"]))
    order = dict(run_id=run_id, action=ACTION, stage="pilot" if seed is None else "full",
                 count=len(cfg["skus"]), pipeline=signature(cfg), plan_sha256=checksum)
    return cfg, order, seed, path.parent / "chain" / run_id


def prior_calls(cfg):
    resume = cfg.get("resume_calls")
    if not resume:
        return None
    file = Path(resume["path"])
    index = read(file, resume["sha256"])
    order = read(file.parent / "order.json")
    old = read(file.parent.parent.parent / "plan.json", order["plan_sha256"])
    require(order["action"] == old["action"] == ACTION and order["run_id"] == file.parent.name == old["run_id"]
            and all(old[k] == cfg[k] for k in PINS) and sorted(old["skus"]) == sorted(cfg["skus"]),
            "旧请求范围或版本不符")
    return file.parent / "calls", index["requests"]


def receipt(order, pin):
    return dict(run_id=order["run_id"], status="candidate", manifest_sha256=pin, count=order["count"])


def _register(out, order):
    registration = out / "order.json"
    if registration.exists():
        require(read(registration) == order, "不得覆盖其他任务")
    else:
        require(set(out.iterdir()) == {out / ".lock"}, "任务目录已占用")
        write_state(registration, order)
    require(not (out / "calls").is_symlink(), "不得重定向缓存")


def collect(cfg, order, seed, out):
    from chain_stages import HANDLERS, no_model
    require(tuple(HANDLERS) == STAGES, "缺少阶段")
    data = chain_inputs.load(cfg)
    brands = sorted({d["identity"]["brand"] for d in data["docs"].values()})
    require(len(brands) > 1, "须跨品牌")
    if seed:
        data["value_seed"] = seed
    report = out / "manifest.json"
    previous = read(report) if report.exists() else None
    counts, files = {}, {}
    for name, (generate, verify) in HANDLERS.items():
        path = out / (name + ".json")
        if not path.exists():
            require(previous is None, "封存产物缺失")
            ask = claim_order.requester(cfg["model"], out / "calls", prior_calls(cfg),
                                        cfg.get("approved_calls")) if name == "values" else no_model
            result = generate(data, ask, cfg["workers"])
            write_state(path, result)
        files[name] = digest(path)
        node = read(path, files[name])
        counts[name] = verify(node, data)
        data[name] = node
        print(name, packed(counts[name]), flush=True)
    expected = dict(order=order, scope=data["scope"], status="candidate", skus=data["skus"], brands=brands,
                    files=files, counts=counts, usage=claim_order.usage(out / "calls"))
    if previous is None:
        write_state(report, expected)
    require(read(report) == expected, "封存结果回验失败")
    return digest(report)


def execute(path, checksum, agent, workspace):
    cfg, order, seed, out = prepare(path, checksum)
    folder = path.parent / "orders" / order["run_id"]
    with need_order.isolated(folder), need_order.isolated(out):
        task = submit(agent, workspace, folder, order["run_id"], "order", order, task=TASK)
        require(read(task) == order, "任务登记内容不符")
        _register(out, order)
        pin = collect(cfg, order, seed, out)
        require(prepare(path, checksum)[1] == order and read(out / "order.json") == order, "批次回读不符")
        response = receipt(order, pin)
        submit(agent, workspace, folder, order["run_id"], "ack", response, task=TASK)
        print(packed(response), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
