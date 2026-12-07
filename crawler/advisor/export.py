"""官方格式导出（openpyxl）：按省份投档模式生成志愿表 xlsx。

模板列按 mode：
- 院校专业组 → 志愿序号|院校代码|院校名称|专业组代码|是否服从调剂|专业代码(空列供手动补)
- 专业+院校   → 志愿序号|院校代码|院校名称|专业组代码|专业代码(空)
- 院校+专业   → 志愿序号|院校代码|院校名称|是否服从调剂

第 1 行为方案摘要行（合并单元格），第 2 行表头，第 3 行起为志愿数据。
"""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill(start_color="2F54EB", end_color="2F54EB", fill_type="solid")
_THIN = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)

# mode -> (列头列表, 列宽)
_MODE_HEADERS: dict[str, tuple[tuple[str, ...], tuple[int, ...]]] = {
    "院校专业组": (
        ("志愿序号", "院校代码", "院校名称", "专业组代码", "是否服从调剂", "专业代码"),
        (10, 14, 28, 14, 12, 14),
    ),
    "专业+院校": (
        ("志愿序号", "院校代码", "院校名称", "专业组代码", "专业代码"),
        (10, 14, 28, 14, 14),
    ),
    "院校+专业": (
        ("志愿序号", "院校代码", "院校名称", "是否服从调剂"),
        (10, 14, 28, 12),
    ),
}

_DEFAULT_HEADERS = _MODE_HEADERS["院校+专业"]


def build_export_xlsx(plan: dict, mode: str, items: list[dict]) -> BytesIO:
    """生成官方格式志愿表，返回 xlsx 字节流。

    plan: {name, province_name, score, rank, type_name}；items 按 sort_order 升序。
    """
    headers, widths = _MODE_HEADERS.get(mode, _DEFAULT_HEADERS)
    wb = Workbook()
    ws = wb.active
    ws.title = "志愿表"

    # 第 1 行：方案摘要
    summary = plan.get("name") or "志愿方案"
    if plan.get("province_name"):
        summary += f"　{plan['province_name']}"
    if plan.get("type_name"):
        summary += f"　{plan['type_name']}"
    if plan.get("score") is not None:
        summary += f"　{plan['score']}分"
    if plan.get("rank") is not None:
        summary += f"　位次{plan['rank']}"
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    cell = ws.cell(row=1, column=1, value=summary)
    cell.font = Font(bold=True, size=12)
    cell.alignment = Alignment(horizontal="left", vertical="center")

    # 第 2 行：表头
    for col, (header, width) in enumerate(zip(headers, widths, strict=True), start=1):
        cell = ws.cell(row=2, column=col, value=header)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _BORDER
        ws.column_dimensions[get_column_letter(col)].width = width

    # 第 3 行起：志愿数据（按 sort_order 升序）
    has_group_col = "专业组代码" in headers
    has_adjust_col = "是否服从调剂" in headers
    has_code_col = "专业代码" in headers
    for row_idx, item in enumerate(items, start=3):
        values: list = [
            item.get("sort_order") or row_idx - 2,
            item.get("code_enroll") or "",
            item.get("school_name") or "",
        ]
        if has_group_col:
            values.append(item.get("special_group") or "")
        if has_adjust_col:
            values.append("是" if item.get("adjust") else "否")
        if has_code_col:
            values.append("")  # 专业代码留空供手动补
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row_idx, column=col, value=value)
            cell.border = _BORDER
            if col != 3:
                cell.alignment = Alignment(horizontal="center", vertical="center")

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer
