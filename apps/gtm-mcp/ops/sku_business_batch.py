"""Offline preparation and read-back of the same 1.3 workflow used by the client."""
import argparse
import asyncio
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from catforge_gtm.catalog import canonical_hash, require
from catforge_gtm.category_pack import configured
from catforge_gtm.public_contract import Competition
from catforge_gtm.release import load_collection
from catforge_gtm.sku_brief import EDITORIAL, inputs, materials, pinned_bundle, product_context
from catforge_gtm.sku_competition import Study, select, study


def prepare(snapshot, query, *, enriched=False):
    require(query.view == "sku_report" and query.category_code == snapshot.scope.category_code,
            "指定品类的单款报告查询")
    group = study(snapshot, query.own, query.peer_skus, query.channel, top_n=query.top_n)
    key, evidence = materials(snapshot, group.products)
    require(evidence, "无可用于专家分析的厂家依据")
    data = dict(identity=key, category_code=snapshot.scope.category_code, claims=inputs(evidence))
    if enriched:
        data["context"] = product_context(group)
    return data


def _check_binding(snapshot, query, raw, report, expected):
    peers = select(snapshot, query.own, query.peer_skus, query.top_n)
    book, biz = report.price_volume_analysis, report.business
    require(tuple(p.sku for p in report.products) == (query.own, *peers)
            and raw["scope"]["category_code"] == query.category_code and raw["version"] == snapshot.version
            and book.channel == query.channel and book.weeks == snapshot.weekly_edition.weeks[-8:], "回放范围不符")
    key, facts = materials(snapshot, report.products)
    require(biz and biz.identity == key, "回放产品依据不符")
    if expected is None:
        require(raw["status"] == "partial" and biz.method == "sku-business-v2"
                and biz.model is biz.review is biz.instructions is None
                and all(d.confidence == "coverage" for d in biz.decisions), "无包回放未降级")
        return
    item = expected.resolve(key, facts, product_context(report))
    require(biz.desk == item.desk, "业务审阅与指定成交版本不符")
    require(biz.method == item.method.replace("choice-brief-", "sku-business-")
            and (biz.model, biz.review, biz.instructions) == (item.model, item.review, item.instructions),
            "指定专家包身份不符或被静默降级")
    # A channel may reorder actions, but it must preserve each selected pair and the exact quotations.
    wanted = Counter((r.kind, tuple(facts[k] for k in r.refs), r.quotes)
                     for r in item.rows if r.kind in EDITORIAL)
    actual = Counter((d.kind, tuple(report.evidence_index[k] for k in d.evidence), d.quotes)
                     for d in biz.decisions if d.kind in EDITORIAL)
    require(actual == wanted, "回放审阅引文与指定专家包不符")


async def replay_one(snapshot, query, *, expected=...):
    """Mirror the service by default. Batch acceptance always supplies a bundle or explicit None."""
    from catforge_gtm.public_experts import _prepare, finish
    from catforge_gtm.public_legacy import IMPACT
    from ops.verify_sku_reports import check

    snapshots = {snapshot.scope.category_code: snapshot}
    context = SimpleNamespace(request=SimpleNamespace(headers={"authorization": "offline"}))

    async def run(q):
        return await finish(context, _prepare(snapshots, IMPACT, q, "offline"), q)

    brief = await run(query.model_copy(update={"detail": "brief"}))
    short = brief.structuredContent
    require(short["status"] in ("ok", "partial"), "缺少完整授权或画像")
    full = query.model_copy(update=dict(detail="full", analysis_id=short["analysis_id"], version=short["version"]))
    result = await run(full)
    raw, text = result.structuredContent, result.content[0].text
    require(raw["status"] == short["status"] and raw["analysis_id"] == short["analysis_id"]
            and raw["summary"] == short["summary"] and raw["version"] == short["version"], "简报解锁不一致")
    require(len(raw["report"]["sections"]) == 8, "缺失章节")
    repeat = await run(full)
    require(raw == repeat.structuredContent and text == repeat.content[0].text, "同版重放失败")
    x = Study.model_validate(raw["data"]["sku_report"])
    check(snapshot, x)
    if expected is not ...:
        _check_binding(snapshot, query, raw, x, expected)
    return text, raw


async def batch(snapshot, queries, target, mode):
    expected = pinned_bundle() if mode == "replay" else None
    target.mkdir(parents=True, exist_ok=False)
    for i, q in enumerate(queries):
        require(q.view == "sku_report" and q.category_code == snapshot.scope.category_code, "请求范围不符")
        path = target / f"{i:02}.json"
        if mode == "prepare":
            data = prepare(snapshot, q, enriched=True)
        else:
            text, data = await replay_one(snapshot, q, expected=expected)
            path.with_suffix(".md").write_text(text + "\n")
            print(i, data["status"], canonical_hash(data), flush=True)
        path.write_text(json.dumps(data, ensure_ascii=False))


async def generate(snapshot, queries, target, model, jobs):
    """One local factory batch. Only the isolated replay process uses its output."""
    from ops.sku_plan import compile_directory
    require(model and queries, "缺少已配置模型或查询")
    target.mkdir(parents=True, exist_ok=False)
    await batch(snapshot, queries, target / "inputs", "prepare")
    path = compile_directory(target / "inputs", target / "analysis", model, jobs)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    keys = {"CATFORGE_SKU_BRIEFS": str(path), "CATFORGE_SKU_BRIEFS_SHA256": digest}
    previous = {k: os.environ.get(k) for k in keys}
    os.environ.update(keys)
    try:
        await batch(snapshot, queries, target / "reports", "replay")
    finally:
        for k, value in previous.items():
            if value is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = value
    print("bundle", digest, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "replay", "generate"])
    parser.add_argument("release", type=Path)
    parser.add_argument("queries", type=Path, help="JSON array of authorised single-category SKU queries")
    parser.add_argument("target", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--jobs", type=int, choices=range(1, 7), default=3)
    args = parser.parse_args()
    queries = [Competition.model_validate(q) for q in json.loads(args.queries.read_bytes())]
    require(queries, "缺少查询")
    snapshot = configured(load_collection(args.release))[queries[0].category_code]
    if args.mode == "generate":
        asyncio.run(generate(snapshot, queries, args.target, args.model, args.jobs))
    else:
        asyncio.run(batch(snapshot, queries, args.target, args.mode))
