"""Review the three visible purchase alternatives without changing commercial votes."""
from dataclasses import dataclass, replace
from math import log
import re

from intake import require
from peer_board import Review, ratio
import peer_configuration


@dataclass(frozen=True)
class Match:
    sku: str
    score: float
    conditions: tuple[str, ...]


def _intro(data, sku):
    return " ".join(v for ref, v in data["passages"].get(sku, {}).items()
                    if ref.split(".")[0] in ("E1", "E2"))


def _shape(product, title):
    form = product.form
    if product.category == "FREEZER" and product.use == "酒柜" and (
            "冰吧" in title and not re.search("红酒|葡萄酒|酒柜|储酒", title)):
        return replace(product, form="冰吧", use="冰吧")
    if product.category == "WASHER" and form not in ("双缸", "单缸"):
        if "壁挂" in form and re.search("免安装|落地免", title):
            form = form.replace("·壁挂", "")
        if re.search("三滚筒|三筒分区|双筒分区|多筒分区|双舱分区", title):
            form = form.split("·")[0] + "·多筒或组合"
        elif re.search("洗烘塔|洗烘套装|洗护套装|三件套|上下叠放", title):
            form = form.split("·")[0] + "·塔或套装"
        elif re.search("双[舱桶]|三滚筒", title) and "·" not in form:
            form += "·多筒或组合"
    return replace(product, form=form)


def _layout(p):
    return p.form.partition("·")[2] if "待核" not in p.form else ""


def _issue(a, b):
    price, scale = ratio(a.price, b.price), ratio(a.scale, b.scale)
    if price and price >= 2:
        return "跨两倍成交价"
    if a.category == "WASHER":
        if _layout(a) != _layout(b):
            return "安装、分筒或组合不同"
        if (("洗烘" in a.form) != ("洗烘" in b.form)) and "待核" not in a.form + b.form:
            return "洗烘功能不同"
    if a.category == "TV" and a.form != b.form:
        return "移动与固定形态不同"
    if a.use != b.use and a.category not in ("RANGE_HOOD", "WASHER"):
        return "购买用途不同"
    if scale and scale > (1.20 if a.category == "TV" else 1.50):
        return "主规格差距大"
    if a.category == "REFRIGERATOR" and a.form != b.form:
        return "门型不同"
    return ""


def _qualify(a, b, scale, left, right):
    if not (a.use and b.use and a.form and b.form):
        return None
    notes = []
    if a.category == "WASHER":
        if _layout(a) != _layout(b):
            return None
        if a.use != b.use:
            if max(a.scale, b.scale) > 5 or a.form != b.form:
                return None
            notes.append("只比较小件分洗")
        dual = "多筒" in a.form and max(a.scale, b.scale) <= 2
        if a.form[:2] != b.form[:2] and not dual:
            return None
        if a.form != b.form:
            if dual and ("洗烘" in a.form) == ("洗烘" in b.form):
                notes.append("同为小件分区，洗涤方式不同")
            elif ("壁挂" not in a.form and "待核" not in a.form+b.form
                  and not ("多筒" in a.form and max(a.scale, b.scale) <= 5)):
                return None
            else:
                notes.append("同为洗衣替代，烘干能力有差异或待核")
        if a.form.startswith("滚筒洗烘"):
            methods = [x.get("drying_type") for x in (left, right)]
            if methods[0] != methods[1]:
                notes.append("烘干技术不同或待核")
        if scale > (2.0 if dual else 1.7 if max(a.scale, b.scale) <= 1 else 1.5):
            return None
    elif a.category == "REFRIGERATOR":
        if a.form != b.form:
            if not ({a.form, b.form} <= {"对开门", "多门"} and min(a.scale, b.scale) >= 500):
                return None
            notes.append("同为大容量家庭冰箱，门型不同")
        if left.get("refrigerator_type") != right.get("refrigerator_type"):
            notes.append("须另核嵌入和散热空间")
        if scale > (1.50 if max(a.scale, b.scale) <= 50 else 1.35):
            return None
    elif a.category == "RANGE_HOOD":
        if a.form != b.form:
            return None
        try:
            pressure = ratio(float(left["max_pressure"]), float(right["max_pressure"]))
        except (KeyError, ValueError, TypeError):
            return None
        if not pressure or pressure > 1.4:
            return None
        if scale > 1.35:
            notes.append("同安装形态，比较风压和预算，登记风量需核同档工况")
    elif a.category == "ELECTRIC_WATER_HEATER":
        if a.use != b.use or scale > 1.4:
            return None
        if a.form != b.form:
            if not _same_heater(a, b):
                return None
            notes.append("同容量储水式，比较洗浴需求，加热管数不同")
    elif a.category == "TV":
        if a.form != b.form or a.use != b.use or scale > 1.2:
            return None
        if scale > 1.1:
            notes.append("屏幕大小不同，须核放置空间")
    elif a.use != b.use or a.form != b.form or scale > (1.5 if a.use == "酒柜" else 1.4):
        return None
    if scale > 1.30:
        notes.append("主规格相差超过三成")
    return notes


