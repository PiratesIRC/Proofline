"""The PyInstaller spec bundles modules that are imported too late for PyInstaller to find, and
the installer script keeps its steps against an old copy started from another folder."""

from __future__ import annotations

import re
from pathlib import Path

SPEC = Path(__file__).resolve().parent.parent / "packaging" / "Proofline.spec"
INSTALLER = SPEC.with_name("Proofline.iss")


def _code_section() -> str:
    text = INSTALLER.read_text(encoding="utf-8")
    return text[text.index("[Code]"):]


def test_installer_closes_every_running_copy_before_installing() -> None:
    match = re.search(r"function PrepareToInstall.*?end;", _code_section(), re.DOTALL)
    assert match and "taskkill.exe" in match.group(0) and "/IM {#AppExe} /F" in match.group(0)


def test_installer_points_an_existing_start_entry_at_the_new_install() -> None:
    match = re.search(r"procedure CurStepChanged.*?\nend;", _code_section(), re.DOTALL)
    assert match
    body = match.group(0)
    assert "ssPostInstall" in body and "RegQueryStringValue" in body and "RegWriteStringValue" in body


def test_spec_bundles_win32timezone() -> None:
    # win32cred.CredRead imports win32timezone at call time to build LastWritten; without it the
    # packaged app saves the API key but can never read it back (0.3.0).
    assert '"win32timezone"' in SPEC.read_text(encoding="utf-8")
