from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import re
import shutil
import stat
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A5, landscape
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle

from .extractors import extract_text
from .heuristics import extract_invoice_tax_rate, recognize_invoice_text
from .pairing import extract_filename_pair_info, iter_source_pdf_files, pair_ride_hailing_documents
from .trip_summary import build_trip_daily_breakdown
from .types import InvoiceDateSummary, InvoiceOrganizeRecord, InvoiceOrganizeResult, InvoiceOrganizeSummary


SPECIAL_RENAME_CATEGORIES = {"网约车行程单", "火车票", "高速通行票"}
DOUBLE_PRINT_CATEGORIES = {"火车票", "住宿票"}
TRANSPORT_CATEGORIES = {"网约车", "火车票"}
TOLL_CATEGORIES = {"高速通行票"}
NON_BILLABLE_TOLL_DOCUMENT_CATEGORIES = {"高速通行费行程单"}
LODGING_CATEGORIES = {"住宿票"}
UNKNOWN_DATE_LABEL = "未识别日期"
SUMMARY_ISSUE_COLUMNS = {
    "网约车": ("transport_total",),
    "火车票": ("transport_total",),
    "高速通行票": ("toll_total",),
}


def format_money(value: float) -> str:
    return f"{value:.2f}"


def format_mileage(value: float) -> str:
    """公里保留最多三位小数，整数及初始值不带小数点。"""
    return f"{value:.3f}".rstrip("0").rstrip(".")


def parse_money_text(value: str) -> float:
    text = value.strip().replace(",", "")
    if not text:
        return 0.0
    try:
        return round(float(text), 2)
    except ValueError:
        return 0.0


def get_effective_toll_total(result: InvoiceOrganizeResult) -> float:
    original = {item.issue_date: item.toll_total for item in result.summary.daily_breakdown}
    return round(result.summary.toll_total + sum(
        toll - original.get(date, 0.0)
        for date, (_, toll) in result.private_car_daily_totals.items()
    ), 2)


def get_expense_daily_breakdown(result: InvoiceOrganizeResult, *, for_trip: bool = False) -> list[InvoiceDateSummary]:
    rows = result.trip_daily_breakdown if for_trip and result.trip_daily_breakdown is not None else result.summary.daily_breakdown
    if not result.private_car_daily_totals:
        return rows
    by_date = {item.issue_date: replace(item) for item in rows}
    for date, (_, toll) in result.private_car_daily_totals.items():
        if date not in by_date:
            by_date[date] = InvoiceDateSummary(date, 0, 0, 0, 0, 0, 0, "", 0)
        item = by_date[date]
        item.total = round(item.total - item.toll_total + toll, 2)
        item.toll_total = toll
    return [by_date[date] for date in sorted(by_date)]


def calculate_summary_total(
    result: InvoiceOrganizeResult,
    subsidy_amount: float = 0.0,
    taxi_amount: float = 0.0,
    in_transit_amount: float = 0.0,
) -> float:
    return round(
        result.summary.transport_total
        + taxi_amount
        + get_effective_toll_total(result)
        + result.summary.lodging_total
        + subsidy_amount
        + in_transit_amount
        + sum(subsidy for subsidy, _ in result.private_car_daily_totals.values()),
        2,
    )


def collect_summary_issues(result: InvoiceOrganizeResult) -> tuple[dict[tuple[str, str], list[str]], list[str]]:
    """将问题明细映射到按日期汇总的费用栏位，并保留无法映射的异常。"""
    issues_by_cell: dict[tuple[str, str], list[str]] = defaultdict(list)
    unassigned_issues: list[str] = []

    for record in result.records:
        if record.review_status == "ok" and not record.warnings:
            continue

        identifier = record.number or record.source_file
        reasons = record.warnings or ["需人工复核"]
        issue_text = f"{record.category}（{identifier}）：{'；'.join(reasons)}"
        date_value = record.issue_date or UNKNOWN_DATE_LABEL
        column_keys = SUMMARY_ISSUE_COLUMNS.get(record.category, ())
        if record.category == "住宿票":
            column_keys = (
                ("lodging_public_total",)
                if record.lodging_invoice_type == "普票"
                else ("lodging_amount_total", "lodging_tax_total")
            )

        if not column_keys:
            unassigned_issues.append(issue_text)
            continue

        for column_key in column_keys:
            cell_issues = issues_by_cell[(date_value, column_key)]
            if issue_text not in cell_issues:
                cell_issues.append(issue_text)

    return issues_by_cell, unassigned_issues


