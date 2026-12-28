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
    # Different targets are separate results. Conditions only narrow a result.
    targets: tuple[tuple[str, str], ...] = ()
    exclude: str = ""


INDOOR_UNIT = r"内机|机内|空调内部|蒸发器|内置换热器"
MACHINES = (("内外机", "内外机"), ("内机", INDOOR_UNIT), ("外机", r"(?<!内)外机|冷凝器"))
COMPARTMENTS = (
    ("制冰系统", r"制冰|冰路|冰块|储冰"), ("饮水系统", r"饮水|饮用水"),
    ("冷藏室", r"冷藏室|冷藏区"), ("冷冻室", r"冷冻室|冷冻区"), ("全箱", r"全箱|整箱"),
)
HYGIENE = MACHINES + COMPARTMENTS + (
    ("室内空气", r"空气|室内环境|房间"), ("滤网", r"滤网|过滤网"), ("油网", "油网"),
    ("洗衣筒", r"洗衣[筒桶]|内[筒桶]|[筒桶]壁|[筒桶]自洁"), ("衣物", r"衣物|衣服|织物"),
    ("门封", r"门封|胶圈"), ("内胆", "内胆"), ("水路", r"(?<!制冰)(?<!饮水)水路|管路"),
)
AIR_CLEANING = r"(?:净化|清洁|清洗)(?:室内|房间|屋内)?空气|空气(?:净化|清洁)|室内净化"
REMINDER = re.compile(r"(?:提醒|提示).{0,7}?(?:清洁|清洗|自洁|洗网|洗筒)|"
                      r"(?:自动|一键)?(?:自?清洁|清洗|自洁|洗网|洗筒)(?:功能|周期|到期)?(?:提示|提醒)")
AUTO_TRIGGER = r"自动(?:启动|开启|触发|进入).{0,5}(?:清洗|清洁|自洁)|无需(?:手动)?启动清洁"
EXECUTION = (r"自清洁|自洁|自动清洁|自动清洗|自旋洗|自动洗净|一键甩离|"
             r"一键(?:启动)?(?:清洗|清洁)|" + AUTO_TRIGGER)
NO_DISASSEMBLY = r"(?:免|无[须需]|不用|不必)(?:手动)?拆(?:机|洗|卸)|不洗芯"
RELAY = r"接力洗|接续|续接|接着洗|两次洗浴|下一人|下一个人|二次加热|再加热"
MORE = r"更多|更大|增加|提升|增大|翻倍|充足|大(?!于|约)"


COMMON = (
    Facet("低噪运行", r"低噪|噪音.{0,4}低|降噪|安静运行|静音运行|运行.{0,4}静音|轻音运行|平稳静音",
          targets=MACHINES, conditions=(("夜间", "夜间|夜晚|睡眠模式"),)),
    Facet("远程操控", r"远程.{0,5}(?:控制|操控|智控|开关|调节)"),
    Facet("减少耗电", r"省电|减少耗电|降低能耗|耗电量降低"),
    Facet("避免细菌滋生", r"抑菌|抗菌|防止细菌滋生|抑制细菌", targets=HYGIENE),
    Facet("去除细菌", r"除菌|杀菌|灭菌|去除细菌", targets=HYGIENE),
    Facet("免改柜安装", r"免改橱?柜|不改橱?柜|无需改.{0,2}柜|不用改柜"),
    Facet("与橱柜齐平", r"齐平|平嵌|上平橱柜|平齐|不凸出|不突出", r"橱|柜|嵌|安装",
          conditions=(("含管路", "含管|含水管|含背管"), ("含门体", "含门体|含门板"))),
    Facet("减少安装进深", r"(?:安装后?|嵌入后?)(?:总)?(?:深度?|进深|厚度).{0,4}(?:更小|更浅|更薄|减少|缩短)|"
                      r"(?:减少|缩短|节省)安装(?:总)?(?:深度?|进深|厚度)"),
    Facet("机身更薄", r"薄机身|机身(?:更薄|超薄|纤薄|轻薄)|机身(?:深度|厚度).{0,4}(?:更小|更浅|减少)"),
    Facet("减少表面沾污", r"防油抗污|防油污|不易沾油|抗指纹|不留指纹|防指纹", r"面板|玻璃|表面",
          conditions=(("油污", "防油|不易沾油"), ("指纹", "指纹"))),
    Facet("表面容易擦拭", r"轻擦|一擦|容易擦|易擦洗", r"面板|玻璃|表面|一擦即净"),
    Facet("擦后无痕", r"不留(?:水|擦拭)?痕|擦后无痕", r"擦|清洁"),
)
AUTO_CLEAN = Facet("自动清洗", EXECUTION, targets=HYGIENE, exclude=AIR_CLEANING)
# Keep the machine's action in operations even when two methods serve the same result.
AC_CLEAN = Facet("保持洁净", rf"{EXECUTION}|(?:{INDOOR_UNIT})(?:清洁|清洗|洁净)|清洁蒸发器",
                 targets=HYGIENE, exclude=AIR_CLEANING)
