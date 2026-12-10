"""Group already-parsed SKU selling points without a generative model."""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from time import perf_counter

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parsed_graph"))
from parsed import options, read, require
from encoder import Encoder, cached_vectors


def original_selling_points(source):
    """Use each manufacturer selling-point slot once, without profile annotations."""
    slots = [(key, slot) for key, slot in source["source_slots"].items() if slot["kind"] == "selling_point"]
    for key, slot in sorted(slots, key=lambda pair: pair[1]["slot"]):
        title = (slot.get("title") or "").strip()
        description = (slot.get("description") or "").strip()
        require(slot.get("evidence_id"), f"{source['sku']}/{key} 缺少原表定位")
        yield dict(item_id=key, name=title, statement=description, evidence_id=slot["evidence_id"],
                   slot=slot["slot"], role=slot["role"])


def load_items(folder, profile, selected=None, source_kind="parsed"):
    require(source_kind in ("parsed", "original"), "未知的卖点输入口径")
    manifest = read(folder / "运行清单.json")
    require(all(manifest[k] == profile[k] for k in ("project_id", "category_code")), "输入品类或项目不符")
    roster = manifest["sku_order"]
    require(len(roster) == len(set(roster)), "重复的 SKU")
    selected = roster if selected is None else selected
    require(selected and len(selected) == len(set(selected)) and set(selected) <= set(roster), "SKU 名单不符")
    items = []
    for sku in sorted(selected):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", sku), "SKU 无效")
        raw = (folder / sku / "五维分析.json").read_bytes()
        source = json.loads(raw)
        receipt = read(folder / sku / "执行记录.json")
        sha = hashlib.sha256(raw).hexdigest()
        require(sku == receipt["sku"] == source["sku"] and receipt["state"] == "已校验"
                and sha == receipt["original_sha256"] and source["fact_snapshot"] == manifest["snapshot"]
                and all(source[k] == manifest[k] for k in ("category_code", "project_id", "skill_sha256")),
                f"{sku} 的身份、摘要或事实版本不符")
        if source_kind == "original":
            raw_items = list(original_selling_points(source))
            require(raw_items and len({i["slot"] for i in raw_items}) == len(raw_items), f"{sku} 原文槽位缺失或重复")
            items.extend(dict(item, sku=sku, brand=source["brand"], model=source["model"],
                              result_sha256=sha) for item in raw_items)
            continue
        ids = set()
        for item in source["items"]:
            if item["dimension"] == "卖点":
                key, name, statement = item["id"], item["name"], item["statement"]
                require(key and key not in ids and name.strip() and statement.strip(), f"{sku} 卖点缺失或重复")
                ids.add(key)
                items.append(dict(sku=sku, brand=source["brand"], model=source["model"], item_id=key,
                                  name=name, statement=statement, result_sha256=sha))
        require(ids, f"{sku} 缺少解析卖点")
    return manifest, items