def _parse_issue_date(actual_date: str) -> tuple[int, str]:
    if not actual_date:
        return (1, UNKNOWN_DATE_LABEL)
    return (0, actual_date)


def sort_records(records: list[InvoiceOrganizeRecord]) -> None:
    records.sort(key=lambda record: (_parse_issue_date(record.issue_date), record.category, record.source_file))


def summarize_records_by_date(records: list[InvoiceOrganizeRecord]) -> list[InvoiceDateSummary]:
    """按票据实际发生日期归集；字段名为兼容历史数据仍沿用 issue_date。"""
    grouped: dict[str, dict[str, float]] = defaultdict(
        lambda: {
            "transport_total": 0.0,
            "toll_total": 0.0,
            "lodging_amount_total": 0.0,
            "lodging_tax_total": 0.0,
            "lodging_public_total": 0.0,
            "lodging_total": 0.0,
            "ride_times": [],
        }
    )

    for record in records:
        actual_date = record.issue_date or UNKNOWN_DATE_LABEL
        summary_bucket = grouped[actual_date]

        if record.category in TRANSPORT_CATEGORIES:
            summary_bucket["transport_total"] += record.total_amount
        if record.category in TOLL_CATEGORIES:
            summary_bucket["toll_total"] += record.total_amount
        if record.category in LODGING_CATEGORIES:
            if record.lodging_invoice_type == "普票":
                summary_bucket["lodging_public_total"] += record.total_amount
            else:
                summary_bucket["lodging_amount_total"] += record.amount
                summary_bucket["lodging_tax_total"] += record.tax_amount
            summary_bucket["lodging_total"] += record.total_amount
        if record.category == "网约车行程单" and record.ride_start_time and record.ride_end_time:
            summary_bucket["ride_times"].extend([record.ride_start_time, record.ride_end_time])

    rows: list[InvoiceDateSummary] = []
    for actual_date in sorted(grouped, key=_parse_issue_date):
        bucket = grouped[actual_date]
        ride_times = bucket["ride_times"]
        ride_interval = ""
        if len(ride_times) >= 2:
            start_time, end_time = min(ride_times), max(ride_times)
            start_minutes = int(start_time[:2]) * 60 + int(start_time[3:])
            end_minutes = int(end_time[:2]) * 60 + int(end_time[3:])
            if end_minutes >= start_minutes:
                hours = (end_minutes - start_minutes) / 60
                ride_interval = f"打车间隔：{hours:.1f}h（{start_time}-{end_time}）"
        total = bucket["transport_total"] + bucket["toll_total"] + bucket["lodging_total"]
        rows.append(
            InvoiceDateSummary(
                issue_date=actual_date,
                transport_total=round(bucket["transport_total"], 2),
                toll_total=round(bucket["toll_total"], 2),
                lodging_amount_total=round(bucket["lodging_amount_total"], 2),
                lodging_tax_total=round(bucket["lodging_tax_total"], 2),
                lodging_public_total=round(bucket["lodging_public_total"], 2),
                lodging_total=round(bucket["lodging_total"], 2),
                ride_hailing_interval=ride_interval,
                total=round(total, 2),
            )
        )

    return rows


def sanitize_filename_component(value: str) -> str:
    sanitized = value.strip().replace("/", "-").replace("\\", "-").replace(":", "-")
    for invalid_char in '<>"|?*':
        sanitized = sanitized.replace(invalid_char, "")
    return sanitized.strip(" .")


def build_output_directory(base_path: Path) -> Path:
    """在待整理目录内创建固定名称的输出目录，不再追加序号。"""
    return base_path / f"{base_path.name}-NewName"


def clear_readonly_attribute(path: Path) -> None:
    """清除文件或目录的只读属性，兼容 Windows DOS 文件属性。"""
    path.chmod(path.stat().st_mode | stat.S_IWRITE)


def _remove_readonly_and_retry(function, path: str, exception_info) -> None:
    """处理删除旧输出目录时被只读文件阻止的情况。"""
    clear_readonly_attribute(Path(path))
    function(path)


