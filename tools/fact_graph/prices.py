"""Freeze the two configured MySQL price feeds and attach traceable observations."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from review import canonical, hash_of


def sql_name(name):
    if not re.fullmatch("[a-z_][a-z0-9_]*", name):
        raise ValueError("Invalid price source field/table")
    return "`" + name + "`"


def sql_text(value):
    return "CONVERT(0x" + str(value).encode().hex() + " USING utf8mb4)"


def windows(cfg):
    return [cfg["periods"][ref.split(".")[1]] for ref in cfg["price_scope"]["date_windows"]]


def bind(cfg, roster):
    return hash_of([cfg["category"], sorted(roster), windows(cfg), cfg["field_groups"]["price"],
                    [cfg["inputs"][k] for k in cfg["publication_scope"]["price_inputs"]]])


def price_query(cfg, roster):
    if not roster:
        raise ValueError("Empty SKU roster")
    fields = cfg["field_groups"]["price"]
    codes = ",".join(sql_text(x) for x in sorted(roster))
    labels = ",".join(sql_text(x) for x in cfg["category"]["price_labels"])
    sku_filter = f"{sql_name(fields['sku'])} IN ({codes})"
    if labels:
        sku_filter += f" OR {sql_name(fields['category'])} IN ({labels})"
    day = sql_name(fields["date"])
    dates = " OR ".join(f"({day} >= {sql_text(w['start'])} AND {day} < {sql_text(w['end_exclusive'])})" for w in windows(cfg))
    queries = ["SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;", "START TRANSACTION READ ONLY;"]
    for kind in cfg["publication_scope"]["price_inputs"]:
        spec = cfg["inputs"][kind]
        cols = [*fields.values(), *spec["additional_fields"]]
        pairs = ",".join(f"'{c}',{sql_name(c)}" for c in cols)
        queries.append(f"SELECT JSON_OBJECT('input','{kind}','table','{spec['table']}','row',JSON_OBJECT({pairs})) "
                       f"FROM {sql_name(spec['table'])} WHERE ({dates}) AND ({sku_filter}) "
                       f"ORDER BY {sql_name(fields['row_id'])};")
        queries.append(f"SELECT JSON_OBJECT('complete','{kind}','binding','{bind(cfg,roster)}');")
    return "\n".join([*queries, "COMMIT;"])


def extract(cfg, roster, destination, defaults_file=None):
    conn = cfg["connections"]["price_monitor"]
    profile = json.loads(Path(os.environ[conn["profile_path_env"]]).read_text())
    command = ["mysql", "--defaults-file=" + str(defaults_file)] if defaults_file else ["mysql", "--no-defaults"]
    env = os.environ.copy()
    if not defaults_file:
        env["MYSQL_PWD"] = env[profile["password_env"]]
    command += ["--host", profile["host"], "--port", str(profile["port"]), "--user", profile["user"],
                "--database", profile["database"], "--default-character-set=" + profile["charset"],
                "--ssl-mode=REQUIRED", "--batch", "--raw", "--skip-column-names"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent) as tmp:
        subprocess.run(command, input=price_query(cfg, roster).encode(), stdout=tmp, env=env, check=True)
        tmp.flush()
        os.link(tmp.name, destination)


def attach_prices(graph, products, source, counts):
    cfg = graph.cfg
    kinds = cfg["publication_scope"]["price_inputs"]
    signature = bind(cfg, products)
    finished, seen, statuses = set(), set(), Counter()
    digest = hashlib.sha256()
    fields = cfg["field_groups"]["price"]
    for kind in kinds:
        counts[kind] = 0
    with source.open("rb") as f:
        for line in f:
            digest.update(line)
            obj = json.loads(line, parse_float=str)
            if "complete" in obj:
                kind = obj["complete"]
                if kind not in kinds or kind in finished or obj["binding"] != signature:
                    raise ValueError("Price snapshot completion or scope mismatch")
                finished.add(kind)
                continue
            kind, raw = obj["input"], obj["row"]
            if kind not in kinds or kind in finished or obj["table"] != cfg["inputs"][kind]["table"]:
                raise ValueError("Price source mismatch")
            values = {k: raw[col] for k, col in fields.items()}
            values.update({k: raw[k] for k in cfg["inputs"][kind]["additional_fields"]})
            key = (obj["table"], values["row_id"])
            if key in seen or not graph.known(key[1]):
                raise ValueError("Missing or duplicate price row ID")
            seen.add(key)
            if not any(w["start"] <= values["date"][:10] < w["end_exclusive"] for w in windows(cfg)):
                raise ValueError("Price observation outside the selected dates")
            code = values["sku"]
            if code not in products and values["category"] not in cfg["category"]["price_labels"]:
                raise ValueError("Price observation outside category and roster")
            status = "outside_roster" if graph.known(code) else "unknown_code"
            if code in products:
                sku = graph.nodes[products[code]]["data"]
                brand = sku.get("registered_brand", {})
                names = [sku["model_name"]]
                brands = [brand.get("brand_name"), brand.get("sub_brand_name")]
                def conflicts(value, accepted):
                    normalized = {str(x).strip().casefold() for x in accepted if graph.known(x)}
                    return graph.known(value) and normalized and str(value).strip().casefold() not in normalized
                status = "conflict" if conflicts(values["model"], names) or conflicts(values["brand"], brands) else "matched"
            ref = {"source_table": key[0], "row_id": key[1]}
            node = graph.node(kind, {**values, **ref, "match_status": status}, ref)
            if status == "matched":
                graph.link("matched_" + kind, {"sku": products[code], kind: node}, ref)
            counts[kind] += 1
            statuses[kind + "." + status] += 1
    if finished != set(kinds):
        raise ValueError("Incomplete price export: both source receipts are required")
    return {"price_source_sha256": digest.hexdigest(), "price_match_counts": dict(statuses)}