def cluster(vectors, skus, threshold, review_margin):
    """Seed groups online, then reconsider assignments using the entire batch."""
    require(len(vectors) == len(skus) > 0 and 0 < threshold <= 1 and 0 <= review_margin <= 2,
            "分组阈值或输入无效")
    centers = np.empty_like(vectors)
    sums = np.empty_like(vectors)
    count = 0
    for vector in vectors:
        similarity = centers[:count] @ vector
        nearest = int(np.argmax(similarity)) if count else 0
        if not count or similarity[nearest] < threshold:
            sums[count] = centers[count] = vector
            count += 1
        else:
            sums[nearest] += vector
            centers[nearest] = sums[nearest] / np.linalg.norm(sums[nearest])

    # Blocked matrix products keep the workspace bounded even for many singleton groups.
    def blocks(anchors):
        for start in range(0, len(vectors), 128):
            yield start, vectors[start:start + 128] @ anchors.T

    members = defaultdict(list)
    for start, scores in blocks(centers[:count]):
        for offset, group in enumerate(scores.argmax(axis=1)):
            members[int(group)].append(start + offset)
    groups = [members[k] for k in sorted(members)]
    anchors, exemplars = [], []
    for group in groups:
        values = vectors[group]
        center = np.sum(values, axis=0)
        center /= np.linalg.norm(center)
        anchors.append(center)
        ordered = np.argsort(-(values @ center), kind="stable")
        exemplar = group[ordered[0]]
        other_sku = next((group[j] for j in ordered if skus[group[j]] != skus[exemplar]), None)
        fallback = group[ordered[1]] if len(group) > 1 else None
        exemplars.append([exemplar, other_sku if other_sku is not None else fallback])
    owners = np.empty(len(vectors), dtype=int)
    for g, group in enumerate(groups):
        owners[group] = g
    decisions = []
    for start, scores in blocks(np.stack(anchors)):
        for offset, row in enumerate(scores):
            i = start + offset
            g = int(owners[i])
            score = float(row[g])
            row[g] = -np.inf
            other = int(np.argmax(row)) if len(row) > 1 else None
            margin = score - float(row[other]) if other is not None else None
            first, second = exemplars[g]
            peer = first if skus[first] != skus[i] else second
            if peer == i:
                peer = first
            reason = []
            if peer is None:
                reason.append("单条组")
            elif skus[peer] == skus[i]:
                reason.append("仅同款成员")
            if score < threshold:
                reason.append("组内相似度低")
            if margin is not None and margin < review_margin:
                reason.append("组间边界接近")
            peer_score = float(vectors[i] @ vectors[peer]) if peer is not None else None
            decisions.append((g, score, other, margin, peer, peer_score, "、".join(reason)))
    return groups, exemplars, decisions


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def run(config, bindings, probe=None):
    started = perf_counter()
    local = read(bindings)
    source_kind = local.get("source_kind", "parsed")
    if "original_snapshot" in local:
        require(source_kind == "original" and "parsed_bindings" not in local, "原文冷启动输入不符")
        profile = read(config)
        manifest = read(bindings.parent / local["original_snapshot"])
        raw = {k:v for k,v in manifest.items() if k != "snapshot"}
        stamp = hashlib.sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        require(stamp == manifest["snapshot"] and all(manifest[k] == profile[k] for k in ("category_code","project_id")),
                "厂家原文快照或品类身份不符")
        items = []
        for sku, source in sorted(manifest["products"].items()):
            require(sku == source["sku"], "原文 SKU 身份不符")
            items.extend(dict(item, sku=sku, brand=source["brand"], model=source["model"], result_sha256=stamp)
                         for item in original_selling_points(source))
    else:
        profile, _, _, opt = options(config, bindings.parent / local["parsed_bindings"])
        manifest, items = load_items(opt["profiles"], profile, opt.get("skus"), source_kind)
    settings = read(config.parent / profile["claim_grouping"])
    enc = settings["encoder"]
    if probe is not None:
        require(probe > 0, "测速条数须为正")
        items = items[:probe]
    empty_items = [item for item in items if not (item["name"] or item["statement"])]
    items = [item for item in items if item["name"] or item["statement"]]
    require(items, "没有可参加分组的卖点正文")
    texts = [i["name"] + "。" + i["statement"] for i in items]
    if source_kind == "original":
        texts = ["。".join(dict.fromkeys(t for t in (i["name"], i["statement"]) if t)) for i in items]
    encoder = Encoder(bindings.parent / local["model_dir"], enc)
    ready = perf_counter()
    vectors, encoded = cached_vectors(texts, encoder, bindings.parent / local["cache"], enc["batch_size"])
    after_encode = perf_counter()
    algorithm = settings["grouping"]
    groups, reps, decisions = cluster(vectors, [i["sku"] for i in items],
                                      algorithm["join_similarity"], algorithm["review_margin"])

    def group_id(g):
        prefix = "R" if source_kind == "original" else "G"
        return f"{prefix}{g + 1:04d}"
    members, summary = [], []
    valid = [(item, (group_id(g), round(score, 5), other, gap, peer, peer_score, flag))
             for item, (g, score, other, gap, peer, peer_score, flag) in zip(items, decisions)]
    for item, (group, score, other, gap, peer, peer_score, flag) in (
            valid + [(item, ("", "", None, None, None, None, "原文正文为空")) for item in empty_items]):
        members.append(dict(粗组=group, SKU=item["sku"], 品牌=item["brand"], 型号=item["model"],
                            条目=item["item_id"], 解析卖点=item["name"], 已有含义=item["statement"],
                            组中心相似度=score, 最近备选组=group_id(other) if other is not None else "",
                            与备选分差=round(gap, 5) if gap is not None else "",
                            对比SKU=items[peer]["sku"] if peer is not None else "",
                            对比条目=items[peer]["item_id"] if peer is not None else "",
                            对比相似度=round(peer_score, 5) if peer_score is not None else "",
                            待复核原因=flag, 原JSON摘要=item["result_sha256"]))
        if source_kind == "original":
            row = members[-1]
            row.update(原文标题=row.pop("解析卖点"), 原文说明=row.pop("已有含义"), 栏目=item["role"],
                       槽位=item["slot"], 原表证据=item["evidence_id"])
    for g, indices in enumerate(groups):
        rep = items[reps[g][0]]
        summary.append(dict(粗组=group_id(g), 代表卖点=rep["name"] or rep["statement"], 代表SKU=rep["sku"], 代表条目=rep["item_id"],
                            卖点数=len(indices), SKU数=len({items[i]["sku"] for i in indices}),
                            品牌数=len({items[i]["brand"] for i in indices}),
                            待复核条数=sum(bool(decisions[i][-1]) for i in indices)))
    summary.sort(key=lambda r: (-r["卖点数"], r["粗组"]))
    roster_items = items + empty_items
    source_hash = hashlib.sha256(json.dumps([(r["sku"], r["item_id"], r["result_sha256"]) for r in roster_items],
                                            separators=(",", ":")).encode()).hexdigest()
    info = dict(schema_version=1, project_id=manifest["project_id"], category_code=manifest["category_code"],
                snapshot=manifest["snapshot"], source_sha256=source_hash, algorithm="online-centroid-refit-v1",
                encoder=enc, encoder_fingerprint=encoder.namespace, grouping=algorithm, sku_count=len({r["sku"] for r in roster_items}),
                item_count=len(roster_items), groups=len(groups), singletons=sum(len(g) == 1 for g in groups),
                review_items=sum(bool(v[-1]) for v in decisions) + len(empty_items), status="candidate", probe=probe)
    if source_kind == "original":
        info.update(source_kind=source_kind, text_fields=["source_slots.title", "source_slots.description"],
                    slot_kind="selling_point", unique_text_count=len(set(texts)))
    if probe is None:
        root = bindings.parent / local["output"]
        root.mkdir(parents=True, exist_ok=True)
        batch = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()
        path = root / batch
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            stage = Path(scratch) / "output"
            stage.mkdir()
            write_csv(stage / "粗组.csv", summary)
            write_csv(stage / "卖点归属.csv", members)
            (stage / "manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n")
            try:
                os.rename(stage, path)
            except OSError:
                if not path.is_dir() or not all((path / f.name).read_bytes() == f.read_bytes() for f in stage.iterdir()):
                    raise
        info = dict(info, output=str(path))
    return dict(info, encoded_texts=encoded, cached_unique_texts=len(set(texts))-encoded,
                prepare_seconds=round(ready-started, 3), encode_seconds=round(after_encode-ready, 3),
                grouping_output_seconds=round(perf_counter()-after_encode, 3), total_seconds=round(perf_counter()-started, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--probe", type=int, help="用前 N 条测速，共用向量缓存")
    args = parser.parse_args()
    print(json.dumps(run(args.config, args.bindings, args.probe), ensure_ascii=False))