def _match(review, k, j, outside):
    a, b = review.products[k], review.products[j]
    scale = ratio(a.scale, b.scale)
    if not scale or review.excluded(k, j):
        return None
    attrs = review.data["attributes"]
    if (a.category == "TV" and a.form == "移动" and b.form == "电视"
            and scale == 1 and j in review.mobile_options):
        notes = ["限选配移动支架的同尺寸投屏方案，机型均价不代表含支架套装价"]
    else:
        notes = _qualify(a, b, scale, attrs[k], attrs[j])
    if notes is None:
        return None
    price = ratio(a.price, b.price)
    if not price:
        notes.append("近四周成交均价待核")
    elif price >= 2:
        notes.append("跨价位，限同用途产品对标")
    cells = review.data["prices"]
    x, y = (cells.get(s, {}).get("cells", {}) for s in (k, j))
    near = len({p[0] for p in x.keys() & y.keys() if ratio(x[p], y[p]) <= 1.30})
    score = 1.22 * log(scale) + (log(price) if price else (1.55 if a.price else 0))
    if a.category == "RANGE_HOOD":
        pressure = ratio(float(attrs[k]["max_pressure"]), float(attrs[j]["max_pressure"]))
        score += .88 * (log(pressure) - log(scale))
    score += .14 * len(notes) + .54 * bool(price and price >= 2)
    if a.category == "WASHER" and ("洗烘" in a.form) != ("洗烘" in b.form):
        score += .52 if "洗烘" in a.form else .12
    if a.category == "REFRIGERATOR" and a.form != b.form:
        score += .12
    if a.category == "ELECTRIC_WATER_HEATER":
        texts = [_intro(review.data, sku) for sku in (k, j)]
        for pattern in ("养肤|净肤|亲肤", "免维护|无镁棒|免换镁棒", "扁桶|超薄", "双胆"):
            if all(re.search(pattern, text) for text in texts):
                score -= .06
    score += .095 * (j in outside) + .14 * (not review.data["passages"].get(j))
    score -= .03 * min(3, len(a.features & b.features)) + .045 * min(3, near)
    score -= .045 * min(2, len(review.lead[k] & review.lead[j]))
    return Match(j, score, tuple(notes))


def _choices(review, k, keys, outside):
    return sorted((p for j in keys if (p := _match(review, k, j, outside))),
                  key=lambda p: (p.score, p.sku))


def _select(review, options, fixed, need):
    taken = [review.products[j] for j in fixed]
    picks = []
    while len(picks) < need:
        best = None
        for opt in options:
            if best and opt.score > best[0]:
                break
            item = review.products[opt.sku]
            same = [t for t in taken if item.brands & t.brands]
            if any(item.model == t.model for t in same):
                continue
            key = opt.score + .15 * len(same), opt.sku, opt
            if not best or key[:2] < best[:2]:
                best = key
        if not best:
            break
        picks.append(best[2])
        taken.append(review.products[best[1]])
    return picks


def _replacement(review, k, choice, outside):
    j = choice.sku
    row = review.extra(k, j, None)
    a, b = review.products[k], review.products[j]
    units = dict(WASHER="kg", FREEZER="L", REFRIGERATOR="L", TV="英寸",
                 RANGE_HOOD="m³/min", AC="W", ELECTRIC_WATER_HEATER="L")
    unit = units[a.category]
    basis = f"{a.use}，{a.form} {a.scale:g}{unit} 与 {b.form} {b.scale:g}{unit}"
    if a.price and b.price:
        basis += f"，近四周成交均价 {a.price:,.0f} 元与 {b.price:,.0f} 元"
    if a.category == "RANGE_HOOD":
        attrs = review.data["attributes"]
        basis += f"，最大静压分别为 {attrs[k]['max_pressure']} 和 {attrs[j]['max_pressure']} Pa"
    limits = [flag for flag in row["limits"] if flag != "缺画像节点"]
    if j in outside or k in outside:
        limits.append("按机型登记与市场资料比较，未生成完整画像")
    elif "缺画像节点" in row["limits"]:
        limits.append("缺画像节点")
    if "成交价待核" in limits and "近四周成交均价待核" in choice.conditions:
        limits.remove("成交价待核")
    limits.extend(v for v in choice.conditions if v != "主规格相差超过三成")
    row.update(selection="补位", use=basis, limits=list(dict.fromkeys(limits)),
               review_status="needs_review" if limits else "evidence_checked")
    return row


