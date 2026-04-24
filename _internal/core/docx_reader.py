"""
DOCX 리더 — python-docx 기반 Word 파일 → AST + Markdown.

python-docx가 스타일명(Heading 1/2…)과 run 단위 bold/italic을
직접 제공하므로 HWPX보다 오히려 더 정확하게 서식을 보존할 수 있다.
"""
from __future__ import annotations

import re
from io import BytesIO


def parse_docx(data: bytes) -> tuple[list, str]:
    """
    DOCX 바이트 데이터를 (AST List[Block], Markdown 문자열)로 변환.
    실패 시 ([], 오류 메시지 문자열) 반환.
    """
    try:
        from docx import Document as DocxDocument
    except ImportError:
        msg = '> ⚠ python-docx 패키지가 없습니다. pip install python-docx'
        return [], msg

    try:
        doc = DocxDocument(BytesIO(data))
    except Exception as e:
        msg = f'> ⚠ DOCX 파일 열기 실패: {e}'
        return [], msg

    try:
        blocks = _docx_to_ast(doc)
        markdown = _docx_to_markdown(doc)
        return blocks, markdown
    except Exception as e:
        return [], f'> ⚠ DOCX 파싱 오류: {e}'


# ─────────────────────────────────────────────
# DOCX → AST
# ─────────────────────────────────────────────

def _docx_to_ast(doc) -> list:
    """python-docx Document → List[Block]."""
    from .doc_ast import Paragraph, Table, TextRun, TableRow, TableCell

    # 문서 요소를 순서대로 순회 (단락 + 테이블 혼합)
    blocks: list = []

    for element in _iter_block_items(doc):
        if _is_paragraph(element):
            para = _para_to_ast(element)
            if para is not None:
                blocks.append(para)
        elif _is_table(element):
            table = _table_to_ast(element)
            if table:
                blocks.append(table)

    return blocks


def _para_to_ast(para) -> 'Paragraph | None':
    """python-docx Paragraph → Paragraph AST."""
    from .doc_ast import Paragraph, TextRun

    # 스타일명에서 제목 레벨 감지
    heading_level = _detect_heading(para)

    # 목록 감지
    list_level, list_style = _detect_list_style(para)

    # run 단위 TextRun 생성
    runs: list[TextRun] = []
    for run in para.runs:
        text = run.text
        if not text:
            continue
        bold      = bool(run.bold)
        italic    = bool(run.italic)
        underline = bool(run.underline)
        font_size = 0.0
        if run.font.size:
            try:
                from docx.shared import Pt
                font_size = run.font.size.pt
            except Exception:
                pass
        runs.append(TextRun(
            text=text, bold=bold, italic=italic,
            underline=underline, font_size=font_size
        ))

    # 완전히 빈 단락
    if not runs:
        return Paragraph(runs=[TextRun(text='')], heading_level=heading_level)

    return Paragraph(
        runs=runs,
        heading_level=heading_level,
        list_level=list_level,
        list_style=list_style,
    )


def _table_to_ast(table) -> 'Table | None':
    """python-docx Table → Table AST."""
    from .doc_ast import Table, TableRow, TableCell, Paragraph, TextRun

    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            paras = []
            for para in cell.paragraphs:
                ast_para = _para_to_ast(para)
                if ast_para:
                    paras.append(ast_para)
            cells.append(TableCell(paragraphs=paras))
        if cells:
            rows.append(TableRow(cells=cells))

    return Table(rows=rows) if rows else None


# ─────────────────────────────────────────────
# 제목 / 목록 감지
# ─────────────────────────────────────────────

_HEADING_STYLE_RE = re.compile(r'[Hh]eading\s*(\d)', re.IGNORECASE)
_TITLE_STYLES = {'title': 1, 'subtitle': 2}

def _detect_heading(para) -> int:
    """단락 스타일에서 제목 레벨(0=본문, 1~6) 감지."""
    style_name = ''
    try:
        style_name = para.style.name or ''
    except Exception:
        pass

    # "Heading 1" ~ "Heading 6"
    m = _HEADING_STYLE_RE.search(style_name)
    if m:
        return min(int(m.group(1)), 6)

    # "Title", "Subtitle" 등
    low = style_name.lower()
    for key, level in _TITLE_STYLES.items():
        if key in low:
            return level

    # 한글 스타일명: "제목 1", "제목1"
    m2 = re.search(r'제목\s*(\d)', style_name)
    if m2:
        return min(int(m2.group(1)), 6)

    return 0


