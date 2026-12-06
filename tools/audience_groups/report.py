"""Render the reviewed groups and every SKU's supporting points as a reading copy."""

from collections import defaultdict


def cell(text):
    return str(text).replace("|", "｜").replace("\n", " ")


def markdown(summary, sku_rows, assignments, supports):
    lines = ["# 品类目标客群与本款卖点", "",
             f"此版供业务审阅。覆盖 {len(sku_rows)} 款 SKU，共 {len(summary)} 个通用客群。"
             "同款可归入多类。直接支撑指厂家卖点回应本款购买问题中的具体选择标准。",
             "", "| 通用客群 | 归属款数 | 有直接支撑 | 代表 SKU | 本款卖点 |", "|---|---:|---:|---|---|"]
    for r in summary:
        lines.append("| "+" | ".join(cell(r[k]) for k in ("通用客群","关联SKU数","有直接卖点SKU数","示例SKU","示例卖点"))+" |")
    members = defaultdict(dict)
    for r in assignments:
        members[r["客群编码"]][r["SKU"]] = r
    points = defaultdict(dict)
    for row in supports:
        points[row["客群编码"],row["SKU"]][row["卖点编号"]] = row["本款解析卖点"]
    for g in summary:
        lines.extend(["", "## "+g["通用客群"], "", g["定义"]+" "+g["易混边界"], "",
                      "| SKU | 品牌及型号 | 厂家目标客群原文 | 回应这一客群的本款解析卖点 |","|---|---|---|---|"])
        for sku, r in sorted(members[g["编码"]].items()):
            direct = points[g["编码"],sku]
            detail = "、".join(k+" "+v for k,v in direct.items()) or "有定位，直接支撑待核"
            lines.append("| "+" | ".join(map(cell,(sku,r["品牌"]+" "+r["型号"],r["厂家客群原文"],detail)))+" |")
    return ("\n".join(lines)+"\n").encode()
