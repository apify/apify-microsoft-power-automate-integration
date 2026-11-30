#!/usr/bin/env python3
"""Assemble ConnectorPackage.zip from the two solutions exported from Power Automate, then validate it.

Builds the nested archive Partner Center expects:

  ConnectorPackage/ConnectorPackage.zip
  ├── intro.md            (copied from the repo root)
  └── package.zip
      └── PkgAssets/
          ├── ConnectorSolution.zip
          └── FlowSolution.zip

Before building, it checks that each export is a readable solution zip and that the two weren't
swapped. After building, it runs scripts/validate.py (structure, Unmanaged export, sync with the
repo sources) and, if PowerShell and ConnectorPackage/ConnectorPackageValidator.ps1 are present,
Microsoft's package validator. Exits 1 if anything fails.

Requires Python 3.9+, no third-party dependencies.

Usage:
  python3 scripts/build_package.py
      Use the exports already saved in ConnectorPackage/PkgAssets/.
  python3 scripts/build_package.py --connector-solution ~/Downloads/A.zip --flow-solution ~/Downloads/B.zip
      Copy the exports into ConnectorPackage/PkgAssets/ first, then build.
"""

from __future__ import annotations

import argparse
import io
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = REPO_ROOT / "ConnectorPackage"
PKG_ASSETS = PKG_DIR / "PkgAssets"
CONNECTOR_SOLUTION = PKG_ASSETS / "ConnectorSolution.zip"
FLOW_SOLUTION = PKG_ASSETS / "FlowSolution.zip"
INTRO = REPO_ROOT / "intro.md"
OUTPUT = PKG_DIR / "ConnectorPackage.zip"
PS_VALIDATOR = PKG_DIR / "ConnectorPackageValidator.ps1"


def check_solution_zip(path: Path, is_flow_solution: bool) -> list[str]:
    """Return the problems found in one exported solution zip (empty if it looks usable)."""
    name = path.name
    if not path.is_file():
        return [f"{name}: not found at {path}"]
    try:
        with zipfile.ZipFile(path) as z:
            corrupt = z.testzip()
            names = z.namelist()
    except (zipfile.BadZipFile, OSError) as e:
        return [f"{name}: not a readable zip ({e})"]
    if corrupt is not None:
        return [f"{name}: corrupt entry {corrupt}"]
    if "solution.xml" not in names:
        return [f"{name}: no solution.xml at the zip root, so it isn't a solution export"]

    has_workflows = any(n.startswith("Workflows/") for n in names)
    if is_flow_solution and not has_workflows:
        return [f"{name}: has no Workflows/ folder. Is this the connector solution? "
                "The two exports may be swapped."]
    if not is_flow_solution and has_workflows:
        return [f"{name}: contains Workflows/. Is this the flow solution? "
                "The two exports may be swapped."]
    return []


def build_package() -> None:
    """Write ConnectorPackage.zip with intro.md and package.zip at its root."""
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("PkgAssets/"), "")
        z.write(CONNECTOR_SOLUTION, "PkgAssets/ConnectorSolution.zip")
        z.write(FLOW_SOLUTION, "PkgAssets/FlowSolution.zip")

    tmp = OUTPUT.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(INTRO, "intro.md")
        z.writestr("package.zip", inner.getvalue())
    tmp.replace(OUTPUT)


def run_validators() -> bool:
    """Run validate.py and, when available, Microsoft's ConnectorPackageValidator.ps1."""
    print("\n--- scripts/validate.py")
    passed = subprocess.run([sys.executable, "scripts/validate.py"], cwd=REPO_ROOT).returncode == 0

    print("\n--- ConnectorPackageValidator.ps1")
    pwsh = shutil.which("pwsh")
    if not PS_VALIDATOR.is_file():
        print(f"Skipped: {PS_VALIDATOR.relative_to(REPO_ROOT)} not found (download link in CONTRIBUTING.md).")
    elif pwsh is None:
        print("Skipped: PowerShell (pwsh) is not installed.")
    else:
        # The validator needs an absolute path; the second argument is isPluginEnabled.
        result = subprocess.run(
            [pwsh, "-File", str(PS_VALIDATOR), str(OUTPUT), "n"],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        output = (result.stdout + result.stderr).strip()
        print(output)
        if result.returncode != 0 or "Validation successful" not in output:
            passed = False
    return passed


def main() -> int:
    # Keep this script's messages in order with the validators' output when piped.
    sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--connector-solution", type=Path,
                        help="Exported connector solution zip to copy into PkgAssets/")
    parser.add_argument("--flow-solution", type=Path,
                        help="Exported flow solution zip to copy into PkgAssets/")
    args = parser.parse_args()

    inputs = (
        (args.connector_solution, CONNECTOR_SOLUTION, False),
        (args.flow_solution, FLOW_SOLUTION, True),
    )

    # Check every source before copying anything, so a bad input doesn't overwrite a good export.
    problems = []
    for source, target, is_flow in inputs:
        problems += check_solution_zip(source.expanduser() if source else target, is_flow)
    if not INTRO.is_file():
        problems.append(f"intro.md not found at {INTRO}")
    if problems:
        print("Can't build the package:")
        for p in problems:
            print(f"  - {p}")
        return 1

    PKG_ASSETS.mkdir(parents=True, exist_ok=True)
    for source, target, _ in inputs:
        if source and source.expanduser().resolve() != target.resolve():
            shutil.copyfile(source.expanduser(), target)
            print(f"Copied {source} -> {target.relative_to(REPO_ROOT)}")

    build_package()
    print(f"Built {OUTPUT.relative_to(REPO_ROOT)} ({OUTPUT.stat().st_size:,} bytes)")

    if not run_validators():
        print("\nPackage built, but validation failed. Fix the issues above before submitting.")
        return 1
    print("\nPackage is ready to upload.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