HOOD = (
    Facet("内部日常免拆洗", NO_DISASSEMBLY, indirect=r"内部自动清洁|蒸汽自清洁|自旋洗",
          exclude=r"油网|油杯|面板"),
    Facet("油网免拆洗", NO_DISASSEMBLY, r"油网"),
    Facet("长期保持吸力", r"吸力.{0,6}(?:持久|如新|不衰减)|(?:持久|长期|长效).{0,8}(?:大吸力|保持吸力)"),
    Facet("高峰或阻力下顺畅排烟", r"排烟(?:顺畅|畅通)|畅通排烟|顺畅排烟|畅排|强排|排烟通畅|突破公共烟道阻力",
          r"高峰|烟道|高低楼|低楼层|高层住宅|阻力", clarify=True,
          conditions=(("高峰", "高峰"), ("烟道阻力", "烟道阻力|烟道压力|高阻力"), ("低楼层", "低楼层|低楼住户"))),
    Facet("防止倒灌", r"不倒灌|防(?:止)?(?:公共烟道|油烟|烟道)?倒灌|避免倒灌|防止油烟倒流"),
    Facet("快速吸走浓烟", r"快速吸走|秒吸浓烟|瞬吸爆炒|瞬吸浓烟|强劲瞬吸|快速吸净"),
    Facet("不挡视线", r"不(?:遮)?挡视[线野]|视[线野]无遮挡|不遮挡视野"),
    Facet("不碰头", r"不碰头|不撞头|避免碰头|防碰头|不磕头"),
    Facet("油烟不扑脸", r"不过脸|不扑[脸面]|不近身|(?:防止|减少|阻隔|避免).{0,10}(?:扑[脸面]|上脸)"),
    Facet("减少油烟逃逸", r"防(?:止)?(?:油烟)?逃逸|减少(?:油烟)?逃逸|不外溢|不跑烟|不逃逸|防跑烟|防外溢"),
    Facet("自动调节排烟强度", r"自动.{0,9}(?:调节|调压|调风|增压)|智能调压", r"风速|风量|风压|烟道|自动调风",
          conditions=(("烟道阻力", r"烟道(?:压力|阻力)"), ("油烟变化", r"油烟(?:大小|浓度|变化|量)|烟感|烟雾传感"),
                      ("灶具火力", r"火力")), clarify=True),
    Facet("重油污洗净", r"解决.{0,5}重油污|清洁重油污|洗净重油污"),
    Facet("少倒油杯", r"减少.{0,6}(?:倾倒|倒油)|少倒油", r"油杯|倒油"),
    Facet("烟灶开关联动", r"点火自动开机|开火即启|点火自动启动|熄火延时关机"),
    Facet("自动净化空气", r"自动净化|自动换气|自动净烟除味", r"空气|有害气体|异味|甲醛|PM2.5"),
    Facet("挥手免触控", r"挥手|手势操控"),
    Facet("容纳高锅具", r"容纳.{0,5}蒸锅|兼容.{0,7}蒸锅"),
)
# Only literal, directional outcomes. New or compound claims retain their
# graph axes as a separate level of comparison when there is no safe split.
STORAGE = (
    Facet("免手动除霜", "无霜|免(?:手动)?除霜|无需手动除霜"),
    Facet("冷藏冷冻切换", "冷藏冷冻.{0,4}切换|切换冷藏|冷藏冷冻自由转换|冷冻冷藏随心换"),
    Facet("快速冻透", "速冻|快速冷冻|快速冻透|快速深冷|急冻"),
    Facet("减少异味", "净味|去除异味|除味|减少异味|祛味", targets=COMPARTMENTS),
    Facet("分区存放", "分区(?:存|收纳)|生熟分开|分区储存"),
    Facet("方便取放", "方便取放|便捷存取|取放方便|轻松取放", targets=COMPARTMENTS),
    Facet("小角度开门取物", r"(?:取出|拉出|抽出|抽拉).{0,5}抽屉|抽屉.{0,6}(?:取出|拉出|抽出|抽拉)|开门取物",
          r"90\s*(?:°|度)|小角度|直角开门", conditions=(("整屉取出", "整屉|整个抽屉|完整取出"),)),
    Facet("大量储冰", r"(?:大容量|大量|海量|更多|加大|增加|提升).{0,3}(?:储冰|存冰)|"
                  rf"(?:储冰|存冰)(?:盒|仓|量|容量|空间)?(?:更)?(?:{MORE})"),
    Facet("快速出冰", r"(?:快|快速|极速|即刻|即时|瞬间|随时)(?:取冰|出冰)|出冰(?:速度)?(?:更快|快|迅速|加快)"),
    Facet("快速制冰", r"(?:快速|速|极速|急速)制冰|制冰(?:快|迅速)"),
)
OTHER = {
    "REFRIGERATOR": STORAGE + (Facet("减少串味", "不串味|避免串味|防串味", targets=COMPARTMENTS),
                     Facet("果蔬保湿", "保湿|锁水", "果蔬|蔬菜")),
    "WASHER": (Facet("自动投放洗涤剂", r"(?:自动|智能)(?:定量|精准)?(?:投放|添加)", "洗涤剂|洗衣液"),
               Facet("自动投放柔顺剂", r"(?:自动|智能)(?:定量|精准)?(?:投放|添加)", "柔顺剂|柔软剂"),
               Facet("减少分批洗涤", "减少分批|不用分批|无需分批"),
               Facet("分筒洗护", "分筒洗|分区洗|多筒分洗"),
               Facet("多筒同时洗涤", "多.{0,2}筒同时|多筒同洗|同时洗涤", "多筒|双筒|三筒|多个筒"),
               Facet("去除螨虫", "除螨|去除螨虫|减少螨虫"),
               Facet("减少衣物磨损", "减少.{0,4}磨损|降低磨损|减少衣物磨损"),
               Facet("减少衣物缠绕", "防缠绕|不缠绕|减少缠绕"), Facet("减少褶皱", "防皱|减少褶皱|除皱")),
    "TV": (Facet("减少反光", r"[防抗]眩|[防抗]反[光射]|低反(?!应|差|馈|响)|减反(?:射|屏|光)|"
                         r"(?:降低|减少|抑制|削弱|减轻).{0,6}(?:反光|反射|眩光|倒影)|反射率低",
                 conditions=(("强光", "强光|明亮环境|阳光直射"), ("侧视", "侧看|侧视|侧面观看"))),
           Facet("连续语音对话", "连续对话|连续语音|多轮对话"),
           Facet("沉浸式音效", "沉浸式.{0,6}音效|影院音效|环绕声"),
           Facet("运动画面流畅", "流畅|减少.{0,6}拖影|不卡顿|防拖影|无拖影", "运动画面|体育|高速画面")),
    "AC": (Facet("避免冷风直吹", "防直吹|不直吹|无直吹"), Facet("快速制冷", "速冷|快速制冷|急速制冷"),
           Facet("净化室内空气", AIR_CLEANING + r"|净化室内环境|过滤空气|去除甲醛|除甲醛",
                 conditions=(("甲醛", "甲醛"), ("颗粒物", r"颗粒物|PM2\.5"), ("异味", "异味"))),
           Facet("引入新风", "引入新风|新风换气|引入室外空气|引入新鲜空气"),
           Facet("外机防锈", "防锈|不易生锈|抗锈蚀", "外机|室外机"),
           Facet("快速制热", "速热|快速制热|急速制热")),
    "FREEZER": STORAGE + (Facet("断电保冷", "保冷|保温|锁冷|保持低温|延缓解冻", "断电|停电"),),
    "ELECTRIC_WATER_HEATER": (Facet("出水温度稳定", "恒温|不忽冷忽热", "出水|洗浴|水温"),
                              Facet("无需更换镁棒", "免换镁棒|无需更换镁棒|镁棒免更换"),
                              Facet("多人连续洗浴", "连续洗浴|接力畅洗|多人连洗|全家接力|多人连续洗"),
                              Facet("增加热水供应量", rf"(?:热水量|供水量|出水量|热水供应量)(?:显著|大幅)?(?:{MORE})|"
                                                  r"(?:提升|增加|加大|更多|大)(?:热水量|供水量|出水量|热水供应量)"),
                              Facet("延长持续供水时间", r"(?:连续供水|持续供水|持续出水)(?:时间|时长)?(?:更长|延长|持久)"),
                              Facet("缩短续接等待", r"缩短.{0,7}(?:时间|间隔|等待)|减少等待|无需等|不用等|免等|零等待|不等待|"
                                                r"(?:等待|间隔|续接|接续)(?:时间)?(?:更|缩)?短|(?:续接|接续)更快|"
                                                r"快速(?:续接|接续|再加热)", RELAY),
                              Facet("缩短加热等待", r"快速加热|快速升温|即开即洗|速热|不用等|即开即热|缩短.{0,4}加热等待",
                                    exclude=RELAY)),
}


