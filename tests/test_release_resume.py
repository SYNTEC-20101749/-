from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from tools.release_artifacts import file_hash, source_hash
from tools.resume_release import is_packaging_input, verify_reusable_build


class ReleaseResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.snapshot = self.root / "snapshot"
        self.delivery = self.root / "delivery"
        for directory in (self.source, self.snapshot, self.delivery):
            directory.mkdir()
        for directory in (self.source, self.snapshot):
            (directory / "desktop_app.py").write_bytes(b"VERSION = '1.0.17'\n")
        (self.delivery / "SYNTEC-InvoiceManager.exe").write_bytes(b"verified-exe")
        self.report = {
            "source_sha256": {"desktop_app.py": source_hash(self.source / "desktop_app.py")},
            "executable_sha256": file_hash(self.delivery / "SYNTEC-InvoiceManager.exe"),
            "gui_startup": "passed; delivery copy opened a main window and closed with exit code 0",
            "regression_tests": "162 passed under Python 3.8",
            "regression_test_evidence": {
                "status": "passed", "exit_code": 0, "python_version": "3.8.8",
                "test_count": 162, "output": "Ran 162 tests in 4.1s\n\nOK\n",
            },
        }

    def check(self, report=None):
        verify_reusable_build(self.source, self.snapshot, self.delivery, report or self.report)

    def test_unchanged_verified_exe_can_be_reused(self):
        self.check()

    def test_business_source_change_requires_rebuilding(self):
        (self.source / "desktop_app.py").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "Application build input changed"):
            self.check()

    def test_snapshot_source_change_requires_rebuilding(self):
        (self.snapshot / "desktop_app.py").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "Application build input changed"):
            self.check()

    def test_exe_change_requires_rebuilding(self):
        (self.delivery / "SYNTEC-InvoiceManager.exe").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "Verified EXE changed"):
            self.check()

    def test_unverified_gui_is_not_reused(self):
        report = deepcopy(self.report)
        report["gui_startup"] = "not-run"
        with self.assertRaisesRegex(RuntimeError, "GUI startup was not verified"):
            self.check(report)

    def test_missing_successful_tests_is_not_reused(self):
        report = deepcopy(self.report)
        report["regression_test_evidence"]["exit_code"] = 1
        with self.assertRaisesRegex(RuntimeError, "Regression tests"):
            self.check(report)

    def test_only_packaging_inputs_allow_independent_updates(self):
        for name in ("tests/test_feature.py", "tools/release_artifacts.py", "docs/manual.docx"):
            self.assertTrue(is_packaging_input(name))
        for name in ("invoice_desktop/main.py", "python_recognizer/workflow.py", "version_info.txt",
                     "requirements-python.txt", "ui_config.txt", "templates/finance.xlsx"):
            self.assertFalse(is_packaging_input(name))


if __name__ == "__main__":
    unittest.main()