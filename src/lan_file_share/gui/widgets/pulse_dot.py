from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from .. import theme


class PulseDot(QWidget):
    """Green dot with an expanding ring, shown while the server is live."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(22, 22)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def set_active(self, active: bool) -> None:
        self.setVisible(active)
        if active:
            self._timer.start(30)
        else:
            self._timer.stop()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.025) % 1.0
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        center = QPointF(11, 11)
        ring = QColor(theme.GREEN)
        ring.setAlphaF(0.55 * (1 - self._phase))
        p.setPen(Qt.NoPen)
        p.setBrush(ring)
        radius = 4 + 7 * self._phase
        p.drawEllipse(center, radius, radius)
        p.setBrush(QColor(theme.GREEN))
        p.drawEllipse(center, 4.5, 4.5)
