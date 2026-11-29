import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from ac_audience_normalize import normalize
from ac_audience_review import write_json


class CanonicalAudienceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.json"
        self.dictionary = self.root / "dictionary.json"
        self.groups = [
            {"code": "TENANT", "terms": {"等义原词": ["租客", "租户"], "含更细限定": ["长租家庭"]}},
            {"code": "LARGE", "terms": {"等义原词": ["大户型"]}, "blocked_prefixes": {"大户型": ["中"]}},
        ]
        write_json(self.dictionary, self.groups)

    def data(self, sentences):
        rows = [{"sku": f"AC{i}", "brand": "示例牌", "model": f"示例{i}", "evidence_id": f"row:{i}",
                 "source_state": "single_text" if text else "missing",
                 "statements": [{"raw": text}] if text else []} for i, text in enumerate(sentences)]
        write_json(self.source, {"stage": "sku_evidence", "category_code": "AC",
                                 "project_id": "catforge-test", "period": "2026-10",
                                 "source_file_id": "fixture", "rows": rows})

    def test_aliases_specific_terms_and_context(self):
        self.data(["租客或租户", "长租家庭", "不适合租客，面向大户型用户", "中大户型，关注房租", ""])
        result = normalize(self.source, self.dictionary)
        self.assertEqual(result["covered"], 3)
        self.assertEqual(result["sku_counts"], {"LARGE": 1, "TENANT": 2})
        one = result["rows"][0]["memberships"]
        self.assertEqual(len(one), 1)
        self.assertEqual([s["quote"] for s in one[0]["evidence"]], ["租客", "租户"])
        self.assertEqual(result["rows"][1]["memberships"][0]["evidence"][0]["relation"], "含更细限定")
        self.assertEqual(result["rows"][2]["held_for_review"][0]["code"], "TENANT")
        self.assertEqual(result["rows"][3]["memberships"], [])
        self.assertEqual(result["rows"][4]["source_state"], "missing")

    def test_reject_duplicate_codes_and_unsupported_relation(self):
        self.data(["租客"])
        write_json(self.dictionary, self.groups + self.groups)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            normalize(self.source, self.dictionary)
        self.groups[0]["terms"]["相关"] = ["房租"]
        write_json(self.dictionary, self.groups)
        with self.assertRaisesRegex(ValueError, "relation"):
            normalize(self.source, self.dictionary)

    def test_cli_is_repeatable(self):
        self.data(["租户"])
        out = self.root / "nested" / "mapping.json"
        cmd = [sys.executable, str(SCRIPTS / "ac_audience_normalize.py"), "--extraction", self.source,
               "--dictionary", self.dictionary, "--out", out]
        subprocess.run(cmd, check=True)
        first = out.read_bytes()
        subprocess.run(cmd, check=True)
        self.assertEqual(first, out.read_bytes())
        self.assertEqual(json.loads(first)["review_status"], "pending")
