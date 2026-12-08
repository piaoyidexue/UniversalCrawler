"""志愿表体检（纯函数）：梯度倒挂 / 比例失衡 / 空位 / 调剂风险。

items 按 sort_order 升序传入，每项为 {min_section, probability, adjust}（字典或对象均可，
按属性回退取值）。返回 {"score": 0-100, "checks": [...]}，level ∈ {error, warning, info}。
"""

import math

from crawler.advisor.constants import (
    HEALTH_MIN_SAFE_ABS,
    HEALTH_MIN_SAFE_FACTOR,
    HEALTH_RUSH_RATIO,
)
from crawler.advisor.policy_engine import validate_plan_structure

_LEVEL_WEIGHTS = {"error": 30, "warning": 10, "info": 2}


def _get(item, key: str, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def check_plan_health(
    items: list,
    mode: str | None,
    volunteer_max: int,
    batch_rule: dict | None = None,
    extra_checks: list[dict] | None = None,
) -> dict:
    """体检：返回检查项列表与健康度评分。

    batch_rule：政策引擎 batch_rule 规则（volunteer_max/adjust 优先，province_mode seed 兜底），
    为 None 时结构校验仅依据 province_mode；extra_checks 附加检查项（如专业级检查），
    与结构校验一并计入评分。
    """
    checks: list[dict] = []

    # 1. ERROR 梯度倒挂：前项位次 > 后项 ×1.15（数值大=位次靠后=更易录取）
    for idx in range(len(items) - 1):
        prev_section = _get(items[idx], "min_section")
        cur_section = _get(items[idx + 1], "min_section")
        if not prev_section or not cur_section:
            continue
        # 整数运算避免浮点误差：prev > cur×1.15 ⇔ prev×100 > cur×115
        if prev_section * 100 > cur_section * 115:
            checks.append(
                {
                    "level": "error",
                    "code": "inversion",
                    "message": f"第 {idx + 1} 志愿位次({prev_section})明显落后于"
                    f"第 {idx + 2} 志愿({cur_section})，将被拦截，建议前移",
                }
            )

    # 2. WARNING 比例失衡
    safe_count = sum(1 for it in items if (_get(it, "probability") or 0) >= 90)
    safe_floor = max(HEALTH_MIN_SAFE_ABS, math.ceil(volunteer_max * HEALTH_MIN_SAFE_FACTOR))
    if safe_count < safe_floor:
        checks.append(
            {
                "level": "warning",
                "code": "safe_shortage",
                "message": f"保底志愿仅 {safe_count} 个（建议至少 {safe_floor} 个），滑档风险高",
            }
        )
    rush_count = sum(
        1 for it in items if _get(it, "tag") == "冲" or (0 < (_get(it, "probability") or 0) < 60)
    )
    if items and rush_count / len(items) > HEALTH_RUSH_RATIO:
        checks.append(
            {
                "level": "warning",
                "code": "rush_excess",
                "message": f"冲刺志愿占比 {rush_count}/{len(items)} 超过 60%，"
                "录取不确定性偏高，建议补充稳妥选择",
            }
        )

    # 3. INFO 空位
    if len(items) < volunteer_max:
        checks.append(
            {
                "level": "info",
                "code": "vacancy",
                "message": f"还可添加 {volunteer_max - len(items)} 个志愿（上限 {volunteer_max}）",
            }
        )

    # 4. 志愿结构校验：上限（章程规则优先，province_mode 兜底）+ 调剂约束
    #    （专业组模式且非保底不服从调剂；章程明文"不服从调剂退档"时升级 ERROR）
    checks.extend(
        validate_plan_structure(items, batch_rule, {"mode": mode, "volunteer_max": volunteer_max})
    )

    # 5. 附加检查项（专业级选科/限制等，一并计入评分）
    if extra_checks:
        checks.extend(extra_checks)

    score = max(0, 100 - sum(_LEVEL_WEIGHTS[c["level"]] for c in checks))
    return {"score": score, "checks": checks}
