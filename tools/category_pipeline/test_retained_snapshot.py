import unittest

from retained_snapshot import evidence_exclusions


class RetainedSnapshotTests(unittest.TestCase):
    def test_only_verified_inconsistent_outside_skus_can_leave_the_batch(self):
        issue = {"status": "fail", "object": "sku/peer", "check": "产品主张", "reason": "登记与原文冲突"}
        report = {"checks": {"readback": "passed"}, "business": {"flagged": [issue, dict(issue, object="sku/home")]}}
        facts = dict(archived={"row_id": 12}, current={"row_id": 12}, attributes_matched=1,
                     category_attributes_changed={"comfortable_wind": [None, "-"]})
        source = dict(status="verified", skus={"peer": facts, "home": facts, "other": facts})
        scope = dict(anchors=["home"], candidates=["peer", "other"])

        self.assertEqual(evidence_exclusions(report, source, scope, ["peer"])["peer"]["findings"], [issue])
        for sku in ("home", "other", "unknown"):
            with self.subTest(sku=sku), self.assertRaisesRegex(ValueError, "外牌"):
                evidence_exclusions(report, source, scope, [sku])

        source["skus"]["peer"] = dict(facts, current={"row_id": 13})
        with self.assertRaisesRegex(ValueError, "资料已更新"):
            evidence_exclusions(report, source, scope, ["peer"])
        source["skus"]["peer"] = dict(facts, category_attributes_changed={"energy_level": ["新三级", "新一级"]})
        with self.assertRaisesRegex(ValueError, "属性有新数据"):
            evidence_exclusions(report, source, scope, ["peer"])
