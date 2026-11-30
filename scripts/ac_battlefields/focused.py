"""Evaluate explicit positioning for sleep, draft protection and home controls."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import positioning as base

CODES = ("S07", "S08", "S18")
POSITION, SECOND, FEATURE, UNKNOWN, OUTSIDE, NO = (
    "定位或目标客群直接支持",
    "具体场景兼顾",
    "仅有功能宣传",
    "待核",
    "范围外",
    "未发现",
)
RANK = {name: i for i, name in enumerate((OUTSIDE, NO, UNKNOWN, FEATURE, SECOND, POSITION))}

SLEEP = (
    r"睡眠|睡觉|安睡|舒睡|熟睡|安眠|好眠|好梦|护眠|助眠|不扰眠|智眠|深睡|入睡|睡梦|睡房|卧室.{0,7}(静|眠|夜)"
)
NIGHT = r"轻音|静音|低噪|降噪|静谧|分贝|dB|噪[音声]|安静|调温|控温|温度|曲线|感温|调节.{0,5}温|熄屏|关灯|光感|光音|亮度|蜂鸣|减光|风速|风声|柔风|直吹|分龄|体质"
OUTDOOR = r"外机|室外机|室外噪|化霜|除霜|融霜"
SLEEP_TITLE = r"睡眠|安睡|安眠|好眠|助眠|智眠|舒睡|护眠|不扰眠|睡梦"
DRAFT = (
    r"防直吹|不直吹|避.{0,3}直吹|不吹头|不吹人|避人|绕人|无风感|柔风|软风|避吹|轻柔.{0,3}送风|微孔.{0,5}散风"
)
WIND_USER = r"怕.{0,4}(直吹|吹风|冷风)|对.{0,5}(直吹|风感|冷风).{0,4}敏感|风敏|防直吹|无风感|柔风|软风|不直吹|避免直吹|怕风|惧风"
WIND_PERSON = r"老人|小孩|婴童|宝宝|幼儿|儿童|老幼|长辈|孕妇|孕婴|母婴|近身|床头|床边|久坐|沙发|受凉|着凉|不吹头|不吹人|直吹.{0,3}(人|身体)|风避人|避人|避开人体|避开人|绕人|怕风|怕直吹|风敏"
CONTROL = (
    r"(?:APP|手机|智家|智联|小程序).{0,12}(?:远程(?:智)?(?:控制?|操控)|开关机|调温|调风|控制空调)|"
    r"远程.{0,6}(?:开关机|启停|开机|关机|调节温度|调温|预约开机)|"
    r"(?:语音|声控|语控|音箱|小爱|小度).{0,9}(?:控制|操控|调温|调风|控温|开机|开关|关机|预约空调|交互)|"
    r"(?:离线|方言).{0,4}语音|语音.{0,6}(?:免唤醒|方言|多轮对话)|"
    r"(?:离家|离房|人离|无人|离开|到家).{0,6}(?:自动|感应).{0,6}(?:关|开|调温|控温)|"
    r"宠物.{0,8}(?:托管|控温|降温模式)|(?:温度|高温).{0,8}自动.{0,7}(?:为宠物|宠物)|"
    r"全屋.{0,6}(?:智能|家电|设备).{0,3}(?:联动|联控)|(?:音箱|门锁|传感器).{0,6}联动"
)
SMART_USER = (
    r"智能家居|全屋智能|智能联动|一家.{0,4}联动|智能交互|语音|免手|方言|远程|托管|离家.{0,6}(?:控温|看护)"
)
SMART_SCENE = r"回家前|到家前|到家即|忘关机|无需.{0,4}遥控器|提前.{0,6}(?:开机|开空调|制冷|制热)|下班.{0,6}(?:前|回家)|离家|离房|无人|人离|人走|外出|断网|未联网|无网络|离线|方言|免手|免唤醒|双手|老人|长辈|不便.{0,4}操作|宠物|出门|异地|(?:全屋场景|门锁|人.车.家).{0,4}联动"
BUSINESS = r"集控|集群|工程|楼宇|集中管理|统一管理|第三方控制器"
HOME = r"家庭|家用|客厅|卧室|家居|家电|家人|住宅|居家|回家|宠物|全屋|家装"


def has(pattern, value):
    return re.search(pattern, value, re.I) is not None


@dataclass(frozen=True)
class Finding:
    level: str
    reason: str
    evidence: str = ""
    quote: str = ""


def strongest(items):
    return max(items, key=lambda x: RANK[x.level]) if items else Finding(NO, "未见对应的卖点")


def control_proof(text):
    return has(CONTROL, text) or has(
        r"远程(?:互联与?)?(?:操控|智控|控制|开关|关闭|集控|遥控空调|提前开启|控温)|语音(?:AI)?智控|声控空调|即说即控|"
        r"多方言识别|方言识别.{0,8}离线|无人.{0,20}自动.{0,5}(?:关机|节能)|"
        r"(?:全屋场景|门锁|人[-、]?车[-、]?家).{0,5}联动|车机.{0,15}控制空调",
        text,
    )


def wind_scene(text):
    clauses = [s for s in re.split(r"[，,。；;]", text) if s]
    for i, clause in enumerate(clauses):
        if not has(WIND_PERSON, clause):
            continue
        if has(DRAFT, clause) or has(
            r"不吹人|不吹头|避人|避开人体|风避人|冷风直吹.{0,4}(身体|人|受凉|着凉)", clause
        ):
            return True
        if (
            i
            and has(DRAFT, clauses[i - 1])
            and has(r"适合|尤其适|避免|以免|防止|呵护|不用担心", clause)
            and not has(r"净化|除菌|操控|童锁|易操作", clause)
        ):
            return True
    return False


def grade(slot, phrase, specific_user, strong_title, scenario, user_id):
    title_leads = slot.n in (1, 2, 4) and strong_title
    if scenario and (specific_user or title_leads):
        return Finding(
            POSITION,
            "目标客群明确提出本项诉求" if specific_user else "靠前标题突出该购买理由",
            slot.eid + (" + " + user_id if specific_user else ""),
            phrase,
        )
    if scenario:
        return Finding(SECOND, "本款宣传将功能与具体使用情境相连", slot.eid, phrase)
    return Finding(FEATURE, "有功能宣传，缺少对应的具体购买情境", slot.eid, phrase)


def inspect_sku(sku, profile, conf):
    if sku.mixed_claims:
        return Finding(UNKNOWN, "同型号商详混用")
    code = profile.code
    user_slot = sku.slots[2]
    user = user_slot.title + " " + user_slot.body
    interest = {"S07": SLEEP, "S08": WIND_USER, "S18": SMART_USER}[code]
    specific_user = has(interest, user)
    household = has(HOME, user + " " + sku.slots[0].body)
    explicit_bedroom = any(has(r"卧室|睡房|主卧", s.title + s.body) for s in sku.slots)
    routes = [conf["routes"][k] for k in profile.routes]
    findings = []
    for slot in sku.slots:
        if slot.n == 3 or not any(slot.topics.intersection(r["topics"]) for r in routes):
            continue
        # 以同一项宣传为范围。按标点拆句，再允许小标题为紧随其后的说明补出主语。
        title = slot.title
        for segment in [title, *base.excerpts(slot.body)]:
            if not segment or base.EXCLUDE_OPTION.search(segment):
                continue
            text = segment if segment == title else title + "。" + segment
            if code == "S07":
                # 并列菜单上的睡眠呵护和另一项智慧控温不能拼成夜用控温证据。
                # 括号中的选项同属于一个模式，如“睡眠模式（老年、青年、自定义曲线）”。
                clauses = re.split(
                    r"[、。]", re.sub(r"[（(][^）)]*[）)]", lambda m: m[0].replace("、", "和"), text)
                )
                related = any(has(SLEEP, part) and has(NIGHT, part) for part in clauses)
                if not related and not (
                    has(SLEEP_TITLE, title)
                    and has(r"根据.{0,10}(温度|体质)|自动.{0,5}(调温|补正温度|调节温度)|分龄|睡眠曲线", segment)
                ):
                    # 同款明确面向静音睡眠客群，另有内机或运行低噪的具体宣传。
                    if not (
                        specific_user
                        and has(r"静音睡眠|睡眠静音|安静睡眠", user)
                        and "noise-sleep" in slot.topics
                        and not has(r"新风|室外|外机", title)
                        and has(r"分贝|dB|室内机.{0,5}(静音|低噪)", text)
                    ):
                        continue
                if has(OUTDOOR, text) and not has(
                    r"室内机|内机|内外机静音|入睡后|睡眠曲线|睡眠.{0,4}(调温|控温|风速)|智眠.{0,4}(模式|定制)",
                    text,
                ):
                    continue
                if sku.hp == "2" and not (
                    explicit_bedroom
                    or (specific_user and household and has(r"睡眠.{0,8}(模式|控温|调温|曲线)|智眠模式", text))
                ):
                    findings.append(Finding(UNKNOWN, "约2匹未能确认住宅卧室用途", slot.eid, text))
                    continue
                # 单项标题泛称防直吹不算睡眠主打。以夜用收益和原文为依据。
                strong_title = has(SLEEP_TITLE, title) or (
                    has(NIGHT, title)
                    and specific_user
                    and has(r"分贝|dB|轻音|静音|低噪", title)
                    and not has(OUTDOOR, title)
                )
                findings.append(grade(slot, text, specific_user, strong_title, True, user_slot.eid))
            elif code == "S08":
                if not has(DRAFT, text):
                    continue
                if has(r"防冷风启动|制热防冷风", text) and not has(
                    r"冷风不直吹|避免.{0,4}直吹|防直吹|风避人", text
                ):
                    continue
                scenario = specific_user or wind_scene(text)
                findings.append(grade(slot, text, specific_user, has(DRAFT, title), scenario, user_slot.eid))
            elif control_proof(text):
                if has(BUSINESS, text) and not has(HOME, text):
                    findings.append(Finding(FEATURE, "多台集控宣传缺家庭使用依据", slot.eid, text))
                    continue
                scenario = (
                    specific_user
                    or has(SMART_SCENE, text)
                    or (household and control_proof(title) and slot.n in (1, 2, 4))
                )
                findings.append(grade(slot, text, specific_user, control_proof(title), scenario, user_slot.eid))
    if not findings and code == "S07" and specific_user:
        for s in sku.slots:
            if s.n != 3 and has(r"智眠模式|睡眠模式", s.title + s.body):
                return Finding(
                    UNKNOWN, "已写睡眠模式，夜用收益与该模式的联系待核", s.eid, s.title + "。" + s.body
                )
    return strongest(findings)