def vocabulary(category):
    cleaning = AC_CLEAN if category == "AC" else AUTO_CLEAN
    return COMMON + (cleaning,) + (HOOD if category == "RANGE_HOOD" else OTHER.get(category, ()))


# A number identifies what was measured, never which product performs better.
DEPTH = (("安装总深", r"安装(?:后|所需)?(?:总)?(?:深|厚|进深)|含管.{0,4}(?:深|厚)"),
         ("机身深度", r"(?:机身|整机|箱体)(?:净)?(?:深|厚)|裸机(?:深|厚)"),
         ("柜位深度", r"(?:橱柜|柜体|柜位|预留)(?:深|进深)"))
ICE = (("储冰量", r"储冰|存冰"), ("出冰", r"出冰|取冰"), ("制冰", "制冰"))
MEASURES = {
    "REFRIGERATOR": ICE,
    "FREEZER": ICE,
    "ELECTRIC_WATER_HEATER": (("热水供应量", "供水量|热水量|出水量|热水供应量"),
                              ("续接时间", RELAY), ("连续供水时长", "连续供水|持续出水|持续供水")),
}

OPERATIONS = (
    ("手动触发", r"(?:一键|按键|手动(?=开启|启动|触发))(?:开启|启动|触发)?"
               r"(?:内部|筒|蒸汽|高温|自动|自旋){0,3}(?:清洗|清洁|自清洁|自洁|甩离|洗(?!衣))"),
    ("自动触发", AUTO_TRIGGER),
    ("机器执行", EXECUTION),
    ("无需拆机", NO_DISASSEMBLY),
    ("减少倾倒", r"减少.{0,6}倾倒|减少倒油|少倒油"),
)

