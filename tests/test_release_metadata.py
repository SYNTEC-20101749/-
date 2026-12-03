from pathlib import Path
import unittest

from invoice_desktop.main import APP_RELEASE_DATE, APP_VERSION, VERSION_UPDATES


ROOT = Path(__file__).resolve().parents[1]


class ReleaseMetadataTests(unittest.TestCase):
    def test_windows_version_resources_match_application_version(self):
        text = (ROOT / "version_info.txt").read_text(encoding="utf-8")
        parts = ", ".join(APP_VERSION.split(".") + ["0"])
        self.assertIn("filevers=(" + parts + ")", text)
        self.assertIn("prodvers=(" + parts + ")", text)
        self.assertIn("u'FileVersion', u'" + APP_VERSION + ".0'", text)
        self.assertIn("u'ProductVersion', u'" + APP_VERSION + ".0'", text)
        self.assertIn("u'000004B0'", text)
        self.assertIn("VarStruct(u'Translation', [0, 1200])", text)

    def test_about_and_release_notes_match_current_version_and_date(self):
        self.assertEqual(VERSION_UPDATES[0][0], f"v{APP_VERSION}（{APP_RELEASE_DATE}，当前版本）")
        self.assertEqual(sum("当前版本" in title for title, _ in VERSION_UPDATES), 1)
        self.assertTrue(VERSION_UPDATES[0][1])
        notes = (ROOT / "docs" / f"release-v{APP_VERSION}.md").read_text(encoding="utf-8")
        self.assertIn("v" + APP_VERSION, notes)
        self.assertIn(APP_RELEASE_DATE, notes)
        self.assertIn(APP_VERSION + ".0", notes)


if __name__ == "__main__":
    unittest.main()