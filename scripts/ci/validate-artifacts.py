#!/usr/bin/env python3
"""Validate the actual unsigned DEB/TAR payloads, reports, and checksums."""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import stat
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from ci_common import PINS, digest, require, require_test_results

TERMUX_PREFIX = "data/data/com.termux/files/usr"
INSTALL_PLACEHOLDER = b"@TERMUX_PREFIX@/lib/opencode"
CLIPBOARD_MARKERS = (b"termux-clipboard-set", b"the OSC 52 fallback could not be verified")
EXPECTED_TOP_LEVEL = {
    PINS["artifact"]["deb"],
    PINS["artifact"]["tarball"],
    "Packages",
    "Packages.gz",
    "Release",
    "SHA256SUMS",
    "build-report.json",
    "report.json",
    "supply-chain-lock.json",
    "test-results.json",
}


def output(command: list[str], cwd: Path | None = None) -> str:
    return subprocess.check_output(command, cwd=cwd, text=True, stderr=subprocess.STDOUT)


def binary_output(command: list[str]) -> bytes:
    return subprocess.check_output(command, stderr=subprocess.PIPE)


def validate_deb_metadata(deb: Path, runner=output) -> None:
    fields = {
        "Package": "opencode",
        "Architecture": "aarch64",
        "Version": PINS["artifact"]["version"],
    }
    for field, expected in fields.items():
        actual = runner(["dpkg-deb", "--field", str(deb), field]).strip()
        require(actual == expected, f"DEB {field} mismatch: {actual!r}")
    dependencies = runner(["dpkg-deb", "--field", str(deb), "Depends"]).strip()
    for dependency in ("bun (>= 1.4.4)", "libc++", "ripgrep"):
        require(dependency in dependencies, f"DEB runtime dependency missing: {dependency}")


def parse_packages(data: bytes) -> dict[str, str]:
    stanzas = [stanza for stanza in data.decode().strip().split("\n\n") if stanza.strip()]
    require(len(stanzas) == 1, "Packages must contain exactly one package stanza")
    fields = {}
    for line in stanzas[0].splitlines():
        if line.startswith((" ", "\t")):
            continue
        key, separator, value = line.partition(":")
        require(bool(separator), f"Invalid Packages line: {line!r}")
        fields[key] = value.strip()
    return fields


def validate_apt_metadata(dist: Path) -> None:
    plain = (dist / "Packages").read_bytes()
    require(gzip.decompress((dist / "Packages.gz").read_bytes()) == plain, "Packages.gz does not decompress exactly to Packages")
    package = parse_packages(plain)
    deb = dist / PINS["artifact"]["deb"]
    expected = {
        "Package": "opencode",
        "Version": PINS["artifact"]["version"],
        "Architecture": "aarch64",
        "Filename": deb.name,
        "Size": str(deb.stat().st_size),
        "SHA256": digest(deb),
    }
    for key, value in expected.items():
        require(package.get(key) == value, f"Packages {key} mismatch")

    release = (dist / "Release").read_text()
    require("Architectures: aarch64" in release.splitlines(), "Release architecture mismatch")
    entries = {}
    in_hashes = False
    for line in release.splitlines():
        if line == "SHA256:":
            in_hashes = True
            continue
        if in_hashes and line.startswith(" "):
            parts = line.split()
            require(len(parts) == 3, f"Invalid Release hash line: {line!r}")
            require(parts[2] not in entries, f"Duplicate Release metadata entry: {parts[2]}")
            entries[parts[2]] = (parts[0], int(parts[1]))
        elif in_hashes:
            in_hashes = False
    require(set(entries) == {"Packages", "Packages.gz"}, "Release must reference exactly Packages and Packages.gz")
    for name in entries:
        data = (dist / name).read_bytes()
        import hashlib

        require(entries[name] == (hashlib.sha256(data).hexdigest(), len(data)), f"Release metadata mismatch for {name}")


