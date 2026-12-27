"""Result vocabulary for graph reasons. Patterns never infer absence or willingness to pay."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Facet:
    label: str
    result: str
    context: str = ""
    indirect: str = ""
    conditions: tuple[tuple[str, str], ...] = ()
    # A retained graph reason may clarify a short quotation. Do not use that
    # exception for a disputed reason, a number or a durability conclusion.
    clarify: bool = False


COMMON = (
    Facet("低噪运行", r"低噪|噪音.{0,4}低|降噪|安静运行|静音运行|运行.{0,4}静音"),
    Facet("远程操控", r"远程.{0,5}(?:控制|操控|智控|开关|调节)"),
    Facet("减少耗电", r"省电|减少耗电|降低能耗|耗电量降低"),
    Facet("避免细菌滋生", r"抑菌|抗菌|防止细菌滋生|抑制细菌"),
    Facet("免改柜安装", r"免改橱?柜|无需改.{0,2}柜|不用改柜"),
    Facet("与橱柜齐平", r"齐平|平嵌|上平橱柜|平齐|不凸出", r"橱|柜|嵌|安装"),
    Facet("减少表面沾污", r"防油抗污|防油污|不易沾油|抗指纹|不留指纹|防指纹", r"面板|玻璃|表面",
          conditions=(("油污", "防油|不易沾油"), ("指纹", "指纹"))),
    Facet("表面容易擦拭", r"轻擦|一擦|容易擦|易擦洗", r"面板|玻璃|表面"),
    Facet("擦后无痕", r"不留(?:水|擦拭)?痕|擦后无痕", r"擦|清洁"),
    Facet("自动清洗", r"自清洁|自动清洁|自动清洗|自旋洗|自动洗净"),
)
HOOD = (
    Facet("内部日常免拆洗", r"免拆(?:机|洗)|无[须需]拆(?:机|洗|卸)|不用拆洗|不洗芯",
          indirect=r"内部自动清洁|蒸汽自清洁|自旋洗", clarify=True),
    Facet("长期保持吸力", r"吸力.{0,6}(?:持久|如新|不衰减)|(?:持久|长期|长效).{0,8}(?:大吸力|保持吸力)"),
    Facet("高峰或阻力下顺畅排烟", r"排烟(?:顺畅|畅通)|畅通排烟|顺畅排烟|畅排|强排|排烟通畅|突破公共烟道阻力",
          r"高峰|烟道|高低楼|低楼层|高层住宅|阻力", clarify=True),
    Facet("防止倒灌", r"不倒灌|防(?:止)?倒灌|避免倒灌|防止油烟倒流"),
    Facet("不挡视线", r"不(?:遮)?挡视[线野]|视[线野]无遮挡|不遮挡视野"),
    Facet("不碰头", r"不碰头|不撞头|避免碰头|防碰头|不磕头"),
    Facet("油烟不扑脸", r"不过脸|不扑[脸面]|不近身|(?:防止|减少|阻隔).{0,10}扑[脸面]"),
    Facet("减少油烟逃逸", r"防(?:止)?(?:油烟)?逃逸|减少(?:油烟)?逃逸|不外溢|不跑烟|不逃逸|防跑烟|防外溢"),
    Facet("自动调节排烟强度", r"自动.{0,9}(?:调节|调压|调风|增压)|智能调压", r"风速|风量|风压|烟道|自动调风",
          conditions=(("烟道阻力", r"烟道(?:压力|阻力)"), ("油烟变化", r"油烟(?:大小|浓度|变化|量)|烟感|烟雾传感"),
                      ("灶具火力", r"火力")), clarify=True),
    Facet("重油污洗净", r"解决.{0,5}重油污|清洁重油污|洗净重油污"),
    Facet("少倒油杯", r"减少.{0,6}(?:倾倒|倒油)|少倒油"),
    Facet("烟灶开关联动", r"点火自动开机|开火即启|点火自动启动|熄火延时关机"),
    Facet("自动净化空气", r"自动净化|自动换气|自动净烟除味", r"空气|有害气体|异味|甲醛|PM2.5"),
    Facet("挥手免触控", r"挥手|手势操控"),
    Facet("容纳高锅具", r"容纳.{0,5}蒸锅|兼容.{0,7}蒸锅"),
)
# Only literal, directional outcomes. New or compound claims retain their
# graph axes as a separate level of comparison when there is no safe split.
OTHER = {
    "REFRIGERATOR": (Facet("减少串味", "不串味|避免串味|防串味"), Facet("减少结霜", "无霜|免除霜"),
                     Facet("果蔬保湿", "保湿|锁水", "果蔬|蔬菜")),
    "WASHER": (Facet("自动投放洗涤剂", "自动投放", "洗涤剂|洗衣液"),
               Facet("减少衣物缠绕", "防缠绕|不缠绕|减少缠绕"), Facet("减少褶皱", "防皱|减少褶皱|除皱")),
    "TV": (Facet("减少反光", "抗反光|防眩光|低反射|减少反光"),
           Facet("运动画面流畅", "流畅|减少拖影|不卡顿", "运动画面|体育|高速画面")),
    "AC": (Facet("避免冷风直吹", "防直吹|不直吹|无直吹"), Facet("快速制冷", "速冷|快速制冷|急速制冷"),
           Facet("快速制热", "速热|快速制热|急速制热")),
    "FREEZER": (Facet("减少结霜", "无霜|免除霜|减霜"), Facet("断电保冷", "保冷|保温", "断电|停电")),
    "ELECTRIC_WATER_HEATER": (Facet("出水温度稳定", "恒温|不忽冷忽热", "出水|洗浴|水温"),
                              Facet("缩短加热等待", "快速加热|速热|不用等|即开即热")),
}


def vocabulary(category):
    return COMMON + (HOOD if category == "RANGE_HOOD" else OTHER.get(category, ()))


def hit(pattern, text):
    """Exclude local denials, questions and quoted competitor promises."""
    for part in re.split(r"[，。；、\n]", text):
        if re.search(r"无法|并非|不支持|不具备|不能|未实现|有待|是否|能否|竞品|普通机|[？?]", part):
            continue
        if re.search(pattern, part):
            return True
    return False
