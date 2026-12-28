"""Public four-tool registry. No prompt routing or expert-only tools cross this boundary."""
import hashlib
import hmac

from mcp import types
from pydantic_core import to_jsonable_python

from .brief import Answer, Brief, Evidence, Finding, Presentation, Provenance
from .catalog import Text, canonical_hash
from .categories import MONITOR, RoutingError, query_access
from .follow_up import personalize
from .identity import candidates
from .impact_report import ImpactRequest, explain_impact
from .products import PairRequest, PerformanceRequest, compare, performance
from .public_business import business
from .public_competition import dynamics, relations
from .public_contract import Competition, Monitor, Pair, Question, Result, Scope, Single
from .public_data import CompetitionData, MonitorData, PairData, SingleData
from .public_legacy import IMPACT, PAIR, READ_ONLY, SINGLE
from .public_monitor import overview
from .public_pair import pair
from .public_report import Document, subject

METHOD = "gtm-public-1.3.0"
DATA = {IMPACT: CompetitionData, SINGLE: SingleData, PAIR: PairData, MONITOR: MonitorData}
VIEWS = {"business_performance", "diagnosis", "competitive_comparison", "dynamics"}
REGISTRY = {
    IMPACT: (Competition, "按我品正查、按竞品反查。competition_profile 按我品和渠道读竞争画像，可按 question_id 取结论。sku_report 可给 peer_skus。dynamics 核对连续压力。"),
    SINGLE: (Single, "查看我品总览、分渠道量价 business_performance 或经营诊断 diagnosis。"),
    PAIR: (Pair, "双品总览或 competitive_comparison 比较共同关注点、成交价差和份额。"),
    MONITOR: (Monitor, "空参列品类。指定品类后可查机型和分渠道周成交，weeks 取 1 至 52。"),
}


def _notice(q, status, summary, **kwargs):
    return Result(status=status, view=getattr(q, "view", "monitor"), detail=q.detail, summary=summary, **kwargs)


def _stale(q):
    return _notice(q, "stale_analysis", "原分析的版本、条件或授权已变化。请重新获取简报。")


def _resolve(snapshots, q, locked):
    code = q.category_code
    if code and code not in snapshots:
        return _stale(q) if locked else _notice(q, "unavailable", "当前品类不可用，请先查授权品类。")
    if code and q.version and q.version != snapshots[code].version:
        return _stale(q)
    updates, subjects = {}, []
    for key in ("product", "own", "sibling", "competitor"):
        value = getattr(q, key, None)
        if not value:
            continue
        options = candidates(snapshots, key, value, q.lookup, code)
        if not options:
            return _stale(q) if locked else _notice(q, "unavailable", "当前范围未匹配授权机型，请核对角色和完整型号。")
        if len({item.category_code for item in options}) > 1:
            raise RoutingError("多个品类有同名机型，请指定品类。")
        code = options[0].category_code
        snap = snapshots[code]
        if q.version and q.version != snap.version:
            return _stale(q)
        def as_subject(item):
            role = "own" if item.sku in snap.catalog.grant.own else "competitor"
            return subject(item, "sibling" if key == "sibling" else role)
        if len(options) > 1:
            if locked:
                return _stale(q)
            note = "仅列前 12 款，请缩小范围。" if len(options) > 12 else "请确认完整型号，销量分款查看。"
            return _notice(q, "choose_model", f"找到 {len(options)} 款。{note}", field=key, requested=value,
                           category_code=code, version=snap.version, subjects=subjects,
                           options=[as_subject(p) for p in options[:12]])
        subjects.append(as_subject(options[0]))
        updates[key] = options[0].sku
    return q.model_copy(update={**updates, "category_code": code, "lookup": "sku"}), subjects


def _standard(report, q):
    doc = Document(report.report.title, report.summary,
                   Scope(category_code=q.category_code, channels=[q.channel] if q.channel else
                         tuple(report.own.retail.channels)), partial=report.status != "ok")
    ref = doc.cite("B", report.report.context, report.provenance)
    facts = report.report.findings
    for f in facts[:3]:
        doc.add(f.label, f.detail, ref, confidence=f.confidence)
    doc.section("经营与产品依据", report.report.context, [ref], ("项目", "观察"),
                [(f.label, f.detail) for f in facts])
    doc.details["products"] = [
        dict(sku=profile.identity.sku, channels={ch: [x.model_dump(exclude={"evidence_ids", "previous_evidence_ids"})
                                                    for x in points] for ch, points in profile.retail.channels.items()})
        for profile in (report.own, report.other) if profile]
    doc.gaps.extend(report.gaps)
    doc.next_checks.append(report.report.focus)
    for item in report.follow_ups:
        doc.ask(item.question, item.answer, ref)
    return doc


