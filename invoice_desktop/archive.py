from __future__ import annotations

from datetime import datetime
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill

from python_recognizer.types import InvoiceOrganizeResult
from python_recognizer.workflow import build_trip_summary_title, calculate_summary_total, collect_summary_issues, get_effective_toll_total, get_expense_daily_breakdown


ARCHIVE_HEADERS = [
    "归档时间",
    "出差标题",
    "出差开始日期",
    "出差结束日期",
    "来源目录",
    "输出目录",
    "打印文件数",
    "打印总份数",
    "大众运输",
    "出租车费用",
    "过路费",
    "住宿费",
    "税金",
    "出差补贴",
    "总计",
    "备注",
    "异常提示",
]


def _get_ride_hailing_interval_notes(result: InvoiceOrganizeResult) -> str:
    return "；".join(
        f"{item.issue_date}：{item.ride_hailing_interval}"
        for item in result.summary.daily_breakdown
        if item.ride_hailing_interval
    )


def get_default_archive_path(source_directory: Optional[str | Path] = None) -> Path:
    if source_directory:
        return Path(source_directory) / "发票打印汇总档案.xlsx"
    return Path.home() / "Desktop" / "发票打印汇总档案.xlsx"


def _get_trip_date_range(result: InvoiceOrganizeResult) -> tuple[str, str]:
    dates = [
        item.issue_date
        for item in get_expense_daily_breakdown(result)
        if item.issue_date and item.issue_date != "未识别日期"
    ]
    if not dates:
        return ("", "")

    ordered_dates = sorted(set(dates))
    return (ordered_dates[0], ordered_dates[-1])


def _autosize_columns(worksheet) -> None:
    for column_cells in worksheet.columns:
        values = [str(cell.value) for cell in column_cells if cell.value is not None]
        if not values:
            continue
        max_length = max(len(value) for value in values)
        worksheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 36)


def _ensure_workbook(archive_path: Path, archive_headers: list[str]):
    if archive_path.exists():
        workbook = load_workbook(archive_path)
        worksheet = workbook.active
        if worksheet.max_row == 0:
            worksheet.append(archive_headers)
        elif worksheet.max_row >= 1:
            existing_headers = [worksheet.cell(row=1, column=index + 1).value for index in range(len(archive_headers))]
            if existing_headers != archive_headers:
                worksheet = workbook.create_sheet(title=f"归档{datetime.now().strftime('%Y%m%d%H%M%S')}")
                worksheet.append(archive_headers)
        return workbook, worksheet

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "打印归档"
    worksheet.append(archive_headers)
    return workbook, worksheet


def append_print_archive(
    result: InvoiceOrganizeResult,
    *,
    archive_path: Path | None = None,
    printed_jobs: int,
    unique_files: int,
    taxi_amount: float,
    subsidy_amount: float,
    in_transit_amount: float,
    travel_in_transit: str,
) -> Path:
    """生成当前汇总归档；同名文件存在时覆盖，不追加历史记录。"""
    target_path = archive_path or get_default_archive_path(result.source_directory)
    if target_path.exists():
        target_path.unlink()
    headers = ARCHIVE_HEADERS + (["私车公用补贴"] if result.private_car_daily_totals else []) + ["私车公用里程（公里）"]
    workbook, worksheet = _ensure_workbook(target_path, headers)
    start_date, end_date = _get_trip_date_range(result)
    summary_issues, unassigned_issues = collect_summary_issues(result)
    issue_messages_by_column: dict[str, list[str]] = {}
    for (_, column_key), messages in summary_issues.items():
        issue_messages_by_column.setdefault(column_key, []).extend(messages)
    issue_messages = [message for messages in issue_messages_by_column.values() for message in messages]
    issue_messages.extend(unassigned_issues)

    worksheet.append(
        [
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            build_trip_summary_title(result),
            start_date,
            end_date,
            result.source_directory,
            result.output_directory,
            unique_files,
            printed_jobs,
            round(result.summary.transport_total, 2),
            round(taxi_amount, 2),
            get_effective_toll_total(result),
            round(result.summary.lodging_amount_total + result.summary.lodging_public_total, 2),
            round(result.summary.lodging_tax_total, 2),
            round(subsidy_amount + in_transit_amount, 2),
            calculate_summary_total(result, subsidy_amount, taxi_amount, in_transit_amount),
            _get_ride_hailing_interval_notes(result),
            "；".join(dict.fromkeys(issue_messages)),
        ] + ([round(sum(value[0] for value in result.private_car_daily_totals.values()), 2)] if result.private_car_daily_totals else [])
        + [round(sum(result.private_car_daily_mileage.values()), 3)]
    )

    issue_column_mapping = {
        "transport_total": 9,
        "toll_total": 11,
        "lodging_amount_total": 12,
        "lodging_tax_total": 13,
        "lodging_public_total": 12,
    }
    issue_fill = PatternFill(fill_type="solid", fgColor="FCE4D6")
    issue_font = Font(color="C62828", bold=True)
    data_row = worksheet.max_row
    for column_key, messages in issue_messages_by_column.items():
        column_index = issue_column_mapping.get(column_key)
        if column_index is None:
            continue
        cell = worksheet.cell(row=data_row, column=column_index)
        cell.fill = issue_fill
        cell.font = issue_font
        cell.comment = Comment("\n".join(dict.fromkeys(messages)), "发票管理系统")
    if issue_messages:
        issue_cell = worksheet.cell(row=data_row, column=len(ARCHIVE_HEADERS))
        issue_cell.fill = issue_fill
        issue_cell.font = issue_font

    _autosize_columns(worksheet)
    workbook.save(target_path)
    workbook.close()
    return target_path