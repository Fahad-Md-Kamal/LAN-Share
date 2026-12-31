import sys

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from ..core.config import running_as_root
from . import theme
from .views.main_window import MainWindow
from .views.password_dialog import PasswordDialog


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("LAN Share")
    app.setStyleSheet(theme.stylesheet())

    if running_as_root():
        QMessageBox.critical(None, "LAN Share", "Don't run LAN Share as root. Start it as your normal user.")
        return 1

    # The password is asked first, every launch, and only ever lives in memory.
    dialog = PasswordDialog(
        None,
        "LAN Share",
        "Set a password for this session. Everyone who joins the chat must enter it.\n\n"
        "Leave it empty to let anyone on this WiFi join without a password.",
        "Continue",
    )
    if dialog.exec() != QDialog.Accepted:
        return 0
    window = MainWindow(dialog.password())
    window.show()
    return app.exec()
