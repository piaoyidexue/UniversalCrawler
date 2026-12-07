"""TaskManager 退出原因 -> 任务终态语义测试。

背景：EOL 验证任务（max_pages=5）采集 4 页后因 CLOSESPIDER_PAGECOUNT 提前收尾，
旧实现将其误标 failed（last_error="spider closed with reason: closespider_pagecount"）。
配置上限触发的退出是任务健康的正常收尾，终态应为 completed。
"""

import pytest
from crawler.core.task_manager import final_status_for_reason


@pytest.mark.parametrize(
    "reason",
    [
        "finished",
        "closespider_pagecount",
        "closespider_itemcount",
        "closespider_timeout",
    ],
)
def test_normal_close_reason_completed(reason: str) -> None:
    """自然结束与配置上限（页数/item 数/超时）触发的退出 -> completed。"""
    assert final_status_for_reason(reason) == "completed"


@pytest.mark.parametrize(
    "reason",
    [
        "shutdown",
        "engine_stopped",
        "dead_signal",
        "closespider_errorcount",
        "memusage_exceeded",
        "",
        "unknown_reason",
    ],
)
def test_abnormal_close_reason_failed(reason: str) -> None:
    """其余退出原因（含异常/错误上限/未知）-> failed，便于异常排查。"""
    assert final_status_for_reason(reason) == "failed"
