"""Only synthetic product evidence. No model, credentials or private release required."""
from types import SimpleNamespace as Box
from typing import get_args

import pytest

from catforge_gtm.competition_graph import (
    DIMENSION, DIMENSIONS, FIELDS, LABELS, LAYER, PURPOSE, SLICES, Dimension, Profile, QuestionId, lookup,
)
from catforge_gtm.public_contract import Competition, Single
from catforge_gtm.public_data import CompetitionData, SingleData
from catforge_gtm.public_profile import document, enrich_single
from catforge_gtm.public_report import Document, Scope
from ops import sku_competition_graph as factory
from ops.sku_manager_model import Session, read, save
from test_sku_manager import approved, cli, sample, source, workflow


def release_fixture(tmp_path, monkeypatch, snap=None, legacy=False):
    case = source.build(sample(monkeypatch))
    if snap is not None:
        case.code, case.version = snap.scope.category_code, snap.version
        case.scope["project_id"] = snap.scope.project_id
        case.graph_version, case.board_version = snap.category_pack.edition, snap.category_pack.board_digest
        case.ledger.update(channel="电商", weeks=list(snap.weekly_edition.weeks[-8:]))
        case.product_ids["P1"] = "X"
        case.ledger["trades"][1]["sku"] = "X"
        case.sales["P1"]["sku"] = "X"
        del case.names["X1"], case.product_ids["X1"]
    elif not legacy:
        case.scope["project_id"] = "demo"
    steps = [*workflow(case), dict(changes=[]), approved(), dict(changes=[]), dict(changes=[]),
             dict(changes=[]), approved()]
    if snap is not None:
        from ops.sku_manager_review import Candidate, all_rows
        steps[0].challenge = "P1"
        steps[1].others = []
        for _, row in all_rows(Candidate(thesis=steps[0], draft=steps[1])):
            row.refs = ["P0.H", "P1.H"]
    queue = iter(steps)
    monkeypatch.setattr(cli, "Session", lambda folder: Session(folder, backend=lambda *_: next(queue)))
    batch = tmp_path / "batch"
    receipt = cli.publish(case, tmp_path / "work", batch / "A")
    save(batch / "batch.json", {"A": receipt})
    return batch


def pin(batch, tmp_path, monkeypatch):
    path = tmp_path / "published"
    sha = factory.publish([batch], path)
    monkeypatch.setenv("CATFORGE_COMPETITION_INDEX", str(path / "index.json"))
    monkeypatch.setenv("CATFORGE_COMPETITION_INDEX_SHA256", sha)
    return path


def snapshot():
    grant = Box(own={"A"}, competitors={"B", "C"}, evidence=True)
    return Box(version="v", catalog=Box(grant=grant, products={"A": Box(model="AX")}),
               scope=Box(category_code="DEMO", project_id="demo"),
               category_pack=Box(edition="g", board_digest="b", cards=dict.fromkeys("ABC")),
               weekly_edition=Box(weeks=[f"24W0{i}" for i in range(1, 9)]), check_current=lambda: None)