def inspect_native(path: Path) -> None:
    description = output(["file", "-b", str(path)]).strip()
    require("ELF" in description and "ARM aarch64" in description, f"Unexpected native architecture for {path}: {description}")
    dynamic = output(["readelf", "-d", str(path)])
    require(re.search(r"NEEDED.*\[libc\.so\]", dynamic) is not None, f"Android Bionic libc.so dependency missing in {path}")
    for library in ("libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1"):
        require(library not in dynamic, f"Unexpected glibc dependency {library} in {path}")
    versions = output(["readelf", "--version-info", str(path)])
    require("GLIBC_" not in versions, f"glibc symbol versions found in {path}")


def runtime_source_files(source_lib: Path) -> dict[str, bytes]:
    require(source_lib.is_dir() and not source_lib.is_symlink(), f"Missing build output: {source_lib}")
    result = {}
    for path in source_lib.rglob("*"):
        require(not path.is_symlink(), f"Unexpected build-output symlink: {path}")
        if path.is_file():
            result[path.relative_to(source_lib).as_posix()] = path.read_bytes()
    for required in ("index.js", "librust_pty_arm64.so", "watcher.node", "bunfig.toml"):
        require(required in result, f"Build output missing {required}")
    require(any("libopentui" in name and name.endswith(".so") for name in result), "Build output has no OpenTUI asset")
    require(result["bunfig.toml"] == b"", "Build-output bunfig.toml must be empty")
    return result


def payload_expectations(external: Path, deb: bool) -> tuple[dict[str, bytes], dict[str, int]]:
    source = runtime_source_files(external / "artifacts/bundle/2.3.2/lib")
    prefix = f"{TERMUX_PREFIX}/lib/opencode" if deb else "lib/opencode"
    expected = {}
    for relative, data in source.items():
        if deb and relative.endswith(".js"):
            data = data.replace(INSTALL_PLACEHOLDER, b"/data/data/com.termux/files/usr/lib/opencode")
            require(INSTALL_PLACEHOLDER not in data, f"DEB placeholder was not substituted in {relative}")
        expected[f"{prefix}/{relative}"] = data
    launcher_template = (external / "packing/launcher/opencode").read_bytes()
    require(launcher_template.count(b"__OPENCODE_VERSION__") == 1, "Unexpected launcher template")
    launcher = launcher_template.replace(b"__OPENCODE_VERSION__", PINS["openCode"]["version"].encode())
    launcher_path = f"{TERMUX_PREFIX}/bin/opencode" if deb else "bin/opencode"
    expected[launcher_path] = launcher
    modes = {name: 0o755 if name.endswith(("bin/opencode", "librust_pty_arm64.so")) else 0o644 for name in expected}
    return expected, modes


def validate_payload_tree(
    root: Path,
    expected: dict[str, bytes],
    modes: dict[str, int],
    native_inspector=inspect_native,
) -> None:
    actual = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), f"Unexpected payload symlink: {path}")
        if path.is_file():
            actual[path.relative_to(root).as_posix()] = path
    require(set(actual) == set(expected), f"Payload inventory mismatch: missing={set(expected)-set(actual)}, unexpected={set(actual)-set(expected)}")
    for relative, path in actual.items():
        require(stat.S_IMODE(path.stat().st_mode) == modes[relative], f"Unexpected payload mode for {relative}")
        require(path.read_bytes() == expected[relative], f"Packaged content differs from validated build output: {relative}")
    launcher_name = next(name for name in expected if name.endswith("bin/opencode"))
    javascript = [data for relative, data in expected.items() if relative.endswith(".js")]
    if launcher_name.startswith(TERMUX_PREFIX):
        require(all(INSTALL_PLACEHOLDER not in data for data in javascript), "Unresolved placeholder in actual DEB JavaScript")
    else:
        require(any(INSTALL_PLACEHOLDER in data for data in javascript), "TAR JavaScript lost its isolated-prefix placeholder")
    launcher = expected[launcher_name].decode()
    for reference in ("$root/index.js", "$root/librust_pty_arm64.so", "$root/watcher.node", '$root/bunfig.toml'):
        require(reference in launcher, f"Launcher runtime reference missing: {reference}")
    for marker in CLIPBOARD_MARKERS:
        require(any(marker in data for data in expected.values()), f"Clipboard marker missing from actual payload: {marker!r}")
    native = [path for relative, path in actual.items() if relative.endswith((".so", ".node"))]
    require(native, "Payload contains no native libraries")
    require(any("libopentui" in path.name for path in native), "Payload contains no OpenTUI native asset")
    for path in native:
        native_inspector(path)


