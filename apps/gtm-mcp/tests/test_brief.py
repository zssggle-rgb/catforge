import asyncio
import json
from types import SimpleNamespace

import pytest
from mcp import types

from catforge_gtm.follow_up import personalize
from catforge_gtm.impact_report import ImpactRequest, explain_impact
from catforge_gtm.sample import sample
from test_choices import bundle
from test_release import release


def test_choice_conditions_and_absence(release):
    snapshot = bundle(release, pairs=("AX",))
    report = explain_impact(snapshot, ImpactRequest(competitor="X"))
    assert len(report.follow_ups) == 3 and "窄柜" in report.text()
    assert report.follow_ups[0].evidence_refs[0] == "E1"
    assert "可比" in report.follow_ups[1].answer
    empty = explain_impact(snapshot, ImpactRequest(competitor="X", own_skus=["B"]))
    assert len(empty.follow_ups) == 3 and "未见关系" in empty.text()
    assert not explain_impact(snapshot, ImpactRequest(competitor="other")).follow_ups


def test_read_without_evidence(release):
    snapshot = bundle(release, visible=False)
    data = explain_impact(snapshot, ImpactRequest(competitor="X"))
    assert "窄柜" not in data.model_dump_json() and "不可见" in data.text()


def test_context_and_sampling():
    snapshot = sample()
    query = ImpactRequest(competitor="X", version=snapshot.version, ai=True)
    data = explain_impact(snapshot, query)
    qa = [dict(question="看什么？", answer="先查证据。", evidence_refs=["E1"])]
    choices = [dict(key=f"Q{i}", style="direct") for i in range(1, 4)]
    reply = {"choices": choices}
    async def create(**kwargs):
        return SimpleNamespace(content=types.TextContent(type="text", text=json.dumps(reply)))
    session = SimpleNamespace(create_message=create, check_client_capability=lambda _: True)
    def run(q):
        return asyncio.run(personalize(session, data, q))
    assert run(query).generation == "client_ai"
    assert run(query).follow_ups == data.follow_ups
    choices[0]["key"] = "Q2"
    assert run(query).generation == "fallback"
    reply = {"answers": qa * 3}
    assert run(query).generation == "fallback"
    reply = {"answers": qa}
    follow = dict(question=qa[0]["question"], analysis_id=data.analysis_id)
    new = ImpactRequest(competitor="X", version=query.version, follow_up=follow, ai=True)
    assert run(new.model_copy(update={"ai": False})).generation == "fallback"
    assert run(new).reply.answer == "先查证据。"
    qa[0]["evidence_refs"] = ["not-in-this-report"]
    assert run(new).generation == "fallback"
    qa[0]["evidence_refs"] = ["E1"]
    qa[0]["answer"] = "已转单 888 台"
    assert run(new).generation == "fallback"
    follow["question"] = data.follow_ups[1].question
    assert run(ImpactRequest(competitor="X", version=query.version, follow_up=follow)).reply == data.follow_ups[1]
    with pytest.raises(ValueError):
        run(ImpactRequest(competitor="X", version="changed", follow_up=follow))
