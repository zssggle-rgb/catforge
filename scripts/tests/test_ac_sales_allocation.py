import csv
import gzip
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ac_allocation.inputs import Item, digest, load_items, read_json
from ac_allocation.metrics import feature_vote, metrics
from ac_allocation.model import apportion, evaluate
from ac_allocation.positioning import FIELDS, GROUP, classify, shares
from ac_allocation.report import save_results

RULES = read_json(Path(__file__).resolve().parents[1] / "ac_allocation/rules.json")


def item(k, weights, units=100, price=2000, hp="1.5", spec=None):
    groups = {}
    for b in weights:
        groups.setdefault(GROUP.get(b, b), []).append(b)
    grade = dict(h=0, a=0, where="synthetic", why="test", target="")
    return Item(
        k,
        k,
        "挂式",
        hp,
        units,
        round(units * price * 100),
        weights,
        dict.fromkeys(weights, grade),
        spec or {},
        groups,
    )


def raw():
    row = {f + s: "" for f in FIELDS for s in ["标题", "说明"]}
    row.update({"型号编码": "A", "原表行ID": "1"})
    return row


class AllocationTests(unittest.TestCase):
    def test_sparse_locked_and_no_self_or_wrong_model_pool(self):
        focal = item("A", {"S06": 0.4, "S16": 0.4, "S18": 0.2})
        items = [
            focal,
            *[item("sleep" + str(i), {"S06": 1}, 300 + i) for i in range(3)],
            *[item("air" + str(i), {"S16": 1}, 20 + i) for i in range(3)],
            item("sparse", {"S18": 1}, 100000),
            item("large", {"S06": 1}, hp="3"),
            item("expensive", {"S06": 1}, price=2401),
        ]
        r = evaluate(focal, {i.key: i for i in items}, RULES)
        self.assertEqual(r["context"]["S06/S07"]["peers"], 3)
        self.assertEqual(r["markets"]["S18"]["share"], 0.2)
        self.assertGreater(r["markets"]["S06"]["share"], 0.4)
        self.assertTrue(
            all(abs(sum(v.values()) - 1) < 1e-9 for v in r["scenario_shares"].values())
        )
        self.assertEqual(sum(a["units"] for a in r["markets"].values()), 100)
        self.assertIn("去头部_sparse", r["scenario_shares"])

    def test_same_purpose_deduplicated_and_target_volume_does_not_enter_weight(self):
        target = item("A", {"S03": 0.15, "S04": 0.35, "S06": 0.5})
        rivals = [
            item(str(i), {"S03": 0.25, "S04": 0.25, "S06": 0.5}) for i in range(4)
        ]
        pool = {i.key: i for i in [target, *rivals]}
        r = evaluate(target, pool, RULES)
        self.assertEqual(r["context"]["S03/S04/S05"]["reference_units"], 200)
        self.assertEqual(r["context"]["S03/S04/S05"]["peers"], 4)
        target.units *= 10
        target.cents *= 10
        self.assertEqual(
            r["scenario_shares"], evaluate(target, pool, RULES)["scenario_shares"]
        )

    def test_price_direction_and_window_boundary(self):
        t = item("A", {"S01": 0.5, "S06": 0.5})
        cheap = item("B", {"S01": 1}, price=1800)
        pricey = item("C", {"S06": 1}, price=2400)
        r = evaluate(t, {x.key: x for x in (t, cheap, pricey)}, RULES)
        self.assertEqual(r["context"]["S01"]["rivals"][0]["pressure"], 1.25)
        self.assertEqual(r["context"]["S06/S07"]["rivals"][0]["pressure"], 0.75)
        self.assertEqual(r["markets"]["S01"]["share"], 0.5)

    def test_samples_remainders_and_revenue(self):
        w = {"S01": 0.36, "S06": 0.64}
        self.assertEqual(sum(apportion(1, w, "X").values()), 1)
        for total in (101, 873265338, 0):
            self.assertEqual(sum(apportion(total, w, "X").values()), total)
        for w in ({}, {"A": 0}, {"A": -0.3, "B": 1.3}):
            with self.assertRaises(ValueError):
                apportion(1, w, "X")

    def test_whole_product_claims_not_brand_awards_or_options(self):
        row = raw()
        row["商详TOP1说明"] = "品牌是新风空调行业标准制定者"
        row["核心定位说明"] = "新品选配新风"
        edges = [{"basis": "原图谱及宣传", "source": "source"}]
        self.assertEqual(classify("S16", row, edges, False, ["S16"])["h"], 0)
        row["核心定位标题"] = "创新风道打造舒适新风感"
        self.assertEqual(classify("S16", row, edges, False, ["S16"])["h"], 0)
        row["商详TOP5说明"] = "冷等离子杀菌净化室内空气，内机自洁"
        self.assertEqual(classify("S17", row, edges, False, ["S17"])["h"], 1)
        row["商详TOP5说明"] = "高温自洁内机蒸发器"
        self.assertEqual(classify("S17", row, edges, False, ["S17"])["h"], 0)
        row["核心定位标题"] = "关窗新风空调"
        self.assertEqual(classify("S16", row, edges, False, ["S16"])["h"], 4)
        self.assertEqual(classify("S16", row, edges, True, ["S16"])["h"], 0)
        self.assertEqual(
            classify(
                "S16", row, [{"basis": "空间推定", "source": "params"}], False, ["S16"]
            )["h"],
            0,
        )
        profiles = {b: {"price": {}} for b in ["S03", "S04", "S06"]}
        w = shares(profiles, {b: {"h": 1, "a": 0} for b in profiles}, 2000, profiles)
        self.assertEqual(w, {"S03": 0.25, "S04": 0.25, "S06": 0.5})

    def test_metric_unknown_different_conditions_and_conflict(self):
        params = dict(
            model_code="A",
            energy_level="-",
            temperature="冷暖",
            conpacity="3500",
            hot_value="0",
        )
        row = raw()
        row["核心定位标题"] = "APF6.2，整机十年包修"
        row["商详TOP3说明"] = "最大新风量60m³/h；最低16分贝"
        info = metrics(params, row, False)
        self.assertEqual(info["APF"][0], 6.2)
        self.assertNotIn("额定制热量W", info)
        a = item("A", {"S16": 1}, spec=info)
        b = item("B", {"S16": 1}, spec=info)
        self.assertEqual(feature_vote("S16", a, b), (None, []))
        row["商详TOP3说明"] = "APF5.1"
        self.assertNotIn("APF", metrics(params, row, False))
        row["核心定位标题"] = "按GB/T 1234-2020，睡眠档新风量30m³/h"
        a.metrics = metrics(params, row, False)
        row["核心定位标题"] = "按GB/T 1234-2020，睡眠档新风量40m³/h"
        b.metrics = metrics(params, row, False)
        self.assertEqual(feature_vote("S16", a, b)[0], 1)
        self.assertNotIn("APF", metrics(params, row, True))

    def test_full_input_and_atomic_private_export(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)

            def write(name, obj):
                f = folder / name
                f.write_text(json.dumps(obj, ensure_ascii=False))
                return f

            data = {
                "positioning": raw(),
                "parameters": dict(
                    model_code="A",
                    energy_level="新一级",
                    temperature="冷暖",
                    conpacity="3500",
                    hot_value="0",
                    fresh_ac="否",
                    purification_function="否",
                ),
                "trades": {
                    "型号编码": "A",
                    "交易月份": "2026-10",
                    "专业电商销量台": "1",
                    "专业电商销额元": "2000.07",
                    "平台电商销量台": "",
                    "平台电商销额元": "",
                    "两渠道销量台": "1",
                    "两渠道销额元": "2000.07",
                },
            }
            files = {}
            for k, row in data.items():
                f = folder / (k + ".csv")
                with f.open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=row)
                    writer.writeheader()
                    writer.writerow(row)
                files[k] = f
            files["supplements"] = write("supplements.json", {"records": {}})
            cfg = write(
                "cfg.json",
                dict(period="2026-10", **{k: f.name for k, f in files.items()}),
            )
            hashes = {k: digest(f) for k, f in files.items()}
            graph = dict(
                project_id="catforge-test",
                category_code="AC",
                period="2026-10",
                skus={
                    "A": {
                        "model": "test",
                        "form": "挂式",
                        "hp": "1.5",
                        "row": "1",
                        "markets": ["S03"],
                    }
                },
                profiles={"S03": {"count": 1, "price": {}, "name": "测试"}},
                source_hashes=dict(
                    zip(["定位", "参数", "量价"], [hashes[k] for k in data])
                ),
                evidence=[
                    dict(sku="A", market="S03", basis="适配推定", source="params")
                ],
            )
            gp = write("graph.json", graph)
            manifest = dict(
                input_sha256=digest(gp),
                period="2026-10",
                project_id="catforge-test",
                members={"analysis/ac-battlefield-2026-10-s03": ["A"]},
            )
            mp = write("manifest.json", manifest)
            mr = write("receipt.json", dict(period="2026-10", source_sha256=hashes))
            _, items = load_items(gp, mp, cfg, mr)
            rec = {k: evaluate(i, items, RULES) for k, i in items.items()}
            dest = folder / "results"
            meta = dict(
                scope="full",
                period="2026-10",
                version="1",
                review_status="model_estimate",
                graph_sha256="graph",
                rules_sha256="rules",
            )
            self.assertEqual(
                save_results(dest, meta, rec, graph["profiles"])["cents"], 200007
            )
            save_results(dest, meta, rec, graph["profiles"])
            with gzip.open(dest / "完整测算.json.gz") as f:
                self.assertEqual(json.load(f)["summary"]["memberships"], 1)
            (dest / "逐款分配.tsv").write_text("different")
            with self.assertRaises(ValueError):
                save_results(dest, meta, rec, graph["profiles"])
            files["trades"].write_text("broken")
            with self.assertRaises(ValueError):
                load_items(gp, mp, cfg, mr)


if __name__ == "__main__":
    unittest.main()
