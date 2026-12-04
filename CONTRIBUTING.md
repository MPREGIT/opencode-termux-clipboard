# Contributing

## Ground rules

- Keep the core independent of OpenCode imports.
- Never report an unverified clipboard operation as successful.
- Preserve native `termux-clipboard-set` as the primary backend for every payload size.
- Do not raise the 4096-byte OSC 52 limit without evidence for every supported Termux version.
- Use UTF-8 bytes, not JavaScript string length, for payload limits.
- Do not change non-Termux adapter behavior.
- Do not add runtime dependencies without a reviewed justification.
- Never include credentials, user sessions, private transcripts, or device-specific secret paths in changes.

## Testing

Use the existing Bun runtime; do not replace it during validation.

```bash
bun test
bun test test/clipboard-termux.test.ts
bun test test/patch-opencode.test.ts
```

Tests use temporary directories, mocked processes, and an OpenTUI stub. They do not modify an installed OpenCode, user configuration, user sessions, or the system clipboard.

Add or update tests for Unicode byte boundaries, process failure modes, modification refusal, rollback safety, and non-Termux behavior whenever relevant logic changes.

## Adding an OpenCode version

Support is deliberately narrow. For each candidate version:

1. Record the exact upstream version and commit.
2. Review licensing and the clipboard/OpenTUI contracts again.
3. Verify the pristine adapter SHA-256 and expected source structure.
4. Create and review a complete adapter template rather than using unrestricted string replacement.
5. Add pristine fixtures and apply/check/rollback/compatibility tests.
6. Prove that unexpected or locally modified files are never overwritten.
7. Update `README.md`, `docs/ARCHITECTURE.md`, `NOTICE.md`, and `CHANGELOG.md`.

Do not mark a version supported merely because its `package.json` version matches.

## Publication gates

Do not commit, push, tag, release, or publish as part of ordinary development validation. Those operations require explicit human approval, a clean reviewed diff, passing tests, and confirmed target-repository permissions.
