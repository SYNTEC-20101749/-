from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
MANUAL_VERSION = "1.0.17"
MANUAL_DATE = "2026-12-03"
OUTPUT_PATH = ROOT / "docs" / f"发票管理系统操作说明书-v{MANUAL_VERSION}.docx"


def set_cell_shading(cell, color: str) -> None:
    cell_properties = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), color)
    cell_properties.append(shading)


def set_cell_text(cell, value: str, *, bold: bool = False, color: str | None = None) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(value)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(document: Document, headers: list[str], rows: list[list[str]]) -> None:
    table = document.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    for index, header in enumerate(headers):
        set_cell_text(table.rows[0].cells[index], header, bold=True, color="FFFFFF")
        set_cell_shading(table.rows[0].cells[index], "2F6F98")
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            set_cell_text(cells[index], value)
    document.add_paragraph()


def add_bullets(document: Document, items: list[str]) -> None:
    for item in items:
        document.add_paragraph(item, style="List Bullet")


def add_numbered_steps(document: Document, items: list[str]) -> None:
    for item in items:
        document.add_paragraph(item, style="List Number")


def configure_document(document: Document) -> None:
    section = document.sections[0]
    section.top_margin = Cm(2.1)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)

    styles = document.styles
    styles["Normal"].font.name = "Microsoft YaHei"
    styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    styles["Normal"].font.size = Pt(10.5)
    for style_name, size, color in [("Title", 24, "17324D"), ("Heading 1", 16, "17324D"), ("Heading 2", 13, "2F6F98")]:
        style = styles[style_name]
        style.font.name = "Microsoft YaHei"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)


def add_title_page(document: Document) -> None:
    document.add_paragraph()
    document.add_paragraph()
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("发票管理系统\n操作说明书")
    run.bold = True
    run.font.name = "Microsoft YaHei"
    run.font.size = Pt(27)
    run.font.color.rgb = RGBColor(23, 50, 77)

    subtitle = document.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.add_run(f"版本：v{MANUAL_VERSION}\n适用对象：日常出差发票整理、汇总、打印及归档人员")
    document.add_paragraph()
    note = document.add_paragraph()
    note.alignment = WD_ALIGN_PARAGRAPH.CENTER
    note.add_run("本说明书覆盖桌面版主要功能与标准操作流程。")
    document.add_page_break()


