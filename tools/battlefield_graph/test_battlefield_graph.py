import copy
import hashlib
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import battlefield_graph as cli
import battlefield_model as model


class MembershipTests(unittest.TestCase):
    def setUp(self):
        q = dict(SKU="REF-1", 基础市场="对开门", 问题编号="Q1", 角色=model.ROLES[0], 购买问题="蔬菜能放多久？",
                 因素名称="保鲜", 战场编码="KEEP")
        path = dict(q, 卖点编号="S1", 原文依据="claims:5:1", 关注点编号="C1", 题内序号="1", 条件归属="OPTION")
        sku = dict(SKU=q["SKU"], 基础市场=q["基础市场"], 战场编码="KEEP", 战场数="1", 购买问题数="1",
                   核心战场数="1", 最强角色=q["角色"])
        field = dict(基础市场=q["基础市场"], 价值战场="对开门 · 保鲜", 战场编码="KEEP", 成员SKU数="1",
                     其中跨场="0", 核心="1", 重点="0", 辅助="0")
        member = dict(SKU=q["SKU"], 战场编码="KEEP", 价值战场=field["价值战场"], 最强角色=q["角色"],
                      直接依据="Q1/C1/S1", 购买问题="Q1 " + q["角色"])
        other = dict(field, 战场编码="OPTION", 价值战场="可选模块", 成员SKU数="0", 核心="0")
        self.rows = {model.SKUS:[sku], model.QUESTIONS:[q], model.PATHS:[path], model.FIELDS:[field, other], model.MEMBERS:[member]}
        self.review = dict(sample=1, battlefields=2, battlefield_memberships=1, covered=1, cross_field=0, questions=1)

    def test_conditional_field_is_not_membership(self):
        *_, memberships, roles = model.memberships(self.rows, self.review)
        self.assertEqual(set(memberships), {("REF-1", "KEEP")})
        self.assertEqual(roles["REF-1"], {"KEEP": model.ROLES[0]})

    def test_corrupt_or_cross_market_support_stops_build(self):
        for table, change in [(model.MEMBERS, {"最强角色":model.ROLES[2]}), (model.PATHS, {"原文依据":""}),
                              (model.FIELDS, {"基础市场":"十字门"}), (model.SKUS, {"战场数":"2"})]:
            with self.subTest(table=table):
                rows = copy.deepcopy(self.rows)
                rows[table][0].update(change)
                with self.assertRaises(ValueError):
                    model.memberships(rows, self.review)

    def test_repeated_occurrences_are_scoped_by_position(self):
        paths = self.rows[model.PATHS]
        paths.append(dict(paths[0], 题内序号="2"))
        model.memberships(self.rows, self.review)
        paths.append(dict(paths[0]))
        with self.assertRaises(ValueError):
            model.memberships(self.rows, self.review)

    def test_one_sku_can_enter_two_fields_on_different_roles(self):
        q1 = self.rows[model.QUESTIONS][0]
        q2 = dict(q1, 问题编号="Q2", 角色=model.ROLES[1], 战场编码="OPTION")
        self.rows[model.QUESTIONS].append(q2)
        self.rows[model.PATHS].append(dict(self.rows[model.PATHS][0], **q2))
        self.rows[model.PATHS][-1]["条件归属"] = ""
        second = self.rows[model.FIELDS][1]
        second.update(成员SKU数="1", 重点="1", 其中跨场="1")
        self.rows[model.FIELDS][0]["其中跨场"] = "1"
        self.rows[model.MEMBERS].append(dict(self.rows[model.MEMBERS][0], 战场编码="OPTION", 价值战场=second["价值战场"],
                                             购买问题="Q2 " + q2["角色"], 直接依据="Q2/C1/S1", 最强角色=q2["角色"]))
        self.rows[model.SKUS][0].update(战场数="2", 购买问题数="2", 战场编码="KEEP | OPTION")
        self.review.update(questions=2, cross_field=1, battlefield_memberships=2)
        *_, roles = model.memberships(self.rows, self.review)
        self.assertEqual(roles["REF-1"], {"KEEP":model.ROLES[0], "OPTION":model.ROLES[1]})

    def test_missing_price_never_creates_a_pair(self):
        graph = Mock()
        model.attach_comparisons(graph, {model.OVERLAPS:[], model.PAIRS:[]}, {}, {}, {}, {}, "week", {}, {})
        graph.node.assert_not_called()
        model.memberships(self.rows, self.review)

    def test_recorded_prices_must_match_source_and_shared_fields(self):
        graph = Mock()
        row = dict(SKU甲="a", SKU乙="b", 基础市场="m", 渠道="c", 共同战场="f", 价格甲="101", 价格乙="222")
        args = (graph, {model.OVERLAPS:[], model.PAIRS:[row]}, {"f":"f"}, {"a":"a","b":"b"},
                {"a":{"f":"core"}, "b":{"f":"core"}}, {"a":{"基础市场":"m"},"b":{"基础市场":"m"}}, "week",
                {("a","c"):101, ("b","c"):222}, {("a","c"):"a-price", ("b","c"):"b-price"})
        model.attach_comparisons(*args)
        self.assertEqual(graph.link.call_count, 5)
        row["价格甲"] = "100"
        with self.assertRaisesRegex(ValueError, "价格与"):
            model.attach_comparisons(*args)

    def test_queries_resolve_same_member_from_either_end(self):
        row = self.rows[model.MEMBERS][0]
        graph = SimpleNamespace(by_id={"s":"sku", "f":"field"})
        audit = dict(skus={"REF-1":"s"}, fields={"KEEP":"f"})
        edge = {"evidence":[{"relation":"参与价值战场", "detail":row}]}
        for filters, hits in [({"sku":"REF-1"}, {"sku":{"field":edge}}), ({"code":"KEEP"}, {"field":{"sku":edge}})]:
            with patch.object(cli, "adjacent", return_value=hits):
                self.assertEqual(cli.read_members(None, graph, audit, **filters), [row])
        with self.assertRaises(ValueError):
            cli.read_members(None, graph, audit, sku="different")

    def test_foreign_or_changed_upstream_is_rejected(self):
        manifest = {"upstream":{"parsed":{"entry":"old", "manifest":{"graph":"parsed"}}}}
        with patch.object(cli, "read", return_value={"graph_code":"parsed","graph_name":"parsed"}), \
             patch.object(cli, "projection_config"), patch.object(cli, "activate", return_value={"is_current":False}):
            with self.assertRaisesRegex(ValueError, "上游图已换版"):
                cli.check_sources(None, None, {"scope":{}}, {"parsed_config":"test"}, {}, SimpleNamespace(source="default"), manifest)

    def test_both_bulk_directions_cover_each_typed_edge_and_its_entire_evidence(self):
        graph = SimpleNamespace(links={("sku","field","related"):"厂家依据"}, tag="release", source="default")
        proof = hashlib.sha256("厂家依据".encode()).hexdigest()
        outgoing = json.dumps(["sku","field","related",proof])
        incoming = json.dumps(["field","sku","related",proof])
        for back in (incoming, "", outgoing, incoming + "\n" + incoming, incoming.replace(proof, "bad")):
            brain = Mock()
            brain.sql.side_effect = [outgoing, back]
            with self.subTest(back=back):
                if back == incoming:
                    self.assertEqual(cli.verify_edges(brain, graph), {"out":1,"in":1})
                else:
                    with self.assertRaises(ValueError):
                        cli.verify_edges(brain, graph)

    def test_query_excludes_other_and_conditional_reasons_from_same_question(self):
        direct = self.rows[model.PATHS][0]
        conditional = dict(direct, 战场编码="", 条件归属="KEEP")
        graph = SimpleNamespace(by_id={"q":"slug"})
        audit = {"questions":{model.canonical(("REF-1","Q1")):"q"}}
        with patch.object(cli, "pages", return_value={"slug":{"data":{"paths":[direct, conditional]}}}):
            self.assertEqual(cli.supporting_paths(None, graph, audit, self.rows[model.MEMBERS]),
                             [dict(fields=["KEEP"], question_page="slug", detail=direct)])


if __name__ == "__main__":
    unittest.main()
