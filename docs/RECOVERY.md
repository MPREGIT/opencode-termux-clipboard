# Conservative Interrupted-Patch Recovery

This procedure applies only to OpenCode 2.3.2 sources patched by this repository. It is intentionally manual: there is no automated recovery command and no claim of multi-file atomicity.

## 1. Stop conditions and safety rules

Stop manual recovery and use a fresh disposable source checkout when any of these is true:

- An observed hash does not match the documented expectation for that file.
- A file has been edited subsequently, or you cannot distinguish an interrupted write from a user modification.
- A managed path is a symlink or has an unexpected type.
- The state directory contains unknown entries.
- The backup is missing or invalid and the current adapter is not pristine.
- You are not certain which checkout produced the observed files.

Never use recursive wildcard deletion, discard an unknown file, or overwrite an adapter before verifying both its current hash and the backup hash. When in doubt, preserve the checkout for diagnosis and start again from a fresh disposable checkout.

## 2. Paths and expected hashes

Run these commands from the independent clipboard repository. Set `ROOT` to the **disposable** OpenCode source checkout:

```bash
ROOT=/path/to/opencode-source
ADAPTER="$ROOT/packages/tui/src/clipboard.ts"
CORE="$ROOT/packages/tui/src/clipboard-termux.ts"
TESTS="$ROOT/packages/tui/test/clipboard-termux.test.ts"
STATE="$ROOT/.opencode-termux-clipboard"
BACKUP="$STATE/backup-clipboard.ts"
MANIFEST="$STATE/manifest.json"

PRISTINE=10940dac3f0983f46078406fe21ba9f01dc054e64ebc059d3151ab19717e3039
PATCHED=8c0256e0b3cc763df3be62c7f076866402e097869cc8ba15477d8f2119f888f9
CORE_HASH=19d7d83349253cdf6d07bcf9ed29c31f00aa1862d10270949c2cd8254d25be5a
TESTS_HASH=e84c5590ef2bbc1b96f6621bbf729132cc9abcedfb54cafd1bac282a574bd925
```

Inspect existing files without changing them:

```bash
ls -ld "$ADAPTER" "$CORE" "$TESTS" "$STATE" "$BACKUP" "$MANIFEST" 2>/dev/null || true
sha256sum "$ADAPTER" "$BACKUP" "$CORE" "$TESTS" 2>/dev/null || true
```

Expected values:

| File | Expected SHA-256 |
|---|---|
| Pristine OpenCode 2.3.2 adapter | `$PRISTINE` |
| Patched adapter produced by this project | `$PATCHED` |
| Independent core | `$CORE_HASH` |
| Generated adapter test file | `$TESTS_HASH` |
| Valid pristine backup | `$PRISTINE` |

To compare one value explicitly:

```bash
printf '%s  %s\n' "$PRISTINE" "$BACKUP" | sha256sum -c -
printf '%s  %s\n' "$PATCHED" "$ADAPTER" | sha256sum -c -
printf '%s  %s\n' "$CORE_HASH" "$CORE" | sha256sum -c -
printf '%s  %s\n' "$TESTS_HASH" "$TESTS" | sha256sum -c -
```

Run a check only on files that exist; a missing file makes `sha256sum` report an error rather than a hash match.

A backup is valid only when it is a regular, non-symlink file whose SHA-256 is exactly `$PRISTINE`. A manifest is informational until its JSON and every referenced hash have been checked:

```bash
python3 -m json.tool "$MANIFEST" >/dev/null
```

If the manifest is missing, truncated, malformed, or inconsistent with the files, treat it as absent and use the interrupted-apply procedure below.

## 3. Interrupted apply

### 3.1 State directory exists but the adapter is unchanged

First verify:

```bash
printf '%s  %s\n' "$PRISTINE" "$ADAPTER" | sha256sum -c -
ls -la "$STATE"
sha256sum "$BACKUP" "$CORE" "$TESTS" 2>/dev/null || true
```

The adapter must equal `$PRISTINE`. If a backup exists, it must also equal `$PRISTINE`.

- Missing generated core/test files need no deletion.
- A complete generated core/test file can be removed only after its hash matches `$CORE_HASH` or `$TESTS_HASH`, respectively.
- If a generated file has a different hash, it may be a partial write or a user modification. **Stop.** Do not delete it; use a fresh disposable checkout.
- The state directory can be removed only after reviewing its entries and confirming that it contains no unknown files and no user data. A valid backup can be preserved elsewhere before cleanup if desired.

After removing only hash-verified generated files and the reviewed state directory, verify:

```bash
printf '%s  %s\n' "$PRISTINE" "$ADAPTER" | sha256sum -c -
test ! -e "$CORE" && test ! -e "$TESTS" && test ! -e "$STATE"
bun run scripts/patch-opencode.ts check "$ROOT"
```

