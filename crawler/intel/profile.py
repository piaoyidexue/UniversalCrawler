"""企业画像：行业关键词映射 + 地区解析 + 状态规范化 + 数据质量分。

行业映射为简版国标门类（GB/T 4754）：首批覆盖制造业（C）细分与
软件和信息技术服务业（I），关键词命中加权（长词优先）取最高分。
地区解析覆盖省/市/区县级行政区划（开发区等非标准区划不臆造）。
"""

import re
from decimal import Decimal

# ---- 地区解析 ----

_PROVINCE_ALIASES = {
    "北京": "北京市",
    "天津": "天津市",
    "上海": "上海市",
    "重庆": "重庆市",
    "河北": "河北省",
    "山西": "山西省",
    "辽宁": "辽宁省",
    "吉林": "吉林省",
    "黑龙江": "黑龙江省",
    "江苏": "江苏省",
    "浙江": "浙江省",
    "安徽": "安徽省",
    "福建": "福建省",
    "江西": "江西省",
    "山东": "山东省",
    "河南": "河南省",
    "湖北": "湖北省",
    "湖南": "湖南省",
    "广东": "广东省",
    "海南": "海南省",
    "四川": "四川省",
    "贵州": "贵州省",
    "云南": "云南省",
    "陕西": "陕西省",
    "甘肃": "甘肃省",
    "青海": "青海省",
    "内蒙古": "内蒙古自治区",
    "广西": "广西壮族自治区",
    "西藏": "西藏自治区",
    "宁夏": "宁夏回族自治区",
    "新疆": "新疆维吾尔自治区",
}
_PROVINCE_PATTERN = re.compile(
    r"(" + "|".join(_PROVINCE_ALIASES) + r")(?:省|市|自治区|壮族自治区|回族自治区|维吾尔自治区)?"
)
_CITY_PATTERN = re.compile(r"([\u4e00-\u9fa5]{2,8}?(?:市|自治州|州|盟))")
_DISTRICT_PATTERN = re.compile(r"([\u4e00-\u9fa5]{2,10}?(?:区|县|旗))")
# 非标准行政区划（开发区/高新区/园区等）不作为区县
_DISTRICT_EXCLUDE = ("开发", "高新", "园区", "工业", "示范")

_MUNICIPALITIES = {"北京市", "天津市", "上海市", "重庆市"}


def parse_region(text: str | None) -> tuple[str | None, str | None, str | None]:
    """从地址/地区文本解析 (province, city, district)，解析不出的置 None。"""
    if not text:
        return None, None, None
    text = str(text).strip()
    province = None
    match = _PROVINCE_PATTERN.search(text)
    if match:
        province = _PROVINCE_ALIASES[match.group(1)]
    rest = text[match.end() :] if match else text

    city = None
    city_match = _CITY_PATTERN.search(rest)
    if city_match:
        city = city_match.group(1)
        if province in _MUNICIPALITIES and city == province:
            city = None
    # 直辖市无省级前缀时（如"北京市朝阳区"）兜底
    if province is None:
        for short, full in _PROVINCE_ALIASES.items():
            if full in _MUNICIPALITIES and text.startswith(short):
                province = full
                break

    district = None
    tail = rest[city_match.end() :] if city_match else rest
    for dm in _DISTRICT_PATTERN.finditer(tail):
        name = dm.group(1)
        if any(ex in name for ex in _DISTRICT_EXCLUDE):
            continue
        district = name
        break
    return province, city, district


# ---- 行业映射（简版国标门类：制造业 C 细分 + 软件信息服务业 I）----

