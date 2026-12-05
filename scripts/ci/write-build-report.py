#!/usr/bin/env python3
"""Write the independent machine-readable build report and SHA256SUMS."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

from ci_common import PINS, require, require_test_results


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command_output(command: list[str]) -> str:
    return subprocess.check_output(command, text=True).strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True)
    parser.add_argument("--test-result", action="append", required=True)
    parser.add_argument("--external-root", required=True)
    parser.add_argument("--ndk", required=True)
    parser.add_argument("--zig", required=True)
    parser.add_argument("--bun", required=True)
    args = parser.parse_args()
    dist = Path(args.dist)
    tests = [json.loads(Path(path).read_text()) for path in args.test_result]
    require_test_results(tests)
    (dist / "test-results.json").write_text(json.dumps(tests, indent=2) + "\n")

    ndk_properties = Path(args.ndk) / "source.properties"
    ndk_revision = "unknown"
    if ndk_properties.is_file():
        for line in ndk_properties.read_text().splitlines():
            if line.startswith("Pkg.Revision"):
                ndk_revision = line.split("=", 1)[1].strip()
    external_report = json.loads((dist / "report.json").read_text())
    require(external_report.get("install_dir") == "@TERMUX_PREFIX@/lib/opencode", "External bundle report has the wrong install directory")
    require(ndk_revision == PINS["toolchain"]["ndkVersion"], "NDK revision does not match the pinned toolchain")
    bun_version = command_output([args.bun, "--version"])
    zig_version = command_output([args.zig, "version"])
    rust_version = command_output(["rustc", "--version"])
    require(bun_version == PINS["hostBun"]["version"], "Host Bun version mismatch")
    require(zig_version == PINS["openTui"]["zigVersion"], "Zig version mismatch")
    require(rust_version.startswith(f"rustc {PINS['toolchain']['rustVersion']} "), "Rust version mismatch")
    report = {
        "schema_version": 1,
        "candidate": "unsigned-android-aarch64-clipboard",
        "source": {
            "openCodeVersion": PINS["openCode"]["version"],
            "openCodeCommit": PINS["openCode"]["commit"],
            "openCodeArchiveSha256": PINS["openCode"]["archiveSha256"],
            "independentCommit": os.environ.get("GITHUB_SHA", "local"),
            "externalBuildCommit": PINS["buildSystem"]["commit"],
            "openTuiVersion": PINS["openTui"]["version"],
            "openTuiCommit": PINS["openTui"]["commit"],
            "bunPtyVersion": PINS["bunPty"]["version"],
            "bunPtyCommit": PINS["bunPty"]["commit"],
            "bunPtyCargoLockSha256": digest(Path(args.external_root) / "work/bun-pty/rust-pty/Cargo.lock"),
        },
        "toolchain": {
            "host": f"{PINS['toolchain']['runner']} / Linux x86_64",
            "androidApi": 28,
            "target": "aarch64-linux-android",
            "bun": bun_version,
            "zig": zig_version,
            "rust": rust_version,
            "ndk": ndk_revision,
        },
        "tests": tests,
        "externalBundleReport": external_report,
        "github": {
            "runId": os.environ.get("GITHUB_RUN_ID", "local"),
            "runAttempt": os.environ.get("GITHUB_RUN_ATTEMPT", "local"),
            "repository": os.environ.get("GITHUB_REPOSITORY", "local"),
            "serverUrl": os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
        },
        "artifacts": {},
    }
    for path in sorted(dist.rglob("*")):
        if not path.is_file() or path.name in {"build-report.json", "SHA256SUMS"}:
            continue
        relative = path.relative_to(dist).as_posix()
        report["artifacts"][relative] = {"bytes": path.stat().st_size, "sha256": digest(path)}
    (dist / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")

    checksum_lines = []
    for path in sorted(dist.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            checksum_lines.append(f"{digest(path)}  {path.relative_to(dist).as_posix()}")
    (dist / "SHA256SUMS").write_text("\n".join(checksum_lines) + "\n")
    print(f"Wrote {dist / 'build-report.json'} and {dist / 'SHA256SUMS'}")


if __name__ == "__main__":
    main()
