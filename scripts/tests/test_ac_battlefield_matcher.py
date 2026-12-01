"""Exercise the same matcher entry point used for the real batch with synthetic source files."""

import csv
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match_ac_battlefields as cli
from ac_battlefields import focused, membership, positioning, snapshot
from ac_battlefields.fit import GraphFacts, assess, compile_profiles, graph_candidates
from ac_battlefields.purchases import reasons_for


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def csv_file(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def page(root, manifest, slug, body):
    path = root / "pages" / (slug + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    manifest["pages"][slug] = snapshot.digest(path)


def fixture(root, rules):
    keys = ["AC01", "AC02"]
    raw, params, trades = [], [], []
    for i, k in enumerate(keys, 1):
        row = {
            "型号编码": k,
            "原表行ID": str(i),
            "品牌": "示例",
            "型号": k,
            **{s + f: "" for s in positioning.SLOTS for f in ("标题", "说明")},
        }
        row.update({"目标人群标题": "家庭卧室用户", "核心定位标题": "卧室夜间静音睡眠，内机低噪不扰眠"})
        raw.append(row)
        params.append(
            dict(
                model_code=k,
                model_name=k,
                conpacity="2600",
                if_sus="挂式",
                temperature="单冷",
                is_frequency="定频",
            )
        )
        trades.append(
            {
                "型号编码": k,
                "商详原表行ID": str(i),
                "交易月份": "2026-10",
                "平台电商销量台": "1",
                "平台电商销额元": str(980 * i),
                "专业电商销量台": "-",
                "专业电商销额元": "-",
            }
        )
    for name, records in (("positioning", raw), ("parameters", params), ("trades", trades)):
        csv_file(root / (name + ".csv"), records)
    period = rules["period"]
    h = snapshot.digest(root / "positioning.csv")
    audience_codes = {v for p in rules["profiles"] for v in p["audience"]}
    audience_codes.update(v for r in rules["routes"].values() for v in r["audience"])
    audience_codes.update(v for s in rules["contexts"].values() for v in s.get("audience_context", []))
    segments = {"AC-SEG-" + v: {"label": v} for v in audience_codes}
    save(
        root / "audience/manifest.json",
        dict(period=period, source_file_sha256=h, segments=segments,
             skus={"AC01": ["AC-SEG-VALUE", "AC-SEG-SLEEP"], "AC02": []}, pages={}),
    )
    demand = dict(period=period, source_file_id="sha256:" + h, pages={})
    nodes = {
        prefix + v
        for p in rules["profiles"]
        for field, prefix in (("scenes", "scene-"), ("tasks", "task-"), ("concerns", "concern-"))
        for v in p[field]
    }
    nodes.update("task-" + v for r in rules["routes"].values() for v in r["task_nodes"])
    nodes.add("scene-filter-maintenance")
    for node in nodes:
        page(root / "demand", demand, "wiki/concepts/ac-demand-" + node, 'title: "需求概念"\n')
    for k in keys:
        text = "# SKU 需求\n"
        if k == "AC01":
            for node, leaf in (("concern-price", "购机性价比"), ("scene-rest", "夜间休息与睡眠")):
                text += (f"## 需求 · {node}\n[[wiki/concepts/ac-demand-{node}]]\n"
                         f"- {leaf} · 原文直接支持 · 合成证据\n  - 原文 model_point_comparison:1:slot3\n")
        page(root / "demand", demand, "analysis/ac-demand-profile-" + period + "-" + k.lower(), text)
    save(root / "demand/manifest.json", demand)
    claims = dict(
        period=period,
        category_code="AC",
        project_id="catforge-test",
        source_sha256=h,
        counts={"topic_slots": 1},
        pages={},
    )
    for topic in {v for r in rules["routes"].values() for v in r["topics"]}:
        page(root / "claims", claims, "wiki/concepts/ac-claim-topic-" + topic, 'title: "卖点概念"\n')
    topic = rules["routes"]["sleepnoise"]["topics"][0]
    page(
        root / "claims",
        claims,
        "analysis/ac-claim-evidence-sample",
        f'topic_code: "{topic}"\n# 静音 · 证据\n'
        "- [[sources/ac-claim-2026-10-ac01-slot1]] model_point_comparison:1:slot1 · 标题命中「静音」 · 合成证据\n",
    )
    save(root / "claims/manifest.json", claims)
    save(
        root / "supplements.json",
        dict(
            period=period,
            positioning_sha256=h,
            parameters_sha256=snapshot.digest(root / "parameters.csv"),
            records={"AC02": {"model": "AC02", "mixed_claims": True}},
        ),
    )
    inputs = {k: k + ".csv" for k in ("positioning", "parameters", "trades")}
    inputs.update(
        period=period, audience="audience", demand="demand", claims="claims", supplements="supplements.json"
    )
    save(root / "inputs.json", inputs)
    return root / "inputs.json"


class MatcherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = cli.ASSETS / "profiles.json"
        self.conf = snapshot.read_json(self.rules)
        self.inputs = fixture(self.root, self.conf)
        self.out = self.root / "result.json"

    def test_full_run_and_one_sku_use_same_quartiles(self):
        receipt = cli.run(self.inputs, self.out, self.rules)
        full = snapshot.read_json(self.out)
        self.assertEqual(receipt["skus"], 2)
        for row in full["evidence"]:
            self.assertEqual(
                (row["source"], row["reason"]), (row["purchases"][0]["source"], row["purchases"][0]["quote"])
            )
        self.assertIn("S01", full["skus"]["AC01"]["markets"])
        direct = [
            d
            for d in full["skus"]["AC01"]["channel_decisions"]["平台电商"].values()
            if d.get("basis") == "原图谱及宣传"
        ]
        self.assertTrue(direct)
        for d in direct:
            self.assertTrue(d["context"])
            self.assertTrue(all(s.startswith("model_point_comparison:1:slot") for s in d["context_sources"]))
        self.assertNotIn("S01", full["skus"]["AC02"]["markets"])
        self.assertEqual(full["skus"]["AC02"]["status"], "待核")
        for key in ("AC01", "AC02"):
            cli.run(self.inputs, self.out, self.rules, key)
            single = snapshot.read_json(self.out)
            self.assertEqual(single["skus"][key], full["skus"][key])
            self.assertEqual(single["evidence"], [r for r in full["evidence"] if r["sku"] == key])
            self.assertEqual(len(single["skus"][key]["channel_decisions"]["平台电商"]), 19)

    def test_purchase_evidence_preserves_field_and_original_slot(self):
        sku = snapshot.read_snapshot(self.inputs, self.conf["period"]).products[0]
        profiles = {p["code"]: positioning.Profile(**p) for p in self.conf["profiles"]}
        edge = membership.Membership("原图谱及宣传", "ref", "原文")

        def prove(market, rid, text, topics, edges=()):
            slot = replace(sku.slots[0], title=text, body="", topics=frozenset(topics))
            product = replace(sku, slots=[slot], edges=list(edges))
            return reasons_for(
                product, profiles[market], self.conf, edge, [(2, False, True, -1, rid, slot, text)]
            )

        fresh = positioning.Edge("task-air", "关窗时给室内换新风", positioning.DIRECT, frozenset({1}))
        clean = replace(fresh, fine="花粉或颗粒物多时净化室内空气")
        self.assertFalse(prove("S16", "freshair", "过滤室内颗粒物", ["purification"], [clean]))
        self.assertFalse(prove("S16", "freshair", "可选新风，额定新风量60", ["ventilation"]))
        for feature in (
            "创新风道18分贝静音",
            "升级防直吹2.0技术与全新风道",
            "大3匹挂机新风尚",
            "阻隔室外污染空气",
        ):
            self.assertFalse(prove("S16", "freshair", feature, ["ventilation"]))
        for feature in ("集成270m³/h澎湃新风", "双循环新风系统20分钟焕新全屋空气"):
            self.assertTrue(prove("S16", "freshair", feature, ["ventilation"]))
        result = prove("S16", "freshair", "从室外引入新鲜空气", ["ventilation"], [fresh, clean])
        self.assertEqual(result[0]["tasks"], ("关窗时给室内换新风",))
        self.assertFalse(prove("S05", "energy", "一级能效", ["electricity"]))
        draft = replace(fresh, node="task-draft", fine="送风时避开人体，减轻直吹不适")
        result = prove("S05", "draft", "柔风防直吹", ["wind-feel"], [draft])
        self.assertEqual(result[0]["tasks"], (draft.fine,))
        slot = replace(sku.slots[0], topics=frozenset({"wind-feel"}))
        evidence = membership.Membership("宣传定位证据", slot.eid, "靠前标题突出该购买理由；柔风防直吹")
        focused_rows = reasons_for(
            replace(sku, slots=[slot], edges=[draft]), profiles["S08"], self.conf, evidence, []
        )
        self.assertEqual(
            (focused_rows[0]["topics"], focused_rows[0]["tasks"]), (("wind-feel",), (draft.fine,))
        )
        self.assertFalse(prove("S15", "reach", "大风量", ["reach"]))
        result = prove("S15", "reach", "15米远距离送风以平衡客餐厅温度", ["reach"])
        self.assertEqual((result[0]["source"], result[0]["tasks"]), (sku.slots[0].eid, ()))
        result = prove("S05", "care_use", "10年包修", ["warranty"])
        self.assertEqual(result[0]["code"], "service")
        self.assertEqual(result[0]["tasks"], ())

    def test_graph_fit_directions_missing_evidence_and_scene_specificity(self):
        snap = snapshot.read_snapshot(self.inputs, self.conf["period"])
        policy = snapshot.read_json(cli.ASSETS / "profile-fit.json")
        catalog = compile_profiles(self.conf, snap.labels, policy)
        product = snap.products[0]
        base = replace(product, audience=set(), edges=[], slots=[
            replace(slot, topics=frozenset({"wind-feel", "reach"}) if slot.n == 1 else frozenset())
            for slot in product.slots])
        def edge(node, fine, level=positioning.DIRECT):
            return positioning.Edge(node, fine, level, frozenset({3}))
        def proof(code, topic):
            return dict(code=code, source=base.slots[0].eid, quote="示例", prominence="主打", tasks=[], topics=[topic])
        self.assertIn("wind", catalog["S05"]["directions"]["draft"]["关注点"])
        unknown, accepted = assess(GraphFacts.from_sku(base), catalog["S05"], [proof("draft", "wind-feel")])
        self.assertFalse(accepted)
        self.assertEqual((unknown["points"], unknown["possible"], unknown["unknown"]), (20, 60, 40))
        split = replace(base, audience={"ELECTRICITY"}, edges=[edge("concern-wind", "风感")])
        fit, accepted = assess(GraphFacts.from_sku(split), catalog["S05"], [proof("draft", "wind-feel")])
        self.assertFalse(accepted)  # 省电客群不能凑够防直吹方向的分数。
        self.assertEqual(fit["points"], 30)
        for leaf, expected in (("卧室使用", False), ("客餐两区或跨房间使用", True)):
            item = replace(base, edges=[edge("scene-room-space", leaf)])
            fit, rows = assess(GraphFacts.from_sku(item), catalog["S15"], [proof("reach", "reach")])
            self.assertEqual(bool(rows), expected)
            if rows:
                self.assertEqual((fit["points"], fit["possible"]), (40, 60))
                self.assertEqual(rows[0]["graph_hits"]["场景"]["room-space"], [item.slots[2].eid])
        poor = replace(base, edges=[edge("scene-room-space", "客餐两区或跨房间使用", "弱推断")])
        self.assertFalse(assess(GraphFacts.from_sku(poor), catalog["S15"], [proof("reach", "reach")])[1])
        mismatched = {**proof("reach", "reach"), "source": "model_point_comparison:111:slot1"}
        self.assertFalse(assess(GraphFacts.from_sku(base), catalog["S15"], [mismatched])[1])
        missing = dict(snap.labels)
        del missing["concern-wind"]
        with self.assertRaises((ValueError, KeyError)):
            compile_profiles(self.conf, missing, policy)

    def test_graph_recall_requires_same_slot_and_an_unambiguous_source(self):
        snap = snapshot.read_snapshot(self.inputs, self.conf["period"])
        product = snap.products[0]
        profile = next(positioning.Profile(**p) for p in self.conf["profiles"] if p["code"] == "S05")
        slot = replace(product.slots[0], title="气流绕过沙发上的人", body="", topics=frozenset({"wind-feel"}))
        edge = positioning.Edge("task-draft", "送风时避开人体，减轻直吹不适", positioning.DIRECT, frozenset({1}))
        product = replace(product, slots=[slot, *product.slots[1:]], edges=[edge])
        self.assertEqual(graph_candidates(product, profile, self.conf, {"context": "家庭"})[0][4], "draft")
        self.assertFalse(graph_candidates(product, profile, self.conf, {}))
        self.assertFalse(graph_candidates(replace(product, edges=[replace(edge, slots={3})]),
                                          profile, self.conf, {"context": "家庭"}))

    def test_approved_replay_and_drift_detection(self):
        r = cli.run(self.inputs, self.out, self.rules)
        result = snapshot.read_json(self.out)
        lock = self.root / "approved.json"
        review = {k: result[k] for k in ("period", "source_sha256", "profiles_sha256")}
        save(lock, dict(**review, receipt=r))
        cli.run(self.inputs, self.out, self.rules, verify=lock)
        before = self.out.read_bytes()
        self.assertEqual(snapshot.read_json(self.out)["review_status"], "matches_reviewed_batch")
        save(lock, dict(**review, receipt={**r, "channel_evidence_sha256": "changed"}))
        with self.assertRaisesRegex(ValueError, "逐渠道证据"):
            cli.run(self.inputs, self.out, self.rules, verify=lock)
        with self.assertRaises(ValueError):
            cli.run(self.inputs, self.out, self.rules, sku="AC02", verify=lock)
        self.assertEqual(before, self.out.read_bytes())

    def test_period_model_hash_and_source_alignment(self):
        with self.assertRaisesRegex(ValueError, "没有这个 SKU"):
            cli.run(self.inputs, self.out, self.rules, "AC404")
        f = self.root / "supplements.json"
        original = snapshot.read_json(f)
        save(f, {**original, "records": {"AC01": {"model": "wrong"}}})
        with self.assertRaisesRegex(ValueError, "补证型号"):
            cli.run(self.inputs, self.out, self.rules)
        save(f, original)
        p = self.root / "claims/pages/analysis/ac-claim-evidence-sample.md"
        p.write_text(p.read_text() + "tampered")
        with self.assertRaisesRegex(ValueError, "指纹"):
            cli.run(self.inputs, self.out, self.rules)
        with self.assertRaisesRegex(ValueError, "月份"):
            snapshot.read_snapshot(self.inputs, "2026-11")

    def test_price_bounds_inference_and_mixed_sources(self):
        snap = snapshot.read_snapshot(self.inputs, self.conf["period"])
        s = snap.products[0]
        p = {row["code"]: positioning.Profile(**row) for row in self.conf["profiles"]}
        self.assertTrue(positioning.physical(s, p["S07"], Decimal("2199.999"))[0])
        self.assertFalse(positioning.physical(s, p["S07"], Decimal("2200"))[0])
        self.assertEqual(positioning.physical(replace(s, hp="未知"), p["S07"], Decimal("2200"))[0], "待核")
        self.assertEqual(membership.room_area(s, {})[:2], ("约12–17㎡", "按冷量估算"))
        self.assertEqual(membership.room_area(replace(s, watts=0), {})[1], "缺本款额定冷量")
        self.assertEqual(
            focused.inspect_sku(replace(s, mixed_claims=True), p["S07"], self.conf).level, focused.UNKNOWN
        )
        self.assertFalse(focused.control_proof("本机手动定时，离家固定8℃保温"))
        self.assertTrue(focused.control_proof("手机远程开关机"))
        self.assertFalse(focused.wind_scene("老人易操作，普通扫风"))
        self.assertTrue(focused.wind_scene("宝宝怕风，微孔散风呵护宝宝避免直吹"))

    def test_specialty_positioning_requires_a_buyer_or_leading_use(self):
        snap = snapshot.read_snapshot(self.inputs, self.conf["period"])
        s = snap.products[0]
        profiles = {row["code"]: positioning.Profile(**row) for row in self.conf["profiles"]}
        for code, route, title, user, expected in [
            ("S07", "sleepnoise", "睡眠模式，内机低噪不扰眠", "家庭卧室睡眠用户", True),
            ("S07", "sleepnoise", "室外机低噪", "家庭用户", False),
            ("S08", "draft", "宝宝防直吹，柔风不吹人", "宝宝怕风的家庭", True),
            ("S08", "draft", "普通柔风", "老人重视操作简单", False),
            ("S18", "remote", "手机远程开关机", "重视远程操控的家庭", True),
            ("S18", "remote", "手动定时，离房8℃保温", "家庭用户", False),
        ]:
            slots = list(s.slots)
            slots[0] = replace(slots[0], title=title, topics=frozenset(self.conf["routes"][route]["topics"]))
            slots[2] = replace(slots[2], title=user)
            finding = focused.inspect_sku(replace(s, slots=slots), profiles[code], self.conf)
            with self.subTest(code=code, title=title):
                self.assertEqual(finding.level == focused.POSITION, expected)