INDUSTRY_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "C34",
        "通用设备制造业",
        ("通用设备", "机械制造", "机械加工", "数控设备", "机床", "轴承", "齿轮"),
    ),
    (
        "C35",
        "专用设备制造业",
        ("专用设备", "自动化设备", "智能制造", "矿山机械", "冶金设备", "模具"),
    ),
    ("C36", "汽车制造业", ("汽车零部件", "汽车制造", "整车", "新能源汽车")),
    ("C38", "电气机械和器材制造业", ("电气设备", "电机", "变压器", "电缆", "开关设备", "输配电")),
    (
        "C39",
        "计算机、通信和其他电子设备制造业",
        ("电子设备", "半导体", "集成电路", "通信设备", "电子元器件"),
    ),
    ("C40", "仪器仪表制造业", ("仪器仪表", "仪表", "传感器", "检测设备", "测量仪器")),
    ("C33", "金属制品业", ("金属制品", "钢结构", "五金", "紧固件", "锻造", "铸造")),
    ("C31", "黑色金属冶炼和压延加工业", ("钢铁", "钢材", "冶炼", "轧钢")),
    ("C32", "有色金属冶炼和压延加工业", ("有色金属", "铝业", "铜业", "合金材料")),
    ("C26", "化学原料和化学制品制造业", ("化工", "化学原料", "涂料", "树脂", "助剂")),
    ("C27", "医药制造业", ("医药", "制药", "生物制品", "原料药")),
    ("C29", "橡胶和塑料制品业", ("橡胶", "塑料制品", "注塑", "塑料加工")),
    ("C30", "非金属矿物制品业", ("建材", "水泥", "玻璃", "陶瓷", "新型材料")),
    ("C13", "农副食品加工业", ("食品加工", "农副产品", "粮食加工", "饲料")),
    ("C17", "纺织业", ("纺织", "面料", "印染", "服装")),
    ("C21", "家具制造业", ("家具", "家居制品")),
    ("C22", "造纸和纸制品业", ("造纸", "纸制品", "包装材料", "包装制品")),
    ("C23", "印刷和记录媒介复制业", ("印刷", "印务")),
    ("C24", "文教、工美、体育和娱乐用品制造业", ("文具", "体育用品", "玩具", "工艺品")),
    ("C25", "石油、煤炭及其他燃料加工业", ("石油加工", "炼化", "煤化工")),
    (
        "I65",
        "软件和信息技术服务业",
        ("工业软件", "软件开发", "信息技术", "软件服务", "信息系统", "数字化"),
    ),
    ("I64", "互联网和相关服务", ("互联网", "电商平台", "网络平台")),
    ("I63", "电信、广播电视和卫星传输服务", ("电信", "通信服务", "广播电视")),
)


def infer_industry(texts: list[str | None]) -> tuple[str, str] | None:
    """关键词加权命中（词长加权，长词更具体）取最高分行业；无命中返回 None。"""
    corpus = " ".join(t for t in texts if t)
    if not corpus:
        return None
    best: tuple[int, str, str] | None = None
    for code, name, keywords in INDUSTRY_RULES:
        score = sum(len(kw) for kw in keywords if kw in corpus)
        if score > 0 and (best is None or score > best[0]):
            best = (score, code, name)
    return (best[1], best[2]) if best else None


# ---- 经营状态规范化 ----


def normalize_business_status(text: str | None) -> str | None:
    """登记状态原文归一（存续/注销/吊销/清算），未知保留截断原文。"""
    if not text:
        return None
    text = str(text)
    # 吊销优先于注销："吊销，未注销"应判吊销（更严重的异常状态）
    for key in ("吊销", "清算", "停业", "迁出", "注销"):
        if key in text:
            return key
    if any(key in text for key in ("存续", "在营", "开业", "在册", "正常")):
        return "存续"
    return text.strip()[:64]


# ---- 数据质量分（字段完整率）----

_QUALITY_FIELDS = (
    "credit_code",
    "company_name",
    "company_type",
    "industry_code",
    "province",
    "city",
    "registered_address",
    "registered_capital",
    "establish_date",
    "business_status",
    "business_scope",
    "official_website",
)


def quality_score(company) -> Decimal:
    """字段完整率 * 100（两位小数）：画像字段越全质量分越高。"""
    filled = sum(1 for f in _QUALITY_FIELDS if getattr(company, f, None) not in (None, ""))
    return Decimal(filled * 100) / Decimal(len(_QUALITY_FIELDS))


def enrich_company(company) -> None:
    """画像富集（补空）：行业推断 + 地区解析 + 状态规范化 + 质量分。"""
    if company.industry_code is None:
        industry = infer_industry([company.business_scope, company.company_name])
        if industry:
            company.industry_code, company.industry_name = industry
    if company.province is None and company.registered_address:
        province, city, district = parse_region(company.registered_address)
        company.province = province
        company.city = company.city or city
        company.district = company.district or district
    if company.business_status:
        company.business_status = normalize_business_status(company.business_status)
    company.data_quality_score = quality_score(company)
