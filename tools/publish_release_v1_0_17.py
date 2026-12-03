"""Publish verified v1.0.17 artifacts through Git Credential Manager.

Credentials are never printed or persisted. A draft is created and every asset's
name, size and digest is verified before publishing and again through Latest.
Existing tags and conflicting assets are never replaced.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import zipfile

if __package__ in {None, ""}:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.release_artifacts import Utf8ZipInfo

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.17"
RELEASE_DATE = "2026-12-03"
TAG = "v" + VERSION
REPOSITORY = "SYNTEC-20101749/-"
API = "https://api.github.com/repos/" + REPOSITORY
RELEASE_FILES = [
    "README.md", "build_release_v1_0_17.ps1", "desktop_app.py", "docs/release-v1.0.17.md",
    "docs/发票管理系统操作说明书-v1.0.17.docx",
    "invoice_desktop/__init__.py", "invoice_desktop/archive.py", "invoice_desktop/mail_fetcher.py",
    "invoice_desktop/main.py", "invoice_desktop/printing.py", "invoice_desktop/private_car.py",
    "invoice_desktop/private_car_export.py", "invoice_desktop/release_updates.py",
    "invoice_desktop/secrets_store.py", "invoice_desktop/spreadsheet_printing.py",
    "invoice_desktop/trip_subsidy.py", "invoice_desktop/templates/private_car_v1.xlsx",
    "python_recognizer/__init__.py", "python_recognizer/cli.py", "python_recognizer/extractors.py",
    "python_recognizer/heuristics.py", "python_recognizer/pairing.py", "python_recognizer/trip_summary.py",
    "python_recognizer/types.py", "python_recognizer/workflow.py", "requirements-python.txt", "start_desktop.bat",
    "tests/test_invoice_recognition.py", "tests/test_private_car.py", "tests/test_private_car_integration.py",
    "tests/test_private_car_startup.py", "tests/test_release_updates.py", "tests/test_spreadsheet_printing.py",
    "tests/test_release_artifacts.py",
    "tests/test_trip_summary.py", "tests/test_trip_subsidy.py", "tests/test_trip_subsidy_settings.py",
    "tests/test_release_metadata.py", "tools/generate_user_manual.py", "tools/publish_release_v1_0_17.py",
    "tools/release_artifacts.py",
    "tools/resume_release.py", "tests/test_release_resume.py", "docs/release-process.md",
    "ui_config.txt", "version_info.txt", "新代私车公用费用统计表_模板.xlsx",
]
TEXT_SUFFIXES = {".py", ".txt", ".bat", ".md", ".ps1", ".spec"}
MANUAL_SOURCE = "docs/发票管理系统操作说明书-v1.0.17.docx"
EMBEDDED_TEMPLATE = "invoice_desktop/templates/private_car_v1.xlsx"
ROOT_TEMPLATE = "新代私车公用费用统计表_模板.xlsx"
BUILD_INPUTS = {
    filename for filename in RELEASE_FILES
    if filename.startswith(("invoice_desktop/", "python_recognizer/", "tests/", "docs/"))
    or filename in {"desktop_app.py", "version_info.txt", "requirements-python.txt", "ui_config.txt", ROOT_TEMPLATE, "tools/release_artifacts.py", "tools/resume_release.py", "tools/publish_release_v1_0_17.py"}
}


def canonical_source_bytes(path: str, content: bytes) -> bytes:
    """Match v1.0.16 build hashes for text files while preserving binary bytes."""
    if Path(path).suffix.lower() in TEXT_SUFFIXES:
        return content.replace(b"\r\n", b"\n")
    return content


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=str(ROOT)).decode("utf-8").strip()


def credential() -> str:
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "credential", "fill"], input=b"protocol=https\nhost=github.com\n\n",
        cwd=str(ROOT), env=environment, capture_output=True, check=True,
    )
    values = dict(line.split("=", 1) for line in result.stdout.decode("utf-8").splitlines() if "=" in line)
    token = values.get("password", "")
    if not token:
        raise RuntimeError("No GitHub credential available; sign in using Git Credential Manager.")
    return token


def request(token: str, path: str, payload=None, method="GET"):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(path, data=data, method=method, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
        "Content-Type": "application/json", "User-Agent": "SYNTEC-InvoiceManager-Release",
    })
    with urlopen(req, timeout=120) as response:
        return json.load(response)


def verify_regression_tests(report: dict) -> None:
    """Require concrete Python 3.8 success evidence, including on -SkipBuild runs."""
    evidence = report.get("regression_test_evidence", {})
    if not isinstance(evidence, dict):
        raise RuntimeError("Missing regression test evidence.")
    count = evidence.get("test_count")
    output = evidence.get("output", "")
    if (
        evidence.get("status") != "passed"
        or type(evidence.get("exit_code")) is not int or evidence["exit_code"] != 0
        or type(count) is not int or count <= 0
        or not isinstance(evidence.get("python_version"), str)
        or re.fullmatch(r"3\.8\.\d+", evidence["python_version"]) is None
        or not isinstance(output, str)
    ):
        raise RuntimeError("Regression tests did not verifiably pass under Python 3.8.")
    summaries = re.findall(r"(?m)^Ran\s+([1-9]\d*)\s+tests?\s+in\b", output)
    if (
        summaries != [str(count)] or not output.rstrip().endswith("\nOK")
        or report.get("regression_tests") != f"{count} passed under Python 3.8"
    ):
        raise RuntimeError("Missing successful, non-skipped unittest summary.")


def verify_build(binary: Path, report_path: Path) -> dict:
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes.decode("utf-8-sig"))
    if (
        report.get("version") != VERSION + ".0" or report.get("release_date") != RELEASE_DATE
        or report.get("gui_startup") != "passed; delivery copy opened a main window and closed with exit code 0"
        or report.get("mode") != "onedir, windowed, noupx"
        or report.get("ascii_build_path") is not True or report.get("application_ctypes_calls") is not False
    ):
        raise RuntimeError("Missing successful v1.0.17 build/date/startup verification.")
    verify_regression_tests(report)
    source_hashes = report.get("source_sha256")
    if not isinstance(source_hashes, dict) or not BUILD_INPUTS.issubset(source_hashes):
        raise RuntimeError("Build report is missing required source hashes.")
    for filename, expected_hash in source_hashes.items():
        if filename not in RELEASE_FILES:
            raise RuntimeError("Build input missing from source release: " + filename)
        if not isinstance(expected_hash, str) or re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
            raise RuntimeError("Invalid source hash: " + filename)
    for key in ("executable_sha256", "manual_sha256"):
        if not isinstance(report.get(key), str) or re.fullmatch(r"[0-9a-f]{64}", report[key]) is None:
            raise RuntimeError("Missing delivery hash: " + key)
    if report["manual_sha256"] != source_hashes[MANUAL_SOURCE]:
        raise RuntimeError("Manual hash differs from build source.")
    if source_hashes[EMBEDDED_TEMPLATE] != source_hashes[ROOT_TEMPLATE]:
        raise RuntimeError("Embedded and root source templates differ.")

    delivery = report_path.parent
    expected_files = {
        "SYNTEC-InvoiceManager.exe": report["executable_sha256"],
        "USER-MANUAL.docx": report["manual_sha256"],
        "_internal/ui_config.txt": source_hashes["ui_config.txt"],
        "_internal/" + EMBEDDED_TEMPLATE: source_hashes[EMBEDDED_TEMPLATE],
        ROOT_TEMPLATE: source_hashes[ROOT_TEMPLATE],
    }
    prefix = "SYNTEC-InvoiceManager-" + TAG + "/"
    with zipfile.ZipFile(binary) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Binary ZIP integrity check failed.")
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise RuntimeError("Binary ZIP contains duplicate entries.")
        if archive.read(prefix + "BUILD-VERIFICATION.json") != report_bytes:
            raise RuntimeError("Binary ZIP report differs byte-for-byte from delivery report.")
        for filename, expected_hash in expected_files.items():
            delivered = (delivery / filename).read_bytes()
            packed = archive.read(prefix + filename)
            if (
                hashlib.sha256(canonical_source_bytes(filename, delivered)).hexdigest() != expected_hash
                or hashlib.sha256(canonical_source_bytes(filename, packed)).hexdigest() != expected_hash
            ):
                raise RuntimeError("ZIP/delivery file differs from verified build input: " + filename)
        notes = archive.read(prefix + "RELEASE-NOTES.md")
        notes_source = "docs/release-" + TAG + ".md"
        if (
            notes != (delivery / "RELEASE-NOTES.md").read_bytes()
            or hashlib.sha256(canonical_source_bytes(notes_source, notes)).hexdigest() != source_hashes[notes_source]
        ):
            raise RuntimeError("Release notes differ from verified build input.")
        required_patterns = (
            r"/_internal/python38\.dll$", r"/_internal/_ctypes\.pyd$", r"/qwindows\.dll$",
            r"/win32crypt\.pyd$", r"\.onnx$",
        )
        for pattern in required_patterns:
            if not any(name.startswith(prefix) and re.search(pattern, name) for name in names):
                raise RuntimeError("Binary ZIP missing runtime component: " + pattern)
    return report


def asset_metadata(path: Path) -> dict:
    return {
        "name": path.name, "size": path.stat().st_size,
        "digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def verify_asset(asset: dict, expected: dict) -> None:
    if any(asset.get(key) != expected[key] for key in ("name", "size", "digest")):
        raise RuntimeError("Asset name/size/digest mismatch; refusing to overwrite/publish: " + expected["name"])


def verify_release(release: dict, expected_assets: dict, draft: bool) -> None:
    if release.get("tag_name") != TAG or release.get("draft") is not draft or release.get("prerelease") is not False:
        raise RuntimeError("Unexpected release tag/draft/prerelease state.")
    assets = release.get("assets", [])
    names = [asset["name"] for asset in assets]
    if len(names) != len(set(names)) or set(names) != set(expected_assets):
        raise RuntimeError("Release assets incomplete or unexpected; refusing to publish.")
    for asset in assets:
        verify_asset(asset, expected_assets[asset["name"]])


def upload(token: str, url: str, path: Path):
    target = urlsplit(url.split("{", 1)[0] + "?name=" + quote(path.name))
    if target.scheme != "https" or target.hostname != "uploads.github.com":
        raise RuntimeError("Unexpected upload endpoint.")
    connection = http.client.HTTPSConnection(target.hostname, timeout=180)
    try:
        connection.putrequest("POST", target.path + "?" + target.query)
        for key, value in {
            "Authorization": "Bearer " + token, "User-Agent": "SYNTEC-InvoiceManager-Release",
            "Content-Type": "application/octet-stream", "Content-Length": str(path.stat().st_size),
        }.items():
            connection.putheader(key, value)
        connection.endheaders()
        sent = 0
        upload_started = time.perf_counter()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                connection.send(chunk)
                sent += len(chunk)
                if sent % (8 * 1024 * 1024) == 0:
                    print(f"UPLOAD_PROGRESS={path.name}; {sent // (1024 * 1024)} MiB; seconds={time.perf_counter() - upload_started:.1f}", flush=True)
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status != 201 or result.get("size") != path.stat().st_size:
            raise RuntimeError("Asset upload failed: " + str(response.status) + " " + str(result.get("message", "")))
        return result
    finally:
        connection.close()


def remote_tag_commit() -> str:
    remote_tag = git("ls-remote", "--tags", "origin", "refs/tags/" + TAG, "refs/tags/" + TAG + "^{}")
    if not remote_tag:
        return ""
    tag_refs = dict(line.split()[::-1] for line in remote_tag.splitlines())
    return tag_refs.get("refs/tags/" + TAG + "^{}", tag_refs.get("refs/tags/" + TAG, ""))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-auth", action="store_true")
    parser.add_argument("--verify-artifacts", action="store_true")
    args = parser.parse_args()
    if args.verify_artifacts:
        release_dir = ROOT / "release"
        binary = release_dir / ("SYNTEC-InvoiceManager-" + TAG + ".zip")
        report_path = release_dir / ("SYNTEC-InvoiceManager-" + TAG) / "BUILD-VERIFICATION.json"
        report = verify_build(binary, report_path)
        checksum_file = release_dir / ("SYNTEC-InvoiceManager-" + TAG + "-SHA256.txt")
        if checksum_file.read_text(encoding="ascii").split()[0] != hashlib.sha256(binary.read_bytes()).hexdigest():
            raise RuntimeError("Binary ZIP checksum does not match build output.")
        for filename, expected_hash in report["source_sha256"].items():
            content = canonical_source_bytes(filename, (ROOT / filename).read_bytes())
            if hashlib.sha256(content).hexdigest() != expected_hash:
                raise RuntimeError("Source changed after build: " + filename)
        print("BUILD_VERIFIED=" + report["regression_tests"] + "; GUI, EXE, templates, manual and source hashes passed")
        return
    token = credential()
    identity = request(token, "https://api.github.com/user")
    repository = request(token, API)
    if not repository.get("permissions", {}).get("push"):
        raise RuntimeError("GitHub credential has no push permission for this repository.")
    print("GitHub authentication OK:", identity["login"], "|", repository["full_name"])
    if args.check_auth:
        return

    release_dir = ROOT / "release"
    binary = release_dir / ("SYNTEC-InvoiceManager-" + TAG + ".zip")
    source_zip = release_dir / ("SYNTEC-InvoiceManager-Source-" + TAG + ".zip")
    checksum_file = release_dir / ("SYNTEC-InvoiceManager-" + TAG + "-SHA256.txt")
    report_path = release_dir / ("SYNTEC-InvoiceManager-" + TAG) / "BUILD-VERIFICATION.json"
    report = verify_build(binary, report_path)
    original_checksum = checksum_file.read_text(encoding="ascii").split()[0]
    if original_checksum != hashlib.sha256(binary.read_bytes()).hexdigest():
        raise RuntimeError("Binary ZIP checksum does not match build output.")
    for filename in RELEASE_FILES:
        if not (ROOT / filename).is_file():
            raise RuntimeError("Missing release source: " + filename)
    # Preserve both v1.0.16 safety checks: working tree AND committed bytes must match the build snapshot.
    for filename, expected_hash in report["source_sha256"].items():
        if filename not in RELEASE_FILES:
            raise RuntimeError("Build input missing from source release: " + filename)
        current = canonical_source_bytes(filename, (ROOT / filename).read_bytes())
        if hashlib.sha256(current).hexdigest() != expected_hash:
            raise RuntimeError("Source changed after build; rebuild before publishing: " + filename)
    staged = git("diff", "--cached", "--name-only", "-z").split("\0")
    if set(filter(None, staged)) - set(RELEASE_FILES):
        raise RuntimeError("Unrelated changes already staged; refusing to include them.")
    if git("branch", "--show-current") != "release":
        raise RuntimeError("Expected release branch.")

    # Stage exactly the bytes read and validated by the build interpreter.
    # Managed filesystems can expose different file bytes to Git and Python.
    for filename in RELEASE_FILES:
        content = (ROOT / filename).read_bytes()
        expected = report["source_sha256"].get(filename)
        if expected and hashlib.sha256(canonical_source_bytes(filename, content)).hexdigest() != expected:
            raise RuntimeError("Source changed before staging; rebuild: " + filename)
        blob = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], input=content, cwd=str(ROOT)).decode("ascii").strip()
        git("update-index", "--add", "--cacheinfo", "100644", blob, filename)
    # Catch any checkout/filter anomalies before creating a commit.
    for filename in RELEASE_FILES:
        staged_content = subprocess.check_output(["git", "show", ":" + filename], cwd=str(ROOT))
        if canonical_source_bytes(filename, staged_content) != canonical_source_bytes(filename, (ROOT / filename).read_bytes()):
            raise RuntimeError("Staged source differs from working file: " + filename)
    if git("diff", "--cached", "--name-only"):
        git("commit", "-m", "Release v1.0.17: accommodation recognition, mileage and trip subsidy settings")
    commit = git("rev-parse", "HEAD")
    source_contents = {
        filename: subprocess.check_output(["git", "show", commit + ":" + filename], cwd=str(ROOT))
        for filename in RELEASE_FILES
    }
    for filename, expected_hash in report["source_sha256"].items():
        committed = canonical_source_bytes(filename, source_contents[filename])
        if hashlib.sha256(committed).hexdigest() != expected_hash:
            raise RuntimeError("Committed source differs from build input: " + filename)

    with zipfile.ZipFile(source_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename in RELEASE_FILES:
            info = Utf8ZipInfo("SYNTEC-InvoiceManager-Source-" + TAG + "/" + filename, (2026, 12, 3, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source_contents[filename])
    with zipfile.ZipFile(source_zip) as archive:
        if archive.testzip() is not None or len(archive.namelist()) != len(RELEASE_FILES):
            raise RuntimeError("Source ZIP integrity check failed.")
        for filename in RELEASE_FILES:
            if archive.read("SYNTEC-InvoiceManager-Source-" + TAG + "/" + filename) != source_contents[filename]:
                raise RuntimeError("Source ZIP differs from verified commit: " + filename)
    checksums = [
        hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name
        for path in (binary, source_zip)
    ]
    checksum_file.write_text("\n".join(checksums) + "\n", encoding="ascii")

    remote_commit = remote_tag_commit()
    if remote_commit and remote_commit != commit:
        raise RuntimeError("Remote tag points to another commit; refusing to replace it.")
    local_tag = TAG in git("tag", "--list", TAG).splitlines()
    if local_tag and git("rev-list", "-n", "1", TAG) != commit:
        raise RuntimeError("Local tag points to another commit; refusing to replace it.")
    if not remote_commit and not local_tag:
        git("tag", "-a", TAG, "-m", "Release " + TAG)
    git("push", "origin", "HEAD")
    if not remote_commit:
        git("push", "origin", TAG)
    if remote_tag_commit() != commit:
        raise RuntimeError("Remote tag no longer matches the verified source commit.")

    # Use committed notes, not a working file that may have changed after hash verification.
    body = source_contents["docs/release-" + TAG + ".md"].decode("utf-8")
    paths = (binary, source_zip, checksum_file)
    expected_assets = {path.name: asset_metadata(path) for path in paths}
    if expected_assets[binary.name]["digest"] != "sha256:" + original_checksum:
        raise RuntimeError("Binary ZIP changed after build verification.")
    release = None
    page = 1
    while release is None:
        releases = request(token, API + f"/releases?per_page=100&page={page}")
        release = next((item for item in releases if item["tag_name"] == TAG), None)
        if release is not None or len(releases) < 100:
            break
        page += 1
    if release is None:
        release = request(token, API + "/releases", {
            "tag_name": TAG, "target_commitish": commit, "name": "SYNTEC 发票管理系统 " + TAG,
            "body": body, "draft": True, "prerelease": False,
        }, method="POST")
    if release.get("tag_name") != TAG or release.get("draft") is not True or release.get("prerelease") is not False:
        raise RuntimeError("Expected a non-prerelease draft; refusing to modify a public release.")
    existing_list = release.get("assets", [])
    existing_assets = {item["name"]: item for item in existing_list}
    if len(existing_list) != len(existing_assets) or set(existing_assets) - set(expected_assets):
        raise RuntimeError("Draft has duplicate or unexpected assets; refusing to modify it.")
    # Check all conflicts before uploading anything; never delete or overwrite an asset.
    for name, asset in existing_assets.items():
        verify_asset(asset, expected_assets[name])
    for path in paths:
        verify_asset(asset_metadata(path), expected_assets[path.name])
        if path.name in existing_assets:
            print("Verified existing asset:", path.name)
            continue
        asset = upload(token, release["upload_url"], path)
        verify_asset(asset, expected_assets[path.name])
        print("Uploaded:", asset["name"], "|", asset["size"], "bytes")
    uploaded = request(token, API + "/releases/" + str(release["id"]))
    if uploaded.get("id") != release["id"]:
        raise RuntimeError("Draft release identity changed.")
    verify_release(uploaded, expected_assets, draft=True)
    if remote_tag_commit() != commit:
        raise RuntimeError("Remote tag changed; refusing to publish.")
    published = request(token, API + "/releases/" + str(release["id"]), {
        "draft": False, "make_latest": "true",
    }, method="PATCH")
    verify_release(published, expected_assets, draft=False)
    verified = request(token, API + "/releases/tags/" + TAG)
    latest = request(token, API + "/releases/latest")
    for result in (verified, latest):
        if result.get("id") != release["id"]:
            raise RuntimeError("Published release/Latest does not point to the verified release.")
        verify_release(result, expected_assets, draft=False)
    if remote_tag_commit() != commit:
        raise RuntimeError("Published tag differs from the verified source commit.")
    print("RELEASE_URL=" + verified["html_url"])
    print("RELEASE_COMMIT=" + commit)
    print("LATEST_TAG=" + latest["tag_name"])


if __name__ == "__main__":
    main()