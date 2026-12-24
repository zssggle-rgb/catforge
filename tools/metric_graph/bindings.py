"""Read a pinned tools/list + structuredContent capture. Never register or invoke a service."""

import hashlib
import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from tools.fact_graph.review import hash_of
from .sources import _key, eligible_peer, parse_week, require, week


@dataclass(frozen=True)
class ToolRef:
    name: str
    inputs: list[str]
    conditions: list[str]
    sources: list[str]
    outputs: dict[str, str]
    evidence_paths: tuple[str, ...] = ()


def read_receipt(path, expected_hash):
    if path is None:
        require(not expected_hash, "Missing capture")
        return None
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected_hash, "Capture digest mismatch")
    return json.loads(raw)


def _declared(root, dotted):
    """Follow local JSON Schema references only, with a bounded depth."""
    def walk(node, path, depth):
        if not isinstance(node, dict) or depth > 24:
            return False
        if "$ref" in node:
            return walk(root.get("$defs", {}).get(node["$ref"].removeprefix("#/$defs/")), path, depth + 1)
        if "anyOf" in node or "oneOf" in node:
            return any(walk(branch, path, depth + 1) for branch in node.get("anyOf", node.get("oneOf")))
        if not path:
            return node.get("type") in ("number", "integer", "string", "array", "object")
        part, *rest = path
        if part == "*" and "patternProperties" in node:
            # GTM constrains channel keys to non-blank strings. Don't run captured regexes.
            rules = node["patternProperties"]
            return set(rules) == {r"\S"} and walk(rules[r"\S"], rest, depth + 1)
        child = (node.get("items") if part == "[]" else node.get("additionalProperties") if part == "*"
                 else node.get("properties", {}).get(part))
        return walk(child, rest, depth + 1)
    return walk(root, dotted.split("."), 0)


def _previous(label):
    year, number = parse_week(label)
    d = date.fromisocalendar(year, number, 1) - timedelta(days=7)
    y, w, _ = d.isocalendar()
    return week(y, w)


def _money(value):
    return None if value is None else Decimal(value).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def _check(point, field, expected):
    observed = point.get(field)
    if observed is None:
        return False
    require(expected is not None and Decimal(str(observed)) == Decimal(expected), "Tool value mismatch")
    return True


def _subject(identity, roster, own):
    sku = identity["sku"]
    require(sku in roster and roster[sku]["status"] == "matched" and
            roster[sku]["own"] is own and (own or eligible_peer(roster[sku])), "Tool subject mismatch")
    require(_key(identity["model"]) == _key(roster[sku]["model_name"]), "Tool model mismatch")
    require(_key(roster[sku]["brand_name"]) in {_key(identity.get(k)) for k in ("brand", "sub_brand")},
            "Tool brand mismatch")
    return sku


def _audit_report(report, roster, ledger, ref):
    """Independent comparison only. Never fill a missing tool result with a computed value."""
    verified = {}
    sides = {}
    if ref.evidence_paths:
        _subject(report["competitor"], roster, False)
    for side in ("own", "other"):
        profile = report.get(side)
        if not profile:
            continue
        sku = _subject(profile["identity"], roster, side == "own" or "competitor" not in ref.inputs)
        sides[side] = sku
        series = profile["retail"]
        require(sku == series["sku"], "Tool series mismatch")
        for channel, points in series["channels"].items():
            seen = set()
            for point in points:
                label = point["week"]
                fact = ledger.get((sku, label, channel))
                require(fact and label not in seen and point["evidence_ids"] == [fact["evidence_id"]],
                        "Tool weekly evidence mismatch")
                seen.add(label)
                previous = ledger.get((sku, _previous(label), channel))
                delta = rate = None
                if previous and None not in (fact["units"], previous["units"]):
                    base = Decimal(previous["units"])
                    delta = Decimal(fact["units"]) - base
                    if base > 0:
                        rate = _money(delta * 100 / base)
                if "growth_rate" in point:
                    require(point.get("previous_evidence_ids") ==
                            ([previous["evidence_id"]] if previous else []), "Previous evidence mismatch")
                    if _check(point, "growth_rate", rate):
                        path = f"{side}.retail.channels.*.[].growth_rate"
                        verified.setdefault(path, []).append([previous["evidence_id"], fact["evidence_id"]])
                for field, expected in (("units", fact["units"]), ("revenue", fact["revenue"]),
                                        ("average_cny", _money(fact["average_cny"])), ("change_units", delta)):
                    if _check(point, field, expected):
                        path = f"{side}.retail.channels.*.[].{field}"
                        verified.setdefault(path, []).append(fact["evidence_id"])
    seen_pairs = set()
    for row in report.get("differences", []):
        pair_key = row["week"], row["channel"]
        require(pair_key not in seen_pairs, "Duplicate tool difference")
        seen_pairs.add(pair_key)
        a, x = (ledger.get((sides.get(side), row["week"], row["channel"])) for side in ("own", "other"))
        require(a and x and row["evidence_ids"] == [a["evidence_id"], x["evidence_id"]],
                "Tool pair evidence mismatch")
        for field, key in (("own_minus_other_units", "units"), ("other_minus_own_cny", "average_cny")):
            expected = None
            if None not in (a[key], x[key]):
                gap = Decimal(a[key]) - Decimal(x[key])
                expected = gap if key == "units" else _money(-gap)
            if _check(row, field, expected):
                verified.setdefault("differences.[]." + field, []).append(row["evidence_ids"])
    return verified


