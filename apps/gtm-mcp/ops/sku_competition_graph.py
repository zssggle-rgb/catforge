"""Publish a reviewed batch as a scoped SKU competition graph, separate from private working files."""
import argparse
import hashlib
from pathlib import Path
import tempfile

from catforge_gtm.competition_graph import (
    ACTION_FOR, DIMENSION, FIELDS, LAYER, PURPOSE, Answer, Context, Element, Entry, EvidenceLink,
    Profile, Publication, Registry,
)
from ops.sku_decision import check, digest, read
from ops.sku_decision_market import compare_weeks, outside_peak
from ops.sku_manager_model import encode, save
from ops.sku_manager_review import CODED, Candidate, all_rows


def chapter_text(chapter):
    """Retain the reviewed narrative and calculated tables without exposing working material."""
    def table_line(cells):
        return "| " + " | ".join(x.replace("|", "\\|").replace("\n", " ") for x in cells) + " |"

    parts = list(chapter["lead"])
    for block in chapter["blocks"]:
        if block["heading"]:
            parts.append("**" + block["heading"] + "**")
        if block["kind"] == "table":
            cols = block["columns"]
            parts.append("\n".join(table_line(r) for r in (cols, ["---"]*len(cols), *block["rows"])))
        else:
            parts.extend("　".join(r) for r in block["rows"])
    return {"title": chapter["title"], "body": "\n\n".join(parts)}


def _trading(focus, ids, names, sources, ledger):
    if not focus:
        return
    index = {r["sku"]: r for r in ledger["trades"]}
    market = {"周期": ledger["weeks"], "型号": names,
              "成交": {k: index[ids[k]] for k in ("P0", focus)}}
    links = [EvidenceLink(sku=ids[k], digest=digest([k + ".T", sources[k + ".T"]])) for k in ("P0", focus)]
    weeks = {}
    for period, *_, meaning in compare_weeks(market, focus):
        weeks.setdefault(meaning, []).append(period.splitlines()[-1])
    for i, (meaning, periods) in enumerate(weeks.items()):
        yield Element(kind="weekly_pattern", layer="market", dimension="market", source_row=f"ledger.weekly.{i}",
                      target_sku=ids[focus], supported_by=links,
                      fields={"对手": names[focus], "量价关系": meaning, "出现周次": "、".join(periods)})
    outside = outside_peak(market, focus, ledger.get("peak_week"))
    if outside:
        yield Element(kind="peak_check", layer="market", dimension="market", source_row="ledger.peak",
                      target_sku=ids[focus], supported_by=links,
                      fields={"对手": names[focus], "扣除集中成交周后的判断": outside})


def project(candidate, receipt, names, sources, ledger):
    ids = receipt["product_ids"]
    s = candidate.thesis
    check(ids["P0"] == receipt["subject"]["sku"] and ids.keys() == names.keys(), "机型对应错误")
    context = Context(category_code=receipt["category_code"], own=ids["P0"], channel=receipt["channel"],
                      weeks=receipt["weeks"], version=receipt["version"], graph_version=receipt["graph_version"],
                      board_version=receipt["board_version"], primary=ids[s.primary], challenge=ids[s.challenge],
                      weekly=ids[s.weekly] if s.weekly else None, source=receipt["source"],
                      decision=digest(candidate.model_dump()),
                      peers=sorted(ids[k] for k in ids if k.startswith("P") and k != "P0"),
                      alternatives=sorted(ids[k] for k in ids if k.startswith("X")))
    nodes, answers = [], []
    for path, row in all_rows(candidate):
        field, _, part = path.partition(".")
        kind = part if field == "thesis" else field
        cells, target = list(row.cells), None
        if kind in CODED:
            target, cells[0] = ids[cells[0]], names[cells[0]]
        edges = []
        for ref in dict.fromkeys(row.refs):
            owner = None if ref == "M" else ids[ref.partition(".")[0]]
            edges.append(EvidenceLink(sku=owner, digest=digest([ref, sources[ref]])))
        if kind == "introduction":
            dimension = list(PURPOSE)[int(part)]
            answers.append(Answer(dimension=dimension, purpose=PURPOSE[dimension], conclusion=cells[0],
                                  explanation=cells[1], supported_by=edges))
            continue
        if kind == "roles":
            nodes.append(Element(kind="switch", dimension=DIMENSION["switch"], layer=LAYER["switch"],
                                 source_row=path, fields={"对手": cells[0], "改选条件": cells.pop()},
                                 target_sku=target, supported_by=edges))
        if kind in ACTION_FOR:
            action = ACTION_FOR[kind]
            nodes.append(Element(kind=action, dimension=DIMENSION[action], layer=LAYER[action],
                                 source_row=path,
                                 fields={FIELDS[action]: cells.pop()}, supported_by=edges))
        nodes.append(Element(kind=kind, dimension=DIMENSION[kind], layer=LAYER[kind], source_row=path,
                             fields=dict(zip(FIELDS[kind].split(), cells, strict=True)),
                             target_sku=target, supported_by=edges))
    nodes.extend(_trading(s.weekly, ids, names, sources, ledger))
    return Profile(schema_id="sku-competition-graph-v1", project_id=receipt["project_id"],
                   context=context, elements=nodes, answers=answers)