def replace_output_directory(output_directory: Path) -> None:
    """删除已有输出内容，确保每次整理结果完整替换旧版本。"""
    if output_directory.is_dir():
        shutil.rmtree(output_directory, onerror=_remove_readonly_and_retry)
    elif output_directory.exists():
        clear_readonly_attribute(output_directory)
        output_directory.unlink()
    output_directory.mkdir(parents=True, exist_ok=True)


def build_rename_target(
    source_file: str,
    category: str,
    number: str,
    total_amount: float,
    vendor: str,
    issue_date: str,
    output_folder_name: str,
) -> str:
    stem_number = sanitize_filename_component(number) if number else ""
    stem_vendor = sanitize_filename_component(vendor) if vendor else "未识别"
    date_part = issue_date or "未识别日期"
    amount_part = format_money(total_amount)

    if category in {"网约车行程单", "高速通行费行程单"} and stem_number:
        return str(Path(output_folder_name) / f"{stem_number}-{amount_part}行程单.pdf")

    if stem_number:
        base_name = f"{stem_number}-{amount_part}"
    else:
        base_name = f"{stem_vendor}-{date_part}-{amount_part}-【异常需人工符合】"

    if category in SPECIAL_RENAME_CATEGORIES:
        base_name = f"{base_name}-{sanitize_filename_component(category)}"

    return str(Path(output_folder_name) / f"{base_name}.pdf")


def determine_print_copies(category: str, lodging_invoice_type: str = "") -> int:
    if category == "住宿票" and lodging_invoice_type == "普票":
        return 1
    return 2 if category in DOUBLE_PRINT_CATEGORIES else 1


def pair_lookup(results: list) -> dict[str, tuple[str, str]]:
    lookup: dict[str, tuple[str, str]] = {}
    for pair in results:
        lookup[pair.invoice_file] = (pair.match_key, pair.confidence)
        lookup[pair.itinerary_file] = (pair.match_key, pair.confidence)
    return lookup


def reconcile_ride_hailing_invoice_from_itinerary(
    invoice_record: InvoiceOrganizeRecord,
    itinerary_record: InvoiceOrganizeRecord,
) -> bool:
    """用已配对行程单补正网约车发票的异常总额或遗漏税额。

    电子发票文字层偶尔会漏掉总额，或将项目数量 1.00 误作总额；已配对的
    行程单保留实际支付金额。若发票项目金额加税额与行程单一致，或发票总额
    未识别，使用行程单补正总额；只在差额可作为合理税额时补正税额。
    """
    if invoice_record.category != "网约车" or itinerary_record.category != "网约车行程单":
        return False
    if itinerary_record.total_amount <= 0:
        return False

    itinerary_total = round(itinerary_record.total_amount, 2)
    line_total = round(invoice_record.amount + invoice_record.tax_amount, 2)
    if invoice_record.amount > 0 and abs(line_total - itinerary_total) <= 0.02:
        if abs(invoice_record.total_amount - itinerary_total) <= 0.02:
            return False
        invoice_record.total_amount = itinerary_total
        invoice_record.hints.append("价税合计异常，已按配对行程单及项目金额税额补正")
        return True

    if invoice_record.total_amount <= 0:
        invoice_record.total_amount = itinerary_total
        try:
            invoice_text, _, _ = extract_text(Path(invoice_record.source_path), enable_ocr=True)
            tax_rate = extract_invoice_tax_rate(invoice_text)
        except Exception:
            tax_rate = 0.0
        if tax_rate:
            invoice_record.amount = round(itinerary_total / (1 + tax_rate), 2)
            invoice_record.tax_amount = round(itinerary_total - invoice_record.amount, 2)
            invoice_record.hints.append("项目金额未识别，已按票面税率反算金额和税额")
        invoice_record.hints.append("价税合计未识别，已按配对行程单补正")
        return True

    if invoice_record.amount <= 0 or abs(invoice_record.total_amount - invoice_record.amount) >= 0.01:
        return False

    derived_tax = round(itinerary_total - invoice_record.amount, 2)
    if derived_tax <= 0 or derived_tax > invoice_record.amount * 0.25:
        return False

    invoice_record.tax_amount = derived_tax
    invoice_record.total_amount = itinerary_total
    invoice_record.hints.append("价税合计已按配对行程单补正")
    return True


