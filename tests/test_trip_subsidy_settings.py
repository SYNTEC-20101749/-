from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fitz
from openpyxl import load_workbook
from PyQt5.QtCore import QSettings, Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialogButtonBox, QLineEdit
from reportlab.platypus import Table

from invoice_desktop.main import MainWindow, TRIP_SUBSIDY_COLUMN
from invoice_desktop.trip_subsidy import (
    AUTO_FILL_SETTING,
    HOLIDAY_AMOUNT_SETTING,
    MAX_SUBSIDY_AMOUNT,
    WORKDAY_AMOUNT_SETTING,
    TripSubsidySettings,
    TripSubsidySettingsDialog,
)


class TripSubsidySettingsStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / "settings.ini")
        self.settings = QSettings(self.path, QSettings.IniFormat)

    def test_first_use_is_checked_with_250_and_600_amounts(self):
        values = TripSubsidySettings.load(self.settings)
        self.assertEqual(values, TripSubsidySettings(True, 250, 600))
        self.assertEqual(values.amount_for_day_type("平日"), 250)
        self.assertEqual(values.amount_for_day_type("假日"), 600)

    def test_amounts_and_checkbox_survive_a_new_settings_instance(self):
        for values in (TripSubsidySettings(True, 275.5, 650.25),
                       TripSubsidySettings(False, 275.5, 650.25)):
            with self.subTest(values=values):
                values.save(self.settings)
                loaded = TripSubsidySettings.load(QSettings(self.path, QSettings.IniFormat))
                self.assertEqual(loaded, values)
                self.assertEqual(loaded.amount_for_day_type("平日"), 275.5 if values.auto_fill_enabled else 0)
                self.assertEqual(loaded.amount_for_day_type("假日"), 650.25 if values.auto_fill_enabled else 0)
                self.assertEqual(loaded.amount_for_day_type("未识别"), 0)

    def test_invalid_stored_amounts_fall_back_without_crashing(self):
        for value in ("bad", "nan", "inf", "-1", "1000000"):
            with self.subTest(value=value):
                self.settings.setValue(WORKDAY_AMOUNT_SETTING, value)
                self.settings.setValue(HOLIDAY_AMOUNT_SETTING, value)
                self.settings.setValue(AUTO_FILL_SETTING, "false")
                self.assertEqual(TripSubsidySettings.load(self.settings), TripSubsidySettings(False))
        self.settings.setValue(AUTO_FILL_SETTING, "true")
        self.assertTrue(TripSubsidySettings.load(self.settings).auto_fill_enabled)

    def test_zero_and_upper_limit_are_valid_amounts(self):
        self.settings.setValue(WORKDAY_AMOUNT_SETTING, 0)
        self.settings.setValue(HOLIDAY_AMOUNT_SETTING, MAX_SUBSIDY_AMOUNT)
        values = TripSubsidySettings.load(self.settings)
        self.assertEqual(values.workday_amount, 0)
        self.assertEqual(values.holiday_amount, MAX_SUBSIDY_AMOUNT)


class TripSubsidySettingsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.settings_path = str(self.directory / "settings.ini")
        self.settings = QSettings(self.settings_path, QSettings.IniFormat)
        # 本组大部分用例从已保存的未勾选状态开始，验证记忆优先于首次默认。
        self.settings.setValue(AUTO_FILL_SETTING, False)
        with patch("invoice_desktop.main.QSettings", return_value=self.settings):
            self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.window.manual_summary_source_directory = str(self.directory / "客户甲")
        self.window.manual_output_directory = str(self.directory / "output")
        rows = [dict(issue_date=day, transport_total=22.9 if row == 0 else 0,
                     toll_total=9 if row == 0 else 5, lodging_amount_total=0,
                     lodging_tax_total=0, lodging_public_total=0, lodging_total=0)
                for row, day in enumerate(("2026-10-23", "2026-10-24"))]
        self.window.current_result = self.window._build_manual_summary_result(rows)
        self.window._fill_date_table(self.window.current_result)
        self.table = self.window.date_table
        self.window.show()
        self.window.date_summary_group.show()
        self.app.processEvents()

    def amount(self, row=0):
        return self.table.item(row, TRIP_SUBSIDY_COLUMN).text()

    def open_settings(self, edit=None, *, accept=True):
        seen = []
        errors = []

        def interact():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, TripSubsidySettingsDialog)
                seen.append(True)
                if edit:
                    edit(dialog)
                role = QDialogButtonBox.Ok if accept else QDialogButtonBox.Cancel
                QTest.mouseClick(dialog.buttons.button(role), Qt.LeftButton)
            except BaseException as error:
                errors.append(error)
                if dialog is not None:
                    dialog.reject()

        QTimer.singleShot(0, interact)
        QTest.mouseClick(self.window.trip_subsidy_settings_button, Qt.LeftButton)
        if errors:
            raise errors[0]
        self.assertEqual(seen, [True])

    def enable_custom_amounts(self, dialog):
        self.assertFalse(dialog.workday_amount_input.isEnabled())
        self.assertFalse(dialog.holiday_amount_input.isEnabled())
        QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton)
        self.assertTrue(dialog.workday_amount_input.isEnabled())
        self.assertTrue(dialog.holiday_amount_input.isEnabled())
        dialog.workday_amount_input.setValue(275.5)
        dialog.holiday_amount_input.setValue(650.25)

    def test_button_is_above_table_and_aligned_to_group_right(self):
        button = self.window.trip_subsidy_settings_button
        self.assertEqual(button.text(), "补贴金额设定")
        self.assertTrue(button.isVisible())
        self.assertLess(button.geometry().bottom(), self.table.geometry().top())
        self.assertAlmostEqual(button.geometry().right(), self.table.geometry().right(), delta=2)
        self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()) + 20)

    def test_saved_unchecked_dialog_amounts_and_checkbox_gating(self):
        self.assertEqual([self.amount(row) for row in range(2)], ["0.00", "0.00"])

        def edit(dialog):
            self.assertEqual(dialog.windowTitle(), "补贴金额设定")
            self.assertFalse(dialog.auto_fill_checkbox.isChecked())
            self.assertEqual(dialog.workday_amount_input.value(), 250)
            self.assertEqual(dialog.holiday_amount_input.value(), 600)
            self.assertFalse(dialog.workday_amount_input.isEnabled())
            self.assertFalse(dialog.holiday_amount_input.isEnabled())
            QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton)
            self.assertTrue(dialog.workday_amount_input.isEnabled())
            self.assertTrue(dialog.holiday_amount_input.isEnabled())
            QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton)
            self.assertFalse(dialog.workday_amount_input.isEnabled())
            self.assertFalse(dialog.holiday_amount_input.isEnabled())
            self.assertEqual(dialog.values(), TripSubsidySettings(False))

        self.open_settings(edit)
        self.assertEqual(self.window._get_subsidy_amount(), 0)

    def test_fresh_default_checked_and_saved_unchecked_survives_reopening(self):
        result = self.window.current_result
        self.settings.remove(AUTO_FILL_SETTING)
        self.settings.sync()
        self.window.close()
        with patch("invoice_desktop.main.QSettings", return_value=self.settings):
            self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.window.current_result = result
        self.window._fill_date_table(result)
        self.table = self.window.date_table
        self.window.show()
        self.window.date_summary_group.show()
        self.app.processEvents()
        self.assertEqual([self.amount(row) for row in range(2)], ["250.00", "600.00"])

        def uncheck(dialog):
            self.assertTrue(dialog.auto_fill_checkbox.isChecked())
            self.assertTrue(dialog.workday_amount_input.isEnabled())
            self.assertTrue(dialog.holiday_amount_input.isEnabled())
            QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton)
            self.assertFalse(dialog.workday_amount_input.isEnabled())
            self.assertFalse(dialog.holiday_amount_input.isEnabled())

        self.open_settings(uncheck)
        self.assertEqual([self.amount(row) for row in range(2)], ["0.00", "0.00"])

        def inspect(dialog):
            self.assertFalse(dialog.auto_fill_checkbox.isChecked())
            self.assertEqual(dialog.values(), TripSubsidySettings(False, 250, 600))

        self.open_settings(inspect, accept=False)
        settings = QSettings(self.settings_path, QSettings.IniFormat)
        with patch("invoice_desktop.main.QSettings", return_value=settings):
            reopened = MainWindow()
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.trip_subsidy_settings, TripSubsidySettings(False, 250, 600))
        reopened._fill_date_table(result)
        self.assertEqual([reopened.date_table.item(row, TRIP_SUBSIDY_COLUMN).text() for row in range(2)], ["0.00", "0.00"])

    def test_save_updates_default_amounts_and_is_remembered_when_reopened(self):
        self.open_settings(self.enable_custom_amounts)
        self.assertEqual([self.amount(row) for row in range(2)], ["275.50", "650.25"])
        self.assertEqual(self.window._get_subsidy_amount(), 925.75)
        self.assertEqual(self.table.item(3, 2).text(), "962.65")

        def inspect(dialog):
            self.assertTrue(dialog.auto_fill_checkbox.isChecked())
            self.assertEqual(dialog.values(), TripSubsidySettings(True, 275.5, 650.25))

        self.open_settings(inspect, accept=False)
        settings = QSettings(self.settings_path, QSettings.IniFormat)
        with patch("invoice_desktop.main.QSettings", return_value=settings):
            reopened = MainWindow()
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.trip_subsidy_settings, TripSubsidySettings(True, 275.5, 650.25))
        reopened._fill_date_table(self.window.current_result)
        self.assertEqual([reopened.date_table.item(row, TRIP_SUBSIDY_COLUMN).text() for row in range(2)], ["275.50", "650.25"])

    def test_cancel_does_not_change_amounts_checkbox_or_saved_settings(self):
        self.open_settings(self.enable_custom_amounts, accept=False)
        self.assertEqual(self.window.trip_subsidy_settings, TripSubsidySettings(False))
        self.assertEqual([self.amount(row) for row in range(2)], ["0.00", "0.00"])
        self.assertFalse(TripSubsidySettings.load(self.settings).auto_fill_enabled)
        self.assertFalse(self.settings.contains(WORKDAY_AMOUNT_SETTING))
        self.assertFalse(self.settings.contains(HOLIDAY_AMOUNT_SETTING))

    def test_disabling_retains_amounts_and_reenabling_restores_them(self):
        self.open_settings(self.enable_custom_amounts)

        def disable(dialog):
            QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton)
            self.assertFalse(dialog.workday_amount_input.isEnabled())
            self.assertFalse(dialog.holiday_amount_input.isEnabled())

        self.open_settings(disable)
        self.assertEqual([self.amount(row) for row in range(2)], ["0.00", "0.00"])
        self.assertEqual(TripSubsidySettings.load(QSettings(self.settings_path, QSettings.IniFormat)), TripSubsidySettings(False, 275.5, 650.25))
        self.open_settings(lambda dialog: QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton))
        self.assertEqual([self.amount(row) for row in range(2)], ["275.50", "650.25"])

    def test_manual_amounts_and_zero_are_preserved_when_settings_change(self):
        self.table.item(0, TRIP_SUBSIDY_COLUMN).setText("0")
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 300, 700))
        self.assertEqual([self.amount(row) for row in range(2)], ["0", "700.00"])
        self.table.item(0, TRIP_SUBSIDY_COLUMN).setText("123.45")
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(False, 350, 750))
        self.assertEqual([self.amount(row) for row in range(2)], ["123.45", "0.00"])
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 350, 750))
        self.assertEqual([self.amount(row) for row in range(2)], ["123.45", "750.00"])

    def test_table_refill_keeps_automatic_provenance_for_later_settings_updates(self):
        self.table.item(0, TRIP_SUBSIDY_COLUMN).setText("30.25")
        self.window._fill_date_table(self.window.current_result)
        self.assertEqual(self.window.date_subsidy_automatic, {"2026-10-23": False, "2026-10-24": True})
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 300, 700))
        self.assertEqual([self.amount(row) for row in range(2)], ["30.25", "700.00"])
        self.window._fill_date_table(self.window.current_result)
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 350, 750))
        self.assertEqual([self.amount(row) for row in range(2)], ["30.25", "750.00"])

    def test_manual_and_new_date_rows_use_settings_after_date_changes(self):
        self.window.manual_summary_mode = True
        self.window._fill_manual_date_table()
        self.table.item(0, 0).setText("2026-10-23")
        self.assertEqual(self.amount(), "0.00")
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 300, 700))
        self.assertEqual(self.amount(), "300.00")
        self.table.item(0, 0).setText("2026-10-24")
        self.assertEqual(self.amount(), "700.00")
        with patch("invoice_desktop.main.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 10, 23)
            self.window.add_manual_date_row()
        self.window._commit_date_table_editor()
        self.assertEqual(self.amount(1), "300.00")
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(False, 300, 700))
        self.assertEqual([self.amount(row) for row in range(2)], ["0.00", "0.00"])
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 300, 700))
        self.assertEqual([self.amount(row) for row in range(2)], ["700.00", "300.00"])

    def test_opening_settings_commits_focused_manual_subsidy_editor(self):
        self.table.editItem(self.table.item(0, TRIP_SUBSIDY_COLUMN))
        self.app.processEvents()
        editor = self.table.findChild(QLineEdit)
        self.assertIsNotNone(editor)
        editor.selectAll()
        QTest.keyClicks(editor, "123.45")
        self.open_settings(self.enable_custom_amounts)
        self.assertEqual([self.amount(row) for row in range(2)], ["123.45", "650.25"])
        self.assertEqual(self.window._get_subsidy_amount(), 773.7)

    def test_saving_uses_amount_input_text_even_before_focus_out(self):
        def edit(dialog):
            QTest.mouseClick(dialog.auto_fill_checkbox, Qt.LeftButton)
            box = dialog.workday_amount_input
            box.setFocus()
            box.selectAll()
            QTest.keyClicks(box, "280.75")
            self.assertEqual(dialog.values().workday_amount, 280.75)

        self.open_settings(edit)
        self.assertEqual(self.window.trip_subsidy_settings.workday_amount, 280.75)
        self.assertEqual(self.amount(), "280.75")

    def test_settings_button_is_disabled_while_export_is_busy(self):
        self.window._set_busy(True)
        self.assertFalse(self.window.trip_subsidy_settings_button.isEnabled())
        self.window._set_busy(False)
        self.assertTrue(self.window.trip_subsidy_settings_button.isEnabled())
        self.window.confirmation_in_progress = True
        self.window._update_action_buttons()
        self.assertFalse(self.window.trip_subsidy_settings_button.isEnabled())
        self.window.confirmation_in_progress = False
        self.window._update_action_buttons()
        self.assertTrue(self.window.trip_subsidy_settings_button.isEnabled())

    def test_setting_before_analysis_does_not_create_fake_rows_or_output(self):
        self.window._reset_result_views()
        self.window._apply_trip_subsidy_settings(TripSubsidySettings(True, 300, 700))
        self.assertIsNone(self.window.current_result)
        self.assertEqual(self.table.rowCount(), 0)
        self.assertFalse((self.directory / "output").exists())

    def test_current_settings_reach_real_pdf_and_archive_without_changing_invoices(self):
        archive = self.directory / "archive.xlsx"
        original = self.window.current_result.summary.to_dict()
        for values, subsidy, total in ((TripSubsidySettings(False), 0, "36.90"),
                                      (TripSubsidySettings(True, 275.5, 650.25), 925.75, "962.65")):
            with self.subTest(values=values):
                self.window._apply_trip_subsidy_settings(values)
                with patch("python_recognizer.workflow.Table", wraps=Table) as tables, \
                     patch("invoice_desktop.main.get_default_archive_path", return_value=archive), \
                     patch("invoice_desktop.main.QDesktopServices.openUrl"):
                    self.window.generate_archive_excel()
                data = next(call.args[0] for call in tables.call_args_list
                            if hasattr(call.args[0][0][0], "getPlainText")
                            and call.args[0][0][0].getPlainText() == "日期")
                rows = [[cell.getPlainText() for cell in row] for row in data]
                column = rows[0].index("出差补贴")
                self.assertEqual(rows[-2][column], f"{subsidy:.2f}")
                self.assertEqual(rows[-1][1], total)
                workbook = load_workbook(archive)
                try:
                    self.assertEqual(workbook.active.cell(2, 14).value, subsidy)
                    self.assertEqual(workbook.active.cell(2, 15).value, float(total))
                finally:
                    workbook.close()
                with fitz.open(self.window.current_result.summary_sheet_pdf) as document:
                    self.assertIn(total, "".join(page.get_text() for page in document))
                self.assertEqual(self.window.current_result.summary.to_dict(), original)


if __name__ == "__main__":
    unittest.main()