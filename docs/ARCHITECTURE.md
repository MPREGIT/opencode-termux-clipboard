# Architecture

## 1. Separation of concerns

The project has three layers:

1. **Independent core (`src/clipboard-termux.ts`)**: Termux detection, native subprocess writing, timeout handling, UTF-8 sizing, and fallback outcome policy. It imports no OpenCode or OpenTUI code.
2. **Versioned OpenCode templates (`src/opencode/2.3.2/`)**: a complete reviewed adapter and its compatibility tests for one exact upstream source version.
3. **Integration driver (`scripts/patch-opencode.ts`)**: validates, installs, inspects, and rolls back those templates without unrestricted source replacement.

This keeps reusable clipboard behavior testable without OpenCode while limiting upstream-specific code to an explicit compatibility boundary.

## 2. Execution paths

### Termux native path

```text
text
  -> termux-clipboard-set process
  -> stdin write + stdin end
  -> awaited exit status
       -> zero: success
       -> nonzero/start failure/timeout: clipboard error
```

The payload never enters process arguments. Timeout starts after successful spawn; expiration sends `SIGKILL`, awaits process settlement, and rejects. The timer is cleared in `finally`.

### Fallback path

```text
native error
  -> TextEncoder UTF-8 byte count
       -> > 4096: original native error; no OSC 52 call
       -> <= 4096: one OSC 52 call
            -> attempted: unverified clipboard error
            -> local-failure/not-attempted: clipboard error
```

There is no successful OSC 52 result in the current OpenTUI contract used by the adapter. Therefore `attempted` cannot resolve the operation successfully.

### Non-Termux path

The adapter receives an optional Termux writer. If absent, it uses the original OpenTUI `all-available` call and original result handling. Both paths remove NUL characters before writing, matching upstream's text constraint.

## 3. Supported-source boundary

OpenCode 2.3.2 support is bound to:

- package name `opencode` and version `2.3.2`;
- expected `packages/tui/src` and `packages/tui/test` structure;
- pristine adapter SHA-256 `10940dac3f0983f46078406fe21ba9f01dc054e64ebc059d3151ab19717e3039`;
- exact hashes for the independent core, complete patched adapter, and test template.

The patcher refuses managed-path symlinks and unexpected files. It does not infer compatibility from a similar version or adapter fragment.

## 4. Deterministic installation

A complete versioned adapter template replaces fragile incremental string substitution. Apply has two accepted starting states:

- **Pristine:** exact upstream adapter and no generated files/state.
- **Applied:** exact adapter/core/test hashes, valid pristine backup, and valid manifest.

Anything else is unexpected and read-only failure results.

For pristine application:

1. Create `.opencode-termux-clipboard/`.
2. Preserve the exact pristine adapter as `backup-clipboard.ts`.
3. Create core and test files with exclusive-create semantics.
4. Replace the adapter through a same-directory temporary file and rename.
5. Write `manifest.json` containing version and hashes.
6. Reinspect every file before reporting `applied`.

Repeated application of the exact state is a content-preserving no-op.

## 5. Rollback and failure boundaries

Rollback accepts only a fully verified applied state. It restores the backup through atomic rename, removes generated core/test files and state, then verifies the pristine state.

Safety properties:

- Modified patched files are not deleted.
- Invalid backups/manifests stop rollback.
- Unexpected state-directory contents stop rollback.
- Already pristine rollback is a no-op.
- Single-file replacement uses same-directory rename.
- New files use exclusive creation.

There is no claim of an atomic multi-file filesystem transaction. A crash can leave partial evidence for manual recovery. The backup and manifest identify the intended pristine adapter; the tool never responds to an unexpected partial state by deleting it automatically.

Interrupted apply can leave a state directory without a manifest, partial generated files, or a replaced adapter without a completed manifest. Interrupted rollback can leave an already restored pristine adapter alongside generated files and backup state. In either case, later `check`, `apply`, or `rollback` calls deliberately reject the partial state. Follow [the conservative recovery procedure](RECOVERY.md): verify every current and backup hash, remove only reviewed hash-matching generated files, and use a fresh disposable checkout whenever observed state differs from documented expectations.

## 6. Test architecture

### Core suite

Uses mocked `Bun.spawn` processes to verify stdin integrity, commands, exit statuses, and kills. Payloads include English, Persian, mixed Unicode/Markdown, and multi-megabyte synthetic text. No real clipboard process is required.

### Integration suite

Creates unique temporary OpenCode roots from a minimal pristine fixture, then exercises the real patch functions and CLI. Tests cover determinism, idempotence, unsupported versions, modified sources, partial states, rollback, and invalid usage.

The suite also installs the adapter test template into a temporary root and runs it with a minimal OpenTUI module stub. This executes the extracted adapter tests plus non-Termux compatibility coverage without installing dependencies or touching source checkouts.

Temporary roots are removed after tests. Tests do not access user HOME configuration, sessions, credentials, installed OpenCode files, or the device clipboard.

## 7. Dependency and licensing posture

Runtime dependencies: none. Test/development runtime: Bun 1.4.4 or compatible later runtime.

The source fork, OpenCode, and OpenTUI licenses reviewed for the extracted code and integration contracts are MIT. Required copyright and permission notices are retained. `NOTICE.md` records exact source commits and distinguishes referenced contracts from vendored code.

## 8. Deliberate limitations

- Only OpenCode 2.3.2 is supported.
- OSC 52 verification is unavailable, so every unverified attempt rejects.
- Native exit zero is not a clipboard read-back; manual/device tests should compare content.
- No background retry, queue, scheduler, or persistent clipboard history exists.
- Supported-version additions require new reviewed templates, hashes, and tests rather than relaxed validation.
