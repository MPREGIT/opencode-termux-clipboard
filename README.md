# OpenCode Termux Clipboard

An independent, reusable Termux clipboard implementation extracted from the reviewed OpenCode Termux fork. It provides a native `termux-clipboard-set` backend, a conservative OSC 52 fallback policy, and a fail-safe integration tool for supported OpenCode source trees.

The core has **no OpenCode imports and no third-party package dependencies**.

This is an independent community project. It is not built by the OpenCode team and is not affiliated with or endorsed by the OpenCode team.

## Motivation

OpenTUI can report an OSC 52 clipboard write as `attempted`. That means a terminal escape sequence was emitted, not that the host clipboard was updated. Treating that result as success can produce a false “copied” notification.

Termux versions also differ in OSC buffer behavior. Older versions with an 8192-character OSC buffer can silently drop large escape sequences. Large transcripts and multilingual text make this especially risky: JavaScript character counts are not UTF-8 byte counts.

This project addresses both problems:

1. Use Termux's native clipboard command first and await its actual subprocess result.
2. Allow an OSC 52 attempt only for payloads of at most **4096 UTF-8 bytes** after native failure.
3. Never turn an unverified OSC 52 attempt into reported success.
4. Refuse OSC 52 for larger payloads and report the real native clipboard failure.

## Clipboard contract

### Native backend

`createTermuxClipboardWriter()`:

- Starts `termux-clipboard-set` without placing text in process arguments.
- Streams the complete string through child stdin.
- Closes stdin and awaits the process exit code.
- Rejects missing executables and nonzero exits.
- Kills and rejects a process that exceeds the configured timeout.
- Uses the same implementation for small text and multi-megabyte transcripts.

A zero native exit status is the native backend's success contract. For device validation, additionally read the clipboard back with `termux-clipboard-get` when content verification matters.

### OSC 52 fallback

`writeWithTermuxFallback()`:

1. Awaits the native writer and returns only after native success.
2. On native failure, calculates `new TextEncoder().encode(text).byteLength`.
3. Throws the native error immediately when the payload exceeds 4096 bytes; OSC 52 is not invoked.
4. For smaller payloads, permits one OSC 52 attempt.
5. Throws `termux-clipboard-set failed and the OSC 52 fallback could not be verified` when the result is merely `attempted`.
6. Throws when OSC 52 is not attempted or reports a local failure.

Consequently, a fallback attempt can be useful to a terminal, but this library never claims that it succeeded without verification.

### Environment detection

`isTermux()` returns true only when:

- the platform is `android`, and
- `TERMUX_VERSION` is present or `PREFIX` is `/data/data/com.termux/files/usr`.

The OpenCode adapter supplies the Termux writer only when this check passes. Its original non-Termux write path and NUL sanitization remain unchanged.

## Project structure

```text
.
├── src/
│   ├── clipboard-termux.ts                 # independent core
│   └── opencode/2.3.2/
│       ├── clipboard.ts                    # reviewed complete adapter template
│       └── clipboard-termux.test.template.ts
├── scripts/patch-opencode.ts               # check/apply/rollback CLI
├── test/
│   ├── clipboard-termux.test.ts            # core tests
│   ├── patch-opencode.test.ts              # integration and safety tests
│   └── fixtures/opencode-2.3.2/            # minimal pristine fixture
├── docs/
│   ├── ARCHITECTURE.md
│   ├── BUILD.md
│   └── RECOVERY.md
├── README.md
├── LICENSE
├── NOTICE.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── package.json
└── tsconfig.json
```

## Prerequisites

For core use and tests:

- Bun 1.4.4 or a later compatible Bun runtime.
- No package installation is needed for the test suite.

For real Termux clipboard access:

- Android/aarch64 Termux environment supported by the native command.
- `termux-clipboard-set` available on `PATH` for native writes.
- `termux-clipboard-get` recommended for manual read-back verification.

For OpenCode integration:

- A disposable source checkout of the exact supported OpenCode version.
- Never target an installed OpenCode, a production checkout, or your only working copy.

## Installation and local use

This repository is in preparation; no package or release has been published.

After publication is separately approved, use an approved immutable ref rather than an arbitrary branch head. For local development, run directly from a reviewed checkout:

```bash
git clone https://github.com/MPREGIT/opencode-termux-clipboard.git
cd opencode-termux-clipboard
bun test
```

