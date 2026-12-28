"""Run a private, reviewed single-SKU report from a release or locked MCP study."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

from catforge_gtm.catalog import Selector
from ops.export_sku_html import STYLE, period, report_filename
from ops.sku_competition_graph import project
from ops.sku_decision import check, digest, read
from ops.sku_decision_report import to_html
from ops.sku_manager_input import build, catalogue, commercial, resolve
from ops.sku_manager_model import Session, save
from ops.sku_manager_finish import finish, reconsider, report_for
from ops.sku_manager_review import assess

DEFAULT_REVISIONS = 16


def current_study(snapshots, value, category, channel):
    """Resolve exactly one authorised own product. Keep the factory's normal competitor selection."""
    from catforge_gtm import sku_report
    from catforge_gtm.public_report import subject
    from catforge_gtm.sku_brief import inputs, materials

    matches = []
    for key, snap in snapshots.items():
        if category and category != key:
            continue
        for lookup in ("sku", "model"):
            matches.extend((key, sku) for sku in snap.catalog.matching(
                Selector(value=value, role="own", lookup=lookup)))
    check(len(set(matches)) == 1, "没有唯一的授权本款，请确认品类和型号")
    code, sku = matches[0]
    snap = snapshots[code]
    snap.check_current()
    check(snap.weekly_edition is not None, "没有可用成交版本")
    if not channel:
        weeks = snap.weekly_edition.weeks[-8:]
        counts = Counter(r.channel for r in snap.catalog.retail.get(sku, ()) if r.week in weeks
                         and r.amount is not None and r.quantity is not None)
        check(counts, "无法自动选定有交易的渠道，请指定渠道")
        channel = min(counts, key=lambda k: (-counts[k], k))
    group = sku_report.study(snap, sku, None, channel)
    named = sku_report._names(snap, group.products)
    study = sku_report.analyze(snap, group, named)
    weeks = study.price_volume_analysis.weeks
    scope = dict(category_code=code, project_id=snap.scope.project_id, channels=[channel],
                 previous=[weeks[0], weeks[3]], current=[weeks[4], weeks[-1]])
    body = study.model_dump(mode="json")
    identity, proofs = materials(snap, group.products)
    archive = dict(identity=identity, category_code=code, claims=inputs(proofs))
    snap.check_current()
    return dict(view="sku_report", detail="full", version=snap.version, scope=scope,
                subjects=[subject(snap.catalog.products[sku], "own").model_dump(mode="json")],
                analysis_id=digest([scope, snap.version, body]), data={"sku_report": body}, archive=archive)


def checked_key(case):
    key = case.subject["sku"]
    check(key and Path(key).name == key and key not in (".", ".."), "无效产品编码")
    return key


def publish(case, work, target, *, limit=DEFAULT_REVISIONS, backend=None, feedback=None):
    """Only a reviewed report is exposed. Source data and revision drafts stay in work."""
    key = checked_key(case)
    check(not target.exists(), "请使用新目录，避免覆盖既有成品")
    folder = work / key
    session = Session(folder, **({"backend": backend} if backend else {}))
    candidate, history = assess(case, session, limit)
    case, candidate, history = finish(case, candidate, session, history, limit)
    if feedback is not None:
        case, candidate, history = reconsider(case, candidate, session, history, limit, feedback)
    check(history[-1]["passed"], "审稿未完成")
    report = report_for(case, candidate)
    html = to_html(report, case.scope, STYLE, period)
    file = report_filename({"subjects": [case.subject]}, case.label)
    receipt = dict(subject=case.subject, file=file, method=report.method, analysis_id=case.analysis,
                   version=case.version, category_code=case.code, source=case.source_hash,
                   channel=case.ledger["channel"], archive_passages=len(case.passages),
                   weeks=case.ledger["weeks"], project_id=case.scope.get("project_id"),
                   revisions=sum(x["digest"] != y["digest"] for x, y in zip(history, history[1:])),
                   model="codex-local-session" if backend is None else "injected",
                   status="reviewed", sha256=hashlib.sha256(html.encode()).hexdigest())
    receipt.update(graph_version=case.graph_version, board_version=case.board_version, product_ids=case.product_ids)
    receipt["report_sha256"] = digest(report.model_dump())
    profile = project(candidate, receipt, case.names, case.sources, case.ledger)
    receipt["profile_sha256"] = digest(profile.model_dump())
    if feedback is not None:
        receipt["feedback"] = digest(feedback)
        receipt["original_decision"] = feedback["decision"]
    target.parent.mkdir(parents=True, exist_ok=True)
    check(not target.exists(), "请使用新目录，避免覆盖既有成品")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        root = Path(tmp)
        (root / file).write_text(html, encoding="utf-8")
        save(root / "profile.json", profile.model_dump())
        save(root / "report.json", report.model_dump())
        save(root / "receipt.json", receipt)
        save(root / "reviews.json", history)
        save(root / "evidence.json", dict(facts=case.facts, names=case.names, links=case.sources,
                                           trade=commercial(case), ledger=case.ledger))
        save(root / "decision.json", candidate.model_dump())
        root.rename(target)
    return receipt


