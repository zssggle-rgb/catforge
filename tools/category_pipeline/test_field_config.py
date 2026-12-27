from copy import deepcopy
from unittest import TestCase

import field_audit
import field_config
from field_purposes import catalogue


def fixture():
    param = {"P.fresh_ac": dict(raw="是", evidence_id="source")}
    docs = {"a": dict(passages={"E1": ["E", "独立新风系统"]}, source_sha256="v")}
    data = dict(scope=dict(category_code="AC"), comparison=dict(products={"a": dict(parameters=param)}),
                docs=docs, audit={})
    topics = {"air": dict(name="空气干净健康", signals=[])}
    link = dict(level="lead", config=[], evidence=[
        dict(role="核心", recovered=False, reason="H1", refs=["E1"])])
    graph = dict(scope=data["scope"], topics=topics,
                 products={"a": dict(source_sha256="v", links={"air": link})})
    return data, graph, {"a": dict(parameters=param)}, link


class ConfigChecks(TestCase):
    def test_frozen_old_graph_unchanged_and_verified_projection_idempotent(self):
        data, graph, nodes, link = fixture()
        original = deepcopy(graph)
        field_config.attach(data, graph["products"], graph["topics"])
        self.assertEqual(graph, original)
        field_config.enable(data)
        for _ in range(2):
            field_config.attach(data, graph["products"], graph["topics"])
            self.assertEqual(link["config"], ["P.fresh_ac"])
            self.assertEqual(field_audit.check_published(graph, nodes, data["docs"])["primary"], 1)
        self.assertEqual(link["config_sources"][0]["evidence_id"], "source")

    def test_unknown_negative_off_topic_and_quarantined(self):
        for case in ("unknown", "no", "elsewhere", "negated", "recover", "missing", "secondary"):
            with self.subTest(case):
                data, graph, nodes, link = fixture()
                param = nodes["a"]["parameters"]["P.fresh_ac"]
                if case == "unknown":
                    param["raw"] = None
                elif case == "no":
                    param["raw"] = "否"
                elif case == "elsewhere":
                    graph["topics"]["air"]["name"] = "电费"
                elif case == "negated":
                    data["docs"]["a"]["passages"]["E1"][1] = "不支持新风"
                elif case == "recover":
                    link["evidence"][0]["recovered"] = True
                elif case == "secondary":
                    link["evidence"][0]["role"] = "重要"
                else:
                    param.pop("evidence_id")
                field_config.enable(data)
                field_config.attach(data, graph["products"], graph["topics"])
                self.assertFalse(link["config"])
                with self.assertRaises(ValueError):
                    field_audit.check_published(graph, nodes, data["docs"])

    def test_missing_or_substituted_evidence_fails_readback(self):
        for change in ("config", "config_sources", "ref", "reason", "evidence_id", "raw"):
            data, graph, nodes, link = fixture()
            field_config.enable(data)
            field_config.attach(data, graph["products"], graph["topics"])
            if change in link:
                link[change].clear()
            else:
                link["config_sources"][0][change] = "foreign"
            with self.assertRaises(ValueError):
                field_audit.check_published(graph, nodes, data["docs"])

    def test_option_is_never_promoted(self):
        data, graph, nodes, link = fixture()
        link["level"] = "option"
        link["evidence"][0]["role"] = "重要"
        field_config.enable(data)
        field_config.attach(data, graph["products"], graph["topics"])
        self.assertEqual(link["config"], ["P.fresh_ac"])
        self.assertEqual(link["level"], "option")
        data["audit"]["config_contract"] = "different"
        with self.assertRaises(ValueError):
            field_config.rules(data)

    def test_category_values_and_unexplained_loss(self):
        data, graph, nodes, link = fixture()
        docs = {"b": dict(groups=dict(reasons=dict(value=dict(whole={}))))}
        products = dict(nodes, b=dict(parameters={}))
        self.assertEqual(field_config.vocabulary("AC", products), {("P.fresh_ac", "是")})
        self.assertFalse(field_config.vocabulary("TV", products))

        def ask(stage, message, packet):
            if stage == "field_discovery":
                self.assertEqual(packet["parameters"]["P1"], ["P.fresh_ac", "是"])
                return dict(purposes=[dict(name="健康", question="问题", compare="新风", signals=["P1"])])
            return dict(items={"1": dict(contrast="使用不同", jobs=[["换气", "问题", "换气", ""]])})

        decisions = []
        catalogue(docs, products, data, ask, decisions=decisions)
        self.assertEqual(decisions[0]["status"], "needs_review")

    def test_coordinated_washing_and_drying_still_require_registered_and_text_evidence(self):
        drying, technology = field_config.RULES["WASHER"][:2]
        for title in ("把洗和烘一次完成", "洗与烘一体", "洗涤、烘一键完成"):
            self.assertTrue(field_config.matches(drying, title, "有", "快速洗烘一体程序"))
            self.assertTrue(field_config.matches(technology, title, "冷凝", "冷凝烘干"))
            self.assertFalse(field_config.matches(drying, title, "无", "快速洗烘一体程序"))
            self.assertFalse(field_config.matches(drying, title, "有", "不支持洗和烘"))
            self.assertFalse(field_config.matches(technology, title, "冷凝", "热泵低温烘干"))
        self.assertFalse(field_config.matches(drying, "洗得干净护衣护形", "有", "快速洗烘一体程序"))

    def test_all_five_category_rules_and_refresh_rate_precision(self):
        for code, title, key, value, text in [
            ("WASHER", "洗烘一步到位", "drying_type", "热泵", "热泵低温烘干"),
            ("TV", "高速运动流畅", "screen_refresh_rate", "144HZ", "原生144Hz"),
            ("AC", "空气健康", "fresh_ac", "是", "新风系统"),
            ("ELECTRIC_WATER_HEATER", "快速加热", "heating_method", "双管加热", "双管变频加热"),
            ("FREEZER", "少除霜", "refrigeration_method", "风冷", "风冷无霜"),
        ]:
            self.assertTrue(any(r.field == key and field_config.matches(r, title, value, text)
                                for r in field_config.RULES[code]))
        self.assertFalse(field_config.matches(field_config.RULES["TV"][0], "运动", "120HZ", "144Hz"))
        self.assertFalse(field_config.matches(field_config.RULES["TV"][0], "运动", "120HZ", "1120Hz"))
