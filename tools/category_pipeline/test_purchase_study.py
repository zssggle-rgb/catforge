"""Small synthetic inputs only. No external model, brand names or pinned answers."""
import json

import pytest

from check_purchase_study import check_results, verify_counters


def test_comparable_fields_and_headings():
    def product(sku, title):
        return dict(purchase=dict(headings={sku: title}), sources=[
            dict(kind="parameter", field="x", label="配置", evidence_id=sku, value="有")])

    products = [product("a", "Ａ  B"), product("b", "a b")]
    pair = dict(fields=[dict(field="x", label="配置", refs=["a", "b"], a="有", b="有")],
                headings=[dict(text="Ａ  B", refs=["a", "b"])],
                view=dict(registration=[["配置", "有", "有"]], sharedManufacturerClaims=["Ａ  B"]))
    verify_counters(pair, products)
    pair["headings"] = []
    with pytest.raises(ValueError, match="共同标题"):
        verify_counters(pair, products)
    products[0]["sources"] *= 2
    with pytest.raises(ValueError, match="参数错配"):
        verify_counters(pair, products)


def test_replay_is_bound_to_side_channel_and_common_evidence(tmp_path):
    def side(s):
        return dict(sku=s, uses={s: dict(paths=[dict(fields=["x"], evidence=[s+"/Q"])])})

    shared = dict(text="共同", refs=["a", "b"])
    channel = dict(channel="门店", side="A")
    pair = dict(key="v", a=side("a"), b=side("b"), headings=[shared], fields=[],
                view=dict(markets=[dict(channel="门店", higher="A")]))
    plans = [dict(pairs={"b": pair})]
    item = dict(kind="premium", left=["a"], right=[], status="单方线索待补",
                counter=dict(equalFields=[], commonTitles=[shared]), applicable=[channel])
    result = dict(subject="a", partner="b", key="v", entry=[], choice=[], premium=[item])
    receipt = tmp_path / "study.jsonl"

    def check():
        receipt.write_text(json.dumps(dict(id="v", attempts=["{}"], result=result)), encoding="utf-8")
        return check_results(plans, [receipt])

    assert check()["pairs"] == 1
    with pytest.raises(ValueError, match="重复"):
        check_results(plans, [receipt, receipt])
    item["applicable"] = []
    with pytest.raises(ValueError, match="渠道"):
        check()
    item["counter"]["commonTitles"] = []
    with pytest.raises(ValueError, match="共同依据"):
        check()
    item["left"] = ["b"]
    with pytest.raises(ValueError, match="越界"):
        check()
