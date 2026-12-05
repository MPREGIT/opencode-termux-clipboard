# GitHub Actions Android Candidate Build

## Status and boundaries

`.github/workflows/build-android.yml` is a manually dispatched, unsigned candidate build for OpenCode 2.3.2 with this repository's independent Termux clipboard integration.

The workflow does not:

- Run on pushes or create releases/tags
- Sign artifacts or publish packages
- Deploy or install OpenCode
- Require repository secrets or production credentials
- Modify the original `Spectra010s/opencode-termux` repository
- Modify an existing OpenCode installation, user configuration, sessions, or user data

No candidate has been built by this documentation. A future run requires an approved commit containing the workflow on the selected ref.

## Immutable inputs

| Input | Pin |
|---|---|
| OpenCode | 2.3.2 / `c0ad18b402eb2827fc1ee71c171b1177b3fc02d1` |
| OpenCode archive SHA-256 | `cb6486bf0e8a5fb49b5367beca7685e45f311bfe2a38b2ad15c6a3e3bdcf8bc9` |
| Pristine adapter SHA-256 | `10940dac3f0983f46078406fe21ba9f01dc054e64ebc059d3151ab19717e3039` |
| Patched adapter SHA-256 | `8c0256e0b3cc763df3be62c7f076866402e097869cc8ba15477d8f2119f888f9` |
| Clipboard core SHA-256 | `19d7d83349253cdf6d07bcf9ed29c31f00aa1862d10270949c2cd8254d25be5a` |
| Adapter test template SHA-256 | `e84c5590ef2bbc1b96f6621bbf729132cc9abcedfb54cafd1bac282a574bd925` |
| Compatible build system | `Spectra010s/opencode-termux` / `583151dcd742c0c6fa092d0f6b145b33fb3d9d33` |
| OpenTUI | 0.8.4 / `d4a2af24ba50636da5f222367f91746a1bf89644` |
| Zig | 0.17.0 |
| Host Bun | 1.4.4 |
| bun-pty | 0.4.11 / `a582ae17cc6c41cb890b142c48669936541339c7` |
| portable-pty | 0.9.0 selected by the reviewed Cargo update |
| Android target | `aarch64-linux-android`, API 28 |
| Build host | GitHub-hosted `ubuntu-24.04`, Linux x86_64 |
| Android NDK | `27.3.13750724` from the runner SDK |
| Rust | `1.85.0` with `aarch64-linux-android` |

`scripts/build-pins.json` is the machine-readable source of truth for these pins and the expected test/artifact values. The workflow validates the external revision and every external script it executes. Two explicitly reviewed compatibility edits are then applied only to the disposable CI checkout: Bun installation uses `--frozen-lockfile`, and Cargo performs one precise portable-pty 0.9.0 update before compiling with `--locked`. Their patched SHA-256 values are also pinned. The original external repository is never modified and remains a build-time dependency only.

## Build sequence

1. Check out the independent repository without persisting credentials, and download/SHA-256-verify host Bun 1.4.4.
2. Parse the workflow with `Bun.YAML` and validate its trigger, permissions, Actions, environment, and pins.
3. Fetch the compatible external build system at the immutable commit and verify every executed script's SHA-256. Apply and re-hash the two reviewed disposable lockfile hardening edits.
4. Fetch the exact OpenCode commit. Separately download the source archive, verify its SHA-256, and compare every archive file against the Git checkout.
5. Run `scripts/patch-opencode.ts check` and `apply` twice. Verify the `applied` state, idempotence, file hashes, native integration, stdin writer, and 4096-byte fallback limit.
6. Run only `test/clipboard-termux.test.ts` and `test/patch-opencode.test.ts`: exactly 24 top-level tests and 75 assertions. The nested adapter process separately requires 19 tests and 44 assertions without inflating the parent count.
7. Fetch and verify OpenTUI, install hash-verified Zig, select the pinned NDK/Rust toolchain, and verify native metadata.
8. Build and inspect the Bionic OpenTUI library for aarch64, Bionic linkage, FFI guards, and path leakage.
9. Fetch bun-pty by its full immutable commit and verify `HEAD`. Run the external bundle script once; it alone applies the external OpenCode patchers once, installs with a frozen Bun lockfile, refreshes portable-pty precisely, and compiles Cargo with `--locked`.
10. Recheck independent clipboard hashes and bun-pty `HEAD`, require `report.json` to contain `@TERMUX_PREFIX@/lib/opencode`, and check bundle integration markers.
11. Run the actual patched OpenCode adapter suite: exactly 19 tests and 44 assertions. Recheck clipboard hashes.
12. Package the unsigned DEB and tar bundle without invoking signing or publication.
13. Write `build-report.json`, `test-results.json`, and `SHA256SUMS`, requiring exactly one verified result for each suite.
14. Inspect the actual DEB and TAR payloads: exact safe inventories/modes, transformed byte equality with build outputs, native AArch64/Bionic dependencies, OpenTUI/bunfig assets, launcher references, clipboard markers, APT metadata, reports, and complete recursive checksum coverage.
15. Upload the candidate for 14 days.

