import pytest

from catforge_gtm import brand_audience
from catforge_gtm.demand import read_consumer_demands
from catforge_gtm.semantic import Definition, Relation
from test_demand import snap  # noqa: F401
from test_knowledge import bundle  # noqa: F401


def _brand(snap, sku, name):
    item = snap.catalog.products[sku]
    snap.catalog.products[sku] = item.model_copy(update={"brand": name})


def test_same_question_source_and_shared_tasks(snap):
    _brand(snap, "A", "样例")
    _brand(snap, "B", "样例")
    _brand(snap, "X", None)
    profile = snap.knowledge.profiles["A"]
    profile.definitions["task"] = Definition(domain="battlefield", kind="common_task",
                                             code="task", node="task", title="控制用电", attributes={})
    profile.relations.extend(Relation(source=source, target="task", name="归入通用任务",
                                      domain="battlefield", evidence={})
                             for source in ("T1", "T2"))
    result = brand_audience.read_brand_audience(snap, " 样例 ", version=snap.version)
    assert set(result.members) == {"A", "B"}
    assert result.no_question_skus == result.no_common_audience_skus == ("B",)
    assert result.unknown_brand_count == 1
    assert result.shared_tasks == {"task": ("A10", "A11")}
    assert result.shared_concerns == {"CR1": ("A10", "A11")}
    for group in result.audiences:
        assert group.skus == group.tasks[0].skus == ("A",)
        case, = group.cases
        assert case.audience.source_ids == ("a1",) and len(case.tasks) == 2
    assert "共同关注点包括耗电量" in result.text()
    assert result.buyer_profile_status == "unavailable"
    assert brand_audience.BrandAudience.model_validate_json(result.model_dump_json()) == result


def test_brand_and_role_are_independent_and_local_audience_is_preserved(snap):
    _brand(snap, "A", "example")
    _brand(snap, "X", "Example")
    a = snap.knowledge.profiles["A"]
    standard = next(edge.target for edge in a.relations if edge.name == "采用本款选择标准")
    a.definitions[standard].attributes["native"]["本款客群"] = {"A3": "本款未归类人群"}
    result = brand_audience.read_brand_audience(snap, "EXAMPLE")
    assert {sku: row.role for sku, row in result.members.items()} == {"A": "own", "X": "competitor"}
    assert result.no_common_audience_skus == ("X",)
    local, = result.local_audiences
    assert (local.sku, local.criterion_node, local.local) == ("A", standard, "A3")
    assert not result.shared_concerns and all(not group.cases[0].criteria for group in result.audiences)
    with pytest.raises(ValueError, match="授权目录"):
        brand_audience.read_brand_audience(snap, "exam")
    with pytest.raises(ValueError, match="版本"):
        brand_audience.read_brand_audience(snap, "example", version="stale")
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises(PermissionError):
        brand_audience.read_brand_audience(snap, "example")


def test_reader_batches_and_cli_pins_category(snap, monkeypatch, capsys):
    _brand(snap, "A", "样例")
    _brand(snap, "B", "样例")
    calls = []

    def read(snapshot, selectors, *, version):
        calls.append([s.value for s in selectors])
        return read_consumer_demands(snapshot, selectors, version=version)

    monkeypatch.setattr(brand_audience, "MAX_OWN", 1)
    monkeypatch.setattr(brand_audience, "read_consumer_demands", read)
    monkeypatch.setattr(brand_audience, "load_release", lambda _: snap)
    args = ["brand_audience", "--release", "release.json", "--brand", "样例", "--category"]
    monkeypatch.setattr("sys.argv", [*args, "REFRIGERATOR"])
    brand_audience.main()
    assert calls == [["A"], ["B"]]
    assert len(brand_audience.BrandAudience.model_validate_json(capsys.readouterr().out).members) == 2
    monkeypatch.setattr("sys.argv", [*args, "TV"])
    with pytest.raises(SystemExit):
        brand_audience.main()
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    monkeypatch.setattr("sys.argv", [*args, "REFRIGERATOR"])
    with pytest.raises(SystemExit):
        brand_audience.main()
