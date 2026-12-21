"""Exercise the actual cross-language delivery boundary with synthetic inputs."""
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from catforge_gtm.category_pack import CategoryPack
from catforge_gtm.expert_dispatch import CategoryImpact, dispatch
from catforge_gtm.sample import sample
from catforge_gtm.semantic import Edition
from catforge_gtm.choices import Choices


def test_category_manager_receipt():
    snap = sample()
    card = dict(market="市场甲", fields={}, limits=[], tracking={}, role_summary="该款在本市场有基础候选。")
    pack = CategoryPack("a"*64, "b"*64, {}, {"A": card}, {}, {}, {}, {}, ("W1", "W2", "W3", "W4"))
    edition = Edition(graph="category-expert-v1", version=pack.edition, entry="test",
                      manifest_sha256=pack.digest, review_status="candidate")
    snap = replace(snap, category_pack=pack, choices=Choices(edition, frozenset({"A"}), {}))
    query = CategoryImpact(own="A", compact=True, plan=True, with_evidence=True,
                           view="both", prompt="本款的主要竞品有哪些？为什么？")
    result = dispatch({"REFRIGERATOR": snap}, query)
    assert result.record["analysis_id"] == result.source_analysis_id
    assert card["role_summary"] in result.manager_report
    assert result.question_id == "CR-05" and result.next_checks
    assert all(s.startswith("建议") and len(s.splitlines()) == 1 for s in result.next_checks)
    if shutil.which("node"):
        check_receipt(result.model_dump_json())

    prompt = "样例-冰箱-A在样例-冰箱-X的竞品榜排第几？平台电商呢？"
    pair = dispatch({"REFRIGERATOR": snap}, query.model_copy(update={"prompt": prompt}))
    assert pair.focus == "rankings" and pair.subjects == ("样例-冰箱-A", "样例-冰箱-X")
    assert "平台电商未单独发布" in pair.manager_report and "未见名次" in pair.manager_report


def check_receipt(payload):
    subprocess.run(["node", "--input-type=module", "-e", """
        import { verifyBrief } from "./contract.mjs";
        import { readFileSync } from "node:fs";
        const data = JSON.parse(readFileSync(0, "utf8"));
        const tool = "analyze_new_competitor_impact";
        if (!verifyBrief(tool, data)) throw Error("valid category brief rejected");
        if (verifyBrief(tool, {...data, next_checks:["逐款核对"]})) throw Error("invalid brief accepted");
    """], cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
        input=payload, text=True, check=True)
