"""
문서 뷰어 다이얼로그 — HWP/HWPX/PDF 파싱 결과(Markdown)를 표시하고
Markdown / DOCX 파일로 내보내는 UI.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence, QAction, QClipboard
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit,
    QToolBar, QPushButton, QLabel, QFileDialog, QMessageBox,
    QSizePolicy, QApplication,
)


_FILE_TYPE_LABEL = {
    'hwpx':    'HWPX (한글)',
    'hwp5':    'HWP5 (한글 구형)',
    'pdf':     'PDF',
    'docx':    'Word (DOCX)',
    'unknown': '알 수 없는 형식',
}


class DocViewerDialog(QDialog):
    """
    파싱된 Markdown 텍스트를 표시하고 내보내기 기능을 제공하는 다이얼로그.
    """

    def __init__(self, markdown: str, source_path: str = '',
                 file_type: str = 'unknown', ast_blocks=None,
                 open_pdf_callback=None, open_draft_callback=None, parent=None):
        super().__init__(parent)
        self._markdown            = markdown
        self._source_path         = source_path
        self._file_type           = file_type
        self._ast_blocks          = ast_blocks          # List[Block] or None
        self._open_pdf_callback   = open_pdf_callback   # callable(pdf_bytes, source_path) or None
        self._open_draft_callback = open_draft_callback # callable(html: str) or None
        self._last_dir            = str(Path(source_path).parent) if source_path else str(Path.home())

        self.setWindowTitle(self._make_title())
        self.resize(860, 680)
        self._build_ui()
        self._editor.setPlainText(markdown)
        self._update_status()

    # ─────────────────────────────────────────────
    # UI 구성
    # ─────────────────────────────────────────────

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        # 툴바
        layout.addWidget(self._build_toolbar())

        # 텍스트 에디터 (read-only)
        self._editor = QPlainTextEdit()
        self._editor.setReadOnly(True)
        self._editor.setFont(QFont('Malgun Gothic', 11))
        self._editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self._editor)

        # 상태바
        self._status_lbl = QLabel()
        self._status_lbl.setStyleSheet('color: gray; font-size: 11px;')
        layout.addWidget(self._status_lbl)

    def _build_toolbar(self) -> QToolBar:
        tb = QToolBar()
        tb.setMovable(False)

        # 편집 가능한 새 문서로 열기
        self._btn_open_draft = QPushButton('✏️ 편집 가능한 새 문서로 열기')
        self._btn_open_draft.setToolTip('이 문서를 편집 가능한 새 문서로 열어 수정할 수 있습니다')
        self._btn_open_draft.setStyleSheet(
            'QPushButton { font-weight: bold; padding: 4px 10px; }'
        )
        self._btn_open_draft.clicked.connect(self._open_as_draft)
        self._btn_open_draft.setEnabled(bool(self._ast_blocks))
        tb.addWidget(self._btn_open_draft)

        # PDF 새 문서로 열기 (메인 에디터에 바로 붙임)
        self._btn_open_pdf = QPushButton('📄 PDF 새 문서로 열기')
        self._btn_open_pdf.setToolTip('이 문서를 PDF로 변환해 에디터에 바로 붙입니다')
        self._btn_open_pdf.setStyleSheet(
            'QPushButton { font-weight: bold; padding: 4px 10px; }'
        )
        self._btn_open_pdf.clicked.connect(self._open_as_pdf)
        # AST가 없으면 비활성화
        self._btn_open_pdf.setEnabled(bool(self._ast_blocks))
        tb.addWidget(self._btn_open_pdf)

        tb.addSeparator()

        btn_md = QPushButton('Markdown으로 저장')
        btn_md.clicked.connect(self._save_markdown)
        tb.addWidget(btn_md)

        btn_docx = QPushButton('DOCX로 저장')
        btn_docx.clicked.connect(self._save_docx)
        tb.addWidget(btn_docx)

        tb.addSeparator()

        btn_copy = QPushButton('클립보드에 복사')
        btn_copy.clicked.connect(self._copy_to_clipboard)
        tb.addWidget(btn_copy)

        tb.addSeparator()

        btn_close = QPushButton('닫기')
        btn_close.clicked.connect(self.close)
        tb.addWidget(btn_close)

        return tb

    # ─────────────────────────────────────────────
    # 내보내기
    # ─────────────────────────────────────────────

    def _open_as_draft(self):
        """AST → HTML 변환 후 편집 가능한 새 문서 모드로 열기."""
        if not self._ast_blocks:
            QMessageBox.warning(self, '변환 불가',
                                '문서 구조 정보가 없어 편집 모드로 열 수 없습니다.')
            return

        try:
            from core.ast_to_pdf import _blocks_to_html
            html_body = _blocks_to_html(self._ast_blocks)
        except Exception as e:
            QMessageBox.critical(self, '변환 오류', f'HTML 변환 실패:\n{e}')
            return

        if self._open_draft_callback:
            try:
                self._open_draft_callback(html_body)
                self.close()
            except Exception as e:
                QMessageBox.critical(self, '열기 오류', f'편집 문서 열기 실패:\n{e}')
        else:
            QMessageBox.information(self, '알림', '편집 모드 연결이 설정되지 않았습니다.')

    def _open_as_pdf(self):
        """AST → PDF 변환 후 메인 에디터에 새 문서로 붙이기."""
        if not self._ast_blocks:
            QMessageBox.warning(self, '변환 불가',
                                '문서 구조 정보가 없어 PDF로 변환할 수 없습니다.')
            return

        self._status_lbl.setText('PDF 변환 중…')
        QApplication.processEvents()

        try:
            from core.ast_to_pdf import ast_to_pdf_bytes
            from core.doc_ast import filter_empty_blocks
            pdf_bytes = ast_to_pdf_bytes(filter_empty_blocks(self._ast_blocks))
        except Exception as e:
            self._status_lbl.setText('')
            QMessageBox.critical(self, 'PDF 변환 오류', f'변환 실패:\n{e}')
            return

        self._status_lbl.setText('완료')

        if self._open_pdf_callback:
            try:
                self._open_pdf_callback(pdf_bytes, self._source_path)
                self.close()
            except Exception as e:
                QMessageBox.critical(self, '열기 오류', f'에디터에서 열기 실패:\n{e}')
        else:
            # 콜백 없으면 파일로 저장 후 안내
            default = self._default_export_name('.pdf')
            path, _ = QFileDialog.getSaveFileName(
                self, 'PDF로 저장', default, 'PDF 파일 (*.pdf)')
            if path:
                Path(path).write_bytes(pdf_bytes)
                QMessageBox.information(self, '저장 완료',
                                        f'PDF 저장됨:\n{path}')

    def _save_markdown(self):
        default = self._default_export_name('.md')
        path, _ = QFileDialog.getSaveFileName(
            self, 'Markdown으로 저장', default,
            'Markdown 파일 (*.md);;텍스트 파일 (*.txt);;모든 파일 (*)',
        )
        if not path:
            return
        try:
            Path(path).write_text(self._markdown, encoding='utf-8')
            self._last_dir = str(Path(path).parent)
            QMessageBox.information(self, '저장 완료', f'저장되었습니다:\n{path}')
        except OSError as e:
            QMessageBox.critical(self, '저장 오류', f'저장 실패:\n{e}')

    def _save_docx(self):
        default = self._default_export_name('.docx')
        path, _ = QFileDialog.getSaveFileName(
            self, 'DOCX로 저장', default,
            'Word 문서 (*.docx);;모든 파일 (*)',
        )
        if not path:
            return
        try:
            if self._ast_blocks:
                # AST 기반 구조 보존 변환 (bold/italic/테이블 완전 보존)
                from core.doc_ast import docx_from_ast, filter_empty_blocks
                docx_from_ast(filter_empty_blocks(self._ast_blocks), path)
            else:
                # 폴백: Markdown → DOCX (기본 구조만)
                _markdown_to_docx(self._markdown, path)
            self._last_dir = str(Path(path).parent)
            QMessageBox.information(self, '저장 완료', f'저장되었습니다:\n{path}')
        except Exception as e:
            QMessageBox.critical(self, '저장 오류', f'DOCX 저장 실패:\n{e}')

    def _copy_to_clipboard(self):
        QApplication.clipboard().setText(self._markdown)
        # 짧은 피드백 (상태 라벨)
        prev = self._status_lbl.text()
        self._status_lbl.setText('클립보드에 복사되었습니다.')
        from PySide6.QtCore import QTimer
        QTimer.singleShot(2000, lambda: self._status_lbl.setText(prev))

    # ─────────────────────────────────────────────
    # 유틸
    # ─────────────────────────────────────────────

    def _make_title(self) -> str:
        name = Path(self._source_path).name if self._source_path else '문서'
        type_label = _FILE_TYPE_LABEL.get(self._file_type, self._file_type)
        return f'{name} — {type_label} 추출 결과'

    def _default_export_name(self, ext: str) -> str:
        if self._source_path:
            stem = Path(self._source_path).stem
            return str(Path(self._last_dir) / (stem + ext))
        return str(Path(self._last_dir) / ('추출결과' + ext))

    def _update_status(self):
        char_count = len(self._markdown)
        line_count = self._markdown.count('\n') + 1
        type_label = _FILE_TYPE_LABEL.get(self._file_type, self._file_type)
        name = Path(self._source_path).name if self._source_path else ''
        self._status_lbl.setText(
            f'{name}  |  {type_label}  |  {char_count:,}자  |  {line_count:,}줄'
        )


# ─────────────────────────────────────────────
# Markdown → DOCX 변환 헬퍼
# ─────────────────────────────────────────────

def _markdown_to_docx(markdown: str, path: str):
    """간단한 Markdown → DOCX 변환 (제목/테이블/본문 지원)."""
    from docx import Document
    from docx.shared import Pt
    from docx.oxml.ns import qn

    doc = Document()
    lines = markdown.split('\n')
    i = 0

    while i < len(lines):
        line = lines[i]

        # 제목
        if line.startswith('######'):
            doc.add_heading(line[6:].strip(), level=6)
        elif line.startswith('#####'):
            doc.add_heading(line[5:].strip(), level=5)
        elif line.startswith('####'):
            doc.add_heading(line[4:].strip(), level=4)
        elif line.startswith('###'):
            doc.add_heading(line[3:].strip(), level=3)
        elif line.startswith('##'):
            doc.add_heading(line[2:].strip(), level=2)
        elif line.startswith('#'):
            doc.add_heading(line[1:].strip(), level=1)

        # 테이블: '|'로 시작하는 줄 그룹 수집
        elif line.startswith('|'):
            table_lines = []
            while i < len(lines) and lines[i].startswith('|'):
                table_lines.append(lines[i])
                i += 1
            _insert_table(doc, table_lines)
            continue  # i 이미 증가됨

        # 구분선
        elif line.strip() in ('---', '***', '___'):
            doc.add_paragraph('─' * 40)

        # 빈 줄
        elif line.strip() == '':
            pass

        # 일반 텍스트
        else:
            p = doc.add_paragraph(line)
            for run in p.runs:
                run.font.size = Pt(11)

        i += 1

    doc.save(path)


def _insert_table(doc, table_lines: list[str]):
    """Markdown 테이블 줄들 → docx Table."""
    from docx.shared import Pt

    # 구분선 제거 (|---|---| 형태)
    rows_raw = [
        l for l in table_lines
        if not all(c in '| -:' for c in l)
    ]
    if not rows_raw:
        return

    # 셀 파싱
    def parse_row(line: str) -> list[str]:
        parts = line.strip().strip('|').split('|')
        return [p.strip() for p in parts]

    rows = [parse_row(r) for r in rows_raw]
    max_cols = max(len(r) for r in rows)
    if max_cols == 0:
        return

    table = doc.add_table(rows=len(rows), cols=max_cols)
    table.style = 'Table Grid'

    for r_idx, row in enumerate(rows):
        for c_idx in range(max_cols):
            cell_text = row[c_idx] if c_idx < len(row) else ''
            cell = table.cell(r_idx, c_idx)
            cell.text = cell_text.replace('\\|', '|')
            if r_idx == 0:
                for run in cell.paragraphs[0].runs:
                    run.bold = True
