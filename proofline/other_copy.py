"""Find the copy of Proofline that holds app.lock, and offer to close it when it runs from
another folder.

A copy started by an old Start with Windows entry (an older install, or a portable copy) holds
the lock, so a newly installed exe would exit and the old one would keep running. When the
lock holder is a Proofline.exe in a different folder, the new copy names that folder and offers
to close it; once this copy runs, integration._sync_autostart points the Run value at it.
"""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

EXE_NAME = "Proofline.exe"
PROCESS_TERMINATE = 0x0001
SYNCHRONIZE = 0x0010_0000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WAIT_OBJECT_0 = 0
STOP_WAIT_MS = 5_000
PATH_CHARS = 32_768


class LockInfoSource(Protocol):
    def getLockInfo(self) -> tuple[bool, int, str, str]: ...


@dataclass(frozen=True)
class LockHolder:
    pid: int
    exe: Path | None  # None when Windows would not say which program the process runs


def lock_holder(
    lock: LockInfoSource, image_path: Callable[[int], Path | None] | None = None,
) -> LockHolder | None:
    """The process that holds the lock, or None if the lock file names none."""
    found, pid, _host, _app = lock.getLockInfo()
    if not found or pid <= 0:
        return None
    return LockHolder(pid, (image_path or process_image_path)(pid))


def is_other_install(holder: LockHolder, own_exe: Path) -> bool:
    """True when the holder is a Proofline.exe that is not this program file."""
    if holder.exe is None or holder.exe.name.casefold() != EXE_NAME.casefold():
        return False
    return _normalized(holder.exe) != _normalized(own_exe)


def _normalized(path: Path) -> str:
    try:
        path = path.resolve()
    except OSError:
        pass
    return str(path).casefold()


def process_image_path(pid: int) -> Path | None:
    """The full path of the program process pid runs, or None if it cannot be read."""
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(PATH_CHARS)
        size = wintypes.DWORD(PATH_CHARS)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        return Path(buffer.value)
    finally:
        kernel32.CloseHandle(handle)


def stop_process(pid: int, wait_ms: int = STOP_WAIT_MS) -> bool:
    """End process pid and wait for it to exit. True once it has exited."""
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
    if not handle:
        log.warning("Could not open process %d to close it (error %d)", pid, ctypes.get_last_error())
        return False
    try:
        if not kernel32.TerminateProcess(handle, 1):
            log.warning("Could not close process %d (error %d)", pid, ctypes.get_last_error())
            return False
        return kernel32.WaitForSingleObject(handle, wait_ms) == WAIT_OBJECT_0
    finally:
        kernel32.CloseHandle(handle)


def _kernel32() -> ctypes.WinDLL:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def replace_question(app_name: str, holder: LockHolder, own_exe: Path) -> str:
    """The text asking whether to close the copy that runs from another folder."""
    return (
        f"Another copy of {app_name} is already running, from a different folder:\n"
        f"{holder.exe.parent if holder.exe else '(unknown)'}\n\n"
        f"This copy is in:\n{own_exe.parent}\n\n"
        f"Close the other copy and use this one? Start with Windows will then start this copy."
    )


def already_running_text(app_name: str, holder: LockHolder | None) -> str:
    """The text shown when the running copy is this same program (or cannot be identified)."""
    text = f"{app_name} is already running. Look for the P icon in the tray."
    if holder is not None and holder.exe is not None:
        text += f"\n\nIt runs from:\n{holder.exe.parent}"
    return text
