"""advisor 常量：科类命名、选科编码、冷门专业关键词、城市圈与推荐标签。"""

# type_id 科类启发式命名（数据源无官方名称字段，实测验证：
# 河北本科批 2073 max_total 23.7 万 > 2074 6.4 万 → 2073=物理类；上海仅 type 3=综合）
TYPE_ID_NAMES: dict[int, str] = {
    1: "理科",
    2: "文科",
    3: "综合",
    2073: "物理类",
    2074: "历史类",
}

# type_id -> local_type_name 映射（score_province/score_special 的科类过滤用）
# 老高考 id（1/2/3/5 等）无文理区分字段，不在此表 → 推荐降级 type_limited=true
TYPE_TO_LOCAL_TYPE: dict[int, str] = {
    2073: "物理类",
    2074: "历史类",
}

# sg_sxk 选科编码（实测："物理必选"↔70000、"物理、化学(2科必选)"↔70000,70001）
SUBJECT_CODE_MAP: dict[int, str] = {
    70000: "物理",
    70001: "化学",
    70002: "生物",
    70003: "政治",
    70004: "历史",
    70005: "地理",
}

# 选科简称/别名 -> 标准名（sg_info 文本解析用）
SUBJECT_ALIASES: dict[str, str] = {
    "物": "物理",
    "化": "化学",
    "生": "生物",
    "政": "政治",
    "史": "历史",
    "地": "地理",
    "思想政治": "政治",
}

SUBJECT_NAMES = frozenset(SUBJECT_CODE_MAP.values())

# 冷门专业关键词（组纯度分析与防雷提示；spname 命中即视为冷门）
COLD_SPECIAL_KEYWORDS: tuple[str, ...] = (
    "护理",
    "助产",
    "农学",
    "园艺",
    "植物保护",
    "植物生产",
    "动物医学",
    "动物科学",
    "水产",
    "草业",
    "林学",
    "森林",
    "蚕学",
    "茶学",
    "烟草",
    "种子科学",
    "智慧农业",
    "采矿",
    "矿物",
    "地质",
    "石油工程",
    "油气储运",
    "海洋工程",
    "冶金",
    "金属材料",
    "纺织",
    "轻化",
    "包装工程",
    "印刷",
    "核工程",
    "辐射防护",
    "中外合作",
    "高收费",
    "民族班",
    "预科",
    "定向",
    "边防",
    "乡村振兴",
    "殡葬",
    "家政",
    "老年",
    "档案",
    "图书情报",
    "社会工作",
    "思想政治教育",
    "市场营销",
    "旅游管理",
    "酒店管理",
    "电子商务",
    "物流管理",
    "人力资源",
    "物业管理",
    "文化产业管理",
)

# 城市圈标签：key -> (匹配字段, 匹配值集合)
# city 匹配 college.city_name，province 匹配 college.province_name
CITY_TAGS: dict[str, tuple[str, tuple[str, ...]]] = {
    "first_tier": ("city", ("北京", "上海", "广州", "深圳")),
    "jzh": ("province", ("上海", "江苏", "浙江")),
    "cy": ("province", ("四川", "重庆")),
    "jjj": ("province", ("北京", "天津", "河北")),
}

# 推荐池标签枚举（前端筛选项，与 CITY_TAGS 合并展示）
RECOMMEND_TAGS: tuple[str, ...] = (
    "public",  # 公办（nature_name）
    "985",
    "211",
    "dual_class",  # 双一流
    "subject_a",  # 学科评估 A（gaokao_college_special.xueke_rank_score 以 A 开头）
    "first_tier",
    "jzh",
    "cy",
    "jjj",
)

# 体检阈值
HEALTH_MIN_SAFE_FACTOR = 0.2  # 保底志愿数下限比例
HEALTH_MIN_SAFE_ABS = 5  # 保底志愿数下限绝对值
HEALTH_RUSH_RATIO = 0.6  # 冲刺占比上限
HEALTH_INVERSION_FACTOR = 1.15  # 梯度倒挂判定系数

# ---- 招生政策规则引擎（policy P1）----

# 政策规则六类枚举（对齐六大规则引擎；rule_content JSONB 与 LLM 提取 schema 兼容）
POLICY_TYPES: tuple[str, ...] = (
    "subject_requirement",  # 选科要求
    "batch_rule",  # 批次志愿
    "major_restriction",  # 专业限制（单科/语种/体检/性别）
    "admission_rule",  # 录取规则（分数优先/专业优先/专业级差）
    "bonus_policy",  # 加分政策
    "special_program",  # 专项计划
)

POLICY_TYPE_NAMES: dict[str, str] = {
    "subject_requirement": "选科要求",
    "batch_rule": "批次志愿",
    "major_restriction": "专业限制",
    "admission_rule": "录取规则",
    "bonus_policy": "加分政策",
    "special_program": "专项计划",
}

# 政策来源层级与类型
POLICY_SOURCE_LEVELS: tuple[str, ...] = ("A", "B", "C")  # 官方/官方平台/资讯
POLICY_SOURCE_TYPES: tuple[str, ...] = ("national", "provincial", "university")

# 参与政策解析的新闻类型（gk_news metadata.news_type：章程/简章/政策/计划）
POLICY_NEWS_TYPES: tuple[str, ...] = ("68002", "68000", "68016", "68009")

# 规则审核状态
RULE_REVIEW_PENDING = 0
RULE_REVIEW_APPROVED = 1
RULE_REVIEW_REJECTED = 2

# 解析器置信度门槛：低于此值不落库（避免脏规则）
POLICY_MIN_CONFIDENCE = 0.3

# 高频专业/专业类关键词（章程分段专业名感知）
# 命中"单科/语种/体检/性别"限制条款时，在命中句前后窗口内匹配这些关键词或
# 通用"XX专业/XX类专业"模式，将规则归属到专业粒度（rule_key 内嵌专业名）。
MAJOR_KEYWORDS: tuple[str, ...] = (
    # 医学
    "临床医学",
    "口腔医学",
    "中医学",
    "麻醉学",
    "医学影像",
    "预防医学",
    "药学",
    "护理学",
    # 理工
    "计算机",
    "软件工程",
    "人工智能",
    "电子信息",
    "电气工程",
    "机械",
    "土木",
    "建筑学",
    "自动化",
    "通信工程",
    "材料",
    "化学工程",
    "数学与应用数学",
    "物理学",
    "生物科学",
    # 经管文法
    "法学",
    "经济学",
    "金融学",
    "会计学",
    "国际经济与贸易",
    "工商管理",
    "汉语言文学",
    "新闻",
    "翻译",
    # 外语语种
    "英语",
    "日语",
    "德语",
    "法语",
    "俄语",
    "西班牙语",
    # 师范教育
    "师范",
    "学前教育",
    "小学教育",
    # 艺术体育
    "艺术",
    "体育",
    "运动训练",
    "美术",
    "音乐",
    "舞蹈",
    "表演",
    "播音与主持",
    "设计学",
    # 特殊类型
    "中外合作",
)
