"""Tests for finding the copy that holds app.lock and offering to close it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from proofline.other_copy import (
    LockHolder,
    already_running_text,
    is_other_install,
    lock_holder,
    process_image_path,
    replace_question,
    stop_process,
)

OLD_EXE = Path(r"C:\Old\Proofline\Proofline.exe")
NEW_EXE = Path(r"C:\Users\someone\AppData\Local\Programs\Proofline\Proofline.exe")
NO_SUCH_PID = 0x7FFF_FFF0
CHILD_TIMEOUT_S = 10


class FakeLock:
    def __init__(self, info: tuple[bool, int, str, str]) -> None:
        self._info = info

    def getLockInfo(self) -> tuple[bool, int, str, str]:
        return self._info


def test_lock_holder_reads_the_pid_and_its_program():
    holder = lock_holder(FakeLock((True, 1234, "host", "Proofline")), image_path=lambda pid: OLD_EXE)
    assert holder == LockHolder(1234, OLD_EXE)


def test_lock_holder_is_none_when_the_lock_file_names_no_process():
    assert lock_holder(FakeLock((False, 0, "", "")), image_path=lambda pid: OLD_EXE) is None


def test_other_install_is_a_proofline_exe_in_another_folder():
    assert is_other_install(LockHolder(1, OLD_EXE), NEW_EXE)
    assert not is_other_install(LockHolder(1, NEW_EXE), NEW_EXE)
    assert not is_other_install(LockHolder(1, Path(str(NEW_EXE).upper())), NEW_EXE)  # same file, other case


def test_other_program_or_unknown_program_is_never_offered_for_closing():
    assert not is_other_install(LockHolder(1, Path(r"C:\Python313\pythonw.exe")), NEW_EXE)
    assert not is_other_install(LockHolder(1, None), NEW_EXE)


def test_texts_name_both_folders():
    question = replace_question("Proofline", LockHolder(1, OLD_EXE), NEW_EXE)
    assert str(OLD_EXE.parent) in question and str(NEW_EXE.parent) in question
    assert str(OLD_EXE.parent) in already_running_text("Proofline", LockHolder(1, OLD_EXE))
    assert "already running" in already_running_text("Proofline", None)


def test_process_image_path_of_this_process():
    # A venv's python.exe is a launcher: this process runs the base interpreter.
    expected = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
    assert process_image_path(os.getpid()) == expected


def test_process_image_path_of_a_missing_process_is_none():
    assert process_image_path(NO_SUCH_PID) is None


def test_stop_process_ends_a_real_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert stop_process(child.pid)
        assert child.wait(CHILD_TIMEOUT_S) is not None
    finally:
        if child.poll() is None:
            child.kill()


def test_stop_process_of_a_missing_process_is_false():
    assert not stop_process(NO_SUCH_PID)
