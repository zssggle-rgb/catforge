"""Synthetic refrigerator fixture. Never used as a fallback for missing release data."""

import json

from .catalog import Catalog, Fact, Grant, Material, Product, Scope, Weekly, canonical_hash
from .ranking import Board, Rankings
from .release import Snapshot
from .semantic import Index


def sample() -> Snapshot:
    products = {}
    for sku, model, quote in (
        ("X", "样例-冰箱-X", "预留两侧各 5 mm，可齐平嵌入"),
        ("A", "样例-冰箱-A", "左右各留 5 mm，柜门齐平"),
        ("B", "样例-冰箱-B", "建议两侧各预留 10 mm"),
    ):
        fact = Fact(kind="selling_point", evidence_id="claim-" + sku, source="sample",
                    raw_row_id=sku, label="嵌入", value=quote)
        products[sku] = Product(sku=sku, model=model, brand="样例竞品" if sku == "X" else "样例我品",
                                node="sku-" + sku, facts=(fact,))
    # Unrelated peers preserve the publisher's original ranks in the synthetic full list.
    others = [f"peer-{i}" for i in range(11)]
    for sku in others:
        products[sku] = Product(sku=sku, model=sku, brand="其他", node=sku)

    def side(sku):
        fact = products[sku].facts[0]
        return dict(question="Q1", name="齐平嵌入", priority=1 if sku == "B" else 2,
                    standard="安装侧隙", source=fact.source, point=fact.evidence_id, claim=fact.label, quote=fact.value)

    def row(anchor, peer, rank):
        data = dict(本品SKU=anchor, 本品型号=products[anchor].model, 候选SKU=peer,
                    候选型号=products[peer].model, 候选品牌=products[peer].brand, 名次=str(rank), 结论="认定")
        if peer not in others:
            left, right = side(anchor), side(peer)
            condition = "按双方说明核对柜体净宽与侧隙"
            reason = dict(id="install", reason="嵌入", condition=condition, anchor=left, candidate=right)
            data.update(本品直接依据=left["quote"], 候选直接依据=right["quote"], 取舍条件=condition,
                        认定或未认定原因="两款均提供嵌入方案", 价格比较="跳过，缺同周同渠道成交价",
                        未回应本品核心问题="冷冻室可用容积" if anchor == "B" else "",
                        计分理由明细=json.dumps([reason], ensure_ascii=False))
        return data

    materials, retail = {}, {}
    for sku, quantities in [("A", (10, 14)), ("B", (8, 11)), ("X", (13, 12))]:
        materials[sku] = (Material(**products[sku].facts[0].model_dump(), display_rank=1),)
        retail[sku] = tuple(Weekly(sku=sku, week=f"26W0{i}", channel="样例电商", quantity=q,
                                   amount=q * 3000, source="sample", evidence_id=f"demo-{sku}-{i}")
                            for i, q in enumerate(quantities, 1))
    rankings = Rankings(Catalog(Grant(own={"A", "B"}, competitors={"X"}, evidence=True),
                                products, materials=materials, retail=retail))
    for anchor, peers in {"A": ["X"], "B": [others[0], "X"], "X": ["A", *others, "B"]}.items():
        rows = [row(anchor, peer, i) for i, peer in enumerate(peers, 1)]
        board = Board(graph="fixture-" + anchor, batch="sample-" + anchor, version="1",
                      manifest_sha256=canonical_hash(rows), pairs_sha256=canonical_hash(rows), top_n=10)
        rankings.add(anchor, board, rows)
    scope = Scope(instance="sample", source_id="sample", project_id="sample", category_code="REFRIGERATOR",
                  snapshot="sample-v1", fact_manifest_hash=canonical_hash([p.model_dump() for p in products.values()]),
                  period="sample-W1", algorithm="sample")
    version = canonical_hash([scope.model_dump(), [b.model_dump() for b in rankings.boards.values()]])
    return Snapshot(scope, version, rankings.catalog, rankings, Index(), sample=True)
