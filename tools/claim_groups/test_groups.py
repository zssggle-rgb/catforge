import hashlib
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from encoder import cached_vectors
from group import cluster, load_items, original_selling_points, run


class ClaimGroupsTest(unittest.TestCase):
    def test_original_slots_use_source_words_and_order(self):
        slot = dict(kind="selling_point", slot=9, role="其他厂家卖点", title="", description="原文",
                    evidence_id="row:9", analysis="模型总结")
        source = dict(sku="sku", source_slots={"E9": slot, "E3": dict(kind="audience_text"),
                      "E2": dict(kind="positioning"), "E4": dict(slot, slot=4, evidence_id="row:4")})
        items = list(original_selling_points(source))
        self.assertEqual([i["item_id"] for i in items], ["E4", "E9"])
        self.assertTrue(all(i["statement"] == "原文" for i in items))
        with self.assertRaisesRegex(ValueError, "sku/E9"):
            list(original_selling_points(dict(sku="sku", source_slots={"E9": dict(slot, evidence_id="")})))

    def test_incremental_clusters_keep_ownership_and_flag_singletons(self):
        v = np.array([[1, 0, 0], [1, 0, 0], [0.99, 0.03, 0], [0, 1, 0]], np.float32)
        v /= np.linalg.norm(v, axis=1, keepdims=True)
        groups, _, decisions = cluster(v, ["a", "a", "b", "c"], 0.82, 0.03)
        self.assertEqual(groups, [[0, 1, 2], [3]])
        self.assertEqual([d[4] for d in decisions[:2]], [2, 2])
        self.assertIn(decisions[2][4], [0, 1])
        self.assertIn("单条组", decisions[3][-1])
        self.assertIsNone(decisions[3][4])
        self.assertEqual(cluster(v[:2], ["a", "a"], 0.8, 0.05)[2][0][-1], "仅同款成员")
        with self.assertRaises(ValueError):
            cluster(v, [], 0.8, 0.03)

    def test_cache_reuses_only_matching_text_and_model(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cache"
            encoder = Mock(namespace="v1")
            encoder.encode.side_effect = lambda texts: np.tile([[1., 0.]], (len(texts), 1))
            _, encoded = cached_vectors(["one", "one", "two"], encoder, path, 8)
            self.assertEqual(encoded, 2)
            _, encoded = cached_vectors(["two", "new"], encoder, path, 8)
            self.assertEqual(encoded, 1)
            self.assertEqual(encoder.encode.call_args.args[0], ["new"])
            encoder.namespace = "v2"
            self.assertEqual(cached_vectors(["one"], encoder, path, 8)[1], 1)
            encoder.encode.side_effect = lambda texts: np.zeros((len(texts), 2))
            with self.assertRaisesRegex(ValueError, "归一化"):
                cached_vectors(["bad"], encoder, path, 8)

    def test_verify_source_before_filtering_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            scope = {"category_code": "TEST", "project_id": "test", "skill_sha256": "signed"}
            (p / "运行清单.json").write_text(json.dumps(dict(scope, sku_order=["sku"], snapshot="snap")))
            folder = p / "sku"
            folder.mkdir()
            source = dict(scope, sku="sku", fact_snapshot="snap", brand="B", model="M",
                          items=[dict(dimension="卖点", id="S1", name="名称", statement="已有含义"),
                                 dict(dimension="场景", id="U1")])
            source["source_slots"] = {"E4": dict(kind="selling_point", slot=4, role="商详卖点",
                                                 title="即开即热", description="即开即热", evidence_id="row:4"),
                                      "E8": dict(kind="selling_point", slot=8, role="商详卖点",
                                                 title="  ", description="", evidence_id="row:8")}
            raw = json.dumps(source).encode()
            (folder / "五维分析.json").write_bytes(raw)
            (folder / "执行记录.json").write_text(json.dumps(dict(sku="sku", state="已校验",
                                                       original_sha256=hashlib.sha256(raw).hexdigest())))
            self.assertEqual([i["item_id"] for i in load_items(p, scope)[1]], ["S1"])
            config = p / "test-category.json"
            binding = p / "bind.json"
            binding.write_text(json.dumps(dict(parsed_bindings="parsed.json", model_dir="local-model",
                                               cache="cache.sqlite3", output="groups")))
            (p / "rules.json").write_text(json.dumps(dict(encoder={"batch_size": 2},
                         grouping=dict(join_similarity=0.7, review_margin=0.035))))
            encoder = Mock(namespace="local-test", encode=lambda texts: np.ones((len(texts), 1)))
            resolved = (dict(scope, claim_grouping="rules.json"), None, None, {"profiles": p})
            with patch("group.options", return_value=resolved), patch("group.Encoder", return_value=encoder):
                trial = run(config, binding, probe=1)
                self.assertNotIn("output", trial)
                output = run(config, binding)
                self.assertEqual(output["encoded_texts"], 0)
                self.assertEqual(run(config, binding)["output"], output["output"])
            with (Path(output["output"]) / "卖点归属.csv").open(encoding="utf-8-sig") as stream:
                row, = csv.DictReader(stream)
            self.assertEqual((row["SKU"], row["条目"], row["待复核原因"]), ("sku", "S1", "单条组"))
            binding.write_text(json.dumps(dict(json.loads(binding.read_text()), source_kind="original")))
            with patch("group.options", return_value=resolved), patch("group.Encoder", return_value=encoder):
                original = run(config, binding)
                self.assertNotEqual(original["output"], output["output"])
                self.assertEqual(original["encoder_fingerprint"], output["encoder_fingerprint"])
                self.assertEqual(run(config, binding)["encoded_texts"], 0)
            with (Path(original["output"]) / "卖点归属.csv").open(encoding="utf-8-sig") as stream:
                original_row, blank = csv.DictReader(stream)
            self.assertEqual((original_row["粗组"], original_row["条目"], original_row["原文说明"],
                              original_row["原表证据"]), ("R0001", "E4", "即开即热", "row:4"))
            self.assertNotIn("已有含义", original_row)
            self.assertEqual((blank["粗组"], blank["条目"], blank["原表证据"], blank["待复核原因"]),
                             ("", "E8", "row:8", "原文正文为空"))
            self.assertEqual((original["item_count"], original["groups"], original["unique_text_count"]), (2, 1, 1))
            with self.assertRaisesRegex(ValueError, "输入口径"):
                load_items(p, scope, source_kind="unknown")
            (folder / "五维分析.json").write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "sku"):
                load_items(p, scope)
