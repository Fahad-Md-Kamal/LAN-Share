from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from .. import theme


class QrCanvas(QWidget):
    """Paints either a dashed placeholder (text centred exactly) or the QR on a white card."""

    def __init__(self, size: int = 236):
        super().__init__()
        self.setFixedSize(size, size)
        self._pixmap: QPixmap | None = None
        self._fade = 1.0
        self._anim = QPropertyAnimation(self, b"fade", self)
        self._anim.setDuration(500)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_fade(self):
        return self._fade

    def _set_fade(self, value):
        self._fade = value
        self.update()

    fade = Property(float, _get_fade, _set_fade)

    def has_pixmap(self) -> bool:
        return self._pixmap is not None

    def set_pixmap(self, pixmap: QPixmap | None, animate: bool = False) -> None:
        self._anim.stop()
        self._pixmap = pixmap
        self._fade = 1.0
        if pixmap is not None and animate:
            self._anim.start()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        if self._pixmap is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("white"))
            p.drawRoundedRect(rect, 20, 20)
            p.setOpacity(self._fade)
            side = self._pixmap.deviceIndependentSize()
            origin = QPointF((self.width() - side.width()) / 2, (self.height() - side.height()) / 2)
            p.drawPixmap(origin, self._pixmap)
            return

        p.setPen(QPen(QColor("#323963"), 2, Qt.DashLine))
        p.setBrush(QColor("#0f1226"))
        p.drawRoundedRect(rect, 20, 20)
        font = QFont(self.font())
        font.setPixelSize(13)
        p.setFont(font)
        p.setPen(QColor(theme.MUTED))
        p.drawText(rect, Qt.AlignCenter, "Press Start messenger\nto get a QR code")
