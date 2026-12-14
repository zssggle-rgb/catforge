"""Local-only service entry point. Authentication and data selection are server-owned."""

import argparse
import os
from pathlib import Path

import uvicorn
from mcp import types
from pydantic import TypeAdapter

from .impact_report import ChoiceReport, ImpactRequest, RankingReport, explain_impact
from .release import Snapshot, load_release
from .sample import sample
from .transport import create_app

TOOL = types.Tool(
    name="analyze_new_competitor_impact",
    description="反查竞品与授权我品的双向选购关系、类型、购买条件和覆盖。可另查品牌原榜。适用新品及在售款。",
    inputSchema=ImpactRequest.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(ChoiceReport | RankingReport).json_schema(mode="serialization")},
    annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
)


def application(snapshot: Snapshot, token: str):
    if snapshot.rankings is None and snapshot.choices is None:
        raise ValueError("当前 MCP 工具需要已发布的竞品榜")
    handlers = {TOOL.name: (TOOL, ImpactRequest, lambda q: explain_impact(snapshot, q))}
    return create_app(token, TOOL, None, workflows=handlers, check_current=snapshot.check_current)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sample", action="store_true")
    source.add_argument("--release", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    token = os.environ.get("CATFORGE_GTM_TOKEN")
    if not token and os.environ.get("CREDENTIALS_DIRECTORY"):
        token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "gtm-token").read_text().strip()
    if not token:
        parser.error("请设置 CATFORGE_GTM_TOKEN")
    try:
        snapshot = sample() if args.sample else load_release(args.release)
        app = application(snapshot, token)
    except (ValueError, OSError, TypeError, KeyError):
        parser.error("无法载入已授权数据，请核对发布清单、凭据和图包")
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