def reviewed(folder, receipt, scopes):
    check(receipt == read(folder / "receipt.json") and receipt["status"] == "reviewed"
          and receipt["method"] == "sku-manager-v2" and receipt["model"] == "codex-local-session",
          "仅发布本批正式审稿结果")
    last = read(folder / "reviews.json")[-1]
    candidate = Candidate.model_validate(read(folder / "decision.json"))
    report = read(folder / "report.json")
    evidence = read(folder / "evidence.json")
    check(last["passed"] is True and not last["findings"] and last["review"]["verdict"] == "通过"
          and not last["review"]["findings"] and len(last["review"]["strengths"]) == 7
          and last["digest"] == digest(candidate.model_dump()) == report["measures"]["response"],
          "结论与末次通过的审稿版本不一致")
    check(digest(report) == receipt["report_sha256"] and report["binding"] == receipt["source"] and report["version"] == receipt["version"]
          and report["analysis_id"] == receipt["analysis_id"] and report["category_code"] == receipt["category_code"]
          and report["measures"]["ledger"] == digest(evidence["ledger"])
          and evidence["ledger"]["weeks"] == receipt["weeks"] and evidence["ledger"]["channel"] == receipt["channel"]
          and report["evidence"] == {p: r.refs for p, r in all_rows(candidate)}
          and report["sources"] == {k: [v] for k, v in evidence["links"].items()}, "判断和依据版本不一致")
    graph = project(candidate, receipt, evidence["names"], evidence["links"], evidence["ledger"])
    check(graph == Profile.model_validate_json((folder / "profile.json").read_bytes())
          and digest(graph.model_dump()) == receipt["profile_sha256"], "画像与结论不一致")
    if not graph.project_id:
        # Older public MCP responses omit project_id. Only the matching approved scope may supply it.
        c = graph.context
        row = scopes.get(c.category_code)
        check(row and row["scope"]["category_code"] == c.category_code and row["v1"]["version"] == c.version
              and row["v1"]["graph"] == c.graph_version and row["v1"]["board"] == c.board_version
              and tuple(row["weeks"]) == c.weeks, "需要同版的授权项目范围")
        graph = graph.model_copy(update={"project_id": row["scope"]["project_id"]})
    return Publication(profile=graph, chapters=[chapter_text(ch) for ch in report["chapters"][1:]])


def publish(batches, output, scopes=None):
    check(not output.exists(), "请使用新目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    entries, projects = [], set()
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        root = Path(temp)
        for batch in batches:
            for key, receipt in read(batch / "batch.json").items():
                check(key and key not in (".", "..") and key == Path(key).name and receipt.get("status") == "reviewed"
                      and key == receipt["subject"]["sku"], "批次含未通过或机型不一致的结果")
                item = reviewed(batch / key, receipt, scopes or {})
                graph = item.profile
                projects.add(graph.project_id)
                c = graph.context
                body = encode(item.model_dump()).encode()
                sha = hashlib.sha256(body).hexdigest()
                (root / (sha + ".json")).write_bytes(body)
                entries.append(Entry(category_code=c.category_code, own=c.own, channel=c.channel, sha256=sha))
        check(len(projects) == 1 and all(projects), "一个发布目录仅限一个项目")
        index = Registry(schema_id="sku-competition-index-v1", project_id=projects.pop(),
                         entries=sorted(entries, key=Entry.key))
        save(root / "index.json", index.model_dump())
        pin = hashlib.sha256((root / "index.json").read_bytes()).hexdigest()
        root.rename(output)
    return pin


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="append", required=True, type=Path, help="已完成自动审稿的批次，可重复")
    parser.add_argument("--output", required=True, type=Path, help="新建的只读图包目录")
    parser.add_argument("--scopes", type=Path, help="早期回放缺少项目标识时使用同版授权清单")
    args = parser.parse_args(argv)
    sha = publish(args.batch, args.output, read(args.scopes) if args.scopes else None)
    print("CATFORGE_COMPETITION_INDEX", (args.output / "index.json").resolve())
    print("CATFORGE_COMPETITION_INDEX_SHA256", sha)


if __name__ == "__main__":
    main()
