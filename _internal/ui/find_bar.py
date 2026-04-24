from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QColor
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLineEdit, QPushButton, QLabel,
)


class FindBar(QWidget):
    """Ctrl+F 검색 바 — 메인 윈도우 하단에 붙임."""

    search_changed = Signal(str)   # 쿼리 변경 시
    next_hit       = Signal()      # ▶ / Enter
    prev_hit       = Signal()      # ◀
    closed         = Signal()      # ✕ / Esc

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(38)
        self.setStyleSheet(
            'FindBar { background: #f0f4ff; border-top: 1px solid #b0bcd0; }'
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(6)

        lbl = QLabel('🔍 찾기')
        lbl.setStyleSheet('font-weight: bold; color: #334;')
        lay.addWidget(lbl)

        self._input = QLineEdit()
        self._input.setPlaceholderText('검색어 입력…')
        self._input.setFixedWidth(220)
        self._input.setClearButtonEnabled(True)
        self._input.textChanged.connect(self.search_changed)
        self._input.returnPressed.connect(self.next_hit)
        lay.addWidget(self._input)

        btn_prev = QPushButton('◀')
        btn_prev.setFixedSize(28, 26)
        btn_prev.setToolTip('이전 (Shift+Enter)')
        btn_prev.clicked.connect(self.prev_hit)
        lay.addWidget(btn_prev)

        btn_next = QPushButton('▶')
        btn_next.setFixedSize(28, 26)
        btn_next.setToolTip('다음 (Enter)')
        btn_next.clicked.connect(self.next_hit)
        lay.addWidget(btn_next)

        self._status = QLabel('')
        self._status.setFixedWidth(120)
        self._status.setStyleSheet('color: #556; font-size: 12px;')
        lay.addWidget(self._status)

        self._ocr_hint = QLabel('')
        self._ocr_hint.setStyleSheet('color: #a06020; font-size: 11px;')
        lay.addWidget(self._ocr_hint)

        lay.addStretch()

        btn_close = QPushButton('✕')
        btn_close.setFixedSize(26, 26)
        btn_close.setToolTip('닫기 (Esc)')
        btn_close.clicked.connect(self.closed)
        lay.addWidget(btn_close)

    # ── 공개 API ──────────────────────────────────────────────────────

    def focus_input(self):
        self._input.setFocus()
        self._input.selectAll()

    def query(self) -> str:
        return self._input.text()

    def set_status(self, text: str, error: bool = False):
        self._status.setText(text)
        self._status.setStyleSheet(
            f'color: {"#c00" if error else "#556"}; font-size: 12px;'
        )

    def set_ocr_hint(self, text: str):
        self._ocr_hint.setText(text)

    def highlight_input(self, error: bool):
        self._input.setStyleSheet(
            'background: #ffe0e0;' if error else ''
        )

    # ── 키 입력 ───────────────────────────────────────────────────────

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.prev_hit.emit()
            else:
                self.next_hit.emit()
        else:
            super().keyPressEvent(event)
