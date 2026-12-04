"""Entry point: python main.py"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PyQt6.QtCore import QLockFile
from PyQt6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from proofline.app import LanguageToolApp
from proofline.app_icon import make_icon
from proofline.app_identity import DISPLAY_NAME, register_app_id, set_process_app_id
from proofline.config import APP_DATA_DIR, IS_PORTABLE, import_settings_into_portable
from proofline.legacy import migrate_app_data, remove_legacy_registry
from proofline.logging_setup import current_log_path, setup_logging
from proofline.other_copy import (
    already_running_text,
    is_other_install,
    lock_holder,
    replace_question,
    stop_process,
)
from proofline.restart import RESTART_LOCK_TIMEOUT_MS, is_restart
from proofline.tray import ACTIVE_COLOR

APP_NAME = DISPLAY_NAME
LOCK_FILE = APP_DATA_DIR / "app.lock"
LOCK_TIMEOUT_MS = 100


def main() -> int:
    """Run the app. A failure during startup is shown in a message box: the packaged app has no
    console, so a logged error alone would leave the user with no icon and no explanation."""
    try:
        return _run()
    except Exception as exc:
        logging.getLogger("main").critical("Startup failed", exc_info=True)
        _show_startup_error(exc)
        return 1


def _show_startup_error(exc: Exception) -> None:
    log_path = current_log_path()
    where = f"Details are in {log_path}" if log_path else "No log file could be written."
    if QApplication.instance() is None:
        QApplication(sys.argv)
    QMessageBox.critical(None, APP_NAME, "\n\n".join((f"{APP_NAME} could not start.", str(exc), where)))


def _run() -> int:
    # Before logging opens a file in the new folder. A portable copy keeps its own data.
    migrated = import_settings_into_portable(APP_DATA_DIR) if IS_PORTABLE else migrate_app_data()
    setup_logging()
    log = logging.getLogger("main")
    sys.excepthook = lambda *exc_info: log.critical("Unhandled exception", exc_info=exc_info)
    if migrated:
        log.info(migrated)
    remove_legacy_registry()

    set_process_app_id()  # before any window exists, so Windows never attributes us to Python
    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationDisplayName(APP_NAME)
    app_icon = make_icon(ACTIVE_COLOR)
    qt_app.setWindowIcon(app_icon)
    try:
        register_app_id(app_icon)
    except OSError:
        log.warning("Could not register app identity; notifications may show 'Python'", exc_info=True)

    # Held for the life of the process; Qt clears locks left by crashed processes.
    instance_lock = QLockFile(str(LOCK_FILE))
    # After "Restart Proofline" the old copy is still quitting: wait for it to release the lock.
    wait_ms = RESTART_LOCK_TIMEOUT_MS if is_restart(sys.argv) else LOCK_TIMEOUT_MS
    if not instance_lock.tryLock(wait_ms) and not _replace_other_copy(instance_lock, log):
        return 0

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "No system tray is available.")
        return 1

    app = LanguageToolApp(qt_app)
    app.start()
    return qt_app.exec()


def _replace_other_copy(instance_lock: QLockFile, log: logging.Logger) -> bool:
    """Another copy holds the lock. If it is a Proofline.exe in another folder (an old install
    started by a stale Start with Windows entry), offer to close it. True once this copy holds
    the lock; False means exit."""
    own_exe = Path(sys.executable)
    holder = lock_holder(instance_lock)
    log.info("Another instance is already running (pid %s, %s)",
             holder.pid if holder else "unknown", holder.exe if holder else "program unknown")
    if holder is None or not is_other_install(holder, own_exe):
        QMessageBox.information(None, APP_NAME, already_running_text(APP_NAME, holder))
        return False
    answer = QMessageBox.question(None, APP_NAME, replace_question(APP_NAME, holder, own_exe))
    if answer != QMessageBox.StandardButton.Yes:
        log.info("Kept the other copy running; exiting")
        return False
    if stop_process(holder.pid) and instance_lock.tryLock(RESTART_LOCK_TIMEOUT_MS):
        log.info("Closed the copy in %s and started this one", holder.exe.parent if holder.exe else "?")
        return True
    log.warning("Could not close the other copy (pid %d)", holder.pid)
    QMessageBox.warning(None, APP_NAME, f"{APP_NAME} could not close the other copy. "
                        "Quit it from its tray icon, then start this copy again.")
    return False


if __name__ == "__main__":
    sys.exit(main())
