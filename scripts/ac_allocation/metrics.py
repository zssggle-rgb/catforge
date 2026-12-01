"""Only compare claims with an identifiable, like-for-like metric and source."""

import re

APF = re.compile(
    r"(?i)(?:APF(?:值|能效比|能效值)?(?:为|达|高达|[:：])?\s*(\d[.．]\d{1,3})|(\d[.．]\d{1,3})\s*APF\b)"
)
WARRANTY = re.compile(
    r"整机(?:享)?(\d{1,2}|十|八|六|五)年包修|(\d{1,2}|十|八|六|五)年整机包修"
)
STANDARD = re.compile(r"GB\s*/?\s*T?\s*\d{4,6}(?:[.－-]\d+)*", re.I)
MODE_METRICS = {
    "睡眠档室内机声压级": re.compile(
        r"睡眠档.{0,10}室内机声压级.{0,5}?(\d{2}(?:\.\d+)?)\s*(?:dB\s*\(A\)|分贝\s*\(A\))",
        re.I,
    ),
    "睡眠档新风量": re.compile(
        r"睡眠档.{0,6}新风量.{0,6}?(\d+(?:\.\d+)?)\s*m[³3]/h", re.I
    ),
    "颗粒物CADR": re.compile(r"颗粒物\s*CADR.{0,6}?(\d+(?:\.\d+)?)\s*m[³3]/h", re.I),
}


def metrics(params, raw, mixed):
    out = {}
    declared = {}
    if not mixed:
        fields = [
            "核心定位",
            "差异化定位",
            *(f"商详TOP{i}" for i in range(1, 6)),
            *(f"其余卖点槽位{i}" for i in range(9, 14)),
        ]
        for slot, field in zip([1, 2, *range(4, 14)], fields):
            for sentence in re.split(
                r"[。；;！？\n]", raw[field + "标题"] + "。" + raw[field + "说明"]
            ):
                if re.search(
                    r"系列|部分型号|竞品|友商|行业平均|可选|至高|最高可达|相比|选配",
                    sentence,
                ):
                    continue
                standard = STANDARD.search(sentence)
                if standard:
                    for label, pattern in MODE_METRICS.items():
                        m = pattern.search(sentence)
                        if m and float(m[1]) > 0:
                            metric = (
                                label + "@" + re.sub(r"\s+", "", standard[0]).upper()
                            )
                            declared.setdefault(metric, {}).setdefault(
                                float(m[1]),
                                f"model_point_comparison:{raw['原表行ID']}:slot{slot}",
                            )
                for name, pattern in (("APF", APF), ("整机包修年数", WARRANTY)):
                    for match in pattern.finditer(sentence):
                        value = next(x for x in match.groups() if x)
                        value = {"十": "10", "八": "8", "六": "6", "五": "5"}.get(
                            value, value
                        )
                        number = float(value.replace("．", "."))
                        if name == "APF" and not 2 <= number <= 8:
                            continue
                        declared.setdefault(name, {}).setdefault(
                            number,
                            f"model_point_comparison:{raw['原表行ID']}:slot{slot}",
                        )
    # Conflicting values within one model do not establish an advantage.
    for name, values in declared.items():
        if len(values) == 1:
            out[name] = next(iter(values.items()))
    if params["energy_level"] in ("新一级", "新二级", "新三级"):
        out["新能效等级"] = (
            3 - ("新一级", "新二级", "新三级").index(params["energy_level"]),
            f"kt_dim:{params['model_code']}:energy_level",
        )
    if params["temperature"] == "冷暖":
        for field, name in (("conpacity", "额定制冷量W"), ("hot_value", "额定制热量W")):
            if str(params[field]).isdigit() and int(params[field]) > 0:
                out[name] = (
                    int(params[field]),
                    f"kt_dim:{params['model_code']}:{field}",
                )
    return out


def feature_vote(field, focal, rival):
    """Return peer advantage and an audit trail; None means not comparable."""
    if field in ("S02", "S03/S04/S05", "S10", "S11/S12/S13/S14"):
        axes = ["APF", "新能效等级"]
    elif field == "S15":
        axes = ["额定制冷量W", "额定制热量W"]
    else:
        axes = []
    shared = set(focal.groups[field]) & set(rival.groups[field])
    if shared == {"S05"}:
        axes = []
    if "S05" in shared:
        axes = [*axes, "整机包修年数"]
    mode_prefix = {
        "S06/S07": "睡眠档室内机声压级@",
        "S16": "睡眠档新风量@",
        "S17": "颗粒物CADR@",
    }.get(field)
    if mode_prefix:
        axes = sorted(
            k
            for k in focal.metrics.keys() & rival.metrics.keys()
            if k.startswith(mode_prefix)
        )
    if not axes:
        return None, []
    details = []
    votes = []
    for axis in axes:
        if axis not in focal.metrics or axis not in rival.metrics:
            continue
        if axis == "新能效等级" and any(d["metric"] == "APF" for d in details):
            continue
        a, source_a = focal.metrics[axis]
        b, source_b = rival.metrics[axis]
        tolerance = 1.05 if axis in ("APF", "额定制冷量W", "额定制热量W") else 1
        direction = int(b > a and b / a >= tolerance) - int(
            a > b and a / b >= tolerance
        )
        if axis.startswith("睡眠档室内机声压级@"):
            direction = -direction
        votes.append(direction)
        details.append(
            dict(
                metric=axis,
                focal=a,
                peer=b,
                focal_source=source_a,
                peer_source=source_b,
            )
        )
    if (
        not votes
        or (field == "S15" and len(details) != 2)
        or (1 in votes and -1 in votes)
    ):
        return None, details
    return (1 if 1 in votes else -1 if -1 in votes else 0), details
