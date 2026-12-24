#!/usr/bin/env python3
"""Phase-aware verification command (specs/QA.md §2).

Usage:
    python scripts/verify_phase.py P00

Runs lint, format check, type checks, the web build and the phase test
suite (unit + integration + UI smoke). Prints one line per step and a
summary with counts, and exits NONZERO on any failure. Later phases add
their steps to PHASES; earlier phases' checks remain active (cumulative).
All steps run offline against local resources only.
"""

import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class Step:
    def __init__(self, name: str, cmd: list[str], cwd: Path = REPO_ROOT) -> None:
        self.name = name
        self.cmd = cmd
        self.cwd = cwd


def p00_steps() -> list[Step]:
    web = REPO_ROOT / "web"
    python_dirs = ["api", "tests", "scripts", "migrations"]
    return [
        Step("backend-lint", ["ruff", "check", *python_dirs]),
        Step("backend-format", ["ruff", "format", "--check", *python_dirs]),
        Step(
            "web-typecheck",
            ["npm", "--silent", "run", "typecheck"],
            cwd=web,
        ),
        Step("web-lint", ["npm", "--silent", "run", "lint"], cwd=web),
        Step("web-build", ["npm", "--silent", "run", "build"], cwd=web),
        Step(
            "tests",
            [sys.executable, "-m", "pytest", "tests", "-v", "--tb=short"],
        ),
    ]


def p01_steps() -> list[Step]:
    """P01 = cumulative P00 checks + the acceptance script with live server."""
    steps = p00_steps()
    steps.append(
        Step(
            "acceptance-p01",
            ["bash", "scripts/acceptance_p01.sh"],
        )
    )
    return steps


def p02_steps() -> list[Step]:
    """P02 = cumulative checks + both acceptance scripts (regression + new)."""
    steps = p00_steps()
    steps.append(Step("acceptance-p01", ["bash", "scripts/acceptance_p01.sh"]))
    steps.append(Step("acceptance-p02", ["bash", "scripts/acceptance_p02.sh"]))
    return steps


def p03_steps() -> list[Step]:
    """P03 = cumulative checks + all three acceptance scripts."""
    steps = p00_steps()
    steps.append(Step("acceptance-p01", ["bash", "scripts/acceptance_p01.sh"]))
    steps.append(Step("acceptance-p02", ["bash", "scripts/acceptance_p02.sh"]))
    steps.append(Step("acceptance-p03", ["bash", "scripts/acceptance_p03.sh"]))
    return steps


def p04_steps() -> list[Step]:
    """P04 = cumulative checks + all four acceptance scripts."""
    steps = p00_steps()
    steps.append(Step("acceptance-p01", ["bash", "scripts/acceptance_p01.sh"]))
    steps.append(Step("acceptance-p02", ["bash", "scripts/acceptance_p02.sh"]))
    steps.append(Step("acceptance-p03", ["bash", "scripts/acceptance_p03.sh"]))
    steps.append(Step("acceptance-p04", ["bash", "scripts/acceptance_p04.sh"]))
    return steps


def p05_steps() -> list[Step]:
    """P05 = cumulative checks + all five acceptance scripts."""
    steps = p00_steps()
    steps.append(Step("acceptance-p01", ["bash", "scripts/acceptance_p01.sh"]))
    steps.append(Step("acceptance-p02", ["bash", "scripts/acceptance_p02.sh"]))
    steps.append(Step("acceptance-p03", ["bash", "scripts/acceptance_p03.sh"]))
    steps.append(Step("acceptance-p04", ["bash", "scripts/acceptance_p04.sh"]))
    steps.append(Step("acceptance-p05", ["bash", "scripts/acceptance_p05.sh"]))
    return steps


PHASES: dict[str, list[Step]] = {
    "P00": p00_steps(),
    "P01": p01_steps(),
    "P02": p02_steps(),
    "P03": p03_steps(),
    "P04": p04_steps(),
    "P05": p05_steps(),
}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in PHASES:
        print(__doc__)
        print(f"Available phases: {', '.join(sorted(PHASES))}")
        return 2

    phase = sys.argv[1]
    steps = PHASES[phase]
    print(f"=== verify_phase {phase}: {len(steps)} steps ===")

    failures: list[tuple[str, int]] = []
    passed = 0
    for step in steps:
        cwd_label = step.cwd.relative_to(REPO_ROOT) if step.cwd != REPO_ROOT else "."
        print(f"\n--- {step.name}: {' '.join(step.cmd)} (cwd={cwd_label})")
        started = time.monotonic()
        try:
            result = subprocess.run(step.cmd, check=False, cwd=step.cwd)
        except FileNotFoundError as exc:
            print(f"STEP FAILED: {step.name}: command not found ({exc})")
            failures.append((step.name, 127))
            continue
        duration = time.monotonic() - started
        status = "PASS" if result.returncode == 0 else f"FAIL (exit {result.returncode})"
        print(f"--- {step.name}: {status} in {duration:.1f}s")
        if result.returncode == 0:
            passed += 1
        else:
            failures.append((step.name, result.returncode))

    print(f"\n=== {phase} summary: {passed}/{len(steps)} steps passed ===")
    if failures:
        for name, code in failures:
            print(f"FAILED step: {name} (exit {code})")
        return 1
    print(f"{phase}: ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
