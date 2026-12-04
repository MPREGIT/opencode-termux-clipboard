# Changelog

All notable changes are documented here. The format follows Keep a Changelog principles.

## [Unreleased]

### Added

- Independent Termux clipboard implementation extracted from approved source commit `66155c82ad306d0005fe4afac89068a806dd3db7`.
- Native `termux-clipboard-set` streaming with exit-code checks, timeout termination, and no payload in process arguments.
- Conservative OSC 52 fallback limited to 4096 UTF-8 bytes.
- Explicit failure after every unverified OSC 52 attempt.
- Deterministic OpenCode 2.3.2 apply/check/rollback tool with source hashes and modification refusal.
- Core, adapter, Unicode, large-payload, integration, rollback, and non-Termux tests.
- MIT license and source-provenance notices.
