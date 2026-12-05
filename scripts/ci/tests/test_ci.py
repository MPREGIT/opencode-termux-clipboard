from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch

CI = Path(__file__).resolve().parents[1]
PROJECT = CI.parents[1]
sys.path.insert(0, str(CI))

import ci_common
from ci_common import PINS


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, CI / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


artifacts = load("validate_artifacts", "validate-artifacts.py")
build = load("validate_build", "validate-build.py")
runner = load("run_bun_tests", "run-bun-tests.py")


def test_result(suite: str) -> dict:
    expected = PINS["tests"][suite]
    return {
        "suite": suite,
        "verified": True,
        "exitCode": 0,
        "pass": expected["pass"],
        "fail": expected["fail"],
        "assertions": expected["assertions"],
        "tests": expected["pass"] + expected["fail"],
        "files": expected["files"],
        "rawSummary": f"Ran {expected['pass']} tests across {expected['files']} files.",
    }


def make_external(root: Path) -> Path:
    external = root / "external"
    lib = external / "artifacts/bundle/2.3.2/lib"
    lib.mkdir(parents=True)
    (lib / "index.js").write_bytes(
        b"const root = '@TERMUX_PREFIX@/lib/opencode';"
        b"termux-clipboard-set;the OSC 52 fallback could not be verified;"
    )
    (lib / "chunk.js").write_text("export const value = 1\n")
    for name in ("libopentui-test.so", "librust_pty_arm64.so", "watcher.node"):
        (lib / name).write_bytes(b"fake-native-for-mocked-inspection")
    (lib / "bunfig.toml").write_bytes(b"")
    (lib / "librust_pty_arm64.so").chmod(0o755)
    for path in lib.iterdir():
        if path.name != "librust_pty_arm64.so":
            path.chmod(0o644)
    launcher = external / "packing/launcher"
    launcher.mkdir(parents=True)
    (launcher / "opencode").write_text(
        "#!/data/data/com.termux/files/usr/bin/sh\n"
        "version=__OPENCODE_VERSION__\n"
        'exec bun --config="$root/bunfig.toml" "$root/index.js" "$root/librust_pty_arm64.so" "$root/watcher.node"\n'
    )
    return external


def write_payload(root: Path, expected: dict[str, bytes], modes: dict[str, int]) -> None:
    for name, data in expected.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(modes[name])


def make_tar(
    path: Path,
    expected: dict[str, bytes],
    modes: dict[str, int],
    extra: str | None = None,
    duplicate: bool = False,
    symlink: bool = False,
) -> None:
    directories = set()
    for name in modes:
        parent = PurePosixPath(name).parent
        while str(parent) != ".":
            directories.add(parent.as_posix())
            parent = parent.parent
    with tarfile.open(path, "w:gz") as archive:
        for name in sorted(directories, key=lambda value: (value.count("/"), value)):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            archive.addfile(info)
        for name, data in expected.items():
            for _ in range(2 if duplicate and name == "bin/opencode" else 1):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = modes[name]
                archive.addfile(info, io.BytesIO(data))
        if extra:
            info = tarfile.TarInfo(extra)
            info.size = 1
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(b"x"))
        if symlink:
            info = tarfile.TarInfo("lib/opencode/link")
            info.type = tarfile.SYMTYPE
            info.linkname = "index.js"
            archive.addfile(info)