def tool_refs(cfg, frozen, roster, ledger, receipt=None):
    """Keep declared support distinct from verified, sample-only and unavailable evidence."""
    tools, calls = {}, {}
    if receipt is not None:
        require(receipt["input_sha256"] == frozen.digest and receipt["version"] and receipt["revision"],
                "Wrong tool capture")
        scope = receipt["scope"]
        require(receipt["source"] in ("sample", "published") and
                (receipt["source"] == "sample") == (scope["instance"] == "sample"), "Wrong source type")
        require(scope["project_id"] == cfg.project and scope["category_code"] == cfg.category
                and all(scope[k] for k in ("instance", "source_id", "snapshot", "fact_manifest_hash")),
                "Wrong tool scope")
        for tool in receipt["tools"]:
            require(tool["name"] not in tools, "Duplicate tool")
            tools[tool["name"]] = tool
        calls = receipt["results"]
        require(calls.keys() <= tools.keys(), "Undeclared tool response")
    rows = {(r["sku"], r["week"], r["channel"]): r for r in ledger}
    result = []
    for raw in cfg.catalog["tools"]:
        ref = ToolRef(**raw)
        spec, report = tools.get(ref.name), calls.get(ref.name)
        state = "not_observed" if not spec else "declared"
        outputs = {}
        proof = {}
        verified = {}
        if spec:
            require(set(ref.inputs) <= spec["inputSchema"]["properties"].keys(), "Tool input mismatch")
            required = spec["inputSchema"].get("required", [])
            require(set(required) <= set(ref.inputs), "Unknown required input")
            proof = dict(version=receipt["version"], revision=receipt["revision"], schema_digest=hash_of(spec),
                         scope_digest=hash_of(receipt["scope"]), required_inputs=required)
        if report:
            # Rankings also carry their own algorithm and period. ProductScope is the shared key.
            require(report["version"] == receipt["version"] and
                    all(report["scope"].get(k) == v for k, v in scope.items()),
                    "Stale or out-of-scope tool result")
            require(report["source"] == receipt["source"] and report["source"] in ("sample", "published"),
                    "Tool source mismatch")
            proof["result_digest"] = hash_of(report)
            proof["report_status"] = report["status"]
            edition = report.get("weekly_edition")
            if edition is not None:
                require(edition["input_sha256"] == frozen.digest and edition["weeks"] == frozen.weeks,
                        "Mismatched weekly edition")
                proof["weekly_edition"] = edition
            if report["status"] in ("partial", "ok"):
                verified = _audit_report(report, roster, rows, ref)
                for path in ref.evidence_paths:
                    if report.get(path) and _declared(spec["outputSchema"], path):
                        verified[path] = [hash_of(report[path])]
                if verified:
                    state = "sample_checked" if report["source"] == "sample" else "capture_checked"
        for code, path in ref.outputs.items():
            paths = [path]
            if "competitor" in ref.inputs and path.startswith("own."):
                paths.append(path.replace("own.", "other.", 1))
            declared = bool(spec and all(_declared(spec["outputSchema"], p) for p in paths))
            status = ("not_observed" if not spec else "missing_field" if not declared else
                      state if set(paths) <= verified.keys() else "declared")
            outputs[code] = dict(paths=paths, status=status)
            if status in ("sample_checked", "capture_checked"):
                outputs[code]["observed_evidence"] = {p: verified[p] for p in paths}
            if code == "unit_change":
                rates = [p.removesuffix("change_units") + "growth_rate" for p in paths]
                supported = bool(spec and all(_declared(spec["outputSchema"], p) for p in rates))
                checked = supported and set(rates) <= verified.keys()
                outputs[code].update(component="delta_units", missing_components=[] if checked else ["growth_rate"],
                                     growth_rate=dict(unit="%", paths=rates, status=(
                                         "not_observed" if not spec else "missing_field" if not supported else
                                         state if checked else "declared")))
                if checked:
                    outputs[code]["growth_rate"]["observed_evidence"] = {p: verified[p] for p in rates}
        result.append(dict(name=ref.name, inputs=ref.inputs, sources=ref.sources, conditions=ref.conditions,
                           outputs=outputs, status=state, checked_fields=sorted(verified), **proof))
    return result