def normalized_member_name(name: str) -> str:
    require(name and "\0" not in name, "Empty or invalid archive member name")
    path = PurePosixPath(name)
    require(not path.is_absolute(), f"Absolute archive path rejected: {name}")
    require(all(part != ".." for part in path.parts), f"Archive path traversal rejected: {name}")
    parts = [part for part in path.parts if part != "."]
    return "/".join(parts)


def validate_tar_members(members: list[tarfile.TarInfo], modes: dict[str, int]) -> dict[str, tarfile.TarInfo]:
    expected_directories = set()
    for name in modes:
        parent = PurePosixPath(name).parent
        while str(parent) != ".":
            expected_directories.add(parent.as_posix())
            parent = parent.parent
    files = {}
    directories = set()
    for member in members:
        name = normalized_member_name(member.name)
        if not name and member.isdir():
            continue
        require(name not in files and name not in directories, f"Duplicate archive entry: {name}")
        if member.isdir():
            require((member.mode & 0o777) == 0o755, f"Unexpected archive directory mode: {name}")
            directories.add(name)
            continue
        require(member.isfile(), f"Archive links and special files are forbidden: {name}")
        require(name in modes, f"Unexpected archive file: {name}")
        require((member.mode & 0o777) == modes[name], f"Unexpected archive file mode: {name}")
        files[name] = member
    require(set(files) == set(modes), f"Archive file inventory mismatch: missing={set(modes)-set(files)}")
    require(directories == expected_directories, f"Archive directory inventory mismatch: missing={expected_directories-directories}, unexpected={directories-expected_directories}")
    return files


def extract_regular_tar(archive: tarfile.TarFile, members: dict[str, tarfile.TarInfo], destination: Path) -> None:
    for name, member in members.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        source = archive.extractfile(member)
        require(source is not None, f"Unable to extract archive member: {name}")
        with source, target.open("xb") as output_file:
            output_file.write(source.read())
        target.chmod(member.mode & 0o777)


def validate_tar_bundle(path: Path, external: Path, native_inspector=inspect_native) -> None:
    expected, modes = payload_expectations(external, deb=False)
    with tarfile.open(path, "r:gz") as archive:
        members = validate_tar_members(archive.getmembers(), modes)
        with tempfile.TemporaryDirectory(prefix="validate-tar-") as temporary:
            root = Path(temporary)
            extract_regular_tar(archive, members, root)
            validate_payload_tree(root, expected, modes, native_inspector)


def validate_deb(path: Path, external: Path, native_inspector=inspect_native) -> None:
    validate_deb_metadata(path)
    expected, modes = payload_expectations(external, deb=True)
    data = binary_output(["dpkg-deb", "--fsys-tarfile", str(path)])
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
        validate_tar_members(archive.getmembers(), modes)
    with tempfile.TemporaryDirectory(prefix="validate-deb-") as temporary:
        root = Path(temporary)
        subprocess.run(["dpkg-deb", "--extract", str(path), str(root)], check=True)
        validate_payload_tree(root, expected, modes, native_inspector)


def recursive_regular_files(root: Path) -> dict[str, Path]:
    result = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), f"Unexpected artifact symlink: {path}")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path
    return result


def validate_checksum_inventory(dist: Path) -> None:
    files = recursive_regular_files(dist)
    lines = (dist / "SHA256SUMS").read_text().splitlines()
    entries = {}
    for line in lines:
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        require(match is not None, f"Invalid SHA256SUMS line: {line!r}")
        name = normalized_member_name(match.group(2))
        require(name not in entries, f"Duplicate SHA256SUMS entry: {name}")
        entries[name] = match.group(1)
    require(set(entries) == set(files) - {"SHA256SUMS"}, "SHA256SUMS does not cover exactly the complete artifact inventory")
    for name, expected in entries.items():
        require(digest(files[name]) == expected, f"SHA256SUMS digest mismatch: {name}")
    output(["sha256sum", "-c", "SHA256SUMS"], cwd=dist)


