# Provenance and licensing notices

This project is derived from the Termux clipboard implementation reviewed and committed in:

- Project: `Spectra010s/opencode-termux`
- Commit: `66155c82ad306d0005fe4afac89068a806dd3db7`
- Source license: MIT, copyright (c) 2026 Oh-My-Litecode Contributors

The extracted implementation and originating tests came from these commit paths:

- `patches/opencode/clipboard-termux.ts`
- `patches/opencode/clipboard-termux.test.ts`
- `tools/patch-opencode-source.py`
- `patches/README.md`

## File-level provenance

| Independent-project file or section | Upstream repository and commit | Upstream path and transformation | Attribution |
| --- | --- | --- | --- |
| `src/clipboard-termux.ts` | `Spectra010s/opencode-termux`, `66155c82ad306d0005fe4afac89068a806dd3db7` | `patches/opencode/clipboard-termux.ts`; extracted byte-for-byte | Oh-My-Litecode Contributors, MIT |
| `src/opencode/2.3.2/clipboard.ts` | `anomalyco/opencode`, `c0ad18b402eb2827fc1ee71c171b1177b3fc02d1`; integration reviewed at the approved fork commit above | `packages/tui/src/clipboard.ts`; upstream adapter retained with the reviewed Termux writer/import/signature/write-path modifications | opencode and Oh-My-Litecode Contributors, MIT |
| `src/opencode/2.3.2/clipboard-termux.test.template.ts`, lines 1–275 | `Spectra010s/opencode-termux`, `66155c82ad306d0005fe4afac89068a806dd3db7` | `patches/opencode/clipboard-termux.test.ts`; originating tests retained with independent paths | Oh-My-Litecode Contributors, MIT |
| Same template, lines 277–307 | Independent project | New non-Termux and NUL-sanitization test | MPREGIT, MIT |
| `test/clipboard-termux.test.ts` | `Spectra010s/opencode-termux`, approved commit above | Core-focused derivative of `patches/opencode/clipboard-termux.test.ts`; OpenCode adapter tests remain in the separate template | Oh-My-Litecode Contributors and MPREGIT, MIT |
| `test/fixtures/opencode-2.3.2/packages/tui/src/clipboard.ts` | `anomalyco/opencode`, `c0ad18b402eb2827fc1ee71c171b1177b3fc02d1` | `packages/tui/src/clipboard.ts`; pristine fixture retained for isolated tests | opencode, MIT |
| `scripts/patch-opencode.ts` | Independent implementation informed by the approved fork's `tools/patch-opencode-source.py` | New deterministic TypeScript check/apply/rollback implementation; no full upstream build system copied | MPREGIT, MIT |

OpenCode 2.3.2 is used for compatibility fixtures and integration templates:

- Upstream: `anomalyco/opencode`
- Commit: `c0ad18b402eb2827fc1ee71c171b1177b3fc02d1`
- License: MIT, copyright (c) 2025 opencode

The OpenTUI integration contract was reviewed against OpenTUI 0.8.4. OpenTUI is MIT-licensed, copyright (c) 2025 opentui. No OpenTUI implementation is vendored into this project.

Bun is a runtime/test prerequisite and is not redistributed by this package. No third-party package dependencies are declared.

## Build-time references

The optional GitHub Actions workflow downloads the maintained Android build logic from `Spectra010s/opencode-termux` at immutable revision `583151dcd742c0c6fa092d0f6b145b33fb3d9d33`. That project is also MIT-licensed. The workflow verifies each executed script's SHA-256, then applies two reviewed lockfile-only compatibility edits to its disposable CI checkout and pins the resulting hashes. It does not modify the original external repository or vendor the external build system into this repository. No external repository content is required at runtime.
