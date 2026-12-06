"""Create the candidate table and its SKU-level evidence views."""

from collections import defaultdict

from audiences import csv_bytes, require


def cell(x):
    return str(x).replace("|","｜").replace("\n"," ")


def render(groups, names, assignments, paths, coverage, examples):
    summaries, chosen = [], []
    require(set(examples)<=groups.keys(), "代表型号的分类无效")
    for code,g in groups.items():
        members=[r for r in assignments if r["编码"]==code]
        direct=[r for r in paths if r["编码"]==code]
        require(members,"候选场景没有型号 "+code)
        audiences=defaultdict(set)
        for r in direct:
            for k in set((r["直接客群编码"]+" "+r["语境客群编码"]).split()):
                audiences[k].add(r["SKU"])
        index={(r["SKU"],r["本款场景编号"],r["问题编号"],r["关注点编号"],r["卖点编号"]):r for r in direct}
        picks=[]
        for ref in examples.get(code,[]):
            key=tuple(ref)
            require(key in index and not any(r["SKU"]==ref[0] for r in picks), "代表卖点不属于本类或型号重复 "+code)
            picks.append(index[key])
        need=min(2,len({r["SKU"] for r in direct}))
        for r in direct:
            if len(picks)>=need:
                break
            if all(p["SKU"]!=r["SKU"] for p in picks):
                picks.append(r)
        require(len(picks)==need,"代表型号数不符")
        chosen.extend(picks)
        counts=sorted(audiences,key=lambda k:(-len(audiences[k]),k))
        summaries.append(dict(编码=code,通用场景=g["name"],定义=g["definition"],易混反例=g["boundary"],
            场景数=len(members),SKU数=len({r["SKU"] for r in members}),对应客群=" ｜ ".join(names[k]+f"（{len(audiences[k])}款）" for k in counts),
            有客群SKU数=len(set().union(*audiences.values())),有直接卖点SKU数=len({r["SKU"] for r in direct}),
            代表型号及直接卖点=" ｜ ".join(r["品牌"]+" "+r["型号"]+" · "+r["解析卖点"] for r in picks)))
    summaries.sort(key=lambda r:(-r["SKU数"],-r["场景数"],r["编码"]))
    def csvfile(rows, fallback):
        return csv_bytes(rows,list(rows[0]) if rows else fallback)
    fields=("SKU 品牌 型号 本款场景编号 本款场景 编码 通用场景 问题编号 购买问题 关注点编号 关注点 选择标准 卖点编号 解析卖点 厂家卖点引文 支持范围 比较前提编号 直接客群编码 语境客群编码 对应客群 解析客群依据 客群筛选说明 语境补充依据").split()
    files={"通用场景候选.csv":csvfile(summaries,[]),"逐款场景归属.csv":csvfile(assignments,[]),
           "购买问题与卖点证据.csv":csvfile(paths,fields),"全部SKU覆盖.csv":csvfile(coverage,[]),
           "代表型号与支持范围.csv":csvfile(chosen,fields)}
    lines=["# 品类通用场景候选","","按关联 SKU 数排序；场景数按本款解析场景编号计，同一条复合场景可以进入两类。客群括号内按款去重。","","| 场景 | 定义 | 场景数 | SKU 数 | 对应客群 | 代表型号及厂家直接卖点 |","|---|---|---:|---:|---|---|"]
    for r in summaries:
        lines.append("| "+" | ".join(cell(r[k]) for k in ("通用场景","定义","场景数","SKU数","对应客群","代表型号及直接卖点"))+" |")
    for r in summaries:
        code=r["编码"]
        lines.extend(["","## "+r["通用场景"],"",r["定义"]+" "+r["易混反例"],"",
                      "| SKU | 品牌型号 | 本款场景 | 对应客群 | 直接卖点 |","|---|---|---|---|---|"])
        for a in assignments:
            if a["编码"]==code:
                lines.append("| "+" | ".join(cell(v) for v in (a["SKU"],a["品牌"]+" "+a["型号"],a["本款场景"],a["对应客群"] or "本题缺少明确客群",a["直接支撑卖点"] or "直接支撑待核"))+" |")
    files["场景与逐款归属.md"]=("\n".join(lines)+"\n").encode()
    classified={(r["SKU"],r["本款场景编号"]) for r in assignments if r["编码"]}
    return files,dict(groups=len(groups),skus=len(coverage),scenes=sum(r["解析场景数"] for r in coverage),
        with_scenes=sum(bool(r["解析场景数"]) for r in coverage),classified_scenes=len(classified),
        classified_skus=len({sku for sku,_ in classified}),unassigned=sum(not r["编码"] for r in assignments),
        scene_memberships=sum(r["场景数"] for r in summaries),direct_paths=len(paths),
        sku_group_memberships=sum(r["SKU数"] for r in summaries))
