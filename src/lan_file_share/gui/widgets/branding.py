from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QLabel, QWidget

from .. import theme


class Logo(QWidget):
    """Gradient app badge with a WiFi glyph."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(54, 54)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gradient = QLinearGradient(0, 0, 54, 54)
        gradient.setColorAt(0, QColor(theme.ACCENT_A))
        gradient.setColorAt(1, QColor(theme.ACCENT_B))
        p.setPen(Qt.NoPen)
        p.setBrush(gradient)
        p.drawRoundedRect(QRectF(0, 0, 54, 54), 16, 16)

        p.setPen(QPen(QColor("white"), 3.4, Qt.SolidLine, Qt.RoundCap))
        cx, cy = 27, 38
        for radius in (8, 15, 22):
            p.drawArc(QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius), 45 * 16, 90 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(cx, cy), 2.8, 2.8)


class GradientText(QLabel):
    def __init__(self, text: str, point_size: int = 26):
        super().__init__(text)
        font = QFont()
        font.setPointSize(point_size)
        font.setWeight(QFont.ExtraBold)
        self.setFont(font)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing)
        width = self.fontMetrics().horizontalAdvance(self.text())
        gradient = QLinearGradient(0, 0, width, 0)
        gradient.setColorAt(0, QColor("#ffffff"))
        gradient.setColorAt(1, QColor("#b8c4ff"))
        p.setPen(QPen(QBrush(gradient), 0))
        p.setFont(self.font())
        p.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, self.text())
