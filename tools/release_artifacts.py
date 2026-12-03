"""Read and package release files consistently with the build interpreter.

Some managed filesystems expose different bytes to different executables.
The interpreter that builds the application must also hash and archive its
inputs; never compare hashes produced from another executable's file view.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile


TEXT_SUFFIXES = {".py", ".txt", ".bat", ".md", ".ps1", ".spec"}
EMBEDDED_TEMPLATE = "invoice_desktop/templates/private_car_v1.xlsx"
ROOT_TEMPLATE = "新代私车公用费用统计表_模板.xlsx"


class Utf8ZipInfo(zipfile.ZipInfo):
    """Explicitly encode entry names for Windows/Chinese ZIP readers."""

    def _encodeFilenameFlags(self):
        return self.filename.encode("utf-8"), self.flag_bits | 0x800


def source_hash(path: Path) -> str:
    content = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        content = content.replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_manifest(root: Path) -> None:
    manifest = {
        path.relative_to(root).as_posix(): source_hash(path)
        for path in sorted(root.rglob("*")) if path.is_file()
    }
    (root / "source-hashes.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SOURCE_HASHES=" + str(len(manifest)))


def verify_manifest(root: Path) -> dict:
    manifest = json.loads((root / "source-hashes.json").read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict) or not manifest:
        raise RuntimeError("Missing build source manifest.")
    for name, expected in manifest.items():
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name:
            raise RuntimeError("Invalid source manifest path: " + name)
        path = root / name
        if not path.is_file() or source_hash(path) != expected:
            raise RuntimeError("Build snapshot changed; rebuild before publishing: " + name)
    if manifest[EMBEDDED_TEMPLATE] != manifest[ROOT_TEMPLATE]:
        raise RuntimeError("Embedded and root source templates differ.")
    return manifest


def delivery_hashes(root: Path, snapshot: Path, version: str) -> dict:
    manifest = verify_manifest(snapshot)
    manual = f"docs/发票管理系统操作说明书-v{version}.docx"
    for name, expected in {
        "_internal/" + EMBEDDED_TEMPLATE: manifest[EMBEDDED_TEMPLATE],
        ROOT_TEMPLATE: manifest[ROOT_TEMPLATE],
        "USER-MANUAL.docx": manifest[manual],
    }.items():
        if file_hash(root / name) != expected:
            raise RuntimeError("Delivery differs from build input: " + name)
    if source_hash(root / "RELEASE-NOTES.md") != manifest[f"docs/release-v{version}.md"]:
        raise RuntimeError("Delivery release notes differ from build input.")
    if source_hash(root / "_internal/ui_config.txt") != manifest["ui_config.txt"]:
        raise RuntimeError("Delivery UI configuration differs from build input.")
    return {
        "executable_sha256": file_hash(root / "SYNTEC-InvoiceManager.exe"),
        "manual_sha256": file_hash(root / "USER-MANUAL.docx"),
    }


def package(root: Path, target: Path) -> None:
    files = sorted(path for path in root.rglob("*") if path.is_file())
    temporary = target.with_name(target.name + ".tmp")
    expected = {}
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in files:
                name = root.name + "/" + path.relative_to(root).as_posix()
                info = Utf8ZipInfo(name)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                digest = hashlib.sha256()
                with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as output:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(chunk)
                        output.write(chunk)
                expected[name] = digest.hexdigest()
        # One read pass verifies filenames, UTF-8, CRC and every file's SHA-256.
        with zipfile.ZipFile(temporary) as archive:
            if len(archive.namelist()) != len(expected) or set(archive.namelist()) != set(expected):
                raise RuntimeError("Binary ZIP entry set differs from delivery.")
            for info in archive.infolist():
                if not info.flag_bits & 0x800:
                    raise RuntimeError("ZIP filename is not explicitly UTF-8: " + info.filename)
                digest = hashlib.sha256()
                with archive.open(info) as source:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != expected[info.filename]:
                    raise RuntimeError("Archived bytes differ from delivery: " + info.filename)
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(file_hash(target))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("manifest", "verify", "delivery", "package"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--zip", type=Path)
    args = parser.parse_args()
    if args.action == "manifest":
        create_manifest(args.root)
    elif args.action == "verify":
        manifest = verify_manifest(args.root)
        print("SNAPSHOT_VERIFIED=" + str(len(manifest)))
    elif args.action == "delivery":
        if args.snapshot is None or args.version is None:
            parser.error("delivery requires --snapshot and --version")
        print(json.dumps(delivery_hashes(args.root, args.snapshot, args.version)))
    else:
        if args.zip is None:
            parser.error("package requires --zip")
        package(args.root, args.zip)


if __name__ == "__main__":
    main()