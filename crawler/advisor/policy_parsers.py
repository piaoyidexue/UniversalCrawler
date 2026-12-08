"""招生政策确定性解析器（六类规则引擎，纯函数可单测）。

输入为纯文本（pipeline 已剥离 HTML），输出 RuleDraft 列表。
无 LLM API 环境：正则 + 关键词模板提取，confidence=模板命中度 + 关键词覆盖加权，
rule_content JSONB schema 与 LLM 提取兼容，后续配置 LLM 仅替换提取实现（P2）。
章程按条款边界切段（split_charter_sections），专业限制解析器逐段运行：命中段含
专业名时规则下沉为专业级（rule_key 内嵌 `:专业名`、rule_content 附 major_name）。

confidence 口径：0.5 * 命中模板数/模板总数 + 0.5 * 关键词命中数/关键词总数，
规则有效输出时下限 0.45（模板均为高精度正则，命中即有可信度）；
入口统一过滤 confidence < POLICY_MIN_CONFIDENCE 的脏规则。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from crawler.advisor.constants import (
    MAJOR_KEYWORDS,
    POLICY_MIN_CONFIDENCE,
    SUBJECT_ALIASES,
    SUBJECT_NAMES,
)
from crawler.advisor.subjects import parse_sg_requirement

# ---- RuleDraft ----

RULE_KEY_BATCH = "batch"
RULE_KEY_SUBJECT = "subject"
RULE_KEY_ADMISSION = "admission"

_CONF_FLOOR = 0.45  # 规则有效输出时的置信度下限
_QUOTE_WINDOW = 120  # quote 截取命中句上下文字数


@dataclass
class RuleDraft:
    """解析器产出的一条结构化规则草稿。

    rule_key 为确定性去重键（同校同省同类型同键同年度唯一），
    rule_content JSONB 直接落 gaokao_policy_rule，quote 为原文片段（追溯展示）。
    """

    policy_type: str
    policy_name: str
    rule_key: str
    rule_content: dict
    confidence: float
    quote: str


# ---- 公共工具 ----


def _strip_html(text: str) -> str:
    """兜底剥离残留 HTML（pipeline 已剥离，此处幂等防御）。"""
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#39;", "'")
    return text


def _confidence(hit: int, total: int, kw_hit: int, kw_total: int) -> float:
    """confidence = 0.5 * 模板命中率 + 0.5 * 关键词覆盖率，有效输出下限 0.45。"""
    if hit <= 0:
        return 0.0
    t = hit / total if total else 0.0
    k = kw_hit / kw_total if kw_total else 0.0
    return round(max(_CONF_FLOOR, 0.5 * t + 0.5 * k), 4)


def _quote_around(text: str, start: int, end: int) -> str:
    """截取命中片段左右扩展至约 _QUOTE_WINDOW 字的上下文。"""
    span = end - start
    pad = max(0, (_QUOTE_WINDOW - span) // 2)
    s = max(0, start - pad)
    e = min(len(text), end + pad)
    return text[s:e].strip()


def _subject_set(token: str) -> set[str]:
    """把"物理、化学"或"物/化"等分隔串转换为标准科目名集合。

    修饰语粘连（如"部分专业物理"、"化学均"）按科目名子串兜底。
    """
    parts = re.split(r"[/、,，和及与或]", token)
    subjects: set[str] = set()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        name = SUBJECT_ALIASES.get(part, part)
        if name in SUBJECT_NAMES:
            subjects.add(name)
            continue
        for std in SUBJECT_NAMES:
            if std in part:
                subjects.add(std)
    return subjects


# ---- 章程分段与专业名感知（院校专业选择 P1）----

# 条款边界：第X条 / 行首序号（1、/1. 及全角变体）/ 行首中文序号（一、）/ （一）（二）
_CLAUSE_HEAD_RE = re.compile(r"第[一二三四五六七八九十百零\d]{1,5}条")
_LINE_ORDINAL_RE = re.compile(r"(?:^|\n)\s*\d{1,3}[、.\uFF0E]", re.MULTILINE)
_BARE_ORDINAL_RE = re.compile(r"(?:^|\n)\s*[一二三四五六七八九十]{1,3}[、]", re.MULTILINE)
_CN_ORDINAL_RE = re.compile(r"[（(][一二三四五六七八九十]{1,3}[）)]")

# 通用专业名模式："XX专业" / "XX类专业"（如"临床医学专业""计算机类专业"）
_MAJOR_NAME_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z]{2,12}?(?:类)?专业)")
# 通用模式误捕噪声（"招生专业""服从专业调剂"等不含专业名的常见搭配）
_MAJOR_NAME_NOISE: frozenset[str] = frozenset(
    {
        "服从",
        "不区分",
        "相关",
        "其他",
        "所有",
        "任何",
        "若干",
        "各类",
        "某些",
        "部分",
        "相应",
        "不同",
        "上述",
        "以下",
        "限报",
        "限招",
        "招生",
        "招收",
        "开设",
        "新增",
        "热门",
        "冷门",
        "王牌",
        "特殊",
        "普通类",
        "中外合作办学",
        "省部级",
        "国家级",
    }
)
# 通用模式捕获串的校名/招生噪声词（剥离前缀用："北京大学普通高考外语类" → "外语类"）
_MAJOR_PREFIX_NOISE: tuple[str, ...] = (
    "大学",
    "学院",
    "学校",
    "高考",
    "招生",
    "统招",
    "普通",
    "批次",
    "办学",
    "志愿",
    "填报",
    "报考",
    "本科",
    "一流",
    "录取",
    "选考",
    "科目",
    "我校",
    "我院",
    "该校",
    "本院",
    "新生",
    "定向培养",
    "提前批",
    "条件",
    "说明",
    "的",
    "非",
    "到",
    "在",
    "对",
    "各",
    "及",
    "计划",
    "专科",
    "考生",
    "院校",
    "校区",
    "分校",
    "进行",
    "培养",
    "级差",
    "上述",
)
# 结尾虚词/招生噪声（剥离后名称以此结尾 → 非专业名，丢弃）
_MAJOR_TAIL_NOISE: frozenset[str] = frozenset(
    {
        # 单字虚词/量词/方位/序数
        "该",
        "时",
        "及",
        "和",
        "或",
        "所",
        "等",
        "中",
        "都",
        "且",
        "不",
        "有",
        "了",
        "上",
        "下",
        "其",
        "此",
        "按",
        "如",
        "而",
        "将",
        "须",
        "可",
        "被",
        "并",
        "仅",
        "只",
        "共",
        "与",
        "后",
        "前",
        "为",
        "由",
        "从",
        "个",
        "条",
        "项",
        "分",
        "生",
        "数",
        "额",
        "转",
        "换",
        "退",
        "档",
        "省",
        "区",
        "县",
        "市",
        "考",
        "批",
        "次",
        "人",
        "者",
        "的",
        "各",
        "到",
        "在",
        "对",
        "一",
        "二",
        "三",
        "四",
        "五",
        "六",
        "七",
        "八",
        "九",
        "十",
        "年",
        "级",
        "投",
        "过",
        "设",
        "些",
        "单",
        "亚",
        # 双字及以上招生/规则噪声尾
        "比例",
        "原则",
        "规则",
        "要求",
        "情况",
        "调整",
        "安排",
        "分配",
        "调剂",
        "培养",
        "计划",
        "批次",
        "投档",
        "录取",
        "报考",
        "填报",
        "选考",
        "考生",
        "学生",
        "院校",
        "院系",
        "校区",
        "分校",
        "省份",
        "区域",
        "规定",
        "进行",
        "确定",
        "满足",
        "服从",
        "遵循",
        "出现",
        "允许",
        "参加",
        "学习",
        "申请",
        "预读",
        "提交",
        "实行",
        "依次",
        "严格",
        "按照",
        "相关",
        "相应",
        "对口",
        "相同",
        "相近",
        "以上",
        "以下",
        "上述",
        "缺额",
        "不足",
        "不超过",
        "不得",
        "不能",
        "第一",
        "第二",
        "第三",
        "第九",
        "省分",
        "特色",
        "订单",
        "校考",
        "专科",
        "须满足",
        "项目",
        "单招",
        "所填",
        "所设",
        "振兴",
        "级差",
        "超过",
        "配置",
        "特殊",
        "其它",
        "其他",
        "相关类",
        "医学相关类",
    }
)
_MAJOR_WINDOW = 40  # 命中句前后专业名感知窗口字数
# 语言类单词仅在"XX专业/XX类"后缀时由通用模式捕获；裸词（如"限英语语种考生"）
# 是语种/单科维度词而非专业名，不作关键词候选。
_LANG_ONLY_KEYWORDS: frozenset[str] = frozenset(
    {"英语", "日语", "德语", "法语", "俄语", "西班牙语"}
)


def _line_start(text: str, pos: int) -> int:
    """返回 pos 所在行的行首偏移（切段边界锚定行首，避免句中误切）。"""
    if pos < len(text) and text[pos] == "\n":
        return pos + 1
    nl = text.rfind("\n", 0, pos)
    return 0 if nl < 0 else nl + 1


def split_charter_sections(text: str) -> list[str]:
    """按条款边界切段，返回非空段列表；无任何结构标记时回退单段全文。

    边界标记：`第X条`、行首序号（`1、`/`1.` 及全角变体）、行首中文序号（`一、`）、
    `（一）`式序号；边界锚定行首（第X条可句中）。前置序言（首个边界前文本）
    独立成段；无结构文本整段扫描，专业级规则退化为院校级。
    """
    if not text or not text.strip():
        return []
    boundaries: list[int] = []
    for pattern in (_CLAUSE_HEAD_RE, _LINE_ORDINAL_RE, _BARE_ORDINAL_RE, _CN_ORDINAL_RE):
        for m in pattern.finditer(text):
            start = _line_start(text, m.start())
            if start not in boundaries:
                boundaries.append(start)
    if not boundaries:
        return [text]
    boundaries.sort()
    if boundaries[0] > 0:
        boundaries.insert(0, 0)
    sections: list[str] = []
    for i, start in enumerate(boundaries):
        end = boundaries[i + 1] if i + 1 < len(boundaries) else len(text)
        part = text[start:end].strip()
        if part:
            sections.append(part)
    return sections or [text]


def _clean_major_name(raw: str) -> str | None:
    """剥离捕获串中的校名/招生噪声词，返回有效专业名或 None。

    优先在捕获串内取最右 MAJOR_KEYWORDS 命中（“报考我校艺术类”→“艺术类”）；
    无关键词命中时按噪声词从右向左逐词剥离（“北京大学普通高考外语类”→“外语类”）；
    剥离后过短（<2 字）视为噪声丢弃。
    """
    # 1) 关键词二次定位：仅当前缀含噪声词时才截短到关键词
    #    （“报考我校艺术类”→“艺术类”；“商务英语”前缀无噪声 → 保留完整名）
    best: tuple[int, str] | None = None
    for kw in MAJOR_KEYWORDS:
        idx = raw.rfind(kw)
        if idx < 0 or (best is not None and idx <= best[0]):
            continue
        if not any(noise in raw[:idx] for noise in _MAJOR_PREFIX_NOISE):
            continue
        best = (idx, kw + "类" if raw.find(kw + "类", idx) == idx else kw)
    if best is not None:
        return best[1]
    # 2) 噪声词剥离
    name = raw
    while True:
        cleaned = False
        for noise in _MAJOR_PREFIX_NOISE:
            idx = name.rfind(noise)
            if idx >= 0:
                name = name[idx + len(noise) :]
                cleaned = True
        if not cleaned:
            break
    # 3) 结尾虚词/招生噪声过滤（1-4 字尾切片命中即弃）
    for width in (1, 2, 3, 4):
        if name[-width:] in _MAJOR_TAIL_NOISE:
            return None
    return name if len(name) >= 2 else None


def _major_names_in(text: str, exclude: set[str] | None = None) -> list[tuple[str, int]]:
    """捕获文本内专业名列表（名, 位置）：通用"XX专业/XX类专业"模式优先，MAJOR_KEYWORDS 兜底。

    exclude 中的词不作关键词候选（语种/单科维度排除维度词本身，避免
    "英语单科成绩"误把"英语"当专业名）；通用模式命中的专业名不受 exclude 影响。
    """
    exclude = exclude or set()
    found: list[tuple[str, int]] = []
    for m in _MAJOR_NAME_RE.finditer(text):
        raw = m.group(1)
        name = raw[: -len("专业")] if raw.endswith("专业") else raw
        name = _clean_major_name(name)
        if name is None or name.endswith("的") or name in _MAJOR_NAME_NOISE:
            continue
        if all(name != n for n, _ in found):
            found.append((name, m.start()))
    for kw in MAJOR_KEYWORDS:
        if kw in exclude or kw in _LANG_ONLY_KEYWORDS:
            continue
        idx = text.find(kw)
        if idx < 0:
            continue
        # 校名粘连（“师范大学”中的“师范”）不作专业名候选，向后继续找
        while idx >= 0 and text[idx + len(kw) : idx + len(kw) + 2] in ("大学", "学院"):
            idx = text.find(kw, idx + len(kw))
        if idx < 0:
            continue
        name = kw + "类" if text.find(kw + "类") >= 0 else kw
        if any(name == n or name in n for n, _ in found):
            continue
        found.append((name, idx))
    return found


def _major_name_near(
    text: str, start: int, end: int, exclude: set[str] | None = None
) -> str | None:
    """命中句前后 _MAJOR_WINDOW 字内取距命中位置最近的专业名，无则回退段级（全文）最近。"""
    window = text[max(0, start - _MAJOR_WINDOW) : min(len(text), end + _MAJOR_WINDOW)]
    candidates = _major_names_in(window, exclude)
    if not candidates:
        candidates = _major_names_in(text, exclude)
    if not candidates:
        return None
    center = (start + end) // 2
    return min(candidates, key=lambda c: abs(c[1] - center))[0]


# ---- 一、批次志愿 parse_batch_rule ----

# 志愿数模板（先特定后一般）
_BATCH_VOLUNTEER_RES: tuple[re.Pattern, ...] = (
    re.compile(r"设置(\d{1,3})个院校专业组志愿"),
    re.compile(r"(\d{1,3})个院校专业组志愿"),
    re.compile(r"(\d{1,3})个专业志愿"),
    re.compile(r"(\d{1,3})个平行志愿"),
    re.compile(r"(\d{1,3})个顺序志愿"),
    re.compile(r"(\d{1,3})个志愿"),
)
_BATCH_MODE_RES: tuple[re.Pattern, ...] = (
    re.compile(r"平行志愿"),
    re.compile(r"顺序志愿"),
)
_BATCH_ADJUST_RE = re.compile(r"不服从[^。；;]{0,15}(?:调剂|退档)")
_BATCH_KWS: tuple[str, ...] = ("志愿", "平行", "顺序", "调剂", "投档")


def parse_batch_rule(text: str) -> list[RuleDraft]:
    """志愿数（N 个志愿）+ 投档模式（平行/顺序）+ 调剂风险。

    rule_content = {"volunteer_max": N, "mode": "平行志愿", "adjust": {...}}；
    调剂命中（"不服从调剂退档"）时 adjust.risk=true 并保留原文依据。
    """
    volunteer_max: int | None = None
    hit = 0
    match_span: tuple[int, int] | None = None
    for pattern in _BATCH_VOLUNTEER_RES:
        m = pattern.search(text)
        if m:
            volunteer_max = int(m.group(1))
            hit += 1
            match_span = m.span()
            break
    mode: str | None = None
    for pattern in _BATCH_MODE_RES:
        m = pattern.search(text)
        if m:
            mode = m.group(0)
            hit += 1
            if match_span is None:
                match_span = m.span()
            break
    adjust: dict | None = None
    m = _BATCH_ADJUST_RE.search(text)
    if m:
        adjust = {"risk": True, "note": m.group(0)}
        hit += 1
        if match_span is None:
            match_span = m.span()
    if volunteer_max is None and mode is None and adjust is None:
        return []
    total = len(_BATCH_VOLUNTEER_RES) + len(_BATCH_MODE_RES) + 1
    kw_hit = sum(1 for kw in _BATCH_KWS if kw in text)
    content: dict = {"mode": mode, "adjust": adjust}
    if volunteer_max is not None:
        content["volunteer_max"] = volunteer_max
    quote = _quote_around(text, *match_span) if match_span else text[:_QUOTE_WINDOW]
    return [
        RuleDraft(
            policy_type="batch_rule",
            policy_name="批次志愿",
            rule_key=RULE_KEY_BATCH,
            rule_content=content,
            confidence=_confidence(hit, total, kw_hit, len(_BATCH_KWS)),
            quote=quote,
        )
    ]


# ---- 二、选科要求 parse_subject_requirement ----

# 定位含选科关键词的句片段（章程句式：均须选考 / 不提科目要求 / 首选 / 再选）
_SUBJECT_SENT_RE = re.compile(
    r"[^。；;!?\n]*(?:选考|选科|首选|再选|科目要求|必选|均须|须选|需选|不限)[^。；;!?\n]*"
)
# "物理和化学均须选考" → must 多科
_CHARTER_MUST_ALL_RE = re.compile(r"([^。；;!?，,\n]{1,40}?)均[须需]选考")
# "化学须选考" → must 单科
_CHARTER_MUST_RE = re.compile(r"([^。；;!?，,\n]{1,40}?)[须需]选考")
# "再选科目：化学或生物" → any_of（章程"或"字表述，subjects.py 仅覆盖"(2选1)"括号写法）
_CHARTER_RESELECT_ANY_RE = re.compile(
    r"再选科目?[:：]?(?:为|是)?([^，。；;!?,:：\n]{1,12})[或/]([^，。；;!?,:：\n]{1,12})"
)
_CHARTER_NO_REQ_RE = re.compile(r"不提科目要求|科目要求[:：]?\s*不限|选考科目不限|不限选科")
_SUBJECT_KWS: tuple[str, ...] = ("选考", "选科", "首选", "再选", "科目要求", "必选", "均须", "不限")


def _subject_rule_content(must: set[str], any_of: list[set[str]]) -> dict:
    """转输出结构 {"mode": "all"|"any_of", "subjects": [...]}，混合时附加 any_of 组。"""
    content: dict = {"mode": "all", "subjects": []}
    if must and not any_of:
        content["subjects"] = sorted(must)
    elif any_of and not must:
        content["mode"] = "any_of"
        content["subjects"] = sorted(any_of[0])
    elif must and any_of:
        content["subjects"] = sorted(must)
        content["any_of"] = [sorted(g) for g in any_of]
    return content


def parse_subject_requirement(text: str) -> list[RuleDraft]:
    """章程选科要求 → 与用户方案 JSON 对齐的结构。

    - "物理和化学均须选考" → {"mode": "all", "subjects": ["物理", "化学"]}
    - "再选化学/生物(2选1)" → {"mode": "any_of", "subjects": ["化学", "生物"]}
    - "不提科目要求/不限" → {"mode": "all", "subjects": []}（任何人匹配）
    无法解析（无选科相关表述）→ 不出规则。
    """
    sentences = [m.group(0) for m in _SUBJECT_SENT_RE.finditer(text)]
    if not sentences:
        return []
    must: set[str] = set()
    any_of: list[set[str]] = []
    hit = 0
    no_req = False
    first_span: tuple[int, int] | None = None
    for sent in sentences:
        sent_hits = 0
        for pattern, container in ((_CHARTER_MUST_ALL_RE, must), (_CHARTER_MUST_RE, must)):
            for m in pattern.finditer(sent):
                subjects = _subject_set(m.group(1))
                if subjects:
                    container.update(subjects)
                    sent_hits += 1
                    if first_span is None:
                        first_span = (m.start(), m.end())
        for m in _CHARTER_RESELECT_ANY_RE.finditer(sent):
            group = _subject_set(m.group(1)) | _subject_set(m.group(2))
            if group:
                any_of.append(group)
                sent_hits += 1
                if first_span is None:
                    first_span = (m.start(), m.end())
        req = parse_sg_requirement(sent)
        if req is not None and (req["must"] or req["any_of"]):
            must.update(req["must"])
            any_of.extend(req["any_of"])
            sent_hits += 1
        if _CHARTER_NO_REQ_RE.search(sent):
            no_req = True
            sent_hits += 1
        if sent_hits:
            hit += 1
    if not must and not any_of and not no_req:
        return []
    total = 5  # must_all / must / reselect_any / no_req / sg_parse 五模板
    kw_hit = sum(1 for kw in _SUBJECT_KWS if any(kw in s for s in sentences))
    quote = _quote_around(text, *first_span) if first_span else sentences[0]
    return [
        RuleDraft(
            policy_type="subject_requirement",
            policy_name="选科要求",
            rule_key=RULE_KEY_SUBJECT,
            rule_content=_subject_rule_content(must, any_of),
            confidence=_confidence(hit, total, kw_hit, len(_SUBJECT_KWS)),
            quote=quote,
        )
    ]


# ---- 三、专业限制 parse_major_restriction ----

_SINGLE_SCORE_RES: tuple[re.Pattern, ...] = (
    re.compile(
        r"(英语|外语|数学|语文)(?:单科)?成绩(?:要求)?(?:不低于|不少于|须达到|须达|达到|达|≥)\s*(\d{2,3})\s*分"
    ),
    re.compile(r"(英语|外语|数学|语文)(?:单科)?成绩\s*(?:在|为)?\s*(\d{2,3})\s*分(?:以上)"),
)
_SINGLE_SCORE_KWS: tuple[str, ...] = ("成绩", "单科", "分")

_LANGUAGE_RES: tuple[re.Pattern, ...] = (
    re.compile(r"限(英语|日语|俄语|法语|德语|西班牙语)(?:语种)?考生"),
    re.compile(r"招收(英语|日语|俄语|法语|德语|西班牙语)语种考生"),
    re.compile(r"仅限(英语|日语|俄语|法语|德语|西班牙语)语种"),
)
_LANGUAGE_KWS: tuple[str, ...] = ("语种", "限", "考生")

_HEALTH_COLOR_RE = re.compile(
    r"(色盲|色弱|单色(?:不能)?识别|红绿色盲|全色盲)[^。；;]{0,20}?(?:不予录取|不宜就读|限报)"
)
_HEALTH_HEIGHT_RE = re.compile(r"身高(?:要求)?(?:不低于|不少于|须达到|须达)\s*(\d{2,3})\s*[Cc][Mm]")
_HEALTH_KWS: tuple[str, ...] = ("色盲", "色弱", "身高", "不予录取")

_GENDER_RE = re.compile(r"(?:仅|只|限)?(?:招收|招|录取)?(男生|女生)")
_GENDER_KWS: tuple[str, ...] = ("男生", "女生")


def parse_major_restriction(text: str) -> list[RuleDraft]:
    """单科 / 语种 / 体检 / 性别四维限制，rule_key 按维度分行。

    逐段调用（parse_policy_document 已按条款切段）：命中句前后 40 字内或段内
    捕获到专业名时，规则下沉为专业级——rule_key 加 `:{major_name}` 后缀、
    rule_content 附 major_name；无专业名则维持院校级规则（原行为）。
    """
    drafts: list[RuleDraft] = []

    # 单科成绩限制（可多条：英语、数学分别限分；同科多专业时按 major 细分）
    seen_keys: set[str] = set()
    for pattern in _SINGLE_SCORE_RES:
        for m in pattern.finditer(text):
            subject, score = m.group(1), int(m.group(2))
            major = _major_name_near(text, m.start(), m.end(), exclude={subject})
            key = f"single_score-{subject}"
            content: dict = {"subject": subject, "min_score": score}
            if major:
                key += f":{major}"
                content["major_name"] = major
            if key in seen_keys:
                continue
            seen_keys.add(key)
            kw_hit = sum(1 for kw in _SINGLE_SCORE_KWS if kw in m.group(0))
            drafts.append(
                RuleDraft(
                    policy_type="major_restriction",
                    policy_name="专业限制",
                    rule_key=key,
                    rule_content=content,
                    confidence=_confidence(
                        1, len(_SINGLE_SCORE_RES), kw_hit, len(_SINGLE_SCORE_KWS)
                    ),
                    quote=_quote_around(text, m.start(), m.end()),
                )
            )

    # 语种限制
    for pattern in _LANGUAGE_RES:
        m = pattern.search(text)
        if m:
            language = m.group(1)
            major = _major_name_near(text, m.start(), m.end(), exclude={language})
            key = "language"
            content = {"language": language, "restrict": True}
            if major:
                key += f":{major}"
                content["major_name"] = major
            kw_hit = sum(1 for kw in _LANGUAGE_KWS if kw in m.group(0))
            drafts.append(
                RuleDraft(
                    policy_type="major_restriction",
                    policy_name="专业限制",
                    rule_key=key,
                    rule_content=content,
                    confidence=_confidence(1, len(_LANGUAGE_RES), kw_hit, len(_LANGUAGE_KWS)),
                    quote=_quote_around(text, m.start(), m.end()),
                )
            )
            break

    # 体检限制（色觉 + 身高合并一条）
    health: dict = {}
    hit = 0
    span: tuple[int, int] | None = None
    m = _HEALTH_COLOR_RE.search(text)
    if m:
        health.update({"color_vision": m.group(1), "action": m.group(0)[-4:]})
        hit += 1
        span = m.span()
    m = _HEALTH_HEIGHT_RE.search(text)
    if m:
        health.update({"min_height_cm": int(m.group(1))})
        hit += 1
        if span is None:
            span = m.span()
    if health:
        key = "health"
        if span is not None:
            major = _major_name_near(text, span[0], span[1])
            if major:
                key += f":{major}"
                health["major_name"] = major
        kw_hit = sum(1 for kw in _HEALTH_KWS if kw in text)
        drafts.append(
            RuleDraft(
                policy_type="major_restriction",
                policy_name="专业限制",
                rule_key=key,
                rule_content=health,
                confidence=_confidence(hit, 2, kw_hit, len(_HEALTH_KWS)),
                quote=_quote_around(text, *span) if span else text[:_QUOTE_WINDOW],
            )
        )

    # 性别限制
    m = _GENDER_RE.search(text)
    if m:
        major = _major_name_near(text, m.start(), m.end())
        key = "gender"
        content = {"gender": m.group(1)}
        if major:
            key += f":{major}"
            content["major_name"] = major
        kw_hit = sum(1 for kw in _GENDER_KWS if kw in m.group(0))
        drafts.append(
            RuleDraft(
                policy_type="major_restriction",
                policy_name="专业限制",
                rule_key=key,
                rule_content=content,
                confidence=_confidence(1, 1, kw_hit, len(_GENDER_KWS)),
                quote=_quote_around(text, m.start(), m.end()),
            )
        )
    return drafts


# ---- 四、录取规则 parse_admission_rule ----

# 级差表述两态："专业级差分值为1-1-0-0-0"（分/值为可选项）或"专业级差1、1、0"
_ADMISSION_DIFF_RE = re.compile(r"专业级差分?值?(?:为|是)?\s*[:：]?\s*([\d\s\-—、，,]+)")
_ADMISSION_SCORE_FIRST_RE = re.compile(r"分数优先")
_ADMISSION_MAJOR_FIRST_RE = re.compile(r"专业优先")
_ADMISSION_KWS: tuple[str, ...] = ("录取规则", "分数优先", "专业优先", "级差", "投档")


def parse_admission_rule(text: str) -> list[RuleDraft]:
    """录取规则：专业级差（含差值序列）> 分数优先 > 专业优先（取信息量最大者）。"""
    hit = 0
    span: tuple[int, int] | None = None
    content: dict = {}
    m = _ADMISSION_DIFF_RE.search(text)
    if m:
        nums = [int(x) for x in re.findall(r"\d+", m.group(1))]
        if nums:
            content.update({"type": "专业级差", "diff": nums})
            hit += 1
            span = m.span()
    m = _ADMISSION_SCORE_FIRST_RE.search(text)
    if m:
        if content:
            content["score_first"] = True
        else:
            content = {"type": "分数优先"}
        hit += 1
        if span is None:
            span = m.span()
    m = _ADMISSION_MAJOR_FIRST_RE.search(text)
    if m:
        if not content:
            content = {"type": "专业优先"}
        hit += 1
        if span is None:
            span = m.span()
    if not hit:
        return []
    kw_hit = sum(1 for kw in _ADMISSION_KWS if kw in text)
    return [
        RuleDraft(
            policy_type="admission_rule",
            policy_name="录取规则",
            rule_key=RULE_KEY_ADMISSION,
            rule_content=content,
            confidence=_confidence(hit, 3, kw_hit, len(_ADMISSION_KWS)),
            quote=_quote_around(text, *span) if span else text[:_QUOTE_WINDOW],
        )
    ]


# ---- 五、加分政策 parse_bonus_policy ----

_BONUS_TYPE_RES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"烈士子女"), "烈士子女"),
    (re.compile(r"少数民族考生"), "少数民族"),
    (re.compile(r"归侨|华侨子女|台湾省籍"), "归侨/华侨/台湾省籍"),
    (re.compile(r"自主就业(?:的)?退役士兵"), "自主就业退役士兵"),
    (re.compile(r"服役期间荣立二等功"), "服役期间荣立二等功"),
    (re.compile(r"公安英模|因公牺牲(?:公安)?民警子女"), "公安英模/因公牺牲民警子女"),
)
_BONUS_SCORE_RE = re.compile(r"(?:加|增加)\s*(\d{1,2})\s*分")
_BONUS_BATCH_RE = re.compile(r"(?:适用于|限)\s*(本科批|专科批|普通批|所有批次)")
_BONUS_KWS: tuple[str, ...] = (
    "加分",
    "烈士",
    "少数民族",
    "归侨",
    "华侨",
    "退役",
    "二等功",
    "英模",
    "分值",
)


def parse_bonus_policy(text: str) -> list[RuleDraft]:
    """加分类型关键词 + 分值 + 适用批次；rule_key 按加分类型细分。"""
    drafts: list[RuleDraft] = []
    for pattern, btype in _BONUS_TYPE_RES:
        m = pattern.search(text)
        if not m:
            continue
        hit = 1
        span = m.span()
        content: dict = {"bonus_type": btype}
        sm = _BONUS_SCORE_RE.search(text)
        if sm:
            content["score"] = int(sm.group(1))
            hit += 1
        bm = _BONUS_BATCH_RE.search(text)
        if bm:
            content["batch"] = bm.group(1)
            hit += 1
        kw_hit = sum(1 for kw in _BONUS_KWS if kw in text)
        drafts.append(
            RuleDraft(
                policy_type="bonus_policy",
                policy_name="加分政策",
                rule_key=f"bonus-{btype}",
                rule_content=content,
                confidence=_confidence(hit, 3, kw_hit, len(_BONUS_KWS)),
                quote=_quote_around(text, *span),
            )
        )
    return drafts


# ---- 六、专项计划 parse_special_program ----

_SPECIAL_NAME_RES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"国家专项计划"), "国家专项"),
    (re.compile(r"地方专项计划"), "地方专项"),
    (re.compile(r"高校专项计划"), "高校专项"),
)
_SPECIAL_HOUSEHOLD_RES: tuple[re.Pattern, ...] = (
    # "本人及监护人户籍连续在…3年" / "户籍连续3年以上"
    re.compile(r"(?:本人(?:及|和)(?:法定)?监护人)?(?:户籍)(?:连续)?(?:在.{0,12}?)?(\d+)年"),
    # "连续3年以上当地户籍"（章程常见逆序表述）
    re.compile(r"(\d+)年以上?(?:的)?(?:当地|农村)?(?:连续)?户籍"),
)
_SPECIAL_SCHOOL_RE = re.compile(r"(?:学籍)(?:连续)?(?:在.{0,12}?)?(\d+)年|农村户籍|农村学生")
_SPECIAL_KWS: tuple[str, ...] = (
    "专项计划",
    "国家专项",
    "地方专项",
    "高校专项",
    "户籍",
    "学籍",
    "农村",
)


def parse_special_program(text: str) -> list[RuleDraft]:
    """专项计划资格：专项名称 + 户籍/学籍年限；rule_key 按专项类型细分。"""
    drafts: list[RuleDraft] = []
    for pattern, program in _SPECIAL_NAME_RES:
        m = pattern.search(text)
        if not m:
            continue
        hit = 1
        span = m.span()
        eligibility: dict = {}
        for hre in _SPECIAL_HOUSEHOLD_RES:
            hm = hre.search(text)
            if hm:
                eligibility["household_years"] = int(hm.group(1))
                hit += 1
                break
        sm = _SPECIAL_SCHOOL_RE.search(text)
        if sm:
            years = sm.group(1)
            if years:
                eligibility["school_years"] = int(years)
            else:
                eligibility["rural"] = True
            hit += 1
        kw_hit = sum(1 for kw in _SPECIAL_KWS if kw in text)
        drafts.append(
            RuleDraft(
                policy_type="special_program",
                policy_name="专项计划",
                rule_key=f"special-{program}",
                rule_content={"program": program, "eligibility": eligibility},
                confidence=_confidence(hit, 3, kw_hit, len(_SPECIAL_KWS)),
                quote=_quote_around(text, *span),
            )
        )
    return drafts


# ---- 入口 ----


_PARSERS = (
    parse_batch_rule,
    parse_subject_requirement,
    parse_major_restriction,
    parse_admission_rule,
    parse_bonus_policy,
    parse_special_program,
)


def parse_policy_document(
    title: str, text: str, school_id: int | None, year: int | None, news_type: str | None
) -> list[RuleDraft]:
    """六类解析器扫描一篇政策文档，返回通过置信度门槛的规则草稿。

    专业限制逐段扫描（split_charter_sections 切段：命中段含专业名 → 专业级
    rule_key），其余五类全文扫描保持原口径；同 rule_key 草稿去重取最高置信度。
    school_id/year/news_type 由 pipeline 挂到 gaokao_policy_rule，
    解析器自身仅依赖文本（纯函数）。
    """
    if not text:
        return []
    text = _strip_html(text)
    drafts: list[RuleDraft] = []
    for section in split_charter_sections(text):
        drafts.extend(parse_major_restriction(section))
    for parser in _PARSERS:
        if parser is parse_major_restriction:
            continue
        drafts.extend(parser(text))
    best: dict[str, RuleDraft] = {}
    for draft in drafts:
        prev = best.get(draft.rule_key)
        if prev is None or draft.confidence > prev.confidence:
            best[draft.rule_key] = draft
    return [d for d in best.values() if d.confidence >= POLICY_MIN_CONFIDENCE]