def _resort(review, k, rows, changes):
    ordered = {r["sku"]: r for r in rows}
    front = [ordered[r["sku"]] if r["sku"] in ordered else r for r in changes]
    selected = {r["sku"] for r in front}
    original = {r["sku"] for r in review.graph["tracking"]["main"].get(k, [])}
    tail = [r for r in rows if r["sku"] not in selected and r["sku"] in original]
    return [dict(r, rank=i) for i, r in enumerate(front+tail, 1)]


def _extended(data, records, overrides):
    extended = {**data, **{f: data[f].copy() for f in ("scope", "attributes", "prices", "passages")}}
    extra = {}
    for sku, identity, attrs, text, prices, ref in records:
        require(sku not in extended["scope"] and not identity["in_pool"], "Duplicate comparison identity")
        extra[sku] = (identity, ref)
        extended["scope"][sku] = dict(own=identity["own"])
        extended["attributes"][sku] = attrs
        extended["prices"][sku] = prices
        extended["passages"][sku] = text
    rv = Review(extended)
    rv.mobile_options = set()
    for k, p in rv.products.items():
        title = _intro(extended, k)
        rv.products[k] = _shape(p, title)
        if k in extra:
            rv.products[k] = replace(rv.products[k], evidence="market/"+extra[k][0]["evidence"])
        if k in overrides:
            proof = overrides[k]
            if p.model != proof["model"] or p.scale != proof["registered"]:
                continue
            if proof.get("image_id") and proof.get("image_sha256"):
                if "confirmed" in proof:
                    rv.products[k] = replace(rv.products[k], scale=proof["confirmed"])
                if (p.category == "REFRIGERATOR" and p.form == proof.get("registered_form")
                        and proof.get("confirmed_form")):
                    rv.products[k] = replace(rv.products[k], form=proof["confirmed_form"])
            if (proof.get("installation") == "可选移动支架" and proof.get("source")
                    and p.category == "TV" and proof["brand"] == extended["attributes"][k]["brand_name"]):
                rv.mobile_options.add(k)
            if (proof.get("installation") == "壁挂" and proof.get("source") and k in extra
                    and p.category == "WASHER" and p.form in ("滚筒洗烘", "滚筒单洗")
                    and proof["brand"] == extended["attributes"][k]["brand_name"]
                    and not title):
                rv.products[k] = replace(p, form=p.form+"·壁挂")
    return rv, extra


def _support(review, k, options, outside):
    choices = _choices(review, k, options, outside)
    price = review.products[k].price
    nearby = [o for o in choices if (ratio(price, review.products[o.sku].price) or 2) < 2]
    return len(choices), len(nearby)


def _same_heater(a, b):
    return (a.category == b.category == "ELECTRIC_WATER_HEATER" and a.scale == b.scale
            and a.use == b.use == "储水加热" and {a.form, b.form} <= {"单管加热", "双管加热", "三管加热"})


def _better_budget(a, prior, challenger):
    """Review large gaps only when the replacement improves price without changing the purchase."""
    before, after = ratio(a.price, prior.price), ratio(a.price, challenger.price)
    scale = ratio(a.scale, challenger.scale)
    prior_scale = ratio(a.scale, prior.scale)
    closer = scale and prior_scale and scale < prior_scale and scale <= 1.10
    improvement = 1.08 if closer or "待核" in prior.form else 1.20
    tolerance = 1.25 if before and before >= 1.8 else 1.16
    return bool(before and after and before >= 1.5 and after < before / improvement and scale
                and scale <= max(tolerance, prior_scale or 1)
                and (a.form == challenger.form or _same_heater(a, challenger)) and a.use == challenger.use)