As a local TypeScript module:

```ts
import {
  createTermuxClipboardWriter,
  isTermux,
  writeWithTermuxFallback,
} from "./src/clipboard-termux.ts"
```

No runtime dependencies are declared. Bun is not bundled or installed by this project.

## OpenCode integration

### Supported version

Only **OpenCode 2.3.2** is currently supported:

```text
Upstream:         anomalyco/opencode
Commit:           c0ad18b402eb2827fc1ee71c171b1177b3fc02d1
Adapter SHA-256:  10940dac3f0983f46078406fe21ba9f01dc054e64ebc059d3151ab19717e3039
Bun baseline:     1.4.4
OpenTUI baseline: 0.8.4
```

Version equality alone is insufficient. The patcher also checks the expected directory structure, pristine adapter hash, all generated file hashes, and patch-state manifest.

### Inspect a source tree

```bash
bun run scripts/patch-opencode.ts check /path/to/opencode-source
```

Expected states are `pristine` or `applied`. Unsupported versions, unexpected source, symlinks in managed paths, and partial patch states fail closed.

### Apply

```bash
bun run scripts/patch-opencode.ts apply /path/to/opencode-source
```

Apply is deterministic and idempotent. It:

1. Validates OpenCode 2.3.2 metadata and source structure.
2. Requires the exact pristine adapter or a complete existing installation.
3. Refuses unexpected or modified files.
4. Preserves the pristine adapter under `.opencode-termux-clipboard/`.
5. Installs the independent core, adapter template, and test suite.
6. Records a hash manifest.
7. Verifies the completed state before returning.

A second `apply` returns `applied` without rewriting files.

### Build and run patched OpenCode (external build dependency)

This repository modifies a supported **source checkout**. It does not provide a prebuilt Android executable, an Android build toolchain, or a binary installer. Source compatibility and adapter tests are validated; the following compilation/packaging procedure is derived from the pinned maintained workflow but was **not built during this documentation revision**.

The required external build dependency is the `Spectra010s/opencode-termux` native Android workflow. It is needed only while compiling/packaging OpenCode. The independent clipboard implementation has no runtime dependency on that repository.

For a GitHub-hosted pinned-source candidate build, use [the GitHub Actions candidate-build guide](docs/BUILD.md). The repository's `build-android.yml` workflow applies this independent patch before using the reviewed build logic, runs both test suites, inspects the actual native artifacts, and uploads only an unsigned candidate. It fixes the runner series and NDK/Rust versions but does not claim bit-for-bit reproducible output. The manual Linux x86_64 procedure below remains available as an alternative.

#### 1. Obtain and verify the exact OpenCode source

From the independent clipboard repository:

```bash
git clone --no-checkout https://github.com/anomalyco/opencode.git opencode-source
OPENCODE_SOURCE="$PWD/opencode-source"
git -C "$OPENCODE_SOURCE" fetch --depth=1 origin c0ad18b402eb2827fc1ee71c171b1177b3fc02d1
git -C "$OPENCODE_SOURCE" checkout --detach c0ad18b402eb2827fc1ee71c171b1177b3fc02d1
test "$(git -C "$OPENCODE_SOURCE" rev-parse HEAD)" = \
  c0ad18b402eb2827fc1ee71c171b1177b3fc02d1
printf '%s  %s\n' \
  10940dac3f0983f46078406fe21ba9f01dc054e64ebc059d3151ab19717e3039 \
  "$OPENCODE_SOURCE/packages/tui/src/clipboard.ts" | sha256sum -c -
```

Keep this as a Git checkout with the patch as uncommitted changes; the external build script expects a `.git` directory. Do not use an installed OpenCode or your only working checkout.

For an independently downloaded source archive instead, the pinned archive SHA-256 is `cb6486bf0e8a5fb49b5367beca7685e45f311bfe2a38b2ad15c6a3e3bdcf8bc9`. An archive is suitable for source-only patching, but the external bundle script's pre-seeded source workflow below requires a Git checkout.

#### 2. Apply and verify this repository's source patch

