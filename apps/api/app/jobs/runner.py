"""
Project verification and deploy recipes, run on the board as background jobs.

    python -m app.jobs.runner checks [--repeat N]
    python -m app.jobs.runner recipe <name>

Nothing here is invented: `checks` runs the linters, type checkers, test suites and vulnerability audits
the project already declares and that are installed; `recipe` runs a human-written `.desk/recipes.json`.
Both print what they ran and the real exit codes, and exit non-zero when anything failed.

A recipe file looks like:

    {"site": {"steps": ["git pull", "npm ci", "npm run build"],
              "verify": "curl -fsS http://localhost:3000/health",
              "rollback": ["git checkout -", "npm ci", "npm run build"]}}

The desk only runs it, verifies the result and rolls back when verification fails. The operator owns the scripts.
"""

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

STEP_TIMEOUT = 900


def _root() -> Path:
    from app.edge.files import DESK_ROOT

    return DESK_ROOT


def detect_checks(root: Path) -> List[Tuple[str, str, bool]]:
    """(label, command, is_test_suite) for what the project declares and the board can run."""
    found: List[Tuple[str, str, bool]] = []
    has_py = any(root.rglob("*.py")) if root.exists() else False
    if has_py and shutil.which("ruff"):
        found.append(("python lint (ruff)", "ruff check .", False))
    elif has_py and shutil.which("flake8"):
        found.append(("python lint (flake8)", "flake8 .", False))
    if has_py and shutil.which("mypy") and (root / "mypy.ini").exists():
        found.append(("python types (mypy)", "mypy .", False))
    if has_py and (any(root.glob("test_*.py")) or any(root.glob("**/test_*.py")) or (root / "tests").exists()):
        if subprocess.run(["python3", "-c", "import pytest"], capture_output=True).returncode == 0:
            found.append(("python tests (pytest)", "python3 -m pytest -q -x", True))
    if has_py and shutil.which("pip-audit") and (root / "requirements.txt").exists():
        found.append(("python vulnerabilities (pip-audit)", "pip-audit -r requirements.txt", False))
    pkg = root / "package.json"
    if pkg.exists() and shutil.which("npm"):
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        for key in ("lint", "typecheck", "test"):
            if key in scripts:
                found.append((f"node {key} (npm run {key})", f"npm run {key} --silent", key == "test"))
        if (root / "tsconfig.json").exists() and "typecheck" not in scripts and (root / "node_modules").exists():
            found.append(("typescript (tsc)", "npx --no-install tsc --noEmit", False))
        if (root / "package-lock.json").exists():
            found.append(("node vulnerabilities (npm audit)", "npm audit --omit=dev --audit-level=high", False))
    return found


def _run(cmd: str, cwd: Path) -> Tuple[int, str, float]:
    start = time.time()
    try:
        res = subprocess.run(cmd, shell=True, cwd=str(cwd), capture_output=True, text=True, timeout=STEP_TIMEOUT)
        return res.returncode, (res.stdout or "") + (res.stderr or ""), time.time() - start
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {STEP_TIMEOUT}s", time.time() - start


def run_checks(repeat: int = 1) -> int:
    root = _root()
    checks = detect_checks(root)
    if not checks:
        print("No checks found: the workspace declares no linter, type checker, test suite or audit that is installed here.")
        return 0
    failures = 0
    summary: List[Dict[str, object]] = []
    for label, cmd, is_tests in checks:
        runs = max(1, repeat) if is_tests else 1
        results = []
        for i in range(runs):
            code, out, secs = _run(cmd, root)
            results.append(code == 0)
            print(f"\n=== {label}  [{cmd}]  run {i + 1}/{runs}  exit {code}  {secs:.1f}s")
            print(out[-2500:])
        passed = sum(results)
        flaky = 0 < passed < runs
        if passed < runs:
            failures += 1
        summary.append({"check": label, "runs": runs, "passed": passed, "flaky": flaky})
    print("\n=== SUMMARY")
    for row in summary:
        mark = "FLAKY" if row["flaky"] else ("ok" if row["passed"] == row["runs"] else "FAILED")
        print(f"{mark:7} {row['check']}  ({row['passed']}/{row['runs']} passed)")
    print(json.dumps({"summary": summary, "failed_checks": failures}))
    return 1 if failures else 0


def load_recipes(root: Path) -> Dict[str, Dict[str, object]]:
    try:
        data = json.loads((root / ".desk" / "recipes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run_recipe(name: str) -> int:
    root = _root()
    recipe = load_recipes(root).get(name)
    if not isinstance(recipe, dict):
        print(f"No recipe named {name!r} in .desk/recipes.json")
        return 2
    steps: List[str] = [str(s) for s in recipe.get("steps", [])]
    verify: Optional[str] = recipe.get("verify")
    rollback: List[str] = [str(s) for s in recipe.get("rollback", [])]

    def run_all(cmds: List[str], stage: str) -> bool:
        for cmd in cmds:
            code, out, secs = _run(cmd, root)
            print(f"[{stage}] $ {cmd}  -> exit {code}  ({secs:.1f}s)")
            if out.strip():
                print(out[-1500:])
            if code != 0:
                return False
        return True

    print(f"Deploy recipe {name!r}: {len(steps)} step(s)")
    ok = run_all(steps, "step")
    if ok and verify:
        ok = run_all([str(verify)], "verify")
        print("VERIFY " + ("passed" if ok else "FAILED"))
    if ok:
        print(f"RESULT: {name} deployed and verified.")
        return 0
    if rollback:
        print("Something failed: rolling back.")
        rolled = run_all(rollback, "rollback")
        print("RESULT: " + (f"{name} FAILED and was rolled back." if rolled else f"{name} FAILED and the rollback ALSO failed: needs a human."))
        return 3 if rolled else 4
    print(f"RESULT: {name} FAILED (no rollback defined).")
    return 3


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["checks"]:
        repeat = int(args[args.index("--repeat") + 1]) if "--repeat" in args else 1
        sys.exit(run_checks(repeat))
    if args[:1] == ["recipe"] and len(args) >= 2:
        sys.exit(run_recipe(args[1]))
    print(__doc__)
    sys.exit(2)
