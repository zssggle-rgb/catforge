from copy import deepcopy

import pytest

from catforge_gtm.category_projection import checked_board


def fixture():
    keys = list("abcd")
    main, reverse = {}, {k: [] for k in keys}
    for k in keys:
        main[k] = []
        for j in keys:
            if j != k:
                main[k].append(dict(sku=j, rank=len(main[k])+1, roles={}, persistent=False,
                                    selection="补位", use="同用途", evidence=[k, j]))
                reverse[j].append(k)
    graph = dict(tracking=dict(main={}, weeks=["W"]), scope={"category_code": "TV"})
    return dict(scope=graph["scope"], pack="pin", edition="graph", schema="product-board-v1",
                tracking=dict(main=main, tracked_by=reverse, weeks=["W"])), graph


def test_board_limits():
    board, graph = fixture()
    checked_board(board, graph, "pin", "graph", set("abcd"), {"a"})
    for key in ("own", "scope", "grant", "inverse", "evidence", "rank", "role", "edition"):
        wrong = deepcopy(board)
        row = wrong["tracking"]["main"]["a"][0]
        if key == "scope":
            wrong["scope"] = {}
        elif key == "evidence":
            row["evidence"] = []
        elif key == "rank":
            row["rank"] = 4
        elif key == "inverse":
            wrong["tracking"]["tracked_by"] = {}
        elif key == "role":
            row["roles"] = {"volume": 2}
        elif key == "edition":
            wrong["edition"] = "wrong"
        with pytest.raises(ValueError):
            checked_board(wrong, graph, "pin", "graph", set("abc" if key == "grant" else "abcd"),
                          set("ab" if key == "own" else "a"))
