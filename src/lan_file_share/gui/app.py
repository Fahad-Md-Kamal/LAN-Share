import sys

from PySide6.QtWidgets import QApplication, QDialog

from . import theme
from .views.main_window import MainWindow
from .views.password_dialog import PasswordDialog


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("LAN Share")
    app.setStyleSheet(theme.stylesheet())

    # The password is asked first, every launch, and only ever lives in memory.
    dialog = PasswordDialog(
        None,
        "LAN Share",
        "Set a password for this session. Phones must enter it after scanning the QR code.",
        "Continue",
    )
    if dialog.exec() != QDialog.Accepted:
        return 0
    window = MainWindow(dialog.password())
    window.show()
    return app.exec()
