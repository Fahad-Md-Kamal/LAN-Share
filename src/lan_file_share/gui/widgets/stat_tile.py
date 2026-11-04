from PySide6.QtWidgets import QFrame, QVBoxLayout

from .helpers import make_label


class StatTile(QFrame):
    def __init__(self, caption: str):
        super().__init__()
        self.setObjectName("tile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(0)
        self._value = make_label("0", "tilevalue")
        layout.addWidget(self._value)
        layout.addWidget(make_label(caption.upper(), "tilecaption"))

    def set_value(self, value: int) -> None:
        self._value.setText(str(value))