A failed hash, test count, architecture check, integration marker, or inventory check stops the workflow before upload.

## Dispatch after explicit approval

Commit and push the workflow to the approved ref before dispatching it. This task does not perform those operations.

Dispatch **only** this workflow:

```bash
gh workflow run build-android.yml \
  --repo MPREGIT/opencode-termux-clipboard \
  --ref main
```

Never substitute `publish-native-android.yml` or a release workflow.

## Inspect the run

List recent runs and verify `headSha` equals the approved commit containing the workflow:

```bash
gh run list \
  --repo MPREGIT/opencode-termux-clipboard \
  --workflow=build-android.yml \
  --event workflow_dispatch \
  --limit 5 \
  --json databaseId,headSha,status,conclusion,url,displayTitle
```

Watch the selected run:

```bash
gh run watch <run-id> \
  --repo MPREGIT/opencode-termux-clipboard \
  --exit-status
```

Also review the run page and all test logs. Artifact creation alone is not test evidence.

## Download and verify

Download the exact candidate artifact:

```bash
gh run download <run-id> \
  --repo MPREGIT/opencode-termux-clipboard \
  -n opencode-2.3.2-android-aarch64-clipboard-candidate \
  -D opencode-clipboard-candidate
```

Verify every covered file:

```bash
cd opencode-clipboard-candidate
sha256sum -c SHA256SUMS
```

Inspect the machine-readable evidence:

```bash
python3 -m json.tool build-report.json
python3 -m json.tool test-results.json
python3 -m json.tool report.json
```

The report includes source commits, toolchain versions, test counts/assertions/exit codes, the actual post-update bun-pty `Cargo.lock` SHA-256, external bundle metadata, and artifact hashes. The lock hash records what CI resolved; it does not make that resolution independently reproducible. `SHA256SUMS` includes `build-report.json` and the test logs; the build report's own artifact map intentionally excludes itself and `SHA256SUMS`.

## Expected top-level artifacts

```text
opencode_2.3.2-1_aarch64.deb
opencode-2.3.2-android-aarch64-bundle.tar.gz
Packages
Packages.gz
Release
SHA256SUMS
build-report.json
report.json
supply-chain-lock.json
test-results.json
test-logs/independent.log
test-logs/adapter.log
```

The DEB is for later separately approved package validation. Do not install it during build review. The tar bundle is the appropriate input for a later isolated, read-only device-validation plan.

## Remaining limitations

- Workflow YAML, source hashes, and local validators can be checked locally, but only an actual approved GitHub Actions run can prove the full native build.
- `ubuntu-24.04` fixes the runner series but not its image revision. The required NDK `27.3.13750724` is selected explicitly from the runner SDK and fails if unavailable; its archive is not independently downloaded by this project.
- Rust is pinned to 1.85.0. The reviewed compatibility step uses `cargo update --package portable-pty --precise 0.9.0` because the bun-pty 0.4.11 manifest/lock pair predates Android support. Cargo compilation then uses `--locked`, but transitive registry resolution during that one update is not independently hash-pinned by this repository.
- Artifact timestamps, package metadata, and run-specific reports prevent a claim of bit-for-bit identical output across runs. Source and toolchain inputs are pinned where practical; this is not a reproducible-build proof.
- The candidate is unsigned. Checksums provide integrity comparison, not a signature or independent provenance proof.
- No real-device clipboard behavior is validated by CI. Native exit status and OSC 52 limitations still require manual device testing with isolated configuration.
