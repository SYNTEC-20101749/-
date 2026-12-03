from datetime import date, datetime
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import fitz
from openpyxl import load_workbook
from PyQt5.QtCore import QSettings, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLineEdit
from reportlab.platypus import Table

from invoice_desktop.main import MainWindow, PRIVATE_CAR_MILEAGE_COLUMN, PRIVATE_CAR_SUMMARY_COLUMN, TRIP_SUBSIDY_COLUMN
from invoice_desktop.trip_subsidy import AUTO_FILL_SETTING
from python_recognizer.workflow import calculate_summary_total


class TripSubsidyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        settings = QSettings(str(self.directory / "settings.ini"), QSettings.IniFormat)
        # 本组验证开启自动填入后的规则；未勾选及设置记忆由设定专项测试覆盖。
        settings.setValue(AUTO_FILL_SETTING, True)
        with patch("invoice_desktop.main.QSettings", return_value=settings):
            self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.window.manual_summary_source_directory = str(self.directory / "客户甲")
        self.window.manual_output_directory = str(self.directory / "output")
        self.table = self.window.date_table
        self.load_dates(["2026-10-23", "2026-10-24"])

    def load_dates(self, dates):
        rows = [dict(issue_date=issue_date, transport_total=22.9 if row == 0 else 0,
                     toll_total=9 if row == 0 else 5, lodging_amount_total=0,
                     lodging_tax_total=0, lodging_public_total=0, lodging_total=0)
                for row, issue_date in enumerate(dates)]
        self.window.current_result = self.window._build_manual_summary_result(rows)
        self.window._fill_date_table(self.window.current_result)

    def start_manual(self):
        self.window.manual_summary_mode = True
        with patch("invoice_desktop.main.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 10, 23)
            self.window._fill_manual_date_table()

    def amount_item(self, row=0):
        return self.table.item(row, TRIP_SUBSIDY_COLUMN)

    def assert_total(self, text):
        self.assertEqual(self.table.item(self.table.rowCount() - 1, 2).text(), text)

    def daily_pdf_rows(self, tables):
        data = next(call.args[0] for call in tables.call_args_list
                    if hasattr(call.args[0][0][0], "getPlainText")
                    and call.args[0][0][0].getPlainText() == "日期")
        return [[cell.getPlainText() for cell in row] for row in data]

    def test_analyzed_dates_receive_editable_workday_and_holiday_defaults(self):
        self.assertEqual(self.table.item(0, 1).text(), "平日")
        self.assertEqual(self.table.item(1, 1).text(), "假日")
        self.assertEqual(self.amount_item(0).text(), "250.00")
        self.assertEqual(self.amount_item(1).text(), "600.00")
        for row in range(2):
            self.assertTrue(self.amount_item(row).flags() & Qt.ItemIsEditable)
            self.assertEqual(self.table.item(row, PRIVATE_CAR_SUMMARY_COLUMN).text(), "0.00")
            self.assertEqual(self.table.item(row, PRIVATE_CAR_MILEAGE_COLUMN).text(), "0")
        self.assertEqual(self.window._get_subsidy_amount(), 850)
        self.assertEqual(self.window.date_manual_values["2026-10-23"], ("", 0, 250))
        self.assertEqual(self.window.date_manual_values["2026-10-24"], ("", 0, 600))
        self.assertEqual(self.amount_item(2).text(), "850.00")
        self.assertFalse(self.amount_item(2).flags() & Qt.ItemIsEditable)
        self.assertFalse(self.amount_item(3).flags() & Qt.ItemIsEditable)
        self.assert_total("886.90")

    def test_defaults_follow_existing_holiday_classification_and_calendar_fallback(self):
        self.window.date_manual_values = {}
        with patch("invoice_desktop.main.is_holiday", return_value=True) as holiday:
            self.load_dates(["2026-10-01"])
        self.assertEqual(holiday.call_args.args[0], date(2026, 10, 1))
        self.assertEqual(self.table.item(0, 1).text(), "假日")
        self.assertEqual(self.amount_item().text(), "600.00")
        self.window.date_manual_values = {}
        with patch("invoice_desktop.main.is_holiday", None):
            self.load_dates(["2026-10-23", "2026-10-24"])
        self.assertEqual([self.amount_item(row).text() for row in range(2)], ["250.00", "600.00"])

    def test_unrecognized_dates_do_not_receive_a_default_subsidy(self):
        self.window.date_manual_values = {}
        self.load_dates(["未识别日期", "2026-02-30"])
        for row in range(2):
            self.assertEqual(self.table.item(row, 1).text(), "未识别")
            self.assertEqual(self.amount_item(row).text(), "0.00")
            self.assertTrue(self.amount_item(row).flags() & Qt.ItemIsEditable)
        self.assertEqual(self.window._get_subsidy_amount(), 0)
        self.assert_total("36.90")

    def test_manual_and_added_rows_update_automatic_amount_when_date_changes(self):
        self.start_manual()
        self.assertEqual(self.amount_item().text(), "250.00")
        for issue_date, expected in (("2026-10-24", "600.00"), ("", "0.00"),
                                     ("2026-10-23", "250.00")):
            self.table.item(0, 0).setText(issue_date)
            self.assertEqual(self.amount_item().text(), expected)
        with patch("invoice_desktop.main.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 10, 24)
            self.window.add_manual_date_row()
        self.window._commit_date_table_editor()
        self.assertEqual(self.amount_item(1).text(), "600.00")
        self.table.item(1, 0).setText("2026-10-26")
        self.assertEqual(self.amount_item(1).text(), "250.00")
        self.assert_total("500.00")

    def test_manual_amounts_zero_and_blank_are_not_overwritten_by_date_or_refresh(self):
        for value in ("123.45", "0", ""):
            with self.subTest(value=value):
                self.start_manual()
                self.amount_item().setText(value)
                for issue_date in ("2026-10-24", "2026-10-26"):
                    self.table.item(0, 0).setText(issue_date)
                    self.window._refresh_date_totals()
                    self.assertEqual(self.amount_item().text(), value)
                expected = float(value or 0)
                self.assertEqual(self.window._get_subsidy_amount(), expected)
                self.assert_total(f"{expected:.2f}")

    def test_edited_amounts_survive_private_sync_and_table_refill_including_zero(self):
        self.amount_item(0).setText("30.25")
        self.amount_item(1).setText("")
        self.table.item(0, 3).setText("12.34")
        self.table.item(0, 9).setText("20")
        self.window.private_car_checkbox.setChecked(True)
        car = self.window.private_car_widget
        for column, value in ((0, "2026-10-23"), (5, "0"), (6, "10"), (9, "2")):
            car.table.item(0, column).setText(value)
        self.assertEqual(self.amount_item(0).text(), "30.25")
        self.assertEqual(self.amount_item(1).text(), "")
        self.assertEqual(self.window._get_subsidy_amount(), 30.25)
        self.window.private_car_checkbox.setChecked(False)
        self.window._fill_date_table(self.window.current_result)
        self.assertEqual(self.amount_item(0).text(), "30.25")
        self.assertEqual(self.amount_item(1).text(), "0.00")
        self.assertEqual(self.window.date_manual_values["2026-10-23"], ("20", 12.34, 30.25))
        self.assertEqual(self.window.date_manual_values["2026-10-24"][2], 0)
        self.assert_total("99.49")

    def test_manual_override_stays_with_surviving_row_after_deletion_and_insertion(self):
        self.start_manual()
        self.amount_item().setText("17.50")
        self.window.add_manual_date_row()
        self.window._commit_date_table_editor()
        self.table.item(1, 0).setText("2026-10-24")
        self.table.setCurrentCell(0, 2)
        self.window.remove_manual_date_row()
        self.table.item(0, 0).setText("2026-10-26")
        self.assertEqual(self.amount_item().text(), "250.00")
        self.amount_item().setText("18.50")
        self.window.add_manual_date_row()
        self.window._commit_date_table_editor()
        self.table.item(1, 0).setText("2026-10-24")
        self.table.item(0, 0).setText("2026-10-24")
        self.assertEqual(self.amount_item(0).text(), "18.50")
        self.assertEqual(self.amount_item(1).text(), "600.00")
        self.assert_total("618.50")

    def test_repeated_refresh_and_duplicate_dates_do_not_compound_default_amounts(self):
        self.start_manual()
        self.window.add_manual_date_row()
        self.window._commit_date_table_editor()
        self.table.item(1, 0).setText("2026-10-23")
        for _ in range(3):
            self.window._refresh_date_totals()
            self.window._refresh_summary_artifacts()
            self.assertEqual([self.amount_item(row).text() for row in range(2)], ["250.00", "250.00"])
            self.assertEqual(self.window._get_subsidy_amount(), 500)
            self.assertEqual(self.window.date_manual_values["2026-10-23"][2], 500)
            self.assert_total("500.00")

    def test_defaults_and_manual_overrides_reach_real_pdf_and_archive_totals(self):
        archive = self.directory / "archive.xlsx"
        for first, second, subsidy, total in ((None, None, 850, "886.90"),
                                              ("123.45", "0", 123.45, "160.35")):
            with self.subTest(subsidy=subsidy):
                if first is not None:
                    self.amount_item(0).setText(first)
                    self.amount_item(1).setText(second)
                with patch("python_recognizer.workflow.Table", wraps=Table) as tables, \
                     patch("invoice_desktop.main.get_default_archive_path", return_value=archive), \
                     patch("invoice_desktop.main.QDesktopServices.openUrl"):
                    self.window.generate_archive_excel()
                rows = self.daily_pdf_rows(tables)
                column = rows[0].index("出差补贴")
                self.assertEqual(rows[1][column], "250.00" if first is None else first)
                self.assertEqual(rows[2][column], "600.00" if second is None else "")
                self.assertEqual(rows[-2][column], f"{subsidy:.2f}")
                self.assertEqual(rows[-1][1], total)
                self.assert_total(total)
                self.assertEqual(calculate_summary_total(self.window.current_result, subsidy), float(total))
                workbook = load_workbook(archive)
                try:
                    self.assertEqual(workbook.active.cell(2, 14).value, subsidy)
                    self.assertEqual(workbook.active.cell(2, 15).value, float(total))
                finally:
                    workbook.close()
                output = Path(self.window.current_result.output_directory)
                for filename in ("汇总清单.pdf", "汇总合成.pdf"):
                    with fitz.open(output / filename) as document:
                        text = "".join(page.get_text() for page in document)
                    self.assertIn(total, text)
                    self.assertIn("250.00" if first is None else first, text)

    def test_confirm_mouse_click_commits_still_focused_subsidy_editor(self):
        self.window._update_action_buttons()
        self.window.show()
        self.window.date_summary_group.show()
        self.app.processEvents()
        self.table.editItem(self.amount_item())
        self.app.processEvents()
        editor = self.table.findChild(QLineEdit)
        self.assertIsNotNone(editor)
        editor.selectAll()
        QTest.keyClicks(editor, "123.45")
        with patch("invoice_desktop.main.QMessageBox.warning") as warning, \
             patch("invoice_desktop.main.QMessageBox.critical") as critical:
            QTest.mouseClick(self.window.confirm_subsidy_button, Qt.LeftButton)
            deadline = time.monotonic() + 10
            while self.window.confirmation_worker is not None:
                if time.monotonic() >= deadline:
                    self.fail("补贴确认未在10秒内完成")
                QTest.qWait(5)
        warning.assert_not_called()
        critical.assert_not_called()
        self.assertEqual(self.amount_item().text(), "123.45")
        self.assertEqual(self.window._get_subsidy_amount(), 723.45)
        self.assert_total("760.35")
        with fitz.open(self.window.current_result.summary_sheet_pdf) as document:
            text = "".join(page.get_text() for page in document)
        self.assertIn("123.45", text)
        self.assertIn("760.35", text)


if __name__ == "__main__":
    unittest.main()