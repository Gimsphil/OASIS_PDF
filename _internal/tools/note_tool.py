# tools/note_tool.py — 스티키 메모
from __future__ import annotations
import fitz
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QMouseEvent, QPen, QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QGraphicsRectItem, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QTextEdit, QDialogButtonBox, QFontComboBox, QSpinBox,
    QGraphicsItemGroup, QGraphicsTextItem,
)
from tools.base_tool import BaseTool
from utils.annot_mapper import resolve_page_and_fitz_pt
from utils.pending_layer import PendingAnnotation

_DEFAULT_FAMILY = 'Malgun Gothic'
_DEFAULT_SIZE   = 12


class _NoteInsertDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('메모 입력')
        self.setMinimumWidth(400)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # ── 글꼴 선택 ──────────────────────────────────────────
        font_row = QHBoxLayout()
        font_row.addWidget(QLabel('글꼴'))
        self._font_cb = QFontComboBox()
        self._font_cb.setCurrentFont(QFont(_DEFAULT_FAMILY))
        self._font_cb.setMinimumWidth(150)
        self._font_cb.currentFontChanged.connect(self._on_font_changed)
        font_row.addWidget(self._font_cb, 1)
        font_row.addWidget(QLabel('크기'))
        self._size_sb = QSpinBox()
        self._size_sb.setRange(4, 200)
        self._size_sb.setValue(_DEFAULT_SIZE)
        self._size_sb.valueChanged.connect(self._on_font_changed)
        font_row.addWidget(self._size_sb)
        font_row.addWidget(QLabel('pt'))
        lay.addLayout(font_row)

        # 선택된 글꼴 미리보기
        self._preview_lbl = QLabel()
        self._preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_lbl.setStyleSheet(
            'padding: 5px 10px; background: #fff8e1; border: 2px solid #ffa000;'
            'border-radius: 6px; color: #e65100;')
        self._preview_lbl.setFixedHeight(36)
        lay.addWidget(self._preview_lbl)

        # ── 텍스트 입력 ─────────────────────────────────────────
        lay.addWidget(QLabel('메모 내용'))
        self._edit = QTextEdit()
        self._edit.setMinimumHeight(100)
        lay.addWidget(self._edit)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self._on_font_changed()

    def _on_font_changed(self):
        family = self._font_cb.currentFont().family()
        size   = self._size_sb.value()
        self._preview_lbl.setText(f'선택된 글꼴: {family}  |  {size}pt')
        f = QFont(family, 11)
        f.setBold(True)
        self._preview_lbl.setFont(f)
        ef = QFont(family, size)
        self._edit.setFont(ef)

    def text(self) -> str:
        return self._edit.toPlainText()

    def font_family(self) -> str:
        return self._font_cb.currentFont().family()

    def font_size(self) -> int:
        return self._size_sb.value()


class NoteTool(BaseTool):
    name     = 'note'
    label    = '📌 메모'
    cursor   = Qt.CursorShape.PointingHandCursor
    shortcut = 'N'

    def activate(self, view):
        super().activate(view)
        view.setDragMode(view.DragMode.NoDrag)

    def on_press(self, pos, event, view):  pass
    def on_move(self,  pos, event, view):  pass

    def on_release(self, pos: QPointF, event: QMouseEvent, view):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not view.doc().is_open:
            return

        dlg = _NoteInsertDialog(view)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        text = dlg.text().strip()
        if not text:
            return

        family   = dlg.font_family()
        fontsize = dlg.font_size()

        page_idx, fitz_pt = resolve_page_and_fitz_pt(view, pos)
        default_pw = 200.0
        default_ph = 78.0
        rect = fitz.Rect(
            fitz_pt.x,
            fitz_pt.y,
            fitz_pt.x + default_pw / max(1e-6, view.zoom()),
            fitz_pt.y + default_ph / max(1e-6, view.zoom()),
        )

        pa = PendingAnnotation(
            uid        = view.pending_layer().next_uid(),
            page_index = page_idx,
            tool_name  = self.name,
            annot_type = 'text',
            fitz_rect  = rect,
            text       = text,
            fontname   = family,
            fontsize   = float(fontsize),
        )
        view.pending_layer().add(pa)
        view.doc().mark_dirty()

        # 캔버스 미리보기
        zoom   = view.zoom()
        offset = view.page_offset(page_idx)
        ox, oy = offset.x(), offset.y()
        x = rect.x0 * zoom + ox
        y = rect.y0 * zoom + oy
        pw, ph = 200.0, 78.0

        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, pw, ph)
        bg.setPen(QPen(QColor('#ffa000'), 1.5, Qt.PenStyle.DashLine))
        bg.setBrush(QBrush(QColor(255, 250, 200, 210)))
        group.addToGroup(bg)

        header = QGraphicsTextItem('📌 메모')
        hf = QFont('Malgun Gothic')
        hf.setPixelSize(16)
        hf.setBold(True)
        header.setFont(hf)
        header.setDefaultTextColor(QColor('#e65100'))
        header.setPos(x + 4, y + 2)
        group.addToGroup(header)

        body = QGraphicsTextItem(text)
        bf = QFont(family)
        bf.setPixelSize(max(10, int(fontsize * zoom * 0.8)))
        body.setFont(bf)
        body.setPos(x + 6, y + 22)
        body.setTextWidth(pw - 12)
        group.addToGroup(body)

        group.setZValue(20)
        view.scene().addItem(group)
        pa.q_item = group

        view.notify_pending_changed()
