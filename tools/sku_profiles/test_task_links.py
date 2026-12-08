import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from five_dimensions import repair_task_links


SCOPE = "S1@T1成立"


def build(scope=SCOPE, extra=None):
    """One job T1, one optional job T10, one sell S1, one standard C1.

    T1 and S1 cite the same non-empty excerpt '三侧齐平' under ref 'E1'; the original
    text contains '支持三侧齐平'. relations carry T1—对应关注点→C1 and C1—由卖点回应→S1.
    """
    record = {
        "source_slots": {
            "E1": {"title": "嵌入卖点", "description": "机身支持三侧齐平，适配标准地柜。"},
            "E2": {"title": "其他卖点", "description": "整机占地0.47平方米。"},
        },
        "items": [
            {"id": "S1", "dimension": "卖点", "name": "三侧齐平",
             "evidence": [{"ref": "E1", "excerpt": "三侧齐平"}]},
            {"id": "T1", "dimension": "任务", "name": "嵌入橱柜",
             "evidence": [{"ref": "E1", "excerpt": "三侧齐平"}]},
            {"id": "C1", "dimension": "关注点", "name": "安装尺寸", "evidence": []},
        ],
        "relations": [
            {"from": "T1", "relation": "对应关注点", "to": "C1", "evidence": ["E1"]},
            {"from": "C1", "relation": "由卖点回应", "to": "S1", "evidence": ["E1"]},
        ],
        "购买决策因素画像": {"购买问题": [{
            "编号": "Q1", "用户任务": ["T1"],
            "选择标准": [{"关注点": "C1", "直接回应": ["S1"], "支持范围": scope}],
        }]},
    }
    if extra is not None:
        extra(record)
    return record


def with_t10(record):
    record["items"].append({"id": "T10", "dimension": "任务", "name": "其他任务",
                            "evidence": [{"ref": "E1", "excerpt": "三侧齐平"}]})
    record["relations"].append({"from": "T10", "relation": "对应关注点", "to": "C1", "evidence": ["E1"]})
    record["购买决策因素画像"]["购买问题"][0]["用户任务"] = ["T1", "T10"]


def direct_task_links(record, sells=("S1",)):
    return {(r["from"], r["to"]) for r in record["relations"] if r["relation"] == "由卖点回应"
            and r["to"] in sells and r["from"] != "C1"}


def standard(record):
    return record["购买决策因素画像"]["购买问题"][0]["选择标准"][0]


