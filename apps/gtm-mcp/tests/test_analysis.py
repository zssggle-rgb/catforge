import pytest

from catforge_gtm.analysis import analyze
from catforge_gtm.catalog import Query
from catforge_gtm.sample import sample


def test_two_directions_and_deduplication():
    report = analyze(sample(), Query(competitor="X"))
    assert report.source == "sample" and report.first_compare == ["A"]
    assert report.coverage.model_dump() == dict(own_count=2, competitor_list_hits=1, own_list_hits=2,
                                                mutual=1, distinct_hits=2, incomplete=0, without_question_evidence=0)
    a, b = report.comparisons
    assert a.relation == "mutual" and b.relation == "own_only"
    assert b.competitor_to_own.pair.rank == 13 and b.own_to_competitor.pair.rank == 2
    assert b.own_to_competitor.pair.evidence.unanswered == "冷冻室可用容积"
    question, = report.purchase_questions
    assert question.own_skus == ["A", "B"] and question.shared_core_skus == ["A"]
    assert len(question.evidence_ids) == 3 and "sample-X/X/B" not in question.evidence_ids


def test_original_rank_is_not_recomputed():
    data = sample()
    report = analyze(data, Query(competitor="X", own_skus=["B", "B"], top_n=1))
    assert report.coverage.own_count == 1 and report.coverage.distinct_hits == 0
    assert report.comparisons[0].relation == "no_top_hit" and report.purchase_questions == []
    assert "样例-冰箱-A" not in report.model_dump_json()
    with pytest.raises(ValueError):
        analyze(data, Query(competitor="X", version="stale"))
    with pytest.raises(PermissionError):
        analyze(data, Query(competitor="X", own_skus=["peer-0"]))


def test_core_evidence_changes_recommendation_without_reranking():
    data = sample()
    for key in (("A", "X"), ("X", "A")):
        pair = data.rankings.pairs[key]
        evidence = pair.evidence
        reason, = evidence.reasons
        changed = reason.model_copy(update={"candidate": reason.candidate.model_copy(update={"priority": 0})})
        data.rankings.pairs[key] = pair.model_copy(update={"evidence": evidence.model_copy(update={"reasons": (changed,)})})
    report = analyze(data, Query(competitor="X"))
    assert report.coverage.mutual == 1 and not report.first_compare
    assert not report.purchase_questions[0].shared_core_skus


def test_missing_partial_and_masked():
    data = sample()
    del data.rankings.boards["X"]
    data.rankings.catalog.grant = data.rankings.catalog.grant.model_copy(update={"evidence": False})
    report = analyze(data, Query(competitor="X"))
    assert report.coverage.incomplete == report.coverage.distinct_hits == 2
    assert report.coverage.without_question_evidence == 2
    assert all(row.relation == "partial_hit" for row in report.comparisons)
    assert not report.first_compare and not report.purchase_questions
    assert "预留" not in report.model_dump_json()
    del data.rankings.boards["A"]
    assert analyze(data, Query(competitor="X")).comparisons[0].relation == "unknown"
    assert analyze(data, Query(competitor="NOT-FOUND")).status == "unavailable"


def test_explicit_pool_only():
    data = sample()
    del data.rankings.pairs["A", "X"]
    data.rankings.pools["A"] = frozenset()
    assert data.rankings.direction("A", "X", 10).status == "outside_pool"
    data.rankings.pools["A"] = frozenset({"X"})
    assert data.rankings.direction("A", "X", 10).status == "missing_pair"
