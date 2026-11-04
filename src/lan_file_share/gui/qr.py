import qrcode
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap


def qr_pixmap(url: str, size: int) -> QPixmap:
    """Render `url` as a QR code of rounded gradient modules, crisp on high-DPI screens."""
    qr = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)

    dpr = 2
    pixmap = QPixmap(size * dpr, size * dpr)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.transparent)

    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    gradient = QLinearGradient(QPointF(0, 0), QPointF(size, size))
    gradient.setColorAt(0, QColor("#2a1d7a"))
    gradient.setColorAt(1, QColor("#0b1b3a"))
    p.setBrush(gradient)
    cell = size / n
    radius = cell * 0.22
    for r, row in enumerate(matrix):
        for c, on in enumerate(row):
            if on:
                p.drawRoundedRect(QRectF(c * cell, r * cell, cell + 0.4, cell + 0.4), radius, radius)
    p.end()
    return pixmap