def _configurations(review, main, decisions, audit, outside):
    for k, rows in sorted(main.items()):
        before = [r["sku"] for r in rows[:3]]
        changes = peer_configuration.changes(review, k, before, decisions.get(k, {}).get("peer"), outside)
        if changes:
            front = rows[:3]
            for i, case in changes.items():
                j = case["selected"]
                if j != before[i]:
                    front[i] = _replacement(review, k, Match(j, 0, ()), outside)
            rows = main[k] = _resort(review, k, rows, front)
            require(len(rows) <= 10, "配置复核后经营对手超限")
            record = audit.setdefault(k, dict(before=before, reasons=[], shortlist=[]))
            record.update(after=[r["sku"] for r in rows[:3]],
                          configurations={str(i+1): case for i, case in changes.items()})


def _evidence_notes(review, main, audit, outside):
    for k, rows in main.items():
        changes = audit.get(k, {}).get("configurations", {})
        for i, row in enumerate(rows[:3]):
            note = peer_configuration.explain(review, k, row["sku"], changes.get(str(i+1)), outside)
            if note:
                rows[i] = dict(row, comparison_note="。".join(filter(None, [row.get("comparison_note"), note])))


def _annotate(review, main):
    for k, rows in main.items():
        a = review.products[k]
        for i, row in enumerate(rows[:3]):
            j = row["sku"]
            b = review.products[j]
            issue = _issue(a, b)
            if not issue:
                continue
            if a.category == "TV" and a.form != b.form:
                if j in review.mobile_options:
                    if any("支架" in v for v in row.get("limits", ())):
                        continue
                    issue = "只比较可选移动支架的方案，机型均价不代表套装价"
                else:
                    issue = "同尺寸投屏选购，移动需另核支架、安装和整套价格"
            elif a.category == "RANGE_HOOD":
                attrs = review.data["attributes"]
                issue = (f"同为{a.form}，最大静压 {attrs[k].get('max_pressure')} 与 "
                         f"{attrs[j].get('max_pressure')} Pa，登记风量需核同档工况")
            else:
                issue = f"{issue}（{a.form} {a.scale} 对 {b.form} {b.scale}）"
            rows[i] = dict(row, comparison_note=issue)


def review_market(data, board, allowed, decisions, records, overrides):
    """Only replace weak seats. Preserve signed placements and every original commercial edge."""
    review, extra = _extended(data, records, overrides)
    while True:
        trial = dict(main=dict(board["main"]))
        evidence, audit, incomplete = _review(review, extra, trial, allowed, decisions, overrides)
        if incomplete is None:
            board.update(trial)
            return review, evidence, audit
        # A provisional identity with insufficient evidence cannot invalidate
        # previously verified lists. Re-evaluate the complete connected set.
        del extra[incomplete]


