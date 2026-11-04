from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QCheckBox

from .. import theme


class Toggle(QCheckBox):
    """iOS-style switch with a sliding knob."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self._offset = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_offset(self):
        return self._offset

    def _set_offset(self, value):
        self._offset = value
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def setChecked(self, checked: bool) -> None:
        super().setChecked(checked)
        self._anim.stop()
        self._offset = 1.0 if checked else 0.0  # no animation for programmatic changes
        self.update()

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def sizeHint(self):
        text_width = 10 + self.fontMetrics().horizontalAdvance(self.text()) if self.text() else 0
        return QSize(48 + text_width, 28)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        base = 1.0 if self.isEnabled() else 0.5

        track = QRectF(0, 2, 46, 24)
        p.setOpacity(base)
        p.setBrush(QColor("#2d3358"))
        p.drawRoundedRect(track, 12, 12)

        gradient = QLinearGradient(track.topLeft(), track.topRight())
        gradient.setColorAt(0, QColor(theme.ACCENT_A))
        gradient.setColorAt(1, QColor(theme.ACCENT_B))
        p.setOpacity(base * self._offset)
        p.setBrush(gradient)
        p.drawRoundedRect(track, 12, 12)

        p.setOpacity(base)
        x = 2 + 22 * self._offset
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawEllipse(QRectF(x, 5.5, 20, 20))
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, 4, 20, 20))

        if self.text():
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(58, 0, self.width() - 58, 28), Qt.AlignVCenter | Qt.AlignLeft, self.text())