def _analysis(snap, q):
    grant = snap.catalog.grant
    expert = q.view in VIEWS or (isinstance(q, Competition) and q.own)
    supported = snap.category_pack is not None or snap.scope.category_code == "REFRIGERATOR"
    if (q.category_code != snap.scope.category_code or not grant.own
            or (expert and (not supported or not grant.evidence))):
        return _notice(q, "unsupported_view", "当前品类或授权不支持该分析，可查询监控清单。")
    if getattr(q, "own_skus", None) and not set(q.own_skus) <= grant.own:
        raise PermissionError
    if getattr(q, "channel", None) and not any(
            r.channel == q.channel for sku in grant.own | grant.competitors
            for r in snap.catalog.retail.get(sku, ())):
        raise RoutingError("该品类没有此成交渠道。")
    args = q.model_dump(exclude={"category_code", "detail", "analysis_id", "ai", "follow_up"})
    if isinstance(q, Competition):
        args.pop("peer_skus")
        args.pop("question_id")
        args.pop("profile_dimension")
        if q.view == "competition_profile":
            from .public_profile import document
            return document(snap, q) or _notice(q, "unavailable", "该型号和渠道暂无同版竞争画像。")
        if q.view == "sku_report":
            from .sku_competition import select
            from .sku_report import document
            if not snap.category_pack or not snap.weekly_edition or len(snap.weekly_edition.weeks) < 8:
                return _notice(q, "unsupported_view", "单款竞品报告需要同版品类图与八周日历。")
            allowed = grant.competitors & snap.category_pack.cards.keys()
            if (q.own not in snap.category_pack.cards or not set(q.peer_skus or ()) <= allowed
                    or not select(snap, q.own, q.peer_skus, q.top_n)):
                return _notice(q, "unavailable", "当前授权和榜单范围内缺少可比画像，请核对我品和竞品编码。")
            return document(snap, q)
        if snap.category_pack and q.view != "dynamics":
            from .category_reports import relations as category_relations
            return category_relations(snap, q)
        if ((q.view == "rankings" and not snap.rankings) or (q.view == "choices" and not snap.choices)
                or not (snap.choices or snap.rankings)):
            return _notice(q, "unsupported_view", "缺少对应的竞品榜或选购图。")
        channel = args.pop("channel")
        raw = explain_impact(snap, ImpactRequest(**args))
        source = raw.relations if q.view == "dynamics" else raw
        if source.status == "unavailable":
            return _notice(q, "unavailable", source.summary)
        return dynamics(snap, raw, channel) if q.view == "dynamics" else relations(raw)
    if not grant.evidence:
        return _notice(q, "unsupported_view", "当前授权缺少产品资料。")
    if isinstance(q, Single):
        raw = performance(snap, PerformanceRequest(**args))
        if q.view in ("business_performance", "diagnosis"):
            p = raw.own if q.view == "diagnosis" else raw.business_performance
            if not p.channel_trends:
                return _notice(q, "unavailable", "缺少渠道周成交记录。")
            doc = business(raw, q.view == "diagnosis")
        else:
            doc = _standard(raw, q)
    else:
        raw = compare(snap, PairRequest(**args))
        doc = pair(snap, raw) if q.view == "competitive_comparison" else _standard(raw, q)
    if snap.category_pack:
        from .category_reports import enrich
        doc = enrich(snap, q, doc)
        if isinstance(q, Single):
            from .public_profile import enrich_single
            return enrich_single(snap, q, doc)
    return doc


