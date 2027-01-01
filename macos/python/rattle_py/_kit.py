# SPDX-License-Identifier: Apache-2.0
"""Find the Mac kit that owns the public command, including Homebrew wrappers."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess


def _query(command, *args):
    run = subprocess.run([command, *args], stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=60)
    if run.returncode:
        raise ValueError(f"{command} {' '.join(args)} failed: {run.stderr.strip() or run.stdout.strip()}")
    report = json.loads(run.stdout)
    if not isinstance(report, dict):
        raise ValueError(f"unexpected response from {command}")
    return report


def discover():
    command = shutil.which("rattle-mac")
    if not command:
        raise ValueError("rattle-mac missing from PATH. Install with brew install parasxos/tap/rattle-arm64")
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("the Mac kit needs native arm64 Python on Apple Silicon")
    public = Path(command).resolve()
    root = public.parent.parent
    prefix = root if (root / "BUILDINFO.json").is_file() else root / "libexec"
    if not (prefix / "libexec/macos/bootstrap/build.py").is_file():
        raise ValueError(f"{public} has no Rattle ARM64 build driver. Check PATH or pass prefix and driver")
    info = json.loads((prefix / "BUILDINFO.json").read_text())
    source = (prefix / "SOURCE").read_text().strip()
    if (not isinstance(info, dict) or not isinstance(info.get("commands"), list) or
            info.get("source") != source or not source or
            info.get("arch") != "arm64" or "rattle-mac" not in info.get("commands", [])):
        raise ValueError(f"inconsistent Mac kit in {prefix}")
    if "version" in info or (prefix / "share/rattle/identity.py").exists():
        report = _query(public, "--version", "--json")
        if (not info.get("version") or report.get("mixed") is not False or report.get("prefix") != str(prefix) or
                report.get("arch") != "arm64" or report.get("commit") != source or
                report.get("version") != info.get("version")):
            raise ValueError(f"inconsistent identity reported by {public}")
        version = report["version"]
    else:
        # The 0.4.2 kit predates --version. Only a Homebrew keg has a version here.
        version = root.name if (root / "INSTALL_RECEIPT.json").is_file() else None
    return prefix, public, source, version


def resolve(prefix, driver):
    """Honour explicit compiler selections. Never pair an override with a guessed prefix."""
    prefix = prefix or os.getenv("RATTLE_PY_NATIVE")
    driver = driver or os.getenv("RATTLE_PY_DRIVER")
    if not prefix:
        if driver:
            raise ValueError("an explicit driver needs prefix or RATTLE_PY_NATIVE")
        prefix = discover()[0]
    if not driver:
        driver = Path(prefix) / "libexec/macos/bootstrap/build.py"
        if not driver.is_file():
            driver = Path(__file__).resolve().parents[2] / "bootstrap/build.py"
    if not Path(driver).is_file():
        raise ValueError("supply driver or set RATTLE_PY_DRIVER to a macos/bootstrap/build.py")
    return Path(prefix).resolve(), Path(driver).resolve()


def doctor():
    """Probe the automatic route only. Explicit overrides are never inferred."""
    if os.getenv("RATTLE_PY_NATIVE") or os.getenv("RATTLE_PY_DRIVER"):
        raise ValueError("unset RATTLE_PY_NATIVE and RATTLE_PY_DRIVER to check automatic discovery")
    prefix, command, source, version = discover()
    report = _query(command, "--doctor")
    if (report.get("arch") != "arm64" or report.get("runtime_probe") != "passed" or
            Path(report.get("compiler") or "").resolve() != (prefix / "bin/rattle-bootstrap").resolve()):
        raise ValueError(f"the Mac kit at {prefix} failed its bootstrap runtime check")
    return dict(prefix=str(prefix), command=str(command), version=version, commit=source,
                compiler=report["compiler"], sdk=report.get("sdk"), arch="arm64", runtime_probe="passed")