def validate_inventory(dist: Path) -> None:
    files = {path.name for path in dist.iterdir() if path.is_file() and not path.is_symlink()}
    directories = {path.name for path in dist.iterdir() if path.is_dir() and not path.is_symlink()}
    require(not any(path.is_symlink() for path in dist.iterdir()), "Top-level artifact symlinks are forbidden")
    require(files == EXPECTED_TOP_LEVEL, f"Unexpected artifact inventory: missing={EXPECTED_TOP_LEVEL-files}, unexpected={files-EXPECTED_TOP_LEVEL}")
    require(directories == {"test-logs"}, f"Unexpected artifact directories: {directories}")
    logs = recursive_regular_files(dist / "test-logs")
    require(set(logs) == {"independent.log", "adapter.log"}, f"Unexpected test log inventory: {set(logs)}")


def validate_reports(dist: Path, external: Path) -> None:
    external_report = json.loads((dist / "report.json").read_text())
    require(external_report.get("install_dir") == "@TERMUX_PREFIX@/lib/opencode", "Unexpected packaged install directory placeholder")
    build_report = json.loads((dist / "build-report.json").read_text())
    tests = build_report.get("tests")
    require_test_results(tests)
    require(json.loads((dist / "test-results.json").read_text()) == tests, "test-results.json differs from build-report tests")
    require(build_report["source"]["openCodeCommit"] == PINS["openCode"]["commit"], "Build report source commit mismatch")
    require(build_report["source"]["externalBuildCommit"] == PINS["buildSystem"]["commit"], "Build report external commit mismatch")
    require(
        build_report["source"]["bunPtyCargoLockSha256"]
        == digest(external / "work/bun-pty/rust-pty/Cargo.lock"),
        "Build report bun-pty Cargo.lock hash mismatch",
    )
    toolchain = build_report["toolchain"]
    require(toolchain["ndk"] == PINS["toolchain"]["ndkVersion"], "Build report NDK mismatch")
    require(toolchain["bun"] == PINS["hostBun"]["version"], "Build report Bun mismatch")
    require(toolchain["zig"] == PINS["openTui"]["zigVersion"], "Build report Zig mismatch")
    require(toolchain["rust"].startswith(f"rustc {PINS['toolchain']['rustVersion']} "), "Build report Rust mismatch")
    require(toolchain["androidApi"] == 28, "Build report Android API mismatch")
    require(toolchain["target"] == "aarch64-linux-android", "Build report target mismatch")
    require(digest(dist / "supply-chain-lock.json") == PINS["buildSystem"]["scriptSha256"]["tools/supply-chain-lock.json"], "Packaged external lock mismatch")
    require(digest(dist / "supply-chain-lock.json") == digest(external / "tools/supply-chain-lock.json"), "External lock copies differ")

    artifacts = build_report.get("artifacts")
    require(isinstance(artifacts, dict), "Build report artifact map is missing")
    actual = recursive_regular_files(dist)
    expected_names = set(actual) - {"build-report.json", "SHA256SUMS"}
    require(set(artifacts) == expected_names, "Build report artifact map does not cover the expected payload")
    for name, metadata in artifacts.items():
        require(metadata == {"bytes": actual[name].stat().st_size, "sha256": digest(actual[name])}, f"Build report artifact hash mismatch: {name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True)
    parser.add_argument("--external-root", required=True)
    args = parser.parse_args()
    dist = Path(args.dist)
    external = Path(args.external_root)
    validate_inventory(dist)
    validate_apt_metadata(dist)
    validate_reports(dist, external)
    inspect_native(external / "artifacts/transplant/opentui-bionic/libopentui.so")
    validate_deb(dist / PINS["artifact"]["deb"], external)
    validate_tar_bundle(dist / PINS["artifact"]["tarball"], external)
    validate_checksum_inventory(dist)
    print("Validated actual DEB/TAR payloads, APT metadata, native Bionic libraries, tests, reports, and complete SHA256SUMS")


if __name__ == "__main__":
    main()
