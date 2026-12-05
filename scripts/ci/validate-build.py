#!/usr/bin/env python3
"""Validate immutable build inputs, external hardening, and workflow policy."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from ci_common import PINS, digest, require

PROJECT = Path(__file__).resolve().parents[2]
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def git_head(root: Path) -> str:
    return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


def walk_files(root: Path) -> dict[str, tuple[str, str]]:
    root = root.resolve()
    result = {}
    for path in root.rglob("*"):
        if ".git" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            target = os.readlink(path)
            require(not os.path.isabs(target), f"Absolute source symlink target rejected: {relative} -> {target}")
            resolved = (path.parent / target).resolve()
            require(
                (resolved == root or root in resolved.parents) and resolved.exists(),
                f"Source symlink escapes the source root or is broken: {relative} -> {target}",
            )
            result[relative] = ("symlink", target)
        elif path.is_dir():
            result[relative] = ("directory", "")
        elif path.is_file():
            result[relative] = ("file", digest(path))
        else:
            raise SystemExit(f"Unsupported special source entry: {path}")
    return result


def compare_source_trees(archive_tree: Path, git_tree: Path) -> int:
    archive_files = walk_files(archive_tree)
    git_files = walk_files(git_tree)
    require(archive_files.keys() == git_files.keys(), "Archive and Git source file inventories differ")
    for relative in archive_files:
        archive_kind, archive_value = archive_files[relative]
        git_kind, git_value = git_files[relative]
        require(archive_kind == git_kind, f"Archive/Git entry type mismatch: {relative}")
        if archive_kind == "symlink":
            require(archive_value == git_value, f"Archive/Git symlink target mismatch: {relative}")
        elif archive_kind == "file":
            require(archive_value == git_value, f"Archive/Git content mismatch: {relative}")
    return len(archive_files)


def parse_workflow(workflow: Path, bun: str) -> dict:
    script = "const value = Bun.YAML.parse(await Bun.file(Bun.argv.at(-1)).text()); console.log(JSON.stringify(value))"
    return json.loads(subprocess.check_output([bun, "-e", script, str(workflow)], text=True))


def config(workflow: Path, bun: str) -> None:
    for section in ("openCode", "buildSystem", "openTui", "hostBun", "toolchain", "bunPty", "tests", "artifact"):
        require(section in PINS, f"Missing build-pins section: {section}")
    for value in (
        PINS["openCode"]["archiveSha256"],
        PINS["openCode"]["pristineAdapterSha256"],
        PINS["openCode"]["patchedAdapterSha256"],
        PINS["openCode"]["coreSha256"],
        PINS["openCode"]["testTemplateSha256"],
        PINS["openTui"]["zigArchiveSha256"],
        PINS["openTui"]["prepareScriptSha256"],
        PINS["hostBun"]["archiveSha256"],
        *PINS["buildSystem"]["scriptSha256"].values(),
        *PINS["buildSystem"]["patchedScriptSha256"].values(),
    ):
        require(bool(SHA256_RE.fullmatch(value)), f"Invalid SHA-256 in build pins: {value}")
    expected_files = {
        "src/clipboard-termux.ts": PINS["openCode"]["coreSha256"],
        "src/opencode/2.3.2/clipboard.ts": PINS["openCode"]["patchedAdapterSha256"],
        "src/opencode/2.3.2/clipboard-termux.test.template.ts": PINS["openCode"]["testTemplateSha256"],
        "test/fixtures/opencode-2.3.2/packages/tui/src/clipboard.ts": PINS["openCode"]["pristineAdapterSha256"],
    }
    for relative, expected in expected_files.items():
        require(digest(PROJECT / relative) == expected, f"Independent file hash mismatch: {relative}")

    document = parse_workflow(workflow, bun)
    require(list(document.get("on", {})) == ["workflow_dispatch"], "Workflow must use only workflow_dispatch")
    require(document.get("permissions") == {"contents": "read"}, "Workflow permissions must be contents: read")
    environment = document.get("env", {})
    expected_environment = {
        "OPENCODE_VERSION": PINS["openCode"]["version"],
        "OPENCODE_COMMIT": PINS["openCode"]["commit"],
        "EXTERNAL_COMMIT": PINS["buildSystem"]["commit"],
        "OPENTUI_COMMIT": PINS["openTui"]["commit"],
        "BUN_VERSION": PINS["hostBun"]["version"],
        "ZIG_VERSION": PINS["openTui"]["zigVersion"],
        "ANDROID_API": 28,
        "ANDROID_NDK_VERSION": PINS["toolchain"]["ndkVersion"],
        "RUST_VERSION": PINS["toolchain"]["rustVersion"],
        "BUN_PTY_COMMIT": PINS["bunPty"]["commit"],
        "OPENCODE_INSTALL_DIR": "@TERMUX_PREFIX@/lib/opencode",
    }
    for key, expected in expected_environment.items():
        require(environment.get(key) == expected, f"Workflow environment mismatch: {key}")

    job = document["jobs"]["build-candidate"]
    require(job.get("runs-on") == PINS["toolchain"]["runner"], "Runner is not pinned")
    steps = job["steps"]
    uses = [step.get("uses") for step in steps if "uses" in step]
    require(
        uses == [
            "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803",
            "actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f",
        ],
        "Unexpected or unpinned Actions",
    )
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    require(checkout.get("with", {}).get("persist-credentials") is False, "Checkout credentials must not persist")
    upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@"))
    require(upload["with"]["name"] == PINS["artifact"]["uploadName"], "Artifact upload name mismatch")
    require(upload["with"]["retention-days"] == PINS["artifact"]["retentionDays"], "Artifact retention mismatch")

    run_steps = [step.get("run", "") for step in steps]
    require(sum("scripts/ci/build-opencode-bundle.sh" in run for run in run_steps) == 1, "External bundle build must run once")
    for patcher in ("tools/patch-opencode-source.py", "tools/patch-opencode-bundle.py"):
        require(not any(patcher in run for run in run_steps), f"External patcher must only run inside its bundle script: {patcher}")
    require(sum(" bunpty work/bun-pty" in run for run in run_steps) >= 2, "bun-pty HEAD must be verified before and after compilation")
    require(sum("OPENCODE_INSTALL_DIR=\"$OPENCODE_INSTALL_DIR\"" in run for run in run_steps) == 1, "Install directory must reach the build")
    text = workflow.read_text()
    for forbidden in ("secrets.", "publish-native-android", "gh release", "docker push", "npm publish"):
        require(forbidden not in text, f"Forbidden workflow operation: {forbidden}")
    print("Independent pins and parsed workflow safety checks: OK")


def external(root: Path) -> None:
    require(git_head(root) == PINS["buildSystem"]["commit"], f"External build revision mismatch: {root}")
    for relative, expected in PINS["buildSystem"]["scriptSha256"].items():
        path = root / relative
        require(path.is_file() and not path.is_symlink(), f"Missing external build input: {path}")
        require(digest(path) == expected, f"External script hash mismatch: {relative}")
    require(
        not (root / "tools/patch-opencode-source.py").read_text().lower().count("clipboard"),
        "Compatible external revision unexpectedly contains a clipboard patch",
    )
    print(f"External build revision and {len(PINS['buildSystem']['scriptSha256'])} script hashes: OK")


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    require(text.count(old) == 1, f"External hardening anchor mismatch: {path}: {old!r}")
    path.write_text(text.replace(old, new, 1))


def harden_external(root: Path) -> None:
    require(git_head(root) == PINS["buildSystem"]["commit"], "External revision changed before hardening")
    bundle = root / "scripts/ci/build-opencode-bundle.sh"
    rust = root / "scripts/ci/build-rust-pty-android.sh"
    require(digest(bundle) == PINS["buildSystem"]["scriptSha256"]["scripts/ci/build-opencode-bundle.sh"], "Bundle script is not pristine")
    require(digest(rust) == PINS["buildSystem"]["scriptSha256"]["scripts/ci/build-rust-pty-android.sh"], "Rust script is not pristine")
    replace_once(
        bundle,
        '"$host_bun" install \\\n  --ignore-scripts \\',
        '"$host_bun" install \\\n  --frozen-lockfile \\\n  --ignore-scripts \\',
    )
    replace_once(
        rust,
        'build_args=(build --release --manifest-path "$SRC/rust-pty/Cargo.toml")',
        'cargo update --manifest-path "$manifest" --package portable-pty --precise 0.9.0\n\n'
        'build_args=(build --release --manifest-path "$SRC/rust-pty/Cargo.toml")',
    )
    replace_once(rust, 'cargo "${build_args[@]}"', 'cargo "${build_args[@]}" --locked')
    for relative, expected in PINS["buildSystem"]["patchedScriptSha256"].items():
        require(digest(root / relative) == expected, f"Hardened external script hash mismatch: {relative}")
    changed = subprocess.check_output(["git", "-C", str(root), "diff", "--name-only"], text=True).splitlines()
    require(sorted(changed) == sorted(PINS["buildSystem"]["patchedScriptSha256"]), "Unexpected external hardening modifications")
    subprocess.run(["git", "-C", str(root), "diff", "--check"], check=True)
    print("Disposable external scripts hardened and re-hashed: frozen Bun lockfile and locked Cargo build")


def bunpty(root: Path) -> None:
    require(git_head(root) == PINS["bunPty"]["commit"], "bun-pty HEAD does not match the immutable commit")
    manifest = root / "rust-pty/Cargo.toml"
    lock = root / "rust-pty/Cargo.lock"
    require(manifest.is_file() and lock.is_file(), "bun-pty manifest or Cargo.lock is missing")
    require(
        'portable-pty = { version = "0.8.1"' in manifest.read_text()
        or 'portable-pty = { version = "0.9"' in manifest.read_text(),
        "Unexpected portable-pty manifest requirement",
    )
    print(f"bun-pty HEAD verified: {PINS['bunPty']['commit']}")


def opentui(root: Path) -> None:
    require(git_head(root) == PINS["openTui"]["commit"], f"OpenTUI revision mismatch: {root}")
    prepare = root / "packages/native/scripts/prepare-zig-deps.sh"
    require(digest(prepare) == PINS["openTui"]["prepareScriptSha256"], "OpenTUI prepare script hash mismatch")
    print("OpenTUI revision and prepare script: OK")


def source(archive: Path, archive_tree: Path, git_tree: Path) -> None:
    require(digest(archive) == PINS["openCode"]["archiveSha256"], "OpenCode source archive SHA-256 mismatch")
    require(git_head(git_tree) == PINS["openCode"]["commit"], "OpenCode Git revision mismatch")
    adapter = git_tree / "packages/tui/src/clipboard.ts"
    require(digest(adapter) == PINS["openCode"]["pristineAdapterSha256"], "OpenCode adapter is not pristine")
    entries = compare_source_trees(archive_tree, git_tree)
    print(f"OpenCode archive, Git revision, and {entries} source entries: OK")


def patched(root: Path) -> None:
    expected = {
        "packages/tui/src/clipboard.ts": PINS["openCode"]["patchedAdapterSha256"],
        "packages/tui/src/clipboard-termux.ts": PINS["openCode"]["coreSha256"],
        "packages/tui/test/clipboard-termux.test.ts": PINS["openCode"]["testTemplateSha256"],
    }
    for relative, expected_hash in expected.items():
        path = root / relative
        require(path.is_file() and not path.is_symlink(), f"Missing patched file: {path}")
        require(digest(path) == expected_hash, f"Patched file hash mismatch: {relative}")
    adapter = (root / "packages/tui/src/clipboard.ts").read_text()
    for marker in ("createTermuxClipboardWriter", "isTermux", "writeWithTermuxFallback", "terminal-only"):
        require(marker in adapter, f"Missing clipboard adapter integration marker: {marker}")
    core = (root / "packages/tui/src/clipboard-termux.ts").read_text()
    for marker in ("const OSC52_FALLBACK_MAX_BYTES = 4 * 1024", 'cmd: ["termux-clipboard-set"]', "await child.stdin.write(text)"):
        require(marker in core, f"Missing native clipboard policy marker: {marker}")
    print("Independent patch hashes and native integration markers: OK")


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("Usage: validate-build.py <config|external|harden-external|bunpty|opentui|source|patched> [arguments]")
    command = sys.argv[1]
    if command == "config" and len(sys.argv) == 4:
        config(Path(sys.argv[2]), sys.argv[3])
    elif command == "external" and len(sys.argv) == 3:
        external(Path(sys.argv[2]))
    elif command == "harden-external" and len(sys.argv) == 3:
        harden_external(Path(sys.argv[2]))
    elif command == "bunpty" and len(sys.argv) == 3:
        bunpty(Path(sys.argv[2]))
    elif command == "opentui" and len(sys.argv) == 3:
        opentui(Path(sys.argv[2]))
    elif command == "source" and len(sys.argv) == 5:
        source(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    elif command == "patched" and len(sys.argv) == 3:
        patched(Path(sys.argv[2]))
    else:
        raise SystemExit("Invalid arguments. See workflow examples.")


if __name__ == "__main__":
    main()
