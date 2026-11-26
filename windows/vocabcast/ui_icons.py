from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF


def source_icon(kind):
    image = QPixmap(72, 72)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(2, 2)
        pen = QPen(QColor("#C89BF5"))
        pen.setWidthF(2.1)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        if kind == "video":
            painter.drawRoundedRect(QRectF(4, 7, 28, 22), 4, 4)
            painter.drawPolygon(QPolygonF([QPointF(15, 13), QPointF(23, 18), QPointF(15, 23)]))
        elif kind == "audio":
            for i, height in enumerate((6, 15, 27, 21, 12, 6)):
                painter.drawLine(QPointF(5 + 5 * i, 18 - height / 2), QPointF(5 + 5 * i, 18 + height / 2))
        else:
            painter.translate(18, 18)
            painter.rotate(-42)
            painter.drawRoundedRect(QRectF(-15, -5, 14, 10), 5, 5)
            painter.drawRoundedRect(QRectF(1, -5, 14, 10), 5, 5)
            painter.drawLine(QPointF(-6, 0), QPointF(6, 0))
    image.setDevicePixelRatio(2)
    return QIcon(image)
