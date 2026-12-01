# ruff: noqa: E402 -- factory scripts are imported from their CLI directory
import csv
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from ac_allocation.inputs import digest
from ac_direct.engine import Rules, compare_price, evaluate
from ac_direct.entries import PurchaseEvidence, validate_fit
from ac_direct.inputs import Product, load_snapshot, number, read_trades
from ac_direct.profiles import Profile, claim_grades, demand_nodes
from verify_ac_direct_competitors import verify


def make_product(key, price=100, cooling=100):
    profile = Profile(
        {"大空间"},
        {"均温"},
        {"客厅"},
        {"覆盖"},
        {"reach": (1, "ref")},
        volume_points=5,
        purchases={
            "reach": [
                PurchaseEvidence(
                    "reach",
                    "覆盖",
                    "主打",
                    "ref",
                    "覆盖大房间",
                    ("大空间",),
                    ("reach",),
                )
            ]
        },
    )
    return Product(
        key,
        key,
        key,
        "柜式",
        F(cooling),
        F(120),
        "冷暖",
        {"专业电商": (F(10), F(price))},
        {"S15": profile},
        "1",
    )


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((SCRIPTS / "ac_direct/rules.json").read_text())
        self.rules = Rules.parse(self.config)
        self.a = make_product("A")

    def decide(self, b):
        return evaluate(self.a, b, "S15", compare_price(self.a, b), self.rules)

    def test_inclusive_directional_limits(self):
        for price in (75, 125):
            self.assertEqual(self.decide(make_product("B", price=price)).status, "通过")
        for price in ("74.9999", "125.0001"):
            self.assertEqual(self.decide(make_product("B", price=price)).status, "排除")
        for cool in (75, 125):
            self.assertEqual(
                self.decide(make_product("B", cooling=cool)).status, "通过"
            )
        b = make_product("B", price=75)
        self.assertEqual(
            evaluate(b, self.a, "S15", compare_price(b, self.a), self.rules).status,
            "排除",
        )

    def test_shared_volume_weights(self):
        b = make_product("B", 120)
        self.a.trades["平台电商"] = (F(100), F(90))
        b.trades["平台电商"] = (F(1), F(100))
        px = compare_price(self.a, b)
        self.assertEqual(px.target, F(1090, 11))
        self.assertEqual(px.peer, F(1300, 11))
        b.trades = {"其他": (F(5), F(50))}
        self.assertEqual(self.decide(b).status, "待核")
        b.form = "挂式"
        self.assertEqual(self.decide(b).reason, "安装形态不同")

    def test_unknown_exclusions_and_conflicts(self):
        b = make_product("B")
        b.cooling = None
        self.assertEqual(self.decide(b).status, "待核")
        b.cooling = F(126)
        self.assertEqual(self.decide(b).reason, "额定冷量超限")
        b.cooling = F(120)
        b.form = "挂式"
        self.assertEqual(self.decide(b).reason, "安装形态不同")
        b.form = "柜式"
        b.thermal_type = "单冷"
        self.assertEqual(self.decide(b).status, "排除")
        self.a.thermal_type = "单冷"
        self.assertEqual(self.decide(b).points["制热参数"], 5)
        b.markets["S15"].flags = ["原商详混款"]
        self.assertEqual(self.decide(b).status, "待核")

    def test_task_claim_direction_and_missing_points(self):
        b = make_product("B")
        proof = b.markets["S15"].purchases["reach"][0]
        b.markets["S15"].purchases = {"other": [proof]}
        self.assertEqual(self.decide(b).status, "同场观察")
        b.markets["S15"].purchases = {}
        self.assertEqual(self.decide(b).status, "待核")
        from dataclasses import replace

        b.markets["S15"].purchases = {"reach": [replace(proof, tasks=())]}
        self.assertEqual(self.decide(b).status, "通过")
        self.assertIsNone(self.decide(b).points["任务"])
        b.markets["S15"].purchases = {"reach": [replace(proof, tasks=("另一项",))]}
        self.assertEqual(self.decide(b).points["任务"], 0)
        b.markets["S15"].purchases = {"reach": [proof]}
        b.markets["S15"].claims = {}
        self.assertIsNone(self.decide(b).points["卖点"])
        b.markets["S15"].claims = {"reach": (0.5, "ref")}
        b.markets["S15"].audiences.add("商用")
        self.a.markets["S15"].concerns = set()
        b.heating = None
        d = self.decide(b)
        self.assertEqual(d.points["卖点"], 10)
        self.assertEqual(d.points["客群"], 10)
        self.assertIsNone(d.points["关注点"])
        self.assertEqual(d.missing, 25)

    def test_graph_fit_receipt_checks_scope_threshold_and_source_row(self):
        scope = {"卖点": ["reach"], "场景": ["room-space"], "关注点": ["coverage"]}
        hits = {
            "卖点": {"reach": ["model_point_comparison:42:slot4"]},
            "场景": {"room-space": ["model_point_comparison:42:slot3"]},
            "关注点": {},
        }
        profile = {
            "directions": {"reach": scope},
            "fit_policy": {
                "minimum_fraction": [2, 3],
                "required_any": [],
                "weights": {"卖点": 20, "场景": 20, "关注点": 10},
            },
        }
        fit = {
            "passed": True,
            "core": True,
            "accepted": ["reach"],
            "scores": {"reach": [40, 50, 0]},
        }
        row = {"fit": fit, "purchases": [{"code": "reach", "graph_hits": hits}]}
        validate_fit(profile, row, {"fit": fit}, "42")
        with self.assertRaisesRegex(ValueError, "图谱节点、来源或得分"):
            validate_fit(profile, row, {"fit": fit}, "4")
        hits["场景"] = {}
        fit["scores"]["reach"][0] = 20
        with self.assertRaisesRegex(ValueError, "图谱节点、来源或得分"):
            validate_fit(profile, row, {"fit": fit}, "42")

    def test_only_common_graph_directions_score(self):
        left, right = self.a.markets["S15"], make_product("B")
        peer = right.markets["S15"]
        for item in (left, peer):
            item.direction_nodes = {
                "reach": {
                    "目标客群": ["大户型"],
                    "场景": ["客餐厅"],
                    "关注点": ["覆盖"],
                }
            }
            item.direction_claims = {"reach": {"reach": (0.5, "共同方向原文")}}
        left.purchases["draft"] = left.purchases["reach"]
        left.direction_nodes["draft"] = {
            "目标客群": ["怕风"],
            "场景": ["卧室"],
            "关注点": ["风感"],
        }
        left.direction_claims["draft"] = {"reach": (1.0, "其他原文")}
        decision = self.decide(right)
        self.assertEqual(decision.points["关注点"], 10)
        self.assertEqual(decision.evidence["concerns"], ["覆盖"])
        self.assertEqual(
            decision.evidence["claim_matches"]["reach"], ["共同方向原文"] * 2
        )

    def test_price_uses_the_channels_where_both_enter_this_market(self):
        peer = make_product("B")
        self.a.trades["平台电商"] = (F(2), F(220))
        peer.trades["平台电商"] = (F(4), F(200))
        self.a.markets["S15"].admitted_channels = ("平台电商",)
        peer.markets["S15"].admitted_channels = ("专业电商", "平台电商")
        price = compare_price(self.a, peer, "S15")
        self.assertEqual((price.target, price.peer, price.channels), (220, 200, ("平台电商",)))
        peer.markets["S15"].admitted_channels = ("专业电商",)
        self.assertIsNone(compare_price(self.a, peer, "S15"))

    def test_input_and_rule_errors(self):
        self.assertIsNone(number("—"))
        for value in ("-1", "NaN"):
            with self.assertRaises(ValueError):
                number(value)
        self.config["price_tolerance"] = 0
        with self.assertRaises(ValueError):
            Rules.parse(self.config)
        with self.assertRaises(ValueError):
            read_trades({"型号编码": "x", "专业电商销量台": "1", "专业电商销额元": ""})

    def test_explicit_claims_and_reviewed_leaves(self):
        source = {
            "原表行ID": "2",
            "核心定位标题": "13米远距送风",
            "目标人群标题": "居家办公",
        }
        grades = claim_grades(source, {"reach": [1]}, {}, True)
        self.assertEqual(grades["reach"], (1, "model_point_comparison:2:slot1"))
        self.assertNotIn("environments", grades)
        text = "## 任务 · 房间\n- 双厅 · 本款联合推导 · 依据\n## 场景 · 夜晚\n- 卧室 · 原文直接支持 · 依据"
        self.assertEqual(demand_nodes(text)["任务", "房间"], {"双厅"})


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False))


