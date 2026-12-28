"""Evidence-bound, channel-specific decision report for the private factory."""
from __future__ import annotations

import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import re
import sys
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from catforge_gtm.sku_brief import UNSAFE_DEMO
from catforge_gtm.sku_competition import Study
from catforge_gtm.sku_desk import binding


VERSION = "sku-decision-v1"
POLICY = Path(__file__).with_suffix(".md")


class Task(TypedDict):
    binding: str
    品类: str
    周期: list[str]
    渠道: str
    型号: dict[str, str]
    成交完整: list[str]
    依据: dict[str, list]
    成交: dict[str, dict]
    固定样本: list[dict]
    补充规格: dict[str, dict]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=360)]
Refs = Annotated[list[Text], Field(min_length=1)]
Pair = tuple[Text, Text, Refs]
Line = tuple[Text, Text, Text, Refs]
Detail = tuple[Text, Text, Text, Text, Refs]
Kind = Literal["卖点说明不足", "使用体验差距", "体验待验证", "关键功能缺失"]


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Text
    rows: list[Detail] = Field(min_length=1)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    binding: Text
    focus: str
    leads: list[Pair] = Field(min_length=6, max_length=6)
    roles: list[Detail] = Field(min_length=1)
    groups: list[Group] = Field(min_length=1)
    extra: list[Text]
    high: Line
    basic: list[Line]
    latent: list[Line]
    improve: list[tuple[Kind, Text, Text, Text, Refs]]
    absence: list[tuple[Text, Text, Text, Text]]
    weights: list[Detail] = Field(min_length=2)
    topic: Pair
    combo: Pair
    watch: list[Line] = Field(min_length=1)

    def items(self):
        for title in ("high", "topic", "combo"):
            yield title, getattr(self, title)
        for title in ("roles", "leads", "basic", "latent", "improve", "weights", "watch"):
            for i, row in enumerate(getattr(self, title), 1):
                yield f"{title}.{i}", row
        for i, group in enumerate(self.groups, 1):
            for j, row in enumerate(group.rows, 1):
                yield f"groups.{i}.{j}", row


FORBIDDEN = re.compile(r"[\n\r<>|]|[PX]\d+\.[HI]\d+|缺报|漏报|补录|候选卖点|图谱|专家报告|原稿|待核实|"
                       r"数据检查|分析过程|用户愿意付|转单率|竞品均无|保证安全|实测证明")


def _check_absence(t, a):
    gaps = {item: refs for kind, item, _, _, refs in a.improve if kind == "关键功能缺失"}
    check(len(gaps) == len(a.absence) and set(gaps) == {r[0] for r in a.absence}, "功能缺失必须有逐项依据")
    for item, ref, own, other in a.absence:
        check(ref in gaps[item] and ref in t["依据"], "功能差距引用无效")
        check(any(k.split(".")[0] in {"1", "2", "4", "5", "6", "8"} for k in gaps[item]),
              "孤立的规格差异不能证明关键功能缺失")
        fact = t["依据"][ref][1]
        check(own in fact and other in fact and own != other and min(len(own), len(other)) >= 4,
              "功能缺失必须有双方的事实原句")
        check(not re.search(r"未提|未列|未写|未标|未知|不详|未说明|未确认|待查|未披露|未给", own),
              "未说明不能推断不具备")
        refs = {s.partition(".")[0] for s in t["依据"][ref][-1]}
        check("P0" in refs and any(s.startswith("P") and s != "P0" for s in refs), "缺少指定竞品原句")