def correct_ride_hailing_amount_from_filename(record_result, file_name: str) -> None:
    _, filename_amount, _ = extract_filename_pair_info(file_name)
    # 文件名只是 OCR 完全无法识别时的兜底。用户下载的原始附件也可能形如
    # “发票号-1.00.pdf”，其中金额并不可靠，绝不能覆盖票面项目行/价税合计
    # 已识别出的真实金额。
    if filename_amount is None or filename_amount <= 0 or record_result.category not in {"网约车", "网约车行程单"}:
        return
    if record_result.total_amount > 0:
        return

    record_result.total_amount = round(filename_amount, 2)

    if record_result.category == "网约车行程单":
        record_result.amount = round(filename_amount, 2)
        record_result.tax_amount = 0.0
        return

    if record_result.amount > 0 and record_result.amount <= record_result.total_amount:
        record_result.tax_amount = round(record_result.total_amount - record_result.amount, 2)
    elif record_result.tax_amount > 0 and record_result.tax_amount <= record_result.total_amount:
        record_result.amount = round(record_result.total_amount - record_result.tax_amount, 2)
    else:
        record_result.amount = record_result.total_amount
        record_result.tax_amount = 0.0


def correct_train_ticket_amount_from_filename(record_result, file_name: str) -> None:
    """以标准命名高铁票文件名中的金额兜底，防止 OCR 漏读小数部分。"""
    if record_result.category != "火车票":
        return

    match = re.search(r"(?:^|[-_])(\d+\.\d{1,2})-(?:火车票|铁路电子客票)\.pdf$", file_name, re.IGNORECASE)
    if not match:
        return

    filename_amount = round(float(match.group(1)), 2)
    if filename_amount <= 0 or abs(record_result.total_amount - filename_amount) < 0.01:
        return

    record_result.total_amount = filename_amount
    record_result.amount = filename_amount
    record_result.tax_amount = 0.0
    record_result.matched_rules["total_amount"] = "高铁票文件名金额校正"
    record_result.matched_rules["amount"] = "高铁票文件名金额校正"


EXPECTED_BUYER_TAX_ID = "91320594688334374M"
TAX_ID_REVIEW_EXEMPT_CATEGORIES = {
    "火车票",
    "机票",
    "网约车行程单",
    "高速通行费行程单",
}


def build_review_warnings(
    number: str,
    category: str,
    amount: float,
    total_amount: float,
    pair_status: str,
    buyer_tax_id: str,
    lodging_invoice_type: str,
) -> list[str]:
    warnings: list[str] = []
    if not number and category not in {"网约车行程单", *NON_BILLABLE_TOLL_DOCUMENT_CATEGORIES, "火车票"}:
        warnings.append("缺少发票号码")
    if total_amount <= 0:
        warnings.append("总金额未识别")
    if category == "待核验":
        warnings.append("票据类型待核验")
    if category == "网约车行程单" and pair_status == "unpaired":
        warnings.append("网约车行程单未配对")
    if category == "网约车" and total_amount <= 0 and amount <= 0:
        warnings.append("网约车金额未识别")
    if category not in TAX_ID_REVIEW_EXEMPT_CATEGORIES:
        if not buyer_tax_id:
            warnings.append("购买方统一社会信用代码/纳税人识别号未识别")
        elif buyer_tax_id != EXPECTED_BUYER_TAX_ID:
            warnings.append(f"购买方税号不匹配：{buyer_tax_id}")
    if category == "住宿票" and lodging_invoice_type == "待核验":
        warnings.append("住宿发票类型（专票/普票）待核验")
    return warnings


def resolve_duplicate_rename_targets(records: list[InvoiceOrganizeRecord]) -> None:
    counts = Counter(record.rename_target for record in records)
    next_index: dict[str, int] = {}

    for record in records:
        if counts[record.rename_target] == 1:
            continue

        original_target = record.rename_target
        next_index[original_target] = next_index.get(original_target, 0) + 1
        original_path = Path(original_target)
        stem = original_path.stem
        suffix = original_path.suffix
        record.rename_target = str(original_path.parent / f"{stem}_{next_index[original_target]}{suffix}")
        record.warnings.append("重命名目标重复，已追加序号")
        if record.review_status == "ok":
            record.review_status = "review_required"