class TestSummariesAndReports(unittest.TestCase):
    def test_final_summary_wins_over_earlier_output(self):
        output = "24 pass\n0 fail\n75 expect() calls\nRan 24 tests across 2 files.\n1 pass\n1 fail\n2 expect() calls\nRan 2 tests across 1 file.\n"
        summary = ci_common.parse_final_bun_summary(output)
        self.assertEqual(summary["pass"], 1)
        self.assertEqual(summary["fail"], 1)
        self.assertEqual(summary["assertions"], 2)
        self.assertEqual(summary["files"], 1)

    def test_independent_runner_selects_only_two_files(self):
        commands = []

        def fake_run(command, **kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="24 pass\n0 fail\n75 expect() calls\nRan 24 tests across 2 files.\n",
            )

        with tempfile.TemporaryDirectory() as temporary:
            args = argparse.Namespace(
                suite="independent",
                bun="bun",
                cwd=temporary,
                log=f"{temporary}/independent.log",
                output=f"{temporary}/result.json",
            )
            result = runner.run_suite(args, fake_run)
        self.assertTrue(result["verified"])
        self.assertEqual(
            commands[0][2:],
            ["./test/clipboard-termux.test.ts", "./test/patch-opencode.test.ts"],
        )

    def test_adapter_runner_selects_real_open_code_test(self):
        commands = []

        def fake_run(command, **kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="19 pass\n0 fail\n44 expect() calls\nRan 19 tests across 1 file.\n",
            )

        with tempfile.TemporaryDirectory() as temporary:
            args = argparse.Namespace(
                suite="adapter",
                bun="bun",
                cwd=temporary,
                log=f"{temporary}/adapter.log",
                output=f"{temporary}/result.json",
            )
            result = runner.run_suite(args, fake_run)
        self.assertTrue(result["verified"])
        self.assertEqual(commands[0][2:], ["./test/clipboard-termux.test.ts"])

    def test_report_requires_exact_suite_identity_and_counts(self):
        valid = [test_result("independent"), test_result("adapter")]
        ci_common.require_test_results(valid)
        with self.assertRaises(SystemExit):
            ci_common.require_test_results([valid[0], valid[0]])
        invalid = [dict(valid[0]), dict(valid[1])]
        invalid[1]["assertions"] += 1
        with self.assertRaises(SystemExit):
            ci_common.require_test_results(invalid)


class TestDebAndAptMetadata(unittest.TestCase):
    def test_deb_metadata_strips_newlines_and_rejects_bad_architecture(self):
        values = {
            "Package": "opencode\n",
            "Architecture": "aarch64\n",
            "Version": "2.3.2-1\n",
            "Depends": "bun (>= 1.4.4), libc++, ripgrep\n",
        }
        artifacts.validate_deb_metadata(Path("candidate.deb"), lambda command: values[command[-1]])
        values["Architecture"] = "arm64\n"
        with self.assertRaises(SystemExit):
            artifacts.validate_deb_metadata(Path("candidate.deb"), lambda command: values[command[-1]])

    def make_apt(self, root: Path) -> None:
        deb = root / PINS["artifact"]["deb"]
        deb.write_bytes(b"deb-fixture")
        package = (
            "Package: opencode\n"
            "Version: 2.3.2-1\n"
            "Architecture: aarch64\n"
            f"Filename: {deb.name}\n"
            f"Size: {deb.stat().st_size}\n"
            f"SHA256: {hashlib.sha256(deb.read_bytes()).hexdigest()}\n"
        ).encode()
        (root / "Packages").write_bytes(package)
        (root / "Packages.gz").write_bytes(gzip.compress(package))
        lines = ["Architectures: aarch64", "SHA256:"]
        for name in ("Packages", "Packages.gz"):
            data = (root / name).read_bytes()
            lines.append(f" {hashlib.sha256(data).hexdigest()} {len(data)} {name}")
        (root / "Release").write_text("\n".join(lines) + "\n")

    def test_packages_release_and_gzip_are_consistent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_apt(root)
            artifacts.validate_apt_metadata(root)
            (root / "Packages").write_bytes(b"changed")
            with self.assertRaises(SystemExit):
                artifacts.validate_apt_metadata(root)


