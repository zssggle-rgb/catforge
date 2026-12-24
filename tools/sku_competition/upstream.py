"""Resolve a pinned battlefield review and its upstream evidence packages."""

import csv
import hashlib
import io
import json
from pathlib import Path

from tools.value_battlefields.markets import read_market_facts, require


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def content_hash(obj):
    return sha(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def checked(path, expected):
    data = path.read_bytes()
    require(sha(data) == expected, "审阅版本或文件摘要不符 " + str(path))
    return data


class ReviewChain:
    def __init__(self, root: Path, binding, cfg, market_raw, criteria):
        self.dirs = {key: root / binding[key] for key in ("battlefields", "criteria", "tasks", "scenes", "audiences")}
        self.manifests, self.hashes = {}, {}
        self.read_manifest("battlefields", binding["approved_battlefields_sha256"])
        field = self.manifests["battlefields"]
        self.scope = {k: field[k] for k in ("category_code", "project_id", "snapshot", "source_sha256")}
        require(all(field[k] == cfg[k] for k in ("category_code", "project_id"))
                and field["rules_sha256"] == sha(market_raw) and field["period"] == json.loads(market_raw)["period"],
                "战场品类、期间或市场配置不符")
        self.read_manifest("criteria", field["criteria_sha256"])
        criterion = self.manifests["criteria"]
        require(criterion["catalogue_sha256"] == content_hash(criteria), "关注点目录与审阅版不一致")
        for name in ("tasks", "scenes", "audiences"):
            self.read_manifest(name, criterion["approved_" + name + "_sha256"])
        for name, parents in (("tasks", ("audiences", "scenes")), ("scenes", ("audiences",))):
            for parent in parents:
                require(self.manifests[name]["approved_" + parent + "_sha256"] == self.hashes[parent],
                        name + " 引用的 " + parent + " 版本不一致")
        require(all(all(m[k] == v for k, v in self.scope.items()) for m in self.manifests.values()),
                "上游审阅包的品类、快照或画像版本不一致")

    def read_manifest(self, key, expected):
        self.manifests[key] = json.loads(checked(self.dirs[key] / "核对.json", expected))
        self.hashes[key] = expected

    def table(self, key, name):
        raw = checked(self.dirs[key] / name, self.manifests[key]["files"][name])
        return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))

    def competition_roster(self, facts, market):
        rows = self.table("battlefields", "逐款归属.csv")
        roster = {r["SKU"]: r for r in rows}
        field = self.manifests["battlefields"]
        require(roster and len(roster) == len(rows) == field["sample"], "战场型号缺失或重复")
        attrs, prices, brands, ids, stamp, quantities = read_market_facts(facts, self.scope, roster, market)
        require(stamp == field["facts_sha256"], "战场与竞品所用事实版本不一致")
        require(all(q.is_integer() for q in quantities.values()), "周销量须为整数")
        names = {tuple(spec): m["name"] for m in market["base_markets"] for spec in m["specs"]}
        for sku, row in roster.items():
            spec = tuple(attrs[sku].get(k, "") for k in market["spec_fields"])
            require(all(spec) and spec in names and names[spec] == row["基础市场"] and brands[sku] == row["品牌"],
                    sku + " 的事实规格、基础市场或品牌不符")
            row["原始规格"] = " · ".join(spec)
            row["额定能力原值"] = attrs[sku].get(market["capacity_field"], "")
        return roster, prices, {key: int(qty) for key, qty in quantities.items()}, ids