def _numbers(s):
    return {Decimal(n) for n in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", s))}


def verify(t: Task, a: Decision):
    check(t["binding"] == a.binding, "输入、规则或机型已变化")
    products = {k for k in t["型号"] if k.startswith("P") and k != "P0"}
    check(len(a.roles) == len(products) and {r[0] for r in a.roles} == products, "对手覆盖不一致")
    eligible = products.intersection(t["成交完整"])
    check(a.focus in eligible if eligible else not a.focus, "逐周对手不可比")
    _check_absence(t, a)
    numbers = _numbers(json.dumps([t["依据"], t["成交"], t["固定样本"], t["补充规格"]], ensure_ascii=False))
    evidence = t["依据"]
    questions = {k for k in evidence if k.startswith("3.")}
    used = {k for g in a.groups for row in g.rows for k in row[-1] if k.startswith("3.")}
    check(questions == used | set(a.extra) and not used.intersection(a.extra)
          and len(a.extra) == len(set(a.extra)), "选购问题遗漏或重复")
    check(len({r[0] for r in a.leads}) == 6, "章节判断重复")
    labels = [a.high[0], *(r[0] for r in a.basic + a.latent)]
    check(len(labels) == len(set(labels)), "同一卖点重复归类")
    for group in a.groups:
        check(not FORBIDDEN.search(group.title), "选题越界")
    for field, row in a.items():
        refs = row[-1]
        check(len(set(refs)) == len(refs) and set(refs) <= evidence.keys(), f"{field} 引用无效")
        owners = {ref.partition(".")[0] for k in refs for ref in evidence[k][3]}
        text = "".join(row[:-1])
        check(not FORBIDDEN.search(text) and not UNSAFE_DEMO.search(text), f"{field} 含越界表述")
        quantities = re.findall(r"(?<![\d.A-Za-z])(\d+(?:\.\d+)?)(?=元|台|万|%|厘米|毫米|千瓦|升|公斤|小时|块|分贝)",
                                text.replace(",", ""))
        unsupported = {n for n in quantities if Decimal(n) not in numbers}
        check(not unsupported, f"{field} 数值缺少依据 {sorted(unsupported)}")
        if field.startswith("roles."):
            check({"P0", row[0]} <= owners, f"{field} 引错对手")
        if field.startswith(("groups.", "basic.", "improve.")) or field in {"high", "topic", "combo"}:
            check("P0" in owners and owners & products, f"{field} 缺少双边依据")
        if field.startswith("leads."):
            check(len(refs) > 1 and not any(row[0] == evidence[k][1] for k in refs),
                  f"{field} 需独立概括多条对照")
        if field == "topic":
            check(any(k.startswith("4.") for k in refs), "专题须有具体场景对照")
        if field == "combo":
            check(any(k.startswith("6.") for k in refs), "组合须有共同使用依据")


def task(raw: dict) -> Task:
    check(raw.get("view") == "sku_report", "需要单款竞品完整回放")
    x = raw["data"]["sku_report"]
    business = x.get("business") or {}
    desk = business.get("desk")
    check(desk and desk.get("summaries"), "需要已绑定的逐项业务分析及独立小结")
    study = Study.model_validate(x)
    check(desk["binding"] == binding(study, business["identity"], study.business.desk.images),
          "成交、产品或补充资料与专家分析不一致")
    ledger = x["price_volume_analysis"]
    peers = x["products"]
    own, *others = peers
    keys = business["desk_references"]
    ordered = [own, *sorted(others, key=lambda p: p["sku"])]
    names = {f"P{i}": item["name"] for i, item in enumerate(ordered)}
    trades = {t["sku"]: t for t in ledger["trades"]}
    check(all(keys[k] == item["sku"] for k, item in zip(names, ordered, strict=True))
          and {keys[k] for k in names} == set(trades), "成交机型不一致")
    sales = {k: trades[keys[k]] for k in names}
    complete = [k for k, t in sales.items() if not t["missing"] and t["price"] is not None
                and t["current"] is not None]
    for i, item in enumerate((x.get("context") or {}).get("alternatives", []), 1):
        key = f"X{i}"
        check(keys[key] == item["sku"], "补充观察机型不一致")
        names[key] = item["name"]
        sales[key] = {k: v for k, v in item.items() if k not in ("passages", "evidence")}
    evidence = {f"{n}.{i}": row for n, rows in desk["chapters"].items()
                for i, row in enumerate(rows, 1)}
    check(all(row[3] and set(row[3]) <= keys.keys() for row in evidence.values()), "业务依据不完整")
    return Task(binding=digest([VERSION, POLICY.read_text(encoding="utf-8"), raw["version"], raw["scope"],
                                x["graph_version"], x["board_version"], ledger, names, sales, keys, desk]),
                品类=raw["scope"]["category_code"], 周期=ledger["weeks"], 渠道=ledger["channel"],
                型号=names, 成交完整=complete, 依据=evidence, 成交=sales, 固定样本=ledger.get("samples", []),
                补充规格=desk.get("images", {}))


def read(file):
    return json.loads(file.read_bytes())


def prepare(source: Path, target: Path):
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    for file in sorted(source.glob("*.json")):
        data = read(file)
        if data.get("view") == "sku_report":
            (target / file.name).write_text(json.dumps(task(data), ensure_ascii=False), encoding="utf-8")
    check(any(target.glob("*.json")), "没有单款竞品任务")


def generate(source: Path, target: Path, responses: Path, labels: dict[str, str], model: str):
    """Check the entire batch before publishing any HTML or structured chapter."""
    from ops.export_sku_html import STYLE, period, report_filename
    from ops.sku_decision_report import compose, to_html
    import tempfile

    check(not target.exists() and model.strip(), "需要新目录和业务模型标识")
    inputs = {f.name: raw for f in sorted(source.glob("*.json"))
              if (raw := read(f)).get("view") == "sku_report"}
    check(inputs and set(inputs) == {p.name for p in responses.glob("*.json")}, "任务和模型返回不一致")
    receipt = {}
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        root = Path(tmp)
        (root / "html").mkdir()
        (root / "analysis").mkdir()
        for name, raw in inputs.items():
            response = read(responses / name)
            category = labels.get(raw["scope"]["category_code"], "")
            report = compose(raw, response, category)
            html = to_html(report, raw["scope"], STYLE, period)
            out = report_filename(raw, category)
            with (root / "html" / out).open("x", encoding="utf-8") as file:
                file.write(html)
            (root / "analysis" / name).write_text(report.model_dump_json(), encoding="utf-8")
            receipt[name] = dict(file=out, binding=report.binding, source=digest(raw), model=model,
                                 instructions=hashlib.sha256(POLICY.read_bytes()).hexdigest(),
                                 response=digest(response), sha256=hashlib.sha256(html.encode()).hexdigest())
        (root / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        root.rename(target)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "auto":
        from ops.sku_manager import main as automatic_report
        return automatic_report(argv[1:])
    parser = argparse.ArgumentParser(epilog="单款自动生成、审稿与修改请运行 python -m ops.sku_decision auto --help")
    parser.add_argument("command", choices=["prepare", "generate"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--responses", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--model")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        prepare(args.source, args.target)
    else:
        if not args.responses or not args.model:
            parser.error("generate requires --responses and --model")
        generate(args.source, args.target, args.responses, read(args.labels) if args.labels else {}, args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