def build_manual() -> None:
    document = Document()
    configure_document(document)
    add_title_page(document)

    document.add_heading("目录", level=1)
    add_bullets(document, [
        "1. 软件简介与适用范围",
        "2. 启动前准备",
        "3. 标准操作流程：分析、确认、打印、归档",
        "4. 页面与功能说明",
        "5. 网约车行程单与每日打车间隔",
        "6. 汇总清单、打印与 Excel 归档",
        "7. 设置：打印机、开机自启动与报销周期闪烁",
        "8. 私车公用行程与费用",
        "9. QQ 邮箱发票抓取",
        "10. 手动汇总模式",
        "11. 异常处理与常见问题",
        "12. 数据、域控部署与使用注意事项",
    ])
    document.add_page_break()

    document.add_heading("1. 软件简介与适用范围", level=1)
    document.add_paragraph(
        "发票管理系统用于将一个出差或报销周期内的 PDF 发票集中整理。系统会识别票据类别、实际发生日期、金额、税额、购方税号等信息，"
        "自动生成重命名文件、按日期汇总清单、打印队列及 Excel 归档文件。"
    )
    document.add_heading("1.1 主要能力", level=2)
    add_bullets(document, [
        "扫描指定文件夹内的 PDF；优先读取 PDF 文本层，文本不足时自动使用本地 OCR 识别。",
        "识别网约车、网约车行程单、火车票、高速通行票、住宿票等常用票据。",
        "住宿发票以住宿项目强特征识别，避免因地址含高铁、铁路等文字误判为火车票。",
        "自动匹配网约车发票与行程单，行程单不重复计入交通费用。",
        "识别高速通行费电子发票的发票号码并避免误用发票代码；高速通行费行程单将与对应发票使用同一发票号码命名。",
        "按实际发生日期汇总大众运输、出租车费用、过路费、住宿不含税金额、住宿税额、住宿合计、在途及出差补贴。",
        "自动生成汇总清单 PDF、横向 A5 的汇总合成 PDF、整理后的 PDF 副本、可打印队列和发票打印汇总档案 Excel。",
        "对购方统一社会信用代码、住宿票种、未配对行程单、金额或发票号码缺失等情况给出复核提示。",
        "支持填写私车公用行程、按里程自动计算补贴，并导出财务模板 Excel。",
        "按日期同步私车公用里程；汇总清单及Excel归档显示公里数，里程不参与金额计算。",
        "可设定工作日与假日出差补贴金额，自动填入开关及金额具有记忆性，表格仍可手动修改。",
        "可选通过 QQ 邮箱 IMAP 抓取发票 PDF，下载后自动分析整理。",
    ])
    document.add_heading("1.2 支持的票据与计费规则", level=2)
    add_table(document, ["票据类别", "汇总处理", "打印份数", "说明"], [
        ["网约车发票", "计入大众运输", "1", "与行程单配对后，以发票金额计费。"],
        ["网约车行程单", "不计入费用", "1", "用于配对及统计每日打车间隔。"],
        ["火车票", "计入大众运输", "2", "系统按实际乘车日期汇总。"],
        ["高速通行票", "计入过路费", "1", "按实际通行日期汇总。"],
        ["住宿票", "计入住宿金额", "2", "区分专票、普票；专票可显示不含税金额和税额。"],
    ])

    document.add_heading("2. 启动前准备", level=1)
    document.add_heading("2.1 文件准备", level=2)
    add_bullets(document, [
        "将本次出差需要处理的 PDF 发票和网约车行程单放入同一个文件夹。建议一个文件夹只放一趟出差或一个报销批次的文件。",
        "不要将旧的“汇总清单.pdf”放在待处理目录中；系统会在输出目录重新生成汇总清单。",
        "网约车行程单应与对应网约车发票一并放入目录。文件名中包含编号、金额、“发票”或“行程单”时，匹配准确率更高。",
        "请保持 PDF 可正常打开。扫描件允许使用，但识别结果需在明细表中复核。",
    ])
    document.add_heading("2.2 建议的目录示例", level=2)
    document.add_paragraph("示例：D:\\出差报销\\2026-07杭州出差\\，其中放置火车票、住宿发票、网约车发票和滴滴行程单 PDF。")
    document.add_paragraph("执行分析后，系统会在该目录下创建“原文件夹名称-NewName”输出目录，并覆盖同名旧输出内容。")
    document.add_heading("3. 标准操作流程", level=1)
    document.add_paragraph("建议每次按以下顺序操作，以确保汇总、打印和归档使用的是同一批识别结果。")
    add_numbered_steps(document, [
        "启动“发票管理系统”。",
        "点击“选择文件夹”，选择存放本次 PDF 发票的目录。",
        "点击“分析汇总”。系统会识别票据、进行网约车配对、生成重命名副本与“汇总清单.pdf”。处理期间请不要关闭软件。",
        "在“发票明细”中检查类别、日期、金额、购方税号及提示。出现黄色提示或“待复核”时，请按原始 PDF 人工确认。",
        "如需补录出租车费用、在途或出差补贴，点击“填写补贴/出租车”，填写后点击“确认补贴/出租车”。",
        "点击“生成汇总清单并打开”，生成并查看 Excel 归档文件。",
        "确认无误后，点击“一键打印”打印汇总清单和全部整理后的 PDF；或点击“只打印汇总清单”。",
        "如需备份整理后的 PDF，点击“打开输出目录”；如需上传公共盘，点击“pdf上传到局域公共盘”。",
    ])

    document.add_heading("4. 页面与功能说明", level=1)
    document.add_heading("4.1 操作步骤区域", level=2)
    add_table(document, ["按钮", "用途", "操作提示"], [
        ["选择文件夹", "选择待识别 PDF 所在目录", "切换目录后应重新执行分析汇总。"],
        ["分析汇总", "识别、配对、重命名并生成汇总 PDF", "会创建或覆盖“目录名-NewName”输出目录。"],
        ["填写补贴/出租车", "显示按日期汇总表", "用于填写系统无法从票据中得出的费用。"],
        ["生成汇总清单并打开", "生成发票打印汇总档案.xlsx", "会覆盖当前来源目录内同名归档文件。"],
        ["打开输出目录", "打开整理后的 PDF 文件夹", "需先完成分析汇总。"],
        ["pdf上传到局域公共盘", "复制输出目录内的票据 PDF 到指定公共盘", "按发票号码筛选票据及配套行程单，不上传汇总文件。"],
        ["一键打印", "打印汇总清单和全部票据", "纸张为 A5；住宿票、火车票默认打印 2 份。"],
        ["手动填写汇总", "不使用票据识别结果，手工新建按日期汇总", "进入后将不使用当前分析数据。"],
        ["只打印汇总清单", "仅打印汇总清单 PDF", "适用于重新打印封面汇总表。"],
        ["出差单填写", "打开公司出差单填写入口", "需要网络及相应登录权限。"],
        ["邮箱发票抓取", "抓取 QQ 邮箱中的发票 PDF 并自动整理", "需先在 QQ 邮箱开启 IMAP/SMTP 服务并填写授权码；入口可由部署配置控制显示。"],
    ])

    document.add_heading("4.2 发票明细表", level=2)
    document.add_paragraph("发票明细表用于处理前复核。每一行对应一个原始 PDF。重点列说明如下：")
    add_table(document, ["列名", "含义", "复核要点"], [
        ["日期", "票据实际发生日期", "应与行程、入住、通行或乘车日期一致。"],
        ["类别", "系统识别的票据类型", "“待核验”需人工检查。"],
        ["总额/金额/税额", "票据金额字段", "住宿专票应重点检查金额与税额。"],
        ["供应商/平台", "销售方或出行平台", "用于辅助网约车配对与人工核对。"],
        ["发票号", "识别出的发票号码", "缺失时会显示复核提示。"],
        ["重命名文件名", "输出目录中使用的新文件名", "无法取得发票号码时会加入【异常需人工符合】标识。"],
        ["配对状态", "网约车发票与行程单的匹配可信度", "未配对行程单需要人工确认。"],
        ["复核状态/提示", "系统提醒信息", "包括税号、住宿票种、金额和每日打车间隔等。"],
    ])

    document.add_heading("4.3 按日期汇总表", level=2)
    document.add_paragraph("点击“填写补贴/出租车/地铁/私车公用”后显示。系统自动写入的票据列不可修改；出租车费用、在途和出差补贴可按日期填写。私车公用补贴及里程列由下方私车行程自动汇总，不在这两列手工填写。")
    add_table(document, ["列", "来源或填写方式"], [
        ["日期", "系统按实际发生日期归集；手动汇总模式下可自行填写。"],
        ["大众运输", "自动汇总网约车发票及火车票。"],
        ["出租车费用", "人工填写的非网约车出租车费用。"],
        ["过路费", "自动汇总高速通行票。"],
        ["住宿不含税/税额/合计", "自动汇总住宿票。"],
        ["在途", "人工填写在途金额或说明；可参与汇总。"],
        ["出差补贴", "按右上方“补贴金额设定”自动填写，仍可手动修改或清零；点击确认后写入汇总清单。"],
        ["私车公用补贴", "初始为0，由下方私车公用行程按相同日期自动汇总；未匹配日期不计入。"],
        ["私车公用里程（公里）", "初始为0，按结束与出发里程差同日累加，最多三位小数；只供展示，不参与费用总计。"],
    ])

    document.add_heading("5. 网约车行程单与每日打车间隔", level=1)
    document.add_paragraph(
        "系统会从滴滴等网约车行程单的“上车时间”表格中读取当天各笔行程时间。对于同一天的所有行程单，"
        "系统计算最早上车时间与最晚上车时间的差值，并以小时显示。"
    )
    document.add_heading("5.1 计算规则", level=2)
    add_bullets(document, [
        "识别行程单中的时间格式，例如“07-20 07:54 周一”“07-20 18:35 周一”。",
        "同一份行程单存在多笔行程时，先取该行程单中的最早和最晚时间。",
        "同一日期存在多份行程单时，再取全部行程单中的最早和最晚时间。",
        "例如：最早上车时间为 07:54、最晚上车时间为 18:35，间隔为 10 小时 41 分钟，显示为“打车间隔：10.7h（07:54-18:35）”。",
        "每日打车间隔仅显示在“网约车行程单”对应行的“提示”栏，不显示在普通“网约车发票”行。",
        "该间隔同时写入 Excel 归档的“备注”列，便于报销复核。",
    ])
    document.add_heading("5.2 无法识别时间时", level=2)
    add_bullets(document, [
        "确认行程单 PDF 内是否含“上车时间”及具体时间；若为模糊扫描件，建议重新导出清晰 PDF。",
        "确认行程单与对应发票在同一待处理目录内。",
        "重新执行“分析汇总”后检查行程单的提示栏。",
        "若仍无法识别，可在报销资料中人工备注，系统不会因无法计算时间间隔而停止其他发票整理。",
    ])

    document.add_heading("6. 汇总清单、打印与 Excel 归档", level=1)
    document.add_heading("6.1 汇总清单 PDF", level=2)
    document.add_paragraph("分析完成后，输出目录会生成“汇总清单.pdf”。内容包括按日期汇总表、备注列和报销流程检查项。备注列会显示每日打车间隔。")
    document.add_paragraph("同时会生成“汇总合成.pdf”，该文件按实际打印顺序合并汇总清单及各票据，使用横向 A5 版面，便于预览、留存或统一打印。")
    document.add_heading("6.2 打印", level=2)
    add_bullets(document, [
        "点击“一键打印”前，先在“设定 → 打印机设定”中选择可用打印机。",
        "一键打印会先打印 1 份汇总清单，再按各票据的默认份数打印整理后的 PDF。",
        "默认打印规则：住宿票和火车票各 2 份；其他票据 1 份。",
        "打印机不可用、未设置默认打印机或纸张设置异常时，系统会显示提示。",
    ])
    document.add_heading("6.3 Excel 归档", level=2)
    document.add_paragraph("点击“生成汇总清单并打开”后，系统会在来源目录生成“发票打印汇总档案.xlsx”，若已有同名文件将覆盖。归档文件包含出差日期、来源与输出目录、打印数量、各类费用、总计和备注。")
    add_bullets(document, [
        "备注列：写入“日期：打车间隔：xh（最早-最晚）”。",
        "“住宿费”=住宿专票不含税金额+住宿普票全额；“税金”仅记录住宿专票税额。",
        "私车公用里程显示于归档末列，不参与补贴、其他费用或总计计算。",
        "Excel 用于归档与复核，不替代原始 PDF 发票。",
    ])
    document.add_heading("6.4 公共盘上传", level=2)
    add_numbered_steps(document, [
        "完成分析汇总后，点击“pdf上传到局域公共盘”。",
        "在弹窗中确认待上传文件列表，填写或点击“选择文件夹”选择目标公共盘路径。列表会包含文件名含已识别发票号码的票据 PDF 及配套网约车行程单。",
        "点击 YES 后，系统复制票据 PDF 到目标目录；“汇总清单.pdf”和“汇总合成.pdf”不会被上传。",
        "上传成功后，系统会记住本次目标路径，下次自动带出。",
    ])

    document.add_heading("7. 设置：打印机、开机自启动与报销周期闪烁", level=1)
    document.add_heading("7.1 打开设置", level=2)
    document.add_paragraph("从顶部菜单选择“设定”，打印机、开机自启动和报销周期闪烁均通过独立设定弹窗进行配置。")
    document.add_heading("7.2 打印机设定", level=2)
    add_numbered_steps(document, [
        "从顶部菜单选择“设定 → 打印机设定”。",
        "点击“选择打印机”。",
        "从 Windows 当前可用打印机列表选择目标设备。",
        "系统会保存选择，下次启动继续使用；如设备变更，请重新选择。",
    ])
    document.add_heading("7.3 开机自启动", level=2)
    add_bullets(document, [
        "从顶部菜单选择“设定 → 开机自启动”，勾选“开启开机自启动”。",
        "开启后，当前 Windows 用户登录时将自动启动本软件。",
        "取消勾选即可关闭，不影响已生成的汇总、归档或设置。",
        "此功能使用当前用户的 Windows 启动项，无需管理员权限。",
    ])

    document.add_heading("7.4 报销周期提醒闪烁", level=2)
    add_bullets(document, [
        "从顶部菜单选择“设定 → 报销周期闪烁设定”。",
        "勾选“开启报销周期提醒闪烁”后，报销截止日期剩余 10 天或更少时，顶部提醒会闪烁。",
        "取消勾选即可关闭闪烁；红色临界提醒仍会保留。设置会自动保存。",
    ])

    document.add_heading("7.5 补贴金额设定", level=2)
    add_numbered_steps(document, [
        "展开按日期汇总表，点击右上方“补贴金额设定”按钮。",
        "“自动填入出差补贴金额”首次默认勾选；只有勾选时，工作日与假日金额框才可编辑。",
        "工作日补贴默认250元，假日补贴默认600元，可修改为非负金额，保留最多两位小数。",
        "点击“保存”后记忆金额及勾选状态，重新打开或重启仍使用上次保存值；取消不会改变已保存设置。",
        "未勾选时，默认补贴为0；关闭开关不会清除已保存的金额。",
        "保存设置只更新尚未手动修改的补贴；表格中已手动填写、清空或清零的金额不被覆盖。",
        "确认当前补贴金额后，点击“确认补贴/出租车”更新汇总PDF；归档与打印使用当前栏位金额。",
    ])

    document.add_heading("8. 私车公用行程与费用", level=1)
    document.add_paragraph("展开“填写补贴/出租车”区域后，勾选“私车公用”显示私车行程表。填写每次行程日期、目的地、起止时间及出发/结束里程表读数；系统自动计算行驶里程和补贴金额。车牌及默认使用者会在当前 Windows 用户设置中记忆。")
    add_table(document, ["项目", "规则与填写说明"], [
        ["里程与补贴", "行驶里程＝结束里程－出发里程；补贴按1.5元/公里计算，金额四舍五入至分。结束里程不得小于出发里程。"],
        ["汇总里程", "日期汇总、汇总PDF及Excel归档显示同日公里数和小计；里程不计入任何金额计算。"],
        ["新增行/删除选中行", "新增行自动带入最后一行日期，其他行程数据不复制；选中任一单元格后可删除所在行，但最少保留一行。"],
        ["过路（桥）费", "按行程日期同步至日期汇总；若该日期有私车记录，以私车表填写的过路费为准，不再与发票金额重复相加。"],
        ["停车费", "仅导出到私车公用 Excel，不进入日期汇总总计。"],
        ["日期匹配", "只同步到上方日期完全相同的现有汇总行，不自动新增日期；未匹配的费用不会进入汇总 PDF 或归档总计。"],
        ["确认与 Excel", "点击“确认补贴/出租车”前系统会校验行程。有效明细确认后，在输出目录生成财务模板 Excel；模板原件不会被修改。"],
        ["打印", "一键打印可附加当前已确认且仍存在的私车 Excel；私车 Excel 按 A5 横向打印，需要本机安装 Microsoft Excel。修改行程后须重新确认。"],
    ])
    add_bullets(document, [
        "若某行开始和结束里程只填一项，或结束里程小于起始里程，请修正后再确认。里程可输入最多三位小数。",
        "过路费、停车费为非负金额，最多两位小数；空白费用按零处理。",
        "删除行后立即更新同日补贴、里程及过路费，旧Excel打印引用失效，需重新确认生成；历史Excel文件不自动删除。",
        "新增后仅含自动带入日期和默认使用者的备用行不参与导出；已开始填写但尚不完整的行程仍需修正后确认。",
        "取消勾选“私车公用”后，当前私车行程不再参与汇总和打印，但已导出的历史 Excel 文件不会自动删除。",
        "软件刚启动且尚未分析发票时，也可以单独勾选私车公用并确认导出；校验行程后先选择 Excel 保存文件夹。系统会记住上次成功保存的位置，下次仍会弹窗供确认或另选；取消选择不会生成文件。",
        "单独导出只生成私车 Excel，不会创建发票分析结果或汇总日期；已分析发票时仍使用原分析输出目录。",
    ])

    document.add_heading("9. QQ 邮箱发票抓取", level=1)
    add_numbered_steps(document, [
        "点击“邮箱发票抓取”。如看不到此按钮，表示当前发布配置隐藏了该入口。",
        "在 QQ 邮箱网页版的“设置 → 账号”中开启 IMAP/SMTP 服务并按页面提示生成授权码。授权码不是 QQ 登录密码。",
        "填写 QQ 邮箱账号、IMAP 授权码、保存位置及抓取起止日期。日期范围包含起始日和结束日。",
        "点击“确认抓取”。程序会在保存位置创建日期范围文件夹，筛选可识别的发票 PDF，并自动执行分析汇总。",
        "抓取结束后检查发票明细及复核提示；后续确认、打印、归档和上传的操作与本地文件夹流程相同。",
    ])
    add_bullets(document, [
        "首次配置后，邮箱账号和授权码保存在当前 Windows 用户设置中；授权码使用 Windows 当前用户加密，不随发布包上传。可在邮箱抓取窗口点击“初始化”清除已保存账号和授权码。",
        "邮箱抓取需要网络及 QQ 邮箱 IMAP 服务可用。仅抓取可识别的发票或行程单 PDF，普通结算单、付款凭证等非发票文件会被排除。",
        "日期按邮件接收范围筛选；请确认起止日期和保存位置无误，并在后续核对实际票据日期。",
    ])

    document.add_heading("10. 手动汇总模式", level=1)
    add_numbered_steps(document, [
        "点击“手动填写汇总”。如当前已有分析结果，软件会先询问是否切换；确认后当前分析数据不再用于本次手动汇总。",
        "点击“新增日期行”，填写日期及可编辑的费用项目；可新增多日记录，也可删除选中的手动日期行。",
        "填写完成后可使用“只打印汇总清单”打印汇总 PDF，或生成 Excel 归档。",
        "点击“手动填写汇总”退出手动模式；如需恢复票据分析流程，请重新选择目录并执行“分析汇总”。",
    ])
    document.add_paragraph("手动汇总模式用于没有电子票据或需补录历史费用的情况，不会自动识别、配对或重命名票据。请核实手工输入的日期和金额。")

    document.add_heading("11. 异常处理与常见问题", level=1)
    add_table(document, ["现象", "可能原因", "处理方法"], [
        ["分析后没有文件", "选择的目录中没有 PDF", "确认目录正确，且文件扩展名为 .pdf。"],
        ["票据显示待核验", "文本层或 OCR 未能可靠识别类别", "打开原始 PDF 人工确认类别、金额与日期。"],
        ["提示购方税号未识别/不匹配", "票面税号缺失、模糊或不是指定税号", "核对购买方统一社会信用代码，必要时更换清晰 PDF。"],
        ["网约车行程单未配对", "发票与行程单金额/编号不一致或缺少其中一份", "将对应发票与行程单放入同一目录，并核对文件名、金额和日期。"],
        ["没有每日打车间隔", "未识别到行程单上车时间", "使用含上车时间表格的清晰行程单，重新分析。"],
        ["无法打印", "未检测到可用打印机", "在 Windows 中安装或连接打印机，再到设置中选择。"],
        ["公共盘上传失败", "路径不可访问或权限不足", "确认网络、共享路径与写入权限；重新选择目标文件夹。"],
        ["Excel 未更新", "未重新生成归档", "分析完成后再次点击“生成汇总清单并打开”。"],
        ["高速票文件名使用发票代码", "旧版本或旧处理结果", "重新使用更新后的程序处理；以票面“发票号码”为准。"],
        ["私车补贴没有进入日期汇总", "私车行程日期与上方日期汇总行不完全一致", "检查日期是否相同；系统不会自动新增日期行。"],
        ["私车 Excel 打印失败", "电脑未安装 Microsoft Excel，或 Excel/文件访问异常", "安装或修复 Microsoft Excel，关闭占用目标文件的程序后重新确认并打印。"],
        ["邮箱抓取失败", "账号、授权码错误，或 QQ 邮箱 IMAP 服务未开启", "在邮箱窗口查看授权码提示，确认已开启 IMAP/SMTP 服务并使用授权码，而非登录密码。"],
        ["关于窗口无法检查更新", "网络不可用、代理或 GitHub 访问受限", "稍后重试；可使用窗口中的“下载页面”按钮访问正式发布页。"],
    ])

    document.add_heading("12. 数据、域控部署与使用注意事项", level=1)
    add_bullets(document, [
        "系统会复制并重命名 PDF 到输出目录，不直接修改原始 PDF；原始票据仍应妥善保存。",
        "每次分析会替换同一输出目录中的旧内容。若需要保留旧结果，请在重新分析前备份输出目录。",
        "OCR 与规则识别可能受扫描质量、票面版式和文本层完整度影响；报销前必须以原始票据为准进行人工复核。",
        "购方税号、住宿票种、发票号码、金额以及网约车配对状态均属于关键复核项。",
        "请勿将非本次报销的 PDF 混入待处理目录，以免进入汇总或打印队列。",
        "域控环境部署时请使用发布包中的 SYNTEC-InvoiceManager.exe，并保留同级 _internal 文件夹；不要只单独复制 EXE。",
        "域控环境重新打包时，必须在纯英文且无空格的项目路径执行；EXE 文件名必须以 SYNTEC 开头，且禁止启用 UPX 压缩。",
        "发布包版本信息的 CompanyName 与 LegalCopyright 必须包含 SYNTEC，语言代码应使用中性配置 000004B0 / [0, 1200]；打包后确认 _internal 中存在 Python DLL 与 _ctypes 扩展。",
        "域控环境中不要以 ctypes 调用 Windows API 隐藏控制台；GUI 程序应使用 PyInstaller 的 --windowed 参数。",
        "关于页面只检查 GitHub 正式版本并提供下载页面，不会自动下载或安装更新。",
    ])

    document.add_paragraph()
    closing = document.add_paragraph(f"文档版本：v{MANUAL_VERSION}　　生成日期：{MANUAL_DATE}")
    closing.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    closing.runs[0].font.color.rgb = RGBColor(107, 98, 87)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    document.save(OUTPUT_PATH)
    print(OUTPUT_PATH)


if __name__ == "__main__":
    build_manual()
