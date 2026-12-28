"""Run an isolated, signed pilot or a pilot-gated full induction via OpenClaw."""
import argparse
from collections import Counter
import fcntl
from pathlib import Path
import subprocess
import sys
import time
import uuid

from claim_checks import project, summarize, verify, verify_review
from claim_induction import ROOT, comparisons, induce, packed
from claim_review import review, screen
from claim_source import from_intake
from intake import identifier, read, require, verified_materials
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "induce_common_claims"
CONFIG = ROOT / "configs/sku-profile/claim-grouping.json"


def program_hash():
    modules = ("claim_induction", "claim_source", "claim_order", "claim_checks", "claim_review", "intake",
               "intake_check", "run", "start", "../sku_profiles/model_api", "../sku_profiles/analysis",
               "../sku_profiles/sku_openclaw", "../claim_groups/encoder", "../claim_groups/group")
    return fingerprint([digest(CONFIG)] + [digest(Path(__file__).parent / (m + ".py")) for m in modules])


def gate(cfg, population):
    selected = set(cfg["skus"])
    require(selected and len(selected) == len(cfg["skus"]) and selected <= population, "批次范围无效")
    if selected != population:
        require(not cfg.get("pilot"), "小样不能冒用全量签收")
        return "pilot"
    approval = cfg.get("pilot")
    require(approval, "全量须先通过独立小样验收")
    record = read(Path(approval["path"]), approval["sha256"])
    path = Path(record["manifest"])
    report = read(path, record["sha256"])
    order = report["order"]
    require(record["decision"] == "pass" and all(record["checks"].get(k) is True
            for k in ("common", "routes", "unique", "negative", "scope", "secondary"))
            and order["stage"] == "pilot" and report["status"] == "candidate"
            and order["pipeline"] == signature(cfg) and set(report["skus"]) < population
            and len(report["brands"]) >= 2 and report["counts"].get("跨品牌")
            and digest(path.parent / "graph.json") == report["graph_sha256"], "小样未通过或运行条件已改变")
    return "full"


def signature(cfg):
    return fingerprint({k: cfg[k] for k in ("program_sha256", "manifest_sha256", "model", "size")})


def prepare(path, checksum):
    cfg = read(path, checksum)
    session = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "版本或动作不符")
    require(1 <= cfg["workers"] <= 16 and 1 <= cfg["size"] <= 100, "并发或批大小无效")
    manifest = read(Path(cfg["manifest"]), cfg["manifest_sha256"])
    stage = gate(cfg, set(manifest["accepted"]))
    order = dict(run_id=session, action=ACTION, stage=stage, count=len(cfg["skus"]),
                 pipeline=signature(cfg), plan_sha256=checksum)
    return cfg, order, manifest["scope"], path.parent / "claims" / session


def arrange_with(model_dir, folder):
    sys.path.insert(0, str(ROOT / "tools/claim_groups"))
    from encoder import Encoder, cached_vectors
    from group import cluster
    settings = read(CONFIG)
    encoder = Encoder(model_dir, settings["encoder"])
    opts = settings["grouping"]

    def arrange(mapping):
        keys = sorted(mapping, key=lambda k: (fingerprint(mapping[k]), k))
        if len(keys) <= 1:
            return keys
        vectors, _ = cached_vectors([mapping[k] for k in keys], encoder, folder / "vectors.sqlite",
                                    settings["encoder"]["batch_size"])
        groups, _, _ = cluster(vectors, keys, opts["join_similarity"], opts["review_margin"])
        return [keys[i] for group in groups for i in group]
    return arrange


def requester(model, folder, prior=None, approved=None):
    from model_api import deepseek
    folder.mkdir(exist_ok=True)

    def ask(stage, instruction, data):
        prompt = instruction + "\n" + packed(data)
        key = fingerprint([model, stage, prompt])
        path = folder / (key + ".json")
        if path.exists():
            saved = read(path)
            require(saved["prompt"] == key and saved["sha256"] == fingerprint(saved["answer"]), "模型缓存损坏")
            return saved["answer"]
        if prior and key in prior[1]:
            previous = read(prior[0] / path.name, prior[1][key])
            require(previous["prompt"] == key and previous["stage"] == stage
                    and previous["sha256"] == fingerprint(previous["answer"]), "旧请求摘要不符")
            write_state(path, dict(previous, usage={}, reused=True))
            return previous["answer"]
        if approved and key in approved:
            pin = approved[key]
            previous = read(Path(pin["path"]), pin["sha256"])
            require(previous["prompt"] == key and previous["stage"] == stage
                    and previous["sha256"] == fingerprint(previous["answer"]), "历史品类请求已变化")
            write_state(path, dict(previous, usage={}, reused=True))
            return previous["answer"]
        for attempt in range(2):
            usage = {}
            start = time.monotonic()
            entry = dict(stage=stage, prompt=key, size=len(data), usage=usage)
            try:
                answer = deepseek(prompt, dict(model=model, timeout_seconds=150, max_output_tokens=9000, _usage=usage))
            except (ValueError, RuntimeError, KeyError, TimeoutError) as exc:
                entry["error"] = type(exc).__name__
                write_state(folder / ("failure-" + uuid.uuid4().hex + ".json"), entry)
                if attempt:
                    raise
                time.sleep(2)
                continue
            entry.update(elapsed=round(time.monotonic() - start, 2), sha256=fingerprint(answer), answer=answer)
            write_state(path, entry)
            return answer
    return ask