DENIAL = re.compile(r"无法|并非|不支持|不具备|不能|未实现|未配备|不提供|未支持|有待|待确认|待核|"
                    r"未说明|未确认|没有配备|是否|能否|可否|竞品|普通机|其他机型|[？?]")


def clauses(text):
    """Never join across a denial, question or competitor quotation."""
    parts = re.split(r"[，,。；;、\n｜|]|并且|同时支持|并(?=净化|自动|支持|具备|清洁)", text)
    return tuple(part.strip() for part in parts if part.strip() and not DENIAL.search(part))


def hit(pattern, text):
    return any(re.search(pattern, part) for part in clauses(text))


def assertions(text):
    return tuple(REMINDER.sub(" ", part) for part in clauses(text))


def qualifier(pattern, part):
    """A neighbouring assertion (e.g. a power outage alarm) is not a condition."""
    return re.search(pattern, part) and (
        re.fullmatch(rf"(?:在|当|适用|用于)?(?:{pattern})(?:下|时|后|模式|环境下|情况下)?", part)
        or re.match(r"根据|随|监测|检测|感知|识别|响应", part))


def operations(text):
    for part in clauses(text):
        if REMINDER.search(part):
            yield "提示清洗"
            part = REMINDER.sub(" ", part)
        if re.search(AIR_CLEANING, part):
            continue
        for label, pattern in OPERATIONS:
            if re.search(pattern, part):
                yield label