def _detect_list_style(para) -> tuple[int, str]:
    """단락에서 목록 레벨/스타일 감지. 반환: (level, style)."""
    style_name = ''
    try:
        style_name = para.style.name or ''
    except Exception:
        pass

    low = style_name.lower()
    if 'list bullet' in low or '글머리' in low:
        level = _list_indent_level(style_name)
        return level, 'bullet'
    if 'list number' in low or '번호' in low:
        level = _list_indent_level(style_name)
        return level, 'decimal'

    # numPr XML 속성으로 목록 감지
    try:
        from lxml import etree
        ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        num_pr = para._element.find(f'.//{{{ns}}}numPr')
        if num_pr is not None:
            ilvl = num_pr.find(f'{{{ns}}}ilvl')
            level = int(ilvl.get(f'{{{ns}}}val') or 0) if ilvl is not None else 0
            return level, 'bullet'
    except Exception:
        pass

    return -1, 'none'


def _list_indent_level(style_name: str) -> int:
    m = re.search(r'(\d)', style_name)
    return max(0, int(m.group(1)) - 1) if m else 0


# ─────────────────────────────────────────────
# 문서 요소 순회 (단락 + 테이블 순서 보존)
# ─────────────────────────────────────────────

def _iter_block_items(doc):
    """
    문서 본문의 단락과 테이블을 원래 순서대로 yield.
    python-docx의 doc.paragraphs / doc.tables는 순서가 섞이므로
    XML body를 직접 순회한다.
    """
    from docx.oxml.ns import qn
    from docx.table import Table as DocxTable
    from docx.text.paragraph import Paragraph as DocxParagraph

    body = doc.element.body
    for child in body:
        tag = child.tag
        if tag == qn('w:p'):
            yield doc.paragraphs[_para_index(doc, child)]
        elif tag == qn('w:tbl'):
            yield _find_table(doc, child)


def _para_index(doc, elem) -> int:
    """XML 요소에 해당하는 doc.paragraphs 인덱스."""
    for i, p in enumerate(doc.paragraphs):
        if p._element is elem:
            return i
    return 0


def _find_table(doc, elem):
    """XML 요소에 해당하는 doc.tables 항목."""
    for t in doc.tables:
        if t._element is elem:
            return t
    return doc.tables[0] if doc.tables else None


def _is_paragraph(obj) -> bool:
    try:
        from docx.text.paragraph import Paragraph as DocxParagraph
        return isinstance(obj, DocxParagraph)
    except Exception:
        return False


def _is_table(obj) -> bool:
    try:
        from docx.table import Table as DocxTable
        return isinstance(obj, DocxTable)
    except Exception:
        return False


# ─────────────────────────────────────────────
# DOCX → Markdown (뷰어 표시용)
# ─────────────────────────────────────────────

def _docx_to_markdown(doc) -> str:
    """DOCX → Markdown 문자열 (DocViewerDialog 표시용)."""
    lines: list[str] = []

    for element in _iter_block_items(doc):
        if _is_paragraph(element):
            lines.append(_para_to_md(element))
        elif _is_table(element) and element is not None:
            lines.extend(_table_to_md(element))
            lines.append('')

    return '\n'.join(lines)


def _para_to_md(para) -> str:
    """단락 → Markdown 줄."""
    text = ''.join(
        _run_to_md(run) for run in para.runs
    )
    level = _detect_heading(para)
    if level > 0:
        return '#' * level + ' ' + text.strip()

    list_level, list_style = _detect_list_style(para)
    if list_level >= 0:
        indent = '  ' * list_level
        prefix = '-' if list_style == 'bullet' else '1.'
        return f'{indent}{prefix} {text.strip()}'

    return text


def _run_to_md(run) -> str:
    """run → Markdown 인라인 마크업."""
    text = run.text or ''
    if not text:
        return ''
    if run.bold and run.italic:
        return f'***{text}***'
    if run.bold:
        return f'**{text}**'
    if run.italic:
        return f'*{text}*'
    return text


def _table_to_md(table) -> list[str]:
    """테이블 → Markdown 테이블 줄 목록."""
    rows = []
    for row in table.rows:
        cells = [
            ' '.join(p.text for p in cell.paragraphs).strip()
            for cell in row.cells
        ]
        rows.append(cells)

    if not rows:
        return []

    max_cols = max(len(r) for r in rows)
    result: list[str] = []
    for i, row in enumerate(rows):
        padded = row + [''] * (max_cols - len(row))
        result.append('| ' + ' | '.join(c.replace('|', '\\|') for c in padded) + ' |')
        if i == 0:
            result.append('| ' + ' | '.join('---' for _ in padded) + ' |')
    return result
