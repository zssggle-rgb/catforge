"""Translate confirmed product attributes to comparable buying uses for the trial."""
from dataclasses import dataclass
import re

from intake import require


@dataclass(frozen=True)
class Fit:
    use: str
    form: str
    flags: tuple[str, ...] = ()


def buying_use(category: str, attrs: dict, scale: float | None, positioning: str,
               model: str = "") -> Fit:
    """Positioning must exclude claims quarantined by the active specification review."""
    kind = attrs.get("prod_class") or ""
    if category == "AC":
        use = {"挂式": "壁挂空调", "柜式": "立柜空调"}.get(attrs.get("if_sus"))
        return Fit(use or "", attrs.get("temperature") or "")
    if category == "TV":
        mobile = re.search("可移动|闺蜜机|万向轮|随心屏|移动底座|移动(智慧|智能|影音|电视|屏)|自由移动", positioning)
        if mobile and scale and scale < 43:
            return Fit("小尺寸移动屏", "移动")
        return Fit("大屏显示" if scale and scale >= 43 else "小屏电视",
                   "移动" if mobile else "电视", ("核移动底座与旋转",) if mobile else ())
    if category == "WASHER":
        drum = attrs.get("washing_type") or kind
        if drum in ("双缸", "单缸"):
            return Fit(drum + "洗衣", drum)
        dry = attrs.get("drying")
        conflict = dry == "无" and re.search("洗烘一体|热烘干", positioning)
        mode = "滚筒" if "滚筒" in drum else drum
        small = scale is not None and scale <= 5
        if small:
            use = "微型专洗" if scale <= 1.6 else "小件洗护"
        else:
            use = mode + "家庭洗衣"
        if conflict:
            return Fit(use, mode + "·烘干待核", ("烘干登记与宣传不一致",))
        form = mode + {"有": "洗烘", "无": "单洗"}.get(dry, "·烘干未知")
        if re.search("壁挂|挂墙", positioning):
            form += "·壁挂"
        if (re.search("双筒|双滚筒|双子|三筒|四筒|洗护套装|洗烘套装", positioning)
                or re.search(r"/[A-Z]{1,5}\d", model.upper())):
            form += "·多筒或组合"
        return Fit(use, form)
    if category == "REFRIGERATOR":
        return Fit("家用冰箱", kind)
    if category == "FREEZER":
        if kind in ("小冷冻柜", "大冷冻柜"):
            return Fit("家用卧式冷冻", "卧式")
        if kind in ("双温柜", "大冷冻小冷藏"):
            return Fit("双温分储", kind)
        return Fit(kind, kind)
    if category == "RANGE_HOOD":
        style = attrs.get("product_style") or ""
        return Fit(style + "吸油烟" if style else "", style)
    require(category == "ELECTRIC_WATER_HEATER", "未知品类")
    return Fit("储水加热", attrs.get("heating_method") or "")
