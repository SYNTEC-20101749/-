import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools.release_artifacts import (
    EMBEDDED_TEMPLATE, ROOT_TEMPLATE, create_manifest, delivery_hashes,
    file_hash, package, source_hash, verify_manifest,
)


class ReleaseArtifactsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "snapshot"
        self.root.mkdir()
        self.write(EMBEDDED_TEMPLATE, b"finance-template\x00\xff")
        self.write(ROOT_TEMPLATE, b"finance-template\x00\xff")

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def manifest(self):
        with contextlib.redirect_stdout(io.StringIO()):
            create_manifest(self.root)
        return verify_manifest(self.root)

    def test_text_hash_normalizes_crlf_and_binary_hash_does_not(self):
        text = self.write("main.py", b"first\r\nsecond\r\n")
        binary = self.write("manual.docx", b"first\r\nsecond\x00")
        self.assertEqual(source_hash(text), hashlib.sha256(b"first\nsecond\n").hexdigest())
        self.assertEqual(source_hash(binary), hashlib.sha256(binary.read_bytes()).hexdigest())
        manifest = self.manifest()
        self.assertEqual(manifest["main.py"], source_hash(text))
        self.assertEqual(manifest["manual.docx"], file_hash(binary))

    def test_changed_snapshot_is_rejected(self):
        self.write("main.py", b"original")
        self.manifest()
        self.write("main.py", b"changed")
        with self.assertRaisesRegex(RuntimeError, "Build snapshot changed"):
            verify_manifest(self.root)

    def test_missing_snapshot_file_is_rejected(self):
        path = self.write("main.py", b"original")
        self.manifest()
        path.unlink()
        with self.assertRaisesRegex(RuntimeError, "Build snapshot changed"):
            verify_manifest(self.root)

    def test_manifest_path_traversal_is_rejected(self):
        self.manifest()
        manifest_path = self.root / "source-hashes.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["../private.py"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "Invalid source manifest path"):
            verify_manifest(self.root)

    def test_different_finance_templates_are_rejected(self):
        self.write(ROOT_TEMPLATE, b"different")
        with self.assertRaisesRegex(RuntimeError, "templates differ"):
            self.manifest()

    def test_delivery_documents_templates_and_ui_match_snapshot(self):
        self.write("docs/release-v1.0.17.md", b"notes\r\n")
        self.write("docs/发票管理系统操作说明书-v1.0.17.docx", b"manual\x00\xff")
        self.write("ui_config.txt", b"ui\r\n")
        self.manifest()
        delivery = Path(self.temp.name) / "delivery"
        for name, content in {
            "_internal/" + EMBEDDED_TEMPLATE: (self.root / EMBEDDED_TEMPLATE).read_bytes(),
            ROOT_TEMPLATE: (self.root / ROOT_TEMPLATE).read_bytes(),
            "USER-MANUAL.docx": b"manual\x00\xff",
            "RELEASE-NOTES.md": b"notes\n",
            "_internal/ui_config.txt": b"ui\n",
            "SYNTEC-InvoiceManager.exe": b"test-exe",
        }.items():
            path = delivery / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        hashes = delivery_hashes(delivery, self.root, "1.0.17")
        self.assertEqual(hashes["executable_sha256"], file_hash(delivery / "SYNTEC-InvoiceManager.exe"))
        self.assertEqual(hashes["manual_sha256"], file_hash(delivery / "USER-MANUAL.docx"))
        (delivery / "USER-MANUAL.docx").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "Delivery differs"):
            delivery_hashes(delivery, self.root, "1.0.17")

    def test_zip_preserves_all_interpreter_read_file_bytes(self):
        self.write("docs/中文说明.md", "新版本\r\n".encode("utf-8"))
        self.write("manual.docx", b"manual\x00\xff\r\n")
        target = Path(self.temp.name) / "release.zip"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            package(self.root, target)
        self.assertEqual(output.getvalue().strip(), file_hash(target))
        with zipfile.ZipFile(target) as archive:
            self.assertIsNone(archive.testzip())
            self.assertTrue(all(info.flag_bits & 0x800 for info in archive.infolist()))
            self.assertIn("snapshot/docs/中文说明.md", archive.namelist())
            self.assertIn("snapshot/" + ROOT_TEMPLATE, archive.namelist())
            for path in self.root.rglob("*"):
                if path.is_file():
                    name = self.root.name + "/" + path.relative_to(self.root).as_posix()
                    self.assertEqual(archive.read(name), path.read_bytes())

    def test_failed_packaging_preserves_previous_zip(self):
        from unittest.mock import patch
        target = Path(self.temp.name) / "release.zip"
        target.write_bytes(b"previous-package")
        with patch("tools.release_artifacts.zipfile.ZipFile", side_effect=OSError("disk failure")):
            with self.assertRaisesRegex(OSError, "disk failure"):
                package(self.root, target)
        self.assertEqual(target.read_bytes(), b"previous-package")
        self.assertFalse(target.with_name(target.name + ".tmp").exists())


if __name__ == "__main__":
    unittest.main()