def write_csv(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def fixture(root):
    keys = ["AC00000001", "AC00000002", "AC00000003"]
    names = ["甲", "乙", "甲"]
    files = [[], [], []]
    pages = {}
    sections = []
    allocations = {}
    dims = {
        "用户任务": [{"name": "空间"}],
        "目标客群": [{"name": "大空间", "slug": "wiki/concepts/ac-audience-layout"}],
        "场景": [{"name": "卧室"}],
        "关注点": [{"name": "覆盖"}],
        "卖点": [{"slug": "wiki/concepts/ac-claim-topic-reach"}],
    }
    for i, k in enumerate(keys):
        files[0].append(
            {"型号编码": k, "原表行ID": str(i), "核心定位标题": "15米远距送风"}
        )
        files[1].append(
            {
                "model_code": k,
                "conpacity": "8800",
                "hot_value": "11000",
                "temperature": "冷暖",
            }
        )
        files[2].append(
            {
                "交易月份": "2026-10",
                "型号编码": k,
                "标准型号": "型号" + str(i),
                "参数表品牌原值": names[i],
                "形态": "柜式",
                "专业电商销量台": "10",
                "专业电商销额元": "1000",
                "平台电商销量台": "",
                "平台电商销额元": "",
                "两渠道销量台": "10",
                "两渠道销额元": "1000",
            }
        )
        slug = "analysis/ac-demand-profile-2026-10-" + k.lower()
        file = root / "demand/pages" / (slug + ".md")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(
            "## 任务 · 空间\n- 覆盖大空间 · 原文直接支持 · 文案\n## 场景 · 卧室\n- 睡眠 · 原文直接支持 · 文案\n"
        )
        pages[slug] = digest(file)
        sections.extend(
            [
                f"## [[sources/ac-sku-{k.lower()}]] 型号",
                f"- [[sources/slot]] model_point_comparison:{i}:slot1 · 说明 · 15米远距送风",
            ]
        )
        allocations[k] = {
            "markets": {
                "S15": {
                    "expected_units": 10,
                    "evidence": {"flags": [], "membership_sources": ["ref"]},
                }
            }
        }
    for name, rows in zip(("positioning.csv", "parameters.csv", "trades.csv"), files):
        write_csv(root / name, rows)
    pos = digest(root / "positioning.csv")
    write_json(
        root / "demand/manifest.json",
        {"period": "2026-10", "source_file_id": "sha256:" + pos, "pages": pages},
    )
    slug = "analysis/ac-claim-evidence-2026-10-reach-01"
    file = root / "claims/pages" / (slug + ".md")
    file.parent.mkdir(parents=True)
    file.write_text("\n".join(sections))
    write_json(
        root / "claims/manifest.json",
        {"period": "2026-10", "source_sha256": pos, "pages": {slug: digest(file)}},
    )
    ch = digest(root / "claims/manifest.json")
    write_json(
        root / "audience.json",
        {
            "period": "2026-10",
            "source_file_sha256": pos,
            "claim_graph_manifest_sha256": ch,
            "skus": {s: ["AC-SEG-LAYOUT"] for s in keys},
        },
    )
    meta = {"period": "2026-10", "category_code": "AC", "project_id": "catforge-test"}
    graph = dict(
        meta,
        version="test",
        skus={k: {"row": i, "markets": ["S15"]} for i, k in enumerate(keys)},
        profiles={"S15": {"dimensions": dims, "name": "空间"}},
        source_hashes={
            "定位": pos,
            "参数": digest(root / "parameters.csv"),
            "量价": digest(root / "trades.csv"),
            "卖点图谱": ch,
            "需求图谱": digest(root / "demand/manifest.json"),
        },
    )
    write_json(root / "graph.json", graph)
    reasons = [
        {
            "sku": k,
            "market": "S15",
            "channel": "专业电商",
            "purchases": [
                {
                    "code": "reach",
                    "label": "覆盖",
                    "source": f"model_point_comparison:{i}:slot1",
                    "quote": "15米远距送风",
                    "prominence": "主打",
                    "tasks": ["覆盖大空间"],
                    "topics": ["reach"],
                }
            ],
        }
        for i, k in enumerate(keys)
    ]
    payload = json.dumps(
        reasons, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    catalog = {
        "S15": {"name": "空间", "reasons": {"reach": "覆盖"}, "dimensions": dims}
    }
    catalog_digest = hashlib.sha256(
        json.dumps(
            catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    write_json(
        root / "entries.json",
        dict(
            meta,
            entry_contract="ac-purchases-v1",
            purchase_profiles=catalog,
            skus={
                k: {
                    "markets": ["S15"],
                    "channel_decisions": {"专业电商": {"S15": {"status": "入围"}}},
                }
                for k in keys
            },
            receipt={
                "purchases_sha256": hashlib.sha256(payload).hexdigest(),
                "purchase_profiles_sha256": catalog_digest,
            },
            evidence=reasons,
            source_sha256={
                k: digest(root / file)
                for k, file in [
                    ("positioning", "positioning.csv"),
                    ("parameters", "parameters.csv"),
                    ("trades", "trades.csv"),
                    ("claims", "claims/manifest.json"),
                    ("demand", "demand/manifest.json"),
                    ("audience", "audience.json"),
                ]
            },
        ),
    )
    with gzip.open(root / "allocation.gz", "wt") as stream:
        json.dump(
            {
                "meta": dict(meta, graph_sha256=digest(root / "graph.json")),
                "skus": allocations,
            },
            stream,
        )
    return keys


class BatchTests(unittest.TestCase):
    def test_original_reviewed_audience_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys = fixture(root)
            audience = json.loads((root / "audience.json").read_text())
            del audience["claim_graph_manifest_sha256"]
            write_json(root / "audience.json", audience)
            entry = json.loads((root / "entries.json").read_text())
            entry["source_sha256"]["audience"] = digest(root / "audience.json")
            write_json(root / "entries.json", entry)
            graph = json.loads((root / "graph.json").read_text())
            with gzip.open(root / "allocation.gz", "rt") as stream:
                allocation = json.load(stream)
            for expected in (digest(root / "audience.json"), "unrelated"):
                graph["source_hashes"]["客群图谱"] = expected
                write_json(root / "graph.json", graph)
                allocation["meta"]["graph_sha256"] = digest(root / "graph.json")
                with gzip.open(root / "allocation.gz", "wt") as stream:
                    json.dump(allocation, stream)
                if expected == "unrelated":
                    with self.assertRaisesRegex(ValueError, "binding"):
                        load_snapshot(root)
                else:
                    self.assertEqual(set(load_snapshot(root)[0]), set(keys))

    def test_purchase_receipts_are_bound_to_sources_and_market_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys = fixture(root)
            path = root / "entries.json"
            entry = json.loads(path.read_text())
            path.unlink()
            with self.assertRaisesRegex(ValueError, "缺少购买理由"):
                load_snapshot(root)
            entry["source_sha256"]["trades"] = "wrong"
            write_json(path, entry)
            with self.assertRaisesRegex(ValueError, "输入指纹"):
                load_snapshot(root)
            entry["source_sha256"]["trades"] = digest(root / "trades.csv")
            entry["skus"][keys[0]]["markets"] = []
            write_json(path, entry)
            with self.assertRaisesRegex(ValueError, "逐渠道"):
                load_snapshot(root)
            entry["evidence"][0]["purchases"][0]["quote"] = "stale"
            write_json(path, entry)
            with self.assertRaisesRegex(ValueError, "指纹"):
                load_snapshot(root)

    def test_cli_full_subset_idempotence_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys = fixture(root)
            dest = root / "out"
            cmd = [
                sys.executable,
                "-B",
                str(SCRIPTS / "rank_ac_direct_competitors.py"),
                "--inputs",
                str(root),
                "--out",
                str(dest),
            ]
            for _ in range(2):
                subprocess.run(cmd, check=True, capture_output=True)
            receipt = verify(root, dest, SCRIPTS / "ac_direct/rules.json")
            self.assertEqual(
                (receipt["checked_targets"], receipt["checked_rows"]), (3, 4)
            )
            original = json.loads((dest / "竞品名单.json").read_text())
            self.assertEqual(original[keys[0]]["passed"], [keys[1]])
            subset = root / "subset"
            subprocess.run(
                cmd[:-1] + [str(subset), "--sku", keys[0]],
                check=True,
                capture_output=True,
            )
            self.assertEqual(
                json.loads((subset / "竞品名单.json").read_text()),
                {keys[0]: original[keys[0]]},
            )
            (dest / "竞品名单.json").write_text("{}")
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            with self.assertRaises(ValueError):
                verify(root, dest, SCRIPTS / "ac_direct/rules.json")
            (root / "trades.csv").write_text("stale")
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                load_snapshot(root)