def _review(review, extra, board, allowed, decisions, overrides):
    ps = review.products
    main = board["main"]
    evidence, audit = {}, {}
    outside = set(extra)
    options = allowed | outside
    support = {}
    corrected = {k for k, proof in overrides.items() if k in ps and
                 (ps[k].scale == proof.get("confirmed") or ps[k].form == proof.get("confirmed_form"))
                 and ps[k].model == proof["model"] and proof.get("image_sha256")}
    for k in sorted(allowed):
        rows = main[k]
        signed = decisions.get(k, {}).get("peer")
        before = [r["sku"] for r in rows[:3]]
        issues = {i: _issue(ps[k], ps[j]) for i, j in enumerate(before)}
        for i, j in enumerate(before):
            if not issues[i] and (ratio(ps[k].price, ps[j].price) or 0) >= 1.5:
                issues[i] = "存在同用途近价选择时优先比较"
        if ps[k].category == "RANGE_HOOD":
            for i, j in enumerate(before):
                if any(issues.values()) and not _match(review, k, j, outside):
                    issues[i] = issues[i] or "风压差异"
        if k in corrected or corrected.intersection(before):
            issues = {i: issues[i] or "图证更正主规格" for i in range(3)}
        slots = [i for i, reason in issues.items() if reason and before[i] != signed]
        if not slots:
            continue
        if "跨两倍成交价" in issues.values():
            slots = sorted(set(slots) | {i for i, r in enumerate(rows[:3])
                                        if r["selection"] == "补位" and before[i] != signed})
        fixed = [j for i, j in enumerate(before) if i not in slots]
        choices = _choices(review, k, options, outside)
        replacements = _select(review, choices, fixed, len(slots))
        front = list(rows[:3])
        available = [p for p in replacements if p.sku not in before]
        retained = {p.sku for p in replacements if p.sku in before}
        for i in sorted(slots, key=lambda n: issues[n] == "存在同用途近价选择时优先比较"):
            prior = before[i]
            budget_only = issues[i] == "存在同用途近价选择时优先比较"
            if budget_only:
                used = {r["sku"] for r in front}
                best = next((o for o in choices if o.sku not in used
                             and _better_budget(ps[k], ps[prior], ps[o.sku])), None)
                if not best:
                    continue
            else:
                if prior in retained:
                    continue
                if available:
                    best = available[0]
                else:
                    used = {r["sku"] for r in front}
                    best = next((o for o in choices if o.sku not in used), None)
                    if not best:
                        continue
            old = _match(review, k, prior, outside)
            if old and old.score <= best.score + .02 and k not in corrected and not budget_only:
                continue
            price = ratio(ps[k].price, ps[best.sku].price)
            if price and price >= 2 and (ratio(ps[k].price, ps[prior].price) or 1) < 2:
                continue
            if best in available:
                available.remove(best)
            front[i] = _replacement(review, k, best, outside)
        if [r["sku"] for r in front] != before or k in corrected:
            scores = {o.sku: o.score for o in choices}
            order = sorted((front[i] for i in slots), key=lambda r: scores.get(r["sku"], 10))
            for i, row in zip(slots, order):
                front[i] = row
            updated = _resort(review, k, rows, front)
            require(len(updated) <= 10, "Too many retained commercial votes")
            main[k] = updated
        after = [r["sku"] for r in main[k][:3]]
        audit[k] = dict(before=before, after=after, reasons=[issues[i] for i in slots],
                        shortlist=[p.sku for p in choices[:5]])
    _configurations(review, main, decisions, audit, outside)
    # Publish only counterparts actually needed by the approved boards. Complete
    # their own three choices from the same universe, keeping the closure bounded.
    active = {r["sku"] for k in allowed for r in main[k][:3]} & outside
    pending = sorted(active)
    while pending:
        k = pending.pop(0)
        choices = _choices(review, k, allowed | active, outside)
        picks = _select(review, choices, [], 3)
        if len(picks) < 3 or any((ratio(ps[k].price, ps[p.sku].price) or 2) >= 1.5 for p in picks):
            choices = _choices(review, k, options, outside)
            # Compare second-hop options as a set, avoiding a dead end when
            # another candidate can be evaluated in both directions.
            preferred = []
            complete = len(picks) == 3 and all((ratio(ps[k].price, ps[p.sku].price) or 2) < 2 for p in picks)
            for opt in choices:
                j = opt.sku
                if j not in allowed and j not in active:
                    if complete and not any(_better_budget(ps[k], ps[p.sku], ps[j]) for p in picks):
                        continue
                    if j not in support:
                        support[j] = _support(review, j, options, outside)
                    if support[j][0] < 3:
                        continue
                    if support[j][1] < 3:
                        opt = replace(opt, score=opt.score + .65)
                preferred.append(opt)
                if len(preferred) >= 8 and len(_select(review, preferred, [], 3)) == 3:
                    break
            picks = _select(review, sorted(preferred, key=lambda p: (p.score, p.sku)), [], 3)
            for i, current in enumerate(picks):
                used = {o.sku for o in picks}
                alternative = next((o for o in preferred if o.sku not in used and
                                    _better_budget(ps[k], ps[current.sku], ps[o.sku])), None)
                if alternative:
                    picks[i] = alternative
            picks.sort(key=lambda p: (p.score, p.sku))
        if len(picks) < 3:
            return None, None, k
        main[k] = [dict(_replacement(review, k, p, outside), rank=i) for i, p in enumerate(picks, 1)]
        for choice in picks:
            j = choice.sku
            if j in outside and j not in active:
                active.add(j)
                pending.append(j)
        evidence[k] = dict(identity=extra[k][0], source_row=extra[k][1],
                           attributes=review.data["attributes"][k], passages=review.data["passages"][k])
    _annotate(review, main)
    _evidence_notes(review, main, audit, outside)
    inverse = {k: [] for k in main}
    for sku, rows in sorted(main.items()):
        for row in rows:
            inverse[row["sku"]].append(sku)
    board["tracked_by"] = inverse
    for sku, decision in decisions.items():
        require(decision["peer"] in [r["sku"] for r in main[sku][:decision["rank"]]], "Signed position lost")
    review.products = {s: p for s, p in ps.items() if s in main}
    return evidence, audit, None