```bash
bun run scripts/patch-opencode.ts check "$OPENCODE_SOURCE"
bun run scripts/patch-opencode.ts apply "$OPENCODE_SOURCE"
printf '%s  %s\n' \
  8c0256e0b3cc763df3be62c7f076866402e097869cc8ba15477d8f2119f888f9 \
  "$OPENCODE_SOURCE/packages/tui/src/clipboard.ts" | sha256sum -c -
printf '%s  %s\n' \
  19d7d83349253cdf6d07bcf9ed29c31f00aa1862d10270949c2cd8254d25be5a \
  "$OPENCODE_SOURCE/packages/tui/src/clipboard-termux.ts" | sha256sum -c -
```

These steps change source files only. They do not compile OpenCode or alter an installed binary.

#### 3. Prepare the compatible external Android build workflow

Use this exact external revision:

```text
Repository: Spectra010s/opencode-termux
Revision:   583151dcd742c0c6fa092d0f6b145b33fb3d9d33
OpenCode:   2.3.2 / c0ad18b402eb2827fc1ee71c171b1177b3fc02d1
```

Verified references:

- [External native Android workflow at the compatible revision](https://github.com/Spectra010s/opencode-termux/blob/583151dcd742c0c6fa092d0f6b145b33fb3d9d33/.github/workflows/build-native-android.yml)
- [External native build guide at the compatible revision](https://github.com/Spectra010s/opencode-termux/blob/583151dcd742c0c6fa092d0f6b145b33fb3d9d33/docs/guides/native-v2-build.md)

This revision targets OpenCode 2.3.2 and predates the external repository's own clipboard patch. Later external revisions also install `clipboard-termux.ts` and its tests, and can refuse to overwrite this project's files. Do not silently substitute a later external revision. Historical version examples in the external guide are not the pins for this procedure; the compatible revision's lock file and workflow are authoritative.

```bash
git clone https://github.com/Spectra010s/opencode-termux.git opencode-termux-build
EXTERNAL_ROOT="$PWD/opencode-termux-build"
git -C "$EXTERNAL_ROOT" checkout --detach 583151dcd742c0c6fa092d0f6b145b33fb3d9d33
python3 "$EXTERNAL_ROOT/tools/ocver.py" current  # must print 2.3.2
mkdir -p "$EXTERNAL_ROOT/work/bundle/2.3.2"
mv "$OPENCODE_SOURCE" "$EXTERNAL_ROOT/work/bundle/2.3.2/opencode"
OPENCODE_SOURCE="$EXTERNAL_ROOT/work/bundle/2.3.2/opencode"
```

The external bundle script uses this exact path. It fetches/checks out the same pinned commit before applying its Android patches. If its checkout cannot preserve the uncommitted clipboard changes, stop rather than forcing or resetting it.

#### 4. Install the actual build prerequisites

Use a **Linux x86_64 builder**; the bundle script downloads `bun-linux-x64.zip`, so this is not an on-device aarch64 host build procedure. `ubuntu-latest` is the external workflow's reference environment.

Before building, provide the tools used by that workflow:

- Bash, Git, Python 3, curl, tar/XZ, unzip, `sha256sum`, `file`, and `readelf`
- `dpkg-deb`, gzip, sed, stat, install, and mktemp for bundle packaging
- Rust/rustup with `aarch64-linux-android` added in the build step
- An Android NDK with an aarch64 API-28 sysroot and `llvm-strip`
- Network access for pinned sources and packages

The workflow downloads and verifies Zig 0.17.0 and the host Bun 1.4.4 itself. It also downloads the pinned OpenTUI and OpenCode inputs. Use your host's maintained package manager for missing host tools; no device packages are installed by this clipboard repository.

From `$EXTERNAL_ROOT`, run the external workflow's steps named:

1. `Fetch pinned OpenTUI source`
2. `Install hash-verified Zig`
3. `Verify locked metadata`
4. `Apply OpenTUI Android hardening`
5. `Build Bionic OpenTUI library`
6. `Verify Bionic library`

Those steps are the authoritative maintained commands and must produce:

```text
$EXTERNAL_ROOT/artifacts/transplant/opentui-bionic/libopentui.so
```

Set `NDK` to the same NDK root and `LLVM_STRIP` to its `llvm-strip`, as the workflow does.

#### 5. Compile and package the patched Android bundle

From `$EXTERNAL_ROOT`:

```bash
rustup target add aarch64-linux-android
ANDROID_API=28 bash scripts/ci/build-opencode-bundle.sh
```

The script installs source-build prerequisites with the pinned host Bun, applies the external Android patches, cross-builds the native components, and writes:

```text
artifacts/bundle/2.3.2/
```

Verify that the independent patch survived the external source-preparation steps:

```bash
printf '%s  %s\n' \
  8c0256e0b3cc763df3be62c7f076866402e097869cc8ba15477d8f2119f888f9 \
  "$OPENCODE_SOURCE/packages/tui/src/clipboard.ts" | sha256sum -c -
printf '%s  %s\n' \
  19d7d83349253cdf6d07bcf9ed29c31f00aa1862d10270949c2cd8254d25be5a \
  "$OPENCODE_SOURCE/packages/tui/src/clipboard-termux.ts" | sha256sum -c -
grep -R -l -F 'the OSC 52 fallback could not be verified' artifacts/bundle/2.3.2/lib
grep -R -l -F 'termux-clipboard-set' artifacts/bundle/2.3.2/lib
```

Stop if a hash differs or either string is absent. Do not treat `opencode --version` alone as proof that the fix is present.

Package the already-built bundle:

```bash
mkdir -p dist
bash scripts/ci/package-release-bundle.sh \
  artifacts/bundle/2.3.2 2.3.2 dist 1
(cd dist && sha256sum -c SHA256SUMS)
```

Compilation and packaging are now complete and separate from the earlier source patch. The packaging step creates an unsigned test DEB and tar bundle; it does not publish or install them.

#### 6. Run the patched application in an isolated Termux prefix

Transfer the complete `dist/` directory to the Android device so every file in `SHA256SUMS` is available for verification. Use the tar bundle, not the DEB, for this isolated run.

The device needs the existing runtime dependencies documented by the external package (`bun` 1.4.4, `libc++`, and `ripgrep`). Native clipboard access additionally requires `termux-clipboard-set` on `PATH`; `termux-clipboard-get` is recommended for read-back checks.

```bash
ARTIFACT=/path/to/downloaded/dist
TEST_PREFIX="$HOME/.local/opt/opencode-2.3.2-clipboard-test"
test ! -e "$TEST_PREFIX"
mkdir -p "$TEST_PREFIX"
(cd "$ARTIFACT" && sha256sum -c SHA256SUMS)
tar -xzf "$ARTIFACT/opencode-2.3.2-android-aarch64-bundle.tar.gz" \
  -C "$TEST_PREFIX" bin lib
find "$TEST_PREFIX/lib" -type f -name '*.js' \
  -exec sed -i "s|@TERMUX_PREFIX@/lib/opencode|$TEST_PREFIX/lib/opencode|g" {} +
if grep -rlq '@TERMUX_PREFIX@' "$TEST_PREFIX/lib"; then
  echo 'Unsubstituted bundle path remains' >&2
  exit 1
fi
```

Verify the runnable bundle and embedded fix markers:

```bash
test -x "$TEST_PREFIX/bin/opencode"
test -f "$TEST_PREFIX/lib/opencode/index.js"
grep -R -l -F 'the OSC 52 fallback could not be verified' "$TEST_PREFIX/lib/opencode"
grep -R -l -F 'termux-clipboard-set' "$TEST_PREFIX/lib/opencode"
"$TEST_PREFIX/bin/opencode" --version
```

Run with isolated configuration/data rather than an existing account or sessions:

```bash
mkdir -p "$TEST_PREFIX/home" "$TEST_PREFIX/xdg/config" \
  "$TEST_PREFIX/xdg/data" "$TEST_PREFIX/xdg/state" "$TEST_PREFIX/xdg/cache"
env \
  HOME="$TEST_PREFIX/home" \
  XDG_CONFIG_HOME="$TEST_PREFIX/xdg/config" \
  XDG_DATA_HOME="$TEST_PREFIX/xdg/data" \
  XDG_STATE_HOME="$TEST_PREFIX/xdg/state" \
  XDG_CACHE_HOME="$TEST_PREFIX/xdg/cache" \
  "$TEST_PREFIX/bin/opencode"
```

For clipboard verification, use the existing copy action on synthetic text and compare `termux-clipboard-get` with the fixture. Also test the native-failure path: an unverified OSC 52 attempt must not display a success notification.

#### 7. Installation is a separate decision

The isolated prefix above runs the patched application without replacing the installed OpenCode or changing its configuration. This repository provides no global binary installer.

Installing the generated DEB or moving the bundle into `$PREFIX` is a separate system-modifying operation and is not required for validation. Review the unsigned artifact and obtain explicit approval before any such installation. Do not confuse `apply` (source), `build-opencode-bundle.sh` (compilation), `package-release-bundle.sh` (packaging), and installation of the resulting artifact.

### Roll back

```bash
bun run scripts/patch-opencode.ts rollback /path/to/opencode-source
```

Rollback validates every patched file and the pristine backup before changing anything. It restores the adapter, removes generated files/state, and verifies the pristine result. Modified patched files are never deleted or overwritten merely to force rollback.

Rollback of an already pristine tree is a no-op. Multi-file changes cannot be one filesystem transaction; the backup and manifest are retained until rollback completes. See `docs/ARCHITECTURE.md` for failure boundaries.

## Testing

Run everything with the existing Bun runtime:

```bash
bun test
```

Focused suites:

```bash
bun test ./test/clipboard-termux.test.ts ./test/patch-opencode.test.ts
bun test test/clipboard-termux.test.ts
bun test test/patch-opencode.test.ts
```

Workflow and artifact-validator checks use only Python's standard library:

```bash
python3 -B -m unittest discover -s scripts/ci/tests -v
python3 -B scripts/ci/validate-build.py config .github/workflows/build-android.yml "$(command -v bun)"
```

The integration suite creates temporary OpenCode fixtures and invokes the real patcher. It also runs the complete extracted adapter test template, including a non-Termux compatibility test, against an isolated OpenTUI stub. The CI runner selects the two independent files explicitly so downloaded source trees cannot affect discovery, and parses the final summary from each Bun process.

Test counts are reported without nesting inflation:

- **24 top-level standalone tests** run by `bun test`: **16 core tests** plus **8 integration tests**.
- One of those 8 integration tests executes a separate **19-test OpenCode adapter suite** in an isolated subprocess.
- The nested 19 tests are not included in the top-level count of 24 and must not be added to it.

Coverage includes:

- Termux detection and Android validation
- English, Persian, mixed Unicode, and Markdown
- Multi-megabyte stdin payloads
- Missing native executable
- Nonzero process exit
- Timeout and process termination
- Exactly 4096 UTF-8 bytes and larger payloads
- Persian character/byte-count differences
- No false success after unverified OSC 52
- Deterministic and idempotent patching
- Unsupported versions and unexpected modifications
- Clean rollback and rollback modification refusal
- Non-Termux behavior and NUL removal

Tests do not use the real system clipboard, modify an installed OpenCode, or access user sessions/configuration.

## Limitations and troubleshooting

### Native command is missing

Short payloads may receive one OSC 52 attempt, but the overall operation reports an unverified clipboard failure. Payloads over 4096 bytes do not attempt OSC 52. Install/repair the native command outside this project or restore its `PATH`; do not treat the fallback as confirmed delivery.

### Native command exits nonzero

The native error is preserved for oversized payloads. Small payloads can attempt OSC 52, but an unverified attempt still rejects. There is no automatic blind retry.

### Clipboard content differs after native success

Read back using `termux-clipboard-get` and compare exact bytes. Investigate the native Termux package, Android clipboard behavior, and competing clipboard managers. This project does not claim that process exit zero is an independent content read-back.

### Patch reports unsupported source

Use the exact OpenCode 2.3.2 source and pristine adapter. Do not bypass the hash checks. Locally modified adapters require manual reconciliation in a disposable branch before patching.

### Patch reports partial or modified state

The patcher intentionally stops. Inspect the source and `.opencode-termux-clipboard/` manifest/backup. No reset, forced overwrite, or deletion is performed automatically. Follow [the conservative interrupted-patch recovery guide](docs/RECOVERY.md) for exact hash checks and stop conditions; use a fresh disposable checkout whenever observed files differ from documented expectations.

### Large fallback is refused

This is intentional. Native clipboard support is required for payloads over 4096 UTF-8 bytes. Raising the limit would reintroduce unverified behavior on older Termux versions.

## Provenance and license

The implementation was extracted from approved commit `66155c82ad306d0005fe4afac89068a806dd3db7` in `Spectra010s/opencode-termux`.

The source fork, OpenCode, and OpenTUI reviewed for this project are MIT-licensed. This project uses MIT and retains the relevant copyright/provenance notices in `LICENSE` and `NOTICE.md`. Bun is a prerequisite, not a redistributed dependency.

See `CONTRIBUTING.md` for supported-version updates and publication gates.