def test_six_questions_and_consumers(monkeypatch, tmp_path):
    batch = release_fixture(tmp_path, monkeypatch)
    graph = Profile.model_validate(read(batch / "A" / "profile.json"))
    assert set(FIELDS) == set(DIMENSION) == set(LAYER) == set(SLICES["CR-06"].split())
    assert set(PURPOSE) == set(get_args(Dimension)) == set(DIMENSIONS)
    assert set(SLICES) == set(get_args(QuestionId)) == set(LABELS)
    assert "chapters" not in graph.model_dump()
    assert graph.context.challenge == "C" and graph.context.primary == graph.context.weekly == "B"
    published = pin(batch, tmp_path, monkeypatch)
    assert len(list(published.iterdir())) == 2
    snap = snapshot()
    args = dict(own="A", channel="商场", view="competition_profile")
    for dim in PURPOSE:
        doc = document(snap, Competition(**args, profile_dimension=dim))
        view = CompetitionData(**doc.details).competition_profile
        assert len(view.answers) == 1 and view.answers[0].conclusion in doc.summary
        assert {n.dimension for n in view.elements} == {dim}
    for q in SLICES:
        doc = document(snap, Competition(**args, question_id=q))
        view = CompetitionData(**doc.payload("edition", None)["data"]).competition_profile
        assert view.question == q and view.context == graph.context
        assert {r.kind for r in view.elements} <= set(SLICES[q].split())
        if q == "CR-06":
            assert len(doc.sections) == len(view.answers) == 6 and "本期成交" in doc.sections[0].body
        if q == "CS-01":
            assert view.elements[0].kind == "value" and "竞争边界" in view.elements[0].fields
            assert not any(r.layer == "market" for r in view.elements)
    for view, q in (("overview", "PR-05"), ("diagnosis", "BA-06")):
        doc = Document("经营", "观察", Scope(category_code="DEMO"))
        enrich_single(snap, Single(own="A", view=view, channel="商场"), doc)
        assert SingleData(**doc.details).competition_profile.question == q
        assert doc.findings[-1].confidence == "conditional"


def test_release_is_exact_and_scoped(monkeypatch, tmp_path):
    monkeypatch.delenv("CATFORGE_COMPETITION_INDEX", raising=False)
    monkeypatch.delenv("CATFORGE_COMPETITION_INDEX_SHA256", raising=False)
    def take(snap):
        return lookup(snap, "A", "商场", "CR-06")
    assert not take(snapshot())
    batch = release_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="一个版本"):
        factory.publish([batch, batch], tmp_path / "duplicate")
    assert not (tmp_path / "duplicate").exists()
    path = pin(batch, tmp_path, monkeypatch)
    for change in ("scope.project_id", "scope.category_code", "version", "category_pack.edition",
                   "category_pack.board_digest", "weekly_edition.weeks", "catalog.grant.evidence",
                   "catalog.grant.own", "catalog.grant.competitors"):
        snap = snapshot()
        parent = snap
        *keys, key = change.split(".")
        for k in keys:
            parent = getattr(parent, k)
        setattr(parent, key, {"B"} if key == "competitors" else "" if key == "evidence" else "wrong")
        assert not take(snap)
    assert not lookup(snapshot(), "A", "网店", "PR-06")
    file = path / (read(path / "index.json")["entries"][0]["sha256"] + ".json")
    file.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="摘要"):
        take(snapshot())


def test_legacy_scope_and_rejection(monkeypatch, tmp_path):
    batch = release_fixture(tmp_path, monkeypatch, legacy=True)
    out = tmp_path / "checked"
    with pytest.raises(ValueError, match="同版"):
        factory.publish([batch], out)
    scope = tmp_path / "scopes.json"
    save(scope, {"DEMO": dict(scope=dict(category_code="DEMO", project_id="demo"),
                              v1=dict(version="v", graph="g", board="b"), weeks=snapshot().weekly_edition.weeks)})
    factory.main(["--batch", str(batch), "--scopes", str(scope), "--output", str(out)])
    assert read(out / "index.json")["project_id"] == "demo"
    for name, key in (("profile", "project_id"), ("report", "title")):
        path = batch / "A" / (name + ".json")
        original = read(path)
        save(path, {**original, key: "bad"})
        with pytest.raises(ValueError):
            factory.publish([batch], tmp_path / "rejected")
        save(path, original)
    path = batch / "A" / "reviews.json"
    last = read(path)
    last[-1]["passed"] = False
    save(path, last)
    with pytest.raises(ValueError, match="审稿"):
        factory.publish([batch], tmp_path / "rejected")


def test_contract_no_panel_override():
    for changes in (dict(channel=None), dict(view="sku_report", question_id="PR-05"),
                    dict(question_id="CR-06", profile_dimension="value"), dict(peer_skus=["B"]),
                    dict(question_id="EV-01")):
        with pytest.raises(ValueError):
            Competition(**{**dict(own="A", channel="电商", view="competition_profile"), **changes})
