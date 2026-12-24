import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from acceptance import candidate_coverage, checkpoints, competitor_shortfalls, ranking_packet, ranking_packets, repair_competitor_ranking, run, same_ids, verify_live
from acceptance_business import assess, recheck_competitor_evidence, rejected_evidence_indices, review_packets
from run import Pipeline, write_state


class AcceptanceTests(unittest.TestCase):
    def test_shopping_decisions_require_the_task_and_both_sides_of_the_trade(self):
        packet = dict(id="A", stage="purchase_decisions", sources={"a": {}, "b": {}},
                      checks={"B": dict(source_groups=[["a"], ["b"]])})
        valid = dict(task="分区洗", required="衣袜分洗", preference="专筒洗鞋",
                     gain="自动投放", tradeoff="放弃专筒洗鞋", kind="方案")
        for decision, status in ((valid, "pass"), (dict(valid, gain=""), "unknown"),
                                 (dict(valid, kind="同品牌"), "unknown"), ({}, "unknown")):
            result = dict(checks={"B": dict(status="pass", reason="均有衣袜分洗证据",
                                          refs=["a", "b"], decision=decision)})
            with tempfile.TemporaryDirectory() as folder:
                got = assess(packet, {}, Path(folder), ask=lambda *_: result)
                self.assertEqual(got["B"]["status"], status)

    def test_choice_review_hides_disputed_amounts_and_retains_originals(self):
        source = dict(model="XX-300", spec="小冷冻柜", size=None, market="大冷冻柜",
                      positioning=dict(title="300L风冷无霜", description="10+12kg洗烘套装", evidence_id="P.300L"),
                      tasks={"t": dict(quote="120升储物")}, priorities=[dict(question="大容量吗")])
        packet = dict(id="A", stage="shopping_choices", checks={"B": dict(source_groups=[["a"], ["b"]])},
                      evidence={"B": dict(route="容量待核的用途比较")}, sources={"a": source, "b": source})
        with tempfile.TemporaryDirectory() as folder, patch("acceptance_business.assess") as review:
            review.return_value = {"B": dict(status="pass", reason="均为300升", refs=["a", "b"])}
            result = review_packets([packet], {}, 1, Path(folder))
            self.assertEqual(result["A"]["B"]["status"], "unknown")
            sent = review.call_args.args[0]["sources"]["a"]
            self.assertNotIn("model", sent)
            self.assertEqual(sent["positioning"]["evidence_id"], "P.300L")
            self.assertNotIn("300", sent["positioning"]["title"])
            self.assertNotIn("kg", sent["positioning"]["description"])
            self.assertNotIn("120升", sent["tasks"]["t"]["quote"])
            self.assertNotIn("大容量", sent["priorities"][0]["question"])
            self.assertEqual(source["positioning"]["title"], "300L风冷无霜")

    def test_shortfall_diagnostics_include_all_routes_and_empty_candidate_sets(self):
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder)
            deficits={"A":1,"B":0}
            brands={"Home":dict(below_minimum=deficits,anchors=2)}
            write_state(work/"rank-brand-1-bind.json",dict(brand="Home",output=folder))
            write_state(work/"运行摘要.json",dict(below_minimum=deficits))
            (work/"本品汇总.csv").write_text("本品SKU,本品型号,基础市场,候选,认定,待核,排除\nA,Alpha,M,2,1,1,0\nB,Beta,M,0,0,0,0\n")
            audit=work/"逐对候选核验.csv"
            data="本品SKU,候选SKU,比较路径,结论,认定或未认定原因\nA,X,整机,认定,洗护\nA,Y,核心,待核,预算\n"
            audit.write_text(data)
            report=competitor_shortfalls(work,brands)["Home"]
            self.assertEqual(report["recognized_by_sku"],deficits)
            self.assertEqual(report["by_sku"]["A"]["routes"],{"整机":1,"核心":1})
            self.assertIn(dict(route="核心",status="待核",reason="预算",count=1),report["by_sku"]["A"]["reasons"])
            self.assertEqual(report["by_sku"]["B"]["reasons"],[])
            audit.write_text(data.replace("A,Y,","A,X,"))
            with self.assertRaisesRegex(ValueError,"对齐"):
                competitor_shortfalls(work,brands)
            write_state(work/"运行摘要.json",dict(below_minimum={}))
            with self.assertRaisesRegex(ValueError,"覆盖回执"):
                competitor_shortfalls(work,brands)

    def test_roster_identity_not_only_counts(self):
        for ids in (["a","a"], ["a","c"], ["a"]):
            with self.assertRaisesRegex(ValueError,"缺少"):
                same_ids(["a","b"],ids,"scope")
        same_ids(["a","b"],["b","a"],"scope")
        same_ids(["a"],{"a":{"model":"A"}},"scope")

    def test_model_must_account_for_each_pair_and_both_sources(self):
        packet=dict(id="rank/A",checks={"B":dict(source_groups=[["A1"],["B1"]])},
                    sources=dict(A1="本产品分筒洗",B1="竞品独立双筒"))
        invalid=dict(checks={"B":dict(status="pass",reason="同一用途",refs=["A1"])})
        valid=dict(checks={"B":dict(status="pass",reason="双方均可独立洗",refs=["A1","B1"])})
        with tempfile.TemporaryDirectory() as folder:
            cache=Path(folder)
            model=Mock(side_effect=[invalid,dict(checks={}),valid])
            self.assertEqual(assess(packet,{},cache,model),valid["checks"])
            self.assertEqual(model.call_count,3)
            self.assertIn("JSON",model.call_args_list[0].args[0])
            self.assertEqual(assess(packet,{},cache,Mock(side_effect=AssertionError)),valid["checks"])
            model=Mock(return_value=invalid)
            self.assertEqual(assess(packet,dict(model="new"),cache,model)["B"]["status"],"unknown")

    def test_stale_output_and_new_config_invalidate_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/"plan.json"
            stage=dict(name="input",argv=["true"],inputs=["input"],outputs=["result"])
            (root/"input").write_text("one"); (root/"result").write_text("frozen")
            write_state(path,dict(workspace=".",run_id="x",stages=[stage]))
            plan=Pipeline(path);plan.run()
            self.assertEqual(checkpoints(plan),[])
            (root/"input").write_text("two")
            self.assertEqual(checkpoints(plan)[0]["status"],"invalid")
            (root/"result").write_text("other")
            self.assertIn("摘要",checkpoints(plan)[0]["reason"])

    def test_competitor_recheck_only_sends_undecided_pairs(self):
        packet = dict(id="rank/A/0", stage="competitors", sources={"A1":"证据甲","B1":"证据乙","C1":"证据丙"},
                      checks={"B":dict(source_groups=[["A1"],["B1"]]),"C":dict(source_groups=[["A1"],["C1"]])},
                      evidence={"B":{},"C":{}})
        passed = {"status":"pass","reason":"共同理由成立","refs":["A1","B1"]}
        unclear = {"status":"unknown","reason":"缺价格","refs":[]}
        wrong_price_rejection = {"status":"fail","reason":"缺价格","refs":["A1","C1"],"unsupported":[]}
        resolved = {"status":"pass","reason":"跳过缺价，理由成立","refs":["A1","C1"]}
        with tempfile.TemporaryDirectory() as folder:
            provider = Mock(return_value={"checks":{"C":resolved}})
            result = recheck_competitor_evidence(packet, {"B":passed,"C":unclear}, {}, Path(folder), provider)
            self.assertEqual(result, {"B":passed,"C":resolved})
            result = recheck_competitor_evidence(packet, {"B":passed,"C":wrong_price_rejection}, {}, Path(folder), provider)
            self.assertEqual(result, {"B":passed,"C":resolved})
            request = provider.call_args.args[0]
            self.assertIn("只跳过价格比较", request)
            self.assertNotIn("证据乙", request)

    def test_incomplete_run_writes_report_and_never_calls_reviewer(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/"plan.json"; options=root/"options.json"
            write_state(options,dict(workers=1,model={"model":"mock"}))
            write_state(path,dict(workspace=".",run_id="x",stages=[dict(name="first",argv=["true"],outputs=["output"])]))
            with patch("acceptance.check_scope",return_value={}), patch("acceptance.review_packets") as reviewer:
                report=run(path,options)
                self.assertEqual(report["status"],"incomplete")
                self.assertEqual(report["checkpoints"][0]["stage"],"first")
                reviewer.assert_not_called()
                self.assertEqual(json.loads((root/"acceptance-report.json").read_bytes()),report)

    def test_downstream_failure_emits_diagnostic_and_preserves_exit_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/"plan.json"
            write_state(path,dict(workspace=".",run_id="x",failure_report=["touch","diagnosed"],
                    stages=[dict(name="first",argv=["false"],outputs=["unwritten"])]))
            with self.assertRaisesRegex(RuntimeError,"first"):
                Pipeline(path).run()
            self.assertTrue((root/"diagnosed").is_file())

    def test_readback_must_use_verify_and_pinned_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder)
            write_state(work/"graph-target.json",dict(expected_brain_id="frozen"))
            proof=dict(brain_id="frozen",status="verified",manifest_sha256="sha",package="pack",
                       pages_missing_before=0,links_missing_before=0)
            for key in ("facts","industry","parsed","claims","audiences","scenes","tasks","criteria","battle","competitor-brand-1"):
                write_state(work/(key+"-verify.json"),proof)
            (work/"competitor-brand-1-bind.json").touch()
            verify=Mock(return_value=proof); report={}
            with patch("acceptance.load_config",return_value=({"publish":{"target_config_env":"CATFORGE_QA_TEST"}},None)),patch.dict("os.environ"):
                verify_live(work,report,verify)
                self.assertEqual(verify.call_count,10)
                self.assertTrue(all(c.args[1]=="verify" for c in verify.call_args_list))
                verify.return_value=dict(proof,brain_id="other")
                with self.assertRaisesRegex(ValueError,"实际目标"):
                    verify_live(work,{},verify)

    def test_every_in_range_pair_has_an_explicit_outcome(self):
        products={k:SimpleNamespace(sku=k,row={"SKU":k}) for k in ("A","B","C","D")}
        native=("",None,{}, {},products,None,None,None,None,None,{})
        data=[{"本品SKU":"A","候选SKU":k,"结论":reason,"认定或未认定原因":"原句依据"}
              for k,reason in (("B","认定"),("C","待核"))]
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder); binding=work/"competitor-brand-1-bind.json"
            write_state(binding,dict(review=str(work)))
            with patch("tools.sku_competition.competition.load",return_value=native), \
                    patch("tools.sku_competition.matching.size_scope",return_value="同基础市场"), \
                    patch("tools.sku_competition.matching.comparison_scope",side_effect=lambda a,b,*_:("同市场" if b.sku!="D" else "","")), \
                    patch("acceptance.table",return_value=data):
                args=(work,binding,{"candidates":["B","C","D"]},[{"本品SKU":"A"}],[data[0]])
                self.assertEqual(candidate_coverage(*args)["range_excluded"],1)
                data.pop()
                with self.assertRaisesRegex(ValueError,"缺少.*C"):
                    candidate_coverage(*args)

    def test_top_ten_boundary_tie_and_external_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder); seal=dict(directions={"out":11,"in":11})
            peers=[dict(本品SKU="A",候选SKU=str(i),候选厂家引文="可分筒",本品厂家引文="独立洗",
                        本品直接依据="S2",候选直接依据="S3",名次=str(min(i,10))) for i in range(1,12)]
            for file,data in {
                "competition-config":dict(minimum_competitors=3,category_code="any"),
                "market-criteria":dict(channels=[]),"excel-scope":dict(anchors=["A"],candidates=[r["候选SKU"] for r in peers]),
                "inventory":dict(products={"A":{"model":"home"}}),
                "competitors-verify":dict(status="verified",brands={"H":{"receipt":seal}}),
                "competitor-brand-1-bind":dict(top_n=10,brand="H",review=str(work)),
                "competitor-brand-1-verify":seal}.items():
                write_state(work/(file+".json"),data)
            with patch("acceptance.candidate_coverage",return_value={}), \
                    patch("acceptance.table",side_effect=lambda p:[{"本品SKU":"A","认定":"11"}] if p.name=="本品汇总.csv" else peers):
                report={}; packets=ranking_packets(work,report)
                self.assertEqual(report["ranking"]["published_by_sku"],{"A":11})
                self.assertEqual(sum(len(p["checks"]) for p in packets),11)
                peers[-1]["候选SKU"]="pool-outside"
                with self.assertRaisesRegex(ValueError,"池外"):
                    ranking_packets(work,{})

    def test_ranking_packet_carries_reason_evidence_and_frozen_budget(self):
        proof = dict(anchor=dict(source="a", quote="衣物分开洗"), candidate=dict(source="b", quote="内外衣分开洗"))
        row = dict(候选SKU="b", 本品厂家引文="衣物分开洗", 候选厂家引文="内外衣分开洗", 本品直接依据="S1",
                   候选直接依据="S2", 计分理由明细=json.dumps([proof]), 规格通过="是", 同渠道预算="缺候选当周同渠道价")
        packet = ranking_packet("rank/a/0", "washer", "a", [row], ["同渠道"])
        self.assertEqual(packet["stage"], "competitors")
        self.assertEqual(packet["evidence"]["b"]["共同理由及原文"], [proof])
        self.assertEqual(packet["evidence"]["b"]["价格复算"], {"同渠道": "缺候选当周同渠道价"})
        with self.assertRaisesRegex(ValueError, "规格复算"):
            ranking_packet("rank/a/0", "washer", "a", [dict(row, 规格通过="否")], [])

    def test_ranking_packet_preserves_scope_when_one_channel_exceeds_budget(self):
        row = dict(候选SKU="b", 本品厂家引文="分区控温", 候选厂家引文="独立控温", 本品直接依据="S1",
                   候选直接依据="S2", 规格通过="是", 适用渠道="平台",
                   专业本品价="1530", 专业候选价="1812", 专业预算="高于可比预算",
                   平台本品价="1529", 平台候选价="1741", 平台预算="加价在可比范围")
        packet = ranking_packet("rank/a/0", "REFRIGERATOR", "a", [row], ["专业", "平台"])
        pair = packet["evidence"]["b"]
        self.assertEqual(pair["适用渠道"], "平台")
        self.assertEqual(pair["同渠道价格"], {"专业": ["1530", "1812"], "平台": ["1529", "1741"]})
        self.assertEqual(pair["价格复算"], {"专业": "高于可比预算", "平台": "加价在可比范围"})
        self.assertEqual(set(pair["适用渠道预算核对"]), {"平台"})
        self.assertEqual(pair["适用渠道预算核对"]["平台"],
                         dict(价差元=212.0, 变动百分比=13.87, 预算结论="加价在可比范围", 在常规预算内=True))
        self.assertNotIn("短缺复核", pair)

    def test_upgrade_review_receives_signed_channel_difference(self):
        row = dict(候选SKU="b", 本品厂家引文="分区控温", 候选厂家引文="独立控温", 本品直接依据="S1",
                   候选直接依据="S2", 规格通过="是", 适用渠道="平台", 短缺复核="同市场跨价带升级替代",
                   平台本品价="100", 平台候选价="138", 平台预算="高于可比预算")
        packet = ranking_packet("rank/a/0", "TEST", "a", [row], ["平台"])
        detail = packet["evidence"]["b"]
        self.assertEqual(detail["审查目标"], "加价升级")
        self.assertEqual(detail["条件价差"]["平台"], dict(价差元=38, 变动百分比=38,
                                                         价格比候选除以本品=1.38, 反向价格比本品除以候选=0.724638))
        two = dict(row, 适用渠道="专业；平台", 专业本品价="462.45", 专业候选价="649.00",
                   平台本品价="462.15", 平台候选价="688.63", 专业预算="高于可比预算")
        pair = ranking_packet("rank/a/0", "TEST", "a", [two], ["专业", "平台"])["evidence"]["b"]
        self.assertIn("反向价格比", pair["价比核对口径"])
        self.assertTrue(all(x["反向价格比本品除以候选"] > .65 for x in pair["条件价差"].values()))
        low = dict(row, 短缺复核="同市场跨价带低价替代", 平台候选价="56", 平台预算="低于本品可比价位")
        pair = ranking_packet("rank/a/0", "TEST", "a", [low], ["平台"])["evidence"]["b"]
        self.assertEqual(pair["条件价差"]["平台"]["价格比候选除以本品"], .56)
        with self.assertRaises(ValueError):
            ranking_packet("rank/a/0", "TEST", "a", [dict(row, 平台候选价="")], ["平台"])

    def test_pair_rejection_alone_cannot_blacklist_reasons(self):
        fail = dict(status="fail", reason="跨档升级，不能作为同预算比较", unsupported=[1, 2, 3])
        errors = [dict(index=i, issue="object", reason="洗涤与漂洗作用对象不同") for i in (1, 2, 3)]
        for malformed in (None, [], errors[:2], errors[:2] + errors[:1],
                          [dict(e, issue="budget") for e in errors], [dict(e, reason=" ") for e in errors]):
            self.assertEqual(rejected_evidence_indices(dict(fail, proof_errors=malformed), 3), [])
        self.assertEqual(rejected_evidence_indices(dict(fail, proof_errors=errors), 2), [])
        self.assertEqual(rejected_evidence_indices(dict(fail, proof_errors=errors, status="unknown"), 3), [])
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder)
            binding = original / "input.json"
            write_state(binding, dict(output=str(original)))
            write_state(original / "购买理由复核.json", {"rank/a/0": {"b": fail}})
            rows = [dict(本品SKU="a", 候选SKU="b", 计分理由明细=json.dumps([dict(id=i) for i in "xyz"]))]
            with patch("acceptance.review_competitor_ranking", return_value=dict(status="needs_review")), \
                 patch("acceptance.table", return_value=rows), \
                 patch("tools.sku_competition.competition.run") as recalculate:
                final, result = repair_competitor_ranking(original, original, original / "config", binding, 1)
            recalculate.assert_not_called()
            self.assertEqual((final, result["status"]), (original, "needs_review"))

    def test_pool_rechecks_after_pair_hold_once_without_deleting_proofs(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder)
            binding = original / "input.json"
            write_state(binding, dict(output=str(original), pool_recheck=True))
            review = {"rank/a/0": {"b": dict(status="fail", unsupported=[])}}
            rows = [dict(本品SKU="a", 候选SKU=k) for k in "bcd"]

            def review_again(work, output, *args, **kwargs):
                write_state(output / "购买理由复核.json", review)
                write_state(output / "运行摘要.json", dict(coverage_rechecks={}, minimum_competitors=3))
                return dict(status="needs_review")

            with patch("acceptance.review_competitor_ranking", side_effect=review_again), \
                 patch("acceptance.table", return_value=rows), \
                 patch("tools.sku_competition.competition.run") as recalculate:
                final, result = repair_competitor_ranking(original, original, original / "config", binding, 3)
            self.assertEqual((final.parent, result["status"]), (original / "复算", "needs_review"))
            self.assertEqual(recalculate.call_count, 1)
            self.assertEqual(recalculate.call_args.kwargs, dict(rejected_proofs={}, review_holds={"a": ["b"]}))

    def test_repair_replays_only_failed_evidence_links(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder)
            binding = original / "input.json"
            write_state(binding, dict(output=str(original)))
            decision = dict(status="fail", unsupported=[2],
                            proof_errors=[dict(index=2, issue="object", reason="筒壁与衣物作用对象不同")])
            write_state(original / "购买理由复核.json", {"rank/a/0": {"b": decision}})
            rows = [dict(本品SKU="a", 候选SKU="b", 计分理由明细=json.dumps([dict(id="keep"), dict(id="exclude")]))]
            with patch("acceptance.review_competitor_ranking", side_effect=[dict(status="needs_review"), dict(status="passed")]), \
                 patch("acceptance.table", return_value=rows), \
                 patch("tools.sku_competition.competition.run") as recalculate:
                final, result = repair_competitor_ranking(original, original, original / "config", binding, 1)
            self.assertEqual(result["status"], "passed")
            self.assertEqual(final.parent, original / "复算")
            self.assertTrue((final / "输入绑定.json").is_file())
            self.assertEqual(recalculate.call_args.kwargs["rejected_proofs"], {"a": {"b": ["exclude"]}})

    def test_full_report_preserves_unknown_and_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); plan=root/"plan.json"; opts=root/"opts.json"
            write_state(opts,dict(model=dict(model="mock"),workers=1))
            write_state(plan,dict(workspace=".",run_id="r",stages=[dict(name="x",argv=["true"],outputs=["x"])]))
            def profiles(work,report):
                report["dimension_gaps"]=dict(unresolved=[])
                return [dict(id="sku/A")]
            with patch("acceptance.checkpoints",return_value=[]),patch("acceptance.check_scope",return_value={}), \
                    patch("acceptance.sku_packets",profiles),patch("acceptance.ranking_packets",return_value=[]), \
                    patch("acceptance.verify_live"),patch("acceptance.review_packets") as judge:
                for verdict,outcome in (("pass","passed"),("unknown","needs_review"),("fail","failed")):
                    judge.return_value={"sku/A":{"画像":{"status":verdict,"reason":"分区","refs":["E1"]}}}
                    result=run(plan,opts)
                    self.assertEqual(result["status"],outcome)
                    self.assertEqual(json.loads((root/"acceptance-business.json").read_bytes()),judge.return_value)