def usage(folder):
    calls, tokens = Counter(), Counter()
    for path in folder.glob("*.json"):
        data = read(path)
        suffix = "_reused" if data.get("reused") else "_failed" if "error" in data else ""
        calls[data["stage"] + suffix] += 1
        tokens.update(data["usage"])
    return dict(calls=dict(calls), tokens=dict(tokens))


def worker(path, checksum, request):
    cfg, order, scope, out = prepare(path, checksum)
    require(read(request) == order, "任务单内容不符")
    out.mkdir(parents=True, exist_ok=True)
    registration = out / "order.json"
    if registration.exists():
        require(read(registration) == order, "不可复用其他批次")
    else:
        write_state(registration, order)
    require(not (out / "manifest.json").exists(), "已封存")
    skus = set(cfg["skus"])
    docs = [d for d in verified_materials(Path(cfg["manifest"]), cfg["manifest_sha256"])
            if d["identity"]["sku"] in skus]
    sources = dict(pair for d in docs for pair in from_intake(d))
    require({s["identity"]["sku"] for s in sources.values()} == skus, "机型没有可查的原栏")
    prior = None
    if cfg.get("resume_calls"):
        cache = cfg["resume_calls"]
        index = Path(cache["path"])
        meta = read(index, cache["sha256"])
        require(meta["manifest_sha256"] == cfg["manifest_sha256"] and meta["skus"] == sorted(skus),
                "缓存范围不符")
        prior = index.parent / "calls", meta["requests"]
    ask = requester(cfg["model"], out / "calls", prior, cfg.get("approved_calls"))
    decisions, aliases, audit = induce(sources, arrange_with(Path(cfg["model_dir"]), out), ask,
                                       cfg["workers"], cfg["size"])
    topics = screen(aliases, ask, cfg["workers"])
    rows, checks = review(sources, decisions, topics, ask, cfg["workers"])
    audit.update(checks)
    audit["provisional"] = dict(aliases=aliases)
    names = {c["name"] for r in rows.values() for c in r["claims"]}
    graph = project(scope, sources, rows, {k: k for k in sorted(names)})
    # The comparison is a separate view, never the product's promise.
    unions = screen(comparisons(graph, audit["hints"]), ask, cfg["workers"])
    audit["comparison_names"] = {k: v for k, v in unions.items() if k != v}
    summarize(graph, audit["comparison_names"])
    graph["schema"] = "checked-claims-v2"
    write_state(out / "audit.json", audit)
    write_state(out / "graph.json", graph)
    verify_review(graph, audit)
    counts = verify(read(out / "graph.json"), docs, scope)
    report = dict(order=order, status="candidate", scope=scope, skus=sorted(skus),
                  brands=sorted({d["identity"]["brand"] for d in docs}), counts=counts,
                  graph_sha256=digest(out / "graph.json"), audit_sha256=digest(out / "audit.json"),
                  usage=usage(out / "calls"))
    write_state(out / "manifest.json", report)
    return dict(status=report["status"], counts=counts, usage=report["usage"])


def execute(deployment, checksum, agent, workspace):
    cfg, order, scope, out = prepare(deployment, checksum)
    session = order["run_id"]
    folder = deployment.parent / "orders" / session
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        request = submit(agent, workspace, folder, session, "order", order, task="通用卖点归纳")
        path = out / "manifest.json"
        if not path.exists():
            subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("start.py")),
                            str(deployment), "--await-claim-order", checksum, "--request", str(request)], check=True)
        report = read(path)
        require(report["order"] == order and report["scope"] == scope and report["skus"] == sorted(cfg["skus"])
                and digest(out / "audit.json") == report["audit_sha256"], "批次回读失败")
        docs = (d for d in verified_materials(Path(cfg["manifest"]), cfg["manifest_sha256"])
                if d["identity"]["sku"] in report["skus"])
        graph = read(out / "graph.json", report["graph_sha256"])
        verify_review(graph, read(out / "audit.json", report["audit_sha256"]))
        counts = verify(graph, docs, scope)
        require(counts == report["counts"] and report["status"] == "candidate", "回读结果改变")
        payload = dict(run_id=session, status=report["status"], manifest_sha256=digest(path), count=order["count"])
        submit(agent, workspace, folder, session, "ack", payload, task="通用卖点归纳")
        print(packed(payload), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    execute(args.deployment.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
