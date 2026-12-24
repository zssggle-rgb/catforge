import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import review


class OriginalBenefitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config.json"
        self.scope = dict(project_id="test", category_code="KETTLE")
        self.settings = dict(coarse=".", output="out", definitions="definitions.json",
                             version="trial", max_categories=2)
        self.save("config.json", self.settings)
        self.defs = [dict(code="C1", name="快速烧水", definition="缩短等热水时间", pattern="迅速烧开|快煮", contrast="C2"),
                     dict(code="C2", name="便于清洗", definition="减少清洗工作", pattern="容易清洗", contrast="C1")]
        self.save("definitions.json", dict(**self.scope, categories=self.defs))
        rows = []
        texts = [("A", "G1", "快煮", "容易清洗，也能迅速烧开"), ("B", "G2", "容易清洗", "容易清洗"),
                 ("C", "G2", "获奖", "快煮研究成果得奖"), ("D", "G1", "即开即用", "用水时少等几分钟")]
        for sku, group, title, body in texts:
            rows.append(dict(SKU=sku, 条目="E4", 品牌=sku, 型号="m", 粗组=group, 原文标题=title, 原文说明=body,
                             原JSON摘要=sku, 原表证据=sku+":4", 与备选分差="0.04"))
        review.write_csv(self.root/"卖点归属.csv", rows[0], rows)
        groups = [dict(粗组=g, 卖点数=2, SKU数=2, 代表SKU=s, 代表条目="E4") for g,s in (("G1","A"), ("G2","B"))]
        review.write_csv(self.root/"粗组.csv", groups[0], groups)
        source = [(r["SKU"], r["条目"], r["原JSON摘要"]) for r in rows]
        stamp = hashlib.sha256(json.dumps(source, separators=(",", ":")).encode()).hexdigest()
        self.save("manifest.json", dict(**self.scope, source_kind="original", probe=None, source_sha256=stamp,
                                       snapshot="snap", item_count=4, sku_count=4, groups=2))
        self.changes = dict(source=review.digest(self.root/"卖点归属.csv"),
                            dispositions={"C/E4":"品牌或认证背景"}, examples={"C1":"D/E4"}, decisions=[
                            dict(row="D/E4", code="C1", action="add", reason="同义原文", field="原文说明", quote="少等几分钟")])
        self.save("changes.json", self.changes)
        self.save("config.json", dict(self.settings, decisions="changes.json"))

    def save(self, filename, content):
        (self.root/filename).write_text(json.dumps(content, ensure_ascii=False))

    def test_complete_input_multilabel_zero_and_replay(self):
        self.assertEqual(review.prepare(self.config)["examples"], 4)
        first = review.apply(self.config)
        self.assertEqual((first["slots"], first["links"], first["unlinked"]), (4,4,1))
        self.assertEqual(first, review.apply(self.config))
        for filename, signature in first["files"].items():
            self.assertEqual(signature, review.digest(self.root/"out"/filename))
        links = review.read_csv(self.root/"out/原文关联.csv")
        self.assertEqual({(r["SKU"],r["编码"]) for r in links}, {("A","C1"),("A","C2"),("B","C2"),("D","C1")})
        self.assertEqual(next(r for r in links if r["SKU"] == "D")["起点"], "3")

    def test_rejects_invalid_evidence_conflicting_or_stale_decisions(self):
        for bad in [dict(self.changes, source="other"), dict(self.changes, dispositions={"D/E4":"购买利益待判"}),
                    dict(self.changes, decisions=[dict(self.changes["decisions"][0], quote="不存在的原句")])]:
            with self.subTest(bad=bad):
                self.save("changes.json", bad)
                with self.assertRaises(ValueError):
                    review.apply(self.config)
        self.save("config.json", dict(self.settings, max_categories=1))
        with self.assertRaises(ValueError):
            review.apply(self.config)

    def test_context_and_excerpts(self):
        self.defs[0].update(requires_context="热水", exclude="竞品", exclude_row="论文")
        self.save("definitions.json",dict(**self.scope, categories=self.defs))
        d = review.catalog(self.root/"definitions.json", self.scope, 2)["C1"]
        for title, text in [("热水","竞品快煮"), ("热水","不支持快煮"), ("论文热水","迅速烧开"), ("茶","迅速烧开")]:
            self.assertIsNone(review.evidence({"原文标题":title, "原文说明":text}, d))
        self.assertEqual(review.evidence({"原文标题":"热水","原文说明":"升温，几分钟迅速烧开。"}, d),
                         ("原文说明",3,"几分钟迅速烧开"))

    def test_rejects_wrong_group_release(self):
        manifest = review.read_json(self.root/"manifest.json")
        for change in (dict(source_kind="parsed"), dict(source_sha256="wrong"), dict(item_count=5)):
            self.save("manifest.json",dict(manifest, **change))
            with self.assertRaises(ValueError):
                review.inputs(self.config)
