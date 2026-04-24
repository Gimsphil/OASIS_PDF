# ui/dialogs/split_pdf_dialog.py — PDF 분할
from __future__ import annotations
import os
import fitz
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QLineEdit, QSpinBox, QDialogButtonBox, QFileDialog, QMessageBox,
)


class SplitPdfDialog(QDialog):
    def __init__(self, page_count: int, parent=None):
        super().__init__(parent)
        self._page_count = page_count
        self.setWindowTitle('PDF 분할')
        self.setMinimumWidth(380)

        ly = QVBoxLayout(self)

        mode_ly = QHBoxLayout()
        mode_ly.addWidget(QLabel('분할 방식:'))
        self._mode_cb = QComboBox()
        self._mode_cb.addItems(['페이지마다 1개', '범위 지정'])
        self._mode_cb.currentIndexChanged.connect(self._on_mode)
        mode_ly.addWidget(self._mode_cb)
        ly.addLayout(mode_ly)

        # 범위 지정 입력 (예: 1-3, 4-6, 7)
        self._range_lbl = QLabel('범위 (예: 1-3,4-6,7):')
        self._range_ed  = QLineEdit()
        self._range_lbl.setVisible(False)
        self._range_ed.setVisible(False)
        ly.addWidget(self._range_lbl)
        ly.addWidget(self._range_ed)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        ly.addWidget(btns)

    def _on_mode(self, idx: int):
        show = idx == 1
        self._range_lbl.setVisible(show)
        self._range_ed.setVisible(show)

    def split(self, src_doc: fitz.Document):
        folder = QFileDialog.getExistingDirectory(self, '저장 폴더')
        if not folder:
            return

        if self._mode_cb.currentIndex() == 0:
            # 한 페이지씩
            for i in range(self._page_count):
                new_doc = fitz.open()
                new_doc.insert_pdf(src_doc, from_page=i, to_page=i)
                new_doc.save(os.path.join(folder, f'page_{i+1:04d}.pdf'))
                new_doc.close()
        else:
            # 범위 지정
            raw = self._range_ed.text().strip()
            groups = self._parse_ranges(raw)
            for gi, pages in enumerate(groups, 1):
                new_doc = fitz.open()
                for p in pages:
                    new_doc.insert_pdf(src_doc, from_page=p, to_page=p)
                new_doc.save(os.path.join(folder, f'split_{gi:03d}.pdf'))
                new_doc.close()

        QMessageBox.information(self, '완료', f'분할 완료: {folder}')

    @staticmethod
    def _parse_ranges(raw: str) -> list[list[int]]:
        result = []
        for part in raw.split(','):
            part = part.strip()
            if '-' in part:
                a, b = part.split('-', 1)
                result.append(list(range(int(a) - 1, int(b))))
            elif part.isdigit():
                result.append([int(part) - 1])
        return result
