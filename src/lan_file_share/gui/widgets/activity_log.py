from datetime import datetime

from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from .. import theme

_STYLES = {
    "info": ("●", theme.ACCENT_B),
    "received": ("⬇", theme.GREEN),
    "request": ("→", theme.MUTED),
    "error": ("✕", theme.RED),
}
_MAX_ENTRIES = 500


class ActivityLog(QListWidget):
    def __init__(self):
        super().__init__()
        self.setSelectionMode(QListWidget.NoSelection)

    def add(self, kind: str, text: str) -> None:
        icon, color = _STYLES[kind]
        item = QListWidgetItem(f"{icon}   {datetime.now():%H:%M:%S}   {text}")
        item.setForeground(QColor(color))
        item.setFont(QFont("monospace", 9))
        self.addItem(item)
        if self.count() > _MAX_ENTRIES:
            self.takeItem(0)
        self.scrollToBottom()
