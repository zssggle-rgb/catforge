"""Present a reviewed comparison or reuse one scoped part in a neighboring expert answer."""
from .competition_graph import DIMENSIONS, FIELDS, LABELS, SLICES, lookup
from .public_contract import Scope
from .public_report import Document


def _bind(doc, selection):
    doc.details["competition_profile"] = selection.model_dump(mode="json", exclude={"chapters"})
    c = selection.context
    label = f"{LABELS[selection.question]} · {c.channel} · {c.weeks[0]} 至 {c.weeks[-1]}"
    return doc.cite("competition-" + selection.question, label, selection.model_dump(mode="json"))


def document(snap, q):
    selection = lookup(snap, q.own, q.channel, q.question_id or "CR-06", q.profile_dimension)
    if not selection:
        return None
    c, question = selection.context, selection.question
    scope = Scope(category_code=c.category_code, channels=[c.channel], weeks=c.weeks,
                  previous=c.weeks[0:4:3], current=c.weeks[4::3], last_week=c.weeks[-1])
    topics = DIMENSIONS[q.profile_dimension] if q.profile_dimension else SLICES[question]
    groups = {name: [] for name in topics.split()}
    for row in selection.elements:
        groups[row.kind].append(row)
    title = snap.catalog.products[c.own].model + " · " + LABELS[question]
    summary = selection.elements[0].line()
    if q.profile_dimension:
        answer, = selection.answers
        title = snap.catalog.products[c.own].model + " · " + answer.purpose
        summary = answer.conclusion + "\n\n" + answer.explanation
    elif question == "CR-06":
        summary += "\n\n" + groups["family"][0].line()
    doc = Document(title, summary, scope)
    ref = _bind(doc, selection)
    if selection.chapters:
        for kind in ("advantage", "loss", "choice"):
            doc.add(FIELDS[kind], groups[kind][0].line(), ref, confidence="conditional")
        for chapter in selection.chapters:
            doc.section(chapter.title, chapter.body, [ref])
    else:
        for kind, rows in groups.items():
            if not rows:
                continue
            columns = FIELDS[kind].split()
            if len(doc.findings) < 3:
                doc.add(columns[0], rows[0].line(), ref, confidence="conditional")
            doc.section(columns[0], "", [ref], columns, [[r.fields[k] for k in columns] for r in rows])
    return doc


def enrich_single(snap, q, doc):
    if not q.channel or q.sibling or q.view not in ("overview", "diagnosis"):
        return doc
    question = "BA-06" if q.view == "diagnosis" else "PR-05"
    selection = lookup(snap, q.own, q.channel, question)
    if not selection:
        return doc
    ref = _bind(doc, selection)
    c = selection.context
    detail = selection.elements[0].line()
    label = LABELS[question]
    doc.add(label, detail, ref, confidence="conditional")
    doc.section(label, f"{c.channel}　{c.weeks[0]} 至 {c.weeks[-1]}\n\n{detail}", [ref],
                ("比较项", "竞争判断"), [(FIELDS[r.kind].split()[0], r.line()) for r in selection.elements[1:]])
    return doc
