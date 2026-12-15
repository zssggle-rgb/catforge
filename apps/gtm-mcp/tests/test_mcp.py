import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.sample import sample
from test_transport import client


def test_real_mcp_replay():
    async def run():
        async with client(cli.application(sample(), "fixture")) as session:
            tool, performance, pair = (await session.list_tools()).tools
            assert [performance.name, pair.name] == [cli.PERFORMANCE.name, cli.PAIR.name]
            assert tool.name == "analyze_new_competitor_impact" and tool.annotations.readOnlyHint
            request = {"name": tool.name, "arguments": {"competitor": "X"}}
            validate(request["arguments"], tool.inputSchema)
            reply = await session.call_tool(**request)
            assert not reply.isError, reply.content
            result = reply.structuredContent
            validate(result, tool.outputSchema)
            assert result["source"] == "sample" and result["first_compare"] == ["A"]
            receipt = {"method": "tools/call", "params": request, "structuredContent": result}
            example = Path(__file__).resolve().parents[1] / "examples/gtm-sample.json"
            prior = json.loads(example.read_text())
            assert prior["params"] == request
            for field, value in prior["structuredContent"].items():
                if field != "summary":
                    assert result[field] == value
            assert len(result["follow_ups"]) == 3
            assert reply.content[0].text.startswith(result["report"]["title"])
            assert "manifest_sha256" not in reply.content[0].text
            if output := os.environ.get("SAMPLE_RECEIPT"):
                Path(output).write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            for args in ({"competitor": "X", "top_n": 11}, {"competitor": "X", "own_skus": ["X"]},
                         {"competitor": "X", "version": "old"}, {"competitor": "X", "project_id": "other"},
                         {"competitor": "X", "top_n": True}, {}):
                invalid = await session.call_tool(tool.name, args)
                assert invalid.isError and not invalid.structuredContent
            unknown = await session.call_tool(tool.name, {"competitor": "unknown"})
            assert unknown.structuredContent["status"] == "unavailable"
            narrow = await session.call_tool(tool.name, {"competitor": "样例-冰箱-X", "lookup": "model",
                                                        "own_skus": ["B"], "version": result["version"]})
            assert narrow.structuredContent["coverage"]["own_count"] == 1
            assert "样例-冰箱-A" not in str(narrow)

    asyncio.run(run())


def test_cli(monkeypatch):
    starts = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kw: starts.append(kw))
    monkeypatch.setattr(sys, "argv", ["catforge-gtm", "--sample"])
    monkeypatch.delenv("CATFORGE_GTM_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        cli.main()
    monkeypatch.setenv("CATFORGE_GTM_TOKEN", "fixture")
    cli.main()
    assert starts == [dict(host="127.0.0.1", port=8765, access_log=False)]
    monkeypatch.setattr(sys, "argv", ["catforge-gtm", "--release", "missing.json"])
    with pytest.raises(SystemExit):
        cli.main()
    assert len(starts) == 1
