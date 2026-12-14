import pytest

from catforge_gtm.catalog import Grant, Query, read_facts


def test_authorized_scope_and_full_model(tmp_path, scope, grant):
    catalog = read_facts(tmp_path / "facts", scope, grant)
    own, matches = catalog.resolve(Query(competitor="Ｘ型-1", lookup="model", own_skus=["A", "A"]))
    assert own == ["A"] and [p.sku for p in matches] == ["X"]
    assert len(catalog.resolve(Query(competitor="共用型-1", lookup="model"))[1]) == 2
    assert not catalog.resolve(Query(competitor="X型", lookup="model"))[1]
    assert not catalog.resolve(Query(competitor="C"))[1]
    assert catalog.view("X").row_ids == ("3",)
    assert {f.kind for f in catalog.view("X").facts} == {"parameter", "selling_point", "positioning"}
    assert any(f.value is None for f in catalog.view("X").facts)
    with pytest.raises(PermissionError):
        catalog.resolve(Query(competitor="X", own_skus=["A", "C"]))
    with pytest.raises(PermissionError):
        catalog.view("C")
    with pytest.raises(ValueError):
        Grant(own=["X"], competitors=["X"])
    with pytest.raises(ValueError):
        read_facts(tmp_path / "facts", scope, Grant(own=["missing"], competitors=["X"]))


def test_evidence_and_integrity(tmp_path, scope, grant):
    directory = tmp_path / "facts"
    masked = read_facts(directory, scope, grant.model_copy(update={"evidence": False}))
    assert not masked.view("X").facts and not masked.view("X").row_ids
    for field in ("category_code", "project_id", "snapshot", "fact_manifest_hash"):
        with pytest.raises(ValueError):
            read_facts(directory, scope.model_copy(update={field: "other"}), grant)
    with (directory / "edges.jsonl").open("ab") as stream:
        stream.write(b'{"to":"unknown"}\n')
    with pytest.raises(ValueError, match="摘要"):
        read_facts(directory, scope, grant)