class TestPayloads(unittest.TestCase):
    def test_actual_deb_payload_matches_transformed_build_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            external = make_external(root)
            expected, modes = artifacts.payload_expectations(external, deb=True)
            payload = root / "payload"
            write_payload(payload, expected, modes)
            inspected = []
            artifacts.validate_payload_tree(payload, expected, modes, inspected.append)
            self.assertEqual(len(inspected), 3)
            (payload / f"{artifacts.TERMUX_PREFIX}/lib/opencode/index.js").write_bytes(b"changed")
            with self.assertRaises(SystemExit):
                artifacts.validate_payload_tree(payload, expected, modes, inspected.append)

    def test_actual_tar_payload_is_extracted_and_validated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            external = make_external(root)
            expected, modes = artifacts.payload_expectations(external, deb=False)
            archive = root / "candidate.tar.gz"
            make_tar(archive, expected, modes)
            artifacts.validate_tar_bundle(archive, external, lambda path: None)

    def test_deb_payload_is_inspected_before_extraction(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            external = make_external(root)
            expected, modes = artifacts.payload_expectations(external, deb=True)
            archive = root / "data.tar"
            make_tar(archive, expected, modes)

            def extract(command, check):
                write_payload(Path(command[-1]), expected, modes)
                return subprocess.CompletedProcess(command, 0)

            with (
                patch.object(artifacts, "validate_deb_metadata"),
                patch.object(artifacts, "binary_output", return_value=archive.read_bytes()),
                patch.object(artifacts.subprocess, "run", side_effect=extract),
            ):
                artifacts.validate_deb(root / "candidate.deb", external, lambda path: None)

    def test_tar_rejects_traversal_absolute_and_duplicate_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            external = make_external(root)
            expected, modes = artifacts.payload_expectations(external, deb=False)
            for extra in ("../escape", "/absolute"):
                archive = root / "bad.tar.gz"
                make_tar(archive, expected, modes, extra=extra)
                with self.subTest(extra=extra), self.assertRaises(SystemExit):
                    artifacts.validate_tar_bundle(archive, external, lambda path: None)
            archive = root / "duplicate.tar.gz"
            make_tar(archive, expected, modes, duplicate=True)
            with self.assertRaises(SystemExit):
                artifacts.validate_tar_bundle(archive, external, lambda path: None)

    def test_tar_rejects_symlinks_and_unexpected_modes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            external = make_external(root)
            expected, modes = artifacts.payload_expectations(external, deb=False)
            archive = root / "symlink.tar.gz"
            make_tar(archive, expected, modes, symlink=True)
            with self.assertRaises(SystemExit):
                artifacts.validate_tar_bundle(archive, external, lambda path: None)
            bad_modes = dict(modes)
            bad_modes["bin/opencode"] = 0o600
            archive = root / "mode.tar.gz"
            make_tar(archive, expected, bad_modes)
            with self.assertRaises(SystemExit):
                artifacts.validate_tar_bundle(archive, external, lambda path: None)


class TestSourceSymlinks(unittest.TestCase):
    def make_pair(self, root: Path) -> tuple[Path, Path]:
        archive = root / "archive"
        git = root / "git"
        for tree in (archive, git):
            favicon = tree / "packages/ui/src/assets/favicon"
            favicon.mkdir(parents=True)
            (favicon / "web-app-manifest-192x192.png").write_bytes(b"192")
            (favicon / "web-app-manifest-512x512.png").write_bytes(b"512")
            (tree / "services/site/public").mkdir(parents=True)
            (tree / "packages/app/public").mkdir(parents=True)
            (tree / "empty-directory").mkdir()
            (tree / "services/site/public/web-app-manifest-192x192.png").symlink_to(
                "../../../packages/ui/src/assets/favicon/web-app-manifest-192x192.png"
            )
            (tree / "services/site/public/web-app-manifest-512x512.png").symlink_to(
                "../../../packages/ui/src/assets/favicon/web-app-manifest-512x512.png"
            )
            (tree / "packages/app/public/web-app-manifest-192x192.png").symlink_to(
                "../../ui/src/assets/favicon/web-app-manifest-192x192.png"
            )
        return archive, git

    def test_known_favicon_and_valid_relative_symlinks_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, git = self.make_pair(Path(temporary))
            for tree in (archive, git):
                (tree / "docs").mkdir()
                (tree / "docs/alias").symlink_to("../empty-directory")
            entries = build.compare_source_trees(archive, git)
            self.assertGreater(entries, 0)
            symlinks = build.walk_files(archive)
            self.assertEqual(
                symlinks["services/site/public/web-app-manifest-192x192.png"],
                ("symlink", "../../../packages/ui/src/assets/favicon/web-app-manifest-192x192.png"),
            )
            self.assertEqual(symlinks["docs/alias"], ("symlink", "../empty-directory"))

    def test_absolute_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, _ = self.make_pair(Path(temporary))
            (archive / "absolute").symlink_to("/etc/passwd")
            with self.assertRaises(SystemExit):
                build.walk_files(archive)

    def test_symlink_escaping_source_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, _ = self.make_pair(Path(temporary))
            (archive / "services/site/public/escape").symlink_to("../../../../../../etc/passwd")
            with self.assertRaises(SystemExit):
                build.walk_files(archive)

    def test_unexpected_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, git = self.make_pair(Path(temporary))
            (archive / "services/site/public/unexpected.png").symlink_to(
                "../../../packages/ui/src/assets/favicon/web-app-manifest-192x192.png"
            )
            with self.assertRaises(SystemExit):
                build.compare_source_trees(archive, git)

    def test_symlink_target_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, git = self.make_pair(Path(temporary))
            for tree in (archive, git):
                (tree / "docs").mkdir()
            (archive / "docs/alias").symlink_to("../packages/ui/src/assets/favicon/web-app-manifest-192x192.png")
            (git / "docs/alias").symlink_to("../packages/ui/src/assets/favicon/web-app-manifest-512x512.png")
            with self.assertRaises(SystemExit):
                build.compare_source_trees(archive, git)

    def test_regular_file_content_and_directory_inventory_are_enforced(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, git = self.make_pair(Path(temporary))
            build.compare_source_trees(archive, git)
            (git / "packages/ui/src/assets/favicon/web-app-manifest-192x192.png").write_bytes(b"changed")
            with self.assertRaises(SystemExit):
                build.compare_source_trees(archive, git)
        with tempfile.TemporaryDirectory() as temporary:
            archive, git = self.make_pair(Path(temporary))
            (git / "empty-directory").rmdir()
            with self.assertRaises(SystemExit):
                build.compare_source_trees(archive, git)

    def test_special_source_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, _ = self.make_pair(Path(temporary))
            os.mkfifo(archive / "fifo")
            with self.assertRaises(SystemExit):
                build.walk_files(archive)


class TestChecksumsAndWorkflow(unittest.TestCase):
    def test_checksum_manifest_requires_exact_recursive_coverage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "logs").mkdir()
            (root / "a").write_bytes(b"a")
            (root / "logs/b").write_bytes(b"b")
            lines = []
            for name in ("a", "logs/b"):
                data = (root / name).read_bytes()
                lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
            (root / "SHA256SUMS").write_text("\n".join(lines) + "\n")
            with patch.object(artifacts, "output", return_value=""):
                artifacts.validate_checksum_inventory(root)
                (root / "unlisted").write_bytes(b"unexpected")
                with self.assertRaises(SystemExit):
                    artifacts.validate_checksum_inventory(root)

    def test_bunpty_head_is_enforced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "rust-pty").mkdir()
            (root / "rust-pty/Cargo.toml").write_text('portable-pty = { version = "0.8.1" }')
            (root / "rust-pty/Cargo.lock").write_text("lock")
            with patch.object(build, "git_head", return_value=PINS["bunPty"]["commit"]):
                build.bunpty(root)
            with patch.object(build, "git_head", return_value="0" * 40), self.assertRaises(SystemExit):
                build.bunpty(root)

    @unittest.skipUnless(shutil.which("bun"), "Bun is required for workflow YAML parsing")
    def test_real_workflow_policy_and_install_directory(self):
        build.config(PROJECT / ".github/workflows/build-android.yml", shutil.which("bun"))


if __name__ == "__main__":
    unittest.main()
