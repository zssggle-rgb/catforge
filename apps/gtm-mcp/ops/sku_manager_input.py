"""Build an SKU case from the factory study. Published prose is never a model input."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import re

from pydantic import BaseModel, Field

from catforge_gtm.sku_brief import product_context
from catforge_gtm.sku_competition import Study
from catforge_gtm.sku_desk import ImageEvidence, binding
from ops.sku_decision import check, digest, read
from ops.sku_decision_market import outside_peak, shares


class Case(BaseModel):
    code: str
    label: str
    subject: dict
    scope: dict
    analysis: str
    version: str
    ledger: dict
    names: dict[str, str]
    sales: dict[str, dict]
    complete: list[str]
    sources: dict[str, str]
    facts: dict[str, str]
    signals: dict[str, str]
    source_hash: str
    graph_version: str
    board_version: str | None
    product_ids: dict[str, str]
    passages: dict[str, str] = Field(default_factory=dict)
    passage_ids: dict[str, str] = Field(default_factory=dict)

    @property
    def peers(self):
        return [k for k in self.names if k.startswith("P") and k != "P0"]

    @property
    def external(self):
        return [k for k in self.names if k.startswith("X")]

    @property
    def comparable(self):
        if "P0" not in self.complete:
            return []
        return [k for k in self.peers if k in self.complete]

    def market(self):
        return dict(型号=self.names, 成交=self.sales, 周期=self.ledger["weeks"], 成交完整=self.complete,
                    固定样本=self.ledger.get("samples", []), 依据={})

    def materials(self):
        return dict(品类=self.label or self.code, 型号=self.names, 本款="P0", 原句及规格=self.facts,
                    专家提示仅供选题=self.signals, 渠道=self.ledger["channel"], 周次=self.ledger["weeks"],
                    可比主对手=self.comparable, 成交依据=commercial(self))


def commercial(case):
    out = {}
    weeks = case.ledger["weeks"]
    for key, trade in case.sales.items():
        units = trade.get("weekly_units", trade.get("weekly", []))
        amounts = trade.get("weekly_prices", [])
        seq = {w: [p, q] for w, p, q in zip(weeks[-len(units):], amounts, units)
               if p is not None and q is not None}
        entry = {"各周均价和销量": seq}
        for name in ("previous_price", "previous", "price", "current"):
            if trade.get(name) is not None:
                entry[name] = trade[name]
        if key in case.comparable:
            entry["本款比对手贵负数为便宜"] = trade.get("gap")
            entry["集中周影响"] = outside_peak(case.market(), key, case.ledger.get("peak_week"))
            own = case.sales["P0"]
            entry["对手销量领先的周"] = [w for w, x, y in zip(weeks[-4:], own["weekly_units"][-4:],
                                                   trade["weekly_units"][-4:]) if Decimal(y) > Decimal(x)]
            entry["对手整体多售"] = str(Decimal(trade["current"]) - Decimal(own["current"]))
        if seq or any(k in entry for k in ("previous", "current")):
            out[key + ".T"] = entry
    if "P0" in case.complete:
        counts = shares(case.market())
        if counts:
            out["M"] = counts
    return out


def _specimens(study, supplement):
    if not supplement:
        return {}
    images = {k: ImageEvidence.model_validate(v) for k, v in supplement["images"].items()}
    check(study.business and supplement["binding"] == binding(study, study.business.identity, images),
          "规格附件与原始产品和周次不匹配")
    return images


def original_passages(case, study, archive):
    """Resolve only raw manufacturer text in the same comparison group, never desk prose."""
    if not archive:
        return
    check(study.business and archive["identity"] == study.business.identity and archive["category_code"] == case.code,
          "厂家原句与比较组不匹配")
    if archive.get("context") is not None:
        check(digest(archive["context"]) == digest(product_context(study)), "厂家原句的产品范围不同")
    for key, row in archive["claims"].items():
        check(re.fullmatch(r"P\d+\.H\d+", key) and key.partition(".")[0] in case.names, "原句归属错误")
        check(len(row) == 4 and isinstance(row[3], list) and all(isinstance(p, str) for p in row[3]),
              "原句格式不对")
        if not row[3]:
            continue
        text = " / ".join(dict.fromkeys(row[3]))
        if not text or any(text == v for k, v in case.facts.items() if k.partition("-")[0] == key):
            continue
        token = key + "-full"
        case.passages[token] = text
        case.passage_ids[token] = digest([archive["identity"], key, row[3]])


def build(raw, label="", supplement=None, archive=None):
    check(raw.get("view") == "sku_report" and raw.get("detail") == "full", "必须使用完整单款报告")
    s = Study.model_validate(raw["data"]["sku_report"])
    scope = raw["scope"]
    subjects = [t for t in raw["subjects"] if t["role"] == "own"]
    check(len(subjects) == 1, "必须限定一个我品")
    subject = subjects[0]
    own, *peers = s.products
    name = f"{subject.get('brand') or ''} {subject['model']}".strip()
    check(subject["sku"] == own.sku and name == own.name, "本款与图谱不一致")
    code = scope["category_code"]
    ledger = s.price_volume_analysis.model_dump(mode="json")
    check(ledger["channel"] in scope["channels"] and len(ledger["weeks"]) == 8
          and [ledger["weeks"][i] for i in (0, 3, 4, 7)] == scope["previous"] + scope["current"],
          "成交范围不一致")
    products = [own, *sorted(peers, key=lambda p: p.sku)]
    ids = {p.sku: f"P{i}" for i, p in enumerate(products)}
    names = {ids[p.sku]: p.name for p in products}
    sources, facts, signals = {}, {}, {}
    for ref, proof in s.evidence_index.items():
        if proof.sku not in ids or not proof.passages:
            continue
        k = ids[proof.sku] + "." + proof.reason
        if k in sources and sources[k] != ref:
            k += "-" + ref[:6]
            check(k not in sources, "依据编号冲突")
        sources[k] = ref
        facts[k] = " / ".join(dict.fromkeys(proof.passages))
    for k, details in product_context(s).items():
        for i, item in enumerate(details["参数"], 1):
            token = f"{k}.A{i}"
            facts[token] = " ".join(map(str, item))
            sources[token] = digest([s.graph_version, names[k], item])
    for p in products:
        signals[ids[p.sku]] = "、".join(p.lead)
    for r in s.competitor_roles:
        signals[ids[r.sku] + "产品关系"] = "，".join(v for v in (r.primary, r.relation, *r.reasons) if v)
    for i, d in enumerate(s.business.decisions if s.business else []):
        if d.evidence and all(r in s.evidence_index for r in d.evidence):
            signals[f"建议{i+1}"] = d.kind + " " + d.judgment
    sales = {ids[t["sku"]]: t for t in ledger["trades"]}
    check(set(sales) == set(names), "参照组与交易记录不对应")
    complete = []
    for k, t in sales.items():
        check(len(t["weekly_units"]) == len(t["weekly_prices"]) == 8, "周次不齐")
        if (not t["missing"] and t["price"] is not None and t["current"] is not None
                and Decimal(t["current"]) > 0 and all(u is not None for u in t["weekly_units"])):
            complete.append(k)
    for i, a in enumerate(s.context.alternatives if s.context else [], 1):
        k = f"X{i}"
        names[k] = a.name
        ids[a.sku] = k
        sales[k] = {field: value for field, value in a.model_dump(mode="json").items()
                    if field not in ("evidence", "passages")}
        for j, (src, text) in enumerate(a.passages, 1):
            facts[f"{k}.H{j}"] = text
            sources[f"{k}.H{j}"] = src
    for k, v in _specimens(s, supplement).items():
        check(ids[v.sku] == k.partition(".")[0] and names[ids[v.sku]] == v.name, "原图机型不符")
        facts[k] = f"{v.observation}（{v.limit}）"
        sources[k] = v.sha256
    case = Case(code=code, label=label, subject=subject, scope=scope, version=raw["version"],
                graph_version=s.graph_version, board_version=s.board_version,
                product_ids={v: k for k, v in ids.items()},
                analysis=raw["analysis_id"], ledger=ledger, names=names, sales=sales, complete=complete,
                facts=facts, sources=sources, signals=signals,
                source_hash=digest([code, s.graph_version, s.board_version, scope, ledger, names, facts, sources]))
    for key, record in commercial(case).items():
        sources[key] = digest([scope, key, record])
    case.sources = sources
    original_passages(case, s, archive)
    return case


def catalogue(folder: Path):
    index = {}
    for file in sorted(folder.glob("*.json")):
        raw = read(file)
        if not isinstance(raw, dict) or raw.get("view") != "sku_report" or raw.get("detail") != "full":
            continue
        selected = [t for t in raw["subjects"] if t["role"] == "own"]
        check(len(selected) == 1, "必须限定一个我品")
        own = selected[0]
        for key in {own["model"], own["sku"]}:
            index.setdefault(key.casefold(), []).append(file)
    return index


def resolve(index, sku, category=None, channel=None):
    options = index.get(sku.strip().casefold(), ())
    candidates = []
    for file in options:
        raw = read(file)
        if category and category != raw["scope"]["category_code"]:
            continue
        if channel and channel not in raw["scope"]["channels"]:
            continue
        candidates.append(file)
    check(len(candidates) == 1, "未命中唯一完整回放，请限定品类、版本和渠道")
    return candidates[0]
