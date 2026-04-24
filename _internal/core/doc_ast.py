"""
문서 AST (추상 구문 트리) — PDF/HWPX 파싱 결과를 DOCX로 변환하는 중간 표현.

흐름:
  PDF spans  ──→ List[Block] ──→ docx_from_ast() ──→ .docx
  HWPX XML   ──→ List[Block] ──→ docx_from_ast() ──→ .docx
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Union


# ─────────────────────────────────────────────
# 데이터 구조
# ─────────────────────────────────────────────

@dataclass
class TextRun:
    """단일 서식 구간의 텍스트 (bold/italic 등이 일정한 단위)."""
    text: str
    bold: bool      = False
    italic: bool    = False
    underline: bool = False
    font_size: float = 0.0   # 0 = 기본값 사용


@dataclass
class Paragraph:
    """하나의 단락. 여러 TextRun으로 구성."""
    runs: List[TextRun] = field(default_factory=list)
    heading_level: int  = 0     # 0 = 본문, 1~6 = 제목
    list_level: int     = -1    # -1 = 목록 아님, 0~ = 들여쓰기 레벨
    list_style: str     = 'none'  # 'bullet' | 'decimal' | 'none'

    @property
    def plain_text(self) -> str:
        return ''.join(r.text for r in self.runs)


@dataclass
class TableCell:
    """테이블의 한 셀."""
    paragraphs: List[Paragraph] = field(default_factory=list)
    col_span: int = 1
    row_span: int = 1


@dataclass
class TableRow:
    """테이블의 한 행."""
    cells: List[TableCell] = field(default_factory=list)


@dataclass
class Table:
    """테이블."""
    rows: List[TableRow] = field(default_factory=list)


# 최상위 블록 타입
Block = Union[Paragraph, Table]


# ─────────────────────────────────────────────
# AST → DOCX 변환
# ─────────────────────────────────────────────

def docx_from_ast(blocks: List[Block], path: str) -> None:
    """
    AST 블록 목록을 DOCX 파일로 저장.
    실패 시 예외 전파 (호출 측에서 처리).
    """
    from docx import Document
    from docx.shared import Pt
    from docx.oxml.ns import qn

    doc = Document()
    _set_default_font(doc, 'Malgun Gothic', 11)

    for block in blocks:
        if isinstance(block, Table):
            _insert_ast_table(doc, block)
        elif isinstance(block, Paragraph):
            _insert_ast_paragraph(doc, block)

    doc.save(path)


def _insert_ast_paragraph(doc, para: Paragraph) -> None:
    """Paragraph AST → docx 단락."""
    from docx.shared import Pt

    if not para.runs and para.heading_level == 0:
        # 완전히 빈 단락은 빈 줄로
        doc.add_paragraph('')
        return

    text = para.plain_text.strip()

    # 제목
    if para.heading_level > 0:
        doc.add_heading(text, level=min(para.heading_level, 9))
        return

    # 목록
    if para.list_level >= 0:
        style = 'List Bullet' if para.list_style == 'bullet' else 'List Number'
        try:
            p = doc.add_paragraph(style=style)
        except Exception:
            p = doc.add_paragraph()
        _apply_runs_to_para(p, para.runs)
        return

    # 일반 단락
    p = doc.add_paragraph()
    _apply_runs_to_para(p, para.runs)


def _insert_ast_table(doc, table: Table) -> None:
    """Table AST → docx 테이블."""
    from docx.shared import Pt

    if not table.rows:
        return

    n_rows = len(table.rows)
    n_cols = max((len(r.cells) for r in table.rows), default=0)
    if n_cols == 0:
        return

    tbl = doc.add_table(rows=n_rows, cols=n_cols)
    tbl.style = 'Table Grid'

    for r_idx, row in enumerate(table.rows):
        for c_idx, cell_ast in enumerate(row.cells):
            if c_idx >= n_cols:
                break
            doc_cell = tbl.cell(r_idx, c_idx)

            # 셀 내용 삽입
            first = True
            for para in cell_ast.paragraphs:
                if not para.runs and para.heading_level == 0:
                    continue
                if first:
                    doc_para = doc_cell.paragraphs[0]
                    first = False
                else:
                    doc_para = doc_cell.add_paragraph()
                _apply_runs_to_para(doc_para, para.runs)

            # 헤더 행: 첫 행 볼드
            if r_idx == 0:
                for doc_para in doc_cell.paragraphs:
                    for run in doc_para.runs:
                        run.bold = True

    doc.add_paragraph()  # 테이블 뒤 여백


def _apply_runs_to_para(para, runs: List[TextRun]) -> None:
    """TextRun 목록을 docx 단락의 run들로 추가."""
    from docx.shared import Pt

    for run_data in runs:
        if not run_data.text:
            continue
        run = para.add_run(run_data.text)
        # bold/italic: None = 상속, True/False = 명시적 설정
        run.bold   = True if run_data.bold   else None
        run.italic = True if run_data.italic else None
        if run_data.underline:
            run.underline = True
        if run_data.font_size > 0:
            run.font.size = Pt(max(7, min(run_data.font_size, 72)))


def _set_default_font(doc, font_name: str, size_pt: int) -> None:
    """문서 기본 폰트 설정."""
    try:
        from docx.shared import Pt
        style = doc.styles['Normal']
        style.font.name = font_name
        style.font.size = Pt(size_pt)
    except Exception:
        pass


# ─────────────────────────────────────────────
# 유틸: 빈 블록 필터링
# ─────────────────────────────────────────────

def filter_empty_blocks(blocks: List[Block]) -> List[Block]:
    """내용이 없는 단락을 제거 (연속 빈줄 1개로 압축)."""
    result: List[Block] = []
    prev_empty = False
    for block in blocks:
        if isinstance(block, Paragraph):
            is_empty = not block.plain_text.strip()
            if is_empty and prev_empty:
                continue  # 연속 빈줄 압축
            prev_empty = is_empty
        else:
            prev_empty = False
        result.append(block)
    return result
