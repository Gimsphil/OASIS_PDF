# ui/glass_button.py — 공유 GlassButton 위젯
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import (
    QColor, QPainter, QPen, QLinearGradient, QPainterPath, QPixmap,
)
from PySide6.QtWidgets import QPushButton


class GlassButton(QPushButton):
    _skin_paths: dict[str, str] | None = None

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self._hover = False
        self._frost_pixmap: QPixmap | None = None
        self._frost_src = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(38)
        self.setStyleSheet('QPushButton { border: none; background: transparent; }')
        self._ensure_skin_assets()

    @classmethod
    def _ensure_skin_assets(cls):
        if cls._skin_paths is not None:
            return
        root = Path(__file__).resolve().parent.parent / 'assets' / 'ui' / 'glass_button'
        root.mkdir(parents=True, exist_ok=True)
        ver = 'v6'
        cls._skin_paths = {
            'normal':  str(root / f'glass_normal_{ver}.png'),
            'hover':   str(root / f'glass_hover_{ver}.png'),
            'pressed': str(root / f'glass_pressed_{ver}.png'),
        }

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def set_frost_cache(self, pixmap: QPixmap | None, src_rect=None):
        self._frost_pixmap = pixmap
        self._frost_src = src_rect
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        state = 'normal'
        if self.isDown() or (self.isCheckable() and self.isChecked()):
            state = 'pressed'
        elif self._hover:
            state = 'hover'

        text_raw = self.text()

        # 외곽 흰 shell
        outer = QRectF(self.rect()).adjusted(1.2, 1.2, -1.2, -1.2)
        r = 11.0
        op = QPainterPath()
        op.addRoundedRect(outer, r, r)

        p.save()
        p.translate(0, 2.0)
        shp = QPainterPath()
        shp.addRoundedRect(outer.adjusted(0.8, 0.8, 1.4, 1.8), r, r)
        p.fillPath(shp, QColor(34, 48, 78, 50 if state != 'pressed' else 34))
        p.restore()

        p.fillPath(op, QColor(255, 255, 255, 248))
        p.setPen(QPen(QColor(232, 236, 246, 230), 1.0))
        p.drawPath(op)

        # 내부 파란 그라디언트 캡슐
        inner = outer.adjusted(4.2, 4.2, -4.2, -4.2)
        ip = QPainterPath()
        ip.addRoundedRect(inner, r - 3.8, r - 3.8)

        b0, b1 = QColor(116, 188, 255), QColor(52, 122, 240)
        if state == 'pressed':
            b0, b1 = b0.darker(120), b1.darker(124)
        elif state == 'hover':
            b0, b1 = b0.lighter(108), b1.lighter(108)

        ig = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        ig.setColorAt(0.0, b0)
        ig.setColorAt(1.0, b1)
        p.fillPath(ip, ig)

        # 상단 글로스
        gloss = QRectF(inner.left() + 1.4, inner.top() + 1.2,
                       inner.width() - 2.8, inner.height() * 0.46)
        gg = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
        gg.setColorAt(0.0, QColor(255, 255, 255, 178))
        gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        gp = QPainterPath()
        gp.addRoundedRect(gloss, r - 5.2, r - 5.2)
        p.fillPath(gp, gg)

        p.setPen(QPen(QColor(205, 228, 255, 170), 0.9))
        p.drawPath(ip)

        p.setPen(QColor(255, 255, 255))
        p.drawText(inner, Qt.AlignmentFlag.AlignCenter, text_raw)
