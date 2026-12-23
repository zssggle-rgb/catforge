"""Read-only source binding for promotional images. Never infer identity from a URL."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import TypedDict

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import _key, configuration, require

from .image_questions import Question, questions
from .impact_check import check
from .impact_source import Case, batches
from .profile_impact import assess
from .sources import pg, read


class Picture(TypedDict):
    id: int
    mpc_id: int
    model_code: str
    data_period: str
    image_type: str
    image_url: str


class Product(TypedDict):
    source: dict
    sku: str
    brand: str
    model: str
    period: str
    row_id: int
    action: str
    questions: list[Question]
    identity: str
    pictures: list[Picture]


def lookup(site, ids):
    require(ids and all(type(i) is int and i > 0 for i in ids), "Invalid material ids")
    sql = f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='45s';
SELECT row_to_json(r) FROM (
  SELECT m.id, m.category, m.model_code, m.data_period, m.brand, m.model_name,
         coalesce(json_agg(json_build_object('id', i.id, 'mpc_id', i.mpc_id,
            'model_code', i.model_code, 'data_period', i.data_period,
            'image_type', i.image_type, 'image_url', i.image_url)
            ORDER BY i.id) FILTER (WHERE i.id IS NOT NULL), '[]'::json) AS pictures
  FROM public.model_point_comparison m
  LEFT JOIN public.model_point_comparison_image i ON i.mpc_id=m.id
  WHERE m.id IN ({','.join(str(i) for i in sorted(ids))})
  GROUP BY m.id, m.category, m.model_code, m.data_period, m.brand, m.model_name
  ORDER BY m.id
) r;
ROLLBACK;"""
    result = {}
    for line in pg(site, sql).splitlines():
        item = json.loads(line)
        require(item["id"] in ids and item["id"] not in result, "Ambiguous source row")
        result[item["id"]] = item
    return result


def bind(proof, case: Case, impact, material, categories, checks) -> Product:
    product = case.product
    profile = case.after
    key = profile["row_id"], case.sku, profile["period"]
    matched = (material and material["category"] in categories and
               (material["id"], material["model_code"], material["data_period"]) == key and
               all(_key(product[a]) and _key(product[a]) == _key(material[b])
                   for a, b in (("model", "model_name"), ("brand", "brand"))))
    pictures = material["pictures"] if matched else []
    matched = (matched and len({i["id"] for i in pictures}) == len(pictures) and
               all((i["mpc_id"], i["model_code"], i["data_period"]) == key for i in pictures))
    # A bad attachment blocks only its own material. Never silently switch to a newer row.
    return Product(source=dict(proof, impact=impact["evidence_id"]), sku=case.sku, brand=product["brand"],
                   model=product["model"], period=profile["period"], row_id=profile["row_id"],
                   action=impact["action"], questions=checks,
                   identity="matched" if matched else "unverified", pictures=pictures if matched else [])


def inputs_for(config: Path, batch: Path, plan):
    inputs = []
    groups = {}
    for proof, cases in batches(config, batch):
        code = proof["category_code"]
        rows = [assess(c) for c in cases]
        check(proof, cases, rows)
        groups[code] = dict(source=proof, rows=rows)
        inputs.extend((proof, case, impact) for case, impact in zip(cases, rows))
    counts = Counter(i["action"] for g in groups.values() for i in g["rows"])
    require(hash_of(plan) == hash_of(dict(schema="profile-impact/v1", batch=batch.name,
                                         review_status="pending", categories=groups, counts=counts)),
            "Impact plan changed")
    return inputs


def freeze(config, batch, plan, rules, audit=(), reader=None, only_images=()):
    site = read(config)
    if reader:
        site = dict(site, reader=reader)
    controls = {tuple(x) for x in audit}
    inputs, skipped = [], []
    for proof, case, impact in inputs_for(config, batch, plan):
        code = proof["category_code"]
        extra = {k for c, s, k in controls if (c, s) == (code, case.sku)}
        checks = questions(case, impact, rules.get(code, {}), extra)
        if checks:
            inputs.append((proof, case, impact, checks))
            controls.difference_update((code, case.sku, q["field"]) for q in checks)
        else:
            skipped.append([code, case.sku, impact["action"]])
    require(not controls, "Unknown or ineligible audit question")
    ids = {case.after["row_id"] for _, case, _, _ in inputs}
    require(len(ids) == len(inputs), "Shared material identity")
    sources = lookup(site, ids) if ids else {}
    products = [bind(proof, case, impact, sources.get(case.after["row_id"]),
                     configuration(proof["category_code"]).facts["category"]["price_labels"], checks)
                for proof, case, impact, checks in inputs]
    if only_images:
        wanted = set(only_images)
        for p in products:
            selected = [i for i in p["pictures"] if i["id"] in wanted]
            p["pictures"] = selected
            wanted.difference_update(i["id"] for i in selected)
        require(not wanted, "Picture outside selected materials")
    return dict(schema="image-input/v1", batch=batch.name, impact=hash_of(plan), rules=hash_of(rules),
                skipped=skipped, products=products)
