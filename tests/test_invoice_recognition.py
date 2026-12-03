from pathlib import Path
import tempfile
import unittest

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

from python_recognizer.heuristics import derive_invoice_category, recognize_invoice_text
from python_recognizer.workflow import organize_invoice_directory


# 保留问题票据的项目行和地址关键词，号码及购销方信息使用测试数据。
LODGING_INVOICE_TEXT = """电子发票（增值税专用发票）
发票号码：12345678901234567890
开票日期：2026年11月28日
购买方信息 名称：测试科技有限公司
统一社会信用代码/纳税人识别号：91320594688334374M
销售方信息 名称：测试酒店管理有限公司
项目名称 规格型号 单 位 数 量 单 价 金 额 税率/征收率 税 额
*生产生活服务*住宿费 天 1 311.9339622641509 311.93 6% 18.72
合计 ¥311.93 ¥18.72
价税合计（大写）叁佰叁拾圆陆角伍分 （小写）¥330.65
销售方地址：经济技术开发区鸿运路2号高铁数字未来城产业园E栋
"""


class InvoiceRecognitionTests(unittest.TestCase):
    def test_special_lodging_invoice_ignores_high_speed_rail_in_address(self):
        result = recognize_invoice_text(LODGING_INVOICE_TEXT, "invoice.pdf")
        self.assertEqual(result.category, "住宿票")
        self.assertEqual(result.lodging_invoice_type, "专票")
        self.assertEqual(result.number, "12345678901234567890")
        self.assertEqual(result.issue_date, "2026-11-28")
        self.assertEqual(result.amount, 311.93)
        self.assertEqual(result.tax_amount, 18.72)
        self.assertEqual(result.total_amount, 330.65)

    def test_lodging_item_variants_override_address_keywords(self):
        for item in ("*生产生活服务*住宿费", "*生活服务*住宿服务", "*住宿服务*房费", "*住宿服务*客房费", "*住宿服务*", "住宿费"):
            for address in ("高铁数字未来城", "铁路大厦", "动车站旁酒店", "出租车服务中心", "高速路口"):
                with self.subTest(item=item, address=address):
                    text = LODGING_INVOICE_TEXT.replace("*生产生活服务*住宿费", item).replace("高铁数字未来城", address)
                    self.assertEqual(recognize_invoice_text(text, "invoice.pdf").category, "住宿票")

    def test_lodging_item_does_not_require_complete_amounts(self):
        text = "电子发票（增值税专用发票） 发票号码：12345678901234567890 项目名称 *生产生活服务*住宿费 销售方地址：高铁数字未来城"
        result = recognize_invoice_text(text, "invoice.pdf")
        self.assertEqual(result.category, "住宿票")
        self.assertEqual(result.lodging_invoice_type, "专票")

    def test_ordinary_lodging_invoice_keeps_ordinary_type(self):
        text = LODGING_INVOICE_TEXT.replace("增值税专用发票", "普通发票")
        result = recognize_invoice_text(text, "invoice.pdf")
        self.assertEqual(result.category, "住宿票")
        self.assertEqual(result.lodging_invoice_type, "普票")
        self.assertEqual(result.total_amount, 330.65)

    def test_conventional_vat_lodging_invoice_uses_item_evidence(self):
        for title in ("增值税专用发票", "增值税普通发票", "增值税电子普通发票"):
            with self.subTest(title=title):
                text = LODGING_INVOICE_TEXT.replace("电子发票（增值税专用发票）", title)
                self.assertEqual(recognize_invoice_text(text, "invoice.pdf").category, "住宿票")

    def test_old_misclassified_filename_does_not_override_lodging_item(self):
        for filename in ("12345678901234567890-330.65-火车票.pdf", "高铁站住宿.pdf"):
            with self.subTest(filename=filename):
                result = recognize_invoice_text(LODGING_INVOICE_TEXT, filename)
                self.assertEqual(result.category, "住宿票")
                self.assertEqual(result.lodging_invoice_type, "专票")

    def test_lodging_start_date_still_overrides_invoice_date(self):
        text = LODGING_INVOICE_TEXT + "入住日期：2026年11月27日 至 2026年11月28日 共1天"
        result = recognize_invoice_text(text, "invoice.pdf")
        self.assertEqual(result.category, "住宿票")
        self.assertEqual(result.issue_date, "2026-11-27")
        self.assertEqual(result.matched_rules["lodging_stay_days"], "1天")

    def test_true_train_ticket_with_hotel_reference_remains_train(self):
        text = "电子发票（中国铁路） 发票号码：12345678901234567890 G1234 2026年11月28日 二等座 票价：¥330.65 备注：到站后前往酒店，住宿费另行开票"
        result = recognize_invoice_text(text, "酒店报销.pdf")
        self.assertEqual(result.category, "火车票")
        self.assertEqual(result.lodging_invoice_type, "")

    def test_itinerary_title_remains_higher_priority(self):
        text = "高德地图—打车—行程单 AMAP ITINERARY\n" + LODGING_INVOICE_TEXT
        self.assertEqual(derive_invoice_category(text, "itinerary.pdf", "高德"), "网约车行程单")

    def test_other_document_categories_are_unchanged(self):
        cases = [
            ("铁路电子客票 G1234 二等座 票价：¥330.65", "火车票"),
            ("电子发票（普通发票） *运输服务*客运服务 价税合计：¥20.00", "网约车"),
            ("滴滴行程单 出发地：酒店 到达地：高铁站", "网约车行程单"),
            ("电子发票（普通发票） *经营租赁*通行费 价税合计：¥20.00", "高速通行票"),
            ("机票 航班 MU1234 航空公司", "机票"),
        ]
        for text, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(derive_invoice_category(text, "invoice.pdf", ""), expected)

    def test_pdf_extraction_and_summary_put_fee_in_lodging_not_transport(self):
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invoice.pdf"
            document = canvas.Canvas(str(path), pagesize=(1000, 600))
            document.setFont("STSong-Light", 10)
            for index, line in enumerate(LODGING_INVOICE_TEXT.splitlines()):
                document.drawString(30, 570 - index * 24, line)
            document.save()

            result = organize_invoice_directory(directory, enable_ocr=False)
            self.assertEqual(len(result.records), 1)
            record = result.records[0]
            self.assertEqual(record.category, "住宿票")
            self.assertEqual(record.lodging_invoice_type, "专票")
            self.assertEqual(record.text_source, "pdf_text")
            self.assertFalse(record.ocr_used)
            self.assertEqual(record.print_copies, 2)
            self.assertEqual(Path(record.rename_target).name, "12345678901234567890-330.65.pdf")
            self.assertEqual(result.summary.transport_total, 0.0)
            self.assertEqual(result.summary.lodging_amount_total, 311.93)
            self.assertEqual(result.summary.lodging_tax_total, 18.72)
            self.assertEqual(result.summary.lodging_total, 330.65)
            self.assertEqual(result.summary.lodging_public_total, 0.0)
            daily = result.summary.daily_breakdown[0]
            self.assertEqual(daily.transport_total, 0.0)
            self.assertEqual(daily.lodging_amount_total, 311.93)
            self.assertEqual(daily.lodging_tax_total, 18.72)
            self.assertEqual(daily.lodging_total, 330.65)


if __name__ == "__main__":
    unittest.main()