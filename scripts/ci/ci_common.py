"""Shared, dependency-free CI validation helpers."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
PINS = json.loads((PROJECT / "scripts/build-pins.json").read_text())
SUMMARY_RE = re.compile(r"(?m)^Ran (\d+) tests? across (\d+) files?.*$")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def parse_final_bun_summary(output: str) -> dict[str, int | str | None]:
    ran = list(SUMMARY_RE.finditer(output))
    if not ran:
        return {"pass": None, "fail": None, "assertions": None, "tests": None, "files": None, "rawSummary": None}
    final = ran[-1]
    prefix = output[: final.start()]

    def last(pattern: str) -> int | None:
        matches = list(re.finditer(pattern, prefix))
        return int(matches[-1].group(1)) if matches else None

    return {
        "pass": last(r"(?m)^\s*(\d+) pass\s*$"),
        "fail": last(r"(?m)^\s*(\d+) fail\s*$"),
        "assertions": last(r"(?m)^\s*(\d+) expect\(\) calls\s*$"),
        "tests": int(final.group(1)),
        "files": int(final.group(2)),
        "rawSummary": final.group(0).strip(),
    }


def verified_test_result(result: object, suite: str) -> bool:
    if not isinstance(result, dict) or result.get("suite") != suite:
        return False
    expected = PINS["tests"][suite]
    return (
        result.get("verified") is True
        and result.get("exitCode") == 0
        and result.get("pass") == expected["pass"]
        and result.get("fail") == expected["fail"]
        and result.get("assertions") == expected["assertions"]
        and result.get("tests") == expected["pass"] + expected["fail"]
        and result.get("files") == expected["files"]
        and result.get("rawSummary") is not None
    )


def require_test_results(results: object) -> list[dict]:
    require(isinstance(results, list) and len(results) == 2, "Exactly two test results are required")
    require(
        all(isinstance(result, dict) for result in results),
        "Every test result must be an object",
    )
    suites = [result["suite"] for result in results if isinstance(result, dict) and "suite" in result]
    require(sorted(suites) == ["adapter", "independent"], "Expected exactly one independent and one adapter result")
    for suite in ("independent", "adapter"):
        result = next(result for result in results if result["suite"] == suite)
        require(verified_test_result(result, suite), f"Unverified or inconsistent {suite} test result")
    return results
