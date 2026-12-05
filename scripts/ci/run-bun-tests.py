#!/usr/bin/env python3
"""Execute explicitly selected Bun tests and verify their final summaries."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from ci_common import PINS, parse_final_bun_summary


def run_suite(args: argparse.Namespace, runner=subprocess.run) -> dict:
    if args.suite == "independent":
        command = [
            args.bun,
            "test",
            "./test/clipboard-termux.test.ts",
            "./test/patch-opencode.test.ts",
        ]
    else:
        command = [args.bun, "test", "./test/clipboard-termux.test.ts"]
    completed = runner(
        command,
        cwd=args.cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    output = completed.stdout
    print(output, end="")
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(output)
    summary = parse_final_bun_summary(output)
    expected = PINS["tests"][args.suite]
    result = {
        "suite": args.suite,
        "command": command,
        "cwd": str(Path(args.cwd).resolve()),
        "bunVersion": PINS["hostBun"]["version"],
        "exitCode": completed.returncode,
        **summary,
        "expected": expected,
        "warnings": [line for line in output.splitlines() if re.search(r"\bwarn(?:ing)?\b", line, re.I)],
        "log": str(log),
    }
    result["verified"] = (
        completed.returncode == 0
        and summary["pass"] == expected["pass"]
        and summary["fail"] == expected["fail"]
        and summary["assertions"] == expected["assertions"]
        and summary["tests"] == expected["pass"] + expected["fail"]
        and summary["files"] == expected["files"]
    )
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    if not result["verified"]:
        raise SystemExit(f"{args.suite} tests failed or produced unexpected counts; see {log}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=["independent", "adapter"], required=True)
    parser.add_argument("--bun", required=True)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    run_suite(args)


if __name__ == "__main__":
    main()