The expected final state is `pristine`.

### 3.2 Adapter was replaced but the manifest is missing or incomplete

Verify all of these before changing anything:

```bash
printf '%s  %s\n' "$PATCHED" "$ADAPTER" | sha256sum -c -
printf '%s  %s\n' "$PRISTINE" "$BACKUP" | sha256sum -c -
printf '%s  %s\n' "$CORE_HASH" "$CORE" | sha256sum -c -
printf '%s  %s\n' "$TESTS_HASH" "$TESTS" | sha256sum -c -
```

Only if every command succeeds:

1. Restore the validated backup:

   ```bash
   cp -- "$BACKUP" "$ADAPTER"
   printf '%s  %s\n' "$PRISTINE" "$ADAPTER" | sha256sum -c -
   ```

2. Remove only the two generated files whose hashes were just verified.
3. Review the state entries and remove the reviewed state directory only if it contains no unknown files or user data.
4. Run the pristine verification in section 3.1.

If the adapter, backup, core, or test hash differs, **stop and use a fresh disposable checkout**. Do not restore over an unexpected adapter and do not delete an unexpected generated file.

### 3.3 Partial generated core/test files

An interrupted `open(..., "wx")` can leave a partial file. Its hash will normally differ from `$CORE_HASH` or `$TESTS_HASH`.

The conservative rule is:

- Hash-matching generated files can be removed as described above.
- Nonmatching files must not be assumed disposable, even if their names match generated files. Preserve them and restart in a fresh disposable checkout.

This avoids deleting a subsequently edited file merely because it resembles a partial write.

### 3.4 Incomplete temporary adapter files

Atomic adapter replacement can leave a temporary file after a hard interruption. Inspect, without deleting:

```bash
find "$ROOT/packages/tui/src" -maxdepth 1 \
  -name '.clipboard.ts.clipboard-*.tmp' -print
```

For each candidate, verify that it is a regular, non-symlink file and inspect its hash and content classification. The active adapter must independently match `$PRISTINE` or `$PATCHED` before considering cleanup.

Do not pipe this `find` output to `rm` and do not use a wildcard removal command. Remove a temporary file only when its exact path is known to belong to the interrupted operation and the active adapter has been verified. Otherwise, leave it and use a fresh disposable checkout.

## 4. Interrupted rollback

Rollback restores the adapter before removing generated files and state. An interruption can therefore leave a pristine adapter with generated files still present.

### 4.1 Original adapter restored; generated files and backup/manifest remain

Verify:

```bash
printf '%s  %s\n' "$PRISTINE" "$ADAPTER" | sha256sum -c -
printf '%s  %s\n' "$PRISTINE" "$BACKUP" | sha256sum -c -
printf '%s  %s\n' "$CORE_HASH" "$CORE" | sha256sum -c -
printf '%s  %s\n' "$TESTS_HASH" "$TESTS" | sha256sum -c -
ls -la "$STATE"
```

If every applicable hash matches and the state directory contains only the reviewed backup/manifest:

1. Remove only the hash-verified generated core/test files.
2. Remove the reviewed state directory.
3. Run the final pristine verification below.

If the core/test file was subsequently modified, do not delete it. Preserve it and use a fresh disposable checkout.

### 4.2 State directory was partially removed

Inspect exactly what remains:

```bash
ls -la "$STATE" 2>/dev/null || true
sha256sum "$ADAPTER" "$BACKUP" "$CORE" "$TESTS" 2>/dev/null || true
```

- If the adapter is pristine, missing generated files need no action.
- Remaining generated files must match their expected hashes before removal.
- A remaining backup is useful evidence but is not needed after the adapter has been independently verified as pristine.
- Remove only reviewed remaining state entries and the state directory when no unknown files or user data are present.

If the adapter is still patched and the backup is gone or invalid, **stop**. Do not invent a replacement from an unverified source. Restore from a fresh disposable checkout.

### 4.3 Final pristine verification was not completed

After the expected generated files and state have been handled conservatively:

```bash
printf '%s  %s\n' "$PRISTINE" "$ADAPTER" | sha256sum -c -
test ! -e "$CORE"
test ! -e "$TESTS"
test ! -e "$STATE"
bun run scripts/patch-opencode.ts check "$ROOT"
```

All commands must succeed and `check` must report `pristine`. If any observed hash or file state differs, stop rather than forcing the checkout into an assumed clean state.

## 5. Fresh-checkout recovery is preferred when uncertain

A fresh disposable checkout is safer than in-place recovery whenever hashes differ, a backup is unusable, files have unknown provenance, or state has been edited manually. Follow the exact source acquisition and integrity-verification steps in `README.md`, then apply the patch again. Preserve the old checkout read-only until any needed local changes have been identified and copied deliberately.
