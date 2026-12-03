"""Repackage a verified, unchanged EXE without rerunning PyInstaller.

Business source or runtime changes are rejected. Only tests, documentation and
release tooling may change. Full regression is rerun against the updated
snapshot, followed by atomic packaging and the normal publish preflight.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import redirect_stdout
from datetime import datetime
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.release_artifacts import file_hash, package, source_hash, verify_manifest


def is_packaging_input(name: str) -> bool:
    return name.startswith(("tests/", "tools/", "docs/"))


def verify_reusable_build(source: Path, snapshot: Path, delivery: Path, report: dict) -> None:
    from tools.publish_release_v1_0_17 import verify_regression_tests
    verify_regression_tests(report)
    if report.get("gui_startup") != "passed; delivery copy opened a main window and closed with exit code 0":
        raise RuntimeError("Original GUI startup was not verified.")
    if file_hash(delivery / "SYNTEC-InvoiceManager.exe") != report["executable_sha256"]:
        raise RuntimeError("Verified EXE changed; rebuild required.")
    for name, expected in report["source_sha256"].items():
        if is_packaging_input(name):
            continue
        if source_hash(source / name) != expected or source_hash(snapshot / name) != expected:
            raise RuntimeError("Application build input changed; rebuild required: " + name)


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    from tools import publish_release_v1_0_17 as publisher
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, default=Path("C:/SYNTECBuild/InvoiceManager-v" + publisher.VERSION))
    args = parser.parse_args()
    source = publisher.ROOT
    delivery = source / "release" / ("SYNTEC-InvoiceManager-" + publisher.TAG)
    binary = delivery.parent / (delivery.name + ".zip")
    report_path = delivery / "BUILD-VERIFICATION.json"
    report = json.loads(report_path.read_text(encoding="utf-8-sig"))
    timings = {}
    started = time.perf_counter()

    def phase(name, action):
        phase_start = time.perf_counter()
        print("PHASE_START=" + name, flush=True)
        result = action()
        timings[name] = round(time.perf_counter() - phase_start, 3)
        print(f"PHASE_DONE={name}; seconds={timings[name]}", flush=True)
        return result

    def preflight():
        if report["version"] != publisher.VERSION + ".0" or report["release_date"] != publisher.RELEASE_DATE:
            raise RuntimeError("Build version/date mismatch.")
        verify_reusable_build(source, args.snapshot, delivery, report)
        for name in publisher.RELEASE_FILES:
            path = source / name
            if not path.is_file():
                raise RuntimeError("Release source missing: " + name)
            if name.endswith(".py"):
                ast.parse(path.read_text(encoding="utf-8-sig"), filename=name)
        if publisher.git("branch", "--show-current") != "release":
            raise RuntimeError("Expected release branch.")
        staged = set(filter(None, publisher.git("diff", "--cached", "--name-only", "-z").split("\0")))
        if staged - set(publisher.RELEASE_FILES):
            raise RuntimeError("Unrelated changes are staged.")

    phase("preflight", preflight)

    def refresh_snapshot():
        manifest = dict(report["source_sha256"])
        for name in publisher.BUILD_INPUTS:
            if name not in manifest and not is_packaging_input(name):
                raise RuntimeError("New application input requires rebuilding: " + name)
            if is_packaging_input(name):
                destination = args.snapshot / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes((source / name).read_bytes())
                manifest[name] = source_hash(destination)
        write_json(args.snapshot / "source-hashes.json", manifest)
        verify_manifest(args.snapshot)
        return manifest

    manifest = phase("snapshot", refresh_snapshot)

    def regression():
        env = dict(os.environ, PYTHONIOENCODING="utf-8", QT_QPA_PLATFORM="windows",
                   QT_PLUGIN_PATH=str(Path(sys.executable).parent / "Lib/site-packages/PyQt5/Qt5/plugins"))
        run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                             cwd=str(args.snapshot), env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=180)
        text = run.stdout.decode("utf-8", errors="replace")
        (args.snapshot / "release-regression.log").write_text(text, encoding="utf-8")
        print("\n".join(text.splitlines()[-6:]), flush=True)
        match = re.findall(r"(?m)^Ran\s+([1-9]\d*)\s+tests?\s+in\b", text)
        if run.returncode or len(match) != 1 or not text.rstrip().endswith("\nOK"):
            raise RuntimeError("Regression failed; inspect release-regression.log.")
        evidence = {"status": "passed", "exit_code": run.returncode,
                    "python_version": ".".join(map(str, sys.version_info[:3])),
                    "test_count": int(match[0]), "output": text}
        return evidence

    evidence = phase("regression", regression)
    verify_manifest(args.snapshot)
    report["source_sha256"] = manifest
    report["regression_test_evidence"] = evidence
    report["regression_tests"] = f"{evidence['test_count']} passed under Python 3.8"
    report["packaging_resumed_at"] = datetime.now().astimezone().isoformat()
    report["reused_verified_executable"] = True
    report["phase_seconds"] = timings
    write_json(report_path, report)

    def repackage():
        output = io.StringIO()
        with redirect_stdout(output):
            package(delivery, binary)
        checksum = output.getvalue().strip()
        if checksum != file_hash(binary):
            raise RuntimeError("ZIP checksum mismatch.")
        checksum_file = delivery.parent / (delivery.name + "-SHA256.txt")
        checksum_file.write_text(checksum + "  " + binary.name + "\n", encoding="ascii")

    phase("package", repackage)
    phase("verify", lambda: publisher.verify_build(binary, report_path))
    timings["total"] = round(time.perf_counter() - started, 3)
    write_json(args.snapshot / "release-timings.json", timings)
    print("RESUME_OK=" + str(binary), flush=True)
    print("REGRESSION=" + report["regression_tests"], flush=True)
    print("PYINSTALLER=REUSED; unchanged business inputs and EXE verified", flush=True)
    print("TIMINGS=" + json.dumps(timings), flush=True)


if __name__ == "__main__":
    main()