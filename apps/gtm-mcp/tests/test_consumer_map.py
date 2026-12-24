import asyncio
from dataclasses import replace
from decimal import Decimal

from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.consumer_map import read_consumer_map
from catforge_gtm.semantic import Definition, Relation
from test_knowledge import bundle  # noqa: F401
from test_market import snap  # noqa: F401
from test_market_size import sized  # noqa: F401
from test_transport import client


def _link_tasks(sized):
    p = sized.knowledge.profiles["A"]
    question = p.questions[0]
    task = Definition(domain="battlefield", kind="sku_parsed_task", code="T1", node="local-task",
                      title="节能", attributes={"本款任务": "控制日常电费"})
    p.definitions[task.node] = task
    p.relations.append(Relation(domain="battlefield", source=question.node, target=task.node,
                                name="用户任务", evidence={"local": task.code, "question": question.number}))
    for code, title in (("task-a", "控制电费"), ("task-b", "减少能耗")):
        p.definitions[code] = Definition(domain="battlefield", kind="common_task", code=code, node=code,
                                         title=title, attributes={})
        p.relations.append(Relation(domain="battlefield", source=task.node, target=code,
                                    name="归入通用任务", evidence={}))


def test_group_counts_intersections_use_same_channel_denominator(sized):
    _link_tasks(sized)
    result = read_consumer_map(sized)
    assert len(result.members) == 5 and result.multiple_groups == ("A",)
    assert set(result.ungrouped) == set(result.members) - {"A"}
    assert set(result.no_questions) <= set(result.ungrouped)
    left, right = result.groups
    assert (left.key, right.key) == ("task:task-a", "task:task-b")
    link, = left.links
    assert left.skus == right.skus == ("A",) and link.node == result.members["A"].needs[0].node
    overlap, = result.intersections
    assert (overlap.left, overlap.right, overlap.skus) == (left.key, right.key, ("A",))
    assert left.channels[-1].current.units == 3 and left.channels[-1].volume_share_pct == Decimal("37.5")
    assert left.channels[0].current.units is None and left.channels[0].volume_share_pct is None
    assert result.category_channels[-1].current.units == 8 and result.ungrouped_channels[-1].current.units == 5


def test_real_mcp_pages_and_weak_members(sized):
    _link_tasks(sized)

    async def run():
        args = {"category_code": "REFRIGERATOR", "limit": 1}
        async with client(cli.application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.CONSUMER_MAP.name)
            response = await session.call_tool(tool.name, args)
            assert not response.isError
            content = response.structuredContent
            validate(content, tool.outputSchema)
            page = content["consumer_map"]
            assert page["total"] == page["matched"] == 5 and page["next_offset"] == 1
            assert content["provenance"]["weekly_version"] == sized.weekly_edition.version
            more = await session.call_tool(tool.name, dict(args, offset=1, version=content["version"]))
            assert more.structuredContent["consumer_map"]["next_offset"] == 2
            select = await session.call_tool(tool.name, dict(args, group="task:task-a"))
            group = select.structuredContent["consumer_map"]
            assert group["total"] == 5 and group["matched"] == 1 and group["next_offset"] is None
            assert group["groups"][0]["links"][0]["sku"] == "A"
            assert group["intersections"][0]["right"] == "task:task-b"
            for bad in (dict(args, group="absent"), dict(args, category_code="TV"),
                        dict(args, version="stale"), dict(args, offset=2)):
                rejected = await session.call_tool(tool.name, bad)
                assert rejected.isError
        async with client(cli.application(replace(sized, weekly_edition=None), "fixture")) as session:
            assert cli.CONSUMER_MAP.name not in {t.name for t in (await session.list_tools()).tools}

    asyncio.run(run())