class RepairTaskLinksTests(unittest.TestCase):
    def test_affirmative_pair_adds_task_link_after_repair(self):
        record = build()
        self.assertEqual(set(), direct_task_links(record))
        repaired = repair_task_links(record)
        self.assertEqual({("T1", "S1")}, direct_task_links(repaired))
        added = [r for r in repaired["relations"]
                 if r["relation"] == "由卖点回应" and r["from"] == "T1"]
        self.assertEqual([{"from": "T1", "relation": "由卖点回应", "to": "S1", "evidence": ["E1"]}], added)

    def test_existing_task_to_criterion_edge_is_not_a_direct_link(self):
        record = build()
        self.assertIn({"from": "T1", "relation": "对应关注点", "to": "C1", "evidence": ["E1"]},
                      record["relations"])
        repaired = repair_task_links(record)
        self.assertNotIn(("T1", "S1"),
                         {(r["from"], r["to"]) for r in record["relations"] if r["relation"] == "对应关注点"})
        self.assertIn(("T1", "S1"), direct_task_links(repaired))

    def test_negated_pairs_stay_gap(self):
        for word in ("不成立", "不支持", "无法证明", "未能证实", "待核"):
            record = repair_task_links(build(scope=f"S1@T1{word}"))
            self.assertEqual(set(), direct_task_links(record), word)

    def test_wrong_sentence_stays_gap(self):
        def change(record):
            record["source_slots"]["E1"]["description"] = "机身支持两侧齐平，适配标准地柜。"
        self.assertEqual(set(), direct_task_links(repair_task_links(build(extra=change))))

    def test_excerpt_must_exist_in_original_text(self):
        def change(record):
            record["source_slots"]["E1"]["description"] = "机身支持两侧齐平，适配标准地柜。"
        self.assertEqual(set(), direct_task_links(repair_task_links(build(extra=change))))

    def test_comparison_premise_pairs_stay_gap(self):
        for scope, extra in (
                ("S1@T1仅作比较前提", None),
                ("S1@T1仅当安装位预留时成立", None),
                ("如果S1@T1成立", None),
                ("仅在嵌入式橱柜中S1@T1成立", None),
                ("S1@T1仅作比较前提", lambda r: standard(r).update({"比较前提": ["S1"]})),
        ):
            record = repair_task_links(build(scope=scope, extra=extra))
            self.assertEqual(set(), direct_task_links(record), scope)

    def test_other_sell_premise_does_not_block_direct_sell(self):
        def extra(record):
            record["items"].append({"id": "S2", "dimension": "卖点", "name": "紧凑占地",
                                    "evidence": [{"ref": "E1", "excerpt": "三侧齐平"}]})
            record["relations"].append({"from": "C1", "relation": "由卖点回应", "to": "S2", "evidence": ["E1"]})
            std = standard(record)
            std["直接回应"] = ["S1", "S2"]
            std["比较前提关联"] = [{"卖点": "S2", "目标": "T1"}]
        record = repair_task_links(build(extra=extra))
        self.assertEqual({("T1", "S1")}, direct_task_links(record))

    def test_other_job_premise_does_not_block_direct_job(self):
        scope = "S1@T10仅作比较前提；S1@T1成立"

        def extra(record):
            with_t10(record)
            standard(record)["比较前提关联"] = [{"卖点": "S1", "目标": "T10"}]
        record = repair_task_links(build(scope=scope, extra=extra))
        self.assertEqual({("T1", "S1")}, direct_task_links(record))

    def test_premise_link_on_same_pair_stays_gap(self):
        def extra(record):
            standard(record)["比较前提关联"] = [{"卖点": "S1", "目标": "T1"}]
        record = repair_task_links(build(extra=extra))
        self.assertEqual(set(), direct_task_links(record))

    def test_premise_on_same_sell_blocks_all_its_jobs(self):
        scope = "S1@T1仅作比较前提"

        def extra(record):
            with_t10(record)
            standard(record)["比较前提"] = ["S1"]
        record = repair_task_links(build(scope=scope, extra=extra))
        self.assertEqual(set(), direct_task_links(record))

    def test_t10_reference_is_not_matched_to_t1(self):
        scope = "S1@T10成立"

        def extra(record):
            with_t10(record)
        record = repair_task_links(build(scope=scope, extra=extra))
        self.assertEqual({("T10", "S1")}, direct_task_links(record))
        self.assertNotIn(("T1", "S1"), direct_task_links(record))

    def test_missing_criterion_edge_stays_gap(self):
        def extra(record):
            record["relations"] = [r for r in record["relations"] if r["from"] != "T1"]
        self.assertEqual(set(), direct_task_links(repair_task_links(build(extra=extra))))

    def test_missing_criterion_reply_stays_gap(self):
        def extra(record):
            record["relations"] = [r for r in record["relations"] if r["from"] != "C1"]
        self.assertEqual(set(), direct_task_links(repair_task_links(build(extra=extra))))

    def test_no_shared_excerpt_stays_gap(self):
        def extra(record):
            record["items"][1]["evidence"] = [{"ref": "E1", "excerpt": "适配标准地柜"}]
        self.assertEqual(set(), direct_task_links(repair_task_links(build(extra=extra))))

    def test_repeated_repair_is_idempotent(self):
        once = repair_task_links(build())
        twice = repair_task_links(copy.deepcopy(once))
        self.assertEqual(once["relations"], twice["relations"])
        self.assertEqual(1, len([r for r in twice["relations"]
                                 if (r["from"], r["relation"], r["to"]) == ("T1", "由卖点回应", "S1")]))


if __name__ == "__main__":
    unittest.main()