def _build_table_style(include_header: bool = True) -> TableStyle:
    commands: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("LEADING", (0, 0), (-1, -1), 10),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D5DFEA")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if include_header:
        commands.extend(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9F3F9")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#17324D")),
            ]
        )
    return TableStyle(commands)


def format_display_date(date_value: str) -> str:
    parts = date_value.split("-")
    if len(parts) != 3:
        return date_value
    try:
        year, month, day = (int(part) for part in parts)
    except ValueError:
        return date_value
    return f"{year}-{month}-{day}"


def build_trip_summary_title(result: InvoiceOrganizeResult) -> str:
    dates = [item.issue_date for item in get_expense_daily_breakdown(result) if item.issue_date and item.issue_date != UNKNOWN_DATE_LABEL]
    folder_name = Path(result.source_directory).name or "出差"

    if not dates:
        date_part = "未识别日期"
    else:
        unique_dates = sorted(set(dates), key=_parse_issue_date)
        if len(unique_dates) == 1:
            date_part = format_display_date(unique_dates[0])
        else:
            date_part = f"{format_display_date(unique_dates[0])}至{format_display_date(unique_dates[-1])}"

    return f"{date_part} {folder_name}出差清单"


def export_summary_sheet(
    result: InvoiceOrganizeResult,
    subsidy_amount: float = 0.0,
    taxi_amount: float = 0.0,
    travel_in_transit: str = "",
    daily_manual_values: dict[str, tuple[str, float, float]] | None = None,
) -> InvoiceOrganizeResult:
    output_directory = Path(result.output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)

    summary_pdf_path = output_directory / "汇总清单.pdf"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))

    document = SimpleDocTemplate(
        str(summary_pdf_path),
        pagesize=landscape(A5),
        leftMargin=20,
        rightMargin=20,
        topMargin=24,
        bottomMargin=24,
        title=build_trip_summary_title(result),
    )
    title_style = ParagraphStyle(
        "TitleStyle",
        fontName="STSong-Light",
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#17324D"),
        spaceAfter=10,
    )
    body_style = ParagraphStyle(
        "BodyStyle",
        fontName="STSong-Light",
        fontSize=7.2,
        leading=9,
        textColor=colors.HexColor("#24384E"),
        wordWrap="CJK",
        splitLongWords=True,
    )
    header_style = ParagraphStyle(
        "HeaderStyle",
        fontName="STSong-Light",
        fontSize=6.2,
        leading=7.5,
        textColor=colors.HexColor("#17324D"),
        alignment=1,
        wordWrap="CJK",
        splitLongWords=True,
    )
    section_style = ParagraphStyle(
        "SectionStyle",
        fontName="STSong-Light",
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#17324D"),
        spaceBefore=8,
        spaceAfter=6,
    )

    daily_breakdown = get_expense_daily_breakdown(result, for_trip=True)
    manual_values = daily_manual_values or {}
    # 私车自动新增的日期可能还填写了出租车/补贴；取消私车后仍须保留这些费用。
    known_dates = {item.issue_date for item in daily_breakdown}
    extra_dates = [date for date, values in manual_values.items() if date not in known_dates and any(values)]
    if extra_dates:
        daily_breakdown = sorted(
            [*daily_breakdown, *(InvoiceDateSummary(date, 0, 0, 0, 0, 0, 0, "", 0) for date in extra_dates)],
            key=lambda item: item.issue_date,
        )
    summary_issues, unassigned_issues = collect_summary_issues(result)
    daily_rows = [["日期", "大众运输", "出租车费用", "过路费", "住宿费", "税金", "在途", "出差补贴", "备注"]]
    subsidy_total = 0.0
    taxi_total = 0.0
    in_transit_total = 0.0
    for item in daily_breakdown:
        item_travel_in_transit, item_taxi_amount, item_subsidy_amount = manual_values.get(item.issue_date, ("", 0.0, 0.0))
        taxi_total += item_taxi_amount
        subsidy_total += item_subsidy_amount
        in_transit_total += parse_money_text(item_travel_in_transit)
        note_parts = [item.ride_hailing_interval]
        for column_key in ("transport_total", "toll_total", "lodging_amount_total", "lodging_tax_total", "lodging_public_total"):
            note_parts.extend(summary_issues.get((item.issue_date, column_key), []))
        lodging_fee = item.lodging_amount_total + item.lodging_public_total
        daily_rows.append(
            [
                item.issue_date,
                format_money(item.transport_total),
                format_money(item_taxi_amount) if item_taxi_amount else "",
                format_money(item.toll_total),
                format_money(lodging_fee),
                format_money(item.lodging_tax_total),
                item_travel_in_transit,
                format_money(item_subsidy_amount) if item_subsidy_amount else "",
                "；".join(part for part in note_parts if part),
            ]
        )
    daily_rows.append(
        [
            "小计",
            format_money(result.summary.transport_total + taxi_total),
            format_money(taxi_total),
            format_money(get_effective_toll_total(result)),
            format_money(result.summary.lodging_amount_total + result.summary.lodging_public_total),
            format_money(result.summary.lodging_tax_total),
            "",
            format_money(subsidy_total + in_transit_total),
            "",
        ]
    )
    effective_taxi_amount = taxi_amount if taxi_amount else taxi_total
    effective_in_transit_amount = in_transit_total
    daily_rows.append(["总计", format_money(calculate_summary_total(result, subsidy_amount, effective_taxi_amount, effective_in_transit_amount)), "", "", "", "", "", "", ""])
    has_private_car = bool(result.private_car_daily_totals)
    if has_private_car:
        daily_rows[0].insert(3, "私车公用补贴")
        for row, item in zip(daily_rows[1:], daily_breakdown):
            amount = result.private_car_daily_totals.get(item.issue_date, (0.0, 0.0))[0]
            row.insert(3, format_money(amount))
        daily_rows[-2].insert(3, format_money(sum(value[0] for value in result.private_car_daily_totals.values())))
        daily_rows[-1].insert(3, "")
    # 无私车明细时仍显示0公里。此列只展示使用里程，不改任何金额或总计。
    mileage_column = 4 if has_private_car else 3
    daily_rows[0].insert(mileage_column, "私车公用里程（公里）")
    for row, item in zip(daily_rows[1:], daily_breakdown):
        row.insert(mileage_column, format_mileage(result.private_car_daily_mileage.get(item.issue_date, 0.0)))
    mileage_total = sum(result.private_car_daily_mileage.get(date, 0.0) for date in {item.issue_date for item in daily_breakdown})
    daily_rows[-2].insert(mileage_column, format_mileage(mileage_total))
    daily_rows[-1].insert(mileage_column, "")
    subtotal_row_index = len(daily_breakdown) + 1

    daily_table_style = _build_table_style()
    daily_table_style.add("FONTSIZE", (0, 0), (-1, -1), 7.2)
    daily_table_style.add("LEADING", (0, 0), (-1, -1), 9)
    daily_table_style.add("LEFTPADDING", (0, 0), (-1, -1), 3)
    daily_table_style.add("RIGHTPADDING", (0, 0), (-1, -1), 3)
    daily_table_style.add("TOPPADDING", (0, 0), (-1, -1), 3)
    daily_table_style.add("BOTTOMPADDING", (0, 0), (-1, -1), 3)
    summary_column_indexes = {
        "transport_total": 1,
        "toll_total": 3,
        "lodging_amount_total": 4,
        "lodging_tax_total": 5,
        "lodging_public_total": 4,
    }
    inserted_columns = 2 if has_private_car else 1
    summary_column_indexes = {key: index + (inserted_columns if index >= 3 else 0) for key, index in summary_column_indexes.items()}
    if unassigned_issues:
        daily_rows[-2][-1] = f"未归类异常：{len(unassigned_issues)} 项（详见明细列表）"

    checklist_rows = [
        ["□ 填写TQM报销"],
        ["□ PDF文件上传"],
        ["□ 考勤申请"],
    ]
    wrapped_daily_rows = [
        [Paragraph(escape(str(value)), header_style if row_index == 0 else body_style) for value in row]
        for row_index, row in enumerate(daily_rows)
    ]
    daily_table_flowables = []
    max_data_rows_per_page = 8
    for start_row_index in range(1, len(wrapped_daily_rows), max_data_rows_per_page):
        end_row_index = min(start_row_index + max_data_rows_per_page, len(wrapped_daily_rows))
        chunk_rows = [wrapped_daily_rows[0], *wrapped_daily_rows[start_row_index:end_row_index]]
        chunk_style = TableStyle(daily_table_style.getCommands())

        if start_row_index <= subtotal_row_index < end_row_index:
            local_row_index = subtotal_row_index - start_row_index + 1
            chunk_style.add("BACKGROUND", (1, local_row_index), (1, local_row_index), colors.HexColor("#F9E3B8"))
            chunk_style.add("TEXTCOLOR", (1, local_row_index), (1, local_row_index), colors.HexColor("#8A4B12"))
            chunk_style.add("FONTNAME", (1, local_row_index), (1, local_row_index), "STSong-Light")
            chunk_style.add("FONTSIZE", (1, local_row_index), (1, local_row_index), 8.5)

        for row_index in range(start_row_index, min(end_row_index, subtotal_row_index)):
            item = daily_breakdown[row_index - 1]
            local_row_index = row_index - start_row_index + 1
            for column_key, column_index in summary_column_indexes.items():
                if summary_issues.get((item.issue_date, column_key)):
                    chunk_style.add("BACKGROUND", (column_index, local_row_index), (column_index, local_row_index), colors.HexColor("#FCE4D6"))
                    chunk_style.add("TEXTCOLOR", (column_index, local_row_index), (column_index, local_row_index), colors.HexColor("#C62828"))
                    chunk_style.add("FONTNAME", (column_index, local_row_index), (column_index, local_row_index), "STSong-Light")

        daily_table_flowables.append(
            Table(
                chunk_rows,
                colWidths=([50, 44, 44, 48, 50, 40, 46, 36, 36, 46, 99] if has_private_car else [50, 48, 48, 50, 42, 48, 42, 42, 48, 121]),
                style=chunk_style,
            )
        )
        if end_row_index < len(wrapped_daily_rows):
            daily_table_flowables.append(PageBreak())

    story = [
        Paragraph(build_trip_summary_title(result), title_style),
        Spacer(1, 10),
        *daily_table_flowables,
        Spacer(1, 10),
        Paragraph("报销流程检查", section_style),
        Table(
            checklist_rows,
            colWidths=[519],
            style=TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("LEADING", (0, 0), (-1, -1), 12),
                    ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#24384E")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D8CDBD")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E7DBCC")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            ),
        ),
        Spacer(1, 8),
        Paragraph(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", body_style),
    ]
    document.build(story)

    result.summary_sheet_pdf = str(summary_pdf_path)
    return result


def organize_invoice_directory(directory: str | Path, *, enable_ocr: bool = False) -> InvoiceOrganizeResult:
    base_path = Path(directory)
    if not base_path.exists() or not base_path.is_dir():
        raise NotADirectoryError(f"目录不存在: {base_path}")

    output_directory = build_output_directory(base_path)
    output_folder_name = output_directory.name
    pair_results = pair_ride_hailing_documents(base_path, enable_ocr=enable_ocr)
    pair_status_lookup = pair_lookup(pair_results)
    records: list[InvoiceOrganizeRecord] = []
    itinerary_texts: dict[str, str] = {}

    for file_path in iter_source_pdf_files(base_path):
        text, text_source, ocr_used = extract_text(file_path, enable_ocr=enable_ocr)
        result = recognize_invoice_text(text, str(file_path))
        if result.category == "网约车行程单":
            itinerary_texts[file_path.name] = text
        result.text_source = text_source
        result.ocr_used = ocr_used
        correct_ride_hailing_amount_from_filename(result, file_path.name)
        correct_train_ticket_amount_from_filename(result, file_path.name)

        pair_key, pair_confidence = pair_status_lookup.get(file_path.name, ("", "unpaired"))
        rename_target = build_rename_target(
            file_path.name,
            result.category,
            result.number,
            result.total_amount,
            result.vendor,
            result.issue_date,
            output_folder_name,
        )
        warnings = build_review_warnings(
            result.number,
            result.category,
            result.amount,
            result.total_amount,
            pair_confidence,
            result.buyer_tax_id,
            result.lodging_invoice_type,
        )
        hints = [f"住宿天数：{result.matched_rules['lodging_stay_days']}"] if result.matched_rules.get("lodging_stay_days") else []
        review_status = "review_required" if warnings else "ok"

        records.append(
            InvoiceOrganizeRecord(
                source_file=file_path.name,
                source_path=str(file_path),
                category=result.category,
                buyer_tax_id=result.buyer_tax_id,
                lodging_invoice_type=result.lodging_invoice_type,
                ride_start_time=result.ride_start_time,
                ride_end_time=result.ride_end_time,
                number=result.number,
                vendor=result.vendor,
                issue_date=result.issue_date,
                amount=result.amount,
                tax_amount=result.tax_amount,
                total_amount=result.total_amount,
                text_source=result.text_source,
                ocr_used=result.ocr_used,
                rename_target=rename_target,
                print_copies=determine_print_copies(result.category, result.lodging_invoice_type),
                printed=False,
                pair_key=pair_key,
                pair_status=pair_confidence,
                review_status=review_status,
                warnings=warnings,
                hints=hints,
            )
        )

    record_by_source_file = {record.source_file: record for record in records}
    for pair in pair_results:
        invoice_record = record_by_source_file.get(pair.invoice_file)
        itinerary_record = record_by_source_file.get(pair.itinerary_file)

        if invoice_record is None or itinerary_record is None:
            continue

        if itinerary_record.category != "网约车行程单":
            continue

        if itinerary_record.issue_date:
            invoice_record.issue_date = itinerary_record.issue_date

        if reconcile_ride_hailing_invoice_from_itinerary(invoice_record, itinerary_record):
            pair.amount = invoice_record.total_amount
            invoice_record.rename_target = build_rename_target(
                invoice_record.source_file,
                invoice_record.category,
                invoice_record.number,
                invoice_record.total_amount,
                invoice_record.vendor,
                invoice_record.issue_date,
                output_folder_name,
            )

        if not invoice_record.number:
            continue

        itinerary_record.rename_target = build_rename_target(
            itinerary_record.source_file,
            itinerary_record.category,
            invoice_record.number,
            itinerary_record.total_amount,
            itinerary_record.vendor,
            itinerary_record.issue_date,
            output_folder_name,
        )

    resolve_duplicate_rename_targets(records)
    sort_records(records)

    summary = InvoiceOrganizeSummary(
        total_files=len(records),
        recognized_files=sum(1 for record in records if record.category != "待核验"),
        review_required=sum(1 for record in records if record.review_status == "review_required"),
        transport_total=round(
            sum(record.total_amount for record in records if record.category in TRANSPORT_CATEGORIES),
            2,
        ),
        toll_total=round(
            sum(record.total_amount for record in records if record.category in TOLL_CATEGORIES),
            2,
        ),
        lodging_amount_total=round(
            sum(
                record.amount
                for record in records
                if record.category in LODGING_CATEGORIES and record.lodging_invoice_type != "普票"
            ),
            2,
        ),
        lodging_tax_total=round(
            sum(
                record.tax_amount
                for record in records
                if record.category in LODGING_CATEGORIES and record.lodging_invoice_type != "普票"
            ),
            2,
        ),
        lodging_public_total=round(
            sum(
                record.total_amount
                for record in records
                if record.category in LODGING_CATEGORIES and record.lodging_invoice_type == "普票"
            ),
            2,
        ),
        lodging_total=round(
            sum(record.total_amount for record in records if record.category in LODGING_CATEGORIES),
            2,
        ),
        daily_breakdown=summarize_records_by_date(records),
    )

    interval_by_date = {
        item.issue_date: item.ride_hailing_interval
        for item in summary.daily_breakdown
        if item.ride_hailing_interval
    }
    for record in records:
        interval_hint = interval_by_date.get(record.issue_date)
        if record.category == "网约车行程单" and interval_hint:
            record.hints.append(interval_hint)

    return InvoiceOrganizeResult(
        source_directory=str(base_path),
        output_directory=str(output_directory),
        applied=False,
        summary_sheet_pdf="",
        summary=summary,
        ride_hailing_pairs=pair_results,
        records=records,
        trip_daily_breakdown=build_trip_daily_breakdown(summary.daily_breakdown, records, pair_results, itinerary_texts),
    )


def apply_organize_result(result: InvoiceOrganizeResult) -> InvoiceOrganizeResult:
    output_directory = Path(result.output_directory)
    replace_output_directory(output_directory)

    for record in result.records:
        source_path = Path(record.source_path)
        target_path = Path(result.source_directory) / record.rename_target
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target_path)
        clear_readonly_attribute(target_path)

    result.applied = True
    return export_summary_sheet(result)