def _prepare(snapshots, tool, query, token):
    if tool == MONITOR or (tool == IMPACT and query.view not in ("dynamics", "sku_report", "competition_profile")):
        snapshots = query_access(snapshots)
    follow = getattr(query, "follow_up", None)
    original = query.analysis_id or (follow.analysis_id if follow else None)
    if original and not query.version:
        return _stale(query)
    selected = _resolve(snapshots, query, original)
    if isinstance(selected, Result):
        return selected
    q, subjects = selected
    prefix = ""
    if tool == MONITOR:
        all_weeks = not q.weeks and (original.startswith("all-") if original else q.detail == "full")
        prefix = "all-" if all_weeks else ""
        doc, version, weekly = overview(snapshots, q, all_weeks)
        if original and query.version != version:
            return _stale(query)
    else:
        snap = snapshots[q.category_code]
        doc = _analysis(snap, q)
        if isinstance(doc, Result):
            return _stale(q) if original else doc
        version = snap.version
        weekly = snap.weekly_edition.version if snap.weekly_edition else None
    payload = doc.payload(weekly, getattr(q, "displayed_summary", None), monitor=tool == MONITOR)
    payload.update(version=version, subjects=subjects, view=getattr(q, "view", "monitor"))
    args = q.model_dump(mode="json", exclude={"version", "detail", "analysis_id", "follow_up", "ai"})
    if getattr(q, "profile_dimension", None) is None:
        args.pop("profile_dimension", None)
    if getattr(q, "question_id", None) is None:
        args.pop("question_id", None)
    if getattr(q, "peer_skus", None) is None:
        args.pop("peer_skus", None)
    # Bind the full evidence and the ordered questions, before projecting either detail level.
    digest = canonical_hash([METHOD, tool, args, to_jsonable_python(payload)])
    if q.detail == "brief":
        payload.update(report=payload["report"].model_copy(update={"sections": None}),
                       data=to_jsonable_python(doc.data))
    key = hmac.digest(token.encode(), digest.encode(), "sha256")
    payload["data"] = DATA[tool].model_validate(payload["data"]).model_dump(mode="json", exclude_unset=True)
    return payload, prefix, key, original


class SamplingReport(Presentation):
    version: Text
    summary: Text


async def _follow(session, query, result):
    f = query.follow_up
    if not result.follow_ups:
        raise RoutingError("没有可用的追问。")
    for q in result.follow_ups:
        if f.key == q.key or f.question == q.question:
            return q, "rules"
    # Reuse 1.2 sampling with only the selected public facts. Never pass internal report objects.
    items = (*result.report.findings, *result.follow_ups)
    evidence = [Evidence(evidence_id=e.id, field_path="/report", source=e.label,
                         excerpt=" ".join(getattr(i, "text", None) or i.answer for i in items
                                          if e.id in i.evidence_refs) or e.label)
                for e in result.provenance.evidence]
    if any(len(q.question) > 500 or len(q.answer) > 1200 for q in result.follow_ups):
        return Question(question=f.question, answer="原报告超出采样范围，请缩小条件后再问。",
                        evidence_refs=result.follow_ups[0].evidence_refs), "fallback"
    answers = [Answer(**q.model_dump(exclude={"key"})) for q in result.follow_ups]
    findings = [Finding(label="经营观察", detail=result.summary, evidence_refs=answers[0].evidence_refs)]
    data = SamplingReport(analysis_id=result.analysis_id, version=result.version, summary=result.summary,
                          report=Brief(title=result.report.title, context="、".join(result.scope.channels)
                                       or result.scope.category_code, findings=findings, focus=result.summary),
                          gaps=result.gaps, follow_ups=answers,
                          provenance=Provenance(snapshot_id=result.version, evidence=evidence))
    sampled = await personalize(session, data, query)
    return Question(**sampled.reply.model_dump()), sampled.generation


async def finish(context, prepared, query):
    if isinstance(prepared, Result):
        result = prepared
    else:
        payload, prefix, key, original = prepared
        actor = context.request.headers["authorization"]
        signature = hmac.new(key, actor.encode(), hashlib.sha256).hexdigest()
        analysis_id = prefix + signature
        if original and not hmac.compare_digest(original.encode(), analysis_id.encode()):
            result = _stale(query)
        else:
            result = Result(**payload, analysis_id=analysis_id, detail=query.detail)
            if getattr(query, "follow_up", None):
                reply, generation = await _follow(context.session, query, result)
                result = Result(**payload, analysis_id=analysis_id, detail=query.detail,
                                reply=reply, generation=generation)
    # Omit optional envelope fields only. Preserve explicit nulls inside data.
    exclude = {k: True for k in type(result).model_fields if getattr(result, k) is None}
    if result.report and result.report.sections is None:
        exclude["report"] = {"sections"}
    return types.CallToolResult(content=[types.TextContent(type="text", text=result.text())],
                                structuredContent=result.model_dump(mode="json", exclude=exclude))


def workflows(snapshots, token):
    def spec(name, request, description):
        schema = Result[DATA[name]].model_json_schema(mode="serialization")
        tool = types.Tool(name=name, description=description + " 支持授权编码、完整型号或冰箱品牌加容量。"
                          "detail=full 展开，沿用原 version 和 analysis_id。",
                          inputSchema=request.model_json_schema(), outputSchema=schema, annotations=READ_ONLY)
        return tool, request, lambda q: _prepare(snapshots, name, q, token)
    return {name: spec(name, *entry) for name, entry in REGISTRY.items()}