def configure(args):
    """An operator can pin the data scope and private output root once per installation."""
    if not args.source and not args.release:
        setting = os.environ.get("CATFORGE_SKU_REPORT_HOME")
        check(setting, "请设置工厂报告目录，或显式指定 --source 或 --release")
        root = Path(setting).resolve()
        cfg = read(root / "manager.json")
        check(bool(cfg.get("source")) != bool(cfg.get("release")), "报告目录必须指定唯一的数据来源")
        for name in ("source", "release", "specs", "claims", "labels"):
            if not getattr(args, name) and cfg.get(name):
                setattr(args, name, root / cfg[name])
        args.category = args.category or cfg.get("category")
        args.channel = args.channel or cfg.get("channel")
        args.work = args.work or root / "work"
        args.target = args.target or root / "reports" / uuid4().hex
    check(args.work and args.target, "请指定私有工作目录和新的输出目录")
    check(not args.release or not args.claims, "直接读取品类包时不需要原句目录")
    return args


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source", type=Path, help="已授权的同版完整 MCP 回放目录")
    mode.add_argument("--release", type=Path, help="授权的工厂 release.json")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--specs", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--claims", type=Path, help="同版厂家原句目录，按回执文件名匹配")
    parser.add_argument("--feedback", type=Path, help="可选，针对已签审版本的独立业务意见")
    parser.add_argument("--category")
    parser.add_argument("--channel")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--max-revisions", type=int, default=DEFAULT_REVISIONS)
    parser.add_argument("sku", nargs="+", help="授权本款 SKU 编码或型号")
    args = configure(parser.parse_args(argv))
    check(args.jobs > 0 and args.max_revisions >= 0, "并发或复审次数不合法")
    labels = read(args.labels) if args.labels else {}
    if args.source:
        index = catalogue(args.source)
    else:
        from catforge_gtm.category_pack import configured
        from catforge_gtm.release import load_collection
        snapshots = configured(load_collection(args.release))
    cases = {}
    for sku in args.sku:
        if args.source:
            entry = resolve(index, sku, args.category, args.channel)
            raw = read(entry)
            original = args.claims / entry.name if args.claims else None
            archive = read(original) if original and original.is_file() else None
            path = args.specs / entry.name if args.specs else None
        else:
            raw = current_study(snapshots, sku, args.category, args.channel)
            archive = raw["archive"]
            path = args.specs / (raw["analysis_id"] + ".json") if args.specs else None
        case = build(raw, labels.get(raw["scope"]["category_code"], ""),
                     read(path) if path and path.is_file() else None, archive)
        key = checked_key(case)
        check(key not in cases, "输入中重复指定同一机型")
        cases[key] = case
    feedback = read(args.feedback) if args.feedback else {}
    if args.feedback:
        check(isinstance(feedback, dict) and set(feedback) == set(cases)
              and all(isinstance(x, dict) for x in feedback.values()), "复审机型范围不一致")
    args.target.mkdir(mode=0o700, parents=True, exist_ok=False)
    args.work.mkdir(mode=0o700, parents=True, exist_ok=True)
    results = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(publish, c, args.work, args.target / k, limit=args.max_revisions,
                               feedback=feedback.get(k)): k
                   for k, c in cases.items()}
        for future in as_completed(pending):
            key = pending[future]
            try:
                results[key] = future.result()
            except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                results[key] = {"status": "withheld", "type": type(exc).__name__}
                folder = args.work / key
                folder.mkdir(mode=0o700, exist_ok=True)
                save(folder / f"problem-{digest(str(args.target.resolve()))}.json", {"reason": str(exc)[:500]})
            print(key, results[key]["status"], results[key].get("revisions", ""), flush=True)
            save(args.target / "batch.json", results)
    print("报告目录", args.target, flush=True)
    return int(any(r["status"] != "reviewed" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
