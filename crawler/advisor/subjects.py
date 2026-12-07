"""选科要求解析与匹配（纯函数）。

sg_info 为自然语言选科要求（88% 覆盖），sg_sxk 为科目编码兜底。
解析结果三态：空要求（"不限"）→ 任何人匹配；None → 要求缺失"待确认"；否则按集合匹配。
"""

import re

from crawler.advisor.constants import SUBJECT_ALIASES, SUBJECT_CODE_MAP, SUBJECT_NAMES

# "X必选"：物理必选 / 化学必选
_MUST_RE = re.compile(r"([^，,、；（(]+?)必选")
# "X、Y(2科必选)"：历史、思想政治(2科必选) → 两科都必选（贪婪到左括号为止）
_MUST_GROUP_RE = re.compile(r"([^（(]+?)[（(](\d)科必选[）)]")
# "X/Y/Z(2选1)"：物理/化学(2选1) / 物/生/地(3选1)
_ANY_OF_RE = re.compile(r"([^，,、；（(]+?)[（(](\d)选1[）)]")
# "首选X，再选Y"：首选物理，再选不限 / 首选物理，再选化学/生物(2选1)
_FIRST_RE = re.compile(r"首选([^，,、]+?)[，,、]?再选(.+)")
# 纯科目串（无任何修饰词）："物理"、"化学和生物"
_PURE_SUBJECT_RE = re.compile(r"^[\u4e00-\u9fa5A-Za-z]+$")

_FULLWIDTH = str.maketrans("（）：；，", "():;,")


def _normalize(text: str) -> str:
    return text.translate(_FULLWIDTH).replace(" ", "")


def _to_subjects(token: str) -> set[str]:
    """把"物理、化学"或"物/化"等分隔串转换为标准科目名集合。"""
    parts = re.split(r"[/、,，和及与]", token)
    subjects: set[str] = set()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        name = SUBJECT_ALIASES.get(part, part)
        if name in SUBJECT_NAMES:
            subjects.add(name)
    return subjects


def _parse_sg_sxk(sg_sxk: str | None) -> set[str] | None:
    """sg_sxk 编码兜底："70000" / "70000,70001" -> 科目集合；无法解析返 None。"""
    if not sg_sxk:
        return None
    subjects: set[str] = set()
    for token in re.split(r"[,，\s]+", sg_sxk.strip()):
        if not token.isdigit():
            continue
        name = SUBJECT_CODE_MAP.get(int(token))
        if name:
            subjects.add(name)
    return subjects or None


def parse_sg_requirement(sg_info: str | None, sg_sxk: str | None = None) -> dict | None:
    """解析选科要求。

    返回 {"must": set[str], "any_of": list[set[str]]}：
    - "不限" -> {"must": set(), "any_of": []}（任何选科组合都匹配）；
    - 无法从文本与编码中解析 -> None（要求缺失，前端标记"选科要求待确认"）。
    """
    requirement: dict = {"must": set(), "any_of": []}
    if sg_info:
        text = _normalize(sg_info)
        # 先剥离"首选X，再选Y"结构，剩余文本继续解析（可能还有"必选"片段）
        first_match = _FIRST_RE.search(text)
        if first_match:
            first, second = first_match.groups()
            if "不限" not in second:
                # "再选化学" -> must；"再选化学/生物(2选1)" -> any_of
                if _ANY_OF_RE.search(second):
                    text = second
                else:
                    requirement["must"].update(_to_subjects(second))
            requirement["must"].update(_to_subjects(first))
            text = text.replace(first_match.group(0), "")
        # "X、Y(N科必选)" -> must 多科
        for m in _MUST_GROUP_RE.finditer(text):
            requirement["must"].update(_to_subjects(m.group(1)))
            text = text.replace(m.group(0), "")
        # "X/Y/Z(N选1)" -> any_of 组
        for m in _ANY_OF_RE.finditer(text):
            group = _to_subjects(m.group(1))
            if group:
                requirement["any_of"].append(group)
            text = text.replace(m.group(0), "")
        # "X必选" -> must
        for m in _MUST_RE.finditer(text):
            subjects = _to_subjects(m.group(1))
            if subjects:
                requirement["must"].update(subjects)
            text = text.replace(m.group(0), "")
        # 剩余纯科目串（如"物理"）-> must
        residue = re.sub(r"[，,、；;:：()（）0-9选科必再首不限]+", "", text).strip()
        if residue and _PURE_SUBJECT_RE.match(residue):
            requirement["must"].update(_to_subjects(residue))
    # 文本解析无果时用 sg_sxk 编码兜底
    if not requirement["must"] and not requirement["any_of"]:
        coded = _parse_sg_sxk(sg_sxk)
        if coded:
            requirement["must"] = coded
    # 含"不限"且无任何明确要求 -> 空要求；否则要求缺失返 None
    if not requirement["must"] and not requirement["any_of"]:
        if sg_info and "不限" in _normalize(sg_info):
            return requirement
        return None
    return requirement


def match_subjects(requirement: dict | None, user_subjects: set[str] | None) -> bool | None:
    """用户选科是否满足要求。

    返回 True/False；requirement 为 None（要求缺失）返回 None 表示"待确认"；
    user_subjects 未配置（不足三科）返回 None。
    """
    if requirement is None or not user_subjects or len(user_subjects) < 3:
        return None
    if not requirement["must"].issubset(user_subjects):
        return False
    return all(bool(group.intersection(user_subjects)) for group in requirement["any_of"])
